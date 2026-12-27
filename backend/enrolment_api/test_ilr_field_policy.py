"""Field ownership/security contracts; no shared database or external services."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from . import ilr_field_policy as policy


def learner(**changes):
    values = dict(pk=41, username='Test Learner', email='learner@example.test',
                  title='', country='', date_of_birth='', phone_number='', current_postcode='',
                  address='', address_line_1='', address_line_2='', address_line_3='', address_line_4='',
                  legal_sex='', national_insurance_number='', learner_type='apprenticeship')
    return SimpleNamespace(**{**values, **changes})


def request(role='learner'):
    return SimpleNamespace(login_account=SimpleNamespace(role=role, id=7, is_active=True,
                           subject_type='learner' if role == 'learner' else 'staff'))


class IlrFieldPolicyTests(SimpleTestCase):
    def test_missing_identity_is_open_without_any_eligibility(self):
        actual, _ = policy.resolve(learner(), {})
        for key in ('title', 'dob', 'phone', 'country', 'currentPostcode', 'addressLine1', 'addressLine3'):
            self.assertEqual(actual['fields'][f'personalDetails.{key}'], {'source': 'learner', 'readOnly': False})

    def test_populated_record_is_not_guessed_to_be_an_admin_or_learner_write(self):
        actual, _ = policy.resolve(learner(title='Ms'), {})
        self.assertEqual(actual['fields']['personalDetails.title']['source'], 'unverified')
        self.assertTrue(actual['fields']['personalDetails.title']['readOnly'])

    def test_verified_eligibility_protects_identity_employment_and_education(self):
        prefill = {'applicationId': 'verified-application', 'draft': {
            'personalDetails': {'phone': '07123456789'},
            'ilrDetails': {'employmentStatus': 'In paid employment', 'jobTitle': 'Analyst',
                           'employmentStartDate': '2026-01-01', 'fullTimeEducation': False}}}
        actual, displayed = policy.resolve(learner(phone_number='07123456789'), {}, prefill)
        for key in ('personalDetails.phone', 'ilrDetails.employmentStatus', 'ilrDetails.jobTitle',
                    'ilrDetails.employmentStartDate', 'ilrDetails.fullTimeEducation'):
            self.assertEqual(actual['fields'][key]['source'], 'eligibility')
            self.assertTrue(actual['fields'][key]['readOnly'])
        self.assertIs(displayed['ilrDetails']['fullTimeEducation'], False)
        with self.assertRaises(policy.PolicyError):
            policy.accept(learner(phone_number='07123456789'), {},
                          {'ilrDetails': {'jobTitle': 'Changed'}}, prefill, request())

    def test_unrelated_ilr_answer_can_save_without_replaying_protected_employment(self):
        prefill = {'applicationId': 'verified', 'draft': {'ilrDetails': {
            'employmentStatus': 'In paid employment'}}}
        details = {'employmentStatus': 'In paid employment', 'pronouns': ''}
        state, canonical = policy.accept(learner(), {},
                                         {'ilrDetails': {'pronouns': 'they/them'}},
                                         prefill, request(), details=details)
        self.assertEqual(canonical['ilrDetails']['employmentStatus'], 'In paid employment')
        self.assertEqual(state[policy.KEY]['fields']['ilrDetails.employmentStatus']['source'], 'eligibility')
        with self.assertRaisesMessage(policy.PolicyError, 'employmentStatus is protected'):
            policy.accept(learner(), {}, {'ilrDetails': {
                'employmentStatus': 'Not in paid employment', 'pronouns': 'they/them'}},
                prefill, request(), details=details)

    def test_learner_owned_employment_status_remains_editable_on_return(self):
        person = learner()
        state, _ = policy.accept(person, {}, {'ilrDetails': {
            'employmentStatus': 'In paid employment'}}, None, request())
        saved = {**state, 'ilrDetails': {'employmentStatus': 'In paid employment'}}
        updated, _ = policy.accept(person, saved, {'ilrDetails': {
            'employmentStatus': 'Not in paid employment, looking for work and available to start work'}},
            None, request(), details=saved['ilrDetails'])
        self.assertEqual(updated[policy.KEY]['fields']['ilrDetails.employmentStatus']['source'], 'learner')

    def test_partially_populated_eligibility_does_not_claim_missing_values(self):
        actual, _ = policy.resolve(learner(), {}, {'applicationId': 'application', 'draft': {
            'personalDetails': {'title': '', 'addressLine1': '1 Street', 'addressLine3': None}}})
        self.assertFalse(actual['fields']['personalDetails.title']['readOnly'])
        self.assertFalse(actual['fields']['personalDetails.addressLine3']['readOnly'])
        self.assertTrue(actual['fields']['personalDetails.addressLine1']['readOnly'])

    def test_empty_ilr_answer_is_editable_even_with_stale_unverified_provenance(self):
        saved = {policy.KEY: {'version': 1, 'fields': {
            'ilrDetails.employmentStatus': {'source': 'unverified',
                                            'valueHash': policy.fingerprint('Old value')}}}}
        actual, _ = policy.resolve(learner(), saved, details={'employmentStatus': ''})
        self.assertEqual(actual['fields']['ilrDetails.employmentStatus'],
                         {'source': 'learner', 'readOnly': False})
        state, _ = policy.accept(learner(), saved, {'ilrDetails': {
            'employmentStatus': 'In paid employment'}}, None, request(), details={'employmentStatus': ''})
        self.assertEqual(state[policy.KEY]['fields']['ilrDetails.employmentStatus']['source'], 'learner')

    def test_existing_eligibility_value_stays_authoritative_over_an_old_learner_answer(self):
        saved = {policy.KEY: {'version': 1, 'fields': {
            'ilrDetails.employmentStatus': {'source': 'learner',
                                            'valueHash': policy.fingerprint('Older answer')}}}}
        prefill = {'applicationId': 'verified', '_sourceDraft': {'ilrDetails': {
            'employmentStatus': 'In paid employment'}}}
        actual, shown = policy.resolve(learner(), saved, prefill,
                                       details={'employmentStatus': 'Older answer'})
        self.assertEqual(actual['fields']['ilrDetails.employmentStatus']['source'], 'eligibility')
        self.assertTrue(actual['fields']['ilrDetails.employmentStatus']['readOnly'])
        self.assertEqual(shown['ilrDetails']['employmentStatus'], 'In paid employment')

    def test_display_profile_overlays_are_not_eligibility_provenance(self):
        prefill = {'applicationId': 'application', 'draft': {'personalDetails': {'title': 'Dr'}},
                   '_sourceDraft': {'personalDetails': {'phone': '07123456789'}}}
        actual, _ = policy.resolve(learner(title='Dr', phone_number='07123456789'), {}, prefill)
        self.assertEqual(actual['fields']['personalDetails.title']['source'], 'unverified')
        self.assertEqual(actual['fields']['personalDetails.phone']['source'], 'eligibility')

    def test_compound_eligibility_name_uses_verified_given_and_family_names(self):
        person = learner(username='Alex Jane Smith Jones')
        prefill = {'applicationId': 'application', 'draft': {
            'personalDetails': {'firstName': 'Alex Jane', 'lastName': 'Smith Jones'}}}
        actual, shown = policy.resolve(person, {}, prefill)
        self.assertEqual(shown['personalDetails']['lastName'], 'Smith Jones')
        self.assertEqual(actual['fields']['personalDetails.lastName']['source'], 'eligibility')

    def test_explicit_admin_master_correction_overrides_old_projected_identity(self):
        person = learner(legal_sex='Female')
        saved = {'ilrDetails': {'legalSex': 'Male'}, policy.KEY: {'fields': {
            'ilrDetails.legalSex': {'source': 'administrator', 'valueHash': policy.fingerprint('Female')}}}}
        actual, shown = policy.resolve(person, saved)
        self.assertEqual(shown['ilrDetails']['legalSex'], 'Female')
        self.assertTrue(actual['fields']['ilrDetails.legalSex']['readOnly'])

    def test_source_draft_is_taken_before_profile_display_overlays(self):
        from .eligibility_prefill import defaults
        row = {'id': 'application', 'phone_number': '07123456789', 'first_name': 'Original',
               'surname': 'Name', '_learner': {'Phone_number': '07987654321', 'Title': 'Dr'}}
        with patch('enrolment_api.eligibility_prefill.verified_application', return_value=row):
            result = defaults(41, include_source=True)
            displayed = defaults(41)
        self.assertEqual(result['_sourceDraft']['personalDetails']['phone'], '07123456789')
        self.assertNotIn('title', result['_sourceDraft']['personalDetails'])
        self.assertEqual(displayed['draft']['personalDetails']['phone'], '07987654321')
        self.assertNotIn('_sourceDraft', displayed)

    def test_learner_answer_remains_editable_after_save_and_profile_write_through(self):
        person = learner()
        state, _ = policy.accept(person, {}, {'personalDetails': {'title': 'Ms'}}, None, request())
        person.title = 'Ms'
        saved = {**state, 'personalDetails': {'title': 'Ms'}}
        actual, _ = policy.resolve(person, saved)
        self.assertFalse(actual['fields']['personalDetails.title']['readOnly'])
        state2, _ = policy.accept(person, saved, {'personalDetails': {'title': 'Dr'}}, None, request())
        self.assertEqual(state2[policy.KEY]['fields']['personalDetails.title']['source'], 'learner')

    def test_untracked_profile_change_does_not_inherit_learner_ownership(self):
        person = learner()
        state, _ = policy.accept(person, {}, {'personalDetails': {'title': 'Ms'}}, None, request())
        person.title = 'Dr'
        actual, _ = policy.resolve(person, state)
        self.assertTrue(actual['fields']['personalDetails.title']['readOnly'])
        self.assertEqual(actual['fields']['personalDetails.title']['source'], 'unverified')

    def test_admin_correction_has_real_actor_history_and_cannot_be_overwritten(self):
        person = learner(title='Ms')
        saved = {'personalDetails': {'title': 'Ms', 'signature': 'original', 'signatureDate': '2026-01-01'}}
        before = deepcopy(saved)
        state, _ = policy.accept(person, saved, {'personalDetails': {'title': 'Dr'}}, None,
                                 request('admin'), finalised=True)
        self.assertEqual(saved, before)
        correction = state[policy.HISTORY_KEY][-1]
        self.assertEqual(correction['actorId'], '7')
        self.assertEqual(correction['changes']['personalDetails.title'], {'before': 'Ms', 'after': 'Dr'})
        person.title = 'Dr'
        with self.assertRaises(policy.PolicyError):
            policy.accept(person, {**saved, **state}, {'personalDetails': {'title': 'Ms'}}, None, request())

    def test_unchanged_learner_save_keeps_the_actual_administrator_provenance(self):
        person = learner(title='Ms')
        state, _ = policy.accept(person, {}, {'personalDetails': {'title': 'Dr'}}, None, request('admin'))
        person.title = 'Dr'
        saved = {**state, 'personalDetails': {'title': 'Dr'}}
        later, _ = policy.accept(person, saved, {'personalDetails': {'title': 'Dr'}}, None, request())
        self.assertEqual(later[policy.KEY]['fields']['personalDetails.title'], state[policy.KEY]['fields']['personalDetails.title'])
        self.assertEqual(later[policy.HISTORY_KEY], state[policy.HISTORY_KEY])

    def test_finalised_learner_answer_is_permanently_read_only(self):
        person = learner()
        state, _ = policy.accept(person, {}, {'ilrDetails': {'pronouns': 'they/them'}}, None, request())
        saved = {**state, 'ilrDetails': {'pronouns': 'they/them'}}
        with self.assertRaises(policy.PolicyError):
            policy.accept(person, saved, {'ilrDetails': {'pronouns': 'she/her'}}, None, request(), finalised=True)

    def test_enrolment_staff_role_cannot_substitute_for_admin_correction_authority(self):
        with self.assertRaises(policy.PolicyError):
            policy.accept(learner(), {}, {'ilrDetails': {'pronouns': 'they/them'}}, None, request('staff'), finalised=True)

    def test_administrator_cannot_replace_learner_signature(self):
        with self.assertRaisesMessage(policy.PolicyError, 'Only the learner'):
            policy.accept(learner(), {'personalDetails': {'signature': 'original'}},
                          {'personalDetails': {'signature': 'replacement'}}, None, request('admin'), finalised=True)

    def test_admin_cannot_replace_the_projected_declaration_signature_or_date(self):
        for key, value in (('signature', 'replacement'), ('signatureDate', '2026-12-15')):
            with self.subTest(key=key), self.assertRaises(policy.PolicyError):
                policy.accept(learner(), {}, {'ilrDetails': {key: value}}, None, request('admin'),
                              details={'signature': 'original', 'signatureDate': '2026-01-01'}, finalised=True)

    def test_other_step_custom_answers_are_outside_this_policy(self):
        state, _ = policy.accept(learner(), {'custom': {'elsewhere': 'old'}},
                                 {'custom': {'elsewhere': 'new'}}, None, request(), finalised=True)
        self.assertNotIn('custom.elsewhere', state[policy.KEY]['fields'])

    def test_admin_managed_ilr_custom_answer_is_protected(self):
        state, _ = policy.accept(learner(), {}, {'custom': {'ilr-field': 'Official'}}, None,
                                 request('admin'), custom_keys={'ilr-field'})
        saved = {**state, 'custom': {'ilr-field': 'Official'}}
        with self.assertRaises(policy.PolicyError):
            policy.accept(learner(), saved, {'custom': {'ilr-field': 'Changed'}}, None,
                          request(), custom_keys={'ilr-field'})

    def test_public_metadata_excludes_private_actor_history_and_values(self):
        actual, _ = policy.resolve(learner(), {})
        public = policy.public(actual)
        self.assertEqual(set(public), {'version', 'fields'})
        self.assertTrue(all(set(value) == {'source', 'readOnly'} for value in public['fields'].values()))

    def test_derived_transport_aliases_are_not_an_identity_editing_channel(self):
        actual, displayed = policy.resolve(learner(date_of_birth='1991-06-12', legal_sex='Female',
            address_line_1='1 Street', address_line_3='Town'), {'personalDetails': {
                'age': 999, 'sex': 'Male', 'address': 'Forged address'}})
        self.assertNotEqual(displayed['personalDetails']['age'], 999)
        self.assertEqual(displayed['personalDetails']['sex'], 'Female')
        self.assertEqual(displayed['personalDetails']['address'], '1 Street\nTown')
        self.assertFalse(any(f'personalDetails.{name}' in actual['fields'] for name in policy.DERIVED_PERSONAL))

    def test_malformed_sections_are_rejected_without_attempting_persistence(self):
        with self.assertRaises(policy.PolicyError):
            policy.accept(learner(), {}, {'personalDetails': 'invalid'}, None, request())
