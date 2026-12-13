"""Isolated PostgreSQL and mocked staff-calendar writes; no live Manager calendars."""
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4
from unittest import skipUnless
from unittest.mock import patch
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from django.db import connections,transaction
from django.conf import settings
from django.db import connection
from django.test import TransactionTestCase, override_settings, RequestFactory
from django.test.utils import CaptureQueriesContext

from . import test_holds as fixtures
from . import manager_review as manager, holds, reservations, service, occurrences
from .models import MeetingReservation, MonthlyCoachingMeeting, ProgressReview
from .test_occurrences import NOW
from .test_graph_availability import config, Transport
from .graph_availability import Client,Provider


@skipUnless(getattr(settings,'PERSONAL_CALENDAR_OCCURRENCE_STORAGE',False),'Isolated PostgreSQL only')
@override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True,PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED=True,PERSONAL_CALENDAR_MANAGER_REVIEW_ENABLED=True)
class ManagerTests(TransactionTestCase):
    databases={'default','enrolment'}
    person=fixtures.HoldTests.person
    context=fixtures.HoldTests.context
    build=fixtures.HoldTests.build
    body=fixtures.HoldTests.body
    reserve=fixtures.HoldTests.reserve
    _fixture_teardown=fixtures.HoldTests._fixture_teardown
    document=fixtures.HoldTests.document
    sign=fixtures.HoldTests.sign

    def setUp(self):
        fixtures.HoldTests.setUp(self)
        self.account=SimpleNamespace(pk=9901,subject_id=9901,subject_type='employer',role='employer',is_active=True)
        from login.models import LoginAccount
        LoginAccount.objects.create(id=9901,subject_id=9901,subject_type='employer',role='employer',is_active=True,email='manager@example.invalid')
        self.learner.line_manager_contact_id=9901;self.learner.save(update_fields=['line_manager_contact_id'])
        self.graph=fixtures.FakeGraph()

    def row(self):
        row=MeetingReservation.objects.get(pk=self.reserve()['id'])
        holds.run(client=self.graph,limit=1);row.refresh_from_db();self.assertEqual(row.hold_state,'ready')
        return row

    def authority(self,row):
        return {'reservationId':str(row.pk),'version':row.version,'fingerprint':manager.pr_fingerprint(row)}

    def proposal(self,row):
        return {**self.authority(row),'requestId':str(uuid4()),'recurring':{'progress':{'key':'4','time':'14:00','exceptions':{}}}}

    def stage(self,row,body=None):
        # Existing own-hold Graph read is independently tested with identity-aware
        # fixtures; this fixture has no overlapping busy intervals.
        with patch('personal_calendar.holds.own_availability',side_effect=lambda data,kind,learner,provider:provider):
            return manager.reschedule('apprenticeship',self.learner.pk,self.account,body or self.proposal(row),provider=Provider(Client(config(),Transport())))

    def finish(self):
        holds.run(client=self.graph,limit=3)

    def test_confirm_identity_version_no_graph_or_mcm_mutation(self):
        row=self.row();before=list(MonthlyCoachingMeeting.objects.values());events=deepcopy(self.graph.events)
        deadline=row.expires_at;body=self.authority(row)
        with patch('personal_calendar.graph_holds.HoldClient.batch',side_effect=AssertionError('Confirmation Graph call')),CaptureQueriesContext(connection) as queries:
            result=manager.confirm('apprenticeship',self.learner.pk,self.account,body)
        print('PHASE16_CONFIRM',json.dumps({'queries':len(queries),'graphOperations':0}))
        self.assertEqual(result['state'],'confirmed');row.refresh_from_db()
        self.assertTrue(manager.confirmed(row,9901));self.assertEqual(row.status,'temporarily_reserved');self.assertEqual(row.expires_at,deadline)
        self.assertEqual(list(MonthlyCoachingMeeting.objects.values()),before);self.assertEqual(self.graph.events,events)
        self.assertEqual(manager.confirm('apprenticeship',self.learner.pk,self.account,body),result)

    def test_queue_checks_approved_schedules_without_building_candidate_grids(self):
        row=self.row();manager.confirm('apprenticeship',self.learner.pk,self.account,self.authority(row))
        before=deepcopy(self.graph.events)
        with patch('personal_calendar.service.options',side_effect=AssertionError('Unneeded candidate grids')),\
             patch('personal_calendar.graph_availability.requests.post',side_effect=AssertionError('Graph during queue')):
            self.assertIsNone(manager.queue(self.account)['review'])
        row.refresh_from_db();row.manager_review.pop('confirmation');row.save(update_fields=['manager_review'])
        value=manager.queue(self.account)['review']
        self.assertTrue(value['required']);self.assertIn('calendar',value)
        self.assertEqual(self.graph.events,before);row.refresh_from_db()
        self.assertEqual(row.status,'temporarily_reserved');self.assertIsNone(row.confirmed_at)

    def test_queue_projection_preserves_current_authority_requirements_and_ownership(self):
        row=self.row();manager.confirm('apprenticeship',self.learner.pk,self.account,self.authority(row))
        def parity(expected):
            full=manager.review('apprenticeship',self.learner.pk,self.account)
            quick=manager.review('apprenticeship',self.learner.pk,self.account,queue_only=True)
            self.assertEqual(full['required'],expected);self.assertEqual(quick['required'],expected)
        parity(False)
        academic=deepcopy(self.academic)
        self.academic['deliveries'][0]['end']='2027-05-15';parity(False)  # PR windows remain unchanged.
        self.academic['deliveries'][0]['end']='2027-04-30';parity(True);self.academic=academic
        self.first.status='Inactive';self.first.save(update_fields=['status']);parity(True)
        self.first.status='Active';self.first.save(update_fields=['status']);parity(False)
        item=ProgressReview.objects.filter(learner_id=self.learner.pk).first()
        initial=(item.start_at,item.end_at,item.actual_date)
        item.start_at+=timedelta(days=1);item.end_at+=timedelta(days=1);item.actual_date+=timedelta(days=1)
        item.save(update_fields=['start_at','end_at','actual_date']);parity(True)
        item.start_at,item.end_at,item.actual_date=initial;item.save(update_fields=['start_at','end_at','actual_date'])
        row.refresh_from_db();metadata=deepcopy(row.manager_review)
        row.manager_review['pending']={'requestId':str(uuid4()),'state':'creating'};row.save(update_fields=['manager_review']);parity(True)
        row.manager_review=metadata;row.save(update_fields=['manager_review']);parity(False)
        self.learner.line_manager_contact_id=9902;self.learner.save(update_fields=['line_manager_contact_id'])
        for quick in (False,True):
            with self.assertRaises(PermissionError):manager.review('apprenticeship',self.learner.pk,self.account,queue_only=quick)

    def test_reschedule_publishes_only_after_verification_preserves_mcm_and_deadline(self):
        row=self.row();deadline=row.expires_at;body=self.proposal(row)
        before=list(MonthlyCoachingMeeting.objects.values());pr_before=list(ProgressReview.objects.values());operations=deepcopy(row.hold_operations)
        self.assertEqual(self.stage(row,body)['state'],'pending')
        self.assertEqual(list(ProgressReview.objects.values()),pr_before)
        self.assertEqual(self.stage(row,body)['state'],'pending')
        before_calls=len(self.graph.calls);self.finish();row.refresh_from_db()
        self.assertEqual(row.version,2);self.assertEqual(row.expires_at,deadline);self.assertTrue(manager.confirmed(row,9901))
        self.assertEqual(list(MonthlyCoachingMeeting.objects.values()),before)
        self.assertEqual({v['id'] for v in pr_before},set(ProgressReview.objects.values_list('id',flat=True)))
        for op in operations:
            if any(str(v['id'])==op['occurrenceId'] for v in before):self.assertIn(op['eventId'],self.graph.events)
        self.assertEqual(len(self.graph.events),16)
        self.assertEqual(self.stage(row,body)['state'],'rescheduled')
        self.assertEqual(service.build('apprenticeship',self.learner.pk)['managerScheduleNotification']['message'],'Your Progress Review schedule has been updated by your manager.')
        print('PHASE16_REPLACE',json.dumps({'changedReviews':4,'graphSuboperations':sum(len(c) for c in self.graph.calls[before_calls:]),'httpBatches':len(self.graph.calls)-before_calls}))

    def test_all_four_programme_rules(self):
        for i,code in enumerate(('ME_L4','MM_L6','APM_L4','PCP_L6')):
            if i:self.context(code,7100+i)
            else:self.academic['confirmedProgrammeId']=code
            self.learner.line_manager_contact_id=9901;self.learner.save(update_fields=['line_manager_contact_id'])
            body=self.body();body['recurring']['coaching']['time']=f'{9+i:02}:00';body['recurring']['progress']['time']=f'{15-i:02}:00'
            row=MeetingReservation.objects.get(pk=self.reserve(body)['id']);holds.run(client=self.graph,limit=1)
            manager.confirm('apprenticeship',self.learner.pk,self.account,self.authority(row))
            row.refresh_from_db();self.assertTrue(manager.confirmed(row,9901))

    def test_partial_failure_preserves_previous_schedule_and_holds(self):
        row=self.row();before=list(ProgressReview.objects.values());events=set(self.graph.events)
        self.stage(row);self.graph.fail['create']=[{'status':403}]
        self.finish();row.refresh_from_db()
        self.assertEqual(list(ProgressReview.objects.values()),before);self.assertEqual(row.version,1)
        self.assertEqual(row.status,'temporarily_reserved');self.assertEqual(set(self.graph.events),events)
        self.assertFalse(row.manager_review.get('pending'))

    def test_expiry_during_replacement_never_resurrects(self):
        row=self.row();self.stage(row)
        with patch('django.utils.timezone.now',return_value=row.expires_at):self.finish()
        row.refresh_from_db();self.assertEqual(row.status,'expired');self.assertEqual(row.version,1)
        self.assertFalse(self.graph.events)

    def test_unauthorised_stale_and_changed_manager(self):
        row=self.row();body=self.authority(row)
        other=SimpleNamespace(**{**vars(self.account),'subject_id':9902})
        with self.assertRaises(PermissionError):manager.confirm('apprenticeship',self.learner.pk,other,body)
        with self.assertRaises(ValueError):manager.confirm('apprenticeship',self.learner.pk,self.account,{**body,'version':99})
        self.stage(row);self.learner.line_manager_contact_id=9902;self.learner.save(update_fields=['line_manager_contact_id'])
        self.finish();row.refresh_from_db();self.assertEqual(row.version,1)

    def test_training_plan_gate_and_signature_is_separate(self):
        row=self.row()
        with self.assertRaisesRegex(ValueError,'Manager confirmation'):self.document()
        manager.confirm('apprenticeship',self.learner.pk,self.account,self.authority(row))
        doc=self.document();self.assertFalse(doc.employer_signature)
        self.assertEqual(self.sign('apprentice').status_code,200);self.assertEqual(self.sign('employer').status_code,200)
        row.refresh_from_db();self.assertEqual(row.status,'confirmed_internally')

    @override_settings(DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter'])
    def test_real_router_keeps_manager_and_staff_locks_in_calendar_transaction(self):
        row=self.row()
        manager.confirm('apprenticeship',self.learner.pk,self.account,self.authority(row))
        self.stage(row);self.finish();row.refresh_from_db()
        self.assertEqual(row.version,2)
        self.assertTrue(manager.confirmed(row,9901))

    def test_document_alias_reuses_locked_reservation_without_self_blocking(self):
        row=self.row();manager.confirm('apprenticeship',self.learner.pk,self.account,self.authority(row))
        doc=self.document()
        from learner_api.models import TrainingPlanDocument
        routed=TrainingPlanDocument.objects.using('enrolment').get(pk=doc.pk)
        # Same physical database, independent connections: the production case.
        self.assertIsNot(connections['default'],connections['enrolment'])
        with connection.cursor() as cursor:cursor.execute("SET statement_timeout='1500ms'")
        try:
            with transaction.atomic(using='enrolment'):
                reservations.bind_document(routed)
        finally:
            with connection.cursor() as cursor:cursor.execute('RESET statement_timeout')
        row.refresh_from_db();self.assertEqual(row.training_plan_id,doc.pk)

    def test_issued_document_is_retained_and_requires_authorised_reissue(self):
        row=self.row();manager.confirm('apprenticeship',self.learner.pk,self.account,self.authority(row));doc=self.document()
        old=deepcopy(doc.otjh);self.stage(row);self.finish();row.refresh_from_db();doc.refresh_from_db()
        self.assertEqual(doc.otjh,old);self.assertIsNone(row.training_plan_id)
        self.assertEqual(self.sign('employer').status_code,409)

    def test_staged_slots_block_other_reservations_and_availability(self):
        row=self.row();self.stage(row);row.refresh_from_db()
        pref=next(iter(row.manager_review['pending']['preferences'].values()));key='staff:'+pref['ownership']['staffUuid']
        from datetime import datetime
        intervals=manager.staged_intervals({key},datetime.fromisoformat(pref['start']),datetime.fromisoformat(pref['end']),calendar_id=-1)
        self.assertTrue(intervals[key])
        self.assertFalse(manager.staged_intervals({key},datetime.fromisoformat(pref['start']),datetime.fromisoformat(pref['end']),calendar_id=row.calendar_id)[key])

    def test_server_gate_and_disabled_historical_access(self):
        from .manager_views import ManagerReviewMiddleware
        row=self.row();request=RequestFactory().post('/learner_api/training-plan/sign/')
        request.login_account=self.account
        gate=ManagerReviewMiddleware(lambda r:None)
        self.assertEqual(gate.process_view(request,lambda:None,[],{'learner_id':self.learner.pk}).status_code,409)
        request.path_info='/login_api/logout/'
        self.assertIsNone(gate.process_view(request,lambda:None,[],{}))
        with override_settings(PERSONAL_CALENDAR_MANAGER_REVIEW_ENABLED=False),self.assertNumQueries(0):
            self.assertIsNone(gate.process_view(request,lambda:None,[],{}))
            self.assertFalse(manager.review('apprenticeship',self.learner.pk,self.account)['enabled'])

    def test_all_four_programmes_reschedule_without_replacing_unaffected_mcms(self):
        for i,code in enumerate(('ME_L4','MM_L6','APM_L4','PCP_L6')):
            if i:self.context(code,7300+i)
            else:self.academic['confirmedProgrammeId']=code
            self.learner.line_manager_contact_id=9901;self.learner.save(update_fields=['line_manager_contact_id'])
            body=self.body();body['recurring']['coaching']['time']=f'{9+i:02}:00';body['recurring']['progress']['time']=f'{15-i:02}:00'
            row=MeetingReservation.objects.get(pk=self.reserve(body)['id']);holds.run(client=self.graph,limit=1)
            mcm=list(MonthlyCoachingMeeting.objects.filter(learner_id=self.learner.pk).values())
            proposal=self.proposal(row);proposal['recurring']['progress']['time']='13:00' if i==3 else f'{9+i:02}:00'
            self.stage(row,proposal);self.finish();row.refresh_from_db()
            self.assertEqual(row.version,2,(code,row.manager_review.get('lastResult'),row.hold_state));self.assertTrue(manager.confirmed(row,9901))
            self.assertEqual(list(MonthlyCoachingMeeting.objects.filter(learner_id=self.learner.pk).values()),mcm)
            if code in ('PCP_L6','APM_L4'):
                self.assertTrue(all(p.start_at.weekday() in (2,3,4) for p in ProgressReview.objects.filter(learner_id=self.learner.pk)))

    def test_late_confirmation_inactive_manager_and_academic_change(self):
        row=self.row()
        with patch('django.utils.timezone.now',return_value=row.expires_at):
            with self.assertRaises(ValueError):manager.confirm('apprenticeship',self.learner.pk,self.account,self.authority(row))
        before=set(self.graph.events);self.stage(row)
        self.academic['deliveries'][0]['end']='2027-05-31'
        self.finish();row.refresh_from_db();self.assertEqual(row.version,1);self.assertEqual(set(self.graph.events),before)

    def test_deactivated_manager_cannot_finish_staged_change(self):
        from login.models import LoginAccount
        row=self.row();before=list(ProgressReview.objects.values());self.stage(row)
        LoginAccount.objects.filter(pk=9901).update(is_active=False)
        self.finish();row.refresh_from_db();self.assertEqual(row.version,1);self.assertEqual(list(ProgressReview.objects.values()),before)

    def test_expiry_during_graph_call_compensates_new_and_old_identities(self):
        row=self.row();self.stage(row);original=self.graph.batch;expired=[False]
        def responses(jobs):
            result=original(jobs)
            if any(stage=='create' for _,stage in jobs):
                expired[0]=True
            return result
        self.graph.batch=responses
        with patch('personal_calendar.holds.timezone.now',side_effect=lambda:row.expires_at if expired[0] else NOW):self.finish()
        row.refresh_from_db();self.assertEqual(row.status,'expired');self.assertEqual(row.version,1);self.assertFalse(self.graph.events)

    def test_old_hold_deletion_failure_does_not_roll_back_verified_replacement(self):
        row=self.row();self.stage(row);self.graph.fail['delete']=[{'status':429,'headers':{'Retry-After':'120'}}]
        self.finish();row.refresh_from_db();self.assertEqual(row.version,2);self.assertTrue(manager.confirmed(row,9901))
        self.assertTrue(any(op.get('retired') and op['stage']=='delete_verify' for op in row.hold_operations))
        new_ids={o['eventId'] for o in row.hold_operations if o.get('replacement') and not o.get('retired')}
        self.assertTrue(new_ids<=set(self.graph.events))
        with patch('django.utils.timezone.now',return_value=NOW+timedelta(seconds=121)):self.finish()
        self.assertTrue(new_ids<=set(self.graph.events));self.assertEqual(len(self.graph.events),16)

    def test_issued_and_signed_documents_not_silently_changed_or_transferred(self):
        row=self.row();manager.confirm('apprenticeship',self.learner.pk,self.account,self.authority(row));doc=self.document()
        self.assertEqual(self.sign('apprentice').status_code,200);doc.refresh_from_db();before=doc.apprentice_signature
        self.stage(row);self.finish();doc.refresh_from_db();row.refresh_from_db()
        self.assertEqual(doc.apprentice_signature,before);self.assertEqual(row.signature_evidence,{})
        self.assertEqual(self.sign('employer').status_code,409)
        schedule=reservations.document_schedule('apprenticeship',self.learner.pk)
        actual={str(p.pk):p.start_at.isoformat() for p in ProgressReview.objects.all()}
        for item in schedule['entries']:
            if item['type']=='progress':self.assertEqual(__import__('datetime').datetime.fromisoformat(item['start']),__import__('datetime').datetime.fromisoformat(actual[item['id']]))

    def test_duplicate_request_conflict_rules_and_legacy_records(self):
        row=self.row();body=self.proposal(row);self.stage(row,body)
        with self.assertRaises(ValueError):self.stage(row,{**body,'recurring':{'progress':{'key':'4','time':'15:00'}}})
        with self.assertRaises(ValueError):self.stage(row,{**self.proposal(row),'recurring':{'coaching':{'key':'last:4','time':'10:00'}}})
        self.finish();row.refresh_from_db()
        row.manager_review={};row.save(update_fields=['manager_review'])
        self.assertFalse(manager.review('apprenticeship',self.learner.pk,self.account)['required'])
        self.assertIsNone(manager.require_confirmation(row))

    def test_unrelated_changes_keep_confirmation_but_pr_changes_invalidate(self):
        row=self.row();manager.confirm('apprenticeship',self.learner.pk,self.account,self.authority(row))
        self.learner.phone_number='synthetic';self.learner.save(update_fields=['phone_number'])
        self.assertFalse(manager.review('apprenticeship',self.learner.pk,self.account)['required'])
        ProgressReview.objects.filter(learner_id=self.learner.pk).update(start_at=__import__('django').db.models.F('start_at')+timedelta(hours=1),end_at=__import__('django').db.models.F('end_at')+timedelta(hours=1))
        self.assertTrue(manager.review('apprenticeship',self.learner.pk,self.account)['required'])

    def test_competing_manager_changes_and_new_learner_booking(self):
        row=self.row();self.stage(row)
        academic={self.learner.pk:deepcopy(self.academic)}
        self.context('APM_L4',7402);academic[self.learner.pk]=deepcopy(self.academic)
        body=self.body();body['recurring']['progress']['time']='14:00'
        with patch('personal_calendar.academic.resolve',side_effect=lambda kind,learner_id,**kwargs:deepcopy(academic[learner_id])):
            # Even though old PR rows still say 13:00, staged 14:00 is protected.
            with self.assertRaises(ValueError):self.reserve(body)

    def test_concurrent_confirm_and_expiry_have_no_late_confirmation(self):
        row=self.row();body=self.authority(row);barrier=Barrier(2)
        def confirm():
            connections.close_all();barrier.wait(timeout=15)
            try:manager.confirm('apprenticeship',self.learner.pk,self.account,body);return 'confirmed'
            except ValueError:return 'expired'
            finally:connections.close_all()
        def expire():
            connections.close_all();barrier.wait(timeout=15)
            try:return reservations.current('apprenticeship',self.learner.pk).status
            finally:connections.close_all()
        with patch('django.utils.timezone.now',return_value=row.expires_at):
            with ThreadPoolExecutor(max_workers=2) as pool:
                confirming=pool.submit(confirm);expiring=pool.submit(expire)
                self.assertEqual(confirming.result(timeout=30),'expired');self.assertEqual(expiring.result(timeout=30),'expired')
        row.refresh_from_db();self.assertFalse(row.manager_review.get('confirmation'))

    def test_api_authority_csrf_and_direct_access(self):
        from .manager_views import manager_schedule
        row=self.row();factory=RequestFactory();url='/learner_api/manager-meeting-review/apprenticeship/5001/'
        request=factory.get(url);request.login_account=self.account
        result=manager_schedule(request,kind='apprenticeship',learner_id=self.learner.pk)
        self.assertEqual(result.status_code,200)
        request.login_account=SimpleNamespace(**{**vars(self.account),'role':'staff'})
        self.assertEqual(manager_schedule(request,kind='apprenticeship',learner_id=self.learner.pk).status_code,404)
        request.login_account=self.account
        self.assertEqual(manager_schedule(request,kind='apprenticeship',learner_id=999999).status_code,404)
        post=factory.post(url,json.dumps({'action':'confirm',**self.authority(row)}),content_type='application/json');post.login_account=self.account
        self.assertEqual(manager_schedule(post,kind='apprenticeship',learner_id=self.learner.pk).status_code,403)
        post._dont_enforce_csrf_checks=True
        self.assertEqual(manager_schedule(post,kind='apprenticeship',learner_id=self.learner.pk).status_code,200)

    def test_migration_only_adds_manager_metadata_and_preserves_original_state(self):
        from django.db.migrations.executor import MigrationExecutor
        row=self.row();row.manager_review={};row.save(update_fields=['manager_review'])
        fields=[f.attname for f in MeetingReservation._meta.fields if f.name!='manager_review']
        before=MeetingReservation.objects.values(*fields).get(pk=row.pk)
        with connection.cursor() as q:
            q.execute("SELECT oid FROM pg_class WHERE oid='curriculum.personal_calendar_meeting_reservations'::regclass")
            oid=q.fetchone()[0]
        MigrationExecutor(connection).migrate([('personal_calendar','0007_outlook_hold_lifecycle')])
        executor=MigrationExecutor(connection);target=('personal_calendar','0008_manager_progress_review')
        self.assertEqual([(m.name,back) for m,back in executor.migration_plan([target])],[(target[1],False)])
        executor.migrate([target])
        self.assertEqual(MeetingReservation.objects.values(*fields).get(pk=row.pk),before)
        self.assertEqual(MeetingReservation.objects.get(pk=row.pk).manager_review,{})
        with connection.cursor() as q:
            q.execute("SELECT oid FROM pg_class WHERE oid='curriculum.personal_calendar_meeting_reservations'::regclass")
            self.assertEqual(q.fetchone()[0],oid)

    def test_migration_requires_draining_old_writers_without_database_default(self):
        from django.db import IntegrityError
        from django.db.migrations.executor import MigrationExecutor
        row=self.row()
        with connection.cursor() as cursor:
            cursor.execute("SELECT is_nullable,column_default FROM information_schema.columns WHERE table_schema='curriculum' AND table_name='personal_calendar_meeting_reservations' AND column_name='manager_review'")
            self.assertEqual(cursor.fetchone(),('NO',None))
        historical=MigrationExecutor(connection).loader.project_state(
            [('personal_calendar','0007_outlook_hold_lifecycle')]).apps.get_model('personal_calendar','MeetingReservation')
        values=MeetingReservation.objects.values().get(pk=row.pk)
        values.pop('manager_review');values.update(id=uuid4(),request_id=uuid4(),version=99,status='expired')
        # Reproduce the old binary's insert rather than assuming rolling safety.
        with self.assertRaisesMessage(IntegrityError,'manager_review'):
            with transaction.atomic():historical.objects.create(**values)

    def test_incomplete_hold_identity_cannot_authorise_deletion(self):
        from .graph_holds import valid_event
        row=self.row();op=row.hold_operations[0];event=deepcopy(self.graph.events[op['eventId']])
        self.assertTrue(valid_event(event,op))
        event.pop('attendees');self.assertFalse(valid_event(event,op))
        event['attendees']=None;self.assertFalse(valid_event(event,op))
        event['attendees']=[];event['@odata.etag']={'invalid':'shape'}
        self.assertFalse(valid_event(event,op))

    def test_known_organisation_mismatch_has_fallback_but_can_block_document_sources(self):
        from django.db import DatabaseError
        from learner_api.apprenticeship_agreement import _employer_address
        from enrolment_api.document_templates.learner_sources import employer_postcode
        learner=SimpleNamespace(organisation_id=123,employer_address='Synthetic recorded address')
        with patch('enrolment_api.ilr_employer_details.organisation_for_learner',side_effect=DatabaseError('column Organisations.Logo_url does not exist')):
            with self.assertLogs('learner_api.apprenticeship_agreement',level='ERROR'):
                self.assertEqual(_employer_address(learner),'Synthetic recorded address')
            # Other existing source readers have no fallback. Do not call this
            # a cosmetic warning or silently change unrelated employer logic.
            with self.assertRaisesMessage(DatabaseError,'Logo_url'):
                employer_postcode(learner,{'postcode':'SYNTHETIC'})

    def test_summary_notification_and_latest_training_plan_schedule_remain_learner_scoped(self):
        row=self.row();self.stage(row);self.finish();row.refresh_from_db()
        with CaptureQueriesContext(connection) as queries:
            data=service.build('apprenticeship',self.learner.pk)
            document=reservations.document_schedule('apprenticeship',self.learner.pk)
        self.assertEqual(document['scheduleVersion'],2)
        self.assertIn('managerScheduleNotification',data)
        meeting_reads=[q['sql'] for q in queries if 'FROM "curriculum"."personal_calendar_' in q['sql']]
        self.assertTrue(meeting_reads);self.assertTrue(all('WHERE' in q and 'learner_id' in q for q in meeting_reads))

    def test_own_replaceable_hold_partial_overlap_still_checks_unrelated_busy_events(self):
        row=self.row();row.refresh_from_db()
        op=next(o for o in row.hold_operations if o['occurrenceId'] in {str(p.pk) for p in ProgressReview.objects.all()})
        from datetime import datetime
        begin=datetime.fromisoformat(op['start']);end=datetime.fromisoformat(op['end'])
        from .test_graph_availability import row as observation_row
        provider=Provider(Client(config(),Transport()))
        raw=observation_row(op['mailbox'],begin-timedelta(hours=1),end+timedelta(hours=1))
        raw['scheduleItems']=[{'status':'busy','start':{'dateTime':op['start'],'timeZone':'UTC'},'end':{'dateTime':op['end'],'timeZone':'UTC'}}]
        from .graph_availability import parse
        provider.observations={op['mailbox']:[parse(raw,begin-timedelta(hours=1),end+timedelta(hours=1))]}
        current={'requirements':[{'id':'chosen'}],'preferences':{'chosen':{'occurrenceId':op['occurrenceId']}}}
        own=deepcopy(self.graph.events[op['eventId']])
        with patch('personal_calendar.holds.HoldClient.batch',return_value=[{'status':200,'body':{'value':[own]}}]):
            wrapped=holds.own_availability(current,'apprenticeship',self.learner.pk,provider)
            self.assertTrue(wrapped.available(op['mailbox'],begin+timedelta(minutes=30),end+timedelta(minutes=30)))
        other={**own,'id':'UNRELATED','singleValueExtendedProperties':[]}
        with patch('personal_calendar.holds.HoldClient.batch',return_value=[{'status':200,'body':{'value':[own,other]}}]):
            wrapped=holds.own_availability(current,'apprenticeship',self.learner.pk,provider)
            self.assertFalse(wrapped.available(op['mailbox'],begin+timedelta(minutes=30),end+timedelta(minutes=30)))

    def test_measure_fresh_staff_reads_and_targeted_stage_queries(self):
        row=self.row();provider=Provider(Client(config(),Transport()));reads=[]
        from datetime import datetime
        def own_reads(jobs):
            reads.append(len(jobs));result=[]
            for op,_ in jobs:
                first,last=datetime.fromisoformat(op['start']),datetime.fromisoformat(op['end'])
                events=[deepcopy(event) for event in self.graph.events.values() if
                    first<=datetime.fromisoformat(event['start']['dateTime'])<last]
                result.append({'status':200,'body':{'value':events}})
            return result
        with patch('personal_calendar.holds.HoldClient.batch',side_effect=own_reads),CaptureQueriesContext(connection) as queries:
            manager.reschedule('apprenticeship',self.learner.pk,self.account,self.proposal(row),provider=provider)
        print('PHASE16_STAGE',json.dumps({'queries':len(queries),'scheduleRequests':provider.client.metrics['scheduleRequests'],
            'tokenRequests':provider.client.metrics['tokenRequests'],'ownHoldReadSuboperations':sum(reads),
            'ownHoldReadBatchRequests':len(reads),'managerCalendarRequests':0}))

    def test_simultaneous_staging_requests_have_one_durable_replacement(self):
        row=self.row();body=self.proposal(row);barrier=Barrier(2)
        # Synchronise after both independent fresh observations, before locks.
        original=manager.on_demand.fetch
        def observed(*args,**kwargs):
            result=original(*args,**kwargs);barrier.wait(timeout=20);return result
        def stage(_):
            connections.close_all()
            try:
                manager.reschedule('apprenticeship',self.learner.pk,self.account,{**body,'requestId':str(uuid4())},provider=Provider(Client(config(),Transport())))
                return 'pending'
            except ValueError:return 'conflict'
            finally:connections.close_all()
        with patch('personal_calendar.holds.own_availability',side_effect=lambda data,kind,learner,provider:provider),patch('personal_calendar.on_demand.fetch',side_effect=observed):
            with ThreadPoolExecutor(max_workers=2) as pool:self.assertCountEqual(list(pool.map(stage,range(2))),['pending','conflict'])
        row.refresh_from_db();self.assertEqual(len([o for o in row.hold_operations if o.get('replacement')]),4)
        self.assertEqual(row.expires_at-row.created_at,timedelta(hours=48))

    def test_replacement_recovers_after_process_restart_without_duplicate_events(self):
        row=self.row();self.stage(row);before=list(ProgressReview.objects.values());self.graph.crash_create=True
        with self.assertRaises(RuntimeError):holds.run(client=self.graph,limit=1)
        row.refresh_from_db();self.assertEqual(row.version,1);self.assertEqual(list(ProgressReview.objects.values()),before)
        with patch('django.utils.timezone.now',return_value=NOW+timedelta(minutes=6)):self.finish()
        row.refresh_from_db();self.assertEqual(row.version,2);self.assertTrue(manager.confirmed(row,9901))
        self.assertEqual(len(self.graph.events),16)

    def test_replacement_recovers_after_database_disconnect_following_graph_creation(self):
        from django.db import OperationalError
        row=self.row();self.stage(row);original=self.graph.batch;disconnected=False
        def disconnect(jobs):
            nonlocal disconnected
            result=original(jobs)
            if not disconnected and any(stage=='create' for _,stage in jobs):
                disconnected=True;connections['default'].close()
                raise OperationalError('Synthetic database disconnection after Graph creation')
            return result
        with patch.object(self.graph,'batch',side_effect=disconnect):
            with self.assertRaises(OperationalError):holds.run(client=self.graph,limit=1)
        row.refresh_from_db();self.assertEqual(row.version,1)
        with patch('django.utils.timezone.now',return_value=NOW+timedelta(minutes=6)):self.finish()
        row.refresh_from_db();self.assertEqual(row.version,2)
        self.assertTrue(manager.confirmed(row,9901));self.assertEqual(len(self.graph.events),16)

    def test_staged_resource_query_uses_index_on_large_isolated_history(self):
        row=self.row();self.stage(row);row.refresh_from_db()
        from datetime import datetime
        pref=next(iter(row.manager_review['pending']['preferences'].values()));key='staff:'+pref['ownership']['staffUuid']
        history=[MeetingReservation(calendar_id=row.calendar_id,learner_id=row.learner_id,schedule_revision_id=row.schedule_revision_id,
            version=100+i,request_id=uuid4(),status='expired',created_at=NOW-timedelta(days=10),expires_at=NOW-timedelta(days=8),
            schedule_hash='synthetic',hold_state='cleaned') for i in range(10000)]
        MeetingReservation.objects.bulk_create(history,batch_size=500)
        with connection.cursor() as cursor:cursor.execute('ANALYZE curriculum.personal_calendar_meeting_reservations')
        with CaptureQueriesContext(connection) as queries:
            found=manager.staged_intervals({key},datetime.fromisoformat(pref['start']),datetime.fromisoformat(pref['end']),calendar_id=-1)
        self.assertEqual(len(queries),1);self.assertEqual(len(found[key]),1)
        with connection.cursor() as cursor:
            cursor.execute('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) '+queries[0]['sql']);plan=cursor.fetchone()[0]
        if isinstance(plan,str):plan=json.loads(plan)
        self.assertIn('Index',json.dumps(plan))
        print('PHASE16_STAGED_INDEX',json.dumps({'rows':10001,'queries':1,'returned':len(found[key]),'plan':plan}))

    def test_failed_retired_cleanup_cannot_stop_current_holds_expiring(self):
        row=self.row();self.stage(row);self.graph.fail['delete']=[{'status':403}]
        self.finish();row.refresh_from_db();self.assertEqual(row.version,2);self.assertEqual(row.hold_state,'attention_required')
        current={op['eventId'] for op in row.hold_operations if op['stage']=='verified' and not op.get('retired')}
        with patch('django.utils.timezone.now',return_value=row.expires_at):
            reservations.current('apprenticeship',self.learner.pk)
            self.finish()
        row.refresh_from_db();self.assertEqual(row.status,'expired')
        self.assertFalse(current & set(self.graph.events))

    def test_single_explicit_time_exception_preserves_other_review_holds(self):
        row=self.row();saved=reservations.frozen_preferences(row)
        first=next(key for key in saved if key.startswith('progress:'))
        proposal=self.proposal(row);proposal['recurring']={'progress':{'key':'4','time':'13:00','exceptions':{first:'14:00'}}}
        old=deepcopy(row.hold_operations);before=len(self.graph.calls)
        self.stage(row,proposal);self.finish();row.refresh_from_db()
        self.assertEqual(len([op for op in row.hold_operations if op.get('replacement')]),1)
        for op in old:
            if op['occurrenceId']!=saved[first]['occurrenceId']:self.assertIn(op['eventId'],self.graph.events)
        self.assertEqual(sum(len(batch) for batch in self.graph.calls[before:]),5)

    def test_noop_reschedule_is_idempotent_and_invalid_weekdays_do_not_fetch_graph(self):
        row=self.row();body=self.proposal(row);body['recurring']['progress']['time']='13:00'
        self.assertEqual(self.stage(row,body)['state'],'confirmed')
        with patch('personal_calendar.on_demand.fetch',side_effect=AssertionError('Unnecessary Graph request')):
            self.assertEqual(self.stage(row,body)['state'],'confirmed')
            invalid=self.proposal(row);invalid['recurring']['progress']['key']='1'
            with self.assertRaises(ValueError):self.stage(row,invalid)
