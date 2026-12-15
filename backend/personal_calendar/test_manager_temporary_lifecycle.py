"""Critical lifecycle contract: Manager approval never replaces trusted signatures.

Real isolated PostgreSQL and the existing authorised signer; all Graph is synthetic.
The existing fixture constructs/binds documents; it does not claim full Admin UI
issuance acceptance. Production integration defaults are never changed.
"""
from copy import deepcopy
from datetime import timedelta
from io import StringIO
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.core.management import call_command
from django.test import RequestFactory, TransactionTestCase, override_settings

from learner_api.models import TrainingPlanDocument
from . import test_manager_review as fixture
from . import manager_review as manager, holds, reservations, occurrences
from .models import MeetingReservation, MonthlyCoachingMeeting, ProgressReview
from .test_occurrences import NOW


@skipUnless(getattr(settings,'PERSONAL_CALENDAR_OCCURRENCE_STORAGE',False),'Dedicated isolated PostgreSQL only')
@override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True,
                   PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED=True,
                   PERSONAL_CALENDAR_MANAGER_REVIEW_ENABLED=True)
class TemporaryLifecycleTests(TransactionTestCase):
    databases={'default','enrolment'}
    setUp=fixture.ManagerTests.setUp
    person=fixture.ManagerTests.person
    context=fixture.ManagerTests.context
    build=fixture.ManagerTests.build
    body=fixture.ManagerTests.body
    reserve=fixture.ManagerTests.reserve
    _fixture_teardown=fixture.ManagerTests._fixture_teardown
    document=fixture.ManagerTests.document
    sign=fixture.ManagerTests.sign
    row=fixture.ManagerTests.row
    authority=fixture.ManagerTests.authority
    proposal=fixture.ManagerTests.proposal
    stage=fixture.ManagerTests.stage
    finish=fixture.ManagerTests.finish

    def expire_and_clean(self):
        # Exercise the real approved expiry entry point before its hold worker.
        # Writes remain disabled; only our injected synthetic Graph is executed.
        call_command('expire_meeting_reservations',stdout=StringIO())
        self.finish()

    def snapshot(self,row):
        return {'id':row.pk,'createdAt':row.created_at,'expiresAt':row.expires_at,
                'mcm':list(MonthlyCoachingMeeting.objects.filter(learner_id=self.learner.pk).order_by('pk').values()),
                'pr':list(ProgressReview.objects.filter(learner_id=self.learner.pk).order_by('pk').values()),
                'events':deepcopy(self.graph.events),'operations':deepcopy(row.hold_operations)}

    def assert_temporary(self,row,old):
        row.refresh_from_db()
        self.assertEqual(row.pk,old['id'])
        self.assertEqual(row.created_at,old['createdAt'])
        self.assertEqual(row.expires_at,old['expiresAt'])
        self.assertEqual(row.expires_at-row.created_at,timedelta(hours=48))
        self.assertEqual(row.status,'temporarily_reserved')
        self.assertIsNone(row.confirmed_at)
        self.assertIsNone(row.expired_at)
        self.assertEqual(MeetingReservation.objects.filter(learner_id=self.learner.pk).count(),1)
        self.assertEqual(row.signature_evidence,{})

    def assert_verified_temporary_holds(self,row):
        row.refresh_from_db()
        self.assertEqual(row.hold_state,'ready')
        active=[op for op in row.hold_operations if not op.get('retired')]
        self.assertEqual({op['occurrenceId'] for op in active},set(row.occurrence_ids))
        self.assertTrue(all(op['stage']=='verified' and not op.get('cleanup') for op in active))
        self.assertEqual({op['eventId'] for op in active},set(self.graph.events))
        for op in active:
            event=self.graph.events[op['eventId']]
            self.assertEqual(event['subject'],{'coaching':'Temporary — Monthly Coaching Meeting',
                'progress':'Temporary — Progress Review'}[op['meetingType']])
            self.assertEqual(event['transactionId'],op['identity'])
            self.assertEqual(event['attendees'],[])
            self.assertIs(event['isOnlineMeeting'],False)
        for item in occurrences.rows(row.calendar):
            self.assertNotIn(item.status,('confirmed','historical'))
            self.assertFalse(item.outlook_event_id or item.teams_url)

    def one_review(self,row):
        key=next(key for key in reservations.frozen_preferences(row) if key.startswith('progress:'))
        proposal=self.proposal(row)
        proposal['recurring']={'progress':{'key':'4','time':'13:00','exceptions':{key:'14:00'}}}
        return proposal

    def assert_unaffected(self,row,old):
        affected={op['occurrenceId'] for op in row.hold_operations if op.get('replacement')}
        self.assertEqual(list(MonthlyCoachingMeeting.objects.filter(learner_id=self.learner.pk).order_by('pk').values()),old['mcm'])
        for before in old['pr']:
            if str(before['id']) not in affected:
                self.assertEqual(ProgressReview.objects.values().get(pk=before['id']),before)
        for op in old['operations']:
            if op['occurrenceId'] not in affected:
                self.assertEqual(self.graph.events[op['eventId']],old['events'][op['eventId']])
                self.assertEqual(next(value for value in row.hold_operations if value['identity']==op['identity']),op)

    def test_01_original_confirmation_stays_temporary_and_has_zero_graph(self):
        row=self.row();old=self.snapshot(row);before_calls=deepcopy(self.graph.calls)
        with patch('personal_calendar.graph_availability.requests.post',side_effect=AssertionError('Confirmation called Graph')):
            manager.confirm('apprenticeship',self.learner.pk,self.account,self.authority(row))
            row.refresh_from_db();evidence=deepcopy(row.manager_review['confirmation'])
            manager.confirm('apprenticeship',self.learner.pk,self.account,self.authority(row))
        self.assert_temporary(row,old);self.assertEqual(row.manager_review['confirmation'],evidence)
        self.assertEqual(self.graph.calls,before_calls);self.assertEqual(self.graph.events,old['events'])
        self.assertEqual(list(ProgressReview.objects.filter(learner_id=self.learner.pk).order_by('pk').values()),old['pr'])
        self.assert_unaffected(row,old);self.assert_verified_temporary_holds(row)

    def test_02_one_changed_review_is_still_a_temporary_hold_after_promotion(self):
        row=self.row();old=self.snapshot(row)
        self.assertEqual(self.stage(row,self.one_review(row))['state'],'pending')
        self.assertEqual(list(ProgressReview.objects.filter(learner_id=self.learner.pk).order_by('pk').values()),old['pr'])
        self.finish();self.assert_temporary(row,old)
        replacements=[op for op in row.hold_operations if op.get('replacement')]
        self.assertEqual(len(replacements),1);self.assertEqual(row.version,2)
        self.assertTrue(manager.confirmed(row,9901))
        self.assertEqual(set(ProgressReview.objects.filter(learner_id=self.learner.pk).values_list('pk',flat=True)),{v['id'] for v in old['pr']})
        self.assert_unaffected(row,old);self.assert_verified_temporary_holds(row)

    def test_03_recurring_replacement_keeps_all_reviews_temporary(self):
        row=self.row();old=self.snapshot(row);self.stage(row);self.finish()
        self.assert_temporary(row,old);self.assertEqual(row.version,2)
        self.assertEqual(len([op for op in row.hold_operations if op.get('replacement')]),len(old['pr']))
        self.assertEqual(set(ProgressReview.objects.filter(learner_id=self.learner.pk).values_list('pk',flat=True)),{v['id'] for v in old['pr']})
        self.assertTrue(manager.confirmed(row,9901))
        self.assert_unaffected(row,old);self.assert_verified_temporary_holds(row)

    def test_04_manager_approval_without_issued_or_signed_plan_cannot_confirm(self):
        row=self.row();old=self.snapshot(row)
        manager.confirm('apprenticeship',self.learner.pk,self.account,self.authority(row))
        before_calls=len(self.graph.calls);self.finish()
        self.assert_temporary(row,old);self.assertIsNone(row.training_plan_id)
        self.assertFalse(TrainingPlanDocument.objects.filter(learner_id=self.learner.pk).exists())
        self.assertEqual(len(self.graph.calls),before_calls)
        self.assert_verified_temporary_holds(row)

    def test_05_one_required_signature_is_insufficient_in_either_order(self):
        for index,party in enumerate(('apprentice','employer')):
            with self.subTest(first_signer=party):
                if index:
                    self.context('PCP_L6',5011)
                    self.learner.line_manager_contact_id=9901;self.learner.save(update_fields=['line_manager_contact_id'])
                if index:
                    # Same staff: keep the second independent learner's fixture
                    # slots distinct rather than defeating real conflict checks.
                    body=self.body();body['recurring']['coaching']['time']='10:00';body['recurring']['progress']['time']='15:00'
                    row=MeetingReservation.objects.get(pk=self.reserve(body)['id'])
                    holds.run(client=self.graph,limit=1);row.refresh_from_db()
                else:row=self.row()
                old=self.snapshot(row)
                manager.confirm('apprenticeship',self.learner.pk,self.account,self.authority(row));doc=self.document()
                self.assertEqual(self.sign(party).status_code,200)
                row.refresh_from_db();doc.refresh_from_db()
                self.assertEqual(row.status,'temporarily_reserved');self.assertIsNone(row.confirmed_at)
                self.assertEqual(row.expires_at,old['expiresAt']);self.assertEqual(set(row.signature_evidence),{party})
                self.assertFalse(doc.provider_signature)

    def test_06_both_current_plan_signatures_use_existing_internal_confirmation(self):
        row=self.row();old=self.snapshot(row);self.stage(row);self.finish()
        self.assert_temporary(row,old);doc=self.document()
        self.assertEqual(doc.otjh['meetingReservation']['scheduleVersion'],2)
        self.assertEqual(doc.otjh['meetingReservation'],reservations.document_schedule('apprenticeship',self.learner.pk))
        events=deepcopy(self.graph.events);calls=len(self.graph.calls)
        self.assertEqual(self.sign('apprentice').status_code,200)
        row.refresh_from_db();self.assertEqual(row.status,'temporarily_reserved')
        self.assertEqual(self.sign('employer').status_code,200)
        row.refresh_from_db();doc.refresh_from_db()
        self.assertEqual(row.status,'confirmed_internally');self.assertEqual(set(row.signature_evidence),{'apprentice','employer'})
        self.assertIsNotNone(row.confirmed_at);self.assertLess(row.confirmed_at,row.expires_at)
        self.assertEqual(row.expires_at,old['expiresAt']);self.assertFalse(doc.provider_signature)
        self.assertEqual(self.graph.events,events);self.assertEqual(len(self.graph.calls),calls)
        with patch('django.utils.timezone.now',return_value=row.expires_at+timedelta(seconds=1)):self.expire_and_clean()
        row.refresh_from_db();self.assertEqual(row.status,'confirmed_internally')
        self.assertEqual(self.graph.events,events)

    def test_07_original_expiry_cleans_replacements_and_requires_learner_rebooking(self):
        row=self.row();old=self.snapshot(row);self.stage(row);self.finish();self.document()
        self.assertEqual(self.sign('apprentice').status_code,200)
        with patch('django.utils.timezone.now',return_value=old['expiresAt']):
            self.assertEqual(reservations.effective(row),'expired')
            self.expire_and_clean();row.refresh_from_db()
            self.assertEqual(row.status,'expired');self.assertEqual(row.expired_at,old['expiresAt'])
            self.assertEqual(row.hold_state,'cleaned');self.assertFalse(self.graph.events)
            self.assertEqual(self.sign('employer').status_code,409)
            request=RequestFactory().post('/learner_api/enrolment-user/finish/')
            request.login_account=SimpleNamespace(role='learner',subject_id=self.learner.pk)
            self.assertEqual(reservations.progression_error(request,'enrolment_user_finish').status_code,409)
            with self.assertRaises(ValueError):manager.confirm('apprenticeship',self.learner.pk,self.account,self.authority(row))
        row.refresh_from_db();self.assertIsNone(row.confirmed_at);self.assertEqual(row.expires_at,old['expiresAt'])
        self.assertEqual(MeetingReservation.objects.filter(learner_id=self.learner.pk).count(),1)

    def test_08_failed_replacement_protects_original_only_until_original_deadline(self):
        row=self.row();old=self.snapshot(row);self.stage(row);self.graph.fail['create']=[{'status':403}]
        self.finish();self.assert_temporary(row,old)
        self.assertEqual(row.version,1);self.assertEqual(row.manager_review['lastResult']['state'],'failed')
        self.assertEqual(self.graph.events,old['events'])
        self.assertEqual(list(ProgressReview.objects.filter(learner_id=self.learner.pk).order_by('pk').values()),old['pr'])
        with patch('django.utils.timezone.now',return_value=old['expiresAt']):self.expire_and_clean()
        row.refresh_from_db();self.assertEqual(row.status,'expired');self.assertFalse(self.graph.events)

    def test_09_old_plan_signature_does_not_transfer_or_count_towards_new_plan(self):
        row=self.row();old=self.snapshot(row)
        manager.confirm('apprenticeship',self.learner.pk,self.account,self.authority(row))
        previous=self.document();self.assertEqual(self.sign('apprentice').status_code,200)
        previous.refresh_from_db();previous_data=TrainingPlanDocument.objects.values().get(pk=previous.pk)
        self.stage(row);self.finish();self.assert_temporary(row,old)
        self.assertIsNone(row.training_plan_id)
        self.assertEqual(TrainingPlanDocument.objects.values().get(pk=previous.pk),previous_data)
        self.assertEqual(self.sign('employer').status_code,409)
        # Explicit Admin reissue fixture, not an automatic issuance by Manager.
        previous.status='superseded';previous.save(update_fields=['status'])
        replacement=self.document()
        self.assertNotEqual(replacement.pk,previous.pk)
        self.assertFalse(replacement.apprentice_signature or replacement.employer_signature or replacement.provider_signature)
        self.assertEqual(self.sign('employer').status_code,200)
        row.refresh_from_db();self.assertEqual(row.status,'temporarily_reserved')
        self.assertEqual(set(row.signature_evidence),{'employer'})
        self.assertEqual(self.sign('apprentice').status_code,200)
        row.refresh_from_db();previous.refresh_from_db()
        self.assertEqual(row.status,'confirmed_internally');self.assertEqual(row.training_plan_id,replacement.pk)
        self.assertEqual(previous.apprentice_signature,previous_data['apprentice_signature'])
        self.assertEqual(previous.apprentice_signed_at,previous_data['apprentice_signed_at'])
        self.assertEqual(row.expires_at,old['expiresAt'])

    def test_10_unaffected_meetings_and_holds_survive_replaced_hold_cleanup_retry(self):
        row=self.row();old=self.snapshot(row);self.stage(row,self.one_review(row))
        self.graph.fail['delete']=[{'status':429,'headers':{'Retry-After':'60'}}]
        self.finish();self.assert_temporary(row,old);self.assertEqual(row.version,2)
        self.assert_unaffected(row,old)
        self.assertTrue(holds.diagnostic(row)['currentReady'])
        self.assertTrue(holds.diagnostic(row)['cleanupPending'])
        with patch('django.utils.timezone.now',return_value=NOW+timedelta(minutes=2)):self.finish()
        self.assert_temporary(row,old);self.assert_unaffected(row,old)
        self.assert_verified_temporary_holds(row)

    def test_11_week_preference_partial_preview_and_one_review_override_preserve_original_hold(self):
        from datetime import date,datetime
        from .graph_availability import Provider,Client,instant
        from .test_graph_availability import config,Transport
        from .policy import UK
        row=self.row();old=self.snapshot(row)
        saved=reservations.frozen_preferences(row)
        keys=sorted(key for key in saved if key.startswith('progress:'))
        target=keys[0];replacement=(date.fromisoformat(saved[target]['date'])+timedelta(days=7)).isoformat()
        busy=datetime.fromisoformat(replacement+'T13:00').replace(tzinfo=UK)
        class BusyReview(Transport):
            def __call__(self,url,**kwargs):
                response=super().__call__(url,**kwargs)
                if not url.endswith('/token') and instant(kwargs['json']['startTime'])<=busy<instant(kwargs['json']['endTime']):
                    for value in response.json()['value']:
                        value['scheduleItems'].append({'status':'busy','start':{'dateTime':busy.isoformat(),'timeZone':'UTC'},
                            'end':{'dateTime':(busy+timedelta(hours=1)).isoformat(),'timeZone':'UTC'}})
                return response
        raw={'progress':{'key':'week:2:4','time':'13:00','exceptions':{}}}
        with patch('personal_calendar.holds.own_availability',side_effect=lambda data,kind,learner,provider:provider):
            proposed,observation=manager.preview('apprenticeship',self.learner.pk,self.account,raw,provider=Provider(Client(config(),BusyReview())))
        self.assertEqual(observation['status'],'ready');self.assertFalse(proposed['complete'])
        self.assertIn(target,{issue['id'] for issue in proposed['issues']})
        self.assert_temporary(row,old);self.assert_unaffected(row,old)
        proposal=self.proposal(row)
        overrides={key:{field:saved[key][field] for field in ('date','time')} for key in keys}
        overrides[target]={'date':replacement,'time':'14:00'}
        proposal['recurring']={'progress':{'key':'week:1:4','time':'13:00','exceptions':overrides}}
        self.assertEqual(self.stage(row,proposal)['state'],'pending');self.finish()
        self.assert_temporary(row,old);self.assert_unaffected(row,old)
        self.assertEqual(len([op for op in row.hold_operations if op.get('replacement')]),1)
        self.assert_verified_temporary_holds(row)
