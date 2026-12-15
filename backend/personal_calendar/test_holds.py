"""Phase 15: real isolated PostgreSQL, synthetic Graph only."""
from copy import deepcopy
from datetime import timedelta
from io import StringIO
import json
import time
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.conf import settings
from django.core.management import call_command
from django.db import connection, connections, transaction
from django.test import TransactionTestCase, override_settings, SimpleTestCase
from django.test.utils import CaptureQueriesContext

from . import holds, reservations, graph_holds, graph_availability, occurrences
from .models import MeetingReservation, LearningCalendar
from . import test_on_demand as fixtures
from .test_reservations import Setup
from .test_occurrences import NOW
from .test_graph_availability import config, Transport


class FakeGraph:
    def __init__(self):
        self.events={};self.calls=[];self.fail={};self.crash_create=False

    def batch(self,jobs):
        assert not connection.in_atomic_block, 'Network work under database locks'
        self.calls.append([(o['identity'],stage) for o,stage in jobs])
        results=[]
        for op,stage in jobs:
            if self.fail.get(stage):
                results.append(self.fail[stage].pop(0));continue
            if stage=='discover':
                values=[e for e in self.events.values() if any(p['value']==op['identity'] for p in e['singleValueExtendedProperties'])]
                results.append({'status':200,'body':{'value':deepcopy(values)}})
            elif stage=='create':
                event=graph_holds.request(op,stage)['body'];event['id']='synthetic-'+op['identity'];event['@odata.etag']='"synthetic-etag"'
                self.events[event['id']]=event
                if self.crash_create:
                    self.crash_create=False;raise RuntimeError('Synthetic process crash after external creation')
                results.append({'status':201,'body':deepcopy(event)})
            elif stage in ('verify','delete_verify'):
                event=self.events.get(op['eventId'])
                results.append({'status':200,'body':deepcopy(event)} if event else {'status':404,'body':{'error':{'code':'ErrorItemNotFound'}}})
            else:
                self.events.pop(op['eventId'],None);results.append({'status':204})
        return results


@skipUnless(getattr(settings,'PERSONAL_CALENDAR_OCCURRENCE_STORAGE',False),'Isolated PostgreSQL required')
@override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True,PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED=True)
class HoldTests(TransactionTestCase):
    databases={'default','enrolment'}
    setUp=fixtures.OnDemandTests.setUp
    person=fixtures.OnDemandTests.person
    context=fixtures.OnDemandTests.context
    build=fixtures.OnDemandTests.build
    def _fixture_teardown(self):
        fixtures.OnDemandTests._fixture_teardown(self)
        from learner_api.models import TrainingPlanDocument
        with connection.cursor() as cursor:
            cursor.execute('TRUNCATE '+connection.ops.quote_name(TrainingPlanDocument._meta.db_table)+' CASCADE')
    body=Setup.body
    document=Setup.document
    sign=Setup.sign

    def reserve(self,body=None):
        class SevenDayStaff(Transport):
            def __call__(self,url,**kwargs):
                response=super().__call__(url,**kwargs)
                for value in response.json().get('value',[]):
                    value['workingHours']['daysOfWeek']=['monday','tuesday','wednesday','thursday','friday','saturday','sunday']
                return response
        return reservations.reserve('apprenticeship',self.learner.pk,body or self.body(),'synthetic',
            provider=graph_availability.Provider(graph_availability.Client(config(),SevenDayStaff())))

    def row(self):
        return MeetingReservation.objects.get(pk=self.reserve()['id'])

    def test_scoped_worker_never_claims_another_reservation(self):
        from uuid import uuid4
        row=self.row();graph=FakeGraph()
        self.assertEqual(holds.run(client=graph,reservation_id=uuid4()),0)
        self.assertFalse(graph.calls);row.refresh_from_db();self.assertEqual(row.hold_state,'pending')
        self.assertEqual(holds.run(client=graph,reservation_id=row.pk,limit=1),1)
        row.refresh_from_db();self.assertEqual(row.hold_state,'ready')

    def test_scoped_expiry_does_not_expire_unselected_reservation(self):
        from uuid import uuid4
        row=self.row()
        with patch('django.utils.timezone.now',return_value=row.expires_at):
            call_command('expire_meeting_reservations',reservation_id=uuid4(),stdout=StringIO())
        row.refresh_from_db();self.assertEqual(row.status,'temporarily_reserved')

    def expire(self,row):
        with patch('django.utils.timezone.now',return_value=row.expires_at):
            call_command('expire_meeting_reservations',stdout=StringIO())

    def test_all_programmes_hold_creation_identity_and_original_deadline(self):
        for i,code in enumerate(('ME_L4','MM_L6','APM_L4','PCP_L6')):
            if i:self.context(code,6000+i)
            else:self.academic['confirmedProgrammeId']=code
            body=self.body();body['recurring']['coaching']['time']=f'{10+i:02}:00';body['recurring']['progress']['time']=f'{15-i:02}:00'
            row=MeetingReservation.objects.get(pk=self.reserve(body)['id']);deadline=row.expires_at;graph=FakeGraph()
            self.assertEqual(holds.run(client=graph,limit=1),1)
            row.refresh_from_db();self.assertEqual(row.hold_state,'ready')
            self.assertEqual(row.expires_at,deadline);self.assertEqual(len(row.hold_operations),16)
            types={str(item.pk):item.preference_key for item in occurrences.rows(row.calendar)}
            for op in row.hold_operations:
                event=graph.events[op['eventId']]
                self.assertEqual(op['meetingType'],types[op['occurrenceId']])
                self.assertEqual(event['subject'],{'coaching':'Temporary — Monthly Coaching Meeting',
                    'progress':'Temporary — Progress Review'}[types[op['occurrenceId']]])
                self.assertEqual(event['attendees'],[]);self.assertFalse(event['isOnlineMeeting'])
                self.assertEqual(event['showAs'],'busy');self.assertEqual(event['transactionId'],op['identity'])
            before=len(graph.calls);self.assertEqual(holds.run(client=graph),0);self.assertEqual(len(graph.calls),before)

    def test_older_pending_operations_resolve_actual_type_without_changing_identities_or_deadline(self):
        row=self.row();deadline=row.expires_at
        for op in row.hold_operations:op.pop('meetingType')
        identities=[op['identity'] for op in row.hold_operations]
        row.save(update_fields=['hold_operations'])
        graph=FakeGraph();holds.run(client=graph,limit=1);row.refresh_from_db()
        self.assertEqual(row.hold_state,'ready');self.assertEqual(row.expires_at,deadline)
        self.assertEqual([op['identity'] for op in row.hold_operations],identities)
        types={str(item.pk):item.preference_key for item in occurrences.rows(row.calendar)}
        for op in row.hold_operations:
            self.assertEqual(op['meetingType'],types[op['occurrenceId']])
            self.assertEqual(graph.events[op['eventId']]['subject'],{'coaching':'Temporary — Monthly Coaching Meeting',
                'progress':'Temporary — Progress Review'}[op['meetingType']])

    def test_duplicate_save_returns_same_operations_without_more_graph(self):
        body=self.body();first=self.reserve(body)
        row=reservations.current('apprenticeship',self.learner.pk,summary_only=True)
        with self.assertNumQueries(0):reservations.summary(row)
        with patch('personal_calendar.on_demand.fetch',side_effect=AssertionError('Unexpected Graph refresh')):
            self.assertEqual(self.reserve(body)['id'],first['id'])
            body['requestId']=str(uuid4())
            self.assertEqual(self.reserve(body)['id'],first['id'])
        self.assertEqual(MeetingReservation.objects.count(),1)

    def test_expiry_and_already_expired_cleanup_preserve_newer_hold_ids(self):
        old=self.row();graph=FakeGraph();holds.run(client=graph,limit=1)
        old.refresh_from_db();old_ids={o['eventId'] for o in old.hold_operations}
        self.expire(old)
        with patch('django.utils.timezone.now',return_value=old.expires_at):
            new=self.row();holds.run(client=graph,limit=1)
            holds.run(client=graph,limit=2)
            new.refresh_from_db();new_ids={o['eventId'] for o in new.hold_operations}
        old.refresh_from_db();self.assertEqual(old.hold_state,'cleaned')
        self.assertFalse(old_ids & set(graph.events));self.assertFalse(old_ids & new_ids)
        self.assertEqual(old.occurrence_ids,new.occurrence_ids)
        self.assertTrue(new_ids <= set(graph.events))

    def test_partial_create_failure_compensates_only_owned_events(self):
        row=self.row();graph=FakeGraph();graph.fail['create']=[{'status':403}]
        holds.run(client=graph,limit=3)
        row.refresh_from_db();self.assertEqual(row.status,'requires_rescheduling')
        self.assertEqual(row.hold_state,'cleaned');self.assertFalse(graph.events)
        self.assertEqual(row.expires_at-row.created_at,timedelta(hours=48))

    def test_throttling_retry_only_failed_operations_and_no_deadline_extension(self):
        row=self.row();graph=FakeGraph();graph.fail['create']=[{'status':429,'headers':{'Retry-After':'120'}}]
        holds.run(client=graph,limit=1);row.refresh_from_db()
        self.assertEqual(sum(o['stage']=='verified' for o in row.hold_operations),15)
        deadline=row.expires_at;before=len(graph.calls)
        self.assertEqual(holds.run(client=graph),0);self.assertEqual(len(graph.calls),before)
        with patch('django.utils.timezone.now',return_value=NOW+timedelta(seconds=121)):
            holds.run(client=graph,limit=1)
        row.refresh_from_db();self.assertEqual(row.hold_state,'ready');self.assertEqual(row.expires_at,deadline)
        self.assertEqual(len(graph.events),16)

    def test_crash_after_create_recovers_from_durable_claim_without_duplicate(self):
        row=self.row();graph=FakeGraph();graph.crash_create=True
        with self.assertRaises(RuntimeError):holds.run(client=graph,limit=1)
        row.refresh_from_db();self.assertEqual(row.hold_state,'processing')
        with patch('django.utils.timezone.now',return_value=NOW+timedelta(minutes=6)):
            holds.run(client=graph,limit=1)
        row.refresh_from_db();self.assertEqual(row.hold_state,'ready');self.assertEqual(len(graph.events),16)

    def test_confirmation_protected_and_provider_signature_not_required(self):
        self.learner.line_manager_contact_id=9901;self.learner.save(update_fields=['line_manager_contact_id'])
        row=self.row();graph=FakeGraph();holds.run(client=graph,limit=1)
        doc=self.document();self.assertEqual(self.sign('apprentice').status_code,200)
        self.assertEqual(self.sign('employer').status_code,200)
        row.refresh_from_db();self.assertEqual(row.status,'confirmed_internally')
        self.expire(row)
        with patch('django.utils.timezone.now',return_value=row.expires_at+timedelta(days=1)):
            self.assertEqual(holds.run(client=graph),0)
        self.assertEqual(len(graph.events),16);doc.refresh_from_db();self.assertFalse(doc.provider_signature)

    def test_pending_holds_do_not_delay_valid_signatures_and_late_signatures_cannot_resurrect(self):
        self.learner.line_manager_contact_id=9901;self.learner.save(update_fields=['line_manager_contact_id'])
        row=self.row();self.document();response=self.sign('apprentice');self.assertEqual(response.status_code,200,response.content)
        self.assertEqual(self.sign('employer').status_code,200)
        graph=FakeGraph()
        with patch('django.utils.timezone.now',return_value=row.expires_at+timedelta(minutes=1)):
            holds.run(client=graph,limit=1)
        row.refresh_from_db();self.assertEqual(row.status,'confirmed_internally');self.assertEqual(row.hold_state,'ready')
        self.context('PCP_L6',6009)
        self.learner.line_manager_contact_id=9901;self.learner.save(update_fields=['line_manager_contact_id'])
        body=self.body();body['recurring']['coaching']['time']='12:00';body['recurring']['progress']['time']='14:00'
        row=MeetingReservation.objects.get(pk=self.reserve(body)['id']);self.document();self.assertEqual(self.sign('apprentice').status_code,200)
        self.expire(row)
        with patch('django.utils.timezone.now',return_value=row.expires_at):self.assertEqual(self.sign('employer').status_code,409)

    def test_manual_event_changes_and_generic_404_never_deleted(self):
        row=self.row();graph=FakeGraph();holds.run(client=graph,limit=1)
        row.refresh_from_db();event_id=row.hold_operations[0]['eventId']
        graph.events[event_id]['attendees']=[{'emailAddress':{'address':'private@example.invalid'}}]
        self.expire(row)
        with patch('django.utils.timezone.now',return_value=row.expires_at):holds.run(client=graph,limit=2)
        row.refresh_from_db();self.assertEqual(row.hold_state,'attention_required')
        self.assertIn(event_id,graph.events)

    def test_delete_partial_retry_and_specific_item_not_found(self):
        row=self.row();graph=FakeGraph();holds.run(client=graph,limit=1);self.expire(row)
        graph.fail['delete']=[{'status':429,'headers':{'Retry-After':'60'}}, {'status':404,'body':{'error':{'code':'ErrorItemNotFound'}}}]
        with patch('django.utils.timezone.now',return_value=row.expires_at):holds.run(client=graph,limit=1)
        row.refresh_from_db();self.assertEqual(row.hold_state,'cleanup_pending')
        self.assertEqual(sum(o['stage']=='deleted' for o in row.hold_operations),15)
        with patch('django.utils.timezone.now',return_value=row.expires_at+timedelta(seconds=61)):holds.run(client=graph,limit=1)
        row.refresh_from_db();self.assertEqual(row.hold_state,'cleaned')

    def test_empty_cleanup_has_no_graph_and_measure_queries(self):
        with CaptureQueriesContext(connection) as queries, patch('personal_calendar.holds.HoldClient',side_effect=AssertionError('Unexpected OAuth/Graph')):
            began=time.perf_counter();call_command('expire_meeting_reservations',stdout=StringIO())
        print('PHASE15_EMPTY',json.dumps({'queries':len(queries),'elapsedMs':round((time.perf_counter()-began)*1000,2),'graphRequests':0}))

    def test_concurrent_full_schedule_and_worker_claims(self):
        academic={self.learner.pk:deepcopy(self.academic)};bodies={self.learner.pk:self.body()}
        self.context('APM_L4',6202);academic[self.learner.pk]=deepcopy(self.academic);bodies[self.learner.pk]=self.body()
        barrier=Barrier(2)
        def attempt(learner_id):
            connections.close_all();barrier.wait(timeout=15)
            try:
                reservations.reserve('apprenticeship',learner_id,bodies[learner_id],'race',
                    provider=graph_availability.Provider(graph_availability.Client(config(),Transport())))
                return 'reserved'
            except ValueError:return 'conflict'
            finally:connections.close_all()
        with patch('personal_calendar.academic.resolve',side_effect=lambda kind,learner_id,**kwargs:deepcopy(academic[learner_id])):
            with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(attempt,academic))
        self.assertCountEqual(results,['reserved','conflict']);self.assertEqual(MeetingReservation.objects.count(),1)
        barrier=Barrier(2)
        def claim(_):
            connections.close_all();barrier.wait(timeout=15)
            try:return holds.claim(NOW) is not None
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:self.assertCountEqual(list(pool.map(claim,range(2))),[True,False])

    def test_expiry_worker_and_signature_race(self):
        self.learner.line_manager_contact_id=9901;self.learner.save(update_fields=['line_manager_contact_id'])
        row=self.row();self.document();self.sign('apprentice')
        graph=FakeGraph();holds.run(client=graph,limit=1)
        barrier=Barrier(2)
        def expire():
            connections.close_all();barrier.wait(timeout=15)
            try:call_command('expire_meeting_reservations',stdout=StringIO());holds.run(client=graph,limit=1)
            finally:connections.close_all()
        def sign():
            connections.close_all();barrier.wait(timeout=15)
            try:return self.sign('employer').status_code
            finally:connections.close_all()
        with patch('django.utils.timezone.now',return_value=row.expires_at):
            with ThreadPoolExecutor(max_workers=2) as pool:
                expired=pool.submit(expire);signed=pool.submit(sign)
                expired.result(timeout=30);self.assertEqual(signed.result(timeout=30),409)
            # SKIP LOCKED may defer materialisation if the rejected signer had
            # the row. Logical expiry still applies; the next pass catches up.
            row.refresh_from_db();self.assertEqual(reservations.effective(row),'expired')
            call_command('expire_meeting_reservations',stdout=StringIO());holds.run(client=graph,limit=1)
        row.refresh_from_db();self.assertEqual(row.status,'expired');self.assertEqual(row.hold_state,'cleaned')

    def test_own_live_holds_exclude_only_verified_identity_and_other_busy_events_still_block(self):
        row=self.row();graph=FakeGraph();holds.run(client=graph,limit=1);row.refresh_from_db()
        op=row.hold_operations[0];begin=graph_availability.datetime.fromisoformat(op['start']);end=graph_availability.datetime.fromisoformat(op['end'])
        from .test_graph_availability import row as schedule
        observed=schedule(op['mailbox'],begin-timedelta(hours=1),end+timedelta(hours=1))
        observed['scheduleItems']=[{'status':'busy','start':{'dateTime':op['start'],'timeZone':'UTC'},'end':{'dateTime':op['end'],'timeZone':'UTC'}}]
        observation=graph_availability.parse(observed,begin-timedelta(hours=1),end+timedelta(hours=1))
        provider=graph_availability.Provider(graph_availability.Client(config(),Transport()))
        provider.observations={op['mailbox']:[observation]}
        own=deepcopy(graph.events[op['eventId']])
        def responses(jobs):return [{'status':200,'body':{'value':[own] if item['identity']==op['identity'] else []}} for item,_ in jobs]
        with patch('personal_calendar.holds.HoldClient.batch',side_effect=responses):
            wrapped=holds.own_availability({},'apprenticeship',self.learner.pk,provider)
            self.assertTrue(wrapped.available(op['mailbox'],begin,end))
        def other(jobs):return [{'status':200,'body':{'value':[own,{'id':'unrelated','showAs':'busy'}]}} for _ in jobs]
        with patch('personal_calendar.holds.HoldClient.batch',side_effect=other):
            wrapped=holds.own_availability({},'apprenticeship',self.learner.pk,provider)
            self.assertFalse(wrapped.available(op['mailbox'],begin,end))
        self.expire(row)
        with patch('django.utils.timezone.now',return_value=row.expires_at),patch('personal_calendar.holds.HoldClient',side_effect=AssertionError('Expired hold must remain busy')):
            self.assertIs(holds.own_availability({},'apprenticeship',self.learner.pk,provider),provider)

    def test_large_history_indexed_cleanup_and_batch_measurements(self):
        row=self.row()
        history=[MeetingReservation(calendar=row.calendar,learner_id=row.learner_id,schedule_revision=row.schedule_revision,
            version=100+i,request_id=uuid4(),status='expired',created_at=NOW-timedelta(days=10),
            expires_at=NOW-timedelta(days=8),hold_state='cleaned',schedule_hash='historical') for i in range(10000)]
        MeetingReservation.objects.bulk_create(history,batch_size=500)
        with connection.cursor() as cursor:
            cursor.execute('ANALYZE "curriculum"."personal_calendar_meeting_reservations"')
            cursor.execute("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) SELECT id FROM curriculum.personal_calendar_meeting_reservations WHERE hold_state IN ('pending','cleanup_pending') AND hold_next_attempt_at<=%s ORDER BY hold_next_attempt_at LIMIT 1",[NOW])
            plan=cursor.fetchone()[0]
            if isinstance(plan,str):plan=json.loads(plan)
        self.assertIn('pc_hold_due',json.dumps(plan))
        with transaction.atomic(),connection.cursor() as cursor:
            sql,params=holds.due_queryset(NOW).query.sql_with_params()
            cursor.execute('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) '+sql,params)
            claim_plan=cursor.fetchone()[0]
            if isinstance(claim_plan,str):claim_plan=json.loads(claim_plan)
        self.assertIn('pc_hold_due',json.dumps(claim_plan));self.assertIn('pc_hold_lease',json.dumps(claim_plan))
        graph=FakeGraph();began=time.perf_counter()
        with CaptureQueriesContext(connection) as queries:holds.run(client=graph,limit=1)
        creation={'queries':len(queries),'elapsedMs':round((time.perf_counter()-began)*1000,2),'batchRequests':len(graph.calls),'operations':sum(map(len,graph.calls))}
        self.expire(row);graph.calls=[]
        with patch('django.utils.timezone.now',return_value=row.expires_at):
            began=time.perf_counter()
            with CaptureQueriesContext(connection) as queries:holds.run(client=graph,limit=1)
        deletion={'queries':len(queries),'elapsedMs':round((time.perf_counter()-began)*1000,2),'batchRequests':len(graph.calls),'operations':sum(map(len,graph.calls))}
        with override_settings(PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED=True),CaptureQueriesContext(connection) as empty,patch('personal_calendar.holds.HoldClient',side_effect=AssertionError('Empty run Graph')):
            began=time.perf_counter();call_command('expire_meeting_reservations',stdout=StringIO())
        empty_measurement={'queries':len(empty),'elapsedMs':round((time.perf_counter()-began)*1000,2),'graphRequests':0}
        print('PHASE15_SCALE',json.dumps({'rows':10001,'returnedDueRows':plan[0]['Plan']['Actual Rows'],'plan':plan,'claimPlan':claim_plan,'create':creation,'cleanup':deletion,'empty':empty_measurement}))

    def test_migration_preserves_existing_rows_and_public_table_oids(self):
        from django.db.migrations.executor import MigrationExecutor
        from . import occurrences
        self.save=fixtures.OnDemandTests.save.__get__(self)
        self.save();calendar=LearningCalendar.objects.get(learner_id=self.learner.pk)
        with override_settings(PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED=False):
            existing=self.row()
        fields=[field.attname for field in MeetingReservation._meta.fields if not field.name.startswith('hold_')]
        reservation_before=MeetingReservation.objects.values(*fields).get(pk=existing.pk)
        before=occurrences.read(calendar)
        def oids():
            with connection.cursor() as cursor:
                cursor.execute("SELECT relname,oid FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind='r' ORDER BY relname")
                return cursor.fetchall()
        original=oids()
        MigrationExecutor(connection).migrate([('personal_calendar','0006_reservation_query_indexes')])
        executor=MigrationExecutor(connection);plan=executor.migration_plan([('personal_calendar','0007_outlook_hold_lifecycle')])
        self.assertEqual([(m.name,back) for m,back in plan],[('0007_outlook_hold_lifecycle',False)])
        executor.migrate([('personal_calendar','0007_outlook_hold_lifecycle')])
        executor=MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes('personal_calendar'))
        self.assertEqual(oids(),original);self.assertEqual(occurrences.read(calendar),before)
        self.assertEqual(MeetingReservation.objects.values(*fields).get(pk=existing.pk),reservation_before)
        self.assertEqual(MeetingReservation.objects.get(pk=existing.pk).hold_state,'not_requested')

    def test_permanent_cleanup_failure_exposes_attention_without_deadline_change(self):
        row=self.row();graph=FakeGraph();holds.run(client=graph,limit=1);self.expire(row)
        graph.fail['delete_verify']=[{'status':503}]*128
        instant=row.expires_at
        for _ in range(8):
            with patch('django.utils.timezone.now',return_value=instant):holds.run(client=graph,limit=1)
            row.refresh_from_db();instant=row.hold_next_attempt_at or instant
        row.refresh_from_db();self.assertEqual(row.hold_state,'attention_required')
        self.assertEqual(row.expires_at-row.created_at,timedelta(hours=48));self.assertEqual(row.status,'expired')

    def test_schedule_rejected_atomically_when_fresh_graph_is_busy(self):
        from unittest.mock import Mock
        provider=Mock();provider.failures={};provider.client.metrics={};provider.available.return_value=False
        with self.assertRaises(ValueError):
            reservations.reserve('apprenticeship',self.learner.pk,self.body(),'blocked',provider=provider)
        self.assertFalse(MeetingReservation.objects.exists());self.assertFalse(LearningCalendar.objects.exists())

    def test_unknown_creation_is_not_declared_cleaned_after_empty_discovery(self):
        row=self.row();graph=FakeGraph()
        graph.fail['create']=[{'status':503}]*16
        holds.run(client=graph,limit=1);self.expire(row)
        with patch('django.utils.timezone.now',return_value=row.expires_at):holds.run(client=graph,limit=1)
        row.refresh_from_db();self.assertEqual(row.hold_state,'cleanup_pending')
        self.assertTrue(all(o.get('creationUncertain') for o in row.hold_operations))

    def test_missing_generic_404_is_not_cleaned_and_batch_metrics_retry_are_bounded(self):
        row=self.row();graph=FakeGraph();graph.fail['create']=[{'status':429,'headers':{'Retry-After':'120'}}]
        holds.run(client=graph,limit=1)
        self.assertEqual(sum(map(len,graph.calls)),47)
        with patch('django.utils.timezone.now',return_value=NOW+timedelta(seconds=121)):
            before=len(graph.calls);holds.run(client=graph,limit=1)
        self.assertEqual(sum(len(batch) for batch in graph.calls[before:]),3)
        print('PHASE15_RETRY',json.dumps({'initialOperations':47,'initialBatchRequests':3,'retryOperations':3,'retryBatchRequests':len(graph.calls)-before}))
        self.expire(row);graph.fail['delete_verify']=[{'status':404,'body':{'error':{'code':'UnknownMailbox'}}}]
        with patch('django.utils.timezone.now',return_value=row.expires_at):holds.run(client=graph,limit=1)
        row.refresh_from_db();self.assertEqual(row.hold_state,'attention_required')


class HoldTransportTests(SimpleTestCase):
    @override_settings(PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED=True)
    def test_real_batch_transport_is_bounded_reuses_token_and_maps_partial_responses(self):
        from .test_graph_availability import response
        auth=Transport();client=graph_availability.Client(config(),auth);calls=[]
        def batch(url,**kwargs):
            calls.append(kwargs['json']['requests'])
            return response({'responses':[{'id':r['id'],'status':429 if r['id']=='1' else 201,
                'headers':{'Retry-After':'90'},'body':{'id':'event-'+r['id']}} for r in reversed(kwargs['json']['requests'])]})
        writer=graph_holds.HoldClient(client=client,transport=batch)
        op={'identity':str(uuid4()),'meetingType':'coaching','mailbox':'synthetic@example.invalid','start':'2027-01-01T11:00:00+00:00','end':'2027-01-01T11:50:00+00:00'}
        result=writer.batch([(op,'create')]*20)
        self.assertEqual(len(calls[0]),20);self.assertEqual(result[1]['status'],429);self.assertEqual(result[0]['body']['id'],'event-0')
        writer.batch([(op,'create')]);self.assertEqual(client.metrics['tokenRequests'],1);self.assertEqual(client.metrics['tokenReuses'],1)
        self.assertEqual(writer.metrics,{'batchRequests':2,'operations':21})
        with self.assertRaises(ValueError):writer.batch([(op,'create')]*21)

    def test_etag_conflict_requires_reverification_and_never_unconditional_delete(self):
        op={'stage':'delete','eventId':'exact-event','mailbox':'synthetic@example.invalid','etag':'old-etag','attempts':0,'nextAttemptAt':NOW.isoformat()}
        self.assertEqual(graph_holds.request(op,'delete')['headers']['If-Match'],'old-etag')
        holds.apply(op,{'status':412},True,NOW)
        self.assertEqual(op['stage'],'delete_verify')

    def test_scheduler_proposals_one_and_five_minutes_without_installing(self):
        import importlib.util
        from pathlib import Path
        spec=importlib.util.spec_from_file_location('scheduler_proposal',Path(__file__).resolve().parents[2]/'tools'/'propose_meeting_cleanup_scheduler.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        for minutes,invocations in ((1,1440),(5,288)):
            result=module.proposal(minutes)
            self.assertIn(f'OnCalendar=*-*-* *:0/{minutes}:00',result)
            self.assertIn('Persistent=true',result);self.assertIn('OnBootSec=30s',result)
            self.assertEqual(24*60//minutes,invocations)
        with self.assertRaises(ValueError):module.proposal(2)
    def test_event_payload_and_identity_validation(self):
        op={'identity':str(uuid4()),'meetingType':'coaching','mailbox':'synthetic@example.invalid','start':'2027-01-01T11:00:00+00:00','end':'2027-01-01T11:50:00+00:00','eventId':'own'}
        event=graph_holds.request(op,'create')['body'];event.update(id='own',**{'@odata.etag':'etag'})
        self.assertTrue(graph_holds.valid_event(event,op));event['attendees']=[{}]
        self.assertFalse(graph_holds.valid_event(event,op))
        self.assertEqual(graph_holds.retry_seconds({'Retry-After':'180'},1,NOW),180)

    def test_writes_disabled_by_default_before_authentication(self):
        with override_settings(PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED=False):
            client=graph_holds.HoldClient(client=object())
            with self.assertRaisesRegex(RuntimeError,'disabled'):client.batch([({},'create')])
