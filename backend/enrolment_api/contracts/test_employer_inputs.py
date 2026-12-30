"""Employer input policy and transactional employer edits; isolated fixtures only."""
import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase, TestCase
from django.utils import timezone
from learner_api.models import EnrolmentUser, Organisation, OrganisationContact

from . import http_api as api, invitation_workflow as invitations, services
from .contact_edits import PENDING_EMAIL
from .domain import ContractConflict
from .input_rules import input_error, presentation_rules
from .prefill import build_prefill
from .models import Contract, ContractScope, ContractInvitation, ContractEvent


class EmployerInputRulesTests(SimpleTestCase):
    def test_organisation_postcode_uses_uk_format(self):
        for value in ('CT1 1AA', 'sw1a1aa', 'BT1 5GS'):
            with self.subTest(value=value):
                self.assertIsNone(input_error('organisation.postcode', value))
        for value in ('10001', 'K1A 0B1', 'bla bla'):
            with self.subTest(value=value):
                self.assertEqual(input_error('organisation.postcode', value), 'Enter a valid UK postcode.')

    def test_ordinary_input_formats_and_optional_company_number(self):
        for value in (None,'','12345678','SC123456','RS12345C'):
            self.assertIsNone(input_error('organisation.company_registration_number',value))
        for value in ('123','<script>','123456789',12):
            self.assertIsNotNone(input_error('organisation.company_registration_number',value))
        for value in (1,23):self.assertIsNone(input_error('organisation.size',value))
        for value in (0,-1,1.5,True,'23'):self.assertIsNotNone(input_error('organisation.size',value))
        for value in ('Levy','Non levy','Non Levy','Non-levy','Yes','No'):
            self.assertIsNone(input_error('organisation.levy_status',value))
        self.assertIsNotNone(input_error('organisation.levy_status','anything'))
        for value in ('020 7000 0200','+44 7700 900123','020 7000 0200 ext 12'):
            self.assertIsNone(input_error('learner.phone',value))
        for value in ('abc','123','+44<script>','1234567890123456789'):
            self.assertIsNotNone(input_error('learner.phone',value))


    def test_canonical_levy_choices(self):
        self.assertEqual(presentation_rules()['levyStatuses'], ['Levy', 'Non levy'])


class EmployerEditTests(TestCase):
    databases = {'enrolment'}

    def setUp(self):
        self.enterContext(patch.object(api, 'runtime_database', return_value=True))
        self.organisation = Organisation.objects.using('enrolment').create(name='Example Ltd', address_1='1 Example St')
        self.contact = OrganisationContact.objects.using('enrolment').create(
            organisation_id=self.organisation.pk, contact_name='Example Rep', contact_email='rep@example.test',
            contact_phone='020 7000 0200', is_primary=True)
        self.learner = EnrolmentUser.all_learners.using('enrolment').create(
            username='Example Learner', email='learner@example.test', organisation_id=self.organisation.pk,
            phone_number='07700 900123', representative_contact_id=self.contact.pk)
        prepared = build_prefill(learner=self.learner, organisation=self.organisation, contact=self.contact)
        self.contract = Contract.objects.using('enrolment').create(organisation_id=self.organisation.pk,
            status='invited', draft_answers=prepared['answers'], draft_source=prepared['source'])
        self.scope = ContractScope.objects.using('enrolment').create(contract=self.contract, learner_id=self.learner.pk,
            programme_source='fictional', programme_ref='MM_L6')
        self.invitation = ContractInvitation.objects.using('enrolment').create(contract=self.contract, scope=self.scope,
            recipient_email=self.contact.contact_email, token_hash=invitations._token_hash('fixture-token'),
            expires_at=timezone.now() + timedelta(hours=1))
        self.session = invitations.open_direct_link(self.invitation.pk, token='fixture-token')

    def save(self, patch, *, commit=False, session=None):
        self.contract.refresh_from_db(using='enrolment')
        return invitations.save_verified_draft(session or self.session, self.contract.pk, patch,
            expected_revision=self.contract.revision, commit_contacts=commit, return_contract=True)

    def test_autosave_then_commit_updates_exact_records_and_audits(self):
        self.save({'organisation': {'address_1': '2 Example St'}, 'representative': {'phone': ''}})
        self.organisation.refresh_from_db(using='enrolment')
        self.assertEqual(self.organisation.address_1, '1 Example St')
        saved = self.save({}, commit=True)
        self.organisation.refresh_from_db(using='enrolment')
        self.contact.refresh_from_db(using='enrolment')
        self.assertEqual(self.organisation.address_1, '2 Example St')
        self.assertEqual(self.contact.contact_phone, '')
        self.assertEqual(saved.draft_answers['organisation']['address_1'], '2 Example St')
        self.assertEqual(ContractEvent.objects.using('enrolment').filter(
            contract=self.contract, event_type='employer_contact_details_updated').count(), 2)

    def test_master_conflict_keeps_shared_updates_atomic(self):
        self.save({'organisation': {'address_1': '2 Example St'}, 'representative': {'phone': '020 7000 0300'}})
        self.contact.contact_phone = '020 7000 0400'
        self.contact.save(using='enrolment', update_fields=['contact_phone'])
        with self.assertRaisesRegex(ContractConflict, 'updated by another user'):
            self.save({}, commit=True)
        self.organisation.refresh_from_db(using='enrolment')
        self.assertEqual(self.organisation.address_1, '1 Example St')

    def test_learner_fields_are_locked_even_when_blank_and_follow_admin_updates(self):
        for patch in ({'learner': {'phone': '07700 900456'}}, {'programme': {'programme_ref': 'ME_L4'}}):
            with self.assertRaises(ContractConflict):
                self.save(patch)
        self.learner.phone_number = '07700 900456'
        self.learner.save(using='enrolment', update_fields=['phone_number'])
        result = services.refresh_learner_identity(self.contract)
        self.assertEqual(result.draft_answers['learner']['phone'], '07700 900456')
        self.assertEqual(invitations._verified_context(self.session)[0].pk, self.contract.pk)

    def test_pending_address_only_takes_over_after_opening_the_private_link(self):
        with patch.object(invitations, '_frontend_url', return_value='https://example.test'), \
             patch.object(invitations, '_mail', return_value=True) as send:
            with self.captureOnCommitCallbacks(using='enrolment', execute=True):
                pending = self.save({'representative': {'email': 'new@example.test'}}, commit=True)
        self.assertEqual(send.call_args.args[0], 'new@example.test')
        self.contact.refresh_from_db(using='enrolment')
        self.assertEqual(self.contact.contact_email, 'rep@example.test')
        self.assertEqual(invitations._active(pending, timezone.now()).pk, self.invitation.pk)
        self.save({'organisation': {'city': 'Canterbury'}}, commit=True)
        target = ContractInvitation.objects.using('enrolment').get(pk=pending.draft_source[PENDING_EMAIL]['invitationId'])
        with self.assertRaises(ContractConflict):
            invitations.open_direct_link(target.pk, token='wrong')
        new_session = invitations.open_direct_link(target.pk, token=invitations._share_token(target))
        self.contact.refresh_from_db(using='enrolment')
        self.assertEqual(self.contact.contact_email, 'new@example.test')
        self.assertEqual(invitations.verified_draft(new_session)['answers']['organisation']['city'], 'Canterbury')
        with self.assertRaises(ContractConflict):
            invitations._verified_context(self.session)
        with self.assertRaises(ContractConflict):
            invitations.open_direct_link(self.invitation.pk, token='fixture-token')

    def test_first_unsigned_edit_unbinds_the_issue_without_generating_another(self):
        self.contract.status = 'awaiting_employer_signature'
        import uuid
        self.contract.current_issue_id = uuid.uuid4()
        self.contract.save(using='enrolment', update_fields=['status', 'current_issue_id'])
        self.assertIsNotNone(self.save({}).current_issue_id)
        edited = self.save({'organisation': {'city': 'Canterbury'}})
        self.assertIsNone(edited.current_issue_id)
        self.assertEqual(edited.status, 'invited')
        self.assertTrue(ContractEvent.objects.using('enrolment').filter(
            contract=self.contract, event_type='unsigned_issue_replaced').exists())

    def test_handover_does_not_change_a_contact_used_as_the_assigned_manager(self):
        self.learner.line_manager_contact_id = self.contact.pk
        self.learner.save(using='enrolment', update_fields=['line_manager_contact_id'])
        with patch.object(invitations, '_frontend_url', return_value='https://example.test'):
            pending = self.save({'representative': {'email': 'new@example.test'}}, commit=True)
        target = ContractInvitation.objects.using('enrolment').get(pk=pending.draft_source[PENDING_EMAIL]['invitationId'])
        invitations.open_direct_link(target.pk, token=invitations._share_token(target))
        self.learner.refresh_from_db(using='enrolment')
        self.contact.refresh_from_db(using='enrolment')
        self.assertEqual(self.learner.line_manager_contact_id, self.contact.pk)
        self.assertEqual(self.contact.contact_email, 'rep@example.test')
        replacement = OrganisationContact.objects.using('enrolment').get(pk=self.learner.representative_contact_id)
        self.assertEqual(replacement.contact_email, 'new@example.test')

    def test_admin_search_returns_all_versions_for_a_matching_learner_and_hides_discarded_draft(self):
        draft = Contract.objects.using('enrolment').create(organisation_id=self.organisation.pk)
        ContractScope.objects.using('enrolment').create(contract=draft, learner_id=self.learner.pk,
            programme_source='fictional', programme_ref='MM_L6')
        request = RequestFactory().get('/admin/', {'groupByLearner': 'true', 'q': str(self.contract.pk)})
        request.login_account = SimpleNamespace(pk=10, role='admin', is_active=True, subject_type='staff')
        with patch.object(api, '_accesses_of', return_value={'enrolment'}):
            payload = json.loads(api.admin_contracts(request).content)
            self.assertEqual(payload['count'], 1)
            self.assertEqual({item['id'] for item in payload['results'][0]['versions']},
                             {str(self.contract.pk), str(draft.pk)})
            services.discard_draft(draft.pk, actor_account_id=10)
            payload = json.loads(api.admin_contracts(request).content)
        self.assertEqual([item['id'] for item in payload['results'][0]['versions']], [str(self.contract.pk)])
        with self.assertRaises(ContractConflict):
            services.discard_draft(self.contract.pk, actor_account_id=10)
