"""Employer PDF viewing is optional; exact issue acceptance is still mandatory."""
import base64
import hashlib
from contextlib import nullcontext
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import ANY, Mock, patch

from django.test import SimpleTestCase
from django.utils import timezone
from enrolment_api.document_templates.registry import digest
from . import services, phase8
from .domain import ContractConflict
from .template import approved_terms
from .test_phase8 import fictional_content, drawn_signature


class EmployerOptionalPdfTests(SimpleTestCase):
    def setUp(self):
        self.enterContext(patch('socket.socket.connect', side_effect=AssertionError('No network')))
        content=fictional_content()
        version=SimpleNamespace(pk='fictional-version',document_key='contract-of-services',content=content,
            content_hash=digest(content),approval_note='Fictional test approval')
        approved=approved_terms(version)
        answers={
            'organisation':{'name':'Fictional Ltd','address_1':'1 Example Street','city':'London',
                'postcode':'E1 1AA','size':12,'levy_status':'Non Levy','agreement_type':'fixed','agreement_expires_at':'2028-06-01'},
            'representative':{'name':'Example Rep','email':'rep@example.test','phone':'020 7000 0200','position':'Director','authority_declared':True},
            'learner':{'name':'Example Learner','email':'learner@example.test','phone':'07700 900123'},
            'programme':{'programme_ref':'ME_L4','title':'Marketing Executive Level 4','planned_start_date':'2027-02-01',
                'planned_end_date':'2028-06-01','duration_months':16,'total_cost':'6000'},
            'funding':{'option':'non_levy'},'functional_skills':{'opt_in':False},
            'line_manager':{'same_as_representative':False,'first_name':'Example','surname':'Manager','name':'Example Manager',
                'email':'manager@example.test','phone':'07700 900124','confirmed':True},
            'declarations':{'employer':True,'terms_accepted':True,'terms_version':approved['terms_version']}}
        self.contract=SimpleNamespace(pk='fictional-contract',current_issue_id='fictional-issue',organisation_id=20,
            status='awaiting_employer_signature',template_version_id=version.pk,provider_signature_required=True,
            draft_answers=answers,draft_source={},save=Mock())
        self.raw=b'%PDF-1.4 fictional immutable issue'
        self.sha=hashlib.sha256(self.raw).hexdigest()
        self.issue=SimpleNamespace(pk='fictional-issue',version_id=version.pk,version=version,template_snapshot={
            'templateHash':approved['template_hash'],'termsHash':approved['terms_hash'],'termsVersion':approved['terms_version'],
            'templateContent':deepcopy(content),'contractAnswers':deepcopy(answers),'programmeSnapshot':deepcopy(answers['programme']),
            'organisationId':'20','representative':deepcopy(answers['representative']),'pdfSha256':self.sha})
        now=timezone.now()
        self.invitation=SimpleNamespace(pk='invitation',revoked_at=None,used_at=None,expires_at=now+timedelta(days=1),
            email_verified_at=now,recipient_email='rep@example.test',save=Mock())
        learner=SimpleNamespace(pk=41,organisation_id=20,email='learner@example.test',line_manager_contact_id=None,save=Mock())
        self.enterContext(patch.object(services,'assert_single_database'))
        self.enterContext(patch.object(services.transaction,'atomic',return_value=nullcontext()))
        self.enterContext(patch.object(services,'_contract_layout',return_value=content['formLayout']))
        models={}
        for name in ('Contract','ContractInvitation','ContractScope','ContractCorrection','ContractSignature','ManagerAssignment','ContractEvent'):
            models[name]=self.enterContext(patch.object(getattr(services,name),'objects'))
        models['Contract'].using.return_value.select_for_update.return_value.get.return_value=self.contract
        models['ContractInvitation'].using.return_value.select_for_update.return_value.get.return_value=self.invitation
        models['ContractScope'].using.return_value.select_for_update.return_value.get.return_value=SimpleNamespace(pk='scope',learner_id=41)
        models['ContractCorrection'].using.return_value.filter.return_value.exists.return_value=False
        models['ContractSignature'].using.return_value.filter.return_value.first.return_value=None
        models['ManagerAssignment'].using.return_value.select_for_update.return_value.filter.return_value.first.return_value=None
        self.events=models['ContractEvent'].using.return_value.create
        self.signature_create=models['ContractSignature'].using.return_value.create
        self.signature_create.return_value=SimpleNamespace(pk='signature')
        self.organisations = self.enterContext(patch.object(services.Organisation, 'objects'))
        self.organisation_filter = self.organisations.using.return_value.filter
        self.organisation_filter.return_value.update.return_value = 1
        learners=self.enterContext(patch.object(services.EnrolmentUser,'all_learners'))
        learners.using.return_value.select_for_update.return_value.get.return_value=learner
        issue_manager=self.enterContext(patch('enrolment_api.document_templates.models.IssuedTemplate.objects'))
        issue_manager.using.return_value.get.return_value=self.issue
        renders=self.enterContext(patch('enrolment_api.document_templates.models.RenderHistory.objects'))
        renders.using.return_value.filter.return_value.first.return_value=SimpleNamespace(payload={'pdf':base64.b64encode(self.raw).decode()})
        self.contact=self.enterContext(patch.object(services,'_contract_contact',side_effect=[
            SimpleNamespace(pk=31,full_name='Example Rep'),SimpleNamespace(pk=32,full_name='Example Manager')]))
        self.enterContext(patch.object(services,'_membership',return_value=SimpleNamespace(pk=42)))
        self.enterContext(patch.object(services,'_account',return_value=(SimpleNamespace(pk=51,has_password=True),False)))
        self.enterContext(patch.object(phase8,'persist_employer_signed_pdf'))
        self.review=self.enterContext(patch.object(phase8,'review_exists',side_effect=AssertionError('No employer review prerequisite')))
        self.payload=dict(issue_id=self.issue.pk,artifact_sha256=self.sha,signer_email='rep@example.test',invitation_id='invitation',
            signature_data=drawn_signature(),consent_version=approved['terms_version'],signer_name='Example Rep',
            accepted_terms=True,authority_declared=True)

    def test_accepts_exact_issue_without_open_or_review_and_does_not_invent_audit_evidence(self):
        services.submit_employer_signature(self.contract.pk,**self.payload)
        self.review.assert_not_called()
        self.signature_create.assert_called_once()
        self.assertEqual(self.signature_create.call_args.kwargs['pdf_sha256'],self.sha)
        self.assertEqual([call.kwargs['event_type'] for call in self.events.call_args_list],['employer_signed'])
        self.assertEqual(self.contract.status,'awaiting_provider_signature')
        self.organisations.using.assert_called_once_with(services.DB)
        self.organisation_filter.assert_called_once_with(
            pk=self.contract.organisation_id, status='Opportunity', merged_into_organisation_id__isnull=True,
        )
        self.organisation_filter.return_value.update.assert_called_once_with(status='Confirmed', updated_at=ANY)

    def test_unchecked_declarations_still_block_before_provisioning(self):
        for field in ('accepted_terms','authority_declared'):
            with self.subTest(field=field),self.assertRaises(ContractConflict):
                services.submit_employer_signature(self.contract.pk,**{**self.payload,field:False})
        self.contact.assert_not_called();self.signature_create.assert_not_called()
        self.organisation_filter.assert_not_called()

    def test_wrong_hash_and_issue_still_fail_closed(self):
        for change in ({'artifact_sha256':'0'*64},{'issue_id':'different-issue'}):
            with self.subTest(change=change),self.assertRaises(ContractConflict):
                services.submit_employer_signature(self.contract.pk,**{**self.payload,**change})
        self.signature_create.assert_not_called()

    def test_wrong_identity_and_consent_still_fail_closed(self):
        for change in ({'signer_email':'other@example.test'},{'signer_name':'Other Person'},{'consent_version':'different-terms'}):
            with self.subTest(change=change),self.assertRaises(ContractConflict):
                services.submit_employer_signature(self.contract.pk,**{**self.payload,**change})
        self.signature_create.assert_not_called()

    def test_missing_email_verification_still_blocks(self):
        self.invitation.email_verified_at=None
        with patch('enrolment_api.contracts.invitation_workflow.has_direct_link_access', return_value=False), \
             self.assertRaises(ContractConflict):
            services.submit_employer_signature(self.contract.pk,**self.payload)
        self.signature_create.assert_not_called()
