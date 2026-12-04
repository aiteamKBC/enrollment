"""Real catalogue/plan writes in isolated fixtures; no shared learner mutation."""
from copy import deepcopy
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.db import transaction
from django.test import TestCase, RequestFactory, override_settings

from learner_api.models import LearnerProfile, EnrolmentUser
from learner_api.catalogue_training_plan import read
from learner_api.learning_plan import effective_training_plan
from . import test_allocation_service as fixtures
from .allocation_service import submit_onboarding, manual_change, withdraw, configure_group, AllocationError
from .approved_plan import state, guest_members
from .catalog_models import CatalogDelivery, CatalogModuleRevision, CatalogModule, CatalogGroup
from .models import SuitabilityRplReport
from .rpl_report import _save_report, ReportInputError
from .rpl_review import catalogue_baseline, calculate
from .test_rpl_report import base_payload, source_snapshot


@override_settings(ENROLMENT_PROGRAMME_SOURCE='catalogue')
class ApprovedPlanTests(TestCase):
    databases = {'default', 'enrolment'}
    make_cohort = fixtures.CatalogueAllocationTests.make_cohort
    make_group = fixtures.CatalogueAllocationTests.make_group
    make_learner = fixtures.CatalogueAllocationTests.make_learner
    verify_empty = fixtures.CatalogueAllocationTests.verify_empty

    def setUp(self):
        fixtures.CatalogueAllocationTests.setUp(self)
        self.profile = LearnerProfile.objects.create(enrolment_id=self.source.pk,
            programme=self.programme.name, programme_id=str(self.programme.pk),
            cohort=self.cohort.name, cohort_id=str(self.cohort.pk), lifecycle_status='onboarding')
        revision = CatalogModuleRevision.objects.get()
        revision.source_curriculum = {'description': 'Verified synthetic curriculum', 'planned_otj_hours': '138.00',
            'weeks': [{'id': 'week-one', 'week': 1, 'content': 'Learning', 'planned_otj_hours': '138.00',
                       'components': [{'id': 'component-one', 'type': 'Teaching', 'source_status': 'active', 'planned_otj_hours': '138.00'}]}]}
        revision.save()
        self.second = CatalogModule.objects.create(programme=self.programme, name='Second requirement', weeks=4)
        second_revision = CatalogModuleRevision.objects.create(module=self.second, number=1,
            name=self.second.name, weeks=4, source_curriculum={**revision.source_curriculum, 'planned_otj_hours': '109.99'})
        for group in self.groups:
            CatalogDelivery.objects.create(group=group, module=self.second, module_revision=second_revision, start_date='2027-04-01')
        submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.source.refresh_from_db()
        self.row.refresh_from_db()
        self.profile.refresh_from_db()
        self.request = RequestFactory().put('/')
        self.request.login_account = SimpleNamespace(id=9, pk=9, role='admin', display_name='Test Assessor')
        self.context = dict(key='a' * 64, programmeId='ME_L4', programmeName=self.programme.name,
            enrolmentReference='TEST', practicalStartDate='2027-02-01', _sourceProgrammeId='ME_L4', _referenceNumber='TEST')
        self.snapshot = source_snapshot()
        self.snapshot['trainingPlan'] = catalogue_baseline('apprenticeship', self.source.pk)
        self.snapshot['proposedPlan'] = None
        self.assertTrue(self.snapshot['trainingPlan']['available'], self.snapshot['trainingPlan'])

    def save(self, payload):
        with patch('programme_suitability.rpl_report.build_source_snapshot', return_value=(self.snapshot, {})):
            return _save_report(self.request, self.source, 'apprenticeship', self.context, self.row, payload)

    def finalise(self, reductions=None, selections=None, confirm=False):
        reducing = bool(reductions)
        payload = base_payload(relevantPriorLearning=reducing, reductionJustified=reducing,
            reductions=reductions or [], deliverySelections=selections or [])
        draft = self.save(payload)
        if reducing:
            result = draft.source_versions['rplAssessment']
            payload.update(financialReduction=result['suggestedDiscount'], financialContext=result['contextKey'])
        self.final_payload = {**payload, 'revision': draft.revision, 'finalise': True, 'confirmReviewedPlan': confirm}
        return self.save(self.final_payload)

    def reduction(self, hours='109.99'):
        return {'moduleId': str(self.second.pk), 'reducedHours': hours, 'ksbCodes': [],
                'evidence': 'Verified prior learning', 'assessorComments': 'Assessor decision'}

    def test_finish_pending_and_standard_finalisation_persists_all_projections(self):
        self.assertIsNone(self.source.learning_plan)
        self.assertEqual(state(self.source.pk)['status'], 'awaiting_assessment')
        self.assertEqual(read(self.source)['modules'], [])
        self.assertEqual(effective_training_plan(self.source), [])
        result = self.finalise()
        self.source.refresh_from_db(); self.profile.refresh_from_db()
        self.assertEqual(result.status, 'finalised')
        self.assertEqual(self.source.learning_plan, self.profile.learning_plan)
        self.assertEqual(len(self.source.learning_plan), 2)
        self.assertEqual(self.profile.plan_modules.count(), 2)
        self.assertEqual(self.profile.plan_modules.first().weeks.count(), 1)
        self.assertEqual(self.profile.plan_modules.first().weeks.first().components.count(), 1)
        self.assertEqual(self.profile.planned_hours, Decimal('247.99'))
        self.assertEqual(len(read(self.source)['modules']), 2)
        self.assertFalse(read(self.source)['blockers'])
        self.assertEqual(effective_training_plan(self.source), self.source.learning_plan)
        from enrolment_api.document_templates.learner_sources import plan_modules
        self.assertEqual(plan_modules(self.source), self.source.learning_plan)

        self.assertEqual(state(self.source.pk)['status'], 'approved')
        again = self.save(self.final_payload)
        self.assertEqual(again.pk, result.pk)
        self.assertEqual(self.profile.plan_modules.count(), 2)

    def test_full_and_partial_reductions_preserve_distinct_meaning(self):
        result = self.finalise([self.reduction()])
        self.source.refresh_from_db()
        self.assertEqual(len(self.source.learning_plan), 1)
        self.assertEqual(Decimal(self.source.planned_hours), Decimal('138'))
        self.assertEqual(result.source_versions['rplAssessment']['reductionHours'], '109.99')

    def test_approved_readers_keep_exact_revision_dates_and_hours_after_catalogue_update(self):
        self.finalise()
        self.source.refresh_from_db()
        entry = self.source.learning_plan[0]
        delivery = CatalogDelivery.objects.get(pk=entry['catalogueDeliveryId'])
        original = delivery.module_revision
        replacement = CatalogModuleRevision.objects.create(module=delivery.module,
            number=original.number + 1, name='Later curriculum', weeks=original.weeks,
            source_curriculum={**original.source_curriculum, 'planned_otj_hours': '999.00'})
        delivery.module_revision = replacement
        delivery.start_date = date(2028, 2, 1)
        delivery.save()
        rendered = next(m for m in read(self.source)['modules']
                        if m['catalogueDeliveryId'] == str(delivery.pk))
        self.assertEqual(rendered['catalogueRevisionId'], entry['catalogueRevisionId'])
        self.assertEqual(rendered['startDate'], entry['startDate'])
        self.assertEqual(Decimal(str(rendered['moduleTotalOtjHours'])), Decimal(str(entry['hours'])))
        self.assertEqual(effective_training_plan(self.source), self.source.learning_plan)

    def test_missing_profile_is_created_without_activating_or_skipping_documents(self):
        # This empty fixture has no legacy progress tables/children to cascade.
        from django.db import connection
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM "Learner"."learners" WHERE id=%s', [self.profile.pk])
        self.source.email = 'new-assessment@example.invalid'
        self.source.save(update_fields=['email'])
        self.finalise()
        profile = LearnerProfile.objects.get(enrolment_id=self.source.pk)
        self.source.refresh_from_db()
        self.assertEqual(profile.uuid, self.source.uuid)
        self.assertEqual(profile.lifecycle_status, 'onboarding')
        self.assertEqual(profile.learning_plan, self.source.learning_plan)
        self.assertEqual(profile.plan_modules.count(), 2)
        from learner_api.active_users import hydrate_source_training_plan
        with patch('learner_api.active_users.hydrate_training_plan', side_effect=AssertionError('No live hydration')):
            self.assertEqual(hydrate_source_training_plan(self.source), self.source.learning_plan)

    def test_unlinked_historical_profile_identity_requires_reconciliation(self):
        self.source.email = 'historical@example.invalid'; self.source.save(update_fields=['email'])
        self.profile.email = self.source.email; self.profile.enrolment_id = None
        self.profile.save(update_fields=['email', 'enrolment_id'])
        with self.assertRaisesRegex(ReportInputError, 'unlinked profile'):
            self.finalise()
        self.profile.refresh_from_db()
        self.assertIsNone(self.profile.enrolment_id)

    def test_partial_reduction_keeps_module_with_approved_hours(self):
        self.finalise([self.reduction('9.99')])
        self.source.refresh_from_db()
        self.assertEqual(len(self.source.learning_plan), 2)
        self.assertEqual(Decimal(self.source.planned_hours), Decimal('238'))
        second = next(m for m in read(self.source)['modules'] if m['academicModuleId'] == str(self.second.pk))
        self.assertEqual(second['moduleTotalOtjHours'], 100)
        self.assertEqual(second['approvedRplHours'], 9.99)

    def test_multiple_full_reductions_leave_explicit_empty_approved_plan(self):
        first = self.snapshot['trainingPlan']['modules'][0]
        self.finalise([self.reduction(), {**self.reduction('138'), 'moduleId': first['moduleId']}])
        self.source.refresh_from_db(); self.profile.refresh_from_db()
        self.assertEqual(self.source.learning_plan, [])
        self.assertEqual(self.profile.learning_plan, [])
        self.assertEqual(self.profile.plan_modules.count(), 0)
        self.assertEqual(effective_training_plan(self.source), [])
        self.assertEqual(Decimal(self.source.planned_hours), 0)

    def proposal(self):
        modules = self.snapshot['trainingPlan']['modules']
        proposal = {'data': {'modules': [], 'offerings': []},
                    'state': {'excludedModuleIds': [str(self.second.pk)], 'fixedModuleIds': [modules[0]['moduleId']]},
                    'saved': {'selections': []}, 'status': 'provisional'}
        self.row.review['yourModulesProposal'] = proposal
        self.row.save(update_fields=['review'])
        self.snapshot['proposedPlan'] = deepcopy(proposal)

    def test_standard_outcome_ignores_proposed_exclusion(self):
        self.proposal()
        self.finalise()
        self.source.refresh_from_db()
        self.assertEqual(len(self.source.learning_plan), 2)

    def test_different_exclusions_require_explicit_finalise_confirmation(self):
        self.proposal()
        with self.assertRaisesRegex(ReportInputError, 'differs from the submitted proposal'):
            self.finalise([self.reduction('9.99')])
        draft = SuitabilityRplReport.objects.get()
        payload = {**self.final_payload, 'revision': draft.revision, 'confirmReviewedPlan': True}
        self.assertEqual(self.save(payload).status, 'finalised')

    def test_missing_onboarding_and_database_alias_mismatch_block_finalisation(self):
        EnrolmentUser.all_learners.filter(pk=self.source.pk).update(onboarding_status='In progress')
        with self.assertRaisesRegex(ReportInputError, 'Complete onboarding'):
            self.finalise()
        EnrolmentUser.all_learners.filter(pk=self.source.pk).update(onboarding_status='Submitted')
        from .programme_assignment import ProgrammeAssignmentError
        with patch('programme_suitability.programme_assignment.assignment_database',
                   side_effect=ProgrammeAssignmentError('same database required')):
            with self.assertRaisesRegex(ReportInputError, 'same database'):
                self.save(self.final_payload)

    def test_waiting_group_stale_source_and_conflicting_plan_rollback(self):
        from .models import CohortGroupAllocation
        for change, message in [('waiting', 'Awaiting Group'), ('stale', 'stale'), ('plan', 'existing official')]:
            with self.subTest(change=change), transaction.atomic():
                if change == 'waiting':
                    CohortGroupAllocation.objects.filter(learner_id=self.source.pk).update(status='awaiting_group', group_id='', group_name='', seat=None)
                elif change == 'stale':
                    self.programme.total_cost = 7000; self.programme.save()
                else:
                    EnrolmentUser.all_learners.filter(pk=self.source.pk).update(learning_plan=[{'moduleId': 'manual'}])
                with self.assertRaisesRegex(ReportInputError, message):
                    self.finalise()
                self.assertFalse(SuitabilityRplReport.objects.filter(status='finalised').exists())
                transaction.set_rollback(True)

    def test_projection_failure_rolls_back_report_plan_and_approval(self):
        with patch('learner_api.active_users.replace_training_plan', side_effect=RuntimeError('projection failed')):
            with self.assertRaisesRegex(RuntimeError, 'projection failed'):
                self.finalise()
        self.source.refresh_from_db(); self.profile.refresh_from_db()
        self.assertIsNone(self.source.learning_plan)
        self.assertIsNone(self.profile.learning_plan)
        self.assertFalse(SuitabilityRplReport.objects.filter(status='finalised').exists())
        self.assertEqual(state(self.source.pk)['status'], 'awaiting_assessment')
        draft = SuitabilityRplReport.objects.get()
        self.final_payload['revision'] = draft.revision
        self.assertEqual(self.save(self.final_payload).status, 'finalised')

    def test_manual_placement_before_approval_does_not_assign_modules(self):
        manual_change(self.source.pk, self.cohort.pk, self.groups[1].pk, actor='admin', reason='Schedule agreed')
        self.source.refresh_from_db()
        self.assertEqual(self.source.group, 'G2')
        self.assertIsNone(self.source.learning_plan)
        self.assertEqual(self.profile.plan_modules.count(), 0)

    def test_approved_plan_cannot_be_silently_reassigned_or_amended(self):
        final = self.finalise()
        with self.assertRaisesRegex(AllocationError, 'Reconcile'):
            manual_change(self.source.pk, self.cohort.pk, self.groups[1].pk, actor='admin', reason='Move')
        with self.assertRaisesRegex(ReportInputError, 'approved operational plan'):
            draft = self.save(base_payload(newVersion=True, amendmentReason='Review amendment'))
            self.save(base_payload(revision=draft.revision, finalise=True))
        self.source.refresh_from_db()
        self.assertTrue(all(m['approvedReportId'] == final.pk for m in self.source.learning_plan))

    def test_cross_cohort_exact_delivery_and_capacity_then_withdrawal(self):
        other = self.make_cohort('Oct 2026', '2026-10-01')
        group = self.make_group(other, 'G1', 1)
        self.verify_empty(other)
        group.refresh_from_db()
        delivery = CatalogDelivery.objects.get(group=group)
        delivery.start_date = date(2027, 3, 1); delivery.save()
        group.maximum_capacity = 1; group.save()
        self.snapshot['trainingPlan'] = catalogue_baseline('apprenticeship', self.source.pk)
        first = self.snapshot['trainingPlan']['modules'][0]
        selection = [{'moduleId': first['moduleId'], 'deliveryId': str(delivery.pk)}]
        self.finalise([self.reduction()], selection)
        self.source.refresh_from_db()
        self.assertEqual(self.source.cohort, self.cohort.name)
        self.assertEqual(self.source.group, 'G1')
        self.assertEqual(self.source.learning_plan[0]['cohortId'], str(other.pk))
        self.assertEqual(read(self.source)['modules'][0]['catalogueDeliveryId'], str(delivery.pk))
        self.assertEqual(guest_members(group.pk), {str(delivery.pk): {self.source.pk}})
        from .allocation_service import group_availability
        self.assertEqual(group_availability(group)['available'], 0)
        with self.assertRaises(AllocationError):
            configure_group(group.pk, maximum_capacity=0, accept_new_learners=True)
        withdraw(self.source.pk, actor='admin', reason='Withdrawn')
        self.assertEqual(guest_members(group.pk), {})
        self.source.refresh_from_db()
        self.assertEqual(len(self.source.learning_plan), 1)  # Historical plan retained.

    def test_unresolved_requirement_is_not_approved(self):
        first = self.snapshot['trainingPlan']['deliveries'][0]
        first['equivalence'] = 'unverified'; first['academicModuleId'] = None
        first['requiredModuleId'] = None
        with patch('programme_suitability.rpl_review.catalogue_baseline', return_value=self.snapshot['trainingPlan']):
            with self.assertRaisesRegex(ReportInputError, 'required programme module'):
                self.finalise()

    def marketing_alternative(self):
        """Isolated example with genuinely different module/revision/KSB/content."""
        first = CatalogModule.objects.get(name='Shared cohort curriculum')
        first.name = 'Marketing Impact and Planning'; first.save()
        CatalogModuleRevision.objects.filter(module=first).update(name=first.name, weeks=20)
        CatalogDelivery.objects.filter(module=first).update(end_date_override=date(2027, 6, 20))
        self.second.name = 'Social Media'; self.second.save()
        CatalogModuleRevision.objects.filter(module=self.second).update(name=self.second.name)
        CatalogDelivery.objects.filter(module=self.second).update(
            start_date=date(2027, 6, 21), end_date_override=date(2027, 9, 26))
        self.programme.epa_cost = 900; self.programme.save()
        home = CatalogModule.objects.create(programme=self.programme,
            name='Marketing Technology (MarTech)', weeks=15, external_id='synthetic-home-tech')
        curriculum = {'description': 'Home technology content', 'planned_otj_hours': '110.01',
            'weeks': [{'id': 'home-tech-week', 'week': 1, 'content': 'Home teaching',
                'planned_otj_hours': '110.01', 'components': [{'id': 'home-tech-component',
                'type': 'Teaching', 'source_status': 'active', 'planned_otj_hours': '110.01'}]}]}
        revision = CatalogModuleRevision.objects.create(module=home, number=1,
            name=home.name, weeks=15, ksbs=[{'code': 'K1'}], source_curriculum=curriculum)
        for group in self.groups:
            CatalogDelivery.objects.create(group=group, module=home, module_revision=revision,
                start_date=date(2027, 9, 28), end_date_override=date(2028, 1, 4))
        cohort = self.make_cohort('October 2026', '2026-10-01')
        group = CatalogGroup.objects.create(cohort=cohort, name='G1', allocation_priority=1,
            weekday=2, start_time='09:00', end_time='11:00')
        self.verify_empty(cohort)
        alternative = CatalogModule.objects.create(programme=self.programme, name='MarTech', weeks=14,
            external_id='synthetic-alternative-tech', source_cohort_external_id=str(cohort.pk))
        alternate_curriculum = {'description': 'October technology content', 'planned_otj_hours': '98.26',
            'weeks': [{'id': 'oct-tech-week', 'week': 1, 'content': 'October teaching',
                'planned_otj_hours': '98.26', 'components': [{'id': 'oct-tech-component',
                'type': 'Workshop', 'source_status': 'active', 'planned_otj_hours': '98.26'}]}]}
        alternate_revision = CatalogModuleRevision.objects.create(module=alternative, number=3,
            name=alternative.name, weeks=14, ksbs=[{'code': 'K2'}], source_curriculum=alternate_curriculum)
        delivery = CatalogDelivery.objects.create(group=group, module=alternative,
            module_revision=alternate_revision, start_date=date(2027, 6, 10), end_date_override=date(2027, 9, 15))
        self.snapshot['trainingPlan'] = catalogue_baseline('apprenticeship', self.source.pk)
        selection = [{'moduleId': str(home.pk), 'deliveryId': str(delivery.pk)}]
        proposal = {'data': {}, 'state': {'fixedModuleIds': [str(first.pk)],
            'excludedModuleIds': [str(self.second.pk)]}, 'saved': {'selections': selection}, 'status': 'provisional'}
        self.row.refresh_from_db()
        self.row.review['yourModulesProposal'] = proposal; self.row.save(update_fields=['review'])
        self.snapshot['proposedPlan'] = deepcopy(proposal)
        return home, delivery, selection

    def test_different_curriculum_uses_your_modules_match_and_persists_236_26_hours(self):
        home, alternative, selection = self.marketing_alternative()
        offer = next(o for o in self.snapshot['trainingPlan']['deliveries'] if o['id'] == str(alternative.pk))
        self.assertEqual(offer['requiredModuleId'], str(home.pk))
        self.assertEqual(offer['relevanceBasis'], 'title_candidate')
        self.assertEqual(offer['equivalence'], 'unverified')  # Equality is not required.
        report = self.finalise([self.reduction()])  # Reuses the submitted proposal.
        self.source.refresh_from_db(); self.profile.refresh_from_db()
        self.assertEqual(self.source.cohort, 'Feb 2027')
        self.assertEqual(self.source.group, 'G1')
        self.assertEqual(Decimal(self.source.planned_hours), Decimal('236.26'))
        self.assertEqual(self.profile.planned_hours, Decimal('236.26'))
        self.assertEqual(self.source.learning_plan, self.profile.learning_plan)
        self.assertEqual(self.profile.plan_modules.count(), 2)
        plan = self.source.learning_plan[1]
        self.assertEqual(plan['catalogueModuleId'], str(alternative.module_id))
        self.assertEqual(plan['moduleId'], 'synthetic-alternative-tech')
        self.assertEqual(plan['catalogueRevisionId'], str(alternative.module_revision_id))
        self.assertEqual(plan['catalogueDeliveryId'], str(alternative.pk))
        self.assertEqual(plan['cohortId'], str(alternative.group.cohort_id))
        self.assertEqual(plan['groupId'], str(alternative.group_id))
        self.assertEqual(plan['durationWeeks'], 14)
        self.assertEqual(plan['startDate'], '2027-06-10')
        self.assertEqual(plan['endDate'], '2027-09-15')
        self.assertEqual(plan['weeks'][0]['components'][0]['componentId'], 'oct-tech-component')
        reader = read(self.source)
        self.assertFalse(reader['blockers'])
        self.assertEqual(reader['modules'][1]['moduleTotalOtjHours'], 98.26)
        self.assertEqual(reader['modules'][1]['coveredKsbs'], [{'code': 'K2', 'description': None}])
        self.assertEqual(reader['modules'][1]['description'], 'October technology content')
        calculation = report.source_versions['rplAssessment']
        for key, expected in {'originalHours': '358', 'reductionHours': '109.99',
                'remainingHours': '248.01', 'deliveryHoursDifference': '-11.75',
                'projectedDeliveryHours': '236.26', 'suggestedDiscount': '1566.90',
                'confirmedDiscount': '1566.90', 'epaCost': '900'}.items():
            self.assertEqual(Decimal(calculation[key]), Decimal(expected), key)
        self.assertEqual(self.save(self.final_payload).pk, report.pk)
        self.assertEqual(guest_members(alternative.group_id), {str(alternative.pk): {self.source.pk}})
        from learner_api.mappers import to_board
        from enrolment_api.document_templates.learner_sources import plan_modules
        self.assertEqual(to_board(self.source)['trainingPlanReview']['modules'], self.source.learning_plan)
        self.assertEqual(plan_modules(self.source), self.source.learning_plan)
        from io import BytesIO
        from pypdf import PdfReader
        from .server_pdf import render_report
        pdf_text = ' '.join(' '.join(page.extract_text() or '' for page in
                                    PdfReader(BytesIO(render_report(report))).pages).split())
        self.assertIn('Finalise approved', pdf_text)
        self.assertIn('236.26 hours', pdf_text)
        self.assertIn('109.99 hours', pdf_text)
        self.assertIn('1,566.90', pdf_text)

    def test_alternative_still_requires_available_group(self):
        _, alternative, selection = self.marketing_alternative()
        alternative.group.accept_new_learners = False; alternative.group.save()
        with self.assertRaisesRegex(ReportInputError, 'closed'):
            self.finalise([self.reduction()])
        self.source.refresh_from_db()
        self.assertIsNone(self.source.learning_plan)
        self.assertFalse(SuitabilityRplReport.objects.filter(status='finalised').exists())

    def test_alternative_still_requires_chronological_validity(self):
        self.marketing_alternative()
        # The alternative begins before the fixed home module but overlaps less
        # than two months: the chronological guard, not curriculum equality, fails.
        CatalogDelivery.objects.filter(module__name='Marketing Impact and Planning', group__cohort=self.cohort).update(
            start_date=date(2027, 7, 20), end_date_override=date(2027, 8, 10))
        CatalogDelivery.objects.filter(module=self.second).update(
            start_date=date(2027, 8, 11), end_date_override=date(2027, 9, 26))
        self.snapshot['trainingPlan'] = catalogue_baseline('apprenticeship', self.source.pk)
        with self.assertRaisesRegex(ReportInputError, 'chronological'):
            self.finalise([self.reduction()])
        self.source.refresh_from_db()
        self.assertIsNone(self.source.learning_plan)
