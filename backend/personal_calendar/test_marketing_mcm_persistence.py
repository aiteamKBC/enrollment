"""Actual occurrence/FK/lease validation, isolated PostgreSQL and mocked Graph."""
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4
from unittest import skipUnless

from django.conf import settings
from django.test import TransactionTestCase, override_settings
from . import test_ownership as fixtures, test_on_demand as demand_fixtures
from . import service, on_demand, occurrences, reservations
from .models import LearningCalendar, MeetingReservation
from .graph_availability import Client, Provider
from .test_graph_availability import config
from .test_integrated_acceptance import SevenDayTransport


@skipUnless(getattr(settings,'PERSONAL_CALENDAR_OCCURRENCE_STORAGE',False),'Isolated PostgreSQL required')
class MarketingPersistenceTests(TransactionTestCase):
    databases={'default','enrolment'}
    setUp=fixtures.OwnershipTests.setUp
    person=fixtures.OwnershipTests.person
    context=fixtures.OwnershipTests.context
    build=fixtures.OwnershipTests.build
    _fixture_teardown=demand_fixtures.OnDemandTests._fixture_teardown

    def prepare(self, code='MM_L6'):
        self.academic['confirmedProgrammeId']=code
        self.academic['learnerGroup']=''
        current=self.build()
        self.spec={'coaching':{'key':'weekday:3:2027-02-25','time':'11:00'},'progress':{'key':'1','time':'13:00'}}
        available=on_demand.fetch(current,'apprenticeship',self.learner.pk,'synthetic',provider=self.provider())
        return current,on_demand.restore(available['token'],current,'apprenticeship',self.learner.pk,'synthetic'),available['token']

    def provider(self):return Provider(Client(config(),SevenDayTransport()))

    def test_date_time_exceptions_persist_with_stable_uuids_and_no_other_appointment_changes(self):
        for index,code in enumerate(('ME_L4','MM_L6')):
            if index:self.context(code,5002)
            current,available,token=self.prepare(code)
            service.save('apprenticeship',self.learner.pk,{'action':'save_recurring','revision':current['revision'],'contextKey':current['contextKey'],'recurring':self.spec},'synthetic',availability_token=token,availability_actor='synthetic')
            calendar=LearningCalendar.objects.get(learner_id=self.learner.pk)
            old={row.requirement_id:(row.pk,row.start_at,row.end_at) for row in occurrences.rows(calendar)}
            current,available,token=self.prepare(code)
            selections={key:{field:value[field] for field in ('date','time')} for key,value in current['preferences'].items()}
            selections['coaching:2027-02']={'date':'2027-02-22','time':'14:00'}
            self.spec['coaching']['exceptions']={'coaching:2027-02':selections['coaching:2027-02']}
            preview=service.preview(current,self.spec,available=available,selections=selections)
            self.assertTrue(preview['complete'])
            service.save('apprenticeship',self.learner.pk,{'action':'save_recurring','revision':current['revision'],'contextKey':current['contextKey'],'recurring':self.spec,'preferences':selections},'synthetic',availability_token=token,availability_actor='synthetic')
            for row in occurrences.rows(calendar):
                self.assertEqual(row.pk,old[row.requirement_id][0])
                self.assertEqual(row.end_at-row.start_at,timedelta(minutes=50))
                self.assertEqual(row.metadata['ownership']['staffUuid'],str(self.coach.uuid))
                if row.requirement_id!='coaching:2027-02':self.assertEqual((row.start_at,row.end_at),old[row.requirement_id][1:])
                else:self.assertEqual(row.actual_date.isoformat(),'2027-02-22')
            restored=self.build()
            calendar.refresh_from_db()
            self.assertIsNone(calendar.monthly_day)
            self.assertEqual(restored['recurringPreferences']['coaching']['key'],self.spec['coaching']['key'])
            self.assertEqual(restored['recurringPreferences']['coaching']['exceptions'],self.spec['coaching']['exceptions'])

    @override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True)
    def test_complete_atomic_reservation_and_changed_request_cannot_restart_active_hold(self):
        current,available,_=self.prepare()
        self.spec['coaching']['exceptions']={'coaching:2027-02':{'date':'2027-02-22','time':'14:00'}}
        plan=service.preview(current,self.spec,available=available)
        choices={key:{field:value[field] for field in ('date','time')} for key,value in plan['preferences'].items()}
        body={'requestId':str(uuid4()),'revision':current['revision'],'contextKey':current['contextKey'],'recurring':self.spec,'preferences':choices}
        value=reservations.reserve('apprenticeship',self.learner.pk,body,'synthetic',provider=self.provider())
        lease=MeetingReservation.objects.get(pk=value['id']);deadline=lease.expires_at
        self.assertEqual(deadline-lease.created_at,timedelta(hours=48))
        ids=[row.pk for row in occurrences.rows(lease.calendar)]
        self.assertEqual(reservations.reserve('apprenticeship',self.learner.pk,body,'synthetic',provider=self.provider())['id'],value['id'])
        changed=deepcopy(body);changed['requestId']=str(uuid4());changed['preferences']['coaching:2027-02']['time']='15:00'
        with self.assertRaisesRegex(ValueError,'already active'):
            reservations.reserve('apprenticeship',self.learner.pk,changed,'synthetic',provider=self.provider())
        with self.assertRaisesRegex(ValueError,'reservation workflow'):
            service.save('apprenticeship',self.learner.pk,{'action':'save_recurring','revision':0,'contextKey':current['contextKey'],'recurring':self.spec},'synthetic')
        lease.refresh_from_db();self.assertEqual(lease.expires_at,deadline)
        self.assertEqual([row.pk for row in occurrences.rows(lease.calendar)],ids)
        self.assertEqual(MeetingReservation.objects.count(),1)

    @override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True)
    def test_invalid_one_month_choice_rolls_back_complete_reservation(self):
        current,_,_=self.prepare()
        self.spec['coaching']['exceptions']={'coaching:2027-02':{'date':'2027-02-19','time':'11:00'}}
        with self.assertRaisesRegex(ValueError,'complete eligible'):
            reservations.reserve('apprenticeship',self.learner.pk,{'requestId':str(uuid4()),'revision':current['revision'],'contextKey':current['contextKey'],'recurring':self.spec},'synthetic',provider=self.provider())
        self.assertFalse(MeetingReservation.objects.exists())
        self.assertFalse(LearningCalendar.objects.exists())


from . import test_invitations as integrated_fixtures


class MarketingSignedWorkflowTests(integrated_fixtures.IntegratedTeamsTests):
    def body(self):
        value=super().body()
        if self.academic['confirmedProgrammeId'] not in ('ME_L4','MM_L6'):
            raise AssertionError('This fixture must exercise a Marketing programme.')
        value['recurring']['coaching']['key']='weekday:3:2027-02-25'
        value['recurring']['coaching']['exceptions']={'coaching:2027-02':{'date':'2027-02-22','time':'14:00'}}
        return value
