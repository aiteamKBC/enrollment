"""Routed isolated PG: no partial writes, fresh confirmation and request reuse."""
from copy import deepcopy
from datetime import datetime, timedelta
import inspect
import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.db import connections, DatabaseError, transaction
from django.test import TransactionTestCase, RequestFactory, override_settings
from django.test.utils import CaptureQueriesContext

from . import test_ownership as fixtures, test_on_demand as demand
from . import service, views, on_demand
from . import ownership, reservations
from .models import LearningCalendar, MeetingReservation
from .graph_availability import Client, Provider, instant
from .test_graph_availability import Transport, config
from .test_occurrences import NOW
from .policy import UK


class BusyTransport(Transport):
    def __call__(self,url,**kwargs):
        response=super().__call__(url,**kwargs)
        if not url.endswith('/token'):
            busy=datetime(2027,2,25,11,tzinfo=UK)
            if instant(kwargs['json']['startTime'])<=busy<instant(kwargs['json']['endTime']):
                for row in response.json()['value']:
                    row['scheduleItems'].append({'status':'busy','start':{'dateTime':busy.isoformat(),'timeZone':'UTC'},
                        'end':{'dateTime':(busy+timedelta(minutes=50)).isoformat(),'timeZone':'UTC'}})
        return response


@override_settings(DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter'],
                   PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True,PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED=False)
class ReservePerformanceTests(TransactionTestCase):
    databases={'default','enrolment'}
    person=fixtures.OwnershipTests.person
    context=fixtures.OwnershipTests.context
    build=fixtures.OwnershipTests.build
    _fixture_teardown=demand.OnDemandTests._fixture_teardown

    def setUp(self):
        with override_settings(DATABASE_ROUTERS=[]):fixtures.OwnershipTests.setUp(self)

    def body(self,code='MM_L6'):
        self.academic['confirmedProgrammeId']=code
        current=self.build()
        return {'requestId':str(uuid4()),'revision':current['revision'],'contextKey':current['contextKey'],
                'recurring':{'coaching':{'key':'last:3' if code in ('APM_L4','PCP_L6') else 'weekday:3:2027-02-25','time':'11:00'},
                             'progress':{'key':'week:1:2','time':'13:00'}}}

    def request(self,body,transport):
        request=RequestFactory().post('/meeting-reservation/',json.dumps(body),content_type='application/json')
        request.login_account=SimpleNamespace(pk=999)
        with patch('personal_calendar.on_demand.Provider',side_effect=lambda:Provider(Client(config(),transport))):
            return inspect.unwrap(views.meeting_reservation)(request,'apprenticeship',self.learner.pk)

    def test_all_programmes_partial_fresh_calculation_returns_cards_without_writes(self):
        for index,code in enumerate(('ME_L4','MM_L6','APM_L4','PCP_L6')):
            if index:
                with override_settings(DATABASE_ROUTERS=[]):self.context(code,5010+index)
            body=self.body(code)
            with CaptureQueriesContext(connections['default']) as q0,CaptureQueriesContext(connections['enrolment']) as q1:
                response=self.request(body,BusyTransport())
            self.assertEqual(response.status_code,409)
            payload=json.loads(response.content)
            self.assertEqual(payload['code'],'schedule_needs_changes')
            self.assertFalse(payload['preview']['complete'])
            self.assertIn('coaching:2027-02',{i['id'] for i in payload['preview']['issues']})
            self.assertTrue(payload['availability']['appointmentOptions'])
            self.assertTrue(payload['preview']['preferences'])
            self.assertFalse(MeetingReservation.objects.exists());self.assertFalse(LearningCalendar.objects.exists())
            self.assertFalse(any(q['sql'].lstrip().upper().startswith(('INSERT','UPDATE','DELETE')) for q in [*q0,*q1]))

    def test_confirmation_ignores_earlier_free_snapshot_and_reuses_only_verified_response_input(self):
        body=self.body()
        before=self.build();free=Provider(Client(config(),Transport()))
        snapshot=on_demand.fetch(before,'apprenticeship',self.learner.pk,'selection',provider=free)
        plan=service.preview(before,body['recurring'],available=on_demand.restore(snapshot['token'],before,'apprenticeship',self.learner.pk,'selection'))
        self.assertTrue(plan['complete']);self.assertFalse(MeetingReservation.objects.exists())
        response=self.request(body,BusyTransport())
        self.assertEqual(response.status_code,409);self.assertFalse(MeetingReservation.objects.exists())
        # A successful confirmation starts its own deadline after review, with
        # a fresh transport, while all locked/post-write verification remains.
        body['recurring']['coaching']['exceptions']={'coaching:2027-02':{'time':'14:00'}}
        confirm_at=NOW+timedelta(seconds=20)
        with patch('personal_calendar.service.timezone.now',return_value=confirm_at), \
             patch('personal_calendar.academic.resolve',side_effect=lambda *a,**k:deepcopy(self.academic)) as resolving:
            response=self.request(body,BusyTransport())
        self.assertEqual(response.status_code,200,response.content[:200])
        self.assertEqual(resolving.call_count,3)  # preflight, locked build, post-write academic check
        payload=json.loads(response.content);row=MeetingReservation.objects.get()
        self.assertEqual(row.created_at,confirm_at);self.assertEqual(row.expires_at-row.created_at,timedelta(hours=48))
        self.assertEqual(payload['calendar']['reservation']['id'],str(row.pk))
        self.assertTrue(payload['calendar']['preferencesComplete'])
        self.assertEqual(payload['calendar']['recurringPreferences']['coaching']['exceptions']['coaching:2027-02'],{'time':'14:00'})

    def test_committed_reservation_is_not_reported_failed_when_response_build_fails(self):
        body=self.body();body['recurring']['coaching']['exceptions']={'coaching:2027-02':{'time':'14:00'}}
        with patch('personal_calendar.views.build',side_effect=DatabaseError('synthetic response failure')):
            response=self.request(body,BusyTransport())
        self.assertEqual(response.status_code,202)
        payload=json.loads(response.content);row=MeetingReservation.objects.get()
        self.assertEqual(payload['reservation']['id'],str(row.pk))
        self.assertEqual(payload['reservation']['requestId'],body['requestId'])
        self.assertIsNone(payload['calendar']);self.assertEqual(payload['code'],'reservation_saved_calendar_unavailable')
        before=(row.created_at,row.expires_at,row.occurrence_ids)
        # Status verification itself cannot expire/extend/mutate the lease.
        with transaction.atomic(),CaptureQueriesContext(connections['default']) as queries:
            with connections['default'].cursor() as cursor:cursor.execute('SET TRANSACTION READ ONLY')
            observed=reservations.observe('apprenticeship',self.learner.pk)
            self.assertEqual(reservations.summary(observed)['id'],str(row.pk))
            self.assertIsNone(reservations.observe('apprenticeship',999999))
        self.assertFalse(any('FOR UPDATE' in q['sql'].upper() for q in queries))
        row.refresh_from_db();self.assertEqual((row.created_at,row.expires_at,row.occurrence_ids),before)
        self.assertEqual(MeetingReservation.objects.count(),1)

    def test_response_reuses_freshly_verified_ownership_without_removing_locked_checks(self):
        body=self.body();body['recurring']['coaching']['exceptions']={'coaching:2027-02':{'time':'14:00'}}
        with patch('personal_calendar.ownership.load',wraps=ownership.load) as reads:
            response=self.request(body,BusyTransport())
        self.assertEqual(response.status_code,200)
        self.assertEqual(reads.call_count,3) # preflight, locked build, post-write verification
        row=MeetingReservation.objects.get();deadline=row.expires_at
        with patch('personal_calendar.reservations.timezone.now',return_value=deadline+timedelta(seconds=1)):
            self.assertEqual(reservations.summary(reservations.observe('apprenticeship',self.learner.pk))['status'],'expired')
        row.refresh_from_db();self.assertEqual(row.status,'temporarily_reserved');self.assertEqual(row.expires_at,deadline)
