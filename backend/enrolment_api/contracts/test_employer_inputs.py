"""Employer input policy and transactional correction batches; isolated fixtures only."""
import json
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, RequestFactory

from . import http_api as api, services
from .domain import ContractConflict
from .input_rules import input_error, presentation_rules
from .form_layout import redesign_layout, default_layout
from .models import Contract, ContractScope, ContractCorrection, ContractEvent


class EmployerInputRulesTests(SimpleTestCase):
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

    def test_canonical_levy_choices_and_identity_protection(self):
        rules=presentation_rules()
        self.assertEqual(rules['levyStatuses'],['Levy','Non levy'])
        for path in ('organisation.name','learner.name','learner.email','representative.name','representative.email','programme.programme_ref'):
            self.assertNotIn(path,rules['inlineCorrections'])


class EmployerCorrectionBatchTests(TestCase):
    databases={'enrolment'}

    def setUp(self):
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('No external requests')))
        self.enterContext(patch.object(api,'runtime_database',return_value=True))
        self.enterContext(patch.object(api,'_external_token',return_value='fictional-session'))
        self.layout=self.enterContext(patch.object(services,'_contract_layout',return_value=redesign_layout(refined=True)))
        self.answers={'organisation':{'name':'Fictional Ltd','address_1':'1 Example Street','size':10,'levy_status':'Non levy'},
                      'representative':{'name':'Example Rep','email':'rep@example.test','phone':'020 7000 0200'},
                      'learner':{'name':'Example Learner','email':'learner@example.test','phone':'07700 900123'}}
        fields={f'{group}.{key}':{'value':value,'source_entity':'organisation_contact' if group=='representative' else group,
                    'source_record_id':'31' if group=='representative' else '20','source_field':key}
                for group,values in self.answers.items() for key,value in values.items()}
        self.contract=Contract.objects.using('enrolment').create(organisation_id=20,status='invited',
            draft_answers=deepcopy(self.answers),draft_source={'fields':fields,'section_confirmations':{'agreement':{},'programme':{}},
                'representative_progress':{'lastSection':0,'maxReached':0,'correctionDrafts':{
                    'organisation.address_1':{'proposed':'2 Example Street','reason':'Office moved'},
                    'organisation.size':{'proposed':'12','reason':'Headcount changed'}}}})
        self.scope=ContractScope.objects.using('enrolment').create(contract=self.contract,learner_id=41,
            programme_source='fictional',programme_ref='MM_L6')
        self.enterContext(patch.object(api.invitations,'_verified_context',side_effect=lambda *args,**kwargs:
            (Contract.objects.using('enrolment').get(pk=self.contract.pk),SimpleNamespace(recipient_email='rep@example.test'))))
        self.enterContext(patch.object(api,'_scope',return_value=(self.scope,SimpleNamespace(organisation_id=20))))
        self.master=self.enterContext(patch.object(services,'_current_master_value',side_effect=lambda correction:
            self.contract.draft_source['fields'][f'{correction.target_kind}.{correction.field_key}']['value']))
        self.enterContext(patch.object(api,'_draft',side_effect=lambda contract:{'id':str(contract.pk),'revision':contract.revision,
            'answers':contract.draft_answers,'sectionConfirmations':contract.draft_source.get('section_confirmations',{}),
            'correctionCount':ContractCorrection.objects.using('enrolment').filter(contract=contract).count()}))

    def request(self, changes, revision=1):
        request=RequestFactory().post('/enrolment_api/contracts/external/draft/corrections/',
            json.dumps({'corrections':changes,'revision':revision}),content_type='application/json')
        request._dont_enforce_csrf_checks=True
        return api.external_correction(request)

    def changes(self):
        return [{'field':'organisation.address_1','proposed':'2 Example Street','reason':'Office moved'},
                {'field':'organisation.size','proposed':'12','reason':'Headcount changed'}]

    def test_batch_reuses_correction_approvals_and_preserves_current_answers_and_sources(self):
        before=deepcopy(self.contract.draft_source['fields'])
        response=self.request(self.changes())
        self.assertEqual(response.status_code,201,response.content)
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.draft_answers,self.answers)
        self.assertEqual(self.contract.draft_source['fields'],before)
        self.assertNotIn('agreement',self.contract.draft_source['section_confirmations'])
        self.assertIn('programme',self.contract.draft_source['section_confirmations'])
        self.assertEqual(self.contract.draft_source['representative_progress']['correctionDrafts'],{})
        rows=list(ContractCorrection.objects.using('enrolment').order_by('field_key'))
        self.assertEqual(len(rows),2)
        self.assertTrue(all(row.status=='pending' and row.requested_by_email=='rep@example.test' for row in rows))
        self.assertEqual(next(row for row in rows if row.field_key=='size').proposed_value,12)
        self.assertEqual(ContractEvent.objects.using('enrolment').filter(event_type='correction_requested').count(),2)

    def test_single_field_requests_cannot_duplicate_unresolved_requests(self):
        def single():
            request=RequestFactory().post('/enrolment_api/contracts/external/draft/corrections/',
                json.dumps({'field':'organisation.name','proposed':'Fictional Holdings Ltd','reason':'Name changed'}),
                content_type='application/json')
            request._dont_enforce_csrf_checks=True
            return api.external_correction(request)
        self.assertEqual(single().status_code,201)
        row=ContractCorrection.objects.using('enrolment').get()
        for status in ('pending','approved','stale'):
            row.status=status;row.save(using='enrolment')
            response=single()
            self.assertEqual(response.status_code,409,response.content)
            self.assertEqual(ContractCorrection.objects.using('enrolment').count(),1)
            self.assertEqual(ContractEvent.objects.using('enrolment').count(),1)
        self.contract.refresh_from_db()
        self.assertEqual(self.contract.draft_answers,self.answers)
        row.status='rejected';row.save(using='enrolment')
        self.assertEqual(single().status_code,201)

    def test_invalid_second_change_rolls_back_entire_batch(self):
        changes=self.changes();changes[1]['proposed']='0'
        self.assertEqual(self.request(changes).status_code,400)
        self.assertEqual(ContractCorrection.objects.using('enrolment').count(),0)
        self.assertEqual(ContractEvent.objects.using('enrolment').count(),0)
        self.contract.refresh_from_db();self.assertEqual(self.contract.revision,1)

    def test_stale_revision_duplicate_fields_protected_identity_and_blank_reason_are_rejected(self):
        self.assertEqual(self.request(self.changes(),revision=99).status_code,409)
        self.assertEqual(self.request([self.changes()[0]]*2).status_code,400)
        self.assertEqual(self.request([{'field':'learner.email','proposed':'different@example.test','reason':'Change'}]).status_code,400)
        changes=self.changes();changes[0]['reason']=''
        self.assertEqual(self.request(changes).status_code,400)
        self.assertEqual(ContractCorrection.objects.using('enrolment').count(),0)

    def test_pending_review_cannot_be_overwritten_and_issued_contract_is_immutable(self):
        self.assertEqual(self.request(self.changes()).status_code,201)
        self.contract.refresh_from_db()
        self.assertEqual(self.request(self.changes(),revision=self.contract.revision).status_code,409)
        self.assertEqual(ContractCorrection.objects.using('enrolment').count(),2)
        import uuid
        self.contract.current_issue_id=uuid.uuid4();self.contract.save(using='enrolment')
        self.assertEqual(self.request(self.changes(),revision=self.contract.revision).status_code,409)

    def test_malformed_batch_values_are_rejected_and_optional_contact_can_be_cleared(self):
        for bad in ({'field':{},'proposed':'new','reason':'Update'},
                    {'field':'representative.phone','proposed':True,'reason':'Update'},
                    {'field':'representative.phone','proposed':'020 7000 0300','reason':['Update']}):
            self.assertEqual(self.request([bad]).status_code,400)
        self.assertEqual(ContractCorrection.objects.using('enrolment').count(),0)
        response=self.request([{'field':'representative.phone','proposed':'','reason':'No longer used'}])
        self.assertEqual(response.status_code,201,response.content)
        self.assertEqual(ContractCorrection.objects.using('enrolment').get().proposed_value,'')

    def test_missing_fields_can_be_completed_directly_but_sources_and_identity_cannot_be_overwritten(self):
        for key in ('size','levy_status'):
            self.contract.draft_answers['organisation'][key]=None
            self.contract.draft_source['fields'].pop(f'organisation.{key}')
        self.contract.save(using='enrolment')
        result=services.save_draft(self.contract.pk,{'organisation':{'size':12,'levy_status':'Levy','company_registration_number':''}},expected_revision=1)
        self.assertEqual(result.draft_answers['organisation']['size'],12)
        self.assertNotIn('funding',result.draft_answers)
        with self.assertRaises(ContractConflict):services.save_draft(self.contract.pk,{'learner':{'name':'Another learner'}},expected_revision=result.revision)
        with self.assertRaises(ValueError):services.save_draft(self.contract.pk,{'organisation':{'company_registration_number':'123'}},expected_revision=result.revision)

    def test_existing_applied_correction_retains_original_contact_relationship(self):
        metadata=self.contract.draft_source['fields']['representative.phone']
        metadata.update(original_source={'source_entity':'organisation_contact','source_record_id':'31','source_field':'contact_phone'},
                        source_entity='approved_correction',source_record_id='historical-correction',correction_status='applied')
        self.contract.save(using='enrolment')
        response=self.request([{'field':'representative.phone','proposed':'020 7000 0300','reason':'Direct line changed'}])
        self.assertEqual(response.status_code,201,response.content)
        row=ContractCorrection.objects.using('enrolment').get()
        self.assertEqual(row.target_id,'contact:31')

    def test_legacy_section_confirmation_and_published_layout_are_preserved(self):
        original=deepcopy(self.layout.return_value)
        self.assertEqual(services._section_for_group('learner',self.contract),'agreement')
        self.assertEqual(self.layout.return_value,original)
        self.layout.return_value=default_layout()
        self.assertEqual(services._section_for_group('learner',self.contract),'learner')
