"""Isolated routed PostgreSQL: occurrence reconciliation and active hold protection."""
from copy import deepcopy
from datetime import date, timedelta
from uuid import uuid4
from unittest.mock import patch

from django.test import TransactionTestCase, override_settings
from programme_suitability.catalog_models import CatalogDelivery
from . import test_ownership as fixtures, test_on_demand as demand
from . import service, occurrences, reservations, on_demand
from .models import LearningCalendar, MeetingReservation
from .graph_availability import Client, Provider
from .test_graph_availability import config
from .test_integrated_acceptance import SevenDayTransport
from .test_occurrences import NOW


@override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True,PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED=False,
                   DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter'])
class DynamicPeriodPersistenceTests(TransactionTestCase):
    databases={'default','enrolment'}
    def setUp(self):
        # Seed the unmanaged cross-schema fixtures on their physical test DB.
        # Application requests below retain the real EnrolmentRouter.
        with override_settings(DATABASE_ROUTERS=[]):
            fixtures.OwnershipTests.setUp(self)
    person=fixtures.OwnershipTests.person
    context=fixtures.OwnershipTests.context
    build=fixtures.OwnershipTests.build
    _fixture_teardown=demand.OnDemandTests._fixture_teardown

    def provider(self):return Provider(Client(config(),SevenDayTransport()))

    def complete(self,code='MM_L6',clock='11:00'):
        self.academic['confirmedProgrammeId']=code
        current=self.build()
        spec={'coaching':{'key':'last:4' if code in ('APM_L4','PCP_L6') else 'weekday:1:2027-02-23','time':clock},
              'progress':{'key':'week:1:2','time':'13:00'}}
        available=on_demand.fetch(current,'apprenticeship',self.learner.pk,'synthetic',provider=self.provider())
        plan=service.preview(current,spec,available=on_demand.restore(available['token'],current,'apprenticeship',self.learner.pk,'synthetic'))
        self.assertTrue(plan['complete'],plan['issues']);self.assertTrue(plan['ownershipReady'])
        return current,spec

    def shorten(self):
        self.academic['meetingBasis']['hasPotentialPriorLearning']=True
        self.academic['deliveries'][-1]['end']='2027-10-23'
        CatalogDelivery.objects.filter(pk=self.deliveries[-1].pk).update(end_date_override=date(2027,10,23))

    def test_all_programmes_reconcile_only_mutable_occurrences_preserving_ids_and_history(self):
        for index,code in enumerate(('ME_L4','MM_L6','APM_L4','PCP_L6')):
            if index:
                with override_settings(DATABASE_ROUTERS=[]):self.context(code,5010+index)
            current,spec=self.complete(code,('11:00','12:00','14:00','15:00')[index])
            service.save('apprenticeship',self.learner.pk,{'action':'save_recurring','revision':current['revision'],'contextKey':current['contextKey'],'recurring':spec},'synthetic')
            calendar=LearningCalendar.objects.get(learner_id=self.learner.pk)
            rows=occurrences.rows(calendar)
            original={r.requirement_id:(str(r.pk),r.actual_date,r.start_at,r.end_at) for r in rows}
            frozen=next(r for r in rows if r.requirement_id=='coaching:2027-12')
            frozen.status='confirmed';frozen.outlook_event_id='synthetic-protected';frozen.save(update_fields=['status','outlook_event_id'])
            frozen_before={k:v for k,v in frozen.__dict__.items() if not k.startswith('_')}
            self.shorten();changed=self.build()
            self.assertEqual(changed['supportPeriod']['learningPeriod']['end'],'2027-10-23')
            self.assertEqual(changed['coachingPeriod']['end'],'2027-10-31')
            self.assertEqual(sum(r['type']=='coaching' for r in changed['requirements']),9)
            self.assertNotEqual(changed['contextKey'],current['contextKey'])
            service.save('apprenticeship',self.learner.pk,{'action':'reconcile','revision':changed['revision'],'contextKey':changed['contextKey']},'synthetic')
            frozen.refresh_from_db();self.assertEqual(frozen_before,{k:v for k,v in frozen.__dict__.items() if not k.startswith('_')})
            for row in occurrences.rows(calendar):
                self.assertEqual(str(row.pk),original[row.requirement_id][0])
                if row.requirement_id not in ('coaching:2027-11','coaching:2027-12','coaching:2028-01'):
                    self.assertEqual((row.actual_date,row.start_at,row.end_at),original[row.requirement_id][1:])
            self.assertEqual(occurrences.MODELS[0].objects.filter(calendar=calendar,requirement_id='coaching:2028-01').get().status,'superseded')

    def test_active_reservation_shortening_cannot_restart_deadline_or_rewrite_saved_occurrences(self):
        current,spec=self.complete()
        body={'requestId':str(uuid4()),'revision':current['revision'],'contextKey':current['contextKey'],'recurring':spec}
        held=reservations.reserve('apprenticeship',self.learner.pk,body,'synthetic',provider=self.provider())
        lease=MeetingReservation.objects.get(pk=held['id']);before=deepcopy(lease.__dict__)
        calendar=LearningCalendar.objects.get(learner_id=self.learner.pk)
        rows={r.pk:{k:v for k,v in r.__dict__.items() if k!='_state'} for r in occurrences.rows(calendar)}
        self.shorten();changed=self.build()
        self.assertEqual(changed['reservation']['expiresAt'],held['expiresAt'])
        with self.assertRaisesRegex(ValueError,'reservation workflow'):
            service.save('apprenticeship',self.learner.pk,{'action':'reconcile','revision':changed['revision'],'contextKey':changed['contextKey']},'synthetic')
        # Re-saving identical preferences is idempotent; no new lease/deadline.
        same=reservations.reserve('apprenticeship',self.learner.pk,{**body,'requestId':str(uuid4()),'contextKey':changed['contextKey']},'synthetic',provider=self.provider())
        self.assertEqual(same['id'],held['id']);self.assertEqual(same['expiresAt'],held['expiresAt'])
        changed_spec=deepcopy(spec);changed_spec['coaching']['time']='15:00'
        with self.assertRaisesRegex(ValueError,'active'):
            reservations.reserve('apprenticeship',self.learner.pk,{**body,'requestId':str(uuid4()),'contextKey':changed['contextKey'],'recurring':changed_spec},'synthetic',provider=self.provider())
        lease.refresh_from_db();self.assertEqual(lease.expires_at,before['expires_at'])
        self.assertEqual(lease.expires_at-lease.created_at,timedelta(hours=48))
        self.assertEqual(lease.status,'temporarily_reserved')
        self.assertEqual(rows,{r.pk:{k:v for k,v in r.__dict__.items() if k!='_state'} for r in occurrences.rows(calendar)})
