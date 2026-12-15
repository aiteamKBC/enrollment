"""Fresh status and durable acknowledgement boundaries, entirely offline."""
import json
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase, RequestFactory
from django.utils import timezone

from . import overview, phase9_api as api, delivery_jobs, invitation_workflow as flow
from .request_reads import once, scope
from . import test_learner_invitation_actions as fixtures


def projection():
    answers = fixtures.LearnerInvitationActionTests().eligible_answers()
    return {'learner_id':41, 'required':True, 'contract_id':'fictional-contract', 'scope_id':'fictional-scope',
        'current_issue_id':None, 'onboarding_candidate':False, 'assessment_override':False,
        'schedule_cohort':'Feb 2027','cohort':'Feb 2027','programme_ref':'MM_L6',
        'draft':deepcopy(answers), 'source_fields': {f'{group}.{key}':{'source_entity':'organisation'}
            for group in ('organisation','representative','learner') for key in answers[group]},
        **{key:answers['organisation'].get(key) for key in ('name','address_1','address_2','city','county','postcode','size','levy_status')},
        'organisation_name':answers['organisation']['name'],
        **{f'representative_{key}':answers['representative'].get(key) for key in ('name','email','phone','position')},
        **{f'learner_{key}':answers['learner'].get(key) for key in ('name','email','phone')},
        'status':'draft','revision':1,'updated_at':timezone.now(),'legal_available':True,
        'schedule_ready':True,'provider_signature_required':True,
        'invitation':None,'delivery':None,'attempted':None,'opened':False,'corrections_pending':False,
        'assessment_started':False,'assessment_completed':False}


class ContractPerformanceTests(SimpleTestCase):
    def setUp(self):
        self.enterContext(patch('socket.socket.connect', side_effect=AssertionError('No network in contract tests')))

    def test_request_local_reuse_never_becomes_cross_request_cache(self):
        calls = Mock(return_value={'fictional':True})
        read = once(calls)
        with scope():
            self.assertIs(read(41),read(41))
            with scope(): read(41)
        calls.assert_called_once_with(41)
        with scope(): read(41)
        self.assertEqual(calls.call_count,2)

    def test_lightweight_unissued_status_does_not_prepare_schedule_or_load_template(self):
        with patch.object(api,'prepare_prefill',side_effect=AssertionError('No academic/PDF work on the card')), \
             patch.object(api,'_version',side_effect=AssertionError('No full legal body on the card')):
            result = overview.render(projection())
        self.assertTrue(result['canInvite'])
        self.assertFalse(result['assessmentLaunchAllowed'])
        self.assertFalse(result['complete'])
        self.assertNotIn('schedule',result)

    def test_current_master_changes_and_issued_or_previous_signed_scopes_keep_strict_workflow(self):
        changes = ({'learner_name':'Corrected Learner'}, {'representative_email':'new@example.test'},
                   {'current_issue_id':'immutable-pdf'}, {'onboarding_candidate':True},
                   {'prepared_layout_version':'1','current_layout_version':2},
                   {'academic_updated_at':timezone.now()+flow.INVITATION_TTL},
                   {'source_is_newer':True},
                   {'cohort':'Oct 2027'}, {'required':None}, {'contract_id':None})
        for change in changes:
            with self.subTest(change=change):
                self.assertIsNone(overview.render({**projection(),**change}))

    def test_approved_corrections_and_employer_entered_values_are_retained(self):
        data = projection()
        data['source_fields']['learner.name'] = {'source_entity':'approved_correction'}
        data['learner_name'] = 'Different master name'
        self.assertTrue(overview.render(data)['canInvite'])

    def test_not_required_and_assessment_exception_do_not_create_false_signature_evidence(self):
        result = overview.render({**projection(),'required':False})
        self.assertTrue(result['complete']); self.assertEqual(result['state'],'not_required')
        result = overview.render({**projection(),'assessment_override':True})
        self.assertTrue(result['assessmentLaunchAllowed']); self.assertFalse(result['complete'])
        self.assertEqual(result['signatureProgress']['employer'],'not_started')

    def test_missing_readiness_is_explicit_and_never_enables_invitations(self):
        for change, expected in (({'legal_available':False},'legal_unavailable'),
                                 ({'schedule_ready':False},'cohort_incomplete'),
                                 ({'corrections_pending':True},'correction_pending')):
            result = overview.render({**projection(),**change})
            self.assertFalse(result['canInvite'])
            self.assertEqual(result['state'],expected)

    def request(self, action='send', subject_id=41):
        request = RequestFactory().post('/enrolment_api/contracts/learner/apprenticeship/41/invitation/',
            json.dumps({'action':action}),content_type='application/json')
        request._dont_enforce_csrf_checks=True
        request.login_account=SimpleNamespace(pk=101,is_active=True,role='learner',subject_type='learner',subject_id=subject_id)
        return api.learner_invitation(request,'apprenticeship',41)

    def test_fast_acknowledgement_is_persisted_before_202_and_never_calls_mail_inline(self):
        with patch.object(api.base,'runtime_database',return_value=True), \
             patch.object(api.base,'standard_database',return_value=True), \
             patch.object(api.prerequisite,'enabled',return_value=True), \
             patch.object(delivery_jobs,'enabled',return_value=True), \
             patch.object(overview,'snapshot',side_effect=lambda _:projection()), \
             patch.object(delivery_jobs,'enqueue',return_value={'id':'501','state':'queued','updatedAt':'2026-12-14T12:00:00Z'}) as enqueue, \
             patch.object(flow,'_mail',side_effect=AssertionError('No email inside the HTTP request')), \
             patch.object(api,'prepare_prefill',side_effect=AssertionError('No academic preparation in acknowledgement')):
            response = self.request()
            self.assertEqual(response.status_code,202)
            result = json.loads(response.content)
            self.assertEqual(result['deliveryJob']['id'],'501')
            self.assertEqual(result['invitationDelivery']['delivery'],'queued')
            self.assertTrue(result['canCopyInvitation'])
            self.assertNotIn('shareLink',result)
            self.assertEqual(enqueue.call_count,1)
            self.assertEqual(self.request(subject_id=42).status_code,404)
            self.assertEqual(enqueue.call_count,1)

    def test_job_progress_is_derived_from_persisted_events_without_claiming_delivery(self):
        data = {**projection(),'job_id':501,'job_requested_at':timezone.now()}
        result = overview.render(data)
        self.assertEqual(result['deliveryJob']['state'],'queued')
        self.assertEqual(result['invitationDelivery']['delivery'],'queued')
        data['job_state']='unconfirmed'
        self.assertEqual(overview.render(data)['invitationDelivery']['delivery'],'unconfirmed')

    def test_expired_worker_lease_cannot_repeat_provider_attempt_even_on_resend(self):
        events=Mock()
        events.using.return_value.filter.return_value.order_by.return_value.first.return_value=None
        events.using.return_value.filter.return_value.exists.return_value=True
        from contextlib import nullcontext
        with patch.object(flow.transaction,'atomic',return_value=nullcontext()), \
             patch.object(flow,'_frontend_url',return_value='https://enrolment.example.test'), \
             patch.object(flow,'_locked_contract',return_value=(object(),None,'rep@example.test')), \
             patch.object(flow.ContractEvent,'objects',events), \
             patch.object(flow,'_mail') as mail, patch.object(flow,'_issue') as issue:
            self.assertEqual(flow.send('fictional',learner_id=41,actor_account_id=101,resend=True,request_id=501)['delivery'],'unconfirmed')
        mail.assert_not_called(); issue.assert_not_called()
