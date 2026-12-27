"""No database or external services: explicit ILR finalisation contract tests."""
import json
import os
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.db import DatabaseError
from django.test import RequestFactory, SimpleTestCase

from . import extended_ilr
from .ilr_finalisation import legacy_review_required, signed_snapshot, validate_finalisation, validate_correction_signature


PERSONAL = {
    'firstName': 'Test', 'lastName': 'Learner', 'email': 'learner@example.test',
    'title': 'Ms', 'currentPostcode': 'CT1 1AA', 'country': 'United Kingdom',
    'addressLine1': '1 High Street', 'addressLine3': 'Canterbury', 'phone': '07123456789',
    'signature': 'data:image/png;base64,TEST',
    'signatureDeclaration': {
        'text': 'I certify that the information contained on this form is correct\n'
                'By signing, I confirm the ILR accuracy declaration and authorise this signature to be used on my enrolment paperwork.',
        'confirmedAt': '2026-11-04T12:00:00Z',
    },
}
DETAILS = {
    'yearsAtAddress': 3, 'pronouns': 'she/her',
    'legalSex': 'Female', 'ethnicity': 'Irish', 'longTermDisability': False,
    'niNumber': 'AB 12 34 56 C', 'niApplied': None, 'workingHoursPerWeek': '37.5',
    'highestQualification': 'Full level 3', 'employmentStatus': 'In paid employment',
    'employmentStartDate': '2024-01-15', 'jobTitle': 'Marketing Assistant', 'selfEmployed': False,
    'fullTimeEducation': False, 'stateBenefits': 'None',
}
SNAPSHOT = {'personalDetails': PERSONAL, 'ilrDetails': DETAILS,
            'finalisedAt': '2026-11-04T12:00:00Z', 'ilrCustom': {}}


class FinalisationValidationTests(SimpleTestCase):
    def setUp(self):
        self.learner = SimpleNamespace(title='Ms', current_postcode='CT1 1AA', date_of_birth='1991-06-12')

    def check(self, draft):
        with patch('enrolment_api.ilr_finalisation.read_current', return_value=None), \
                patch('enrolment_api.ilr_finalisation.connections') as connections:
            connections.__getitem__.return_value.cursor.return_value.__enter__.return_value = MagicMock()
            return validate_finalisation(draft, self.learner)

    def test_complete_and_explicitly_confirmed(self):
        self.check({'personalDetails': PERSONAL, 'ilrDetails': DETAILS})

    def test_support_details_are_optional_for_a_disclosed_condition(self):
        self.check({'personalDetails': PERSONAL, 'ilrDetails': {**DETAILS, 'longTermDisability': True,
                   'healthConditionCodes': ['12'], 'primaryHealthConditionCode': '12', 'additionalSupportDetails': ''}})

    def test_missing_date_of_birth_blocks_signing_until_entered(self):
        self.learner.date_of_birth = ''
        with self.assertRaisesMessage(ValueError, 'Date of birth'):
            self.check({'personalDetails': PERSONAL, 'ilrDetails': DETAILS})
        self.check({'personalDetails': {**PERSONAL, 'dob': '1991-06-12'}, 'ilrDetails': DETAILS})
        with self.assertRaisesMessage(ValueError, 'valid date of birth'):
            self.check({'personalDetails': {**PERSONAL, 'dob': '1991-02-30'}, 'ilrDetails': DETAILS})

    def test_postcode_is_still_required_before_signing(self):
        self.learner.current_postcode = ''
        with self.assertRaisesMessage(ValueError, 'Current postcode'):
            self.check({'personalDetails': {**PERSONAL, 'currentPostcode': ''}, 'ilrDetails': DETAILS})

    def test_missing_identity_is_required_in_ilr_after_the_old_step_is_retired(self):
        for key, label in (('firstName', 'Given names'), ('lastName', 'Family name'), ('email', 'Email')):
            with self.subTest(key=key), self.assertRaisesMessage(ValueError, label):
                self.check({'personalDetails': {**PERSONAL, key: ''}, 'ilrDetails': DETAILS})

    def test_each_visible_ilr_answer_is_required_before_signing(self):
        cases = [
            ({'yearsAtAddress': None}, 'How long'),
            ({'jobTitle': ''}, 'Job title'),
            ({'selfEmployed': None}, 'self employed'),
            ({'stateBenefits': ''}, 'State benefits'),
            ({'fullTimeEducation': True, 'expectedLeavingDate': ''}, 'Expected leaving date'),
            ({'stateBenefits': 'Universal Credit', 'benefitClaimBasis': ''}, 'Benefit claim basis'),
            ({'employmentStatus': 'Not in paid employment, looking for work and available to start work',
              'workingHoursPerWeek': '', 'lengthOfUnemployment': ''}, 'Length of unemployment'),
            ({'employmentStatus': 'Not in paid employment, looking for work and available to start work',
              'workingHoursPerWeek': '', 'lengthOfUnemployment': 'Learner has been unemployed for less than 6 months',
              'volunteers': None}, 'Do you volunteer?'),
        ]
        for changes, label in cases:
            with self.subTest(label=label), self.assertRaisesMessage(ValueError, label):
                self.check({'personalDetails': PERSONAL, 'ilrDetails': {**DETAILS, **changes}})

    def test_residential_and_contact_answers_are_required(self):
        for key, label in [('country', 'Country of residence'), ('addressLine1', 'Address line 1'),
                           ('addressLine3', 'Address line 3'),
                           ('phone', 'Telephone number')]:
            with self.subTest(key=key), self.assertRaisesMessage(ValueError, label):
                self.check({'personalDetails': {**PERSONAL, key: ''}, 'ilrDetails': DETAILS})

    def test_optional_address_lines_do_not_block_finalisation(self):
        self.check({'personalDetails': {**PERSONAL, 'addressLine2': '', 'addressLine4': ''}, 'ilrDetails': DETAILS})

    def test_explicitly_cleared_town_blocks_even_if_old_record_had_one(self):
        self.learner.address_line_3 = 'Canterbury'
        with self.assertRaisesMessage(ValueError, 'Address line 3'):
            self.check({'personalDetails': {**PERSONAL, 'addressLine3': ''}, 'ilrDetails': DETAILS})
        without_draft_town = {key: value for key, value in PERSONAL.items() if key != 'addressLine3'}
        self.check({'personalDetails': without_draft_town, 'ilrDetails': DETAILS})

    def test_pronouns_remain_optional(self):
        self.check({'personalDetails': PERSONAL, 'ilrDetails': {**DETAILS, 'pronouns': ''}})

    def test_correction_requires_a_fresh_dated_declaration(self):
        previous = {**SNAPSHOT, 'correctionPending': {'startedAt': '2026-12-12T12:00:00Z'}}
        for value in ('2026-11-04T12:00:00Z', '', 'invalid', '2026-02-31T12:00:00Z', '2026-12-12T12:01:00'):
            with self.subTest(value=value), self.assertRaisesMessage(ValueError, 'Sign the corrected ILR again'):
                validate_correction_signature({'personalDetails': {'signatureDeclaration': {'confirmedAt': value}}}, previous)
        validate_correction_signature({'personalDetails': {'signatureDeclaration': {'confirmedAt': '2026-12-12T12:01:00Z'}}}, previous)

    def test_explicit_blanks_cannot_fall_back_to_a_previous_profile_value(self):
        for key in ('title', 'dob', 'currentPostcode'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check({'personalDetails': {**PERSONAL, key: ''}, 'ilrDetails': DETAILS})

    def test_invalid_years_at_address_are_not_completion(self):
        for years in (-1, 121, True, '3', float('nan')):
            with self.subTest(years=years), self.assertRaisesMessage(ValueError, 'How long'):
                self.check({'personalDetails': PERSONAL, 'ilrDetails': {**DETAILS, 'yearsAtAddress': years}})

    def test_pending_legacy_correction_can_be_loaded_without_fabricating_a_finalisation_date(self):
        pending = {**SNAPSHOT, 'finalisedAt': '', 'correctionPending': {'id': 'synthetic-token'}}
        row = SimpleNamespace(ilr_finalised_at=None, ilr_signed_snapshot=pending)
        with patch('enrolment_api.ilr_finalisation.finalisation', return_value=row):
            self.assertEqual(signed_snapshot(41), pending)

    def test_missing_required_or_signature_does_not_finalise(self):
        with self.assertRaisesMessage(ValueError, 'Employment status'):
            self.check({'personalDetails': PERSONAL, 'ilrDetails': {**DETAILS, 'employmentStatus': '', 'workingHoursPerWeek': ''}})
        with self.assertRaisesMessage(ValueError, 'Sign and confirm'):
            self.check({'personalDetails': {**PERSONAL, 'signatureDeclaration': None}, 'ilrDetails': DETAILS})

    def test_existing_signature_image_alone_is_not_finalisation(self):
        with self.assertRaisesMessage(ValueError, 'Sign and confirm'):
            self.check({'personalDetails': {**PERSONAL, 'signatureDeclaration': None}, 'ilrDetails': DETAILS})

    def test_corrupt_finalisation_fails_closed(self):
        row = SimpleNamespace(ilr_finalised_at='2026-11-04', ilr_signed_snapshot=None)
        with patch('enrolment_api.ilr_finalisation.finalisation', return_value=row):
            with self.assertRaises(DatabaseError):
                signed_snapshot(41)

    def test_historical_signature_without_explicit_next_event_is_not_locked(self):
        row = SimpleNamespace(ilr_finalised_at=None, ilr_signed_snapshot=None,
                              declaration_signature='data:image/png;base64,OLD')
        with patch('enrolment_api.ilr_finalisation.finalisation', return_value=row):
            self.assertIsNone(signed_snapshot(41))

    def test_submitted_historical_wizard_signature_requires_review_not_auto_finalisation(self):
        learner = SimpleNamespace(onboarding_status='Submitted')
        with patch('enrolment_api.ilr_finalisation.ExtendedIlr.objects.filter') as rows:
            rows.return_value.values_list.return_value.first.return_value = 'historical-signature'
            self.assertTrue(legacy_review_required(learner, 41))
        learner.onboarding_status = 'In progress'
        self.assertFalse(legacy_review_required(learner, 41))


class FinalisationEndpointTests(SimpleTestCase):
    def setUp(self):
        # This suite isolates the signing state machine. Canonical identity and
        # stale-tab behaviour are exercised against real PostgreSQL separately.
        identity = patch.object(extended_ilr, 'current_personal', side_effect=lambda learner, personal=None: dict(personal or {}))
        identity.start()
        self.addCleanup(identity.stop)
        stale_draft = patch('programme_suitability.programme_change.stale_draft_message', return_value=None)
        stale_draft.start()
        self.addCleanup(stale_draft.stop)
        plr = patch.object(extended_ilr, 'read_plr', return_value={'uln': '', 'records': []})
        plr.start()
        self.addCleanup(plr.stop)
        # These database-free tests isolate the finalisation state machine.
        # Real provenance/API/rollback behaviour is covered by the PostgreSQL
        # rehearsal and test_ilr_field_policy, rather than guessed ORM mocks.
        record_values = {f'personalDetails.{key}': value for key, value in PERSONAL.items()
                         if key not in {'signature', 'signatureDeclaration', 'signatureDate'}}
        record_values.update({'ilrDetails.legalSex': DETAILS['legalSex'], 'ilrDetails.niNumber': DETAILS['niNumber']})
        patches = [
            patch.object(extended_ilr.ExtendedIlr.objects, 'filter'),
            patch.object(extended_ilr, 'read_ilr_details', return_value=DETAILS),
            patch('enrolment_api.eligibility_prefill.defaults', return_value=None),
            patch.object(extended_ilr, 'clean_profile', return_value={}),
            patch.object(extended_ilr.ilr_field_policy, 'identity_updates', return_value={}),
            patch.object(extended_ilr.ilr_field_policy, 'record_values', side_effect=lambda learner: dict(record_values)),
            patch.object(extended_ilr.ilr_field_policy, 'public_read', side_effect=lambda learner, draft, *args:
                         ({'version': 1, 'fields': {}}, draft)),
        ]
        for index, item in enumerate(patches):
            mocked = item.start()
            if index == 0:
                mocked.return_value.first.return_value = None
            self.addCleanup(item.stop)

    def request(self, draft, finalise=False):
        request = RequestFactory().put('/enrolment_api/extended-ilr/apprenticeship/41/',
                                       data=json.dumps({'draft': draft, **({'finalizeIlr': True} if finalise else {})}),
                                       content_type='application/json')
        request.login_account = SimpleNamespace(role='learner', subject_id=41, id=7, is_active=True)
        return request

    def test_starting_a_correction_preserves_original_snapshot_and_other_steps(self):
        from copy import deepcopy
        before = deepcopy(SNAPSHOT)
        saved_draft = {'policies': {'acknowledged': {'policy': True}}, 'custom': {'elsewhere': 'retained'}}
        with patch.object(extended_ilr, '_read_extended_ilr_row', return_value={'draft': saved_draft}), \
                patch.object(extended_ilr, 'project_draft') as project, \
                patch.object(extended_ilr.ExtendedIlr.objects, 'update_or_create') as saved, \
                patch.object(extended_ilr.WizardIlrLearnerDetails.objects, 'filter') as details, \
                patch.object(extended_ilr, 'read_extended_ilr', return_value={'meta': {}}):
            details.return_value.update.return_value = 1
            details.return_value.values_list.return_value.first.return_value = 7
            extended_ilr._begin_ilr_correction('apprenticeship', 41, 'Synthetic', None, SimpleNamespace(id=7), SNAPSHOT)
        self.assertEqual(SNAPSHOT, before)
        archived = details.return_value.update.call_args.kwargs['ilr_signed_snapshot']
        self.assertEqual(archived['personalDetails'], before['personalDetails'])
        self.assertEqual(archived['finalisedAt'], before['finalisedAt'])
        self.assertEqual(archived['finalisedBy'], 7)
        self.assertEqual(archived['correctionPending']['startedBy'], 7)
        self.assertTrue(archived['correctionPending']['id'])
        correction = project.call_args.args[2]
        self.assertEqual(correction['personalDetails']['signature'], '')
        self.assertIsNone(correction['personalDetails']['signatureDeclaration'])
        self.assertIsNone(correction['ilrDetails']['signature'])
        self.assertEqual(saved.call_args.kwargs['defaults']['wizard_draft']['policies'], saved_draft['policies'])
        self.assertEqual(saved.call_args.kwargs['defaults']['wizard_draft']['custom'], saved_draft['custom'])

    def test_retired_pending_correction_cannot_reopen_a_completed_ilr(self):
        learner_model = MagicMock()
        learner_model.objects.filter.return_value.first.return_value = SimpleNamespace(username='Synthetic')
        learner_model.objects.select_for_update.return_value.get.return_value = SimpleNamespace(username='Synthetic')
        pending = {**SNAPSHOT, 'correctionPending': {'id': 'current-token', 'startedAt': '2026-12-12T12:00:00Z'}}
        with patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '0'}), \
                patch.dict(extended_ilr.KINDS, {'apprenticeship': learner_model}), \
                patch.object(extended_ilr.transaction, 'atomic', lambda **_: nullcontext()), \
                patch.object(extended_ilr, 'signed_snapshot', return_value=pending), \
                patch.object(extended_ilr.ExtendedIlr.objects, 'update_or_create') as saved:
            response = extended_ilr.extended_ilr(self.request({'personalDetails': PERSONAL}), 'apprenticeship', 41)
        self.assertEqual(response.status_code, 403)
        saved.assert_not_called()

    def test_revision_start_requires_current_version_and_does_not_apply_a_stale_request(self):
        learner_model = MagicMock()
        learner_model.objects.filter.return_value.first.return_value = SimpleNamespace(username='Synthetic')
        learner_model.objects.select_for_update.return_value.get.return_value = SimpleNamespace(username='Synthetic')
        request = self.request(None)
        request._body = json.dumps({'reviseIlr': True, 'expectedIlrFinalisedAt': 'old-version'}).encode()
        with patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '0'}), \
                patch.dict(extended_ilr.KINDS, {'apprenticeship': learner_model}), \
                patch.object(extended_ilr.transaction, 'atomic', lambda **_: nullcontext()), \
                patch.object(extended_ilr, 'signed_snapshot', return_value=SNAPSHOT), \
                patch.object(extended_ilr, '_begin_ilr_correction') as begin:
            response = extended_ilr.extended_ilr(request, 'apprenticeship', 41)
        self.assertEqual(response.status_code, 403)
        begin.assert_not_called()

    def test_old_correction_token_cannot_replace_a_newly_signed_version(self):
        learner_model = MagicMock()
        learner_model.objects.filter.return_value.first.return_value = SimpleNamespace(username='Synthetic')
        learner_model.objects.select_for_update.return_value.get.return_value = SimpleNamespace(username='Synthetic')
        request = self.request({'personalDetails': PERSONAL, 'ilrDetails': DETAILS}, True)
        body = json.loads(request.body)
        request._body = json.dumps({**body, 'ilrCorrectionToken': 'finished-token'}).encode()
        with patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '0'}), \
                patch.dict(extended_ilr.KINDS, {'apprenticeship': learner_model}), \
                patch.object(extended_ilr.transaction, 'atomic', lambda **_: nullcontext()), \
                patch.object(extended_ilr, 'signed_snapshot', return_value=SNAPSHOT), \
                patch.object(extended_ilr.ExtendedIlr.objects, 'update_or_create') as saved:
            response = extended_ilr.extended_ilr(request, 'apprenticeship', 41)
        self.assertEqual(response.status_code, 409)
        saved.assert_not_called()

    def test_forged_post_sign_change_is_rejected_before_any_write(self):
        learner_model = MagicMock()
        learner_model.objects.filter.return_value.first.return_value = SimpleNamespace(username='Synthetic Learner')
        learner_model.objects.select_for_update.return_value.get.return_value = SimpleNamespace(username='Synthetic Learner')
        changed = {**PERSONAL, 'signatureDeclaration': {'text': 'Forged declaration', 'confirmedAt': '2026-11-04T12:00:00Z'}}
        with patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '0'}), \
                patch.dict(extended_ilr.KINDS, {'apprenticeship': learner_model}), \
                patch.object(extended_ilr.transaction, 'atomic', lambda **_: nullcontext()), \
                patch.object(extended_ilr, 'signed_snapshot', return_value=SNAPSHOT), \
                patch.object(extended_ilr, 'published_ilr_custom_keys', return_value=set()), \
                patch.object(extended_ilr.ExtendedIlr.objects, 'update_or_create') as save:
            response = extended_ilr.extended_ilr(self.request({'personalDetails': changed, 'ilrDetails': DETAILS}), 'apprenticeship', 41)
        self.assertEqual(response.status_code, 403)
        save.assert_not_called()

    def test_signature_replacement_and_new_ilr_custom_answer_are_rejected(self):
        learner_model = MagicMock()
        learner_model.objects.filter.return_value.first.return_value = SimpleNamespace(username='Synthetic Learner')
        learner_model.objects.select_for_update.return_value.get.return_value = SimpleNamespace(username='Synthetic Learner')
        with patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '0'}), \
                patch.dict(extended_ilr.KINDS, {'apprenticeship': learner_model}), \
                patch.object(extended_ilr.transaction, 'atomic', lambda **_: nullcontext()), \
                patch.object(extended_ilr, 'signed_snapshot', return_value=SNAPSHOT), \
                patch.object(extended_ilr, 'published_ilr_custom_keys', return_value={'cf_new'}), \
                patch.object(extended_ilr.ExtendedIlr.objects, 'update_or_create') as save:
            replaced = extended_ilr.extended_ilr(self.request({
                'personalDetails': {**PERSONAL, 'signature': 'data:image/png;base64,REPLACED'},
                'ilrDetails': DETAILS,
            }), 'apprenticeship', 41)
            new_answer = extended_ilr.extended_ilr(self.request({
                'personalDetails': PERSONAL, 'ilrDetails': DETAILS,
                'custom': {'cf_new': 'forged'},
            }), 'apprenticeship', 41)
        self.assertEqual(replaced.status_code, 403)
        self.assertEqual(new_answer.status_code, 403)
        save.assert_not_called()

    def test_ambiguous_submitted_historical_record_cannot_be_re_signed(self):
        learner_model = MagicMock()
        learner = SimpleNamespace(username='Synthetic Learner', onboarding_status='Submitted')
        learner_model.objects.filter.return_value.first.return_value = learner
        learner_model.objects.select_for_update.return_value.get.return_value = learner
        with patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '0'}), \
                patch.dict(extended_ilr.KINDS, {'apprenticeship': learner_model}), \
                patch.object(extended_ilr.transaction, 'atomic', lambda **_: nullcontext()), \
                patch.object(extended_ilr, 'signed_snapshot', return_value=None), \
                patch.object(extended_ilr, 'legacy_review_required', return_value=True), \
                patch.object(extended_ilr.ExtendedIlr.objects, 'update_or_create') as save:
            response = extended_ilr.extended_ilr(self.request({
                'personalDetails': PERSONAL, 'ilrDetails': DETAILS,
            }, True), 'apprenticeship', 41)
        self.assertEqual(response.status_code, 409)
        save.assert_not_called()

    def test_duplicate_sign_and_next_is_idempotent(self):
        learner_model = MagicMock()
        learner_model.objects.filter.return_value.first.return_value = SimpleNamespace(username='Synthetic Learner')
        learner_model.objects.select_for_update.return_value.get.return_value = SimpleNamespace(username='Synthetic Learner')
        with patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '0'}), \
                patch.dict(extended_ilr.KINDS, {'apprenticeship': learner_model}), \
                patch.object(extended_ilr.transaction, 'atomic', lambda **_: nullcontext()), \
                patch.object(extended_ilr, 'signed_snapshot', return_value=SNAPSHOT), \
                patch.object(extended_ilr, 'validate_finalisation') as validate, \
                patch.object(extended_ilr, 'published_ilr_custom_keys', return_value=set()), \
                patch.object(extended_ilr, 'read_extended_ilr', return_value={'meta': {'ilrFinalisedAt': SNAPSHOT['finalisedAt']}}), \
                patch.object(extended_ilr.ExtendedIlr.objects, 'update_or_create') as save:
            response = extended_ilr.extended_ilr(self.request({
                'personalDetails': PERSONAL, 'ilrDetails': DETAILS,
            }, True), 'apprenticeship', 41)
        self.assertEqual(response.status_code, 200)
        validate.assert_called_once()
        save.assert_not_called()

    def test_signed_ilr_does_not_block_later_extended_ilr_answers(self):
        learner_model = MagicMock()
        learner_model.objects.filter.return_value.first.return_value = SimpleNamespace(username='Synthetic Learner')
        learner_model.objects.select_for_update.return_value.get.return_value = SimpleNamespace(username='Synthetic Learner', programme_status='Onboarding')
        row = MagicMock()
        previous = SimpleNamespace(wizard_draft={'personalDetails': {'staff': 'retained'}}, save=MagicMock())
        request = self.request({'personalDetails': PERSONAL, 'ilrDetails': DETAILS, 'policies': {'acknowledged': {}}})
        request._body = json.dumps({'answers': {'contact': {'byEmail': True}}, 'draft': {
            'personalDetails': PERSONAL, 'ilrDetails': DETAILS, 'policies': {'acknowledged': {}},
        }}).encode()
        with patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '0'}), \
                patch.dict(extended_ilr.KINDS, {'apprenticeship': learner_model}), \
                patch.object(extended_ilr.transaction, 'atomic', lambda **_: nullcontext()), \
                patch.object(extended_ilr, 'signed_snapshot', return_value=SNAPSHOT), \
                patch.object(extended_ilr, 'published_ilr_custom_keys', return_value=set()), \
                patch.object(extended_ilr.ExtendedIlr.objects, 'filter') as saved_row, \
                patch.object(extended_ilr.ExtendedIlr.objects, 'update_or_create', return_value=(row, False)) as save, \
                patch.object(extended_ilr, 'project_draft') as project, \
                patch.object(extended_ilr, 'project_custom_fields'), \
                patch.object(extended_ilr, '_payload', return_value={'meta': {}, 'draft': {}}):
            saved_row.return_value.first.return_value = previous
            response = extended_ilr.extended_ilr(request, 'apprenticeship', 41)
        self.assertEqual(response.status_code, 200)
        save.assert_not_called()
        previous.save.assert_called_once()
        self.assertEqual(previous.wizard_draft['personalDetails'], {'staff': 'retained'})
        self.assertEqual(project.call_args.args[2], {'policies': {'acknowledged': {}}})

    def test_failed_projection_does_not_mark_ilr_finalised(self):
        learner_model = MagicMock()
        learner = MagicMock(username='Synthetic Learner', title='Ms', current_postcode='CT1 1AA')
        learner_model.objects.filter.return_value.first.return_value = learner
        learner_model.objects.select_for_update.return_value.get.return_value = learner
        with patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '0'}), \
                patch.dict(extended_ilr.KINDS, {'apprenticeship': learner_model}), \
                patch.object(extended_ilr.transaction, 'atomic', lambda **_: nullcontext()), \
                patch.object(extended_ilr, 'signed_snapshot', return_value=None), \
                patch.object(extended_ilr, 'validate_finalisation'), \
                patch.object(extended_ilr, 'project_draft', side_effect=DatabaseError('synthetic failure')), \
                patch.object(extended_ilr.ExtendedIlr.objects, 'filter', return_value=SimpleNamespace(first=lambda: None)), \
                patch.object(extended_ilr.ExtendedIlr.objects, 'update_or_create', return_value=(MagicMock(), True)), \
                patch.object(extended_ilr.WizardIlrLearnerDetails.objects, 'filter') as details:
            response = extended_ilr.extended_ilr(self.request({
                'personalDetails': PERSONAL, 'ilrDetails': DETAILS,
            }, True), 'apprenticeship', 41)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn(b'synthetic failure', response.content)
        details.return_value.update.assert_not_called()

    def test_sign_and_next_stores_explicit_actor_timestamp_and_snapshot(self):
        learner_model = MagicMock()
        learner = MagicMock(username='Synthetic Learner', title='Ms', current_postcode='CT1 1AA')
        learner_model.objects.filter.return_value.first.return_value = learner
        learner_model.objects.select_for_update.return_value.get.return_value = learner
        row = MagicMock()
        with patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '0'}), \
                patch.dict(extended_ilr.KINDS, {'apprenticeship': learner_model}), \
                patch.object(extended_ilr.transaction, 'atomic', lambda **_: nullcontext()), \
                patch.object(extended_ilr, 'signed_snapshot', return_value=None), \
                patch.object(extended_ilr, 'validate_finalisation'), \
                patch.object(extended_ilr, 'project_draft'), \
                patch.object(extended_ilr, 'project_custom_fields'), \
                patch.object(extended_ilr.ExtendedIlr.objects, 'filter', return_value=SimpleNamespace(first=lambda: None)), \
                patch.object(extended_ilr, 'published_ilr_custom_keys', return_value=set()), \
                patch.object(extended_ilr, 'learner_record', return_value={'title': 'Ms'}), \
                patch.object(extended_ilr.ExtendedIlr.objects, 'update_or_create', return_value=(row, True)), \
                patch.object(extended_ilr.WizardIlrLearnerDetails.objects, 'filter') as details, \
                patch.object(extended_ilr, '_payload', return_value={'meta': {}, 'draft': {}}):
            details.return_value.update.return_value = 1
            response = extended_ilr.extended_ilr(self.request({'personalDetails': PERSONAL, 'ilrDetails': DETAILS}, True), 'apprenticeship', 41)
        self.assertEqual(response.status_code, 200)
        saved = details.return_value.update.call_args.kwargs
        self.assertEqual(saved['ilr_finalised_by'], 7)
        self.assertEqual(saved['ilr_signed_snapshot']['personalDetails']['signature'], PERSONAL['signature'])
        self.assertEqual(json.loads(response.content)['meta']['ilrFinalisedAt'], saved['ilr_signed_snapshot']['finalisedAt'])

    def test_admin_corrects_signed_answer_with_audit_without_replacing_snapshot(self):
        from copy import deepcopy
        learner_model = MagicMock()
        learner = MagicMock(username='Synthetic Learner', title='Ms', current_postcode='CT1 1AA')
        learner_model.objects.filter.return_value.first.return_value = learner
        learner_model.objects.select_for_update.return_value.get.return_value = learner
        row = MagicMock()
        row.wizard_draft = {'personalDetails': deepcopy(PERSONAL), 'ilrDetails': deepcopy(DETAILS),
                            'policies': {'acknowledged': {'policy': True}}}
        original = deepcopy(SNAPSHOT)
        admin_request = self.request({'ilrDetails': {'pronouns': 'they/them'}})
        admin_request.login_account = SimpleNamespace(role='admin', subject_type='staff',
                                                        subject_id=7, id=7, is_active=True)
        with patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '0'}), \
                patch.dict(extended_ilr.KINDS, {'apprenticeship': learner_model}), \
                patch.object(extended_ilr.transaction, 'atomic', lambda **_: nullcontext()), \
                patch.object(extended_ilr, 'signed_snapshot', return_value=SNAPSHOT), \
                patch.object(extended_ilr, 'project_draft') as project, \
                patch.object(extended_ilr, 'project_custom_fields'), \
                patch.object(extended_ilr, 'can_edit_uln', return_value=False), \
                patch.object(extended_ilr.ExtendedIlr.objects, 'filter', return_value=SimpleNamespace(first=lambda: row)), \
                patch.object(extended_ilr.WizardIlrLearnerDetails.objects, 'filter') as details, \
                patch.object(extended_ilr, '_payload', return_value={'meta': {}, 'draft': {}}):
            response = extended_ilr.extended_ilr(admin_request, 'apprenticeship', 41)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(row.wizard_draft['_ilrCorrectionHistory'][-1]['changes']['ilrDetails.pronouns'],
                         {'before': DETAILS['pronouns'], 'after': 'they/them'})
        self.assertEqual(row.wizard_draft['_ilrCorrectionHistory'][-1]['actorId'], '7')
        self.assertEqual(row.wizard_draft['policies'], {'acknowledged': {'policy': True}})
        self.assertEqual(SNAPSHOT, original)
        self.assertEqual(project.call_args.args[2]['ilrDetails']['pronouns'], 'they/them')
        details.return_value.update.assert_not_called()

    def test_working_hours_partial_save_uses_protected_employment_status(self):
        learner_model = MagicMock()
        learner = MagicMock(username='Synthetic Learner', title='Ms', current_postcode='CT1 1AA')
        learner_model.objects.filter.return_value.first.return_value = learner
        learner_model.objects.select_for_update.return_value.get.return_value = learner
        row = MagicMock()
        row.wizard_draft = {'ilrDetails': {'employmentStatus': 'In paid employment',
                                          'workingHoursPerWeek': ''}}
        prefill = {'applicationId': 'synthetic', '_sourceDraft': {'ilrDetails': {
            'employmentStatus': 'In paid employment'}}}
        with patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '0'}), \
                patch.dict(extended_ilr.KINDS, {'apprenticeship': learner_model}), \
                patch.object(extended_ilr.transaction, 'atomic', lambda **_: nullcontext()), \
                patch('enrolment_api.eligibility_prefill.defaults', return_value=prefill), \
                patch.object(extended_ilr, 'read_ilr_details', return_value={
                    'employmentStatus': 'In paid employment', 'workingHoursPerWeek': ''}), \
                patch.object(extended_ilr, 'signed_snapshot', return_value=None), \
                patch.object(extended_ilr, 'project_draft') as project, \
                patch.object(extended_ilr, 'project_custom_fields'), \
                patch.object(extended_ilr.ExtendedIlr.objects, 'filter', return_value=SimpleNamespace(first=lambda: row)), \
                patch.object(extended_ilr, '_payload', return_value={'meta': {}, 'draft': {}}):
            good = extended_ilr.extended_ilr(self.request({
                'ilrDetails': {'workingHoursPerWeek': '36.5'}}), 'apprenticeship', 41)
            bad = extended_ilr.extended_ilr(self.request({
                'ilrDetails': {'workingHoursPerWeek': '0'}}), 'apprenticeship', 41)
        self.assertEqual(good.status_code, 200, good.content)
        self.assertEqual(project.call_args.args[2]['ilrDetails']['employmentStatus'], 'In paid employment')
        self.assertEqual(project.call_args.args[2]['ilrDetails']['workingHoursPerWeek'], '36.5')
        self.assertEqual(bad.status_code, 400, bad.content)

    def test_protected_employment_is_restored_for_signing_and_a_forged_change_is_rejected(self):
        learner_model = MagicMock()
        learner = MagicMock(username='Synthetic Learner', title='Ms', current_postcode='CT1 1AA')
        learner_model.objects.filter.return_value.first.return_value = learner
        learner_model.objects.select_for_update.return_value.get.return_value = learner
        prefill = {'applicationId': 'synthetic', '_sourceDraft': {'ilrDetails': {
            'employmentStatus': DETAILS['employmentStatus']}}, 'draft': {'ilrDetails': {
                'employmentStatus': DETAILS['employmentStatus']}}}
        unsigned = {key: value for key, value in DETAILS.items() if key != 'employmentStatus'}
        with patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '0'}), \
                patch.dict(extended_ilr.KINDS, {'apprenticeship': learner_model}), \
                patch.object(extended_ilr.transaction, 'atomic', lambda **_: nullcontext()), \
                patch('enrolment_api.eligibility_prefill.defaults', return_value=prefill), \
                patch.object(extended_ilr, 'read_ilr_details', return_value={
                    **DETAILS, 'postcodePriorToEnrolment': 'CT1 1AA'}), \
                patch.object(extended_ilr, 'signed_snapshot', return_value=None), \
                patch.object(extended_ilr, 'validate_finalisation'), \
                patch.object(extended_ilr, 'project_draft') as project, \
                patch.object(extended_ilr, 'project_custom_fields'), \
                patch.object(extended_ilr.ExtendedIlr.objects, 'filter', return_value=SimpleNamespace(first=lambda: None)), \
                patch.object(extended_ilr, 'published_ilr_custom_keys', return_value=set()), \
                patch.object(extended_ilr, 'learner_record', return_value={'title': 'Ms'}), \
                patch.object(extended_ilr.ExtendedIlr.objects, 'update_or_create', return_value=(MagicMock(), True)), \
                patch.object(extended_ilr.WizardIlrLearnerDetails.objects, 'filter') as details, \
                patch.object(extended_ilr, '_payload', return_value={'meta': {}, 'draft': {}}):
            details.return_value.update.return_value = 1
            rejected = extended_ilr.extended_ilr(self.request({
                'ilrDetails': {'employmentStatus': ''}}), 'apprenticeship', 41)
            self.assertEqual(rejected.status_code, 403, rejected.content)
            self.assertEqual(json.loads(rejected.content), {'error':
                'employmentStatus is protected. Ask an authorised administrator to correct it.'})
            project.assert_not_called()
            accepted = extended_ilr.extended_ilr(self.request({'personalDetails': {
                key: value for key, value in PERSONAL.items() if key != 'currentPostcode'},
                'ilrDetails': {**unsigned, 'postcodePriorToEnrolment': 'OUTDATED'}}, True),
                'apprenticeship', 41)
        self.assertEqual(accepted.status_code, 200, accepted.content)
        snapshot = details.return_value.update.call_args.kwargs['ilr_signed_snapshot']
        self.assertEqual(snapshot['ilrDetails']['employmentStatus'], DETAILS['employmentStatus'])
        self.assertEqual(snapshot['ilrDetails']['postcodePriorToEnrolment'], 'CT1 1AA')
        self.assertEqual(snapshot['personalDetails']['currentPostcode'], 'CT1 1AA')
        self.assertEqual(snapshot['personalDetails']['signature'], PERSONAL['signature'])

    def test_retired_pending_signature_cannot_change_the_original_finalisation(self):
        from copy import deepcopy
        learner_model = MagicMock()
        learner_model.objects.filter.return_value.first.return_value = SimpleNamespace(username='Synthetic Learner')
        learner_model.objects.select_for_update.return_value.get.return_value = SimpleNamespace(username='Synthetic Learner')
        pending = {**deepcopy(SNAPSHOT), 'correctionPending': {'id': 'token', 'startedAt': '2026-12-12T12:00:00Z'}}
        before = deepcopy(pending)
        request = self.request({'personalDetails': PERSONAL, 'ilrDetails': DETAILS}, True)
        request._body = json.dumps({**json.loads(request.body), 'ilrCorrectionToken': 'token'}).encode()
        with patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '0'}), \
                patch.dict(extended_ilr.KINDS, {'apprenticeship': learner_model}), \
                patch.object(extended_ilr.transaction, 'atomic', lambda **_: nullcontext()), \
                patch.object(extended_ilr, 'signed_snapshot', return_value=pending), \
                patch.object(extended_ilr.ExtendedIlr.objects, 'update_or_create') as save, \
                patch.object(extended_ilr.WizardIlrLearnerDetails.objects, 'filter') as details:
            response = extended_ilr.extended_ilr(request, 'apprenticeship', 41)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(pending, before)
        save.assert_not_called()
        details.return_value.update.assert_not_called()
