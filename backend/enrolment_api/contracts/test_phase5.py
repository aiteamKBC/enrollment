"""Isolated invitation tests: no database schema, transport, or live employer."""
from contextlib import nullcontext
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.core import signing
from django.test import RequestFactory, SimpleTestCase
from django.utils import timezone
from login import invitations as _login_invitations  # Load decorators before atomic is mocked.

from .domain import ContractConflict
from . import http_api, invitation_workflow as flow


class InvitationTests(SimpleTestCase):
    def setUp(self):
        self.now = timezone.now()
        self.contract = SimpleNamespace(pk='contract-1', organisation_id=20, status='draft',
            draft_answers={'representative': {'email': 'rep@example.test'}},
            draft_source={'representative': {'organisation_id': '20'},
                'fields': {'representative.email': {'value': 'rep@example.test',
                    'source_entity': 'organisation_contact', 'source_record_id': '31'}}},
            revision=1, save=Mock())
        self.scope = SimpleNamespace(pk='scope-1', learner_id=10)
        self.invitation = SimpleNamespace(pk='inv-1', contract=self.contract, contract_id='contract-1',
            scope_id='scope-1', recipient_email='rep@example.test',
            token_hash=flow._token_hash('secret'), expires_at=self.now + timedelta(days=1),
            revoked_at=None, used_at=None, email_verified_at=None, otp_hash=None,
            otp_expires_at=None, otp_attempts=0, save=Mock())

    def test_only_own_learner_and_enrolment_admin_can_create(self):
        manager = Mock()
        with patch.object(flow.LoginAccount, 'objects', manager):
            manager.using.return_value.get.return_value = SimpleNamespace(role='learner',
                subject_type='learner', subject_id=10)
            self.assertEqual(flow._actor(1, 10).subject_id, 10)
            with self.assertRaises(ContractConflict):
                flow._actor(1, 11)
            manager.using.return_value.get.return_value = SimpleNamespace(role='admin',
                subject_type='staff', subject_id=4)
            with patch('enrolment_api.auth._accesses_of', return_value={'enrolment'}):
                self.assertEqual(flow._actor(1, 10).role, 'admin')
            with patch('enrolment_api.auth._accesses_of', return_value=set()):
                with self.assertRaises(ContractConflict):
                    flow._actor(1, 10)

    def test_contract_scope_and_organisation_are_checked(self):
        contracts, scopes, learners = Mock(), Mock(), Mock()
        contracts.using.return_value.select_for_update.return_value.get.return_value = self.contract
        scopes.using.return_value.get.return_value = self.scope
        learners.using.return_value.only.return_value = learners.using.return_value
        learners.using.return_value.get.return_value = SimpleNamespace(organisation_id=20)
        learners.using.return_value.only.return_value = learners.using.return_value
        with patch.object(flow.Contract, 'objects', contracts), patch.object(flow.ContractScope, 'objects', scopes), \
             patch.object(flow.EnrolmentUser, 'all_learners', learners), patch.object(flow, '_actor') as actor:
            self.assertEqual(flow._locked_contract('contract-1', 10, 1)[2], 'rep@example.test')
            actor.assert_called_once_with(1, 10)
            scopes.using.return_value.get.assert_called_with(contract=self.contract, learner_id=10, status='active')
            learners.using.return_value.get.return_value.organisation_id = 21
            with self.assertRaises(ContractConflict):
                flow._locked_contract('contract-1', 10, 1)
            learners.using.return_value.get.return_value.organisation_id = 20
            self.contract.draft_source['fields']['representative.email']['value'] = 'other@example.test'
            with self.assertRaises(ContractConflict):
                flow._locked_contract('contract-1', 10, 1)

    def test_duplicate_active_invitation_is_reused_without_contract_creation(self):
        with patch.object(flow.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(flow, '_locked_contract', return_value=(self.contract, self.scope, 'rep@example.test')), \
             patch.object(flow, '_active', return_value=self.invitation), \
             patch.object(flow.Contract, 'objects') as contracts, \
             patch.object(flow.ContractInvitation, 'objects') as invitations:
            existing, token = flow._issue('contract-1', 10, 1, force=False)
        self.assertIs(existing, self.invitation)
        self.assertIsNone(token)
        contracts.create.assert_not_called()
        invitations.using.return_value.create.assert_not_called()

    def test_regeneration_revokes_old_token_and_records_event(self):
        manager = Mock()
        manager.using.return_value.filter.return_value.count.return_value = 0
        manager.using.return_value.filter.return_value.filter.return_value.exists.return_value = False
        invitations = Mock()
        invitations.using.return_value.create.return_value = self.invitation
        with patch.object(flow.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(flow, '_locked_contract', return_value=(self.contract, self.scope, 'rep@example.test')), \
             patch.object(flow, '_active', return_value=self.invitation), \
             patch.object(flow.ContractEvent, 'objects', manager), \
             patch.object(flow.ContractInvitation, 'objects', invitations), \
             patch.object(flow, '_event') as event:
            fresh, token = flow._issue('contract-1', 10, 1, force=True)
        self.assertIs(fresh, self.invitation)
        self.assertEqual(len(token) >= 32, True)
        invitations.using.return_value.filter.return_value.update.assert_called_once()
        self.assertEqual(invitations.using.return_value.create.call_args.kwargs['token_hash'], flow._token_hash(token))
        event.assert_called_once()

    def test_invitation_and_otp_rate_limits(self):
        events = Mock()
        events.using.return_value.filter.return_value.count.return_value = flow.MAX_INVITATIONS_PER_DAY
        with patch.object(flow.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(flow, '_locked_contract', return_value=(self.contract, self.scope, 'rep@example.test')), \
             patch.object(flow, '_active', return_value=None), \
             patch.object(flow.ContractEvent, 'objects', events):
            with self.assertRaisesRegex(ContractConflict, 'rate limit'):
                flow._issue('contract-1', 10, 1, force=True)
        events.using.return_value.filter.return_value.count.return_value = flow.MAX_OTPS_PER_HOUR
        with patch.object(flow.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(flow, '_load_invitation_for_token', return_value=(self.contract, self.invitation)), \
             patch.object(flow.ContractEvent, 'objects', events), \
             patch.object(flow, '_mail') as mail:
            with self.assertRaisesRegex(ContractConflict, 'wait'):
                flow.request_otp('inv-1', token='secret')
        mail.assert_not_called()

    def test_link_fragment_and_templates_do_not_put_secret_in_request_path(self):
        link = flow.share_link('inv-1', 'secret', frontend_url='https://app.example.test')
        self.assertEqual(link, 'https://app.example.test/contract-invitation/inv-1#t=secret')
        self.assertNotIn('?token=', link)
        self.assertIn('noreferrer', flow.invitation_message(link)[1])
        self.assertIn('Open your agreement directly', flow.invitation_message(link)[2])
        self.assertNotIn('verification code', flow.invitation_message(link)[2].lower())
        self.assertIn('renewed', flow.invitation_message(link, resend=True)[0])
        self.assertIn('10 minutes', flow.otp_message('123456')[2])

    def test_invitation_configuration_rejects_http_and_malformed_urls(self):
        for url in ('http://localhost:3001', 'https://user:pass@app.example.test',
                    'https://app.example.test?token=secret', 'https://app.example.test#secret'):
            with self.subTest(url=url), self.assertRaisesRegex(ContractConflict, 'secure frontend URL'):
                flow.share_link('inv-1', 'secret', frontend_url=url)

    def test_otp_is_sent_only_to_stored_recipient_and_not_returned(self):
        events = Mock()
        events.using.return_value.filter.return_value.count.return_value = 0
        events.using.return_value.filter.return_value.filter.return_value.exists.return_value = False
        with patch.object(flow.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(flow, '_load_invitation_for_token', return_value=(self.contract, self.invitation)), \
             patch.object(flow.ContractEvent, 'objects', events), \
             patch.object(flow, '_event'), patch.object(flow, '_mail', return_value=True) as mail:
            result = flow.request_otp('inv-1', token='secret')
        self.assertEqual(result, {'delivery': 'sent'})
        self.assertEqual(mail.call_args.args[0], 'rep@example.test')
        self.assertEqual(len(self.invitation.otp_hash), 64)
        self.assertNotIn('code', result)

    def test_invalid_revoked_and_expired_link_tokens_never_reach_draft(self):
        invitations = Mock()
        invitations.using.return_value.get.return_value = self.invitation
        with patch.object(flow.ContractInvitation, 'objects', invitations):
            with self.assertRaises(ContractConflict):
                flow._load_invitation_for_token('inv-1', 'wrong')
            self.invitation.revoked_at = timezone.now()
            with self.assertRaises(ContractConflict):
                flow._load_invitation_for_token('inv-1', 'secret')
            self.invitation.revoked_at = None
            self.invitation.expires_at = timezone.now() - timedelta(seconds=1)
            with self.assertRaises(ContractConflict):
                flow._load_invitation_for_token('inv-1', 'secret')
        with self.assertRaises(ContractConflict):
            flow.verified_draft('not-a-signed-session')

    def test_wrong_otp_attempt_persists_and_correct_otp_consumes_link(self):
        self.invitation.otp_hash = flow._otp_hash('inv-1', '123456')
        self.invitation.otp_expires_at = self.now + timedelta(minutes=5)
        with patch.object(flow.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(flow, '_load_invitation_for_token', return_value=(self.contract, self.invitation)), \
             patch.object(flow, '_event'):
            with self.assertRaises(ContractConflict):
                flow.verify_otp('inv-1', token='secret', code='000000')
            self.assertEqual(self.invitation.otp_attempts, 1)
            self.assertEqual(self.invitation.save.call_args.kwargs['update_fields'], ['otp_attempts'])
            session = flow.verify_otp('inv-1', token='secret', code='123456')
        self.assertEqual(self.invitation.otp_attempts, 2)
        self.assertIsNone(self.invitation.otp_hash)
        self.assertNotEqual(self.invitation.token_hash, flow._token_hash('secret'))
        payload = signing.loads(session, salt=flow.SESSION_SALT)
        self.assertEqual(payload['contract'], 'contract-1')

    def test_expiry_revocation_and_attempt_limit(self):
        self.invitation.expires_at = self.now - timedelta(seconds=1)
        self.assertEqual(flow.invitation_status(self.invitation), 'expired')
        self.invitation.revoked_at = self.now
        self.assertEqual(flow.invitation_status(self.invitation), 'revoked')
        self.invitation.revoked_at = None
        self.invitation.otp_hash = flow._otp_hash('inv-1', '123456')
        self.invitation.otp_expires_at = self.now - timedelta(seconds=1)
        with patch.object(flow.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(flow, '_load_invitation_for_token', return_value=(self.contract, self.invitation)):
            with self.assertRaises(ContractConflict):
                flow.verify_otp('inv-1', token='secret', code='123456')
            self.invitation.otp_expires_at = self.now + timedelta(minutes=5)
            self.invitation.otp_attempts = flow.MAX_OTP_ATTEMPTS
            with self.assertRaises(ContractConflict):
                flow.verify_otp('inv-1', token='secret', code='123456')

    def test_session_is_contract_scoped_and_revocation_invalidates_it(self):
        self.invitation.email_verified_at = self.now
        payload = {'invitation': 'inv-1', 'contract': 'contract-1',
            'verified_at': self.now.isoformat(), 'generation': self.invitation.token_hash}
        session = signing.dumps(payload, salt=flow.SESSION_SALT)
        with self.assertRaises(ContractConflict):
            flow._verified_context(session, contract_id='another-contract')
        contracts, invitations, scopes, learners = Mock(), Mock(), Mock(), Mock()
        contracts.using.return_value.get.return_value = self.contract
        invitations.using.return_value.get.return_value = self.invitation
        scopes.using.return_value.get.return_value = self.scope
        learners.using.return_value.only.return_value = learners.using.return_value
        learners.using.return_value.get.return_value = SimpleNamespace(organisation_id=20)
        with patch.object(flow.Contract, 'objects', contracts), \
             patch.object(flow.ContractInvitation, 'objects', invitations), \
             patch.object(flow.ContractScope, 'objects', scopes), \
             patch.object(flow.EnrolmentUser, 'all_learners', learners):
            self.assertEqual(flow._verified_context(session)[0].pk, 'contract-1')
            self.invitation.revoked_at = timezone.now()
            with self.assertRaises(ContractConflict):
                flow._verified_context(session)
            self.invitation.revoked_at = None
            self.invitation.expires_at = timezone.now() - timedelta(seconds=1)
            with self.assertRaises(ContractConflict):
                flow._verified_context(session)
        with patch.object(flow.signing, 'loads', side_effect=signing.SignatureExpired('old')):
            with self.assertRaises(ContractConflict):
                flow._verified_context(session)

    def test_verified_draft_resume_and_save_have_no_provisioning(self):
        self.contract.revision = 4
        self.contract.current_issue_id = None
        self.contract.status = 'invited'
        with patch.object(flow, '_verified_context', return_value=(self.contract, self.invitation)), \
             patch.object(flow.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(flow, '_event'), \
             patch('enrolment_api.contracts.services.save_draft', return_value=SimpleNamespace(revision=5)) as save, \
             patch('enrolment_api.contracts.services._account') as account:
            draft = flow.verified_draft('session')
            result = flow.save_verified_draft('session', 'contract-1',
                {'functional_skills': {'opt_in': False}}, expected_revision=4)
        self.assertEqual(draft['revision'], 4)
        self.assertEqual(result['revision'], 5)
        save.assert_called_once()
        account.assert_not_called()

    def test_continue_saves_and_confirms_the_current_section_before_recording_progress(self):
        from . import contact_edits, domain, services
        draft = SimpleNamespace(pk=self.contract.pk, revision=2, draft_source={}, draft_answers={}, current_issue_id=None)
        confirmed = SimpleNamespace(**{**vars(draft), 'revision': 3})
        completed = SimpleNamespace(revision=4)
        actions = Mock()
        actions.save.return_value = draft
        actions.confirm.return_value = confirmed
        actions.progress.return_value = completed
        progress = {'lastSection': 1, 'maxReached': 1}
        layout = [{'key': 'employer', 'fields': [{'path': 'organisation.city'}]}]
        answers = {'organisation': {'city': 'Canterbury'}}
        with patch.object(flow, '_verified_context', return_value=(self.contract, self.invitation)), \
             patch.object(flow.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(flow, '_event'), patch.object(services, '_contract_layout', return_value=layout), \
             patch.object(domain, 'issuance_missing', return_value=[]), \
             patch.object(services, '_missing_section_confirmations', return_value=[]), \
             patch.object(contact_edits, 'commit', return_value=draft), \
             patch.object(services, 'save_draft', actions.save), \
             patch.object(services, 'confirm_section', actions.confirm), \
             patch.object(services, 'save_representative_progress', actions.progress):
            result = flow.save_verified_draft('session', self.contract.pk, answers, expected_revision=1,
                progress=progress, advance_from=0, confirm_current_section=True, return_contract=True)
        self.assertIs(result, completed)
        self.assertEqual([call[0] for call in actions.mock_calls], ['save', 'confirm', 'progress'])
        actions.confirm.assert_called_once_with(self.contract.pk, 'employer', expected_revision=2)
        actions.progress.assert_called_once_with(self.contract.pk, progress, expected_revision=3)

    def test_delivery_failure_is_retryable_without_account_creation(self):
        with patch.dict('os.environ', {'CONTRACT_FRONTEND_URL': 'https://localhost:3001'}), \
             patch.object(flow.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(flow, '_locked_contract', return_value=(self.contract, self.scope, 'rep@example.test')), \
             patch.object(flow, '_active', return_value=None), \
             patch.object(flow, '_issue', return_value=(self.invitation, 'secret')) as issue, \
             patch.object(flow, '_mail', return_value=False), patch.object(flow, '_event'), \
             patch('enrolment_api.contracts.services._account') as account:
            result = flow.send('contract-1', learner_id=10, actor_account_id=1, resend=True)
        self.assertEqual(result['delivery'], 'not_sent')
        self.assertTrue(issue.call_args.kwargs['force'])
        account.assert_not_called()

    def test_delivery_uses_new_invitation_recipient_after_generation(self):
        self.invitation.recipient_email = 'new@example.test'
        with patch.dict('os.environ', {'CONTRACT_FRONTEND_URL': 'https://localhost:3001'}), \
             patch.object(flow.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(flow, '_locked_contract', return_value=(self.contract, self.scope, 'new@example.test')), \
             patch.object(flow, '_active', return_value=None), \
             patch.object(flow, '_issue', return_value=(self.invitation, 'secret')), \
             patch.object(flow, '_mail', return_value=True) as mail, patch.object(flow, '_event'):
            flow.send('contract-1', learner_id=10, actor_account_id=1, resend=True)
        self.assertEqual(mail.call_args.args[0], 'new@example.test')

    def test_unconfigured_transport_never_receives_secret_body(self):
        from login import email_azure
        with patch.object(email_azure, 'is_configured', return_value=False), \
             patch.object(email_azure, 'send_mail') as send:
            self.assertFalse(flow._mail('rep@example.test', flow.otp_message('123456')))
        send.assert_not_called()

    def test_real_transport_needs_explicit_flag_and_provider_confirmation(self):
        from login import email_azure
        message = flow.invitation_message('https://example.test/fictional')
        with patch.object(flow.settings, 'CONTRACT_PHASE7_ISOLATED', False, create=True), \
             patch.object(email_azure, 'is_configured', return_value=True), \
             patch.object(email_azure, 'send_mail', return_value=(True, 'accepted')) as deliver, \
             patch.dict('os.environ', {'CONTRACT_EMAIL_DELIVERY_ENABLED': '0'}):
            self.assertFalse(flow._mail('fictional@example.test', message))
            deliver.assert_not_called()
        with patch.object(flow.settings, 'CONTRACT_PHASE7_ISOLATED', False, create=True), \
             patch.object(email_azure, 'is_configured', return_value=True), \
             patch.object(email_azure, 'send_mail', return_value=(True, 'accepted')) as deliver, \
             patch.dict('os.environ', {'CONTRACT_EMAIL_DELIVERY_ENABLED': '1'}):
            self.assertTrue(flow._mail('fictional@example.test', message))
            deliver.assert_called_once()

    def test_spent_link_can_resume_only_through_new_email_challenge(self):
        invitations, contracts, scopes, learners, events = Mock(), Mock(), Mock(), Mock(), Mock()
        invitations.using.return_value.get.return_value = self.invitation
        invitations.using.return_value.select_for_update.return_value.get.return_value = self.invitation
        contracts.using.return_value.select_for_update.return_value.get.return_value = self.contract
        scopes.using.return_value.get.return_value = self.scope
        learners.using.return_value.only.return_value = learners.using.return_value
        learners.using.return_value.get.return_value = SimpleNamespace(organisation_id=20)
        events.using.return_value.filter.return_value.exists.return_value = True
        events.using.return_value.filter.return_value.count.return_value = 0
        events.using.return_value.filter.return_value.filter.return_value.exists.return_value = False
        with patch.object(flow.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(flow.ContractInvitation, 'objects', invitations), \
             patch.object(flow.Contract, 'objects', contracts), \
             patch.object(flow.ContractScope, 'objects', scopes), \
             patch.object(flow.EnrolmentUser, 'all_learners', learners), \
             patch.object(flow.ContractEvent, 'objects', events), \
             patch.object(flow, '_event'), patch.object(flow, '_mail', return_value=True) as mail, \
             patch.object(flow.secrets, 'randbelow', return_value=123456):
            self.assertEqual(flow.request_resume_otp('inv-1'), {'delivery': 'sent'})
            self.assertEqual(mail.call_args.args[0], 'rep@example.test')
            self.assertIsNone(self.invitation.email_verified_at)
            session = flow.verify_resume_otp('inv-1', code='123456')
        self.assertEqual(signing.loads(session, salt=flow.SESSION_SALT)['contract'], 'contract-1')
        self.assertIsNotNone(self.invitation.email_verified_at)
        self.assertIsNone(self.invitation.otp_hash)

    def test_unverified_invitation_id_cannot_request_resume_code(self):
        invitations, contracts, events = Mock(), Mock(), Mock()
        invitations.using.return_value.get.return_value = self.invitation
        invitations.using.return_value.select_for_update.return_value.get.return_value = self.invitation
        contracts.using.return_value.select_for_update.return_value.get.return_value = self.contract
        events.using.return_value.filter.return_value.exists.return_value = False
        with patch.object(flow.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(flow.ContractInvitation, 'objects', invitations), \
             patch.object(flow.Contract, 'objects', contracts), \
             patch.object(flow.ContractEvent, 'objects', events), patch.object(flow, '_mail') as mail:
            with self.assertRaises(ContractConflict):
                flow.request_resume_otp('inv-1')
        mail.assert_not_called()

    def test_direct_link_creates_scoped_session_without_changing_otp_or_token(self):
        self.contract.current_issue_id = None
        events = Mock()
        events.using.return_value.filter.return_value.count.return_value = 0
        original_hash = self.invitation.token_hash
        with patch.object(flow.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(flow, '_load_invitation_for_token', return_value=(self.contract, self.invitation)) as loaded, \
             patch.object(flow.ContractEvent, 'objects', events), patch.object(flow, '_event') as event:
            session = flow.open_direct_link('inv-1', token='secret')
        loaded.assert_called_once_with('inv-1', 'secret', lock=True, read_signed=True, open_handover=True)
        payload = signing.loads(session, salt=flow.SESSION_SALT)
        self.assertEqual((payload['contract'], payload['invitation'], payload['generation']),
                         ('contract-1', 'inv-1', original_hash))
        self.assertEqual(payload['access'], 'link')
        self.assertIsNone(self.invitation.email_verified_at)
        self.assertEqual(self.invitation.token_hash, original_hash)
        self.assertEqual(event.call_args.args[1], 'direct_link_access')
        self.assertNotIn('secret', str(event.call_args))
        cookie = http_api._session_response({'opened': True}, session).cookies[http_api.COOKIE]
        self.assertEqual(int(cookie['max-age']), 3600)

    def test_agreement_activity_renews_the_cookie_up_to_the_original_deadline(self):
        issued_at = int(self.now.timestamp())
        payload = {'invitation': 'inv-1', 'contract': 'contract-1', 'generation': self.invitation.token_hash,
                   'access': 'link', 'session_id': 'session-1', 'started_at': issued_at}
        with patch('django.core.signing.time.time', return_value=issued_at):
            session = signing.dumps(payload, salt=flow.SESSION_SALT)

        request = RequestFactory().get('/enrolment_api/contracts/external/draft/')
        request.COOKIES[http_api.COOKIE] = session
        with patch('django.core.signing.time.time', return_value=issued_at + 45 * 60), \
             patch.object(http_api, 'runtime_database', return_value=True), \
             patch.object(flow, '_verified_context', return_value=(self.contract, self.invitation)), \
             patch.object(http_api.services, 'refresh_learner_identity', return_value=self.contract), \
             patch.object(http_api, '_draft', return_value={'id': 'contract-1'}):
            result = http_api.external_draft(request)
        self.assertEqual(result.status_code, 200)
        cookie = result.cookies[http_api.COOKIE]
        self.assertEqual(int(cookie['max-age']), 3600)

        with patch('django.core.signing.time.time', return_value=issued_at + 61 * 60):
            self.assertIsNone(flow.renew_direct_session(session))
            self.assertEqual(flow.session_payload(cookie.value), payload)

        renewed = cookie.value
        for minutes in range(90, 451, 45):
            with patch('django.core.signing.time.time', return_value=issued_at + minutes * 60):
                renewed, max_age = flow.renew_direct_session(renewed)
        self.assertEqual(max_age, 30 * 60)
        with patch('django.core.signing.time.time', return_value=issued_at + 8 * 60 * 60):
            with self.assertRaisesRegex(ContractConflict, 'session is invalid or expired'):
                flow.session_payload(renewed)

    def test_session_renewal_checks_the_session_and_does_not_load_or_save_answers(self):
        request = RequestFactory().post('/enrolment_api/contracts/external/session/renew/')
        request._dont_enforce_csrf_checks = True
        request.COOKIES[http_api.COOKIE] = 'session'
        with patch.object(http_api, 'runtime_database', return_value=True), \
             patch.object(flow, '_verified_context', return_value=(self.contract, self.invitation)) as verify, \
             patch.object(flow, 'renew_direct_session', return_value=('renewed', 3600)), \
             patch.object(http_api, '_draft') as draft, patch.object(flow, 'save_verified_draft') as save:
            result = http_api.external_session_renew(request)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.cookies[http_api.COOKIE].value, 'renewed')
        verify.assert_called_once_with('session')
        draft.assert_not_called()
        save.assert_not_called()

    def test_direct_link_session_rechecks_contract_scope_generation_and_revocation(self):
        issued_at = self.now.timestamp()
        with patch('django.core.signing.time.time', return_value=issued_at):
            session = signing.dumps({'invitation': 'inv-1', 'contract': 'contract-1',
                'generation': self.invitation.token_hash, 'access': 'link', 'session_id': 'session-1'},
                salt=flow.SESSION_SALT)
        contracts, invitations, scopes, learners = Mock(), Mock(), Mock(), Mock()
        contracts.using.return_value.get.return_value = self.contract
        invitations.using.return_value.get.return_value = self.invitation
        scopes.using.return_value.get.return_value = self.scope
        learners.using.return_value.only.return_value = learners.using.return_value
        learners.using.return_value.get.return_value = SimpleNamespace(organisation_id=20)
        with patch.object(flow.Contract, 'objects', contracts), \
             patch.object(flow.ContractInvitation, 'objects', invitations), \
             patch.object(flow.ContractScope, 'objects', scopes), \
             patch.object(flow.EnrolmentUser, 'all_learners', learners), \
             patch.object(flow, 'has_direct_link_access', return_value=True), \
             patch.object(flow.ContractEvent, 'objects') as events:
            events.using.return_value.filter.return_value.exists.return_value = False
            with patch('django.core.signing.time.time', return_value=issued_at + 30 * 60):
                self.assertIs(flow._verified_context(session)[0], self.contract)
            with patch('django.core.signing.time.time', return_value=issued_at + 61 * 60):
                with self.assertRaisesRegex(ContractConflict, 'session is invalid or expired'):
                    flow._verified_context(session)
            with self.assertRaises(ContractConflict):
                flow._verified_context(session, contract_id='another-contract')
            self.invitation.revoked_at = timezone.now()
            with self.assertRaises(ContractConflict): flow._verified_context(session)
            self.invitation.revoked_at = None
            self.invitation.token_hash = flow._token_hash('rotated')
            with self.assertRaises(ContractConflict): flow._verified_context(session)
            self.invitation.token_hash = flow._token_hash('secret')
            events.using.return_value.filter.return_value.exists.return_value = True
            with self.assertRaises(ContractConflict): flow._verified_context(session)

    def test_signed_direct_link_is_read_only_and_recipient_bound(self):
        self.contract.status = 'completed'
        self.invitation.used_at = timezone.now()
        invitations, contracts, scopes, learners = Mock(), Mock(), Mock(), Mock()
        invitations.using.return_value.get.return_value = self.invitation
        invitations.using.return_value.select_for_update.return_value.get.return_value = self.invitation
        contracts.using.return_value.select_for_update.return_value.get.return_value = self.contract
        scopes.using.return_value.get.return_value = self.scope
        learners.using.return_value.get.return_value = SimpleNamespace(organisation_id=20)
        with patch.object(flow.ContractInvitation, 'objects', invitations), \
             patch.object(flow.Contract, 'objects', contracts), \
             patch.object(flow.ContractScope, 'objects', scopes), \
             patch.object(flow.EnrolmentUser, 'all_learners', learners), \
             patch.object(flow, '_signed_read_allowed', return_value=True):
            self.assertIs(flow._load_invitation_for_token('inv-1', 'secret', lock=True, read_signed=True)[0], self.contract)
            with self.assertRaises(ContractConflict):
                flow._load_invitation_for_token('inv-1', 'secret', lock=True)
            self.contract.draft_answers['representative']['email'] = 'different@example.test'
            with self.assertRaises(ContractConflict):
                flow._load_invitation_for_token('inv-1', 'secret', lock=True, read_signed=True)
