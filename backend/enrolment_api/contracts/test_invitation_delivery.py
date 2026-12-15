"""Persisted fictional invitation lifecycle; outbound network is blocked by ContractRunner."""
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.core import signing
from django.test import TestCase, override_settings
from django.utils import timezone

from . import invitation_workflow as flow
from .domain import ContractConflict
from .models import Contract, ContractScope, ContractInvitation, ContractEvent


class InvitationPersistenceTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.enterContext(patch.dict('os.environ', {
            'CONTRACT_FRONTEND_URL': 'https://enrolment.example.test', 'CONTRACT_EMAIL_DELIVERY_ENABLED': '0'}))
        self.contract = Contract.objects.using('enrolment').create(organisation_id=20,
            draft_answers={'representative': {'email': 'rep@example.test'}},
            draft_source={'representative': {'organisation_id': '20'},
                'fields': {'representative.email': {'value': 'rep@example.test', 'source_entity': 'organisation_contact'}}})
        self.scope = ContractScope.objects.using('enrolment').create(contract=self.contract,
            learner_id=41, programme_source='fictional', programme_ref='MM_L6')
        self.enterContext(patch.object(flow, '_locked_contract',
            return_value=(self.contract, self.scope, 'rep@example.test')))
        learners = self.enterContext(patch.object(flow.EnrolmentUser, 'all_learners'))
        learners.using.return_value.get.return_value = SimpleNamespace(organisation_id=20)

    def copy(self):
        return flow.create_or_retrieve(self.contract.pk, learner_id=41, actor_account_id=101)

    def send(self, **kwargs):
        return flow.send(self.contract.pk, learner_id=41, actor_account_id=101, **kwargs)

    def invitation(self):
        return ContractInvitation.objects.using('enrolment').get()

    def test_existing_random_link_can_be_copied_without_rotation_or_email(self):
        original = ContractInvitation.objects.using('enrolment').create(contract=self.contract, scope=self.scope,
            recipient_email='rep@example.test', token_hash=flow._token_hash('fictional-original'),
            expires_at=timezone.now() + timedelta(days=2))
        with patch.object(flow, '_mail') as mail:
            first, second = self.copy(), self.copy()
        self.assertEqual(first['share_link'], second['share_link'])
        self.assertEqual(first['invitation_id'], str(original.pk))
        self.assertEqual(ContractInvitation.objects.using('enrolment').count(), 1)
        current = self.invitation()
        self.assertEqual(current.token_hash, original.token_hash)
        self.assertEqual(current.expires_at, original.expires_at)
        token = first['share_link'].split('#t=')[1]
        self.assertTrue(flow._valid_link_token(current, token))
        self.assertTrue(flow._valid_link_token(current, 'fictional-original'))
        self.assertEqual(flow._load_invitation_for_token(current.pk, token)[1].pk, current.pk)
        self.assertNotIn(token, str(list(ContractEvent.objects.using('enrolment').values('details'))))
        mail.assert_not_called()

    def test_copy_send_failure_retry_and_duplicate_send_reuse_the_same_invitation(self):
        copied = self.copy(); original = self.invitation()
        result = self.send()
        self.assertEqual(result['delivery'], 'not_sent')
        delivery = ContractEvent.objects.using('enrolment').get(event_type='invitation_delivery')
        self.assertEqual(delivery.details['reason'], 'delivery_disabled')
        self.assertFalse(delivery.details['provider_confirmed_submission'])
        self.assertEqual(self.copy()['share_link'], copied['share_link'])
        with patch.dict('os.environ', {'CONTRACT_EMAIL_DELIVERY_ENABLED': '1'}), \
             patch('login.email_azure.is_configured', return_value=True), \
             patch('login.email_azure.send_mail', return_value=(True, None)) as provider:
            self.assertEqual(self.send()['delivery'], 'sent')
            self.assertTrue(self.send()['already_sent'])
        provider.assert_called_once()
        self.assertEqual(provider.call_args.kwargs['to'], 'rep@example.test')
        self.assertIn(copied['share_link'], provider.call_args.kwargs['text_body'])
        current = self.invitation()
        self.assertEqual(current.pk, original.pk)
        self.assertEqual(current.token_hash, original.token_hash)
        self.assertEqual(current.expires_at, original.expires_at)
        self.assertEqual(self.copy()['share_link'], copied['share_link'])
        self.assertEqual(ContractInvitation.objects.using('enrolment').count(), 1)

    def test_otp_is_still_required_and_consumes_both_legacy_and_copy_links(self):
        copied = self.copy(); token = copied['share_link'].split('#t=')[1]; original = self.invitation()
        with patch.object(flow.secrets, 'randbelow', return_value=123456), patch.object(flow, '_mail', return_value=True) as mail:
            flow.request_otp(original.pk, token=token)
        self.assertEqual(mail.call_args.args[0], 'rep@example.test')
        session = flow.verify_otp(original.pk, token=token, code='123456')
        self.assertEqual(signing.loads(session, salt=flow.SESSION_SALT)['invitation'], str(original.pk))
        self.assertNotEqual(self.invitation().token_hash, original.token_hash)
        with self.assertRaises(ContractConflict):
            flow._load_invitation_for_token(original.pk, token)
        with self.assertRaises(ContractConflict):
            self.copy()
        self.assertEqual(ContractInvitation.objects.using('enrolment').count(), 1)

    def test_signed_link_is_bound_to_identity_generation_scope_email_and_expiry(self):
        token = self.copy()['share_link'].split('#t=')[1]; original = self.invitation()
        self.assertFalse(flow._valid_link_token(original, token + 'x'))
        for field, value in [('token_hash', flow._token_hash('new-generation')), ('scope_id', None),
                              ('recipient_email', 'other@example.test'), ('contract_id', self.scope.pk),
                              ('expires_at', original.expires_at + timedelta(seconds=1))]:
            row = self.invitation(); setattr(row, field, value)
            self.assertFalse(flow._valid_link_token(row, token), field)
        for field, value in [('revoked_at', timezone.now()), ('used_at', timezone.now()),
                              ('expires_at', timezone.now() - timedelta(seconds=1))]:
            ContractInvitation.objects.using('enrolment').filter(pk=original.pk).update(**{field: value})
            with self.assertRaises(ContractConflict):
                flow._load_invitation_for_token(original.pk, token)
            ContractInvitation.objects.using('enrolment').filter(pk=original.pk).update(**{field: getattr(original, field)})

    def test_invalid_public_url_is_rejected_before_any_invitation_or_attempt(self):
        for url in ['http://public.example.test', 'http://localhost:3001@evil.example.test',
                    'https://app.example.test/#secret', 'https://app.example.test/?token=bad', 'https://app.example.test:bad']:
            with patch.dict('os.environ', {'CONTRACT_FRONTEND_URL': url}):
                with self.assertRaises(ContractConflict): self.copy()
                with self.assertRaises(ContractConflict): self.send()
        self.assertFalse(ContractInvitation.objects.using('enrolment').exists())
        self.assertFalse(ContractEvent.objects.using('enrolment').exists())

    def test_uncertain_or_interrupted_delivery_never_blindly_resends(self):
        self.copy(); row = self.invitation()
        attempt = ContractEvent.objects.using('enrolment').create(contract=self.contract,
            event_type='invitation_delivery_attempted', details={'invitation_id': str(row.pk)})
        with patch.object(flow, '_mail') as mail:
            self.assertEqual(self.send()['delivery'], 'in_progress')
            ContractEvent.objects.using('enrolment').filter(pk=attempt.pk).update(occurred_at=timezone.now() - timedelta(minutes=6))
            self.assertEqual(self.send()['delivery'], 'unconfirmed')
        mail.assert_not_called()
        self.assertEqual(ContractInvitation.objects.using('enrolment').count(), 1)
        self.assertTrue(self.copy()['share_link'])

    def test_delivery_attempt_rate_limit_remains_effective_on_retries(self):
        for _ in range(flow.MAX_INVITATIONS_PER_DAY):
            self.assertEqual(self.send()['delivery'], 'not_sent')
        with self.assertRaisesRegex(ContractConflict, 'rate limit'): self.send()
        self.assertEqual(ContractInvitation.objects.using('enrolment').count(), 1)

    def test_provider_failures_have_sanitized_persisted_diagnostics(self):
        with patch.dict('os.environ', {'CONTRACT_EMAIL_DELIVERY_ENABLED': '1'}), \
             patch('login.email_azure.is_configured', return_value=True), \
             patch('login.email_azure.send_mail', return_value=(False, 'graph 403: {"error":{"code":"ErrorAccessDenied","message":"PRIVATE-BODY"}}')):
            self.send()
        record = ContractEvent.objects.using('enrolment').get(event_type='invitation_delivery')
        self.assertEqual(record.details['reason'], 'provider_rejected')
        self.assertEqual(record.details['http_status'], 403)
        self.assertEqual(record.details['provider_error_code'], 'ErrorAccessDenied')
        self.assertNotIn('PRIVATE-BODY', str(record.details))
        with patch.dict('os.environ', {'CONTRACT_EMAIL_DELIVERY_ENABLED': '1'}), \
             patch('login.email_azure.is_configured', return_value=True), \
             patch('login.email_azure.send_mail', side_effect=RuntimeError('PRIVATE-CREDENTIAL')):
            self.assertEqual(self.send()['delivery'], 'unconfirmed')
        latest = ContractEvent.objects.using('enrolment').filter(event_type='invitation_delivery').latest('occurred_at')
        self.assertEqual(latest.details['reason'], 'delivery_unconfirmed')
        self.assertEqual(latest.details['error_type'], 'RuntimeError')
        self.assertTrue(latest.details['traceback'])
        self.assertNotIn('PRIVATE-CREDENTIAL', str(latest.details))
        with patch.object(flow, '_mail') as mail:
            self.assertEqual(self.send()['delivery'], 'unconfirmed')
        mail.assert_not_called()

    @override_settings(SECRET_KEY='new-fictional-key', SECRET_KEY_FALLBACKS=['old-fictional-key'])
    def test_configured_signing_key_fallbacks_work_without_rotating_invitation(self):
        self.copy(); row = self.invitation()
        old = flow._share_token(row, key='old-fictional-key')
        self.assertTrue(flow._valid_link_token(row, old))
        with override_settings(SECRET_KEY_FALLBACKS=[]):
            self.assertFalse(flow._valid_link_token(row, old))
