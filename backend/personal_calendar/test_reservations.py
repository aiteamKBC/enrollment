"""Reservation lifecycle on isolated PostgreSQL; no external calendars or documents."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta,datetime,timezone as utc
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4
from unittest import skipUnless
from unittest.mock import patch
import json
from django.conf import settings
from django.db import connection,connections,transaction
from django.test import TestCase,TransactionTestCase,RequestFactory,override_settings
from learner_api.models import TrainingPlanDocument,EnrolmentUser
from learner_api.training_plan_document import sign_training_plan
from .test_occurrences import fixture,NOW
from .models import LearningCalendar,LearningCalendarRevision,MeetingReservation,MonthlyCoachingMeeting,ProgressReview
from . import reservations as r,service,occurrences


class SyntheticResource(r.UnresolvedResources):
    def __init__(self,key='synthetic-resource'): self.key=key
    def resources(self,occurrence): return (self.key,)


class Setup:
    def setup_context(self,code='ME_L4',learner_id=8801):
        self.learner,self.academic=fixture(code,learner_id)
        self.learner.line_manager_contact_id=9901;self.learner.save(update_fields=['line_manager_contact_id'])
        self.clock=patch('personal_calendar.service.timezone.now',return_value=NOW).start();self.addCleanup(patch.stopall)
        patch('personal_calendar.academic.resolve',side_effect=lambda *a,**k:deepcopy(self.academic)).start()
        patch('personal_calendar.sessions.project',return_value=([],[],[],'synthetic')).start()

    def body(self):
        data=service.build('apprenticeship',self.learner.pk)
        project=self.academic['confirmedProgrammeId'] in ('PCP_L6','APM_L4')
        return {'revision':data['revision'],'contextKey':data['contextKey'],'requestId':str(uuid4()),
            'reservationId':(data.get('reservation') or {}).get('id'),
            'recurring':{'coaching':{'key':'last:4' if project else 'weekday:3:2027-02-25','time':'11:00','exceptions':{}},
                         'progress':{'key':'4' if project else '1','time':'13:00','exceptions':{}}}}

    def hold(self,body=None,resolver=None):
        result=r.reserve('apprenticeship',self.learner.pk,body or self.body(),'isolated',resolver=resolver or SyntheticResource('synthetic-learner:'+str(self.learner.pk)))
        return MeetingReservation.objects.get(pk=result['id'])

    def document(self):
        otjh={'activitiesOverview':{'modules':[],'reviews':[],'unassignedMeetings':[],'totals':{'totalHours':100}}}
        r.apply_document_schedule(otjh,'apprenticeship',self.learner.pk)
        with transaction.atomic():
            doc=TrainingPlanDocument.objects.create(learner_kind='apprenticeship',learner_id=self.learner.pk,otjh=otjh)
            r.bind_document(doc)
        return doc

    def sign(self,party, *,role=None,subject=None):
        role=role or {'apprentice':'learner','employer':'employer','provider':'admin'}[party]
        subject=subject or (self.learner.pk if party=='apprentice' else 9901)
        request=RequestFactory().post('/',json.dumps({'party':party,'signature':'data:image/png;base64,c3ludGhldGlj','name':'Synthetic signer','position':'Manager'}),content_type='application/json')
        request._dont_enforce_csrf_checks=True
        request.user=SimpleNamespace(is_authenticated=True,is_staff=True,pk=1)
        request.login_account=None if party=='provider' else SimpleNamespace(pk=uuid4(),is_active=True,role=role,subject_type=role,subject_id=subject)
        with patch('learner_api.training_plan_document.advance_learner',return_value=None),patch('enrolment_api.document_templates.service.archive_render'),patch('enrolment_api.document_templates.service.with_template',side_effect=lambda k,d,p:p):
            return sign_training_plan(request,pk=self.learner.pk)


@skipUnless(getattr(settings,'PERSONAL_CALENDAR_OCCURRENCE_STORAGE',False),'Isolated PostgreSQL required')
@override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True)
class ReservationTests(Setup,TestCase):
    databases={'default','enrolment'}
    def setUp(self): self.setup_context()

    def test_complete_schedule_one_lease_50_minutes_and_no_external_bookings(self):
        row=self.hold();self.assertEqual(row.expires_at-row.created_at,timedelta(hours=48))
        self.assertEqual(len(row.occurrence_ids),16);self.assertEqual(row.resource_bindings,{k:['synthetic-learner:'+str(self.learner.pk)] for k in row.occurrence_ids})
        for item in occurrences.rows(row.calendar):
            self.assertEqual(item.end_at-item.start_at,timedelta(minutes=50));self.assertFalse(item.calendar_owner or item.outlook_event_id or item.teams_url)

    def test_all_four_programmes_use_existing_recurrence_rules(self):
        for index,code in enumerate(('ME_L4','MM_L6','PCP_L6','APM_L4')):
            if index:self.learner,self.academic=fixture(code,8801+index)
            row=self.hold();self.assertEqual(row.version,1)
            for item in occurrences.rows(row.calendar):
                if code in ('PCP_L6','APM_L4'):self.assertIn(item.start_at.weekday(),(2,3,4))

    def test_repeat_save_and_reload_do_not_extend_or_duplicate(self):
        body=self.body();row=self.hold(body);created=row.created_at
        self.clock.return_value=NOW+timedelta(hours=2)
        self.assertEqual(self.hold(body).pk,row.pk)
        body['requestId']=str(uuid4());self.assertEqual(self.hold(body).pk,row.pk)
        for _ in range(3):r.current('apprenticeship',self.learner.pk);service.build('apprenticeship',self.learner.pk)
        row.refresh_from_db();self.assertEqual(row.created_at,created);self.assertEqual(MeetingReservation.objects.count(),1)

    def test_duplicate_request_id_cannot_be_reused_for_different_times(self):
        body=self.body();self.hold(body);body['recurring']['coaching']['time']='12:00'
        with self.assertRaisesRegex(r.ReservationError,'request ID'):self.hold(body)
        self.assertEqual(MeetingReservation.objects.count(),1)

    def test_disabled_endpoint_does_not_query_storage_or_start_reservations(self):
        from .views import meeting_reservation
        request=RequestFactory().get('/');request.user=SimpleNamespace(is_authenticated=True,is_staff=True,pk=1)
        request._dont_enforce_csrf_checks=True
        with override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=False),self.assertNumQueries(0):
            response=meeting_reservation(request,kind='apprenticeship',learner_id=self.learner.pk)
        self.assertFalse(json.loads(response.content)['enabled'])
        request.method='POST'
        with override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=False),self.assertNumQueries(0):
            self.assertEqual(meeting_reservation(request,kind='apprenticeship',learner_id=self.learner.pk).status_code,409)

    def test_partial_selection_and_teaching_failure_start_no_countdown(self):
        body=self.body();body['recurring'].pop('progress')
        with self.assertRaises(r.ReservationError):self.hold(body)
        self.assertFalse(MeetingReservation.objects.exists());self.assertFalse(LearningCalendar.objects.exists())
        with patch('personal_calendar.sessions.project',return_value=([],[],[{'code':'unknown'}],'missing')):
            with self.assertRaises(r.ReservationError):self.hold()

    def test_expiry_boundary_offline_rebooking_history_and_stable_occurrences(self):
        row=self.hold();ids=row.occurrence_ids;before=deepcopy(row.schedule_revision.preferences)
        self.clock.return_value=row.expires_at-timedelta(microseconds=1);self.assertEqual(r.effective(row),'temporarily_reserved')
        self.clock.return_value=row.expires_at;self.assertEqual(r.effective(row),'expired')
        current=r.current('apprenticeship',self.learner.pk);self.assertEqual(current.status,'expired')
        self.assertEqual(MonthlyCoachingMeeting.objects.count(),12)
        result=service.build('apprenticeship',self.learner.pk);self.assertTrue(result['reservation']['rebookingRequired']);self.assertFalse(result['preferences'])
        new=self.hold();self.assertEqual(new.supersedes_id,row.pk);self.assertEqual(new.version,2)
        self.assertEqual(set(new.occurrence_ids),set(ids));self.assertEqual(new.created_at,self.clock.return_value)
        row.refresh_from_db();self.assertEqual(row.schedule_revision.preferences,before);self.assertEqual(row.status,'expired')

    def test_failed_rebooking_is_atomic_and_keeps_expired_schedule(self):
        row=self.hold();self.clock.return_value=row.expires_at;before=deepcopy(occurrences.read(row.calendar))
        body=self.body();body['recurring']['progress']['time']='not-a-time'
        with self.assertRaises(ValueError):self.hold(body)
        self.assertEqual(occurrences.read(row.calendar),before);self.assertEqual(MeetingReservation.objects.count(),1)

    def test_learner_only_then_manager_confirms_with_provider_still_pending(self):
        row=self.hold();doc=self.document()
        self.assertEqual(self.sign('apprentice').status_code,200);row.refresh_from_db();self.assertEqual(row.status,'temporarily_reserved')
        self.assertEqual(self.sign('employer').status_code,200);row.refresh_from_db();doc.refresh_from_db()
        self.assertEqual(row.status,'confirmed_internally');self.assertFalse(doc.fully_signed);self.assertFalse(doc.provider_signature)
        self.clock.return_value=row.expires_at+timedelta(days=1);self.assertEqual(r.effective(row),'confirmed_internally')
        self.assertEqual(self.sign('provider').status_code,200);doc.refresh_from_db();self.assertTrue(doc.fully_signed)

    def test_manager_only_is_temporary_and_duplicate_callback_is_idempotent(self):
        row=self.hold();self.document();self.assertEqual(self.sign('employer').status_code,200)
        row.refresh_from_db();self.assertEqual(row.status,'temporarily_reserved')
        self.assertEqual(self.sign('apprentice').status_code,200);row.refresh_from_db();confirmed=row.confirmed_at
        self.assertEqual(self.sign('apprentice').status_code,200);row.refresh_from_db();self.assertEqual(row.confirmed_at,confirmed)

    def test_delayed_manual_document_creation_keeps_original_deadline(self):
        row=self.hold();created,expires=row.created_at,row.expires_at
        self.clock.return_value=created+timedelta(hours=47)
        document=self.document()
        self.assertEqual(self.sign('apprentice').status_code,200)
        row.refresh_from_db()
        self.assertEqual((row.created_at,row.expires_at),(created,expires))
        self.clock.return_value=expires
        self.assertEqual(self.sign('employer').status_code,409)
        document.refresh_from_db();self.assertFalse(document.employer_signature)
        self.assertEqual(r.effective(row),'expired')

    def test_expiry_before_any_document_never_renews_without_explicit_rebooking(self):
        row=self.hold();self.assertIsNone(row.training_plan_id)
        self.clock.return_value=row.expires_at+timedelta(hours=5)
        for _ in range(3):
            data=service.build('apprenticeship',self.learner.pk)
            self.assertTrue(data['reservation']['rebookingRequired'])
            self.assertFalse(data['preferences'])
        with self.assertRaisesRegex(r.ReservationError,'expired'):
            self.document()
        self.assertFalse(TrainingPlanDocument.objects.exists())
        row.refresh_from_db()
        self.assertEqual(row.status,'expired');self.assertEqual(MeetingReservation.objects.count(),1)
        next_row=self.hold()
        self.assertEqual(next_row.version,2);self.assertEqual(next_row.supersedes_id,row.pk)
        self.assertEqual(next_row.created_at,self.clock.return_value)
        self.assertEqual(next_row.expires_at-next_row.created_at,timedelta(hours=48))

    def test_boundary_late_signature_cannot_resurrect_and_preserves_source(self):
        row=self.hold();doc=self.document();self.sign('apprentice');self.clock.return_value=row.expires_at
        response=self.sign('employer');self.assertEqual(response.status_code,409);doc.refresh_from_db()
        self.assertFalse(doc.employer_signature);self.assertEqual(r.effective(row),'expired')

    def test_wrong_identity_cannot_supply_manager_verification(self):
        self.hold();doc=self.document();self.assertEqual(self.sign('employer',role='learner',subject=self.learner.pk).status_code,409)
        doc.refresh_from_db();self.assertFalse(doc.employer_signature)

    def test_rebooked_plan_reads_new_dates_and_old_signatures_remain(self):
        row=self.hold();old=self.document();self.sign('apprentice')
        self.clock.return_value=row.expires_at;body=self.body();body['recurring']['coaching']['time']='12:00';new=self.hold(body)
        old.refresh_from_db();self.assertTrue(old.apprentice_signature)
        schedule=r.document_schedule('apprenticeship',self.learner.pk)
        self.assertEqual(schedule['reservationId'],str(new.pk));self.assertTrue(all('12:00' in e['start'] for e in schedule['entries'] if e['type']=='coaching'))
        with transaction.atomic():
            with self.assertRaises(r.ReservationError):r.bind_document(old)
        self.assertEqual(self.sign('employer').status_code,409)
        old.status='superseded';old.save(update_fields=['status']);fresh=self.document()
        self.assertFalse(fresh.apprentice_signature or fresh.employer_signature)
        self.assertEqual(self.sign('apprentice').status_code,200);self.assertEqual(self.sign('employer').status_code,200)

    def test_existing_preferences_not_adopted_and_disabled_flag_never_queries_new_table(self):
        current=service.build('apprenticeship',self.learner.pk)
        body=self.body();service.save('apprenticeship',self.learner.pk,{'action':'save_recurring','recurring':body['recurring'],'revision':current['revision'],'contextKey':current['contextKey']},'old')
        self.assertFalse(MeetingReservation.objects.exists());self.assertIsNone(r.current('apprenticeship',self.learner.pk))
        with override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=False),self.assertNumQueries(0):
            self.assertIsNone(r.current('apprenticeship',self.learner.pk))

    def test_resource_overlaps_rejected_different_resources_allowed_and_expired_ignored(self):
        first=self.hold(resolver=SyntheticResource('A'))
        self.learner,self.academic=fixture('MM_L6',8902)
        with self.assertRaisesRegex(r.ReservationError,'overlapping'):self.hold(resolver=SyntheticResource('A'))
        self.assertFalse(LearningCalendar.objects.filter(learner_id=8902).exists())
        self.hold(resolver=SyntheticResource('B'))
        self.clock.return_value=first.expires_at
        self.learner,self.academic=fixture('MM_L6',8903)
        self.hold(resolver=SyntheticResource('A'))

    def test_exact_48_hours_across_uk_daylight_saving(self):
        from .policy import UK
        self.clock.return_value=datetime(2027,3,27,10,tzinfo=UK)
        body=self.body();body['recurring']['coaching']['key']='weekday:1:2027-03-30'
        row=self.hold(body)
        self.assertEqual((row.expires_at.astimezone(utc.utc)-row.created_at.astimezone(utc.utc)).total_seconds(),172800)
        self.assertEqual(row.created_at.astimezone(UK).hour,10);self.assertEqual(row.expires_at.astimezone(UK).hour,11)

    def test_existing_confirmed_resource_interval_blocks_both_types(self):
        class Confirmed(SyntheticResource):
            def confirmed_intervals(self,keys,window_start,window_end):
                return [(set(keys),datetime(2027,3,2,13,40,tzinfo=utc.utc),datetime(2027,3,2,14,30,tzinfo=utc.utc))]
        with self.assertRaisesRegex(r.ReservationError,'overlapping'):self.hold(resolver=Confirmed())
        self.assertFalse(MeetingReservation.objects.exists());self.assertFalse(LearningCalendar.objects.exists())

    def test_expiry_command_preserves_meetings_and_rollback_guard_preserves_history(self):
        from django.core.management import call_command
        from importlib import import_module
        from django.db.migrations.executor import MigrationExecutor
        from io import StringIO
        row=self.hold();self.clock.return_value=row.expires_at
        call_command('expire_meeting_reservations',stdout=StringIO());row.refresh_from_db();self.assertEqual(row.status,'expired')
        self.assertEqual(len(occurrences.rows(row.calendar)),16)
        migration=import_module('personal_calendar.migrations.0005_meeting_reservations')
        state=MigrationExecutor(connection).loader.project_state([('personal_calendar','0005_meeting_reservations')])
        with self.assertRaisesRegex(RuntimeError,'saved records'),connection.schema_editor() as editor:
            migration.Migration.operations[0].database_backwards('personal_calendar',editor,state,state)

    def test_backend_progression_guard_allows_support_logout_and_admin(self):
        row=self.hold();self.clock.return_value=row.expires_at
        req=RequestFactory().post('/');req.login_account=SimpleNamespace(role='learner',subject_id=self.learner.pk)
        self.assertEqual(r.progression_error(req,'complete_wizard_step').status_code,409)
        self.assertIsNone(r.progression_error(req,'logout'));self.assertIsNone(r.progression_error(req,'support'))
        req.login_account.role='admin';self.assertIsNone(r.progression_error(req,'complete_wizard_step'))

    def test_confirmed_internal_reservation_protects_slots_after_original_deadline(self):
        row=self.hold(resolver=SyntheticResource('same'));self.document();self.sign('apprentice');self.sign('employer')
        self.clock.return_value=row.expires_at+timedelta(hours=1)
        self.learner,self.academic=fixture('MM_L6',91002)
        with self.assertRaisesRegex(r.ReservationError,'overlapping'):self.hold(resolver=SyntheticResource('same'))

    def test_learner_staff_assignments_and_original_meeting_uuids_survive_migration(self):
        from programme_suitability.catalog_models import CatalogGroup,CatalogDelivery
        from django.db.migrations.executor import MigrationExecutor
        before=EnrolmentUser.all_learners.values().get(pk=self.learner.pk)
        groups=list(CatalogGroup.objects.values());deliveries=list(CatalogDelivery.objects.values())
        with override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=False):
            body=self.body();service.save('apprenticeship',self.learner.pk,{'action':'save_recurring','recurring':body['recurring'],'revision':body['revision'],'contextKey':body['contextKey']},'legacy')
        calendar=LearningCalendar.objects.get(learner_id=self.learner.pk)
        values=deepcopy(occurrences.read(calendar))
        executor=MigrationExecutor(connection);executor.migrate([('personal_calendar',occurrences.SCHEMA_MIGRATION)])
        executor=MigrationExecutor(connection);plan=executor.migration_plan([('personal_calendar','0005_meeting_reservations')])
        self.assertEqual([(m.name,back) for m,back in plan],[('0005_meeting_reservations',False)])
        executor.migrate([('personal_calendar','0005_meeting_reservations')])
        self.assertEqual(occurrences.read(calendar),values);self.assertEqual(MeetingReservation.objects.count(),0)
        executor=MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes('personal_calendar'))
        self.hold()
        self.assertEqual(EnrolmentUser.all_learners.values().get(pk=self.learner.pk),before)
        self.assertEqual(list(CatalogGroup.objects.values()),groups);self.assertEqual(list(CatalogDelivery.objects.values()),deliveries)


@skipUnless(getattr(settings,'PERSONAL_CALENDAR_OCCURRENCE_STORAGE',False),'Isolated PostgreSQL required')
@override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True)
class ReservationConcurrencyTests(Setup,TransactionTestCase):
    databases={'default','enrolment'}

    def _fixture_teardown(self):
        # Flush the isolated test DB across schema FKs without changing search_path.
        from django.core.management import call_command
        config=connection.settings_dict
        assert config['HOST']=='127.0.0.1' and str(config['PORT'])=='55439' and config['NAME'].startswith('occurrence_suite_')
        call_command('flush',verbosity=0,interactive=False,database='default',reset_sequences=False,allow_cascade=True,inhibit_post_migrate=True)

    def test_simultaneous_overlapping_schedules_only_one_commits(self):
        academics={}
        for learner_id in (97001,97002):_,academics[learner_id]=fixture('ME_L4',learner_id)
        resolve=lambda kind,learner_id,**kwargs:deepcopy(academics[learner_id])
        with patch('personal_calendar.academic.resolve',side_effect=resolve),patch('personal_calendar.sessions.project',return_value=([],[],[],'synthetic')),patch('personal_calendar.service.timezone.now',return_value=NOW):
            bodies={}
            for learner_id in academics:
                data=service.build('apprenticeship',learner_id)
                bodies[learner_id]={'requestId':str(uuid4()),'revision':data['revision'],'contextKey':data['contextKey'],
                    'recurring':{'coaching':{'key':'weekday:3:2027-02-25','time':'11:00'},'progress':{'key':'1','time':'13:00'}}}
            barrier=Barrier(2)
            def attempt(learner_id):
                connections.close_all();barrier.wait(timeout=15)
                try:r.reserve('apprenticeship',learner_id,bodies[learner_id],'concurrency',resolver=SyntheticResource('shared'));return 'reserved'
                except r.ReservationError:return 'conflict'
                finally:connections.close_all()
            with ThreadPoolExecutor(max_workers=2) as executor:
                outcomes=list(executor.map(attempt,academics))
            self.assertCountEqual(outcomes,['reserved','conflict'])
            self.assertEqual(MeetingReservation.objects.count(),1);self.assertEqual(LearningCalendar.objects.count(),1)

    def test_concurrent_expiry_and_last_signature_cannot_resurrect_at_boundary(self):
        self.setup_context(learner_id=98001)
        row=self.hold();doc=self.document();self.assertEqual(self.sign('apprentice').status_code,200)
        self.clock.return_value=row.expires_at;barrier=Barrier(2)
        def expire():
            connections.close_all();barrier.wait(timeout=15)
            try:return r.current('apprenticeship',self.learner.pk).status
            finally:connections.close_all()
        def sign():
            connections.close_all();barrier.wait(timeout=15)
            try:return self.sign('employer').status_code
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as executor:
            expiring=executor.submit(expire);signing=executor.submit(sign)
            self.assertEqual(expiring.result(timeout=30),'expired');self.assertEqual(signing.result(timeout=30),409)
        row.refresh_from_db();doc.refresh_from_db()
        self.assertEqual(row.status,'expired');self.assertFalse(doc.employer_signature)
