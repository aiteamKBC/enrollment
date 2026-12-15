"""Actual PostgreSQL rows/FKs/constraints, not JSON/reload-only verification."""
from copy import deepcopy
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch
from io import StringIO
import json

from django.conf import settings
from django.db import connection, transaction, IntegrityError
from django.test import TestCase, RequestFactory
from django.db.models.deletion import ProtectedError
from django.core.management import call_command
from learner_api.models import EnrolmentUser
from programme_suitability.catalog_models import CatalogProgramme, CatalogCohort, CatalogGroup, CatalogModule, CatalogModuleRevision, CatalogDelivery
from . import service, occurrences, views
from .academic import _delivery
from .models import LearningCalendar, LearningCalendarRevision, MonthlyCoachingMeeting, ProgressReview, MeetingReservation
from .policy import UK

NOW=datetime(2027,1,1,8,tzinfo=UK)


def fixture(code='ME_L4', learner_id=5001):
    learner=EnrolmentUser.all_learners.create(id=learner_id,learner_type='apprenticeship',programme_status='Onboarding')
    programme=CatalogProgramme.objects.create(name='Synthetic programme '+code,code='PROG-'+code.replace('_','-')+f'-test-{learner_id}',level=4,total_cost=0,epa_cost=0)
    cohort=CatalogCohort.objects.create(programme=programme,name='Synthetic February',start_date=date(2027,2,1),training_end_date=date(2028,1,31),epa_period=0,epa_unit='days')
    group=CatalogGroup.objects.create(cohort=cohort,name='Synthetic group',weekday=2,start_time='09:00',end_time='11:00')
    deliveries=[]
    for name,start,end in [('Module A',date(2027,2,1),date(2027,6,20)),('Module B',date(2027,6,21),date(2027,10,31))]:
        module=CatalogModule.objects.create(programme=programme,name=name,weeks=20)
        revision=CatalogModuleRevision.objects.create(module=module,number=1,name=name,weeks=20)
        delivery=CatalogDelivery.objects.create(group=group,module=module,module_revision=revision,start_date=start,end_date_override=end)
        deliveries.append(_delivery(delivery))
    academic={'status':'provisional','programmeId':str(programme.pk),'confirmedProgrammeId':code,'programmeName':programme.name,
        'meetingBasis':{'screeningReady':True,'hasPotentialPriorLearning':False,'proposalComplete':True},
        'period':{'start':'2027-02-01','end':'2028-01-31'},'homeCohort':{'id':str(cohort.pk),'name':cohort.name,'start':'2027-02-01','end':'2028-01-31'},
        'deliveries':deliveries,'originalDeliveries':deepcopy(deliveries),'contingentDeliveries':[], 'coach':{},'templates':{},'issues':[],'fingerprint':code}
    return learner,academic


@skipUnless(getattr(settings,'PERSONAL_CALENDAR_OCCURRENCE_STORAGE',False),'Requires isolated PostgreSQL occurrence settings')
class OccurrenceTests(TestCase):
    def test_project_weekday_change_projects_rescheduling_without_rewriting_occurrences(self):
        for index, code in enumerate(('PCP_L6', 'APM_L4')):
            self.learner, self.academic = fixture(code, 5010 + index)
            with patch('personal_calendar.recurring.PROJECT_MEETING_WEEKDAYS', (1, 2, 3)), patch('personal_calendar.recurring.VERSION', 3):
                self.save({'coaching': {'key': 'last:1', 'time': '11:00'},
                           'progress': {'key': '1', 'time': '13:00'}})
            booked = ProgressReview.objects.filter(learner=self.learner).first()
            booked.status = 'confirmed'
            booked.outlook_event_id = 'existing-booking'
            booked.save(update_fields=['status', 'outlook_event_id'])
            original = {model: list(model.objects.filter(learner=self.learner).order_by('pk').values())
                        for model in (MonthlyCoachingMeeting, ProgressReview)}
            current = service.build('apprenticeship', self.learner.pk)
            self.assertTrue(current['recurringIssues'])
            for row in original[MonthlyCoachingMeeting]:
                preference = current['_projectedPreferences'][row['requirement_id']]
                self.assertEqual(preference['date'], row['actual_date'].isoformat())
                self.assertEqual(preference['status'], 'needs_rescheduling')
                self.assertEqual(preference['occurrenceId'], str(row['id']))
                self.assertIn(row['requirement_id'], current['pendingRequirementIds'])
                self.assertEqual(current['preferences'][row['requirement_id']]['status'], row['status'])
            self.assertTrue(current['reconciliationRequired'])
            self.assertEqual(current['preferences'][booked.requirement_id]['status'], 'confirmed')
            for model, rows in original.items():
                self.assertEqual(list(model.objects.filter(learner=self.learner).order_by('pk').values()), rows)

    def setUp(self):
        self.learner,self.academic=fixture()
        for mocked in [patch('personal_calendar.academic.resolve',side_effect=lambda *a,**k:deepcopy(self.academic)),
                       patch('personal_calendar.sessions.project',return_value=([],[],[],'isolated')),
                       patch('personal_calendar.service.timezone.now',return_value=NOW)]:
            mocked.start();self.addCleanup(mocked.stop)

    def save(self, recurring=None):
        current=service.build('apprenticeship',self.learner.pk)
        recurring=recurring or {'coaching':{'key':'25','time':'11:00'},'progress':{'key':'1','time':'13:00'}}
        return service.save('apprenticeship',self.learner.pk,{'action':'save_recurring','revision':current['revision'],'contextKey':current['contextKey'],'recurring':recurring},'synthetic-learner')

    def test_only_new_meeting_tables_use_curriculum_and_foreign_keys_cross_schemas(self):
        from django.apps import apps
        self.save()
        expected={'calendar_id':'public','learner_id':'enrolment','programme_id':'public',
                  'cohort_id':'public','preference_revision_id':'public'}
        for model in (MonthlyCoachingMeeting,ProgressReview):
            with connection.cursor() as cursor:
                cursor.execute('''SELECT n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE c.oid=%s::regclass''',[model._meta.db_table])
                self.assertEqual(cursor.fetchone()[0],'curriculum')
                cursor.execute('''SELECT a.attname,n.nspname FROM pg_constraint k
                    JOIN pg_class c ON c.oid=k.confrelid JOIN pg_namespace n ON n.oid=c.relnamespace
                    JOIN pg_attribute a ON a.attrelid=k.conrelid AND a.attnum=k.conkey[1]
                    WHERE k.conrelid=%s::regclass AND k.contype='f' ''',[model._meta.db_table])
                actual=dict(cursor.fetchall())
                refs={**expected,**({'academic_module_id':'public','module_delivery_id':'public'} if model is ProgressReview else {})}
                self.assertEqual(actual,refs)
        originals=[m for m in apps.get_models(include_auto_created=True) if m._meta.managed
                   and m._meta.app_label in ('programme_suitability','programme_delivery_sessions','personal_calendar')
                   and m not in (MonthlyCoachingMeeting,ProgressReview,MeetingReservation)]
        self.assertEqual(len(originals),28)
        with connection.cursor() as cursor:
            for model in originals:
                cursor.execute('''SELECT n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE c.oid=%s::regclass''',[model._meta.db_table])
                self.assertEqual(cursor.fetchone()[0],'public')

    def test_populated_occurrence_tables_cannot_be_dropped_by_migration_rollback(self):
        from importlib import import_module
        from django.db import migrations
        from django.db.migrations.executor import MigrationExecutor
        self.save()
        module=import_module('personal_calendar.migrations.0003_meeting_occurrences')
        state=MigrationExecutor(connection).loader.project_state([('personal_calendar',occurrences.SCHEMA_MIGRATION)])
        for operation in module.Migration.operations:
            if isinstance(operation,migrations.CreateModel):
                with self.assertRaisesRegex(RuntimeError,'saved records'),connection.schema_editor() as editor:
                    operation.database_backwards('personal_calendar',editor,state,state)
        self.assertEqual(MonthlyCoachingMeeting.objects.count(),12)
        self.assertEqual(ProgressReview.objects.count(),4)

    def test_twelve_mcm_four_pr_have_real_learner_foreign_keys_and_refs_for_all_programmes(self):
        for index,code in enumerate(('ME_L4','MM_L6','PCP_L6','APM_L4')):
            if index:
                self.learner,self.academic=fixture(code,5001+index)
            data=self.save({'coaching':{'key':'last:2' if code in ('PCP_L6','APM_L4') else '25','time':'11:00'},'progress':{'key':'4' if code in ('PCP_L6','APM_L4') else '1','time':'13:00'}})
            monthly=MonthlyCoachingMeeting.objects.filter(learner=self.learner)
            reviews=ProgressReview.objects.filter(learner=self.learner,required=True)
            self.assertEqual(monthly.count(),12);self.assertEqual(reviews.count(),4)
            self.assertEqual(data['occurrenceStorage'],'normalized')
            self.assertTrue(data['preferencesComplete'])
            self.assertEqual(len(data['occurrences']),16)
            for row in [*monthly,*reviews]:
                self.assertEqual(row.learner.pk,self.learner.pk)
                self.assertEqual(str(row.programme_id),self.academic['programmeId'])
                self.assertEqual(str(row.cohort_id),self.academic['homeCohort']['id'])
                self.assertEqual(row.end_at-row.start_at,timedelta(minutes=50))
                self.assertEqual(row.status,'unverified_preference')
                self.assertIsNotNone(row.preference_revision_id)
            for row in reviews:
                self.assertEqual(row.module_delivery.module_id,row.academic_module_id)
                self.assertIn(row.review_number,(1,2))
                self.assertIsNotNone(row.window_start);self.assertIsNotNone(row.window_end)
            self.assertEqual(LearningCalendar.objects.get(learner_id=self.learner.pk).preferences,{})

    def test_idempotence_stable_ids_updates_history_and_json_is_not_authority(self):
        first=self.save(); ids={r.requirement_id:r.pk for r in occurrences.rows(LearningCalendar.objects.get())}
        self.assertEqual(self.save()['revision'],first['revision'])
        self.assertEqual(LearningCalendarRevision.objects.count(),1)
        changed=self.save({'coaching':{'key':'25','time':'12:00'},'progress':{'key':'1','time':'14:00'}})
        self.assertEqual({r.requirement_id:r.pk for r in occurrences.rows(LearningCalendar.objects.get())},ids)
        self.assertEqual(LearningCalendarRevision.objects.first().preferences,first['preferences'])
        calendar=LearningCalendar.objects.get()
        calendar.preferences={'spoofed-json':{'date':'2027-02-01','time':'01:00'}};calendar.save(update_fields=['preferences'])
        reloaded=service.build('apprenticeship',self.learner.pk)
        self.assertNotIn('spoofed-json',reloaded['preferences'])
        self.assertEqual(reloaded['preferences'],changed['preferences'])
        for event in reloaded['events']:
            row=MonthlyCoachingMeeting.objects.filter(pk=event['occurrenceId']).first() or ProgressReview.objects.get(pk=event['occurrenceId'])
            self.assertEqual(datetime.fromisoformat(event['start']),row.start_at)
            self.assertEqual(datetime.fromisoformat(event['end']),row.end_at)

    def test_database_rejects_missing_learner_duplicate_requirement_and_wrong_duration(self):
        self.save();row=MonthlyCoachingMeeting.objects.first()
        with self.assertRaises(IntegrityError),transaction.atomic():
            MonthlyCoachingMeeting.objects.filter(pk=row.pk).update(learner_id=999999999)
            connection.check_constraints()
        with self.assertRaises(IntegrityError),transaction.atomic():
            MonthlyCoachingMeeting.objects.filter(pk=row.pk).update(end_at=row.start_at+timedelta(minutes=30))
        with self.assertRaises(IntegrityError),transaction.atomic():
            row.pk=None;row.save(force_insert=True)
        with self.assertRaises(ProtectedError):self.learner.delete()

    def test_reconciliation_supersedes_only_removed_reviews_and_restores_same_identity(self):
        self.save(); calendar=LearningCalendar.objects.get()
        ids={r.requirement_id:r.pk for r in occurrences.rows(calendar)}
        removed=self.academic['deliveries'].pop();self.academic['fingerprint']='ppl-omission'
        before_count=ProgressReview.objects.count()
        current=service.build('apprenticeship',self.learner.pk)
        service.save('apprenticeship',self.learner.pk,{'action':'reconcile','revision':current['revision'],'contextKey':current['contextKey']},'reconciliation')
        self.assertEqual(ProgressReview.objects.count(),before_count)
        self.assertEqual(ProgressReview.objects.filter(status='superseded').count(),2)
        self.assertEqual(MonthlyCoachingMeeting.objects.filter(status='unverified_preference').count(),12)
        self.academic['deliveries'].append(removed);self.academic['fingerprint']='restored'
        self.save()
        self.assertEqual({r.requirement_id:r.pk for r in occurrences.rows(calendar)},ids)

    def test_new_requirements_do_not_appear_as_persisted_calendar_events_before_save(self):
        self.save({'coaching':{'key':'25','time':'11:00'}})
        self.assertFalse(ProgressReview.objects.exclude(start_at=None).exists())
        data=service.build('apprenticeship',self.learner.pk)
        self.assertFalse(any(e['type']=='progress' for e in data['events']))
        self.save()
        self.assertEqual(ProgressReview.objects.exclude(start_at=None).count(),4)

    def test_contingent_reviews_are_distinct_unscheduled_records(self):
        self.academic['contingentDeliveries']=[deepcopy(self.academic['deliveries'][1])]
        self.save()
        self.assertEqual(ProgressReview.objects.filter(required=False,status='contingent').count(),2)
        self.assertTrue(all(r.start_at is None for r in ProgressReview.objects.filter(required=False)))
        self.assertEqual(ProgressReview.objects.filter(required=True).count(),4)
        self.assertEqual(sum(not r['required'] for r in LearningCalendarRevision.objects.last().summary['occurrenceRows']),2)

    def test_learner_http_isolation_for_reads_and_writes(self):
        self.save();factory=RequestFactory()
        for method in ('get','post'):
            request=getattr(factory,method)('/calendar/',data='{}',content_type='application/json') if method=='post' else factory.get('/calendar/')
            request.login_account=SimpleNamespace(role='learner',subject_type='learner',subject_id=5002,is_active=True)
            request._dont_enforce_csrf_checks=True
            self.assertEqual(views.learning_calendar(request,kind='apprenticeship',learner_id=self.learner.pk).status_code,404)
        self.assertEqual(MonthlyCoachingMeeting.objects.count(),12)

    def test_transaction_rolls_back_all_occurrences_when_academic_state_changes(self):
        current=service.build('apprenticeship',self.learner.pk)
        with patch('personal_calendar.academic.resolve',side_effect=[deepcopy(self.academic),{**self.academic,'fingerprint':'concurrent'}]):
            with self.assertRaises(service.CalendarConflict):
                service.save('apprenticeship',self.learner.pk,{'action':'save_recurring','revision':0,'contextKey':current['contextKey'],
                    'recurring':{'coaching':{'key':'25','time':'11:00'}}},'learner')
        self.assertEqual(LearningCalendar.objects.count(),0)
        self.assertEqual(MonthlyCoachingMeeting.objects.count(),0)
        self.assertEqual(ProgressReview.objects.count(),0)

    def test_programme_change_archive_uses_occurrences_without_deleting_them(self):
        self.save()
        from programme_suitability.programme_change import _archive_calendar
        row=SimpleNamespace(learner_id=self.learner.pk,learner_kind='apprenticeship')
        archive=_archive_calendar(row,'default','actor',{'event':'synthetic-programme-change'})
        self.assertEqual(len(archive['preferences']),16)
        self.assertEqual(MonthlyCoachingMeeting.objects.filter(status='superseded').count(),12)
        self.assertEqual(ProgressReview.objects.filter(status='superseded').count(),4)
        self.assertFalse(occurrences.read(LearningCalendar.objects.get()))
        self.assertEqual(len(LearningCalendarRevision.objects.last().preferences),16)

    def test_backfill_dry_run_then_atomic_apply_preserves_json_history_and_is_idempotent(self):
        current=service.build('apprenticeship',self.learner.pk)
        planned=service.preview(current,{'coaching':{'key':'25','time':'11:00'},'progress':{'key':'1','time':'13:00'}})
        raw=deepcopy(planned['preferences'])
        snapshot={**current['snapshot'],'_recurringPreferences':planned['recurring']}
        calendar=LearningCalendar.objects.create(learner_kind='apprenticeship',learner_id=self.learner.pk,
            academic_snapshot=snapshot,academic_fingerprint=current['academicFingerprint'],preferences=raw)
        report=StringIO();call_command('backfill_calendar_occurrences',calendar_id=calendar.pk,stdout=report)
        self.assertEqual(json.loads(report.getvalue())['calendars'][0]['mode'],'plan_only')
        self.assertEqual(MonthlyCoachingMeeting.objects.count(),0)
        call_command('backfill_calendar_occurrences',apply=True,calendar_id=calendar.pk,stdout=StringIO())
        calendar.refresh_from_db()
        self.assertEqual(calendar.occurrence_storage_version,1);self.assertEqual(calendar.preferences,{})
        self.assertEqual(MonthlyCoachingMeeting.objects.count(),12);self.assertEqual(ProgressReview.objects.count(),4)
        self.assertEqual(LearningCalendarRevision.objects.first().preferences,raw)
        self.assertEqual(service.build('apprenticeship',self.learner.pk)['preferences'],occurrences.read(calendar))
        ids={r.pk for r in occurrences.rows(calendar)}
        call_command('backfill_calendar_occurrences',apply=True,stdout=StringIO())
        self.assertEqual({r.pk for r in occurrences.rows(calendar)},ids)

    def test_orphan_legacy_calendar_is_reported_not_fabricated_or_discarded(self):
        calendar=LearningCalendar.objects.create(learner_kind='apprenticeship',learner_id=9999999,
            academic_snapshot=deepcopy(self.academic),academic_fingerprint='legacy',preferences={'evidence':{'time':'11:00'}})
        report=StringIO();call_command('backfill_calendar_occurrences',apply=True,calendar_id=calendar.pk,stdout=report)
        self.assertEqual(json.loads(report.getvalue())['calendars'][0]['mode'],'blocked')
        calendar.refresh_from_db();self.assertEqual(calendar.preferences,{'evidence':{'time':'11:00'}})
        self.assertEqual(calendar.occurrence_storage_version,0)

    def test_cross_month_original_identity_and_explicit_exception_are_persisted(self):
        first=self.save({'coaching':{'key':'25','time':'11:00','exceptions':{'coaching:2027-02':'12:00'}}})
        meeting=MonthlyCoachingMeeting.objects.get(requirement_id='coaching:2027-02')
        self.assertEqual(meeting.approved_exception,{'time':'12:00','preferredTime':'11:00','explicitlyApproved':True})
        self.assertEqual(meeting.start_at.astimezone(UK).strftime('%H:%M'),'12:00')
        self.learner,self.academic=fixture('PCP_L6',5002)
        current=service.build('apprenticeship',self.learner.pk)
        feb=next(r for r in current['requirements'] if r['id']=='coaching:2027-02')
        isolated={**current,'requirements':[feb]}
        planned=service.preview(isolated,{'coaching':{'key':'next:2','time':'11:00'}})
        calendar=LearningCalendar.objects.create(learner_kind='apprenticeship',learner_id=self.learner.pk,
            academic_snapshot=current['snapshot'],academic_fingerprint=current['academicFingerprint'],preferences=planned['preferences'])
        current=service.build('apprenticeship',self.learner.pk)
        service.save('apprenticeship',self.learner.pk,{'action':'reconcile','revision':current['revision'],'contextKey':current['contextKey']},'backfill')
        meeting=MonthlyCoachingMeeting.objects.get(calendar=calendar,requirement_id='coaching:2027-02')
        self.assertEqual(meeting.coaching_month,date(2027,2,1))
        self.assertEqual(meeting.actual_date,date(2027,3,3))
        self.assertEqual(meeting.status,'unverified_preference')

    def test_existing_confirmed_row_and_its_duration_remain_unchanged(self):
        self.save();meeting=MonthlyCoachingMeeting.objects.first()
        meeting.status='confirmed';meeting.outlook_event_id='existing-confirmed-event'
        meeting.end_at=meeting.start_at+timedelta(minutes=30);meeting.duration_minutes=30
        meeting.save()
        original=MonthlyCoachingMeeting.objects.filter(pk=meeting.pk).values().get()
        self.save({'coaching':{'key':'25','time':'12:00'}})
        self.assertEqual(MonthlyCoachingMeeting.objects.filter(pk=meeting.pk).values().get(),original)

    def test_changed_alternative_delivery_preserves_review_identity_and_correct_cohort_fk(self):
        self.save();old=self.academic['deliveries'][0]
        review=ProgressReview.objects.get(module_delivery_id=old['id'],review_number=1)
        prior_id=review.pk
        programme=CatalogProgramme.objects.get(pk=self.academic['programmeId'])
        alternative_cohort=CatalogCohort.objects.create(programme=programme,name='Synthetic alternative',start_date=date(2027,3,1),training_end_date=date(2028,1,31),epa_period=0,epa_unit='days')
        group=CatalogGroup.objects.create(cohort=alternative_cohort,name='Alternative group',weekday=3,start_time='09:00',end_time='11:00')
        original_delivery=CatalogDelivery.objects.get(pk=old['id'])
        alternative=CatalogDelivery.objects.create(group=group,module=original_delivery.module,module_revision=original_delivery.module_revision,
            start_date=date(2027,3,1),end_date_override=date(2027,7,30))
        self.academic['deliveries'][0]=_delivery(alternative,old['academicModuleId'])
        self.academic['fingerprint']='alternative-delivery-change'
        self.save({'coaching':{'key':'25','time':'11:00'},'progress':{'key':'1','time':'13:00'}})
        review.refresh_from_db()
        self.assertEqual(review.pk,prior_id)
        self.assertEqual(review.module_delivery_id,alternative.pk)
        self.assertEqual(review.cohort_id,alternative_cohort.pk)
        self.assertEqual(review.window_start,date(2027,4,1))

    def test_lazy_adoption_archives_original_legacy_duration_before_normalizing(self):
        current=service.build('apprenticeship',self.learner.pk)
        old={'coaching:2027-02':{'date':'2027-02-25','time':'11:00','start':'2027-02-25T11:00:00+00:00',
             'end':'2027-02-25T11:30:00+00:00','status':'unverified_preference'}}
        calendar=LearningCalendar.objects.create(learner_kind='apprenticeship',learner_id=self.learner.pk,
            academic_snapshot=current['snapshot'],academic_fingerprint='legacy',preferences=deepcopy(old))
        current=service.build('apprenticeship',self.learner.pk)
        service.save('apprenticeship',self.learner.pk,{'action':'reconcile','revision':current['revision'],'contextKey':current['contextKey']},'learner')
        self.assertEqual(LearningCalendarRevision.objects.filter(calendar=calendar).first().preferences,old)
        meeting=MonthlyCoachingMeeting.objects.get(calendar=calendar,requirement_id='coaching:2027-02')
        self.assertEqual(meeting.end_at-meeting.start_at,timedelta(minutes=50))
