"""Opt-in synthetic Phase 4B acceptance tests for the private PostgreSQL DB."""
import json
import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import django
django.setup()

from django.db import DatabaseError, connection, connections  # noqa: E402
from django.contrib.auth.models import Permission, User  # noqa: E402
from django.utils import timezone  # noqa: E402

from learner_api.models import EnrolmentUser  # noqa: E402
from enrolment_api.models import ExtendedIlr, WizardIlrLearnerDetails, WizardPersonalDetails  # noqa: E402
from enrolment_api.models import WizardPlr  # noqa: E402
from enrolment_api.employment_status_history import HISTORY_KEY  # noqa: E402
from programme_suitability.catalog_models import CatalogCohort, CatalogProgramme  # noqa: E402
from programme_suitability.models import SuitabilityRplReduction, SuitabilityRplReport  # noqa: E402
from programme_suitability.ilr_template_models import IlrProgrammeTemplateVersion  # noqa: E402
from programme_suitability.learner_ilr_models import IlrLearnerEpisode, IlrLearningDelivery  # noqa: E402
from programme_suitability.phase4b_identity_models import IlrProviderIdentity, IlrLearnerReference  # noqa: E402
from programme_suitability.phase4b_models import (  # noqa: E402
    IlrCorrectionDraft, IlrLearnerReportingProfile, IlrLogicalAim, IlrLogicalEpisode,
    IlrProviderReportingConfig, IlrReportingAuditEvent, IlrReportingRevision,
)
from programme_suitability.phase8b_access_models import (  # noqa: E402
    IlrLearnerProviderAssignment, IlrProgrammeProviderAssignment,
    IlrProviderStaffGrant,
)
from .phase4b_service import (  # noqa: E402
    Phase4bError, _approved_config, approve_provider_config, batch_preview,
    create_profile, create_provider_config, decide_batch, open_correction, patch_correction,
    patch_correction_change,
    reconcile_correction_sources, save_admin_record, seal_correction,
    source_reconciliation_preview,
)
from .template_repository import publish_template, save_draft  # noqa: E402
from .template_rules import publication_snapshot  # noqa: E402
from .test_template_rules import synthetic_template  # noqa: E402
from .phase5_qa import decide_qa, qa_state, run_validation  # noqa: E402
from .phase5_views import _gate as phase5_gate  # noqa: E402
from .phase6_views import _gate as phase6_gate  # noqa: E402
from .phase6_export import generate_diagnostic_xml, diagnostic_status  # noqa: E402


def _local_only():
    if os.environ.get('ILR_DISPOSABLE_POSTGRES_APPROVED') != '1':
        raise RuntimeError('Disposable PostgreSQL approval flag required')
    for alias in ('default', 'enrolment'):
        cfg = connections[alias].settings_dict
        if (cfg['ENGINE'], cfg['HOST'], str(cfg['PORT']), cfg['NAME']) != (
                'django.db.backends.postgresql', '127.0.0.1', '55550', 'ilr_phase2b_disposable'):
            raise RuntimeError('Refusing Phase 4B tests outside approved disposable PostgreSQL')


class Phase4bPostgresRehearsal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _local_only()

    def setUp(self, provider_ukprn=None):
        self.actor = 'test:synthetic-admin'
        self.learner = EnrolmentUser.all_learners.using('enrolment').create(
            username='Synthetic Phase 4B learner',
            email=f'phase4b-{uuid.uuid4().hex}@example.invalid',
            learner_type='apprenticeship',
        )
        self.provider = IlrProviderIdentity.objects.create(
            ukprn=provider_ukprn or uuid.uuid4().int % 90000000 + 10000000,
            status='approved', approved_by=self.actor, approved_at=timezone.now(),
            created_by=self.actor,
        )
        self.config = IlrProviderReportingConfig.objects.create(
            provider=self.provider, collection_year='2026-27', version=1,
            effective_from=date(2026, 8, 1), status='approved',
            approved_by=self.actor, approved_at=timezone.now(), created_by=self.actor,
        )
        self.programme = CatalogProgramme.objects.create(
            name='Synthetic Phase 4B standard', code=f'SYN-{uuid.uuid4().hex[:10]}', level=4,
            total_cost=Decimal('10000.00'), epa_cost=Decimal('2000.00'), status='active',
        )
        self.cohort = CatalogCohort.objects.create(
            programme=self.programme, name='Synthetic Phase 4B cohort',
            start_date=date(2026, 9, 1), training_end_date=date(2027, 9, 1), epa_unit='months',
        )
        template = synthetic_template()
        save_draft(self.programme.pk, '2026-27', expected_revision=0,
                   template=template, actor=self.actor)
        version_id = uuid.UUID(publish_template(
            self.programme.pk, '2026-27', expected_revision=1,
            reviewed_hash=publication_snapshot(template)[1],
            publication_key=uuid.uuid4(), actor=self.actor)['id'])
        self.template = IlrProgrammeTemplateVersion.objects.get(pk=version_id)
        self.episode = IlrLearnerEpisode.objects.create(
            learner_id=self.learner.id, learner_uuid=self.learner.uuid,
            catalogue_programme=self.programme, confirmed_cohort=self.cohort,
            template_version=self.template, collection_year='2026-27',
            learning_start_date=date(2026, 9, 10), episode_number=1,
            idempotency_key=uuid.uuid4(), source_assessment_id=1,
            source_assessment_revision=1, source_confirmation_at=timezone.now(),
            source_placement={}, created_by=self.actor,
        )
        self.programme_aim = IlrLearningDelivery.objects.create(
            episode=self.episode, learner_id=self.learner.id, aim_type='1',
            aim_seq_number=1, learn_aim_ref='SYN001', funding_model='36',
            programme_type='25', standard_code='100', start_date=date(2026, 9, 10),
            created_by=self.actor, updated_by=self.actor,
        )
        self.component_aim = IlrLearningDelivery.objects.create(
            episode=self.episode, learner_id=self.learner.id, parent_aim=self.programme_aim,
            aim_type='3', aim_seq_number=2, learn_aim_ref='SYN002', funding_model='36',
            programme_type='25', standard_code='100', start_date=date(2026, 9, 10),
            created_by=self.actor, updated_by=self.actor,
        )
        self.profile = create_profile(self.learner.id, provider_id=self.provider.id,
            year='2026-27', reporting_date='2026-12-12', actor=self.actor,
            reason='Synthetic new learner reporting identity')
        IlrLearnerProviderAssignment.objects.create(learner_id=self.learner.id,
            provider=self.provider, reason='Synthetic scope', assigned_by=self.actor)
        IlrProgrammeProviderAssignment.objects.create(programme=self.programme,
            provider=self.provider, reason='Synthetic scope', assigned_by=self.actor)
        IlrProviderStaffGrant.objects.create(provider=self.provider,
            principal='django:synthetic-ilr-phase2b-admin', reason='Synthetic scope',
            granted_by=self.actor)

    def _seal(self, candidate=None):
        draft = open_correction(self.profile.id, request_key=uuid.uuid4(),
            expected_candidate=candidate.id if candidate else None,
            actor=self.actor, reason='Synthetic whole-learner review')
        return seal_correction(draft.id, expected_revision=draft.draft_revision,
            expected_candidate=candidate.id if candidate else None,
            reviewed_source_digest=draft.source_digest, request_key=uuid.uuid4(),
            actor=self.actor, reason='Synthetic whole-learner seal')

    def _valid_qa_candidate(self, *, uln='1000000000', ni='AB123456C',
                            given='Synthetic', family='Learner'):
        EnrolmentUser.all_learners.using('enrolment').filter(pk=self.learner.id).update(
            current_postcode='SW1A 1AA', legal_sex='Female', national_insurance_number=ni,
            date_of_birth='1998-04-05', address_line_1='1 Synthetic Street')
        WizardPersonalDetails.objects.using('enrolment').create(
            learner_kind='apprenticeship', learner_id=self.learner.id,
            first_name=given, last_name=family, date_of_birth=date(1998, 4, 5))
        WizardIlrLearnerDetails.objects.using('enrolment').create(
            learner_kind='apprenticeship', learner_id=self.learner.id,
            ethnicity='31', long_term_disability=False,
            postcode_prior_to_enrolment='SW1A 1AA')
        WizardPlr.objects.using('enrolment').create(
            learner_kind='apprenticeship', learner_id=self.learner.id,
            uln=uln)
        draft = open_correction(self.profile.id, request_key=uuid.uuid4(),
            expected_candidate=None, actor=self.actor, reason='Synthetic QA candidate')
        snapshot = draft.changes['snapshot']
        start = '2026-09-10'
        snapshot['employment_records'] = [{'id': str(uuid.uuid4()), 'dateStatusApplies': '2026-09-09',
            'employmentStatusCode': '10', 'employerIdentifier': '123456789',
            'agreementIdentifier': 'SYN123', 'evidence': 'Synthetic employer evidence',
            'monitoring': [{'type': 'EII', 'code': '8'}, {'type': 'LOE', 'code': '1'}]}]
        snapshot['prior_attainment_records'] = [{'id': str(uuid.uuid4()), 'level': '2',
            'date_applies': start, 'evidence': 'Synthetic assessment', 'source': 'staff_confirmed'}]
        for aim in snapshot['episodes'][0]['aims']:
            programme = aim['aim_type'] == '1'
            aim.update(learn_aim_ref='ZPROG001' if programme else 'Z0001946',
                       standard_code='1', planned_end_date='2027-09-01',
                       source_of_funding='105', completion_status='1',
                       delivery_postcode='SW1A 1AA',
                       assessment_organisation='EPA0001' if programme else '')
            aim['fam_records'] = [{'id': str(uuid.uuid4()), 'type': 'SOF', 'code': '105',
                                   'evidence': 'Synthetic source'}]
            if programme:
                aim['fam_records'].append({'id': str(uuid.uuid4()), 'type': 'ACT',
                    'code': '1', 'date_from': start, 'evidence': 'Synthetic contract'})
                aim['hours_records'] = [{'id': str(uuid.uuid4()), 'type': 'HRS',
                    'code': '1', 'amount': 200, 'evidence': 'Synthetic plan'}]
                aim['financial_records'] = [
                    {'id': str(uuid.uuid4()), 'type': 'TNP', 'code': code, 'date': start,
                     'amount': amount, 'evidence': 'Synthetic agreed price'}
                    for code, amount in (('1', 10000), ('2', 2000))]
        patched = patch_correction(draft.id, snapshot=snapshot, expected_revision=draft.draft_revision,
            actor=self.actor, reason='Synthetic complete QA facts')
        return seal_correction(draft.id, expected_revision=patched.draft_revision,
            expected_candidate=None, reviewed_source_digest=patched.source_digest,
            request_key=uuid.uuid4(), actor=self.actor, reason='Synthetic QA seal')

    def test_rpl_hours_need_current_approved_reconciliation(self):
        first = self._valid_qa_candidate()
        draft = open_correction(self.profile.id, request_key=uuid.uuid4(),
            expected_candidate=first.id, actor=self.actor, reason='Synthetic RPL hours review')
        snapshot = draft.changes['snapshot']
        programme = next(aim for aim in snapshot['episodes'][0]['aims'] if aim['aim_type'] == '1')
        programme['hours_records'].append({'id': str(uuid.uuid4()), 'type': 'HRS',
            'code': '4', 'amount': 25, 'evidence': 'Synthetic unapproved reduction'})
        patched = patch_correction(draft.id, snapshot=snapshot,
            expected_revision=draft.draft_revision, actor=self.actor,
            reason='Synthetic unapproved HRS4 proposal')
        seal_correction(draft.id, expected_revision=patched.draft_revision,
            expected_candidate=first.id, reviewed_source_digest=patched.source_digest,
            request_key=uuid.uuid4(), actor=self.actor, reason='Synthetic HRS4 candidate')
        result = run_validation(self.profile.id, actor=self.actor)
        self.assertIn('rpl_hours_evidence', {row['code'] for row in result['issues']})
        self.assertFalse(result['ready_for_qa'])

    def test_personal_details_project_names_and_birth_conflict(self):
        EnrolmentUser.all_learners.using('enrolment').filter(pk=self.learner.id).update(
            date_of_birth='1998-04-05')
        WizardPersonalDetails.objects.using('enrolment').create(
            learner_kind='apprenticeship', learner_id=self.learner.id,
            first_name='Synthetic', last_name='Conflict', date_of_birth=date(1999, 4, 5))
        candidate = self._seal()
        snapshot = json.loads(candidate.canonical_snapshot)
        self.assertEqual(snapshot['learner']['given_names'], 'Synthetic')
        self.assertEqual(snapshot['learner']['family_name'], 'Conflict')
        self.assertEqual(snapshot['learner']['date_of_birth'], '1998-04-05')
        self.assertTrue(snapshot['source_manifest']['identity_conflicts'])
        validation = run_validation(self.profile.id, actor=self.actor)
        self.assertIn('identity_conflict', {row['code'] for row in validation['issues']})

    def test_evidenced_employment_dates_project_eii_and_loe(self):
        ExtendedIlr.objects.using('enrolment').create(
            learner_kind='apprenticeship', learner_id=self.learner.id,
            wizard_draft={HISTORY_KEY: [{
                'employmentStatus': 'In paid employment',
                'dateStatusApplies': '2026-09-09',
                'employmentStartDate': '2026-08-01',
                'workingHoursPerWeek': '35',
                'agreementIdentifier': 'SYN123',
            }]},
        )
        candidate = self._seal()
        snapshot = json.loads(candidate.canonical_snapshot)
        self.assertEqual(snapshot['employment_records'][0]['monitoring'],
                         [{'type': 'EII', 'code': '8'}, {'type': 'LOE', 'code': '1'}])

    def test_phase5_qa_verification_is_bound_and_immutable(self):
        candidate = self._valid_qa_candidate()
        result = run_validation(self.profile.id, actor='test:synthetic-validator')
        self.assertTrue(result['ready_for_qa'], result['issues'])
        with self.assertRaises(DatabaseError):
            IlrReportingAuditEvent.objects.create(provider=self.provider, profile=self.profile,
                revision=candidate, event_seq=2, event_type='qa_verified', revision_state='qa_verified',
                snapshot_sha256=candidate.snapshot_sha256, actor=self.actor,
                reason='Direct SQL lacks QA bindings', metadata={})
        key = uuid.uuid4()
        event = decide_qa(self.profile.id, candidate_id=candidate.id,
            candidate_sha256=candidate.snapshot_sha256, decision='verified',
            reason='Synthetic reviewed compliance', request_key=key, actor='test:synthetic-reviewer')
        self.assertEqual(qa_state(self.profile.id)['status'], 'qa_verified')
        later_return_check = run_validation(self.profile.id, actor='test:synthetic-next-month')
        self.assertTrue(later_return_check['ready_for_qa'])
        self.assertEqual(qa_state(self.profile.id)['status'], 'qa_verified')
        self.assertEqual(IlrReportingRevision.objects.filter(profile=self.profile).count(), 1)
        self.assertEqual(decide_qa(self.profile.id, candidate_id=candidate.id,
            candidate_sha256=candidate.snapshot_sha256, decision='verified',
            reason='Synthetic reviewed compliance', request_key=key,
            actor='test:synthetic-reviewer').id, event.id)
        with self.assertRaises(DatabaseError):
            IlrReportingAuditEvent.objects.filter(pk=event.id).update(reason='Changed')
        correction = open_correction(self.profile.id, request_key=uuid.uuid4(),
            expected_candidate=candidate.id, actor=self.actor, reason='Synthetic later correction')
        self.assertEqual(qa_state(self.profile.id)['status'], 'qa_stale')
        with self.assertRaises(Phase4bError):
            decide_qa(self.profile.id, candidate_id=candidate.id,
                candidate_sha256=candidate.snapshot_sha256, decision='verified',
                reason='Duplicate review', request_key=uuid.uuid4(), actor=self.actor)
        self.assertEqual(correction.status, 'open')

    def test_phase6_optional_qa_export_is_revision_bound_and_audited(self):
        candidate = self._valid_qa_candidate()
        with self.assertRaises(Phase4bError):
            generate_diagnostic_xml(self.profile.id, candidate_id=candidate.id,
                candidate_sha256=candidate.snapshot_sha256, actor=self.actor,
                reason='Synthetic diagnostic review', request_key=uuid.uuid4())
        result = run_validation(self.profile.id, actor=self.actor)
        self.assertTrue(result['ready_for_qa'], result['issues'])
        with self.assertRaises(DatabaseError):
            IlrReportingAuditEvent.objects.create(provider=self.provider, profile=self.profile,
                revision=candidate, event_type='diagnostic_xml',
                snapshot_sha256=candidate.snapshot_sha256, artifact_sha256='a' * 64,
                actor=self.actor, reason='Bypass attempt', metadata={})
        self.assertFalse(IlrReportingAuditEvent.objects.filter(profile=self.profile,
            event_type='diagnostic_xml').exists())
        key = uuid.uuid4()
        xml = generate_diagnostic_xml(self.profile.id, candidate_id=candidate.id,
            candidate_sha256=candidate.snapshot_sha256, actor=self.actor,
            reason='Synthetic diagnostic review', request_key=key)
        self.assertIn('<LearningDelivery>', xml['xml'])
        self.assertTrue(xml['diagnostic_only'])
        self.assertFalse(xml['government_submission_ready'])
        self.assertEqual(generate_diagnostic_xml(self.profile.id, candidate_id=candidate.id,
            candidate_sha256=candidate.snapshot_sha256, actor=self.actor,
            reason='Synthetic diagnostic review', request_key=key)['artifact_sha256'],
            xml['artifact_sha256'])
        self.assertEqual(IlrReportingAuditEvent.objects.filter(profile=self.profile,
            event_type='diagnostic_xml').count(), 1)
        self.assertTrue(diagnostic_status(self.profile.id)['diagnostic_xml']['current_candidate'])
        with self.assertRaises(DatabaseError):
            IlrReportingAuditEvent.objects.filter(profile=self.profile,
                event_type='diagnostic_xml').update(reason='Tampered')
        open_correction(self.profile.id, request_key=uuid.uuid4(),
            expected_candidate=candidate.id, actor=self.actor, reason='Synthetic later draft')
        with self.assertRaises(Phase4bError):
            generate_diagnostic_xml(self.profile.id, candidate_id=candidate.id,
                candidate_sha256=candidate.snapshot_sha256, actor=self.actor,
                reason='Later diagnostic', request_key=uuid.uuid4())

    def test_phase6_required_human_qa_and_permission(self):
        policy = create_provider_config(self.provider.id, year='2026-27',
            effective_from='2026-08-02', reporting_scope={'human_qa_required': True},
            actor=self.actor, reason='Synthetic mandatory reviewer policy',
            request_key=uuid.uuid4())
        approve_provider_config(policy.id, expected_revision=policy.revision,
            actor=self.actor, reason='Synthetic policy approval', request_key=uuid.uuid4())
        candidate = self._valid_qa_candidate()
        run_validation(self.profile.id, actor=self.actor)
        self.assertFalse(diagnostic_status(self.profile.id)['diagnostic_export_eligible'])
        with self.assertRaises(Phase4bError):
            generate_diagnostic_xml(self.profile.id, candidate_id=candidate.id,
                candidate_sha256=candidate.snapshot_sha256, actor=self.actor,
                reason='Before QA', request_key=uuid.uuid4())
        decide_qa(self.profile.id, candidate_id=candidate.id,
            candidate_sha256=candidate.snapshot_sha256, decision='verified',
            reason='Synthetic reviewed candidate', request_key=uuid.uuid4(), actor=self.actor)
        self.assertTrue(diagnostic_status(self.profile.id)['diagnostic_export_eligible'])
        self.assertTrue(generate_diagnostic_xml(self.profile.id, candidate_id=candidate.id,
            candidate_sha256=candidate.snapshot_sha256, actor=self.actor,
            reason='After QA', request_key=uuid.uuid4())['diagnostic_only'])
        staff = SimpleNamespace(login_account=SimpleNamespace(role='staff'),
            user=SimpleNamespace(is_authenticated=True, is_superuser=False,
                has_perm=lambda permission: False))
        self.assertEqual(phase6_gate(staff, generate=True).status_code, 403)
        delegate = User.objects.create_user(username=f'xml-{uuid.uuid4().hex}')
        delegate.user_permissions.add(Permission.objects.get(codename='export_learner_ilr'))
        self.assertIsNone(phase6_gate(SimpleNamespace(login_account=staff.login_account,
            user=delegate), generate=True))

    def test_phase6_original_planned_date_requires_audited_admin_error(self):
        candidate = self._valid_qa_candidate()
        original = candidate.canonical_snapshot
        draft = open_correction(self.profile.id, request_key=uuid.uuid4(),
            expected_candidate=candidate.id, actor=self.actor,
            reason='Synthetic administrative date correction')
        aim = draft.changes['snapshot']['episodes'][0]['aims'][0]
        common = {'episode_id': draft.changes['snapshot']['episodes'][0]['episode_id'],
            'aim_id': aim['logical_aim_id'], 'record_id': None,
            'field': 'learning_start'}
        with self.assertRaises(Phase4bError):
            patch_correction_change(draft.id, change={'kind': 'aim_fields', **common,
                'value': {'fields': {'planned_end_date': '2027-10-01'}, 'basis': None}},
                expected_revision=draft.draft_revision, actor=self.actor,
                reason='Unexplained date change')
        patched = patch_correction_change(draft.id, change={'kind': 'aim_fields', **common,
            'value': {'fields': {'planned_end_date': '2027-10-01'},
                      'basis': 'administrative_error'}},
            expected_revision=draft.draft_revision, actor=self.actor,
            reason='Source plan entered incorrectly; synthetic document review')
        revised = seal_correction(draft.id, expected_revision=patched.draft_revision,
            expected_candidate=candidate.id, reviewed_source_digest=patched.source_digest,
            request_key=uuid.uuid4(), actor=self.actor,
            reason='Synthetic administrative correction seal')
        self.assertEqual(IlrReportingRevision.objects.get(pk=candidate.id).canonical_snapshot, original)
        self.assertIn('date_correction_evidence',
            IlrReportingAuditEvent.objects.get(revision=revised, event_type='sealed').metadata)

    def test_phase6_stale_source_and_explicit_rejection_block_optional_export(self):
        candidate = self._valid_qa_candidate()
        run_validation(self.profile.id, actor=self.actor)
        WizardPlr.objects.using('enrolment').filter(learner_id=self.learner.id).update(
            uln='1000000019')
        with self.assertRaises(Phase4bError):
            generate_diagnostic_xml(self.profile.id, candidate_id=candidate.id,
                candidate_sha256=candidate.snapshot_sha256, actor=self.actor,
                reason='Stale source', request_key=uuid.uuid4())
        WizardPlr.objects.using('enrolment').filter(learner_id=self.learner.id).update(
            uln='1000000000')
        run_validation(self.profile.id, actor=self.actor)
        decide_qa(self.profile.id, candidate_id=candidate.id,
            candidate_sha256=candidate.snapshot_sha256, decision='rejected',
            reason='Synthetic reviewer rejected candidate', request_key=uuid.uuid4(),
            actor=self.actor)
        with self.assertRaises(Phase4bError):
            generate_diagnostic_xml(self.profile.id, candidate_id=candidate.id,
                candidate_sha256=candidate.snapshot_sha256, actor=self.actor,
                reason='Rejected candidate', request_key=uuid.uuid4())
        self.assertFalse(IlrReportingAuditEvent.objects.filter(profile=self.profile,
            event_type='diagnostic_xml').exists())

    def test_phase6_sealed_base_aim_rejects_direct_mutation(self):
        candidate = self._valid_qa_candidate()
        run_validation(self.profile.id, actor=self.actor)
        with self.assertRaises(DatabaseError):
            IlrLearningDelivery.objects.filter(pk=self.programme_aim.id).update(
                learn_aim_ref='SYN003')
        self.assertTrue(generate_diagnostic_xml(self.profile.id,
            candidate_id=candidate.id, candidate_sha256=candidate.snapshot_sha256,
            actor=self.actor, reason='Synthetic protected base aim',
            request_key=uuid.uuid4())['diagnostic_only'])

    def test_phase5_qa_rejects_invalid_or_stale_source(self):
        candidate = self._seal()
        result = run_validation(self.profile.id, actor=self.actor)
        self.assertGreater(result['counts']['error'], 0)
        with self.assertRaises(Phase4bError):
            decide_qa(self.profile.id, candidate_id=candidate.id,
                candidate_sha256=candidate.snapshot_sha256, decision='verified',
                reason='Cannot verify invalid facts', request_key=uuid.uuid4(), actor=self.actor)
        event = decide_qa(self.profile.id, candidate_id=candidate.id,
            candidate_sha256=candidate.snapshot_sha256, decision='rejected',
            reason='Synthetic rule errors', request_key=uuid.uuid4(), actor=self.actor)
        self.assertEqual(event.event_type, 'qa_rejected')
        self.assertEqual(qa_state(self.profile.id)['status'], 'qa_rejected')

    def test_phase5_changed_uln_and_source_block_verification(self):
        candidate = self._valid_qa_candidate()
        WizardPlr.objects.using('enrolment').filter(learner_id=self.learner.id).update(uln='1000000019')
        result = run_validation(self.profile.id, actor=self.actor)
        self.assertFalse(result['ready_for_qa'])
        self.assertIn('source_changed', {row['code'] for row in result['issues']})
        with self.assertRaises(Phase4bError):
            decide_qa(self.profile.id, candidate_id=candidate.id,
                candidate_sha256=candidate.snapshot_sha256, decision='verified',
                reason='Stale source', request_key=uuid.uuid4(), actor=self.actor)

    def test_rpl_evidence_change_stales_validation(self):
        candidate = self._valid_qa_candidate()
        self.assertTrue(run_validation(self.profile.id, actor=self.actor)['ready_for_qa'])
        report = SuitabilityRplReport.objects.create(
            learner_kind='apprenticeship', learner_id=self.learner.id,
            context_key=f'synthetic-{uuid.uuid4().hex}',
            report_reference=f'SYN-RPL-{uuid.uuid4().hex}',
            source_snapshot_hash='a' * 64,
        )
        SuitabilityRplReduction.objects.create(
            report=report, module_id='synthetic-module', module_title='Synthetic module',
            planned_hours=200, reduced_hours=20, evidence='Synthetic RPL review',
        )
        result = run_validation(self.profile.id, actor=self.actor)
        self.assertIn('source_changed', {row['code'] for row in result['issues']})
        with self.assertRaises(Phase4bError):
            decide_qa(self.profile.id, candidate_id=candidate.id,
                candidate_sha256=candidate.snapshot_sha256, decision='verified',
                reason='RPL changed', request_key=uuid.uuid4(), actor=self.actor)

    def test_structured_correction_changes_preserve_identity_and_audit(self):
        draft = open_correction(self.profile.id, request_key=uuid.uuid4(),
            expected_candidate=None, actor=self.actor, reason='Synthetic structured edits')
        base = {'episode_id': str(self.episode.id), 'aim_id': str(self.programme_aim.id),
                'record_id': None, 'field': 'planned_end_date', 'value': '2027-10-01'}
        updated = patch_correction_change(draft.id, change={'kind': 'aim_field', **base},
            expected_revision=draft.draft_revision, actor=self.actor, reason='Reviewed planned end')
        self.assertEqual(updated.changes['snapshot']['episodes'][0]['aims'][0]['planned_end_date'], '2027-10-01')
        with self.assertRaises(Phase4bError):
            patch_correction_change(draft.id, change={'kind': 'aim_field', **base,
                'field': 'logical_aim_id', 'value': str(uuid.uuid4())},
                expected_revision=updated.draft_revision, actor=self.actor, reason='Forbidden identity change')
        with self.assertRaises(Phase4bError):
            patch_correction_change(draft.id, change={'kind': 'aim_field', **base},
                expected_revision=draft.draft_revision, actor=self.actor, reason='Stale form')
        self.assertGreater(IlrReportingAuditEvent.objects.filter(profile=self.profile,
            event_type='correction_updated').count(), 0)

    def test_phase5_reviewer_permission_is_separate_from_staff_edit(self):
        staff = SimpleNamespace(login_account=SimpleNamespace(role='staff'),
            user=SimpleNamespace(is_authenticated=True, is_superuser=False,
                has_perm=lambda permission: False))
        admin = SimpleNamespace(login_account=SimpleNamespace(role='admin'), user=staff.user)
        self.assertIsNone(phase5_gate(staff, reviewer=False))
        self.assertEqual(phase5_gate(staff, reviewer=True).status_code, 403)
        self.assertIsNone(phase5_gate(admin, reviewer=True))
        reviewer = User.objects.create_user(username=f'qa-{uuid.uuid4().hex}')
        reviewer.user_permissions.add(Permission.objects.get(codename='verify_learner_ilr'))
        delegated = SimpleNamespace(login_account=staff.login_account, user=reviewer)
        self.assertIsNone(phase5_gate(delegated, reviewer=True))

    def test_concurrent_qa_and_correction_cannot_leave_current_approval(self):
        candidate = self._valid_qa_candidate()
        run_validation(self.profile.id, actor=self.actor)
        def review():
            try:
                return decide_qa(self.profile.id, candidate_id=candidate.id,
                    candidate_sha256=candidate.snapshot_sha256, decision='verified',
                    reason='Synthetic concurrent review', request_key=uuid.uuid4(),
                    actor='test:synthetic-reviewer').event_type
            except Phase4bError:
                return 'blocked'
            finally:
                connections.close_all()
        def correct():
            try:
                return open_correction(self.profile.id, request_key=uuid.uuid4(),
                    expected_candidate=candidate.id, actor=self.actor,
                    reason='Synthetic concurrent correction').status
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            review_future = pool.submit(review)
            correction_future = pool.submit(correct)
            review_result, correction_result = review_future.result(), correction_future.result()
        self.assertEqual(correction_result, 'open')
        self.assertIn(review_result, {'qa_verified', 'blocked'})
        self.assertEqual(qa_state(self.profile.id)['status'], 'qa_stale')

    def test_structured_transfer_allocates_new_episode_and_aim(self):
        first = self._valid_qa_candidate()
        draft = open_correction(self.profile.id, request_key=uuid.uuid4(),
            expected_candidate=first.id, actor=self.actor, reason='Synthetic structured transfer')
        def change(kind, episode_id, field, value, revision):
            return patch_correction_change(draft.id, change={
                'kind': kind, 'episode_id': episode_id, 'aim_id': None,
                'record_id': None, 'field': field, 'value': value},
                expected_revision=revision, actor=self.actor, reason='Reviewed synthetic transfer')
        changed = change('episode_add', None, 'episodes', {
            'mode': 'transfer', 'predecessor_id': str(self.episode.id),
            'learning_start_date': '2027-01-01'}, draft.draft_revision)
        new_episode = changed.changes['snapshot']['episodes'][-1]['episode_id']
        changed = change('aim_add', new_episode, 'aims', {
            'aim_type': '1', 'learn_aim_ref': 'ZPROG001', 'parent_id': None,
            'start_date': '2027-01-01', 'planned_end_date': '2028-01-01',
            'funding_model': '36', 'programme_type': '25', 'standard_code': '1'},
            changed.draft_revision)
        changed = change('episode_continuing', new_episode, 'continuing_component_ids',
            [str(self.component_aim.id)], changed.draft_revision)
        second = seal_correction(draft.id, expected_revision=changed.draft_revision,
            expected_candidate=first.id, reviewed_source_digest=changed.source_digest,
            request_key=uuid.uuid4(), actor=self.actor, reason='Synthetic structured transfer seal')
        snapshot = json.loads(second.canonical_snapshot)
        self.assertEqual(len(snapshot['episodes']), 2)
        self.assertEqual(snapshot['episodes'][1]['continuing_component_ids'], [str(self.component_aim.id)])
        self.assertEqual(len(snapshot['episodes'][1]['aims']), 1)

    def test_new_reference_admin_and_immutable_whole_learner_revision(self):
        self.assertEqual(IlrLearnerReference.objects.get(learner_id=self.learner.id).value,
                         self.learner.reference_number)
        row, revision_number = save_admin_record(self.profile.id, kind='monitoring', record_id=None,
            values={'occurrence': 'A', 'value': 'TEST', 'source': 'staff_confirmed',
                    'evidence': 'Synthetic evidence'}, expected_revision=1,
            actor=self.actor, reason='Synthetic Admin value')
        self.assertEqual(revision_number, 2)
        first = self._seal()
        snapshot = json.loads(first.canonical_snapshot)
        self.assertEqual(len(snapshot['episodes']), 1)
        self.assertEqual(len(snapshot['episodes'][0]['aims']), 2)
        self.assertEqual(snapshot['provider_learner_monitoring_records'][0]['value'], 'TEST')
        with self.assertRaises(DatabaseError):
            with connection.cursor() as cursor:
                cursor.execute('UPDATE public.ilr_reporting_revision SET reason = %s WHERE id = %s',
                               ['tamper', str(first.id)])
        with self.assertRaises(DatabaseError):
            with connection.cursor() as cursor:
                cursor.execute('UPDATE public.ilr_learning_delivery SET learn_aim_ref = %s WHERE id = %s',
                               ['TAMPER', str(self.component_aim.id)])
        with self.assertRaises(DatabaseError):
            with connection.cursor() as cursor:
                cursor.execute('DELETE FROM public.ilr_reporting_audit_event WHERE revision_id = %s', [str(first.id)])
        self.assertEqual(IlrReportingAuditEvent.objects.filter(revision=first, event_type='sealed').count(), 1)

    def test_correction_updates_whole_snapshot_and_stale_draft_fails(self):
        first = self._seal()
        draft = open_correction(self.profile.id, request_key=uuid.uuid4(),
            expected_candidate=first.id, actor=self.actor, reason='Synthetic employment change')
        snapshot = draft.changes['snapshot']
        snapshot['employment_records'] = [{'id': 'employment:2026-12-12',
            'dateStatusApplies': '2026-12-12', 'employmentStatusCode': '10'}]
        updated = patch_correction(draft.id, snapshot=snapshot, expected_revision=1,
            actor=self.actor, reason='Reviewed synthetic employment evidence')
        with self.assertRaises(Phase4bError):
            patch_correction(draft.id, snapshot=snapshot, expected_revision=1,
                actor=self.actor, reason='Stale concurrent edit')
        second = seal_correction(draft.id, expected_revision=updated.draft_revision,
            expected_candidate=first.id, reviewed_source_digest=updated.source_digest,
            request_key=uuid.uuid4(), actor=self.actor, reason='Reviewed second candidate')
        self.assertEqual(second.number, 2)
        self.assertEqual(len(json.loads(second.canonical_snapshot)['episodes'][0]['aims']), 2)
        self.assertEqual(json.loads(first.canonical_snapshot)['employment_records'], [])

    def test_changed_source_requires_explicit_reconciliation(self):
        first = self._seal()
        draft = open_correction(self.profile.id, request_key=uuid.uuid4(),
            expected_candidate=first.id, actor=self.actor, reason='Synthetic source review')
        ExtendedIlr.objects.using('enrolment').create(
            learner_kind='apprenticeship', learner_id=self.learner.id,
            wizard_draft={HISTORY_KEY: [{
                'employmentStatus': 'Not known / not provided',
                'dateStatusApplies': '2026-12-12', 'agreementIdentifier': '',
            }]},
        )
        with self.assertRaisesRegex(Phase4bError, 'sources changed|Learner sources changed'):
            seal_correction(draft.id, expected_revision=1, expected_candidate=first.id,
                reviewed_source_digest=draft.source_digest, request_key=uuid.uuid4(),
                actor=self.actor, reason='Stale source')
        preview = source_reconciliation_preview(draft.id)
        updated = reconcile_correction_sources(draft.id, expected_revision=1,
            reviewed_source_digest=preview['source_digest'],
            decisions={field: 'accept_source' for field in ('employment_records', 'health_records', 'prior_attainment', 'learner.uln', 'learner.fields')},
            actor=self.actor, reason='Reviewed synthetic dated employment source')
        second = seal_correction(draft.id, expected_revision=updated.draft_revision,
            expected_candidate=first.id, reviewed_source_digest=updated.source_digest,
            request_key=uuid.uuid4(), actor=self.actor, reason='Source reconciled whole learner')
        self.assertEqual(json.loads(second.canonical_snapshot)['employment_records'][0]['employmentStatusCode'], '98')

    def test_transfer_allocates_new_aims_and_links_continuing_component_once(self):
        first = self._seal()
        draft = open_correction(self.profile.id, request_key=uuid.uuid4(),
            expected_candidate=first.id, actor=self.actor, reason='Synthetic transfer evidence')
        snapshot = draft.changes['snapshot']
        old = snapshot['episodes'][0]
        programme_key, component_key = 'temp:programme', 'temp:component'
        snapshot['episodes'].append({
            'episode_id': 'temp:transfer', 'episode_number': 0,
            'transfer_of_id': old['episode_id'], 'restart_of_id': None,
            'continuing_component_ids': [str(self.component_aim.id)],
            'fields': {'learning_start_date': '2026-12-12'},
            'aims': [
                {'logical_aim_id': programme_key, 'aim_type': '1', 'parent_id': None,
                 'aim_seq_number': 0, 'start_date': '2026-12-12'},
                {'logical_aim_id': component_key, 'aim_type': '3', 'parent_id': programme_key,
                 'aim_seq_number': 0, 'start_date': '2026-12-12'},
            ],
        })
        updated = patch_correction(draft.id, snapshot=snapshot, expected_revision=1,
            actor=self.actor, reason='Reviewed synthetic transfer')
        second = seal_correction(draft.id, expected_revision=updated.draft_revision,
            expected_candidate=first.id, reviewed_source_digest=updated.source_digest,
            request_key=uuid.uuid4(), actor=self.actor, reason='Synthetic transfer candidate')
        current = json.loads(second.canonical_snapshot)
        self.assertEqual(len(current['episodes']), 2)
        self.assertEqual(len(IlrLogicalAim.objects.filter(learner_id=self.learner.id)), 4)
        self.assertEqual(current['episodes'][1]['continuing_component_ids'], [str(self.component_aim.id)])
        self.assertEqual(sum(1 for ep in current['episodes'] for aim in ep['aims']
                             if aim['logical_aim_id'] == str(self.component_aim.id)), 1)

    def test_agreed_break_restart_closes_old_aims_and_allocates_new_ones(self):
        first = self._seal()
        draft = open_correction(self.profile.id, request_key=uuid.uuid4(),
            expected_candidate=first.id, actor=self.actor, reason='Synthetic agreed break')
        snapshot = draft.changes['snapshot']
        old = snapshot['episodes'][0]
        for aim in old['aims']:
            aim['completion_status'] = '6'
            aim['actual_end_date'] = '2026-11-30'
        snapshot['episodes'].append({
            'episode_id': 'temp:restart', 'episode_number': 0,
            'restart_of_id': old['episode_id'], 'transfer_of_id': None,
            'continuing_component_ids': [], 'fields': {'learning_start_date': '2026-12-12'},
            'aims': [
                {'logical_aim_id': 'temp:restart-programme', 'aim_type': '1',
                 'parent_id': None, 'aim_seq_number': 0, 'start_date': '2026-12-12',
                 'planned_end_date': '2027-12-12',
                 'fam_records': [{'id': 'synthetic-res1', 'type': 'RES', 'code': '1'}]},
                {'logical_aim_id': 'temp:restart-component', 'aim_type': '3',
                 'parent_id': 'temp:restart-programme', 'aim_seq_number': 0,
                 'start_date': '2026-12-12', 'planned_end_date': '2027-12-12'},
            ],
        })
        updated = patch_correction(draft.id, snapshot=snapshot, expected_revision=1,
            actor=self.actor, reason='Reviewed synthetic agreed break evidence')
        second = seal_correction(draft.id, expected_revision=updated.draft_revision,
            expected_candidate=first.id, reviewed_source_digest=updated.source_digest,
            request_key=uuid.uuid4(), actor=self.actor, reason='Synthetic restart candidate')
        current = json.loads(second.canonical_snapshot)
        self.assertEqual(len(current['episodes']), 2)
        self.assertEqual(len(IlrLogicalAim.objects.filter(learner_id=self.learner.id)), 4)
        self.assertEqual(current['episodes'][0]['aims'][0]['completion_status'], '6')

    def test_profile_request_key_replays_same_scope_only(self):
        key = uuid.uuid4()
        # The setup profile predates the request-key API, so use a second
        # synthetic collection year only to exercise the idempotency boundary.
        other_year = '2025-26'
        IlrProviderReportingConfig.objects.create(
            provider=self.provider, collection_year=other_year, version=1,
            effective_from=date(2025, 8, 1), status='approved',
            approved_by=self.actor, approved_at=timezone.now(), created_by=self.actor)
        first = create_profile(self.learner.id, provider_id=self.provider.id,
            year=other_year, reporting_date='2025-12-12', actor=self.actor,
            reason='Synthetic previous-year profile', request_key=key)
        again = create_profile(self.learner.id, provider_id=self.provider.id,
            year=other_year, reporting_date='2025-12-12', actor=self.actor,
            reason='Synthetic previous-year profile', request_key=key)
        self.assertEqual(first.id, again.id)
        with self.assertRaises(Phase4bError):
            create_profile(self.learner.id, provider_id=self.provider.id,
                year=other_year, reporting_date='2025-12-12', actor=self.actor,
                reason='Changed request payload', request_key=key)

    def test_direct_sql_rejects_noncanonical_revision_and_identity_reparent(self):
        first = self._seal()
        clone = {field.name: getattr(first, field.name) for field in IlrReportingRevision._meta.fields
                 if field.name not in {'id', 'created_at'}}
        clone['number'] = 2
        clone['base_revision_id'] = first.id
        clone['request_key'] = uuid.uuid4()
        clone['canonical_snapshot'] = first.canonical_snapshot.replace('"provider":', '"provider": ')
        clone['snapshot_sha256'] = __import__('hashlib').sha256(clone['canonical_snapshot'].encode()).hexdigest()
        with self.assertRaises(DatabaseError):
            IlrReportingRevision.objects.create(**clone)
        with self.assertRaises(DatabaseError):
            with connection.cursor() as cursor:
                cursor.execute('UPDATE public.ilr_logical_aim SET learner_uuid = %s WHERE base_aim_id = %s',
                               [str(uuid.uuid4()), str(self.component_aim.id)])
        with self.assertRaises(DatabaseError):
            with connection.cursor() as cursor:
                cursor.execute('UPDATE enrolment."Created_users" SET uuid = %s WHERE id = %s',
                               [str(uuid.uuid4()), self.learner.id])

    def test_batch_intent_precedence_and_append_only_history(self):
        self._seal()
        broad = decide_batch(self.profile.id, decision='exclude', reason='Synthetic discretionary exclusion',
                             request_key=uuid.uuid4(), actor=self.actor)
        precise = decide_batch(self.profile.id, episode_id=self.episode.id,
            aim_id=self.component_aim.id, decision='include',
            reason='Synthetic component inclusion', request_key=uuid.uuid4(), actor=self.actor)
        preview = batch_preview(self.profile.id)
        by_id = {row['aim_id']: row for row in preview['items']}
        self.assertEqual(by_id[str(self.programme_aim.id)]['decision'], 'exclude')
        self.assertEqual(by_id[str(self.component_aim.id)]['decision'], 'include')
        self.assertFalse(preview['official_obligations_verified'])
        with self.assertRaises(DatabaseError):
            with connection.cursor() as cursor:
                cursor.execute('DELETE FROM public.ilr_batch_decision WHERE id = %s', [str(broad.id)])

    def test_approved_provider_config_version_implicitly_supersedes_open_end(self):
        draft = create_provider_config(self.provider.id, year='2026-27',
            effective_from='2026-12-13', reporting_scope={'fm36': True},
            he_applicability='not_applicable', actor=self.actor,
            reason='Synthetic future provider version', request_key=uuid.uuid4())
        approved = approve_provider_config(draft.id, expected_revision=1,
            actor=self.actor, reason='Reviewed synthetic provider version',
            request_key=uuid.uuid4())
        self.assertEqual(_approved_config(self.provider, '2026-27', date(2026, 12, 12)).id,
                         self.config.id)
        self.assertEqual(_approved_config(self.provider, '2026-27', date(2026, 12, 14)).id,
                         approved.id)
        with self.assertRaises(DatabaseError):
            with connection.cursor() as cursor:
                cursor.execute('UPDATE public.ilr_provider_reporting_config SET reporting_scope = %s::jsonb WHERE id = %s',
                               ['{}', str(approved.id)])

    def test_concurrent_corrections_share_one_profile_workspace(self):
        first = self._seal()
        def open_one(index):
            try:
                return open_correction(self.profile.id, request_key=uuid.uuid4(),
                    expected_candidate=first.id, actor=f'test:editor-{index}',
                    reason=f'Synthetic episode {index} correction').id
            except Phase4bError as exc:
                return exc.code
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(open_one, (1, 2)))
        self.assertEqual(sum(isinstance(value, uuid.UUID) for value in results), 1)
        self.assertIn('draft_exists', results)
        self.assertEqual(IlrCorrectionDraft.objects.filter(profile=self.profile, status='open').count(), 1)
