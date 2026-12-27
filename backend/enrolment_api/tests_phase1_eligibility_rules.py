"""Phase 1 validation and source ownership without shared-database writes."""
from unittest.mock import patch

from django.test import SimpleTestCase

from enrolment_api.eligibility_form import clean_application
from enrolment_api.eligibility_answer_policy import accept, display
from enrolment_api.extended_ilr_validation import validate_next_of_kin_email
from enrolment_api.ilr_health import validate_ilr_additions
from enrolment_api.cv_job_documents import missing_gcse_evidence
from enrolment_api.tests_eligibility_form import application


class EligibilityFormRules(SimpleTestCase):
    def test_phone_has_same_digit_count_and_format_as_wizard(self):
        for number in ('07123 456789', '+44 (0) 1234 567890'):
            _, errors = clean_application(application(phoneNumber=number))
            self.assertNotIn('phoneNumber', errors)
        for number in ('123456789', 'abc1234567890', '1234567890123456'):
            _, errors = clean_application(application(phoneNumber=number))
            self.assertIn('phoneNumber', errors)

    def test_positive_residence_question_is_independent(self):
        row, errors = clean_application(application(residentPrev3Years=False,
                                                     yearsInUk='2', residenceForFullTimeEducation=True))
        self.assertEqual(errors, {})
        self.assertIs(row['resident_prev_3_years'], False)
        self.assertIs(row['residence_for_full_time_education'], True)
        self.assertIsNone(row['residence_not_for_education'])


class IlrRules(SimpleTestCase):
    def test_nino_is_required_at_signing_and_four_sex_values_are_retained(self):
        for sex in ('Male', 'Female', 'Other', 'Prefer not to say'):
            validate_ilr_additions({'niNumber': 'AB123456C', 'legalSex': sex}, finalise=True)
        with self.assertRaisesRegex(ValueError, 'National Insurance number'):
            validate_ilr_additions({'niNumber': ' ', 'niApplied': True}, finalise=True)

    def test_emergency_contact_cannot_use_learner_email(self):
        with self.assertRaisesRegex(ValueError, 'Emergency contact email'):
            validate_next_of_kin_email({'nextOfKin': {'email': ' STUDENT@example.com '}}, 'student@EXAMPLE.com')
        validate_next_of_kin_email({'nextOfKin': {'email': 'contact@example.com'}}, 'student@example.com')

    @patch('enrolment_api.cv_job_documents.WizardCvJob.objects.filter')
    def test_gcse_requires_saved_approved_upload_per_subject(self, rows):
        rows.return_value.first.return_value.documents = [
            {'id': '1', 'docKind': 'gcse-english', 'path': 'approved/english.pdf'},
            {'id': '2', 'docKind': 'gcse-maths'},  # selected but not approved
        ]
        self.assertEqual(missing_gcse_evidence('apprenticeship', 9,
            {'gcseEnglish': True, 'gcseMaths': True}), ['Maths'])
        self.assertEqual(missing_gcse_evidence('apprenticeship', 9,
            {'gcseEnglish': False, 'gcseMaths': False}), [])


class AnswerOwnership(SimpleTestCase):
    SOURCE = {'_sourceAnswers': {'eligibility': {'residentPrev3Years': False},
        'additionalInformation': {'residenceForFullTimeEducation': True},
        'declarations': {'atLeast50PercentEngland': False}}}

    def test_prefill_preserves_false_and_does_not_invert_legacy_answers(self):
        historical = {'additionalInformation': {'residenceNotForFullTimeEducation': 'Yes'},
                      'declarations': {'over50PercentEngland': True}}
        current = display(historical, self.SOURCE, [])
        self.assertIs(current['additionalInformation']['residenceForFullTimeEducation'], True)
        self.assertEqual(current['additionalInformation']['residenceNotForFullTimeEducation'], 'Yes')
        self.assertIs(current['declarations']['atLeast50PercentEngland'], False)
        self.assertIs(current['declarations']['over50PercentEngland'], True)

    def test_unchanged_stale_value_is_restored_but_forged_change_is_rejected(self):
        old = {'eligibility': {'residentPrev3Years': True}}
        canonical, history, changed = accept(old, old, self.SOURCE, [], admin=False, actor=1)
        self.assertIs(canonical['eligibility']['residentPrev3Years'], False)
        self.assertEqual(history, [])
        self.assertFalse(changed)
        with self.assertRaisesRegex(ValueError, 'protected'):
            accept({'eligibility': {'residentPrev3Years': 'No'}}, old, self.SOURCE, [], admin=False, actor=1)

    def test_missing_q5_is_admin_only_and_correction_is_audited(self):
        missing = {'_sourceAnswers': {'eligibility': {'residentPrev3Years': False}}}
        with self.assertRaisesRegex(ValueError, 'protected'):
            accept({'additionalInformation': {'residenceForFullTimeEducation': True}}, {}, missing,
                   [], admin=False, actor=1)
        corrected, history, changed = accept(
            {'additionalInformation': {'residenceForFullTimeEducation': False}}, {}, missing,
            [], admin=True, actor=8)
        self.assertFalse(corrected['additionalInformation']['residenceForFullTimeEducation'])
        self.assertTrue(changed)
        self.assertEqual(history[0]['actorId'], '8')

    def test_signed_answers_keep_their_snapshot_and_reject_learner_changes(self):
        original = {'eligibility': {'residentPrev3Years': False}}
        self.assertEqual(display(original, self.SOURCE, [], signed=True), original)
        with self.assertRaisesRegex(ValueError, 'read-only'):
            accept({'eligibility': {'residentPrev3Years': True}}, original, self.SOURCE, [],
                   admin=False, actor=1, signed=True)
        corrected, history, changed = accept(
            {'eligibility': {'residentPrev3Years': True}}, original, self.SOURCE, [],
            admin=True, actor=8, signed=True)
        self.assertTrue(changed)
        self.assertIs(corrected['eligibility']['residentPrev3Years'], True)
        self.assertEqual(history[0]['changes']['eligibility.residentPrev3Years']['before'], False)
