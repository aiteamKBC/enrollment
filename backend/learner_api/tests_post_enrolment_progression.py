"""Status gates against isolated learner and report rows; no shared data."""
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase

from programme_suitability.models import Assessment, SuitabilityRplReport
from .learner_progression import advance_learner, compliance_document_state
from .learning_plan import _fully_signed
from .models import EnrolmentUser, LearnerProfile


class PostEnrolmentProgressionTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.learner = EnrolmentUser.all_learners.using('default').create(
            learner_type='apprenticeship', programme_status='Onboarding',
            onboarding_status='Submitted', learner_start_date='2027-02-01',
            learner_end_date='2028-01-31',
        )
        self.profile = LearnerProfile.objects.using('default').create(
            enrolment_id=self.learner.pk, full_name='Synthetic learner',
            email=f'progression-{self.learner.pk}@example.invalid',
            programme_status='Onboarding',
        )
        self.report = SuitabilityRplReport.objects.using('default').create(
            learner_kind='apprenticeship', learner_id=self.learner.pk,
            context_key=f'progression-{self.learner.pk}',
            report_reference=f'TEST-{self.learner.pk}', source_snapshot_hash='synthetic',
            status=SuitabilityRplReport.STATUS_DRAFT,
            suitability_outcome=SuitabilityRplReport.SUITABILITY_SUITABLE,
        )
        self.assessment = Assessment.objects.using('default').create(
            learner_id=self.learner.pk, learner_kind='apprenticeship',
            configuration_version=1, configuration={}, pathway='standard',
            review={},
        )

    def approve(self):
        self.report.status = SuitabilityRplReport.STATUS_FINALISED
        self.report.save(update_fields=['status'])
        self.assessment.review = {**self.assessment.review, 'trainingPlanApproval': {
            'status': 'approved', 'reportId': self.report.pk}}
        self.assessment.save(update_fields=['review'])

    def confirm_dates(self):
        self.assessment.review = {**self.assessment.review, 'programmeDatesApproval': {
            'status': 'approved', 'startDate': '2027-02-01', 'endDate': '2028-01-31'}}
        self.assessment.save(update_fields=['review'])

    @patch('learner_api.learner_progression.delivery_signatures_complete', return_value=False)
    def test_both_orders_require_final_report_and_official_dates(self, _signatures):
        self.assertIsNone(advance_learner(self.learner))
        self.confirm_dates()
        self.assertIsNone(advance_learner(self.learner))
        self.approve()
        self.assertEqual(advance_learner(self.learner), 'Ready to enrol')
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.programme_status, 'Ready to enrol')
        self.assertIsNone(advance_learner(self.learner))

    @patch('learner_api.learner_progression.delivery_signatures_complete', return_value=False)
    def test_approval_first_stays_onboarding_until_date_confirmation(self, _signatures):
        self.approve()
        self.assertIsNone(advance_learner(self.learner))
        self.confirm_dates()
        self.assertEqual(advance_learner(self.learner), 'Ready to enrol')

    @patch('learner_api.learner_progression.delivery_signatures_complete', return_value=False)
    def test_draft_or_ai_output_alone_never_promotes(self, _signatures):
        self.confirm_dates()
        self.assessment.review['trainingPlanApproval'] = {
            'status': 'approved', 'reportId': self.report.pk}
        self.assessment.save(update_fields=['review'])
        self.assertIsNone(advance_learner(self.learner))
        self.report.status = SuitabilityRplReport.STATUS_FINALISED
        self.report.suitability_outcome = SuitabilityRplReport.SUITABILITY_UNSUITABLE
        self.report.save(update_fields=['status', 'suitability_outcome'])
        self.assertIsNone(advance_learner(self.learner))

    @patch('learner_api.learner_progression.delivery_signatures_complete')
    def test_signatures_promote_once_after_ready(self, signatures):
        self.approve()
        self.confirm_dates()
        signatures.return_value = False
        self.assertEqual(advance_learner(self.learner), 'Ready to enrol')
        self.assertIsNone(advance_learner(self.learner))
        signatures.return_value = True
        self.assertEqual(advance_learner(self.learner), 'Delivery')
        self.assertIsNone(advance_learner(self.learner))
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.programme_status, 'Delivery')

    @patch('learner_api.learner_progression.delivery_signatures_complete', return_value=False)
    def test_date_change_invalidates_approval_marker(self, _signatures):
        self.approve()
        self.confirm_dates()
        self.learner.learner_start_date = '2027-02-02'
        self.learner.save(update_fields=['learner_start_date'])
        self.assertIsNone(advance_learner(self.learner))

    @patch('learner_api.review_form.employer_signature_required', return_value=True)
    @patch('enrolment_api.document_templates.revisions.current_signoff')
    def test_review_requires_employer_and_current_revision_signatures(self, signoff, _employer):
        review = SimpleNamespace(review_type='training-plan', form_completed=True,
            learner_signature='learner', admin_signature='admin', employer_signature='')
        signoff.return_value = None
        self.assertFalse(_fully_signed(review))
        review.employer_signature = 'employer'
        signoff.return_value = {'fullySigned': False}
        self.assertFalse(_fully_signed(review))
        signoff.return_value = {'fullySigned': True}
        self.assertTrue(_fully_signed(review))
        review.learner_signature = ''  # A current sign-again revision has its own signatures.
        self.assertTrue(_fully_signed(review))

    @patch('enrolment_api.document_templates.revisions.current_signoff')
    def test_obsolete_document_signature_does_not_count(self, signoff):
        document = SimpleNamespace(fully_signed=True)
        model = SimpleNamespace(STATUS_ACTIVE='active', objects=SimpleNamespace(
            filter=lambda **_kwargs: SimpleNamespace(first=lambda: document)))
        with patch('learner_api.learner_progression.COMPLIANCE_DOCUMENT_MODELS', (('ilr', model),)):
            signoff.return_value = {'fullySigned': False}
            self.assertEqual(compliance_document_state('apprenticeship', self.learner.pk), {'ilr': False})
            signoff.return_value = {'fullySigned': True}
            self.assertEqual(compliance_document_state('apprenticeship', self.learner.pk), {'ilr': True})
