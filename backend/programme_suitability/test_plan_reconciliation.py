"""Legacy automatic plans reconcile explicitly; issued reports remain immutable.

Run with enrolment_api.document_templates.test_settings, never shared settings.
"""
from copy import deepcopy
from decimal import Decimal
from unittest.mock import patch
from django.db import connection, transaction
from django.test import TestCase, override_settings
from django.utils import timezone
from . import test_approved_plan as fixtures
from .models import SuitabilityRplReport, SuitabilityRplDocumentSignature, CohortGroupAllocation, CohortGroupAllocationEvent
from .approved_plan import reconciliation_preview, reconcile_finalised_plan, PlanApplicationError, state
from .rpl_report import _json_hash, _report_json
from learner_api.models import EnrolmentUser
from learner_api.catalogue_training_plan import read
from learner_api.learning_plan import _serialize
from login.models import LoginAccount
from enrolment_api.document_templates.models import IssuedTemplate, RenderHistory


@override_settings(ENROLMENT_PROGRAMME_SOURCE='catalogue')
class PlanReconciliationTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.case = fixtures.ApprovedPlanTests(); self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        case = self.case
        case.marketing_alternative()
        case.snapshot['proposedPlan'] = None
        case.row.review.pop('trainingPlanApproval', None)
        case.row.review.pop('yourModulesProposal', None)
        case.row.save(update_fields=['review'])
        self.legacy = [{'moduleId': m['moduleId'], 'academicModuleId': m['moduleId'],
            'moduleTitle': m['title'], 'assignmentSource': 'programme_suitability_fixed',
            'assignmentMode': 'explicit', 'hours': hours, 'weeks': []}
            for m, hours in zip(case.snapshot['trainingPlan']['modules'], [138, 103, 105.75])]
        EnrolmentUser.all_learners.filter(pk=case.source.pk).update(learning_plan=self.legacy)
        case.source.refresh_from_db()
        self.report = case.finalise([case.reduction()])
        self.report.source_versions['learningPlanHash'] = _json_hash(self.legacy)
        self.report.save(update_fields=['source_versions'])
        self.admin = LoginAccount.objects.create(subject_type='staff', subject_id=9,
            email='reconciliation@example.invalid', role='admin', is_active=True)
        # Minimal isolated progress store; no production schema is changed.
        with connection.cursor() as cursor:
            cursor.execute('CREATE TABLE IF NOT EXISTS "Learner".learner_progress_entries (id INTEGER PRIMARY KEY, learner_id INTEGER)')
        self.issue = IssuedTemplate.objects.create(document_key='suitability-rpl-report', source_id='immutable-fixture',
            learner_kind='apprenticeship', learner_id=case.source.pk, template_snapshot={'reportId': self.report.pk}, field_values={})
        self.artifact = RenderHistory.objects.create(issue=self.issue, fingerprint='a'*64,
            payload={'kind': 'frozen-test-artifact', 'pdf': 'unchanged'}, recorded_by='fixture')
        self.signature = SuitabilityRplDocumentSignature.objects.create(issued_document_id=self.issue.pk,
            learner_kind='apprenticeship', learner_id=case.source.pk, report_id=self.report.pk,
            report_version=self.report.report_version, report_revision=self.report.revision,
            pdf_sha256='a'*64, signer_role='admin', login_account_id=self.admin.pk,
            signer_subject_type='staff', signer_subject_id=9, signer_name='Fixture assessor',
            signature='immutable-signature', consent_text='Consent', consented_at=timezone.now(), signed_at=timezone.now())

    def test_explicit_reconciliation_updates_all_readers_without_refinalising(self):
        case = self.case
        before = SuitabilityRplReport.objects.filter(pk=self.report.pk).values().get()
        preview = reconciliation_preview(self.report)
        self.assertTrue(preview['eligible'], preview['blockers'])
        result = reconcile_finalised_plan(self.report.pk, actor=self.admin.pk,
            expected_hash=preview['expectedHash'], reason='Reviewed legacy automatic plan and empty progress')
        case.source.refresh_from_db(); case.profile.refresh_from_db()
        self.assertEqual(case.source.learning_plan, case.source.training_plan)
        self.assertEqual(case.source.learning_plan, case.profile.learning_plan)
        self.assertEqual(Decimal(case.source.planned_hours), Decimal('248.01'))
        self.assertEqual(case.profile.plan_modules.count(), 2)
        self.assertEqual(len(read(case.source)['modules']), 2)
        with patch('learner_api.learning_plan._all_modules', return_value=[]), patch('learner_api.learning_plan._meetings', return_value=([], '')):
            modal = _serialize(case.source)
        self.assertEqual(modal['totals']['moduleHours'], 248.01)
        self.assertEqual([m['catalogueDeliveryId'] for m in modal['plan']],
                         [m['catalogueDeliveryId'] for m in case.source.learning_plan])
        self.assertEqual(SuitabilityRplReport.objects.filter(pk=self.report.pk).values().get(), before)
        self.artifact.refresh_from_db(); self.signature.refresh_from_db()
        self.assertEqual(self.artifact.payload['pdf'], 'unchanged')
        self.assertEqual(self.signature.signature, 'immutable-signature')
        self.assertEqual(result['reconciliation']['before']['learningPlan'], self.legacy)
        self.assertEqual(_report_json(self.report)['planApplicationStatus'], 'applied')
        self.assertEqual(reconcile_finalised_plan(self.report.pk, actor=self.admin.pk,
            expected_hash=preview['expectedHash'], reason='Retry'), result)

    def test_1601_shaped_missing_completion_ledger_and_progress_store_remain_blocked(self):
        case = self.case
        EnrolmentUser.all_learners.filter(pk=case.source.pk).update(onboarding_status=None)
        CohortGroupAllocationEvent.objects.filter(allocation__learner_id=case.source.pk).delete()
        CohortGroupAllocation.objects.filter(learner_id=case.source.pk).delete()
        with patch('programme_suitability.approved_plan._table_available', return_value=False):
            result = reconciliation_preview(self.report)
            self.assertFalse(result['eligible'])
            self.assertTrue(any('onboarding submission' in b for b in result['blockers']))
            self.assertTrue(any('allocation ledger' in b for b in result['blockers']))
            self.assertTrue(any('progress store' in b for b in result['blockers']))
            with self.assertRaises(PlanApplicationError):
                reconcile_finalised_plan(self.report.pk, actor=self.admin.pk,
                    expected_hash=result['expectedHash'], reason='Cannot infer safety')
        case.source.refresh_from_db()
        self.assertEqual(case.source.learning_plan, self.legacy)

    def test_progress_manual_edits_prior_approval_and_issued_plan_block_replacement(self):
        for scenario in ('progress', 'manual', 'approved', 'document', 'active', 'relational'):
            with self.subTest(scenario=scenario), transaction.atomic():
                case = self.case
                if scenario == 'progress':
                    with connection.cursor() as c:
                        c.execute('INSERT INTO "Learner".learner_progress_entries (learner_id) VALUES (%s)', [case.profile.pk])
                elif scenario == 'manual':
                    changed = deepcopy(self.legacy); changed[0]['hours'] = 100
                    EnrolmentUser.all_learners.filter(pk=case.source.pk).update(learning_plan=changed)
                elif scenario == 'approved':
                    case.row.review['trainingPlanApproval'] = {'status': 'approved', 'reportId': self.report.pk}
                    case.row.save(update_fields=['review'])
                elif scenario == 'document':
                    self.issue.document_key = 'training-plan'; self.issue.save(update_fields=['document_key'])
                elif scenario == 'active':
                    EnrolmentUser.all_learners.filter(pk=case.source.pk).update(programme_status='Delivery')
                else:
                    case.profile.plan_modules.create(position=1, module_title='Historical assignment')
                self.assertFalse(reconciliation_preview(self.report)['eligible'])
                transaction.set_rollback(True)

    def test_failed_projection_rolls_back_legacy_plan_and_reconciliation_audit(self):
        preview = reconciliation_preview(self.report)
        with patch('learner_api.active_users.replace_training_plan', side_effect=RuntimeError('projection failed')):
            with self.assertRaisesRegex(RuntimeError, 'projection failed'):
                reconcile_finalised_plan(self.report.pk, actor=self.admin.pk,
                    expected_hash=preview['expectedHash'], reason='Reviewed legacy snapshot')
        self.case.source.refresh_from_db()
        self.assertEqual(self.case.source.learning_plan, self.legacy)
        self.assertFalse(state(self.case.source.pk))
