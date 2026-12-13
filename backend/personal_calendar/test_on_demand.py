from copy import deepcopy
from datetime import datetime, timedelta
import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
import time
from pathlib import Path

from django.db import connection, transaction
from django.conf import settings
from django.test import RequestFactory, override_settings, TransactionTestCase
from unittest import skipUnless
from django.test.utils import CaptureQueriesContext

from . import test_ownership as fixtures
from . import graph_availability as graph, on_demand, service, reservations
from .test_graph_availability import config, Transport
from .test_occurrences import NOW
from .models import MeetingReservation, LearningCalendar
from .views import meeting_availability


@skipUnless(getattr(settings,'PERSONAL_CALENDAR_OCCURRENCE_STORAGE',False),'Isolated PostgreSQL required')
class OnDemandTests(TransactionTestCase):
    databases={'default','enrolment'}
    setUp=fixtures.OwnershipTests.setUp
    person=fixtures.OwnershipTests.person
    context=fixtures.OwnershipTests.context
    build=fixtures.OwnershipTests.build
    save=fixtures.OwnershipTests.save
    owner=fixtures.OwnershipTests.owner

    def _fixture_teardown(self):
        # Dedicated disposable runner only; unmanaged cross-schema fixtures are
        # not included by Django's default public-schema flush.
        from .test_reservations import ReservationConcurrencyTests
        ReservationConcurrencyTests._fixture_teardown(self)
        from learner_api.models import StaffUser, EnrolmentUser, LearnerProfile
        from login.models import LoginAccount
        tables=','.join(connection.ops.quote_name(m._meta.db_table) for m in (StaffUser,EnrolmentUser,LearnerProfile,LoginAccount))
        with connection.cursor() as cursor:cursor.execute('TRUNCATE '+tables+' CASCADE')
    def provider(self):
        return graph.Provider(graph.Client(config(), Transport()))

    def test_all_programmes_complete_owner_horizon_without_graph_on_base_read(self):
        for i,code in enumerate(('ME_L4','MM_L6','APM_L4','PCP_L6')):
            if i:self.context(code,5010+i)
            else:self.academic['confirmedProgrammeId']=code
            with patch('personal_calendar.graph_availability.requests.post',side_effect=AssertionError('No Graph on base GET')):
                current=self.build()
            provider=self.provider();data=on_demand.fetch(current,'apprenticeship',self.learner.pk,'session',provider=provider)
            self.assertEqual(data['status'],'ready')
            self.assertTrue(data['recurringOptions']['coaching'])
            self.assertEqual(data['managerAvailability'],'not_checked')
            self.assertTrue(provider.observations)
            self.assertLess(provider.client.metrics['scheduleRequests'],24)
            allowed=on_demand.restore(data['token'],current,'apprenticeship',self.learner.pk,'session')
            for item in current['requirements']:
                self.assertTrue(any(allowed[item['id']].values()))
            self.assertFalse(LearningCalendar.objects.exists())

    def test_signed_results_expire_and_cannot_cross_learner_session_or_assignment_context(self):
        current=self.build();value=on_demand.fetch(current,'apprenticeship',self.learner.pk,'A',provider=self.provider())
        for identity,actor,changed in ((999,'A',current),(self.learner.pk,'B',current),
                                      (self.learner.pk,'A',{**current,'contextKey':'changed'})):
            with self.assertRaisesRegex(ValueError,'expired'):
                on_demand.restore(value['token'],changed,'apprenticeship',identity,actor)
        with patch('django.utils.timezone.now',return_value=NOW+timedelta(seconds=61)):
            with self.assertRaises(ValueError):on_demand.restore(value['token'],current,'apprenticeship',self.learner.pk,'A')
        with self.assertRaises(ValueError):on_demand.restore(value['token']+'tampered',current,'apprenticeship',self.learner.pk,'A')

    def test_assignment_change_makes_no_graph_request_and_next_fetch_uses_only_new_tutor(self):
        from programme_suitability import staff_assignments
        from programme_suitability.catalog_models import CatalogDelivery
        current=self.build()
        previous=on_demand.fetch(current,'apprenticeship',self.learner.pk,'A',provider=self.provider())
        with patch('personal_calendar.graph_availability.requests.post',side_effect=AssertionError('Assignment must not call Graph')):
            staff_assignments.assign(CatalogDelivery.objects.filter(pk=self.deliveries[0].pk),str(self.second.uuid),0,'admin')
        updated=self.build()
        with self.assertRaises(ValueError):on_demand.restore(previous['token'],updated,'apprenticeship',self.learner.pk,'A')
        transport=Transport();provider=graph.Provider(graph.Client(config(),transport))
        on_demand.fetch(updated,'apprenticeship',self.learner.pk,'A',provider=provider)
        self.assertEqual(set(provider.observations),{self.second.email})

    def test_incomplete_teaching_schedule_never_yields_bookable_slots(self):
        current=self.build();current['sessionCoverageComplete']=False
        data=on_demand.fetch(current,'apprenticeship',self.learner.pk,'A',provider=self.provider())
        self.assertEqual(data['status'],'attention_required')
        restored=on_demand.restore(data['token'],current,'apprenticeship',self.learner.pk,'A')
        self.assertFalse(any(slots for dates in restored.values() for slots in dates.values()))

    @override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True)
    def test_students_b_c_cannot_select_a_b_slots_but_other_staff_and_expiry_are_independent(self):
        def hold(hour):
            current=self.build()
            return reservations.reserve('apprenticeship',self.learner.pk,{'requestId':str(uuid4()),'revision':current['revision'],
                'contextKey':current['contextKey'],'recurring':{'coaching':{'key':'last:4','time':hour},'progress':{'key':'4','time':'15:00'}}},'test',provider=self.provider())
        a=hold('11:00');a_id=self.learner.pk
        self.context('APM_L4',5022)
        current=self.build();prefetch=on_demand.fetch(current,'apprenticeship',self.learner.pk,'B',provider=self.provider())
        allowed=on_demand.restore(prefetch['token'],current,'apprenticeship',self.learner.pk,'B')
        day='2027-02-26'
        self.assertNotIn('11:00',[s['time'] for s in allowed['coaching:2027-02'][day]])
        # B uses a distinct valid time. A matching PR slot must also move.
        current=self.build()
        b=reservations.reserve('apprenticeship',self.learner.pk,{'requestId':str(uuid4()),'revision':current['revision'],'contextKey':current['contextKey'],
            'recurring':{'coaching':{'key':'last:4','time':'12:00'},'progress':{'key':'4','time':'14:00'}}},'test',provider=self.provider())
        self.context('PCP_L6',5023);current=self.build()
        c=on_demand.fetch(current,'apprenticeship',self.learner.pk,'C',provider=self.provider())
        allowed=on_demand.restore(c['token'],current,'apprenticeship',self.learner.pk,'C')
        self.assertFalse({'11:00','12:00'} & {s['time'] for s in allowed['coaching:2027-02'][day]})
        # Latest reservations are checked even with the old signed Graph result.
        MeetingReservation.objects.filter(pk=a['id']).update(created_at=NOW-timedelta(hours=49),expires_at=NOW-timedelta(hours=1))
        allowed=on_demand.restore(c['token'],current,'apprenticeship',self.learner.pk,'C')
        self.assertIn('11:00',[s['time'] for s in allowed['coaching:2027-02'][day]])
        self.assertNotIn('12:00',[s['time'] for s in allowed['coaching:2027-02'][day]])
        key='staff:'+str(self.coach.uuid)
        self.assertEqual(on_demand.internal_intervals({key},NOW,NOW+timedelta(days=400))[key],[])
        self.assertNotEqual(a_id,self.learner.pk);self.assertNotEqual(a['id'],b['id'])

    def test_internal_conflict_sql_is_bounded_two_tables_and_reads_only_intervals(self):
        self.save();rows=fixtures.occurrences.rows(LearningCalendar.objects.get())
        row=rows[0];row.status='confirmed';row.save(update_fields=['status'])
        key='staff:'+row.metadata['ownership']['staffUuid']
        with CaptureQueriesContext(connection) as captured:
            values=on_demand.internal_intervals({key},NOW,NOW+timedelta(days=400),calendar_id=-1)
        self.assertEqual(len(captured),2);self.assertEqual(len(values[key]),1)
        for query in captured:
            sql=query['sql'];self.assertIn('m.start_at<',sql)
            self.assertIn('jsonb_path_query_array',sql);self.assertIn('expires_at>',sql)
            self.assertNotIn('requirement_snapshot',sql);self.assertNotIn('learningcalendarrevision',sql)

    def test_no_unresolved_or_protected_owner_becomes_verified_free(self):
        current=self.build();current['ownershipIssues']=[{'requirementId':current['requirements'][0]['id'],'protected':True}]
        value=on_demand.fetch(current,'apprenticeship',self.learner.pk,'A',provider=self.provider())
        self.assertEqual(value['status'],'attention_required')
        allowed=on_demand.restore(value['token'],current,'apprenticeship',self.learner.pk,'A')
        self.assertFalse(any(allowed[current['requirements'][0]['id']].values()))

    def test_fresh_revalidation_refuses_open_transaction_and_other_learner_access_denied(self):
        with transaction.atomic(), self.assertRaisesRegex(RuntimeError,'outside database'):
            on_demand.fetch(self.build(),'apprenticeship',self.learner.pk,'A',provider=self.provider())
        request=RequestFactory().get('/')
        request.user=SimpleNamespace(is_authenticated=False)
        request.login_account=SimpleNamespace(pk=1,is_active=True,role='learner',subject_type='learner',subject_id=999)
        with patch('enrolment_api.auth.auth_required',return_value=True),patch('personal_calendar.views.build') as build:
            result=meeting_availability(request,kind='apprenticeship',learner_id=self.learner.pk)
            self.assertEqual(result.status_code,404);build.assert_not_called()

    def test_measured_short_and_long_horizons_for_all_four_programmes(self):
        results=[]
        for index,(code,months) in enumerate((code,months) for code in ('ME_L4','MM_L6','APM_L4','PCP_L6') for months in (3,24)):
            self.context(code,5100+index)
            self.academic['period']['end']='2027-04-30' if months==3 else '2029-01-31'
            self.academic['deliveries'][-1]['end']=self.academic['period']['end']
            start=time.perf_counter()
            with CaptureQueriesContext(connection) as baseline:
                current=self.build()
            usable=time.perf_counter()-start
            transport=Transport(delay=.01);provider=graph.Provider(graph.Client(config(),transport))
            returned=[]
            def inspect(execute,sql,params,many,context):
                result=execute(sql,params,many,context)
                returned.append(max(0,context['cursor'].rowcount));return result
            start=time.perf_counter()
            with connection.execute_wrapper(inspect),CaptureQueriesContext(connection) as reads:
                result=on_demand.fetch(current,'apprenticeship',self.learner.pk,'synthetic',provider=provider)
            results.append({'programme':code,'months':months,'baselineMs':round(usable*1000),
                'availabilityMs':round((time.perf_counter()-start)*1000),'baselineQueries':len(baseline),
                'additionalNeonQueries':len(reads),'additionalRowsReturned':sum(returned),
                'payloadBytes':len(json.dumps(result).encode()),'metrics':provider.client.metrics,
                'mailboxes':len(provider.observations),'requirements':len(current['requirements'])})
            self.assertLessEqual(len(reads),2)
        root=Path(settings.BASE_DIR).parent/'private/graph-on-demand'
        root.mkdir(exist_ok=True)
        (root/'synthetic-performance.json').write_text(json.dumps({'realGraph':False,'transportDelayMs':10,'scenarios':results},indent=2))
