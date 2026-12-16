"""Real calendar rules on isolated SQLite; test runner blocks all networking."""
from copy import deepcopy
from datetime import date, datetime, timedelta
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings

from . import service
from .models import LearningCalendar, LearningCalendarRevision
from .policy import UK, local_interval
from .recurring import rules, generate, normalize, candidate_dates, recurring_options
from .requirements import requirements
from .scheduling import options, reconcile
from .tests import schedule, NOW


def fixture(programme='ME_L4'):
    value = schedule()
    value.update(confirmedProgrammeId=programme)
    value['period'] = {'start': '2027-02-01', 'end': '2027-12-31'}
    value['deliveries'][0].update(start='2027-02-01', end='2027-09-30')
    return value


def plan(value, raw, teaching=(), preferences=None, now=NOW):
    required = requirements(value, now.date())[0]
    availability = {r['id']: options(r, teaching, [], {}, now=now) for r in required}
    return generate(required, availability, preferences or {}, normalize(raw, rules(value)['category']), rules(value)['category'])


class ProgrammeRulesTests(SimpleTestCase):
    def test_project_friday_choices_and_slots_reject_tuesday_but_marketing_keeps_it(self):
        from .recurring import choices
        for programme in ('PCP_L6', 'APM_L4'):
            value = fixture(programme)
            self.assertEqual(rules(value)['weekdays'], [2, 3, 4])
            self.assertEqual({c['key'] for c in choices('project', 'progress')}, {'2', '3', '4'})
            self.assertEqual({c['key'] for c in choices('project', 'coaching')},
                             {f'{period}:{day}' for period in ('last', 'next') for day in (2, 3, 4)})
            for kind, key in [('coaching', 'last:1'), ('coaching', 'next:1'), ('progress', '1')]:
                with self.assertRaises(ValueError):
                    plan(value, {kind: {'key': key, 'time': '11:00'}})
            result = plan(value, {'coaching': {'key': 'last:4', 'time': '11:00'},
                                  'progress': {'key': '4', 'time': '13:00'}})
            self.assertTrue(result['complete'])
            self.assertTrue(all(date.fromisoformat(p['date']).weekday() == 4 for p in result['preferences'].values()))
            for item in requirements(value, NOW.date())[0]:
                slots = options(item, [], [], {}, now=NOW)
                self.assertTrue(all(date.fromisoformat(day).weekday() in (2, 3, 4) for day in slots))
        for programme in ('ME_L4', 'MM_L6'):
            self.assertEqual(rules(fixture(programme))['version'], 6)
            self.assertEqual(rules(fixture(programme))['weekdays'], list(range(7)))
            self.assertTrue(plan(fixture(programme), {'progress': {'key': '1', 'time': '11:00'}})['complete'])

    def test_all_four_confirmed_ids_and_no_name_or_recommendation_inference(self):
        for programme, category in [('ME_L4', 'marketing'), ('MM_L6', 'marketing'), ('PCP_L6', 'project'), ('APM_L4', 'project')]:
            with self.subTest(programme=programme):
                value = fixture(programme)
                value.update(programmeName='Incorrect recommendation', recommendedProgramme='MM_L6')
                self.assertEqual(rules(value)['category'], category)
                self.assertEqual(len({r['id'] for r in requirements(value, NOW.date())[0]}), len(requirements(value, NOW.date())[0]))
        self.assertEqual(requirements({**fixture(), 'confirmedProgrammeId': 'unknown'}, NOW.date())[0], [])

    def test_marketing_twentieth_to_end_leap_year_month_lengths_and_boundaries(self):
        for programme in ('ME_L4', 'MM_L6'):
            for year, month, first, last in [(2027, 1, 20, 31), (2027, 2, 20, 28), (2028, 2, 20, 29), (2027, 4, 20, 30)]:
                value = fixture(programme)
                value['period'] = {'start': f'{year}-{month:02}-01', 'end': f'{year}-{month:02}-{last}'}
                value['deliveries'][0]['start'] = value['period']['start']
                required = requirements(value, date(year, month, 1))[0]
                mcm = next(r for r in required if r['type'] == 'coaching')
                self.assertEqual(mcm['dates'], [f'{year}-{month:02}-{d}' for d in range(first, last + 1)])

    def test_project_cross_month_identity_and_year_boundary(self):
        for programme in ('PCP_L6', 'APM_L4'):
            value = fixture(programme)
            rows = requirements(value, NOW.date())[0]
            feb = next(r for r in rows if r['id'] == 'coaching:2027-02')
            self.assertEqual(feb['dates'], ['2027-02-24','2027-02-25','2027-02-26','2027-03-03','2027-03-04','2027-03-05'])
            self.assertEqual(candidate_dates(feb, 'next:2', 'project'), ['2027-03-03'])
            self.assertEqual(next(r for r in requirements(value, date(2027, 3, 1))[0] if r['id']==feb['id'])['dates'], ['2027-03-03','2027-03-04','2027-03-05'])
            value['period']['end'] = '2028-01-31'
            december = next(r for r in requirements(value, NOW.date())[0] if r['id']=='coaching:2027-12')
            self.assertEqual(candidate_dates(december,'next:4','project'), ['2028-01-07'])
            result = plan(value, {'coaching': {'key':'next:2','time':'11:00'}})
            self.assertFalse(result['complete'])  # Final month's next week exceeds official end.
            self.assertIn('coaching:2028-01', [r['id'] for r in result['issues']])

    def test_project_programme_end_mid_next_week_and_no_before_learning_start(self):
        value = fixture('PCP_L6'); value['period']['end'] = '2027-03-02'
        result = plan(value, {'coaching':{'key':'next:2','time':'11:00'}})
        self.assertFalse(result['complete']); self.assertNotIn('coaching:2027-02',result['preferences'])
        value['period']['start'] = '2027-02-25'
        self.assertTrue(all(d >= '2027-02-25' for r in requirements(value,NOW.date())[0] for d in r['dates']))

    def test_each_programme_recurring_review_windows_and_weekdays(self):
        for programme in ('ME_L4','MM_L6','PCP_L6','APM_L4'):
            value = fixture(programme)
            result = plan(value, {'progress': {'key':'2','time':'11:00'}})
            self.assertTrue(result['complete'])
            self.assertEqual(result['preferences']['progress:a:1']['date'], '2027-03-03')
            self.assertEqual(result['preferences']['progress:a:2']['date'], '2027-05-05')
            self.assertTrue(all(v['requirement']['minutes']==50 and v['requirement']['participants']==['Learner','Tutor' if programme in ('PCP_L6','APM_L4') else 'Skills Coach','Manager'] for v in result['preferences'].values()))
            if programme in ('PCP_L6','APM_L4'):
                with self.assertRaises(ValueError): plan(value, {'progress':{'key':'0','time':'11:00'}})
                self.assertTrue(all(date.fromisoformat(d).weekday() in (2,3,4) for r in requirements(value,NOW.date())[0] for d in r['dates']))

    def test_earliest_second_week_teaching_conflict_and_overlapping_modules(self):
        value = fixture('APM_L4')
        teaching = [{'start':'2027-03-03T10:30:00+00:00','end':'2027-03-03T11:30:00+00:00'}]
        result = plan(value, {'progress':{'key':'2','time':'11:00'}},teaching)
        self.assertEqual(result['preferences']['progress:a:1']['date'],'2027-03-10')
        value['deliveries'].append({**value['deliveries'][0],'academicModuleId':'b','id':'other'})
        result = plan(value, {'progress':{'key':'2','time':'11:00'}})
        self.assertEqual({v['date'] for k,v in result['preferences'].items() if k.endswith(':1')},{'2027-03-03','2027-03-10'})
        value['deliveries'].append({**value['deliveries'][0],'academicModuleId':'c','id':'third'})
        result = plan(value, {'progress':{'key':'2','time':'11:00'}})
        self.assertFalse(result['complete']); self.assertTrue(result['issues'][0]['alternativeTimes'])
        exceptions={i['id']:'13:00' for i in result['issues']}
        approved = plan(value, {'progress':{'key':'2','time':'11:00','exceptions':exceptions}})
        self.assertTrue(approved['complete']); self.assertEqual(sum(v['timeException'] for v in approved['preferences'].values()),2)

    def test_mcm_and_pr_conflicts_together_and_no_automatic_time_change(self):
        value = fixture('PCP_L6')
        rows = requirements(value, NOW.date())[0]
        # Last-month patterns avoid the terminal next-month boundary.
        result = plan(value, {'coaching':{'key':'last:2','time':'11:00'},'progress':{'key':'2','time':'11:00'}})
        self.assertTrue(result['complete'])
        self.assertTrue(all(v['time']=='11:00' for v in result['preferences'].values()))
        windows = [r for r in rows if r['type']=='progress']
        availability = {r['id']: {d:[] for d in r['dates']} for r in windows}
        opts=recurring_options(windows,availability,{},'project')
        self.assertTrue(all(o['disabled']==(o['weekday'] not in (2,3,4)) for o in opts['progress']))
        self.assertTrue(all(t['coverage']==0 for o in opts['progress'] for t in o['times']))

    def test_joint_solver_reserves_the_only_date_for_the_less_flexible_review(self):
        value=fixture('PCP_L6')
        value['deliveries'].append({**value['deliveries'][0],'academicModuleId':'b','id':'other'})
        teaching=[{'start':'2027-03-10T12:00:00+00:00','end':'2027-03-10T13:00:00+00:00'}]
        result=plan(value, {'progress':{'key':'2','time':'11:00','exceptions':{'progress:b:1':'11:30'}}}, teaching)
        self.assertTrue(result['complete'])
        self.assertEqual(result['preferences']['progress:b:1']['date'],'2027-03-03')
        self.assertEqual(result['preferences']['progress:a:1']['date'],'2027-03-10')

    def test_marketing_nonexistent_days_never_clamp_and_day_25_not_in_leap_feb_issue(self):
        result = plan(fixture(), {'coaching':{'key':'31','time':'10:00'}})
        self.assertFalse(result['complete']); self.assertNotIn('coaching:2027-02',result['preferences'])
        self.assertFalse(plan(fixture(), {'coaching':{'key':'25','time':'10:00'}})['complete'])  # Legacy weekends need explicit alternatives.
        self.assertTrue(plan(fixture(), {'coaching':{'key':'weekday:3:2027-02-25','time':'10:00'}})['complete'])

    def test_dst_actual_start_and_duration_and_missing_times_are_not_invented(self):
        result = plan(fixture(), {'coaching':{'key':'25','time':'10:00'}}, [{'date':'2027-02-25','start':None,'end':None,'timeVerified':False}])
        winter=result['preferences']['coaching:2027-02'];summer=result['preferences']['coaching:2027-06']
        self.assertTrue(winter['start'].endswith('+00:00'));self.assertTrue(summer['start'].endswith('+01:00'))
        self.assertEqual(datetime.fromisoformat(summer['end'])-datetime.fromisoformat(summer['start']),timedelta(minutes=50))
        self.assertFalse(any(v.get('verified') for v in result['preferences'].values()))


# These legacy JSON-storage fixtures intentionally use synthetic IDs rather than
# learner/FK records. Normalized persistence is covered by test_occurrences.
@override_settings(PERSONAL_CALENDAR_OCCURRENCE_STORAGE=False)
class RecurringPersistenceTests(TestCase):
    def test_marketing_snapshot_and_edit_context_do_not_change_with_project_rule_version(self):
        for programme in ('ME_L4', 'MM_L6'):
            self.value = fixture(programme)
            with patch('personal_calendar.recurring.VERSION', 3):
                before = service.build('apprenticeship', 5)
            after = service.build('apprenticeship', 5)
            self.assertEqual(after['contextKey'], before['contextKey'])
            self.assertEqual(after['snapshot'], before['snapshot'])

    def test_old_tuesday_preferences_require_review_without_moving_or_writing_on_read(self):
        for learner_id, programme in enumerate(('PCP_L6', 'APM_L4'), start=5):
            self.value = fixture(programme)
            with patch('personal_calendar.recurring.PROJECT_MEETING_WEEKDAYS', (1, 2, 3)), patch('personal_calendar.recurring.VERSION', 3):
                before = self.save({'coaching': {'key': 'last:1', 'time': '11:00'},
                                    'progress': {'key': '1', 'time': '13:00'}}, learner_id=learner_id)
            stored = LearningCalendar.objects.get(learner_id=learner_id)
            old = deepcopy(stored.preferences)
            old['progress:a:1']['status'] = 'confirmed'
            old['progress:a:1']['externalEventId'] = 'existing-booking'
            stored.preferences = old
            stored.save(update_fields=['preferences'])
            revision_count = LearningCalendarRevision.objects.count()
            current = service.build('apprenticeship', learner_id)
            self.assertEqual(current['preferences']['coaching:2027-02']['date'], old['coaching:2027-02']['date'])
            self.assertEqual(current['preferences']['coaching:2027-02']['status'], 'needs_rescheduling')
            self.assertEqual(current['preferences']['progress:a:1'], old['progress:a:1'])
            self.assertTrue(current['recurringIssues'])
            self.assertNotEqual(current['contextKey'], before['contextKey'])
            stored.refresh_from_db()
            self.assertEqual(stored.preferences, old)
            self.assertEqual(LearningCalendarRevision.objects.count(), revision_count)

    def setUp(self):
        self.value=fixture()
        for mocked in [patch('personal_calendar.academic.resolve',side_effect=lambda *a,**k:deepcopy(self.value)),
                       patch('personal_calendar.sessions.project',return_value=([],[],[],'sessions')),
                       patch('personal_calendar.service.timezone.now',return_value=NOW)]:
            mocked.start();self.addCleanup(mocked.stop)

    def save(self, raw, data=None, learner_id=5):
        data=data or service.build('apprenticeship',learner_id)
        return service.save('apprenticeship',learner_id,{'action':'save_recurring','revision':data['revision'],'contextKey':data['contextKey'],'recurring':raw},'learner')

    def test_persistence_no_coach_required_no_network_and_idempotence(self):
        self.value['coach']={}
        spec={'coaching':{'key':'weekday:3:2027-02-25','time':'10:00'},'progress':{'key':'1','time':'11:00'}}
        current=self.save(spec)
        self.assertTrue(current['preferencesComplete']);self.assertEqual(len(current['preferences']),13)
        self.assertEqual(service.build('apprenticeship',5)['preferences'],current['preferences'])
        self.assertEqual(self.save(spec)['revision'],current['revision'])
        self.assertEqual(LearningCalendarRevision.objects.count(),1)

    def test_immediate_save_revalidation_atomic_and_preview_writes_nothing(self):
        data=service.build('apprenticeship',5)
        spec={'coaching':{'key':'weekday:3:2027-02-25','time':'10:00'}}
        self.assertTrue(service.preview(data,spec)['complete'])
        self.assertEqual(LearningCalendar.objects.count(),0)
        teaching=[{'start':'2027-02-25T10:00:00+00:00','end':'2027-02-25T12:00:00+00:00'}]
        with patch('personal_calendar.sessions.project',return_value=(teaching,[],[],'new')):
            with self.assertRaises(service.CalendarConflict):self.save(spec,data)
            with self.assertRaises(ValueError):self.save(spec)
        self.assertEqual(LearningCalendar.objects.count(),0)

    def test_programme_change_retains_history_flags_invalid_without_moving(self):
        before=self.save({'coaching':{'key':'weekday:3:2027-02-25','time':'10:00'},'progress':{'key':'0','time':'11:00'}})
        old=deepcopy(before['preferences'])
        self.value.update(confirmedProgrammeId='PCP_L6',fingerprint='programme-changed')
        after=service.build('apprenticeship',5)
        self.assertEqual(after['schedulingRules']['category'],'project')
        self.assertEqual(after['preferences']['coaching:2027-02']['date'],old['coaching:2027-02']['date'])
        self.assertEqual(after['preferences']['progress:a:1']['status'],'needs_rescheduling')
        self.assertTrue(after['scheduleUpdated']);self.assertTrue(after['recurringIssues'])
        self.assertEqual(LearningCalendarRevision.objects.first().preferences,old)

    def test_academic_change_adds_reviews_under_saved_rule_preserves_unaffected(self):
        before=self.save({'progress':{'key':'1','time':'11:00'}})
        self.value['deliveries'].append({**self.value['deliveries'][0],'academicModuleId':'b','id':'alternative','start':'2027-06-01','end':'2027-10-31'})
        self.value['fingerprint']='changed-pathway-or-rpl'
        after=service.build('apprenticeship',5)
        self.assertEqual(after['preferences']['progress:a:1'],before['preferences']['progress:a:1'])
        self.assertEqual(after['preferences']['progress:b:1']['date'],'2027-07-06')
        self.assertEqual(after['preferences']['progress:b:2']['date'],'2027-09-07')
        self.assertTrue(after['scheduleUpdated'])

    def test_confirmed_meetings_and_legacy_individual_evidence_are_protected(self):
        initial=service.build('apprenticeship',5)
        start,end=local_interval('2027-02-20','10:00',30)
        old={'coaching:2027-02':{'date':'2027-02-20','time':'10:00','start':start.isoformat(),'end':end.isoformat(),'externalEventId':'existing','status':'confirmed'}}
        LearningCalendar.objects.create(learner_kind='apprenticeship',learner_id=5,academic_fingerprint=initial['academicFingerprint'],academic_snapshot=initial['snapshot'],preferences=old)
        saved=self.save({'coaching':{'key':'weekday:3:2027-03-25','time':'10:00'}})
        self.assertEqual(saved['preferences']['coaching:2027-02'],old['coaching:2027-02'])
        self.assertTrue(next(e for e in saved['events'] if e['id']=='coaching:2027-02')['booked'])
        self.assertEqual(LearningCalendarRevision.objects.count(),1)

    def test_legacy_invalid_preference_is_flagged_not_moved_and_not_inferred(self):
        initial=service.build('apprenticeship',5)
        start,end=local_interval('2027-03-19','10:00',30)
        old={'coaching:2027-03':{'date':'2027-03-19','time':'10:00','start':start.isoformat(),'end':end.isoformat(),'status':'unverified_preference'}}
        legacy_snapshot={k:v for k,v in initial['snapshot'].items() if k not in ('confirmedProgrammeId','schedulingRules','_recurringPreferences')}
        calendar=LearningCalendar.objects.create(learner_kind='apprenticeship',learner_id=5,academic_fingerprint='legacy',academic_snapshot=legacy_snapshot,preferences=old,monthly_day=19,monthly_time='10:00')
        LearningCalendarRevision.objects.create(calendar=calendar,number=1,academic_snapshot=calendar.academic_snapshot,preferences=deepcopy(old),actor='legacy',summary={})
        current=service.build('apprenticeship',5)
        self.assertEqual(current['preferences']['coaching:2027-03']['status'],'needs_rescheduling')
        self.assertEqual(current['preferences']['coaching:2027-03']['date'],'2027-03-19')
        self.assertFalse(current['recurringPreferences']);self.assertTrue(current['scheduleUpdated'])
        saved=self.save({'coaching':{'key':'weekday:3:2027-02-25','time':'10:00'}})
        self.assertEqual(saved['preferences']['coaching:2027-03']['date'],'2027-03-25')
        self.assertEqual(LearningCalendarRevision.objects.first().preferences,old)
        with self.assertRaises(ValueError):
            service.save('apprenticeship',5,{'action':'save','revision':saved['revision'],'contextKey':saved['contextKey'],'preferences':{}},'legacy-client')

    def test_legacy_weekend_is_flagged_without_moving_or_writing_on_read(self):
        current=service.build('apprenticeship',5)
        start,end=local_interval('2027-03-20','10:00',50)
        old={'coaching:2027-03':{'date':'2027-03-20','time':'10:00','start':start.isoformat(),'end':end.isoformat(),'status':'unverified_preference'}}
        calendar=LearningCalendar.objects.create(learner_kind='apprenticeship',learner_id=5,academic_snapshot=current['snapshot'],preferences=old)
        result=service.build('apprenticeship',5)
        self.assertEqual(result['preferences']['coaching:2027-03']['date'],'2027-03-20')
        self.assertEqual(result['preferences']['coaching:2027-03']['status'],'needs_rescheduling')
        calendar.refresh_from_db();self.assertEqual(calendar.preferences,old)
