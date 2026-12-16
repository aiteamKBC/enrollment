"""Step 17 only: isolated SQL, existing signature writer and synthetic Graph."""
from copy import deepcopy
from datetime import timedelta
from collections import Counter
import json
from unittest.mock import patch

from django.db import connection, connections, transaction
from django.test import TransactionTestCase, SimpleTestCase, override_settings
from django.test.utils import CaptureQueriesContext

from . import test_manager_review as fixture, holds, reservations, finalisation, graph_holds
from .models import MeetingReservation, MonthlyCoachingMeeting, ProgressReview
from .test_occurrences import NOW


class FinalGraph(fixture.fixtures.FakeGraph):
    """Existing hold fake plus final operations; never calls requests/socket."""
    def __init__(self):
        super().__init__();self.crash_promote=False;self.crash_final_create=False
        self.external=[];self.partial=False;self.on_batch=None

    def batch(self,jobs):
        assert not any(connections[a].in_atomic_block for a in ('default','enrolment'))
        if self.on_batch:
            callback=self.on_batch;self.on_batch=None;callback(jobs)
        if not any(stage.startswith('final_') for _,stage in jobs):
            result=super().batch(jobs)
            for event in self.events.values():
                event.update(isCancelled=False,isAllDay=False,recurrence=None,type='singleInstance')
            return result
        self.calls.append([(op['identity'],stage) for op,stage in jobs])
        results=[]
        for op,stage in jobs:
            if self.fail.get(stage):results.append(self.fail[stage].pop(0));continue
            if stage=='final_verify':
                event=self.events.get(op['eventId'])
                result={'status':200,'body':deepcopy(event)} if event else {'status':404,'body':{'error':{'code':'ErrorItemNotFound'}}}
            elif stage=='final_discover':
                result={'status':200,'body':{'value':[deepcopy(e) for e in self.events.values() if any(p['value']==op['identity'] for p in e['singleValueExtendedProperties'])]}}
            elif stage=='final_conflicts':
                # Include all events for the exact interval, not just own hold.
                from .graph_availability import instant
                from datetime import datetime
                values=[deepcopy(e) for e in self.events.values() if instant(e['start'])<datetime.fromisoformat(op['end']) and instant(e['end'])>datetime.fromisoformat(op['start'])]
                result={'status':200,'body':{'value':values+deepcopy(self.external)}}
                if self.partial:result['body']['@odata.nextLink']='https://synthetic.invalid/next'
            elif stage=='final_promote':
                event=self.events[op['eventId']]
                if event['@odata.etag']!=op['etag']:result={'status':412}
                else:
                    event.update(graph_holds.request(op,stage)['body']);event['@odata.etag']='"final-etag"'
                    if self.crash_promote:self.crash_promote=False;raise RuntimeError('Synthetic interruption after PATCH')
                    result={'status':200,'body':deepcopy(event)}
            elif stage=='final_create':
                event=graph_holds.request(op,stage)['body'];event.update(id='final-'+op['identity'],**{'@odata.etag':'"recreated-etag"'},isCancelled=False,isAllDay=False,recurrence=None,type='singleInstance')
                self.events[event['id']]=event
                if self.crash_final_create:self.crash_final_create=False;raise RuntimeError('Synthetic interruption after POST')
                result={'status':201,'body':deepcopy(event)}
            else:raise AssertionError(stage)
            results.append(result)
        return results


@override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True,
    PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED=True,PERSONAL_CALENDAR_MANAGER_REVIEW_ENABLED=True,
    PERSONAL_CALENDAR_OUTLOOK_FINALISATION_ENABLED=True,
    DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter'])
class FinalisationTests(TransactionTestCase):
    databases={'default','enrolment'}
    person=fixture.ManagerTests.person
    context=fixture.ManagerTests.context
    build=fixture.ManagerTests.build
    body=fixture.ManagerTests.body
    reserve=fixture.ManagerTests.reserve
    sign=fixture.ManagerTests.sign
    authority=fixture.ManagerTests.authority
    proposal=fixture.ManagerTests.proposal
    stage=fixture.ManagerTests.stage
    row=fixture.ManagerTests.row
    _fixture_teardown=fixture.ManagerTests._fixture_teardown

    def setUp(self):
        with override_settings(DATABASE_ROUTERS=[]):fixture.ManagerTests.setUp(self)
        self.graph=FinalGraph()

    def document(self):
        # The production router writes documents through enrolment; retain the
        # existing fixture's contents but use the real issuance transaction.
        with transaction.atomic(using='enrolment'):
            return fixture.ManagerTests.document(self)

    def ready_to_sign(self):
        row=self.row()
        fixture.manager.confirm('apprenticeship',self.learner.pk,self.account,self.authority(row))
        self.document()
        return row

    def confirm(self,row):
        before=len(self.graph.calls)
        self.assertEqual(self.sign('apprentice').status_code,200)
        row.refresh_from_db();self.assertEqual(row.status,'temporarily_reserved')
        self.assertFalse(any(o.get('finalisation') for o in row.hold_operations))
        self.assertEqual(self.sign('employer').status_code,200)
        row.refresh_from_db();self.assertEqual(row.status,'confirmed_internally')
        self.assertTrue(all(o.get('finalisation') for o in row.hold_operations if not o.get('retired')))
        self.assertEqual(len(self.graph.calls),before)

    def test_both_signatures_durably_queue_same_ids_and_exact_intervals_no_duplicates(self):
        row=self.ready_to_sign();deadline=row.expires_at
        before=deepcopy(self.graph.events);self.confirm(row)
        with CaptureQueriesContext(connection) as queries:holds.run(client=self.graph,limit=1)
        row.refresh_from_db();self.assertEqual(finalisation.diagnostic(row)['state'],'finalised')
        self.assertEqual(row.expires_at,deadline);self.assertEqual(set(before),set(self.graph.events))
        for identity,event in self.graph.events.items():
            self.assertEqual(event['start'],before[identity]['start']);self.assertEqual(event['end'],before[identity]['end'])
            self.assertEqual(event['attendees'],[]);self.assertFalse(event['isOnlineMeeting']);self.assertEqual(event['showAs'],'busy')
            self.assertIn('Learner 5001',event['subject']);self.assertNotIn('Temporary',event['subject'])
        stages=Counter(stage for batch in self.graph.calls[3:] for _,stage in batch)
        print('STEP17_PROMOTION',json.dumps({'sqlQueries':len(queries),'graphBatches':len(self.graph.calls)-3,'graphOperations':sum(stages.values()),'stages':stages}))
        self.assertEqual(stages,Counter({'final_verify':32,'final_conflicts':16,'final_promote':16}))
        self.assertEqual(reservations.summary(row)['bookingStatus'],'outlook_finalised')
        before_calls=len(self.graph.calls)
        self.assertEqual(self.sign('employer').status_code,200)
        self.assertEqual(holds.run(client=self.graph),0);self.assertEqual(len(self.graph.calls),before_calls)

    def test_legacy_generic_holds_remain_eligible_for_normal_final_confirmation(self):
        row=self.ready_to_sign();deadline=row.expires_at
        for event in self.graph.events.values():event['subject']='Temporary enrolment meeting reservation'
        before=deepcopy(self.graph.events)
        self.confirm(row);holds.run(client=self.graph,limit=1);row.refresh_from_db()
        self.assertEqual(finalisation.diagnostic(row)['state'],'finalised')
        self.assertEqual(row.expires_at,deadline);self.assertEqual(set(before),set(self.graph.events))
        for event in self.graph.events.values():
            self.assertNotIn('Temporary',event['subject'])
            self.assertEqual(event['start'],before[event['id']]['start'])
            self.assertEqual(event['end'],before[event['id']]['end'])

    def test_manager_reschedule_only_latest_signed_prs_promoted_unaffected_ids_preserved(self):
        row=self.row();before=list(MonthlyCoachingMeeting.objects.order_by('id').values())
        self.stage(row);holds.run(client=self.graph,limit=3);row.refresh_from_db()
        self.assertEqual(row.status,'temporarily_reserved');self.assertFalse(any(o.get('finalisation') for o in row.hold_operations))
        current={o['occurrenceId']:o['eventId'] for o in row.hold_operations if not o.get('retired')}
        self.document();self.confirm(row);holds.run(client=self.graph,limit=2);row.refresh_from_db()
        self.assertEqual(list(MonthlyCoachingMeeting.objects.order_by('id').values()),before)
        self.assertEqual(finalisation.diagnostic(row)['state'],'finalised')
        for item in ProgressReview.objects.filter(learner_id=self.learner.pk):
            op=next(o for o in row.hold_operations if o['occurrenceId']==str(item.pk) and not o.get('retired'))
            self.assertEqual(op['eventId'],current[str(item.pk)])
            self.assertEqual(op['start'],item.start_at.isoformat())

    def test_deleted_hold_is_recreated_only_after_exact_missing_and_complete_free_interval(self):
        row=self.ready_to_sign();old=row.hold_operations[0]['eventId'];del self.graph.events[old]
        self.confirm(row);holds.run(client=self.graph,limit=2);row.refresh_from_db()
        op=row.hold_operations[0]
        self.assertEqual(op['stage'],'finalised');self.assertNotEqual(op['eventId'],old)
        self.assertEqual(op['eventHistory'][0]['eventId'],old);self.assertEqual(len(self.graph.events),16)
        stages=[stage for batch in self.graph.calls for identity,stage in batch if identity==op['identity']]
        self.assertEqual(stages[-5:],['final_verify','final_discover','final_conflicts','final_create','final_verify'])

    def test_external_conflict_preserves_confirmation_documents_and_never_reschedules(self):
        row=self.ready_to_sign();op=row.hold_operations[0];before=deepcopy(self.graph.events)
        self.graph.external=[{'id':'unrelated','showAs':'busy','start':{'dateTime':op['start'],'timeZone':'UTC'},'end':{'dateTime':op['end'],'timeZone':'UTC'}}]
        self.confirm(row);holds.run(client=self.graph,limit=1);row.refresh_from_db()
        self.assertEqual(row.status,'confirmed_internally');self.assertEqual(row.hold_operations[0]['error'],'external_conflict_review')
        self.assertEqual(self.graph.events[op['eventId']],before[op['eventId']])
        self.assertEqual(reservations.summary(row)['bookingStatus'],'outlook_finalisation_attention_required')

    def test_deleted_hold_with_external_conflict_never_recreated(self):
        row=self.ready_to_sign();op=row.hold_operations[0];del self.graph.events[op['eventId']]
        self.graph.external=[{'showAs':'tentative','start':{'dateTime':op['start'],'timeZone':'UTC'},'end':{'dateTime':op['end'],'timeZone':'UTC'}}]
        self.confirm(row);holds.run(client=self.graph,limit=2);row.refresh_from_db()
        self.assertEqual(row.hold_operations[0]['stage'],'failed');self.assertEqual(row.status,'confirmed_internally')
        self.assertFalse(any(stage=='final_create' for batch in self.graph.calls for _,stage in batch))

    def test_unexpected_edit_or_incomplete_calendar_never_overwritten(self):
        row=self.ready_to_sign();event=self.graph.events[row.hold_operations[0]['eventId']]
        event['subject']='Unrelated external repurpose';self.graph.partial=True;before=deepcopy(self.graph.events)
        self.confirm(row);holds.run(client=self.graph,limit=1);row.refresh_from_db()
        self.assertEqual(self.graph.events,before);self.assertEqual(row.status,'confirmed_internally')
        self.assertEqual(finalisation.diagnostic(row)['state'],'attention_required')

    def test_partial_retry_after_only_outstanding_operations_retried(self):
        row=self.ready_to_sign();self.confirm(row)
        self.graph.fail['final_promote']=[{'status':429,'headers':{'Retry-After':'120'}}]
        holds.run(client=self.graph,limit=1);row.refresh_from_db()
        self.assertEqual(finalisation.diagnostic(row)['finalised'],15)
        before=len(self.graph.calls)
        with patch('django.utils.timezone.now',return_value=NOW+timedelta(seconds=119)):
            self.assertEqual(holds.run(client=self.graph,limit=1),0)
        with patch('django.utils.timezone.now',return_value=NOW+timedelta(seconds=121)):
            holds.run(client=self.graph,limit=1)
        row.refresh_from_db();self.assertEqual(finalisation.diagnostic(row)['state'],'finalised')
        self.assertEqual(sum(len(batch) for batch in self.graph.calls[before:]),4)

    def test_etag_rejection_reverifies_and_permission_failure_preserves_confirmation(self):
        row=self.ready_to_sign();self.confirm(row)
        self.graph.fail['final_promote']=[{'status':412},{'status':403}]
        holds.run(client=self.graph,limit=1);row.refresh_from_db()
        self.assertEqual(finalisation.diagnostic(row)['finalised'],14)
        with patch('django.utils.timezone.now',return_value=NOW+timedelta(seconds=61)):
            holds.run(client=self.graph,limit=1)
        row.refresh_from_db()
        self.assertEqual(row.status,'confirmed_internally');self.assertEqual(finalisation.diagnostic(row)['finalised'],15)
        self.assertEqual(finalisation.diagnostic(row)['state'],'attention_required')

    def test_duplicate_marker_and_uncertain_empty_discovery_never_create(self):
        row=self.ready_to_sign();op=row.hold_operations[0]
        duplicate=deepcopy(self.graph.events[op['eventId']]);duplicate['id']='duplicate-marker'
        self.graph.events['duplicate-marker']=duplicate
        del self.graph.events[op['eventId']]
        self.confirm(row)
        # Two identities bearing the marker must not be selected by guesswork.
        second=deepcopy(duplicate);second['id']='second-duplicate';self.graph.events[second['id']]=second
        holds.run(client=self.graph,limit=2);row.refresh_from_db()
        self.assertEqual(row.hold_operations[0]['stage'],'failed')
        self.assertFalse(any(stage=='final_create' for batch in self.graph.calls for _,stage in batch))
        uncertain=deepcopy(row.hold_operations[0]);uncertain.update(stage='final_discover',attempts=0,creationUncertain=True)
        finalisation.apply(uncertain,{'status':200,'body':{'value':[]}},NOW)
        self.assertEqual(uncertain['stage'],'final_discover');self.assertEqual(uncertain['error'],'graph_retry')

    def test_finalisation_gate_pauses_writes_without_adopting_old_confirmations(self):
        row=self.ready_to_sign();self.confirm(row);before=len(self.graph.calls)
        with override_settings(PERSONAL_CALENDAR_OUTLOOK_FINALISATION_ENABLED=False):
            holds.run(client=self.graph,limit=1)
        row.refresh_from_db();self.assertEqual(len(self.graph.calls),before)
        self.assertEqual(row.status,'confirmed_internally');self.assertEqual(finalisation.diagnostic(row)['state'],'pending')

    def test_acknowledged_but_unverified_patch_has_bounded_read_recovery(self):
        row=self.ready_to_sign();self.confirm(row);op=deepcopy(row.hold_operations[0])
        finalisation.apply(op,{'status':200,'body':deepcopy(self.graph.events[op['eventId']])},NOW)
        op['stage']='final_promote'
        finalisation.apply(op,{'status':200},NOW)
        for attempt in range(holds.MAX_ATTEMPTS):
            finalisation.apply(op,{'status':200,'body':deepcopy(self.graph.events[op['eventId']])},NOW)
        self.assertEqual(op['stage'],'failed');self.assertEqual(op['attempts'],holds.MAX_ATTEMPTS)

    def test_lost_patch_response_recovered_after_lease_without_repeating_patch(self):
        row=self.ready_to_sign();self.confirm(row);self.graph.crash_promote=True
        with self.assertRaisesRegex(RuntimeError,'PATCH'):holds.run(client=self.graph,limit=1)
        row.refresh_from_db();self.assertEqual(row.hold_state,'processing')
        with patch('django.utils.timezone.now',return_value=NOW+holds.LEASE+timedelta(seconds=1)):
            holds.run(client=self.graph,limit=2)
        row.refresh_from_db();self.assertEqual(finalisation.diagnostic(row)['state'],'finalised')
        first=row.hold_operations[0]['identity']
        self.assertEqual(sum(identity==first and stage=='final_promote' for batch in self.graph.calls for identity,stage in batch),1)
        self.assertEqual(len(self.graph.events),16)

    def test_lost_recreation_response_discovered_by_marker_no_second_post(self):
        row=self.ready_to_sign();del self.graph.events[row.hold_operations[0]['eventId']]
        self.confirm(row);self.graph.crash_final_create=True
        with self.assertRaisesRegex(RuntimeError,'POST'):holds.run(client=self.graph,limit=1)
        with patch('django.utils.timezone.now',return_value=NOW+holds.LEASE+timedelta(seconds=1)):
            holds.run(client=self.graph,limit=2)
        row.refresh_from_db();self.assertEqual(finalisation.diagnostic(row)['state'],'finalised')
        self.assertEqual(len(self.graph.events),16)
        self.assertEqual(sum(stage=='final_create' for batch in self.graph.calls for _,stage in batch),1)

    def test_confirmed_final_bookings_never_expiry_cleaned_even_after_deadline(self):
        row=self.ready_to_sign();self.confirm(row);holds.run(client=self.graph,limit=1)
        before=deepcopy(self.graph.events)
        with patch('django.utils.timezone.now',return_value=row.expires_at+timedelta(days=1)):
            reservations.current('apprenticeship',self.learner.pk)
            holds.run(client=self.graph,limit=3)
        row.refresh_from_db();self.assertEqual(row.status,'confirmed_internally');self.assertEqual(self.graph.events,before)

    def test_late_signature_no_final_work_and_historical_confirmation_not_adopted(self):
        row=self.ready_to_sign();self.assertEqual(self.sign('apprentice').status_code,200)
        with patch('django.utils.timezone.now',return_value=row.expires_at):
            self.assertEqual(self.sign('employer').status_code,409)
        row.refresh_from_db();self.assertFalse(any(o.get('finalisation') for o in row.hold_operations))
        MeetingReservation.objects.filter(pk=row.pk).update(status='confirmed_internally',hold_state='ready')
        self.assertEqual(holds.run(client=self.graph,limit=1),0)

    def test_signature_transaction_rollback_removes_confirmation_and_durable_intent(self):
        row=self.ready_to_sign();self.assertEqual(self.sign('apprentice').status_code,200)
        with self.assertRaises(RuntimeError),transaction.atomic(using='enrolment'):
            self.assertEqual(self.sign('employer').status_code,200)
            raise RuntimeError('Synthetic document transaction rollback')
        row.refresh_from_db();self.assertEqual(row.status,'temporarily_reserved')
        self.assertFalse(any(o.get('finalisation') for o in row.hold_operations))

    def test_signature_revokes_inflight_temporary_worker_without_losing_intent(self):
        # Simulate a temporary verification request already outside its lock.
        row=self.ready_to_sign()
        op=deepcopy(row.hold_operations);op[0]['stage']='verify'
        MeetingReservation.objects.filter(pk=row.pk).update(hold_operations=op,hold_state='pending',hold_next_attempt_at=NOW)
        self.graph.on_batch=lambda jobs:self.confirm(row)
        holds.run(client=self.graph,limit=1)
        row.refresh_from_db();self.assertEqual(row.status,'confirmed_internally')
        self.assertTrue(all(o.get('finalisation') for o in row.hold_operations))
        holds.run(client=self.graph,limit=2);row.refresh_from_db()
        self.assertEqual(finalisation.diagnostic(row)['state'],'finalised')

    def test_empty_worker_zero_graph_sql_and_mutation_contract(self):
        with CaptureQueriesContext(connection) as queries,patch('personal_calendar.holds.HoldClient',side_effect=AssertionError('No Graph')):
            with override_settings(PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED=True):self.assertEqual(holds.run(),0)
        print('STEP17_EMPTY',json.dumps({'sqlQueries':len(queries),'graphOperations':0}))
        row=self.ready_to_sign();self.confirm(row);op=row.hold_operations[0]
        op['etag']='"etag"'
        request=graph_holds.request(op,'final_promote')
        self.assertEqual(request['method'],'PATCH');self.assertEqual(request['headers']['If-Match'],'"etag"')
        self.assertEqual(set(request['body']),{'subject','showAs','singleValueExtendedProperties'})
        request=graph_holds.request(op,'final_create')
        self.assertEqual(request['body']['attendees'],[]);self.assertFalse(request['body']['isOnlineMeeting'])
        self.assertEqual(request['body']['transactionId'],op['finalTransactionId'])


class FinalTransportTests(SimpleTestCase):
    def test_typed_and_legacy_hold_titles_preserve_strict_finalisation_identity_checks(self):
        from uuid import uuid4
        op={'identity':str(uuid4()),'meetingType':'progress','eventId':'own',
            'mailbox':'synthetic@example.invalid','start':NOW.isoformat(),
            'end':(NOW+timedelta(minutes=50)).isoformat(),'finalSubject':'Progress Review | Learner 5001','finalStamp':'signed'}
        event=graph_holds.request(op,'create')['body']
        event.update(id='own',isCancelled=False,isAllDay=False,recurrence=None,type='singleInstance',**{'@odata.etag':'exact-etag'})
        for title in ('Temporary — Progress Review','Temporary enrolment meeting reservation'):
            event['subject']=title;self.assertTrue(finalisation.safe_event(event,op))
        for title in ('Temporary — Monthly Coaching Meeting','Unrelated external edit',None):
            event['subject']=title;self.assertFalse(finalisation.safe_event(event,op))
        self.assertFalse(finalisation.safe_event(event,{**op,'meetingType':'unknown'}))
        event['subject']='Temporary — Progress Review';event['id']='another-event'
        self.assertFalse(finalisation.safe_event(event,op))
        event['id']='own';event['singleValueExtendedProperties'][0]['value']='another-operation'
        self.assertFalse(finalisation.safe_event(event,op))

    @override_settings(PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED=True,
        PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True,PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED=True,
        PERSONAL_CALENDAR_OUTLOOK_FINALISATION_ENABLED=True)
    def test_final_requests_use_existing_batch_and_token_cache_without_attendee_mutations(self):
        from uuid import uuid4
        from urllib.parse import unquote
        from .test_graph_availability import Transport,config,response
        from .graph_availability import Client
        calls=[];auth=Transport();client=Client(config(),auth)
        def transport(url,**kwargs):
            jobs=kwargs['json']['requests'];calls.append(jobs)
            return response({'responses':[{'id':job['id'],'status':200,'body':{}} for job in reversed(jobs)]})
        writer=graph_holds.HoldClient(client=client,transport=transport)
        op={'identity':str(uuid4()),'meetingType':'progress','eventId':'exact/id','mailbox':'synthetic@example.invalid',
            'start':NOW.isoformat(),'end':(NOW+timedelta(minutes=50)).isoformat(),
            'etag':'"verified-etag"','finalSubject':'Progress Review | Learner 5001',
            'finalStamp':'signed-hash','finalTransactionId':str(uuid4())}
        writer.batch([(op,stage) for stage in ('final_verify','final_conflicts','final_promote')])
        writer.batch([(op,'final_discover'),(op,'final_create')])
        self.assertEqual(writer.metrics,{'batchRequests':2,'operations':5})
        self.assertEqual(client.metrics['tokenRequests'],1);self.assertEqual(client.metrics['tokenReuses'],1)
        patch_request=calls[0][2]
        self.assertEqual(patch_request['method'],'PATCH');self.assertEqual(patch_request['headers']['If-Match'],'"verified-etag"')
        self.assertNotIn('attendees',patch_request['body']);self.assertNotIn('start',patch_request['body'])
        self.assertIn(finalisation.FINAL_PROPERTY,unquote(calls[0][0]['url']))
        self.assertIn('/calendarView?',calls[0][1]['url'])
        self.assertEqual(calls[1][1]['body']['attendees'],[]);self.assertFalse(calls[1][1]['body']['isOnlineMeeting'])
        with override_settings(PERSONAL_CALENDAR_OUTLOOK_FINALISATION_ENABLED=False),self.assertRaisesRegex(RuntimeError,'finalisation is disabled'):
            writer.batch([(op,'final_promote')])
        self.assertEqual(len(calls),2)
