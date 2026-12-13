"""Scoped query and resource-index regressions on the dedicated PostgreSQL runner."""
from copy import deepcopy
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from uuid import uuid4
import json
from unittest import skipUnless

from django.conf import settings
from django.db import connection,transaction
from django.test import TestCase,override_settings
from django.test.utils import CaptureQueriesContext
from learner_api.models import EnrolmentUser
from programme_delivery_sessions.models import DeliverySession,ProgrammeScheduleSync
from programme_suitability.catalog_models import CatalogGroup,CatalogModuleRevision
from .test_reservations import Setup,SyntheticResource
from .test_occurrences import NOW
from . import occurrences,reservations as r,service,sessions
from .models import LearningCalendar,LearningCalendarRevision,MeetingReservation,MonthlyCoachingMeeting,ProgressReview


@skipUnless(getattr(settings,'PERSONAL_CALENDAR_OCCURRENCE_STORAGE',False),'Isolated PostgreSQL required')
@override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True)
class QueryEfficiencyTests(Setup,TestCase):
    databases={'default','enrolment'}
    def setUp(self):
        config=connection.settings_dict
        if config['HOST']!='127.0.0.1' or str(config['PORT'])!='55439' or not config['NAME'].startswith('occurrence_suite_'):
            self.skipTest('Only the dedicated isolated PostgreSQL runner may create performance fixtures.')
        self.setup_context()

    def test_build_fetches_each_occurrence_table_once_with_explicit_learner_scope(self):
        self.hold()
        with CaptureQueriesContext(connection) as captured:
            data=service.build('apprenticeship',self.learner.pk)
        for model in occurrences.MODELS:
            matching=[q['sql'] for q in captured if 'FROM '+connection.ops.quote_name(model._meta.db_table) in q['sql']]
            self.assertEqual(len(matching),1)
            self.assertIn('learner_id',matching[0].split('WHERE',1)[1])
        self.assertEqual(len(data['occurrences']),16)
        with CaptureQueriesContext(connection) as captured:
            schedule=r.document_schedule('apprenticeship',self.learner.pk)
        self.assertEqual(len(schedule['entries']),16)
        for model in occurrences.MODELS:
            self.assertEqual(sum('FROM '+connection.ops.quote_name(model._meta.db_table) in q['sql'] for q in captured),1)
        self.clock.return_value=NOW+timedelta(hours=48)
        with CaptureQueriesContext(connection) as captured:
            expired=service.build('apprenticeship',self.learner.pk)
        self.assertTrue(expired['reservation']['rebookingRequired'])
        history=[q['sql'] for q in captured if 'FROM "personal_calendar_learningcalendarrevision"' in q['sql']]
        self.assertEqual(len(history),1)
        self.assertNotIn('academic_snapshot',history[0].split('FROM')[0])

    def test_occurrence_read_rejects_a_mismatched_calendar_learner_row(self):
        row=self.hold();calendar=row.calendar
        other=EnrolmentUser.all_learners.create(id=555501,learner_type='apprenticeship')
        original=MonthlyCoachingMeeting.objects.filter(calendar=calendar).first()
        clone=deepcopy(original);clone.pk=uuid4();clone.learner=other;clone.save(force_insert=True)
        self.assertEqual(len(occurrences.rows(calendar)),16)
        self.assertNotIn(str(clone.pk),[item['occurrenceId'] for item in occurrences.read(calendar).values()])

    def test_status_projection_excludes_large_manifests_and_expiry_cleanup_is_bounded(self):
        from django.core.management import call_command
        from io import StringIO
        self.hold()
        with CaptureQueriesContext(connection) as captured:
            value=r.summary(r.current('apprenticeship',self.learner.pk,summary_only=True))
        self.assertEqual(value['status'],'temporarily_reserved')
        selects=[q['sql'] for q in captured if q['sql'].startswith('SELECT')]
        self.assertEqual(len(selects),1);self.assertNotIn('resource_bindings',selects[0].split('FROM')[0])
        for identity in (555502,555503):
            from .test_occurrences import fixture
            self.learner,self.academic=fixture('ME_L4',identity);self.hold()
        self.clock.return_value=NOW+timedelta(hours=48)
        with CaptureQueriesContext(connection) as captured:
            call_command('expire_meeting_reservations',batch_size=2,max_batches=1,stdout=StringIO())
        self.assertEqual(sum(q['sql'].startswith('UPDATE') for q in captured),1)
        self.assertEqual(MeetingReservation.objects.filter(status='expired').count(),2)
        self.assertEqual(MeetingReservation.objects.filter(status='temporarily_reserved').count(),1)
        self.assertEqual(MonthlyCoachingMeeting.objects.count(),36)

    def test_teaching_query_requires_all_four_pinned_delivery_identities(self):
        delivery=self.academic['deliveries'][0]
        ProgrammeScheduleSync.objects.create(programme_id=self.academic['programmeId'],source_branch_id='synthetic',
            last_success_at=NOW,fingerprint='synthetic')
        group=CatalogGroup.objects.get(pk=delivery['groupId'])
        wrong_group=CatalogGroup.objects.create(cohort=group.cohort,name='Other group')
        revision=CatalogModuleRevision.objects.get(pk=delivery['revisionId'])
        wrong_revision=CatalogModuleRevision.objects.create(module_id=revision.module_id,number=99,name='Unpinned',weeks=20)
        base=dict(programme_id=self.academic['programmeId'],delivery_id=delivery['id'],curriculum_revision_id=delivery['revisionId'],
            cohort_id=delivery['cohortId'],group_id=delivery['groupId'],source_module_id='synthetic',date_basis='authored',
            delivery_date=date(2027,2,1),status='active')
        DeliverySession.objects.create(**base,source_key='valid-date-only')
        DeliverySession.objects.create(**{**base,'group_id':wrong_group.pk},source_key='wrong-group')
        DeliverySession.objects.create(**{**base,'curriculum_revision_id':wrong_revision.pk},source_key='wrong-pin')
        with CaptureQueriesContext(connection) as captured:
            _,rows=sessions._rows(self.academic['programmeId'],[delivery])
        self.assertEqual(len(rows),1);self.assertIsNone(rows[0]['start_at'])
        sql=next(q['sql'] for q in captured if 'FROM "programme_delivery_sessions_deliverysession"' in q['sql'])
        for key in ('delivery_id','curriculum_revision_id','cohort_id','group_id'):
            self.assertIn(key,sql.split('WHERE',1)[1])

    def test_large_resource_dataset_uses_bounded_queries_and_indexes_without_snapshots(self):
        own=self.hold(resolver=SyntheticResource('shared-resource'));calendar=own.calendar
        preferences=occurrences.read(calendar)
        bindings={key:['shared-resource'] for key in own.occurrence_ids}
        with transaction.atomic(),CaptureQueriesContext(connection) as initial:
            r.protect_slots(calendar,bindings,preferences,SyntheticResource('shared-resource'),NOW)
        initial_checks=sum(q['sql'].startswith('SELECT 1 FROM "curriculum"') for q in initial)
        count=500
        learners=EnrolmentUser.all_learners.bulk_create([EnrolmentUser(id=600000+i,learner_type='apprenticeship') for i in range(count)])
        calendars=LearningCalendar.objects.bulk_create([LearningCalendar(learner_kind='apprenticeship',learner_id=l.pk,
            academic_fingerprint='synthetic',academic_snapshot={}) for l in learners])
        revisions=LearningCalendarRevision.objects.bulk_create([LearningCalendarRevision(calendar=c,number=1,
            academic_snapshot={'largeCurriculum':'x'*10000},preferences={},summary={}) for c in calendars])
        mcm=[];pr=[];leases=[]
        delivery=self.academic['deliveries'][0]
        for index,(learner,cal,revision) in enumerate(zip(learners,calendars,revisions)):
            start=datetime(2027,2,25,9,tzinfo=timezone.utc)
            common=dict(calendar=cal,learner=learner,programme_id=self.academic['programmeId'],
                start_at=start,end_at=start+timedelta(minutes=50),actual_date=start.date(),status='unverified_preference')
            a=MonthlyCoachingMeeting(**common,requirement_id='coaching:2027-02',preference_key='coaching',coaching_month=date(2027,2,1))
            b=ProgressReview(**common,requirement_id='progress:module:1',preference_key='progress',
                academic_module_id=delivery['moduleId'],module_delivery_id=delivery['id'],review_number=1,
                window_start=date(2027,2,1),window_end=date(2027,2,28))
            mcm.append(a);pr.append(b)
            key='shared-resource' if index==count-1 else f'unrelated-{index}'
            leases.append(MeetingReservation(calendar=cal,learner=learner,schedule_revision=revision,version=1,request_id=uuid4(),
                created_at=NOW,expires_at=NOW+timedelta(hours=48),occurrence_ids=[str(a.pk),str(b.pk)],schedule_hash='synthetic',
                resource_bindings={str(a.pk):[key],str(b.pk):[key]}))
        MonthlyCoachingMeeting.objects.bulk_create(mcm);ProgressReview.objects.bulk_create(pr);MeetingReservation.objects.bulk_create(leases)
        # Replay only the previous read shape on synthetic data for comparison.
        with CaptureQueriesContext(connection) as previous:
            old_rows=list(MeetingReservation.objects.filter(status__in=r.ACTIVE).exclude(calendar=calendar).select_related('schedule_revision'))
        old_snapshot_bytes=sum(len(json.dumps(row.schedule_revision.academic_snapshot).encode()) for row in old_rows)
        with connection.cursor() as cursor:
            cursor.execute('ANALYZE curriculum.personal_calendar_meeting_reservations')
            cursor.execute('ANALYZE curriculum.personal_calendar_monthly_coaching_meetings')
            cursor.execute('ANALYZE curriculum.personal_calendar_progress_reviews')
        with transaction.atomic(),CaptureQueriesContext(connection) as captured:
            r.protect_slots(calendar,bindings,preferences,SyntheticResource('shared-resource'),NOW)
        checks=[q['sql'] for q in captured if q['sql'].startswith('SELECT 1 FROM "curriculum"')]
        self.assertEqual(len(checks),2)
        for sql in checks:
            self.assertNotIn('learningcalendarrevision',sql)
            self.assertIn('r.expires_at>',sql);self.assertIn('LIMIT 1',sql)
        with connection.cursor() as cursor:
            cursor.execute('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) '+checks[0]);plan=cursor.fetchone()[0]
        parsed=json.loads(plan) if isinstance(plan,str) else plan
        self.assertIn('pc_reservation_resources',json.dumps(parsed))
        MeetingReservation.objects.filter(pk__in=[row.pk for row in leases[-5:]]).update(
            created_at=NOW-timedelta(hours=47),expires_at=NOW+timedelta(hours=1))
        expiry=MeetingReservation.objects.filter(status='temporarily_reserved',expires_at__lte=NOW+timedelta(hours=2)).only('id').order_by('expires_at','pk')[:200]
        expiry_plan=json.loads(expiry.explain(analyze=True,buffers=True,format='JSON'))
        while isinstance(expiry_plan,str):expiry_plan=json.loads(expiry_plan)
        self.assertIn('pc_reservation_expiry',json.dumps(expiry_plan))
        self.assertEqual(initial_checks,len(checks))
        artifact={'syntheticOtherLearners':count,'otherMeetingRows':2*count,'conflictQueriesBeforeGrowth':initial_checks,
            'conflictQueries':len(checks),'returnedConflictRows':0,'previousReadShapeQueries':len(previous),
            'previousReadShapeReservationRows':len(old_rows),'previousLogicalSnapshotJsonBytes':old_snapshot_bytes,
            'plan':parsed,'expiryPlan':expiry_plan}
        path=Path(settings.BASE_DIR).parent/'private/calendar-optimisation-scale.json'
        path.write_text(json.dumps(artifact,indent=2),encoding='utf8')
        MonthlyCoachingMeeting.objects.filter(pk=mcm[-1].pk).update(start_at=datetime(2027,2,25,11,tzinfo=timezone.utc),
            end_at=datetime(2027,2,25,11,50,tzinfo=timezone.utc))
        with transaction.atomic(),self.assertRaisesRegex(r.ReservationError,'overlapping'):
            r.protect_slots(calendar,bindings,preferences,SyntheticResource('shared-resource'),NOW)
