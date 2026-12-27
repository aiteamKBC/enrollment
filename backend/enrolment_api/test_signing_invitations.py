"""Signing invitation rules and mail rendering without real data or delivery."""
from base64 import b64decode
from email import message_from_bytes
from types import SimpleNamespace
from unittest.mock import patch

import json
from uuid import uuid4
from datetime import timedelta

from django.test import RequestFactory, SimpleTestCase, TestCase
from django.http import JsonResponse
from django.utils import timezone

from programme_suitability.models import SigningInvitation, SigningInvitationAttempt

from login import email_azure
from login.permissions import employer_or_staff
from . import signing_invitations as rules
from .signing_invitation_email import render
from . import signing_invitation_api


class InvitationReadinessTests(SimpleTestCase):
    def setUp(self):
        self.learner = SimpleNamespace(pk=42, username='Test Learner', email='learner@example.test',
                                       line_manager_contact_id=17, organisation_id=3)
        self.manager = SimpleNamespace(pk=17, contact_name='Test Manager', contact_email='manager@example.test')

    def check(self, issued_count, report=True):
        items = [{'key': key, 'title': rules.seed(key)['title'], 'issueId': str(index),
                  'revisionId': None, 'version': 1} if index < issued_count else None
                 for index, key in enumerate(rules.KEYS)]
        with patch.object(rules.EnrolmentUser.all_learners, 'filter') as people, \
                patch.object(rules, '_report_ready', return_value=report), \
                patch.object(rules, '_issued_item', side_effect=items), \
                patch.object(rules, '_learner_access', return_value=True), \
                patch.object(rules, '_manager', return_value=(self.manager, '')):
            people.return_value.first.return_value = self.learner
            return rules.readiness(42)

    def test_zero_seven_and_eight_issued(self):
        for count in (0, 7, 8):
            value = self.check(count)
            self.assertEqual(value['documentsIssued'] + value['reviewsIssued'], count)
            self.assertEqual(value['learnerReady'], count == 8)
            self.assertEqual(value['managerReady'], count == 8)
            self.assertEqual(len(value['missing']), 8 - count)
            self.assertEqual(bool(value['fingerprint']), count == 8)

    def test_finalise_required_even_with_eight_issued(self):
        value = self.check(8, report=False)
        self.assertFalse(value['learnerReady'])
        self.assertFalse(value['managerReady'])

    def test_invalidated_current_issue_is_not_counted(self):
        issue = SimpleNamespace(pk='issue-1', source_id='source-1', template_snapshot={}, issued_at=None)
        root = SimpleNamespace(pk='source-1', status='superseded', form_completed=True)
        with patch.object(rules.IssuedTemplate.objects, 'filter') as issues, \
                patch.object(rules.revisions, 'source_record', return_value=root), \
                patch.object(rules.revisions, 'current_revision', return_value=None):
            issues.return_value.order_by.return_value.first.return_value = issue
            self.assertIsNone(rules._issued_item(self.learner, 'training-plan'))

    def test_manager_without_matching_employer_account_is_blocked(self):
        contact = SimpleNamespace(pk=17, contact_name='Test Manager', contact_email='manager@example.test')
        with patch.object(rules.OrganisationContact.objects, 'filter') as contacts, \
                patch.object(rules.LoginAccount.objects, 'filter') as accounts:
            contacts.return_value.first.return_value = contact
            accounts.return_value.first.return_value = None
            manager, reason = rules._manager(self.learner)
        self.assertIsNone(manager)
        self.assertIn('active employer account', reason)


class InvitationEmailTests(SimpleTestCase):
    def setUp(self):
        self.items = [{'title': rules.seed(key)['title']} for key in rules.KEYS]

    @patch.dict('os.environ', {'KBC_COMPLIANCE_MEETING_URL': 'https://booking.example.test/compliance',
                                'KBC_CONTACT_PHONE': '01634 000000'})
    @patch('enrolment_api.signing_invitation_email.mail_config', return_value={'sender': 'enrolment@example.test'})
    def test_matching_messages_use_real_titles_names_and_role_links(self, _mail):
        manager = render(role='manager', learner_name='Test Learner', manager_name='Test Manager',
                         items=self.items, action_url='https://app.example.test/employers/17/documents')
        learner = render(role='learner', learner_name='Test Learner', manager_name='',
                         items=self.items, action_url='https://app.example.test/learner')
        self.assertIn('Review and Sign Documents', manager[1])
        self.assertIn('Book a Compliance Meeting', manager[1])
        self.assertIn('Test Manager', manager[1])
        self.assertIn('Test Learner', manager[1])
        self.assertIn('Go to My Enrolment', learner[1])
        self.assertNotIn('/employers/', learner[1])
        self.assertIn('cid:kbc-brand-logo', manager[1])
        for item in self.items:
            self.assertIn(item['title'], manager[2])
            self.assertIn(item['title'], learner[2])

    @patch.dict('os.environ', {'KBC_COMPLIANCE_MEETING_URL': ''})
    def test_meeting_link_is_conditional_and_names_are_escaped(self):
        _, html, plain = render(role='manager', learner_name='<Learner>', manager_name='<Manager>',
                                items=self.items, action_url='https://app.example.test/employers/17/documents')
        self.assertNotIn('Book a Compliance Meeting', html)
        self.assertIn('&lt;Manager&gt;', html)
        self.assertIn('<Manager>', plain)

    @patch.dict('os.environ', {'LEARNER_API_REQUIRE_AUTH': '1'})
    @patch('login.permissions.authenticate_request')
    def test_cc_visible_manager_route_does_not_authorise_a_learner(self, authenticate):
        authenticate.return_value = SimpleNamespace(role='learner', subject_id=42)
        request = RequestFactory().get('/employers/17/documents')
        view = employer_or_staff()(lambda _request, employer_id: JsonResponse({'employer': employer_id}))
        self.assertEqual(view(request, employer_id=17).status_code, 403)

    @patch.object(email_azure, 'is_configured', return_value=True)
    @patch.object(email_azure, '_access_token', return_value='test-token')
    @patch.object(email_azure, 'mail_config', return_value={'sender': 'enrolment@example.test'})
    @patch.object(email_azure, '_brand_logo_bytes', return_value=b'png-data')
    @patch.object(email_azure.httpx, 'post')
    def test_graph_mime_contains_real_cc_text_alternative_and_inline_crest(self, post, *_):
        post.return_value.status_code = 202
        sent, _ = email_azure.send_mail(
            to='manager@example.test', cc='learner@example.test', subject='Please sign',
            html_body='<img src="cid:kbc-brand-logo">', text_body='Please sign',
            multipart_alternative=True,
        )
        self.assertTrue(sent)
        kwargs = post.call_args.kwargs
        self.assertEqual(kwargs['headers']['Content-Type'], 'text/plain')
        message = message_from_bytes(b64decode(kwargs['content']))
        self.assertEqual(message['Cc'], 'learner@example.test')
        self.assertIn('text/plain', [part.get_content_type() for part in message.walk()])
        self.assertIn('text/html', [part.get_content_type() for part in message.walk()])
        self.assertIn('image/png', [part.get_content_type() for part in message.walk()])


class InvitationSendingTests(TestCase):
    databases = {'default'}

    def setUp(self):
        self.factory = RequestFactory()
        self.learner = SimpleNamespace(pk=42, username='Test Learner', email='learner@example.test')
        self.manager = SimpleNamespace(pk=17, contact_name='Test Manager', contact_email='manager@example.test')
        self.value = {
            'learner': self.learner, 'manager': self.manager, 'items': [{'title': 'Training Plan'}],
            'missing': [], 'documentsIssued': 4, 'reviewsIssued': 4, 'reportReady': True,
            'fingerprint': 'a' * 64, 'learnerReady': True, 'managerReady': True,
            'learnerReason': '', 'managerReason': '',
        }

    def request(self, role='manager', resend=False, key=None, staff=True):
        body = json.dumps({'requestKey': str(key or uuid4()), 'resend': resend})
        request = self.factory.post('/signing-invitations/', body, content_type='application/json')
        request.user = SimpleNamespace(is_authenticated=staff, is_active=True, is_staff=staff,
                                       is_superuser=False, pk=7)
        request._dont_enforce_csrf_checks = True
        return signing_invitation_api.send_invitation(request, 42, role)

    @patch.object(signing_invitation_api, 'readiness')
    def test_readiness_endpoint_reports_both_channels(self, ready):
        ready.return_value = self.value
        request = self.factory.get('/signing-invitations/')
        request.user = SimpleNamespace(is_authenticated=True, is_active=True, is_staff=True,
                                       is_superuser=False, pk=7)
        response = signing_invitation_api.invitation_state(request, 42)
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.content)
        self.assertEqual((data['documentsIssued'], data['reviewsIssued']), (4, 4))
        self.assertTrue(data['learner']['ready'])
        self.assertTrue(data['manager']['ready'])

    @patch.dict('os.environ', {'FRONTEND_URL': 'https://app.example.test'})
    @patch.object(signing_invitation_api, 'readiness')
    @patch.object(email_azure, 'is_configured', return_value=True)
    @patch.object(email_azure, 'send_mail')
    def test_manager_cc_duplicate_retry_and_explicit_resend(self, mail, _configured, ready):
        ready.return_value = self.value
        mail.return_value = True, None
        key = uuid4()
        self.assertEqual(self.request(key=key).status_code, 200)
        self.assertEqual(mail.call_args.kwargs['to'], 'manager@example.test')
        self.assertEqual(mail.call_args.kwargs['cc'], 'learner@example.test')
        self.assertIn('https://app.example.test/employers/17/documents', mail.call_args.kwargs['html_body'])
        self.assertNotIn('token=', mail.call_args.kwargs['html_body'])
        self.assertEqual(self.request(key=key).status_code, 200)
        self.assertEqual(mail.call_count, 1)
        self.assertEqual(self.request().status_code, 409)
        self.assertEqual(mail.call_count, 1)
        self.assertEqual(self.request(resend=True).status_code, 200)
        self.assertEqual(mail.call_count, 2)
        self.assertEqual(SigningInvitationAttempt.objects.filter(resend=True).count(), 1)
        self.assertEqual(SigningInvitation.objects.get().status, 'sent')

    @patch.dict('os.environ', {'FRONTEND_URL': 'https://app.example.test'})
    @patch.object(signing_invitation_api, 'readiness')
    @patch.object(email_azure, 'is_configured', return_value=True)
    @patch.object(email_azure, 'send_mail', return_value=(False, 'provider rejected'))
    def test_failed_delivery_is_recorded_and_requires_explicit_retry(self, mail, _configured, ready):
        ready.return_value = self.value
        self.assertEqual(self.request(role='learner').status_code, 502)
        row = SigningInvitation.objects.get()
        self.assertEqual(row.status, 'failed')
        self.assertIsNone(row.sent_at)
        self.assertEqual(SigningInvitationAttempt.objects.get().provider_error, 'provider rejected')
        self.assertEqual(self.request(role='learner').status_code, 409)
        self.assertEqual(mail.call_count, 1)

    @patch.object(signing_invitation_api, 'readiness')
    def test_unauthorised_caller_cannot_send(self, ready):
        self.assertEqual(self.request(staff=False).status_code, 401)
        ready.assert_not_called()

    def test_stale_sending_attempt_is_reported_as_unknown(self):
        row = SigningInvitation.objects.create(
            learner_id=42, role='manager', package_fingerprint='a' * 64,
            recipient_email='manager@example.test', cc_email='learner@example.test',
        )
        SigningInvitation.objects.filter(pk=row.pk).update(updated_at=timezone.now() - timedelta(minutes=11))
        row.refresh_from_db()
        self.assertEqual(signing_invitation_api._public_state(row)['status'], 'unknown')
