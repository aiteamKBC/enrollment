"""Learner routes and safe delivery with fictional records; no DB or network."""
import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import RequestFactory, SimpleTestCase
from django.utils import timezone

from . import phase9_api as api, invitation_workflow as flow
from .phase9_api import _missing_information as invitation_missing
from .domain import issuance_missing, validated_answers
from .form_layout import redesign_layout
from .status_presentation import readiness


class LearnerInvitationActionTests(SimpleTestCase):
    def eligible_answers(self):
        return {'organisation': {'name': 'Fictional Ltd', 'address_1': '1 Example Street',
                    'city': 'London', 'postcode': 'E1 1AA'},
                'representative': {'name': 'Example Rep', 'email': 'rep@example.test'},
                'learner': {'name': 'Example Learner', 'email': 'learner@example.test', 'phone': '100'},
                'programme': {'programme_ref': 'MM_L6', 'title': 'Marketing Manager Level 6', 'level': 6,
                    'planned_start_date': '2027-02-01', 'planned_end_date': '2028-11-30',
                    'duration_months': 22, 'total_cost': '9000', 'schedule': {'modules': [{'id': 'fictional'}]}}}

    def setUp(self):
        self.enterContext(patch.dict('os.environ', {'CONTRACT_FRONTEND_URL': 'https://localhost:3001'}))
        self.enterContext(patch('socket.socket.connect', side_effect=AssertionError('Offline contract test')))
        self.enterContext(patch.object(api.base, 'runtime_database', return_value=True))
        self.enterContext(patch.object(api.prerequisite, 'enabled', return_value=True))
        self.enterContext(patch.object(api.prerequisite, 'requirement_for', return_value=SimpleNamespace(required=True)))
        self.enterContext(patch.object(api, 'prepare_prefill', return_value={'answers': {}}))
        self.missing = self.enterContext(patch.object(api, '_missing_information', return_value=[]))
        self.version = self.enterContext(patch.object(api, '_version', return_value=object()))
        self.contract = SimpleNamespace(pk='fictional-contract', current_issue_id=None, status='draft')
        self.scope = SimpleNamespace(learner_id=41)
        self.current = self.enterContext(patch.object(api, '_current_contract', return_value=(self.contract, self.scope)))
        self.corrections = self.enterContext(patch.object(api.ContractCorrection, 'objects'))
        self.corrections.using.return_value.filter.return_value.exists.return_value = False
        self.enterContext(patch.object(api.transaction, 'atomic', return_value=nullcontext()))
        self.link = 'https://enrolment.example.test/contract-invitation/fictional#t=fictional-secret'
        self.status = self.enterContext(patch.object(api, '_status', side_effect=lambda _id, share_link=None: {
            'required': True, 'complete': False, 'shareLink': share_link,
        }))
        self.mail = self.enterContext(patch.object(flow, '_mail', return_value=True))

    def request(self, action, *, learner_id=41):
        request = RequestFactory().post('/enrolment_api/contracts/learner/apprenticeship/41/invitation/',
            json.dumps({'action': action}), content_type='application/json')
        request._dont_enforce_csrf_checks = True
        request.login_account = SimpleNamespace(pk=101, is_active=True, role='learner', subject_type='learner', subject_id=learner_id)
        return api.learner_invitation(request, 'apprenticeship', 41)

    def test_send_reuses_existing_delivery_to_registered_representative_and_records_actual_submission(self):
        invitation = SimpleNamespace(pk='fictional-invitation', recipient_email='james@example.test', contract=self.contract,
            contract_id=self.contract.pk, scope_id='fictional-scope', token_hash=flow._token_hash('fictional-token'),
            expires_at=timezone.now() + flow.INVITATION_TTL)
        with patch.object(flow, '_locked_contract', return_value=(self.contract, self.scope, invitation.recipient_email)), \
             patch.object(flow, '_active', return_value=None), \
             patch.object(flow, '_issue', return_value=(invitation, 'fictional-token')), \
             patch.object(flow, 'share_link', return_value=self.link), \
             patch.object(flow, '_event') as record:
            response = self.request('send')
        self.assertEqual(response.status_code, 200, response.content)
        self.mail.assert_called_once()
        self.assertEqual(self.mail.call_args.args[0], 'james@example.test')
        self.assertIn(self.link, self.mail.call_args.args[1][2])
        delivery = [call for call in record.call_args_list if call.args[1] == 'invitation_delivery']
        self.assertTrue(delivery[0].kwargs['details']['sent'])
        self.assertTrue(delivery[0].kwargs['details']['provider_confirmed_submission'])
        self.status.assert_called_once()

    def test_send_duplicate_is_acknowledged_without_another_email_or_token(self):
        invitation = SimpleNamespace(pk='fictional-invitation')
        events = Mock()
        events.using.return_value.filter.return_value.order_by.return_value.first.side_effect = [
            SimpleNamespace(details={'sent': True}, occurred_at=timezone.now()), None]
        with patch.object(flow, '_locked_contract', return_value=(self.contract, self.scope, 'james@example.test')), \
             patch.object(flow, '_active', return_value=invitation), \
             patch.object(flow.ContractEvent, 'objects', events), patch.object(flow, '_issue') as issue:
            response = self.request('send')
        self.assertEqual(response.status_code, 200, response.content)
        self.mail.assert_not_called(); issue.assert_not_called()

    def test_copy_uses_existing_secure_issuer_without_sending_an_email(self):
        with patch.object(flow, 'create_or_retrieve', return_value={'share_link': self.link}) as create:
            response = self.request('copy')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(json.loads(response.content)['shareLink'], self.link)
        create.assert_called_once_with('fictional-contract', learner_id=41, actor_account_id=101)
        self.mail.assert_not_called()

    def test_copy_never_rotates_an_unretrievable_existing_secret(self):
        with patch.object(flow, 'create_or_retrieve', return_value={'share_link': None}), \
             patch.object(flow, 'regenerate') as regenerate:
            response = self.request('copy')
        self.assertEqual(response.status_code, 409)
        self.mail.assert_not_called(); regenerate.assert_not_called()

    def test_another_learner_cannot_access_the_invitation(self):
        response = self.request('send', learner_id=42)
        self.assertEqual(response.status_code, 404)
        self.current.assert_not_called(); self.mail.assert_not_called()

    def test_learner_status_responses_hide_diagnostics_while_authorised_admin_retains_them(self):
        status = {'required': True, 'complete': False, 'canInvite': False,
            'readiness': [{'detail': 'Missing organisation size', 'action': '/users/contracts'}],
            'missingInformation': ['legal_unavailable'], 'message': 'Unapproved legal terms', 'legalAvailable': False}
        self.status.side_effect = None; self.status.return_value = status
        request = RequestFactory().get('/enrolment_api/contracts/learner/apprenticeship/41/')
        request.login_account = SimpleNamespace(pk=101, is_active=True, role='learner', subject_type='learner', subject_id=41)
        response = api.learner_contract(request, 'apprenticeship', 41)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content), {'required': True, 'complete': False, 'canInvite': False})
        request.login_account = SimpleNamespace(pk=102, is_active=True, role='admin', subject_type='staff', subject_id=1)
        with patch.object(api.base, '_accesses_of', return_value={'enrolment'}):
            response = api.learner_contract(request, 'apprenticeship', 41)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content), status)

    def test_readiness_legal_and_issued_document_protections_block_delivery(self):
        with patch.object(flow, 'send') as send:
            self.missing.return_value = ['representative_missing']
            self.assertEqual(self.request('send').status_code, 409)
            self.missing.return_value = []
            self.version.return_value = None
            self.assertEqual(self.request('send').status_code, 409)
            self.version.return_value = object()
            self.contract.current_issue_id = 'immutable-issued-pdf'
            self.assertEqual(self.request('send').status_code, 409)
            self.contract.current_issue_id = None
            self.corrections.using.return_value.filter.return_value.exists.return_value = True
            self.assertEqual(self.request('copy').status_code, 409)
        send.assert_not_called(); self.mail.assert_not_called()

    def test_missing_size_and_levy_allow_both_invitation_actions_but_not_pdf_issuance(self):
        answers = self.eligible_answers()
        self.missing.side_effect = invitation_missing
        api.prepare_prefill.return_value = {'answers': answers}
        with patch.object(flow, 'send', return_value={}) as send, \
             patch.object(flow, 'create_or_retrieve', return_value={'share_link': self.link}) as copy:
            self.assertEqual(self.request('send').status_code, 200)
            self.assertEqual(self.request('copy').status_code, 200)
        send.assert_called_once(); copy.assert_called_once()
        items = readiness(answers, [], organisation_assigned=True, legal_available=True)
        self.assertTrue(next(row for row in items if row['key'] == 'organisation')['complete'])
        for layout in (None, redesign_layout(refined=True)):
            missing = issuance_missing(answers, False, verified_email=True, form_layout=layout)
            self.assertIn('size_missing', missing); self.assertIn('levy_status_missing', missing)
        for size in (0, -1, True, '12', 1.5):
            with self.subTest(size=size), self.assertRaises(ValueError):
                validated_answers({'organisation': {'size': size}})

    def test_missing_size_and_levy_never_bypass_published_legal_template(self):
        self.missing.side_effect = invitation_missing
        api.prepare_prefill.return_value = {'answers': self.eligible_answers()}
        self.version.return_value = None
        with patch.object(flow, 'send') as send, patch.object(flow, 'create_or_retrieve') as copy:
            for action in ('send', 'copy'):
                self.assertEqual(self.request(action).status_code, 409)
        send.assert_not_called(); copy.assert_not_called(); self.current.assert_not_called()

    def test_other_invitation_identity_and_scope_requirements_remain_mandatory(self):
        from copy import deepcopy
        for section, key in (('organisation', 'name'), ('organisation', 'postcode'),
                             ('representative', 'email'), ('learner', 'phone'), ('programme', 'schedule')):
            answers = deepcopy(self.eligible_answers()); answers[section].pop(key)
            with self.subTest(section=section, key=key):
                self.assertTrue(invitation_missing(answers))
