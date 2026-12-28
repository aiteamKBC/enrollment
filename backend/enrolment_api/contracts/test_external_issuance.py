"""Contract-scoped issuance bridge; all records and transport are isolated."""
import json,uuid
from types import SimpleNamespace
from unittest.mock import patch
from django.test import TestCase,RequestFactory
from . import http_api as base,phase8_api as api
from .models import Contract
from .domain import ContractConflict


class ExternalIssuanceTests(TestCase):
    databases={'enrolment'}

    def setUp(self):
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('No external transport')))
        self.enterContext(patch.object(base,'runtime_database',return_value=True))
        self.enabled=self.enterContext(patch.object(api,'enabled',return_value=True))
        self.contract=Contract.objects.using('enrolment').create(organisation_id=20,status='invited')
        self.invitation=SimpleNamespace(pk=uuid.uuid4(),recipient_email='representative@example.test')
        self.verified=self.enterContext(patch.object(api.invitations,'_verified_context',side_effect=lambda *args,**kwargs:(Contract.objects.using('enrolment').get(pk=self.contract.pk),self.invitation)))
        self.enterContext(patch.object(base,'_draft',side_effect=lambda row:{'id':str(row.pk),'revision':row.revision,'status':row.status,'issueId':str(row.current_issue_id)}))
        self.issue=self.enterContext(patch.object(api.phase8,'issue_contract',side_effect=self.issue_fixture))
        self.artifact=self.enterContext(patch.object(api.phase8,'issued_artifact'))

    def issue_fixture(self,contract_id,*,expected_revision,invitation_id,actor_account_id,actor_email):
        row=Contract.objects.using('enrolment').get(pk=contract_id)
        if row.revision!=expected_revision:raise ContractConflict('Contract draft changed or is not issuable.')
        row.current_issue_id=uuid.uuid4();row.status='awaiting_employer_signature';row.save(using='enrolment')

    def request(self,data=None,*,csrf=True,method='post'):
        request=getattr(RequestFactory(),method)('/enrolment_api/contracts/external/draft/issue/',
            json.dumps({'revision':1} if data is None else data),content_type='application/json')
        request._dont_enforce_csrf_checks=csrf
        return api.external_issue(request)

    def test_verified_representative_can_issue_without_admin_and_retry_reuses_exact_issue(self):
        first=self.request();self.assertEqual(first.status_code,201,first.content)
        second=self.request();self.assertEqual(second.status_code,200,second.content)
        self.assertEqual(json.loads(first.content),json.loads(second.content))
        self.issue.assert_called_once_with(self.contract.pk,expected_revision=1,
            invitation_id=self.invitation.pk,actor_account_id=None,actor_email=self.invitation.recipient_email)
        self.assertTrue(self.verified.call_args.kwargs['lock'])
        self.artifact.assert_called_once()

    def test_genuine_requirements_are_reported_and_a_partial_transition_rolls_back(self):
        def fail(*args,**kwargs):
            Contract.objects.using('enrolment').filter(pk=self.contract.pk).update(status='ready_to_issue')
            raise ContractConflict('Contract is not ready: representative_email_confirmation_pending, verified_part_acceptance_missing')
        self.issue.side_effect=fail
        response=self.request();self.assertEqual(response.status_code,409)
        self.assertEqual(json.loads(response.content)['blockers'],['representative_email_confirmation_pending','verified_part_acceptance_missing'])
        self.contract.refresh_from_db();self.assertEqual(self.contract.status,'invited');self.assertIsNone(self.contract.current_issue_id)

    def test_stale_revision_and_invalid_request_body_cannot_issue(self):
        self.assertEqual(self.request({'revision':99}).status_code,409)
        for data in ({'revision':True},{'revision':'1'},{'revision':0},{'revision':1,'contractId':str(uuid.uuid4())}):
            self.assertEqual(self.request(data).status_code,400)
        self.contract.refresh_from_db();self.assertIsNone(self.contract.current_issue_id)

    def test_session_csrf_and_disabled_signing_guards_remain_required(self):
        self.assertEqual(self.request(csrf=False).status_code,403)
        self.verified.side_effect=ContractConflict('Verified contract session is invalid or expired.')
        self.assertEqual(self.request().status_code,401)
        self.enabled.return_value=False
        self.assertEqual(self.request().status_code,503)
        self.issue.assert_not_called()
