"""Durable worker recovery against isolated ORM fixtures; transport never runs."""
import os
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from . import delivery_jobs as jobs, phase9_api as api, invitation_workflow as flow, services, template
from .domain import ContractConflict
from .models import Contract, ContractScope, ContractEvent
from . import test_learner_invitation_actions as fixtures


class DeliveryJobTests(TestCase):
    databases = {'enrolment'}

    def setUp(self):
        self.enterContext(patch('socket.socket.connect', side_effect=AssertionError('No live mail or database')))
        self.enterContext(patch.dict(os.environ,CONTRACT_EMAIL_ASYNC_ENABLED='1',CONTRACT_EMAIL_DELIVERY_ENABLED='1'))
        self.enterContext(patch.object(api.base,'runtime_database',return_value=True))
        self.enterContext(patch.object(api.prerequisite,'enabled',return_value=True))
        self.enterContext(patch.object(api.prerequisite,'requirement_for',return_value=SimpleNamespace(required=True)))
        self.actor = self.enterContext(patch.object(flow,'_actor'))
        learners = self.enterContext(patch.object(flow.EnrolmentUser,'all_learners'))
        learners.using.return_value.only.return_value.get.return_value=SimpleNamespace(learner_type='apprenticeship')
        self.contract = Contract.objects.using('enrolment').create(organisation_id=20)
        ContractScope.objects.using('enrolment').create(contract=self.contract,learner_id=41,
            programme_ref='MM_L6',programme_source='fictional')
        answers = fixtures.LearnerInvitationActionTests().eligible_answers()
        self.enterContext(patch.object(api,'prepare_prefill',return_value={'answers':answers,'source':{'organisation':{'id':'20'}}}))
        self.version = self.enterContext(patch.object(api,'_version',return_value=object()))
        self.enterContext(patch.object(api.TemplateVersion,'objects'))
        self.enterContext(patch.object(template,'approved_terms',return_value={}))
        self.enterContext(patch.object(services,'refresh_unissued_draft',return_value=self.contract))
        self.enterContext(patch.object(jobs.ContractCorrection,'objects')).using.return_value.filter.return_value.exists.return_value=False
        self.send = self.enterContext(patch.object(flow,'send',return_value={'delivery':'sent'}))
        self.job = ContractEvent.objects.using('enrolment').create(contract=self.contract,event_type=jobs.REQUESTED,
            actor_account_id=101,details={'learner_id':41,'resend':False})

    def evidence(self,kind,**details):
        return jobs._event(self.job,kind,**details)

    def expired_claim(self):
        with patch('django.utils.timezone.now',return_value=timezone.now()-timedelta(minutes=6)):
            self.evidence(jobs.STARTED)

    def test_committed_queue_is_processed_once_and_completion_survives_reentry(self):
        self.assertEqual(jobs.pending().count(),1)
        self.assertEqual(jobs.process(self.job.pk),'sent')
        self.assertEqual(jobs.pending().count(),0)
        self.assertEqual(jobs.process(self.job.pk),'sent')
        self.send.assert_called_once_with(self.contract.pk,learner_id=41,actor_account_id=101,
            resend=False,request_id=self.job.pk)

    def test_live_lease_is_not_reclaimed_or_busy_polled_by_drain(self):
        self.evidence(jobs.STARTED)
        self.assertEqual(jobs.process(self.job.pk),'running')
        self.assertEqual(jobs.drain(),0)
        self.send.assert_not_called()

    def test_expired_pre_provider_claim_can_recover_safely(self):
        self.expired_claim()
        self.assertEqual(jobs.drain(),1)
        self.send.assert_called_once()

    def test_unknown_provider_attempt_is_never_blindly_retried(self):
        self.expired_claim(); self.evidence('invitation_delivery_attempted')
        self.assertEqual(jobs.process(self.job.pk),'unconfirmed')
        self.assertEqual(jobs.pending().count(),0)
        self.send.assert_not_called()

    def test_accepted_provider_result_is_recovered_without_duplicate_invitation(self):
        self.expired_claim(); self.evidence('invitation_delivery_attempted')
        self.evidence('invitation_delivery',sent=True)
        self.assertEqual(jobs.process(self.job.pk),'sent')
        self.send.assert_not_called()

    def test_publication_and_live_account_are_revalidated_in_worker(self):
        self.version.return_value=None
        self.assertEqual(jobs.process(self.job.pk),'not_sent')
        result=jobs._latest(self.job,jobs.COMPLETED)
        self.assertEqual(result.details['stage'],'readiness')
        self.send.assert_not_called()

    def test_revoked_actor_is_not_allowed_to_send_already_queued_work(self):
        self.actor.side_effect=ContractConflict('No longer authorised')
        self.assertEqual(jobs.process(self.job.pk),'not_sent')
        self.assertEqual(jobs._latest(self.job,jobs.COMPLETED).details['stage'],'authorisation')
        self.send.assert_not_called()

    def test_programme_change_does_not_redirect_job_to_another_contract(self):
        ContractScope.objects.using('enrolment').filter(contract=self.contract).update(programme_ref='ME_L4')
        self.assertEqual(jobs.process(self.job.pk),'not_sent')
        self.send.assert_not_called()

    def test_uncertain_transport_exception_has_sanitised_durable_failure_evidence(self):
        def interrupted(*args,**kwargs):
            self.evidence('invitation_delivery_attempted')
            raise RuntimeError('secret link and private employer data must not be recorded')
        self.send.side_effect=interrupted
        self.assertEqual(jobs.process(self.job.pk),'unconfirmed')
        details=jobs._latest(self.job,jobs.COMPLETED).details
        self.assertEqual(details['stage'],'delivery'); self.assertEqual(details['error_type'],'RuntimeError')
        self.assertIn('traceback',details)
        self.assertNotIn('secret',str(details)); self.assertNotIn('private employer',str(details))

    def test_switching_delivery_off_preserves_pending_job_without_provider_attempt(self):
        with patch.dict(os.environ,CONTRACT_EMAIL_DELIVERY_ENABLED='0'), self.assertRaises(ContractConflict):
            jobs.process(self.job.pk)
        self.assertEqual(jobs.pending().count(),1)
        self.send.assert_not_called()
