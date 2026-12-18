"""Isolated calendar tests. All network connections are blocked by CalendarRunner."""
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone as tz
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.db import connection
from django.test import TestCase, SimpleTestCase, RequestFactory, override_settings
from django.test.utils import CaptureQueriesContext

from . import academic, service, sessions, session_source, views
from .availability import MockAvailability, overlaps
from .models import LearningCalendar, LearningCalendarRevision, ProgrammeSessionSnapshot
from .policy import UK, local_interval
from .requirements import requirements, coaching_period
from .scheduling import options, monthly_options, reconcile

NOW = datetime(2027, 1, 1, 8, tzinfo=UK)


def schedule():
    return {'status': 'provisional', 'programmeId': 'synthetic', 'confirmedProgrammeId': 'ME_L4', 'programmeName': 'Synthetic programme',
        'meetingBasis': {'screeningReady': True, 'hasPotentialPriorLearning': False, 'proposalComplete': True},
        'period': {'start': '2027-01-15', 'end': '2027-04-30'}, 'coach': {'name': 'Test Coach', 'email': 'coach@example.invalid'},
        'templates': {'coaching': {'id': 'real-coaching-template'}, 'progress': {'id': 'real-progress-template'}},
        'deliveries': [{'id': 'delivery-a', 'academicModuleId': 'a', 'name': 'Test module', 'start': '2027-01-15', 'end': '2027-04-30'}],
        'originalDeliveries': [], 'contingentDeliveries': [], 'issues': [], 'fingerprint': 'original'}


class RulesTests(SimpleTestCase):
    def test_no_ppl_coaching_uses_original_home_training_period(self):
        value = schedule(); value['period'] = {'start': '2027-01-15', 'end': '2028-01-31'}
        value['deliveries'][0].update(start='2027-02-01', end='2027-06-20')
        before = deepcopy(value)
        monthly = [row for row in requirements(value, NOW.date())[0] if row['type'] == 'coaching']
        self.assertEqual(len(monthly), 13)
        self.assertEqual(monthly[0]['month'], '2027-01'); self.assertEqual(monthly[-1]['month'], '2028-01')
        self.assertTrue(all('2027-01-15' <= day <= '2028-01-31' and int(day[-2:]) >= 20 for row in monthly for day in row['dates']))
        self.assertEqual(coaching_period(value), value['period'])
        self.assertEqual(value, before)

    def test_coaching_ignores_omitted_home_and_unselected_alternative_deliveries(self):
        value = schedule(); value['period']['end'] = '2028-01-31'
        value['meetingBasis']['hasPotentialPriorLearning'] = True
        value['originalDeliveries'] = [deepcopy(value['deliveries'][0])]
        value['contingentDeliveries'] = [deepcopy(value['deliveries'][0])]
        value['deliveries'][0].update(start='2027-06-27', end='2027-09-30')
        for status in ('provisional', 'approved'):
            with self.subTest(status=status):
                value['status'] = status
                rows = [row for row in requirements(value, NOW.date())[0] if row['type'] == 'coaching']
                self.assertEqual(rows[0]['dates'], [f'2027-06-{day}' for day in range(27, 31)])
                self.assertEqual(len(rows), 4)

    def test_coaching_missing_current_deliveries_never_falls_back_to_home_cohort(self):
        value = schedule(); value['originalDeliveries'] = deepcopy(value['deliveries']); value['deliveries'] = []
        self.assertFalse(any(row['type'] == 'coaching' for row in requirements(value, NOW.date())[0]))
        self.assertIn('learning_deliveries_unavailable', [row['code'] for row in requirements(value, NOW.date())[2]])
        value['status'] = 'approved'
        self.assertFalse(any(row['type'] == 'coaching' for row in requirements(value, NOW.date())[0]))
        self.assertNotIn('learning_deliveries_unavailable', [row['code'] for row in requirements(value, NOW.date())[2]])

    def test_coaching_uses_earliest_current_delivery_and_bounds_last_month(self):
        value = schedule(); value['period']['end'] = '2027-05-25'
        value['meetingBasis']['hasPotentialPriorLearning'] = True
        value['deliveries'][0]['end'] = '2027-05-25'
        value['deliveries'][0]['start'] = '2027-04-28'
        value['deliveries'].append({**value['deliveries'][0], 'id': 'earlier', 'academicModuleId': 'b', 'start': '2027-03-29'})
        rows = [row for row in requirements(value, NOW.date())[0] if row['type'] == 'coaching']
        self.assertEqual(rows[0]['dates'], ['2027-03-29', '2027-03-30', '2027-03-31'])
        self.assertEqual(rows[-1]['dates'], [f'2027-05-{day}' for day in range(20,26)])
        self.assertEqual(coaching_period(value)['start'], '2027-03-29')

    def test_fixed_and_unverified_alternative_reviews_use_actual_calendar_months(self):
        value = schedule(); value['period']['end'] = '2028-01-31'
        fixed = {**value['deliveries'][0], 'name': 'Planning', 'start': '2027-02-01', 'end': '2027-06-20'}
        alternative = {**fixed, 'id': 'alternative', 'academicModuleId': 'technology', 'name': 'Technology',
            'start': '2027-06-10', 'end': '2027-09-15', 'equivalencePending': True}
        value.update(deliveries=[fixed, alternative], contingentDeliveries=[{**alternative, 'id': 'social', 'academicModuleId': 'social'}])
        required, contingent, _ = requirements(value, NOW.date())
        reviews = [row for row in required if row['type'] == 'progress']
        self.assertEqual([(row['calendarDates'][0], row['calendarDates'][-1]) for row in reviews],
            [('2027-03-01', '2027-03-14'), ('2027-05-01', '2027-05-14'), ('2027-07-01', '2027-07-14'), ('2027-09-01', '2027-09-14')])
        self.assertTrue(all(row['equivalencePending'] for row in reviews if row['deliveryId'] == 'alternative'))
        self.assertEqual(len(contingent), 2)
        self.assertTrue(all(not row['required'] for row in contingent))

    def test_months_days_and_progress_windows_use_delivery_start_not_proposal_order(self):
        required, _, _ = requirements(schedule(), NOW.date())
        coaching = [r for r in required if r['type'] == 'coaching']
        self.assertEqual(len(coaching), 4)
        self.assertTrue(all(int(d[-2:]) >= 20 for r in coaching for d in r['dates']))
        reviews = [r for r in required if r['type'] == 'progress']
        self.assertEqual(reviews[0]['calendarDates'], [f'2027-02-{d:02}' for d in range(1, 15)])
        self.assertTrue(all(date.fromisoformat(day).weekday()<5 for day in reviews[0]['dates']))
        self.assertEqual(reviews[1]['dates'][0], '2027-04-01')
        availability = {r['id']: options(r, [], [], {}, now=NOW) for r in required}
        days = {r['day']: r for r in monthly_options(required, availability)}
        self.assertTrue(days[31]['disabled']); self.assertTrue(days[29]['disabled'])
        self.assertEqual(days[25]['status'], 'unavailable')  # Legacy calendar-day projection includes weekend months.

    def test_partial_end_month_without_structural_dates_is_not_bookable(self):
        value = schedule(); value['period']['end'] = '2027-04-10'
        required, _, issues = requirements(value, NOW.date())
        self.assertNotIn('coaching:2027-04', {r['id'] for r in required})
        self.assertNotIn('monthly_date_exception', [i['code'] for i in issues])

    def test_short_module_invalid_future_review_window_requires_staff(self):
        value = schedule(); value['deliveries'][0]['end'] = '2027-01-30'
        required, _, issues = requirements(value, NOW.date())
        self.assertEqual(len([r for r in required if r['type'] == 'progress']), 2)
        self.assertIn('review_window_exception', [i['code'] for i in issues])

    def test_alternative_delivery_changes_windows_but_keeps_academic_requirement_identity(self):
        value = schedule(); original = requirements(value, NOW.date())[0]
        value['deliveries'][0].update(id='alternative', start='2027-02-10', end='2027-07-01')
        value['period']['end']='2027-07-01'; value['meetingBasis']['hasPotentialPriorLearning']=True
        updated = requirements(value, NOW.date())[0]
        self.assertEqual({r['id'] for r in original if r['type'] == 'progress'}, {r['id'] for r in updated if r['type'] == 'progress'})
        self.assertNotIn('coaching:2027-01', {row['id'] for row in updated})
        self.assertEqual(next(r for r in updated if r['type'] == 'progress')['dates'][0], '2027-03-01')

    def test_potential_prior_learning_contingent_reviews_are_not_required(self):
        value = schedule(); value['contingentDeliveries'] = deepcopy(value['deliveries'])
        value['deliveries'][0]['academicModuleId']='remaining'
        required, contingent, _ = requirements(value, NOW.date())
        self.assertFalse(any(r.get('moduleId') == 'a' for r in required))
        self.assertEqual(len(contingent), 2); self.assertTrue(all(not r['required'] for r in contingent))

    def test_different_verified_times_and_common_verified_time_are_distinct(self):
        required = [r for r in requirements(schedule(), NOW.date())[0] if r['type'] == 'coaching'][:2]
        availability = {r['id']: {next(d for d in r['dates'] if d.endswith('-25')): [{'time': '09:00' if i == 0 else '10:00', 'verified': True, 'compatibleWithOriginal': True}]}
                        for i, r in enumerate(required)}
        self.assertEqual(next(d for d in monthly_options(required, availability) if d['day'] == 25)['status'], 'amber')
        for row in availability.values():
            row[next(iter(row))][0]['time'] = '09:00'
        self.assertEqual(next(d for d in monthly_options(required, availability) if d['day'] == 25)['status'], 'green')

    def test_full_interval_conflicts_and_original_proposed_compatibility(self):
        item = requirements(schedule(), NOW.date())[0][0]
        teaching = [{'start': '2027-01-25T09:15:00+00:00', 'end': '2027-01-25T09:45:00+00:00'}]
        choices = options(item, teaching, [], {}, now=NOW)['2027-01-25']
        self.assertNotIn('09:00', [c['time'] for c in choices]); self.assertNotIn('09:30', [c['time'] for c in choices])
        alternative = options(item, [], teaching, {}, now=NOW)['2027-01-25']
        self.assertFalse(next(c for c in alternative if c['time'] == '09:00')['compatibleWithOriginal'])
        self.assertTrue(overlaps(datetime.fromisoformat(teaching[0]['start']), datetime.fromisoformat(teaching[0]['end']), teaching))

    def test_uk_dst_and_ambiguous_times(self):
        winter, _ = local_interval('2027-01-20', '10:00', 30)
        summer, _ = local_interval('2027-06-20', '10:00', 30)
        self.assertEqual(winter.utcoffset(), timedelta()); self.assertEqual(summer.utcoffset(), timedelta(hours=1))
        for day in ('2027-03-28', '2027-10-31'):
            with self.assertRaises(ValueError): local_interval(day, '01:30', 30)

    def test_entire_meeting_must_fit_the_configured_candidate_time_window(self):
        review = next(r for r in requirements(schedule(), NOW.date())[0] if r['type'] == 'progress')
        choices = options(review, [], [], {}, now=NOW)['2027-02-01']
        self.assertIn('16:00', [c['time'] for c in choices])
        self.assertNotIn('16:30', [c['time'] for c in choices])

    def test_partial_conflict_reconciliation_preserves_history_and_unaffected(self):
        required = requirements(schedule(), NOW.date())[0]
        current = {r['id']: r for r in required}
        def pref(day, clock='10:00'):
            start, end = local_interval(day, clock, 30)
            return {'date': day, 'time': clock, 'start': start.isoformat(), 'end': end.isoformat(), 'status': 'unverified_preference'}
        previous = {'coaching:2027-01': pref('2027-01-25'), 'coaching:2027-02': pref('2027-02-25'),
                    'removed-future': pref('2027-03-25'), 'past': pref('2026-12-20')}
        teaching = [{'start': '2027-01-25T10:15:00+00:00', 'end': '2027-01-25T11:15:00+00:00'}]
        updated, summary = reconcile(previous, required, teaching, now=NOW)
        self.assertEqual(updated['coaching:2027-01']['status'], 'needs_rescheduling')
        self.assertEqual(updated['coaching:2027-02']['time'], previous['coaching:2027-02']['time'])
        self.assertEqual(updated['past']['status'], 'historical'); self.assertEqual(updated['removed-future']['status'], 'superseded')
        self.assertIn('coaching:2027-02', summary['preserved'])
        self.assertEqual(reconcile(updated, required, teaching, now=NOW)[0], updated)


class StorageTests(TestCase):
    def setUp(self):
        self.value = schedule()
        self.patches = [patch('personal_calendar.academic.resolve', side_effect=lambda *a, **k: deepcopy(self.value)),
                        patch('personal_calendar.sessions.project', return_value=([], [], [], 'sessions-1')),
                        patch('personal_calendar.service.timezone.now', return_value=NOW),
                        patch('personal_calendar.scheduling.datetime', wraps=datetime)]
        for item in self.patches: item.start(); self.addCleanup(item.stop)
        # options() uses the real current date only if now is omitted by save().
        self.clock = patch('personal_calendar.scheduling.options', wraps=options)

    def payload(self, data, preferences=None):
        if preferences is None:
            preferences = {'coaching:2027-01': {'date': '2027-01-25', 'time': '10:00'}}
        return {'revision': data['revision'], 'contextKey': data['contextKey'], 'action': 'save',
                'monthlyDay': 25, 'monthlyTime': '10:00', 'preferences': preferences}

    def test_save_only_calendar_rows_idempotence_history_and_stale_guard(self):
        initial = service.build('apprenticeship', 5)
        self.assertEqual(initial['revision'], 0)
        saved = service.save('apprenticeship', 5, self.payload(initial), 'learner-5')
        self.assertEqual(saved['revision'], 1)
        self.assertEqual(LearningCalendarRevision.objects.count(), 1)
        again = service.save('apprenticeship', 5, self.payload(saved), 'learner-5')
        self.assertEqual(again['revision'], 1)
        with self.assertRaises(service.CalendarConflict): service.save('apprenticeship', 5, self.payload(initial), 'learner-5')
        self.value['fingerprint'] = 'new-decision'; self.value['deliveries'][0]['start'] = '2027-02-01'
        with self.assertRaises(service.CalendarConflict): service.save('apprenticeship', 5, self.payload(saved), 'learner-5')
        self.assertEqual(LearningCalendar.objects.get().revision, 1)

    def test_unknown_assignments_or_report_fields_cannot_be_written(self):
        payload = self.payload(service.build('apprenticeship', 5)); payload['moduleAssignments'] = []
        with self.assertRaises(ValueError): service.save('apprenticeship', 5, payload, '5')
        self.assertEqual(LearningCalendar.objects.count(), 0)

    def test_dates_outside_window_or_recurring_day_rejected(self):
        initial = service.build('apprenticeship', 5)
        for day in ('2027-01-19', '2027-01-31'):
            with self.assertRaises(ValueError): service.save('apprenticeship', 5, self.payload(initial, {'coaching:2027-01': {'date': day, 'time': '10:00'}}), '5')

    def test_new_preferences_full_overlap_rejected_atomically(self):
        self.value['deliveries'].append({**self.value['deliveries'][0], 'academicModuleId': 'b', 'id': 'delivery-b'})
        data = service.build('apprenticeship', 5)
        choices = {'progress:a:1': {'date': '2027-02-01', 'time': '09:00'},
                   'progress:b:1': {'date': '2027-02-01', 'time': '09:30'}}
        with self.assertRaisesRegex(ValueError, 'overlap'): service.save('apprenticeship', 5, self.payload(data, choices), '5')
        self.assertEqual(LearningCalendar.objects.count(), 0)

    def test_two_existing_reviews_can_swap_times_without_conflicting_with_old_preferences(self):
        self.value['deliveries'].append({**self.value['deliveries'][0], 'academicModuleId': 'b', 'id': 'delivery-b'})
        data = service.build('apprenticeship', 5)
        choices = {'progress:a:1': {'date': '2027-02-01', 'time': '09:00'},
                   'progress:b:1': {'date': '2027-02-01', 'time': '10:00'}}
        saved = service.save('apprenticeship', 5, self.payload(data, choices), '5')
        swapped = {key: {**value, 'time': '10:00' if value['time'] == '09:00' else '09:00'} for key, value in choices.items()}
        updated = service.save('apprenticeship', 5, self.payload(saved, swapped), '5')
        self.assertEqual(updated['preferences']['progress:a:1']['time'], '10:00')
        self.assertEqual(updated['preferences']['progress:b:1']['time'], '09:00')
        self.assertEqual(LearningCalendarRevision.objects.count(), 2)

    def test_missing_sessions_never_produce_fake_teaching_or_verified_availability(self):
        with patch('personal_calendar.sessions.project', return_value=([], [], [{'code': 'actual_sessions_unavailable', 'message': 'Unavailable'}], '')):
            data = service.build('apprenticeship', 5, provider=MockAvailability())
        self.assertFalse(data['events']); self.assertFalse(data['sessionCoverageComplete'])
        self.assertTrue(all(day['status'] != 'green' for day in data['monthlyDays']))

    def test_applied_amended_decision_reconciles_own_preferences_once_and_keeps_history(self):
        saved = service.save('apprenticeship', 5, self.payload(service.build('apprenticeship', 5)), '5')
        self.value.update(status='approved', fingerprint='applied-amendment', report={'id': 9, 'version': 2})
        self.value['deliveries'][0]['id'] = 'new-assigned-delivery'
        updated = service.build('apprenticeship', 5)
        self.assertTrue(updated['scheduleUpdated'])
        body = {'action': 'reconcile', 'revision': updated['revision'], 'contextKey': updated['contextKey']}
        reconciled = service.save('apprenticeship', 5, body, '5')
        self.assertEqual(reconciled['preferences']['coaching:2027-01']['time'], '10:00')
        self.assertEqual(LearningCalendarRevision.objects.count(), 2)
        self.assertEqual(LearningCalendarRevision.objects.first().academic_snapshot['status'], 'provisional')
        service.save('apprenticeship', 5, {**body, 'revision': reconciled['revision']}, '5')
        self.assertEqual(LearningCalendarRevision.objects.count(), 2)

    def test_decision_changes_during_save_roll_back_calendar_only_transaction(self):
        initial = service.build('apprenticeship', 5)
        newer = {**self.value, 'fingerprint': 'concurrent-academic-change'}
        with patch('personal_calendar.academic.resolve', side_effect=[deepcopy(self.value), newer]):
            with self.assertRaises(service.CalendarConflict): service.save('apprenticeship', 5, self.payload(initial), '5')
        self.assertEqual(LearningCalendar.objects.count(), 0); self.assertEqual(LearningCalendarRevision.objects.count(), 0)

    def test_notification_persists_after_reconcile_reload_and_completed_preferences_until_acknowledged(self):
        self.value['period']['end'] = '2027-12-31'
        initial = service.build('apprenticeship', 5)
        saved = service.save('apprenticeship', 5, self.payload(initial), '5')
        self.value['deliveries'].append({**self.value['deliveries'][0], 'id': 'restored', 'academicModuleId': 'restored',
            'name': 'Restored subject', 'start': '2027-02-01', 'end': '2027-06-30'})
        self.value.update(status='approved', fingerprint='approved-restoration')
        changed = service.build('apprenticeship', 5)
        self.assertTrue(changed['scheduleUpdated'])
        self.assertEqual(len(changed['scheduleNotification']['additionalReviews']), 2)
        notice_id = changed['scheduleNotification']['id']
        reconciled = service.save('apprenticeship', 5, {'action': 'reconcile', 'revision': changed['revision'], 'contextKey': changed['contextKey']}, '5')
        self.assertTrue(reconciled['scheduleUpdated'])
        self.assertEqual(service.build('apprenticeship', 5)['scheduleNotification']['id'], notice_id)
        first = next(item for item in reconciled['requirements'] if item['type']=='coaching')
        anchor = next(day for day in first['dates'] if date.fromisoformat(day).weekday()==0)
        completed = service.save('apprenticeship', 5, {'action':'save_recurring','revision':reconciled['revision'],
            'contextKey':reconciled['contextKey'],'recurring':{'coaching':{'key':f'weekday:0:{anchor}','time':'13:00'},
                'progress':{'key':'1','time':'13:00'}}}, '5')
        self.assertTrue(completed['preferencesComplete'])
        self.assertTrue(completed['scheduleUpdated'])
        acknowledged = service.save('apprenticeship', 5, {'action': 'acknowledge_update', 'revision': completed['revision'], 'contextKey': completed['contextKey']}, '5')
        self.assertFalse(acknowledged['scheduleUpdated'])
        self.assertFalse(service.build('apprenticeship', 5)['scheduleUpdated'])
        self.assertEqual(acknowledged['preferences'], completed['preferences'])
        count = LearningCalendarRevision.objects.count()
        service.save('apprenticeship', 5, {'action': 'acknowledge_update', 'revision': acknowledged['revision'], 'contextKey': acknowledged['contextKey']}, '5')
        self.assertEqual(LearningCalendarRevision.objects.count(), count)

    def test_changed_delivery_revalidates_review_and_keeps_unaffected_monthly_preference(self):
        self.value['period']['end'] = '2027-12-31'
        initial = service.build('apprenticeship', 5)
        choices = {'coaching:2027-03': {'date': '2027-03-25', 'time': '13:00'},
                   'progress:a:1': {'date': '2027-02-01', 'time': '13:00'}}
        saved = service.save('apprenticeship', 5, self.payload(initial, choices), '5')
        self.value['deliveries'][0].update(id='new-delivery', start='2027-02-10', end='2027-07-01')
        self.value['fingerprint'] = 'changed-selection'
        changed = service.build('apprenticeship', 5)
        self.assertEqual(changed['preferences']['progress:a:1']['status'], 'needs_rescheduling')
        self.assertEqual(changed['preferences']['coaching:2027-03']['status'], 'unverified_preference')
        self.assertEqual(changed['scheduleNotification']['rescheduling'][0]['id'], 'progress:a:1')
        self.assertEqual(next(row for row in changed['requirements'] if row['id'] == 'progress:a:1')['dates'][0], '2027-03-01')
        service.save('apprenticeship', 5, {'action': 'reconcile', 'revision': changed['revision'], 'contextKey': changed['contextKey']}, '5')
        self.assertTrue(service.build('apprenticeship', 5)['scheduleUpdated'])

    def test_legacy_early_coaching_is_superseded_while_valid_preferences_and_history_survive(self):
        self.value['period']['end'] = '2028-01-31'
        self.value['deliveries'][0]['start'] = '2027-02-01'
        self.value['meetingBasis']['hasPotentialPriorLearning'] = True
        initial = service.build('apprenticeship', 5)
        old = {}
        for month in ('01', '02'):
            day = f'2027-{month}-22'; start, end = local_interval(day, '11:30', 30)
            old[f'coaching:2027-{month}'] = {'date': day, 'time': '11:30', 'start': start.isoformat(), 'end': end.isoformat(),
                'status': 'unverified_preference', 'requirement': {'title': 'Legacy coaching', 'type': 'coaching'}, 'externalEventId': None}
        calendar = LearningCalendar.objects.create(learner_kind='apprenticeship', learner_id=5, academic_fingerprint='legacy-cohort-based',
            academic_snapshot=initial['snapshot'], preferences=deepcopy(old), monthly_day=22, monthly_time='11:30')
        LearningCalendarRevision.objects.create(calendar=calendar, number=1, academic_snapshot=initial['snapshot'], preferences=deepcopy(old), actor='legacy-test', summary={})
        projected = service.build('apprenticeship', 5)
        self.assertEqual(projected['preferences']['coaching:2027-01']['status'], 'superseded')
        self.assertEqual(projected['preferences']['coaching:2027-02']['status'], 'unverified_preference')
        self.assertNotIn('coaching:2027-01', {event['id'] for event in projected['events']})
        reconciled = service.save('apprenticeship', 5, {'action': 'reconcile', 'revision': projected['revision'], 'contextKey': projected['contextKey']}, 'test')
        self.assertEqual(reconciled['monthlyDay'], 22); self.assertEqual(reconciled['monthlyTime'], '11:30')
        self.assertEqual(LearningCalendarRevision.objects.first().preferences, old)
        self.assertEqual(LearningCalendar.objects.get().preferences['coaching:2027-01']['status'], 'superseded')
        service.save('apprenticeship', 5, {'action': 'reconcile', 'revision': reconciled['revision'], 'contextKey': reconciled['contextKey']}, 'test')
        self.assertEqual(LearningCalendarRevision.objects.count(), 2)

    def test_out_of_period_past_coaching_is_retained_only_as_history(self):
        start, end = local_interval('2026-12-22', '11:30', 30)
        old = {'coaching:2026-12': {'date': '2026-12-22', 'time': '11:30', 'start': start.isoformat(), 'end': end.isoformat(), 'status': 'unverified_preference'}}
        result, summary = reconcile(old, [], [], now=NOW, coaching_scope={'start': '2027-02-01', 'end': '2028-01-31'})
        self.assertEqual(result['coaching:2026-12']['status'], 'historical')
        self.assertEqual(summary['superseded'], [])


class PermissionsTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        from learner_api.models import EnrolmentUser
        EnrolmentUser.all_learners.create(id=5, learner_type='apprenticeship', programme_status='Onboarding')

    def request(self, role='learner', subject=5, learner=5, method='get'):
        request = getattr(self.factory, method)('/calendar/', data='{}', content_type='application/json') if method == 'post' else self.factory.get('/calendar/')
        request.login_account = SimpleNamespace(role=role, subject_id=subject, subject_type='learner', is_active=True)
        request._dont_enforce_csrf_checks = True
        return views.learning_calendar(request, kind='apprenticeship', learner_id=learner)

    @patch('personal_calendar.views.ready', return_value=False)
    def test_own_read_without_migration_is_safe_and_cross_learner_is_hidden(self, ready):
        self.assertEqual(self.request().status_code, 200)
        self.assertEqual(self.request(learner=6).status_code, 404)
        self.assertEqual(self.request(role='employer').status_code, 404)

    @patch('personal_calendar.views.ready', return_value=True)
    @patch('personal_calendar.views.build', return_value={'status': 'ready'})
    def test_staff_access_uses_existing_enrolment_grant(self, build, ready):
        with patch('enrolment_api.auth._accesses_of', return_value={'enrolment'}):
            self.assertEqual(self.request(role='staff').status_code, 200)
        with patch('enrolment_api.auth._accesses_of', return_value={'curriculum'}):
            self.assertEqual(self.request(role='staff').status_code, 404)

    @patch('personal_calendar.views.ready', return_value=False)
    def test_legacy_django_auth_requires_explicit_active_administrative_permission(self, ready):
        for staff,superuser,active,expected in ((False,False,True,404),(True,False,True,200),
                (False,True,True,200),(True,True,False,404)):
            request=self.factory.get('/calendar/')
            request.login_account=None
            request.user=SimpleNamespace(is_authenticated=True,is_staff=staff,is_superuser=superuser,is_active=active)
            with self.subTest(staff=staff,superuser=superuser,active=active),self.assertNumQueries(0):
                self.assertEqual(views.learning_calendar(request,kind='apprenticeship',learner_id=5).status_code,expected)

    def test_cross_learner_writes_never_reach_calendar_or_reservation_storage(self):
        for view in (views.learning_calendar,views.meeting_reservation):
            request=self.factory.post('/calendar/',data='{}',content_type='application/json')
            request.login_account=SimpleNamespace(role='learner',subject_id=5,subject_type='learner',is_active=True)
            request._dont_enforce_csrf_checks=True
            with self.assertNumQueries(0):
                self.assertEqual(view(request,kind='apprenticeship',learner_id=6).status_code,404)


class SourceTests(SimpleTestCase):
    def test_generic_django_identity_keeps_safe_static_reads_but_not_learner_or_admin_access(self):
        from enrolment_api.auth import _may_access
        request=RequestFactory().get('/health/')
        request.login_account=None
        request.user=SimpleNamespace(is_authenticated=True,is_staff=False,is_superuser=False,is_active=True)
        self.assertTrue(_may_access(request,'health',{}))
        self.assertFalse(_may_access(request,'learning_calendar',{'learner_id':5}))
        request.method='POST'
        self.assertFalse(_may_access(request,'wizard_layout',{}))

    def test_recurring_transport_preserves_legacy_details_without_mutating_the_build(self):
        source={'status':'ready','snapshot':{'teaching':[]},'_projectedPreferences':{},
            'requirements':[{'id':'coaching:2027-02','dates':['2027-02-25'],'options':{'2027-02-25':[]}}],
            'recurringOptions':{'coaching':[]},'events':[]}
        factory=RequestFactory()
        compact=views.calendar_payload(source,factory.get('/calendar/?projection=recurring'))
        detailed=views.calendar_payload(source,factory.get('/calendar/'))
        self.assertNotIn('snapshot',compact);self.assertNotIn('options',compact['requirements'][0])
        self.assertEqual(compact['requirements'][0]['dates'],['2027-02-25'])
        self.assertIn('options',detailed['requirements'][0]);self.assertIn('snapshot',detailed)
        self.assertIn('options',source['requirements'][0]);self.assertIn('_projectedPreferences',source)

    def test_calendar_has_no_direct_lms_connection(self):
        from pathlib import Path
        source = Path(session_source.__file__).read_text()
        self.assertNotIn('psycopg', source)
        self.assertNotIn('LMS_READONLY_DATABASE_URL', source)
        self.assertNotIn('read_sessions', source)


@override_settings(ENROLMENT_PROGRAMME_SOURCE='catalogue')
class AcademicTests(TestCase):
    def test_academic_read_reuses_one_scoped_assessment_without_cross_request_cache(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from personal_calendar import academic
        from programme_suitability.your_modules import learner_data
        from programme_suitability.your_modules_proposal import context
        with patch('personal_calendar.academic.learner_data', learner_data), patch('personal_calendar.academic.context', context), CaptureQueriesContext(connection) as reads:
            first = academic.resolve('apprenticeship', self.source.pk, today=NOW.date())
        assessment_queries = [q['sql'] for q in reads if 'FROM "programme_suitability_assessments"' in q['sql']]
        self.assertEqual(len(assessment_queries), 1)
        self.assertNotIn('"history"', assessment_queries[0].split(' FROM ')[0])
        with patch('personal_calendar.academic.learner_data', learner_data), patch('personal_calendar.academic.context', context), CaptureQueriesContext(connection) as again:
            second = academic.resolve('apprenticeship', self.source.pk, today=NOW.date())
        self.assertEqual(first, second)
        self.assertEqual(sum('FROM "programme_suitability_assessments"' in q['sql'] for q in again), 1)
        self.row.refresh_from_db()
        with self.assertRaises(ValueError):
            learner_data('apprenticeship', self.source.pk+1, require_layout=False, assessment=self.row)

    databases = {'default', 'enrolment'}
    # Arrange isolated real reports with the EXISTING workflow, never reproduce
    # assignment logic in the calendar. Reuse test fixture helpers only.
    from programme_suitability import test_approved_plan as fixture_module
    make_cohort = fixture_module.ApprovedPlanTests.make_cohort
    make_group = fixture_module.ApprovedPlanTests.make_group
    make_learner = fixture_module.ApprovedPlanTests.make_learner
    verify_empty = fixture_module.ApprovedPlanTests.verify_empty
    save_report = fixture_module.ApprovedPlanTests.save
    finalise = fixture_module.ApprovedPlanTests.finalise
    reduction = fixture_module.ApprovedPlanTests.reduction

    def save(self, payload):
        return self.save_report(payload)

    def setUp(self):
        self.fixture_module.ApprovedPlanTests.setUp(self)
        from programme_suitability.your_modules import learner_data
        self.data = learner_data('apprenticeship', self.source.pk, today=NOW.date(), require_layout=False)
        self.assertEqual(self.data['status'], 'ready', self.data)
        for target, value in [('personal_calendar.academic.learner_data', self.data),
                              ('personal_calendar.academic.context', {'excludedModuleIds': [], 'fixedModuleIds': [], 'screening': {}, 'screeningReady':True})]:
            p = patch(target, return_value=value); p.start(); self.addCleanup(p.stop)

    def read_calendar(self):
        from learner_api.models import EnrolmentUser
        from programme_suitability.models import Assessment, SuitabilityRplReport, SuitabilityRplReduction
        protected = [list(model.objects.values()) for model in (Assessment, SuitabilityRplReport, SuitabilityRplReduction)]
        before = EnrolmentUser.all_learners.get(pk=self.source.pk).learning_plan
        with CaptureQueriesContext(connection) as queries:
            result = academic.resolve('apprenticeship', self.source.pk, today=NOW.date())
        self.assertTrue(all(q['sql'].lstrip().upper().startswith('SELECT') for q in queries), [q['sql'] for q in queries])
        self.assertEqual(protected, [list(model.objects.values()) for model in (Assessment, SuitabilityRplReport, SuitabilityRplReduction)])
        self.assertEqual(before, EnrolmentUser.all_learners.get(pk=self.source.pk).learning_plan)
        return result

    def test_provisional_until_existing_authoritative_application_then_original_modules(self):
        self.assertEqual(self.read_calendar()['status'], 'provisional')
        report = self.finalise()
        result = self.read_calendar()
        self.assertEqual(result['status'], 'approved'); self.assertEqual(result['report']['id'], report.pk)
        self.assertEqual(len(result['deliveries']), 2)
        self.assertEqual(self.read_calendar()['fingerprint'], result['fingerprint'])

    def test_missing_module_description_does_not_hide_approved_teaching_assignments(self):
        from learner_api.catalogue_training_plan import read as read_assignments
        self.finalise()
        canonical = read_assignments(type(self.source).all_learners.get(pk=self.source.pk))
        self.assertEqual(canonical.get('blockers'), [])
        with patch('learner_api.catalogue_training_plan.read', return_value={
            **canonical, 'blockers': [*canonical.get('blockers', []),
                {'code': 'module_description_not_recorded', 'message': 'A module description is unavailable.'}],
        }):
            result = self.read_calendar()
        self.assertEqual(result['status'], 'approved')
        self.assertEqual(len(result['deliveries']), 2)
        self.assertNotIn('pendingReason', result)

    def test_assignment_integrity_blocker_still_hides_unverified_approved_projection(self):
        from learner_api.catalogue_training_plan import read as read_assignments
        self.finalise()
        canonical = read_assignments(type(self.source).all_learners.get(pk=self.source.pk))
        with patch('learner_api.catalogue_training_plan.read', return_value={
            **canonical, 'blockers': [{'code': 'delivery_changed', 'message': 'Delivery changed.'}],
        }):
            result = self.read_calendar()
        self.assertEqual(result['status'], 'provisional')
        self.assertIn('pendingReason', result)

    def test_finalised_report_without_applied_marker_retains_provisional(self):
        self.finalise(); self.row.refresh_from_db()
        self.row.review = {**self.row.review, 'trainingPlanApproval': {'status': 'pending'}}; self.row.save()
        result = self.read_calendar(); self.assertEqual(result['status'], 'provisional')
        self.assertIn('application', result['pendingReason'])

    def test_full_exemption_uses_only_remaining_final_assignments(self):
        self.finalise([self.reduction()]); result = self.read_calendar()
        self.assertEqual(result['status'], 'approved'); self.assertEqual(len(result['deliveries']), 1)
        self.assertNotIn(str(self.second.pk), {d['academicModuleId'] for d in result['deliveries']})

    def test_partial_training_reduction_retains_delivery_without_guessing_omitted_sessions(self):
        self.finalise([self.reduction('9.99')]); result = self.read_calendar()
        self.assertEqual(result['status'], 'approved'); self.assertEqual(len(result['deliveries']), 2)
        self.assertIn('partial_reduction_sessions_pending', [i['code'] for i in result['issues']])

    def test_all_modules_exempt_is_an_explicit_approved_empty_calendar(self):
        first = self.snapshot['trainingPlan']['modules'][0]
        self.finalise([self.reduction(), {**self.reduction('138'), 'moduleId': first['moduleId']}])
        result = self.read_calendar(); self.assertEqual(result['status'], 'approved'); self.assertEqual(result['deliveries'], [])

    def test_tampered_or_missing_assignment_provenance_stays_pending(self):
        self.finalise(); self.row.refresh_from_db()
        self.row.review['trainingPlanApproval']['planHash'] = 'wrong'; self.row.save()
        self.assertEqual(self.read_calendar()['status'], 'provisional')

    def test_pinned_approved_dates_survive_current_catalogue_change(self):
        from programme_suitability.catalog_models import CatalogDelivery
        self.finalise(); before = self.read_calendar()
        delivery = CatalogDelivery.objects.get(pk=before['deliveries'][0]['id'])
        delivery.start_date = date(2028, 2, 1); delivery.save()
        after = self.read_calendar()
        self.assertEqual(after['status'], 'approved')
        self.assertEqual(after['deliveries'][0]['start'], before['deliveries'][0]['start'])

    def _local_session(self, delivery, **overrides):
        from programme_delivery_sessions.models import DeliverySession, ProgrammeScheduleSync
        from enrollment_service.lms_catalogue_source import SOURCE_BRANCH_ID
        ProgrammeScheduleSync.objects.get_or_create(programme=self.programme, defaults={'source_branch_id': SOURCE_BRANCH_ID, 'last_success_at': NOW})
        values = dict(programme=self.programme, cohort_id=delivery['cohortId'], group_id=delivery['groupId'],
            delivery_id=delivery['id'], curriculum_revision_id=delivery['revisionId'],
            source_module_id='source-module', source_key='component-one', week_id='week-one', component_id='component-one',
            week_number=1, delivery_date=date(2027, 2, 20), start_at=datetime(2027, 2, 20, 9, tzinfo=tz.utc),
            end_at=datetime(2027, 2, 20, 11, tzinfo=tz.utc), date_basis='occurrence', match_basis='explicit', status='scheduled')
        return DeliverySession.objects.create(**{**values, **overrides})

    def test_failed_local_sync_keeps_own_last_successful_snapshot(self):
        snapshot = ProgrammeSessionSnapshot.objects.create(programme=self.programme, source_branch_id='verified',
            sessions=[], coverage={}, fingerprint='keep', synced_at=NOW)
        with patch('personal_calendar.sessions._rows', side_effect=session_source.SessionsUnavailable('programme_structure_sessions_not_synced')):
            with self.assertRaises(session_source.SessionsUnavailable): sessions.sync(self.programme)
        snapshot.refresh_from_db(); self.assertEqual(snapshot.fingerprint, 'keep')

    def test_exact_delivery_group_revision_projection_excludes_unselected_sessions(self):
        import uuid
        self.finalise(); value = self.read_calendar(); selected = value['deliveries'][0]
        row = self._local_session(selected)
        self._local_session(selected, group_id=self.groups[1].pk, source_key='wrong-group')
        with CaptureQueriesContext(connection) as queries:
            teaching, _, _, _ = sessions.project(value)
        self.assertTrue(all(q['sql'].lstrip().upper().startswith('SELECT') for q in queries))
        self.assertEqual([e['id'] for e in teaching], [f'{selected["id"]}:{row.pk}'])
        value['deliveries'][0]['revisionId'] = str(uuid.uuid4())
        self.assertEqual(sessions.project(value)[0], [])
        self.assertIn('teaching_dates_incomplete', [i['code'] for i in sessions.project(value)[2]])

    def test_alternative_delivery_projection_is_exact_and_original_compatibility_is_separate(self):
        value = self.read_calendar(); selected = value['deliveries'][0]
        from programme_suitability.catalog_models import CatalogDelivery
        other = CatalogDelivery.objects.filter(module_id=selected['moduleId']).exclude(pk=selected['id']).select_related('module_revision', 'group__cohort').first()
        alternative = academic._delivery(other, selected['academicModuleId'])
        value.update(deliveries=[alternative], originalDeliveries=[selected])
        self._local_session(selected); self._local_session(alternative)
        proposed, original, issues, _ = sessions.project(value)
        self.assertEqual([e['deliveryId'] for e in proposed], [alternative['id']])
        self.assertEqual([e['deliveryId'] for e in original], [selected['id']]); self.assertFalse(issues)
        value['deliveries'] = [selected]
        self.assertEqual([e['deliveryId'] for e in sessions.project(value)[0]], [selected['id']])

    def test_date_only_missing_dates_and_duplicate_occurrence_are_safe(self):
        value = self.read_calendar(); selected = value['deliveries'][0]
        value.update(deliveries=[selected], originalDeliveries=[])
        row = self._local_session(selected, start_at=None, end_at=None, occurrence_id='one-occurrence')
        self._local_session(selected, source_key='duplicate-reference', occurrence_id='one-occurrence')
        self._local_session(selected, source_key='missing-date', delivery_date=None, start_at=None, end_at=None)
        teaching, _, issues, fingerprint = sessions.project(value)
        self.assertEqual(len(teaching), 1); self.assertEqual(teaching[0]['date'], '2027-02-20')
        self.assertIsNone(teaching[0]['start']); self.assertIsNone(teaching[0]['end'])
        self.assertFalse(teaching[0]['timeVerified'])
        self.assertIn('teaching_times_incomplete', [i['code'] for i in issues])
        self.assertFalse(overlaps(datetime(2027, 2, 20, 9, tzinfo=tz.utc), datetime(2027, 2, 20, 10, tzinfo=tz.utc), teaching))
        row.delivery_date = date(2027, 2, 21); row.save()
        self.assertNotEqual(sessions.project(value)[3], fingerprint)

    def test_local_snapshot_refresh_is_idempotent_and_not_required_for_projection(self):
        value = self.read_calendar(); selected = value['deliveries'][0]
        self._local_session(selected)
        self.assertEqual(ProgrammeSessionSnapshot.objects.count(), 0)
        self.assertTrue(sessions.project(value)[0])
        first = sessions.sync(self.programme); snapshot = ProgrammeSessionSnapshot.objects.get()
        again = sessions.sync(self.programme); snapshot.refresh_from_db()
        self.assertEqual(first['count'], again['count']); self.assertEqual(ProgrammeSessionSnapshot.objects.count(), 1)
        self.assertEqual(snapshot.coverage['source'], 'programme_structure')

    def test_http_coaching_and_progress_preferences_persist_after_reload_without_academic_writes(self):
        import json
        from programme_suitability.catalog_models import CatalogDelivery
        # Isolated test learner only. Give its existing fixture delivery a
        # sufficiently long teaching window for the month-2/month-4 rules.
        initial_delivery = self.read_calendar()['deliveries'][0]
        delivery = CatalogDelivery.objects.get(pk=initial_delivery['id'])
        delivery.end_date_override = date(2027, 8, 31)
        delivery.save()
        academic_value = self.read_calendar()
        chosen = next(item for item in academic_value['deliveries'] if item['id'] == str(delivery.pk))
        self._local_session(chosen)
        original = type(self.source).all_learners.get(pk=self.source.pk)
        home = (original.cohort, original.group, original.learning_plan)
        factory = RequestFactory()

        def request(body=None):
            req = factory.get('/calendar/') if body is None else factory.post('/calendar/', json.dumps(body), content_type='application/json')
            req.login_account = SimpleNamespace(pk=999, role='learner', subject_type='learner', subject_id=self.source.pk, is_active=True)
            req._dont_enforce_csrf_checks = True
            response = views.learning_calendar(req, kind='apprenticeship', learner_id=self.source.pk)
            self.assertEqual(response.status_code, 200, response.content[:500])
            return json.loads(response.content)

        with patch('personal_calendar.service.timezone.now', return_value=NOW):
            initial = request()
            monthly = next(item for item in initial['requirements'] if item['type'] == 'coaching')
            review = next(item for item in initial['requirements'] if item['type'] == 'progress' and item['dates'])
            choices = {monthly['id']: {'date': next(day for day in monthly['dates'] if day.endswith('-25')), 'time': '13:00'},
                       review['id']: {'date': review['dates'][0], 'time': '13:00'}}
            body = {'action': 'save', 'revision': initial['revision'], 'contextKey': initial['contextKey'],
                    'monthlyDay': 25, 'monthlyTime': '13:00', 'preferences': choices}
            saved = request(body)
            reloaded = request()
            self.assertEqual(saved['preferences'], reloaded['preferences'])
            self.assertEqual(reloaded['monthlyDay'], 25)
            self.assertEqual(reloaded['monthlyTime'], '13:00')
            self.assertTrue(all(reloaded['preferences'][key]['status'] == 'unverified_preference' for key in choices))
            self.assertTrue(all(not event.get('booked') for event in reloaded['events']))
            request({**body, 'revision': reloaded['revision'], 'contextKey': reloaded['contextKey']})
            self.assertEqual(LearningCalendar.objects.count(), 1)
            self.assertEqual(LearningCalendarRevision.objects.count(), 1)
        original.refresh_from_db()
        self.assertEqual(home, (original.cohort, original.group, original.learning_plan))

    def test_persisted_alternative_choices_refresh_sessions_and_preserve_home_cohort(self):
        from enrolment_api.models import ExtendedIlr
        from programme_suitability.catalog_models import CatalogDelivery
        value = self.read_calendar()
        original = next(item for item in value['deliveries'] if item['moduleId'] == str(self.second.pk))
        omitted = next(item for item in value['deliveries'] if item['moduleId'] != str(self.second.pk))
        cohort = self.make_cohort('Isolated alternative cohort', '2027-05-01')
        group = self.make_group(cohort, 'Isolated alternative group', 1)
        alternative = CatalogDelivery.objects.create(group=group, module=self.second,
            module_revision_id=original['revisionId'], start_date='2027-05-01', end_date_override='2027-10-31')
        alternative.refresh_from_db()
        alternative_data = academic._delivery(alternative, original['academicModuleId'])
        alternate_offering = {**next(item for item in self.data['offerings'] if item['id'] == original['id']),
            'id': str(alternative.pk), 'cohortId': str(cohort.pk), 'groupId': str(group.pk),
            'start': '2027-05-01', 'end': '2027-10-31', 'home': False}
        data = {**self.data, 'offerings': [*self.data['offerings'], alternate_offering]}
        state = {'contextKey': 'isolated-choice', 'selectionKnown': True, 'scheduleReady': True, 'screeningReady':True,
            'screening': {}, 'excludedModuleIds': [omitted['moduleId']], 'fixedModuleIds': [],
            'selectableModuleIds': [original['moduleId']]}
        self._local_session(original)
        self._local_session(alternative_data, delivery_date=date(2027, 5, 20),
            start_at=datetime(2027, 5, 20, 9, tzinfo=tz.utc), end_at=datetime(2027, 5, 20, 11, tzinfo=tz.utc))
        draft, _ = ExtendedIlr.objects.get_or_create(learner_kind='apprenticeship', learner_id=self.source.pk)
        before = (self.source.cohort, self.source.group, self.source.learning_plan)
        with patch('personal_calendar.academic.learner_data', return_value=data), patch('personal_calendar.academic.context', return_value=state):
            for selected in (original, alternative_data, original):
                draft.wizard_draft = {'yourModulesProposal': {'contextKey': state['contextKey'], 'complete': True,
                    'selections': [{'moduleId': original['academicModuleId'], 'deliveryId': selected['id']}]}}
                draft.save()
                projected = service.build('apprenticeship', self.source.pk, now=NOW)
                teaching = [event for event in projected['events'] if event['type'] == 'teaching']
                self.assertEqual({event['deliveryId'] for event in teaching}, {selected['id']})
                self.assertNotIn(omitted['id'], {event['deliveryId'] for event in teaching})
        self.source.refresh_from_db()
        self.assertEqual(before, (self.source.cohort, self.source.group, self.source.learning_plan))

    def test_calendar_consumes_existing_applied_decision_and_reconciles_only_own_preferences(self):
        provisional = self.read_calendar()
        for delivery in provisional['deliveries']:
            self._local_session(delivery)
        with patch('personal_calendar.service.timezone.now', return_value=NOW):
            initial = service.build('apprenticeship', self.source.pk)
            requirement = next(item for item in initial['requirements'] if item['type'] == 'coaching')
            chosen = next(day for day in requirement['dates'] if day.endswith('-25'))
            service.save('apprenticeship', self.source.pk, {'action': 'save', 'revision': 0, 'contextKey': initial['contextKey'],
                'monthlyDay': 25, 'monthlyTime': '13:00', 'preferences': {requirement['id']: {'date': chosen, 'time': '13:00'}}}, 'test-learner')
            # Only the EXISTING workflow applies the report and module assignments.
            self.finalise([self.reduction()])
            self.source.refresh_from_db()
            authoritative = deepcopy(self.source.learning_plan)
            updated = service.build('apprenticeship', self.source.pk)
            self.assertEqual(updated['academic']['status'], 'approved')
            self.assertNotIn(str(self.second.pk), {event['moduleId'] for event in updated['events'] if event['type'] == 'teaching'})
            body = {'action': 'reconcile', 'revision': updated['revision'], 'contextKey': updated['contextKey']}
            reconciled = service.save('apprenticeship', self.source.pk, body, 'test-learner')
            self.assertEqual(reconciled['preferences'][requirement['id']]['time'], '13:00')
            count = LearningCalendarRevision.objects.count()
            service.save('apprenticeship', self.source.pk, {**body, 'revision': reconciled['revision'], 'contextKey': reconciled['contextKey']}, 'test-learner')
            self.assertEqual(LearningCalendarRevision.objects.count(), count)
            self.source.refresh_from_db()
            self.assertEqual(self.source.learning_plan, authoritative)

    def _marketing_calendar_fixture(self):
        """Reuse the other developer's unchanged academic workflow fixture."""
        from programme_suitability.your_modules import learner_data
        from programme_suitability.catalog_models import CatalogDelivery
        home, alternative, selections = self.fixture_module.ApprovedPlanTests.marketing_alternative(self)
        data = learner_data('apprenticeship', self.source.pk, today=NOW.date(), require_layout=False)
        first = next(module['id'] for module in data['modules'] if module['id'] not in {str(home.pk), str(self.second.pk)})
        state = {'contextKey': 'isolated-marketing', 'selectionKnown': True, 'scheduleReady': True, 'screeningReady':True, 'screening': {},
            'fixedModuleIds': [first], 'excludedModuleIds': [str(self.second.pk)], 'selectableModuleIds': [str(home.pk)]}
        proposal = {'data': data, 'state': state, 'saved': {'contextKey': state['contextKey'], 'selections': selections, 'complete': True}, 'status': 'provisional'}
        self.row.refresh_from_db(); self.row.review['yourModulesProposal'] = proposal
        self.row.review['learnerFinishCompleted'] = True; self.row.save()
        self.snapshot['proposedPlan'] = deepcopy(proposal)
        for delivery in CatalogDelivery.objects.filter(group=self.groups[0]).select_related('module_revision', 'group__cohort'):
            projected = academic._delivery(delivery)
            day = delivery.start_date + timedelta(days=1)
            self._local_session(projected, delivery_date=day, start_at=datetime.combine(day, datetime.min.time(), tzinfo=tz.utc) + timedelta(hours=9),
                end_at=datetime.combine(day, datetime.min.time(), tzinfo=tz.utc) + timedelta(hours=11))
        alt_data = academic._delivery(alternative, str(home.pk))
        self._local_session(alt_data, delivery_date=date(2027, 6, 16), start_at=datetime(2027, 6, 16, 9, tzinfo=tz.utc), end_at=datetime(2027, 6, 16, 11, tzinfo=tz.utc))
        return first, home, alternative

    def _save_marketing_preferences(self, home_module_id):
        initial = service.build('apprenticeship', self.source.pk)
        reviews = [row for row in initial['requirements'] if row['type'] == 'progress']
        self.assertEqual(len(reviews), 4)
        self.assertEqual(len(initial['contingentRequirements']), 2)
        alt_reviews = [row for row in reviews if row['moduleId'] == str(home_module_id)]
        self.assertTrue(all(row['equivalencePending'] for row in alt_reviews))
        self.assertEqual([(row['windowStart'], row['windowEnd']) for row in alt_reviews], [('2027-07-01', '2027-07-14'), ('2027-09-01', '2027-09-14')])
        monthly = next(row for row in initial['requirements'] if row['type'] == 'coaching')
        chosen_reviews = [row for row in reviews if row['id'].endswith(':1')]
        choices = {row['id']: {'date': row['dates'][0], 'time': '13:00'} for row in chosen_reviews}
        choices[monthly['id']] = {'date': next(day for day in monthly['dates'] if day.endswith('-25')), 'time': '13:00'}
        saved = service.save('apprenticeship', self.source.pk, {'action': 'save', 'revision': initial['revision'], 'contextKey': initial['contextKey'],
            'monthlyDay': 25, 'monthlyTime': '13:00', 'preferences': choices}, 'isolated-learner')
        return saved, monthly['id'], alt_reviews[0]['id']

    def test_standard_outcome_restores_original_teaching_reviews_and_persistent_notice(self):
        with patch('personal_calendar.service.timezone.now', return_value=NOW):
            first, home, alternative = self._marketing_calendar_fixture()
            saved, monthly_id, alt_review_id = self._save_marketing_preferences(home.pk)
            home_cohort = self.source.cohort
            self.finalise()  # The unchanged academic workflow restores original assignments.
            self.source.refresh_from_db(); authoritative = deepcopy(self.source.learning_plan)
            changed = service.build('apprenticeship', self.source.pk)
            self.assertEqual(changed['academic']['status'], 'approved')
            self.assertEqual(len([row for row in changed['requirements'] if row['type'] == 'progress']), 6)
            self.assertEqual(len(changed['contingentRequirements']), 0)
            self.assertEqual({event['moduleId'] for event in changed['events'] if event['type'] == 'teaching'}, {first, str(home.pk), str(self.second.pk)})
            self.assertNotIn(str(alternative.pk), {event['deliveryId'] for event in changed['events'] if event['type'] == 'teaching'})
            self.assertEqual(changed['preferences'][monthly_id]['status'], 'unverified_preference')
            self.assertEqual(changed['preferences'][alt_review_id]['status'], 'needs_rescheduling')
            self.assertEqual(len(changed['scheduleNotification']['additionalReviews']), 2)
            service.save('apprenticeship', self.source.pk, {'action': 'reconcile', 'revision': changed['revision'], 'contextKey': changed['contextKey']}, 'isolated-learner')
            reloaded = service.build('apprenticeship', self.source.pk)
            self.assertTrue(reloaded['scheduleUpdated'])
            self.assertEqual(self.source.cohort, home_cohort)
            self.source.refresh_from_db(); self.assertEqual(self.source.learning_plan, authoritative)

    def _assert_approved_reductions_retain_alternative_review_preferences(self, partial):
        with patch('personal_calendar.service.timezone.now', return_value=NOW):
            first, home, alternative = self._marketing_calendar_fixture()
            saved, monthly_id, alt_review_id = self._save_marketing_preferences(home.pk)
            # Full Social Media exemption plus a partial fixed-module reduction.
            # Both decisions and assignments are applied by the existing workflow.
            reductions = [self.reduction()]
            if partial:
                reductions.append({**self.reduction('10'), 'moduleId': first})
            self.finalise(reductions, confirm=True)
            self.source.refresh_from_db(); authoritative = deepcopy(self.source.learning_plan)
            changed = service.build('apprenticeship', self.source.pk)
            self.assertEqual(changed['academic']['status'], 'approved')
            reviews = [row for row in changed['requirements'] if row['type'] == 'progress']
            self.assertEqual(len(reviews), 4)
            self.assertTrue(all(not row['equivalencePending'] for row in reviews))
            self.assertEqual(changed['preferences'][alt_review_id]['status'], 'unverified_preference')
            self.assertEqual(changed['preferences'][monthly_id]['status'], 'unverified_preference')
            self.assertIn(str(alternative.pk), {event['deliveryId'] for event in changed['events'] if event['type'] == 'teaching'})
            service.save('apprenticeship', self.source.pk, {'action': 'reconcile', 'revision': changed['revision'], 'contextKey': changed['contextKey']}, 'isolated-learner')
            self.source.refresh_from_db(); self.assertEqual(self.source.learning_plan, authoritative)

    def test_full_social_exemption_retains_alternative_review_preferences(self):
        self._assert_approved_reductions_retain_alternative_review_preferences(False)

    def test_partial_fixed_reduction_and_social_exemption_retain_alternative_review_preferences(self):
        self._assert_approved_reductions_retain_alternative_review_preferences(True)

    def test_first_calendar_open_after_applied_standard_outcome_uses_submitted_proposal_baseline(self):
        with patch('personal_calendar.service.timezone.now', return_value=NOW):
            self._marketing_calendar_fixture()
            self.assertEqual(LearningCalendar.objects.count(), 0)
            self.finalise()
            first = service.build('apprenticeship', self.source.pk)
            self.assertEqual(first['academic']['status'], 'approved')
            self.assertTrue(first['scheduleUpdated'])
            self.assertEqual(len(first['scheduleNotification']['additionalReviews']), 2)
            saved = service.save('apprenticeship', self.source.pk, {'action': 'reconcile', 'revision': first['revision'], 'contextKey': first['contextKey']}, 'isolated-submitted-learner')
            self.assertEqual(saved['scheduleNotification']['id'], first['scheduleNotification']['id'])
            self.assertTrue(service.build('apprenticeship', self.source.pk)['scheduleUpdated'])

    def test_restored_home_teaching_revalidates_affected_coaching_and_preserves_other_preferences(self):
        from programme_delivery_sessions.models import DeliverySession
        with patch('personal_calendar.service.timezone.now', return_value=NOW):
            _, home, alternative = self._marketing_calendar_fixture()
            # Keep this conflict scenario inside the actual proposed period.
            # The default fixture ends in September, so October is no longer
            # a valid provisional coaching month under the dynamic boundaries.
            alternative.end_date_override = date(2027, 10, 31)
            alternative.save(update_fields=['end_date_override'])
            self.row.refresh_from_db()
            frozen = self.row.review['yourModulesProposal']
            for offer in frozen['data']['offerings']:
                if offer['id'] == str(alternative.pk):
                    offer['end'] = '2027-10-31'
            self.row.save(update_fields=['review'])
            self.snapshot['proposedPlan'] = deepcopy(frozen)
            from programme_suitability.rpl_review import catalogue_baseline
            self.snapshot['trainingPlan'] = catalogue_baseline('apprenticeship', self.source.pk)
            home_session = DeliverySession.objects.get(delivery__module=home)
            # This isolated source session is inside the home delivery and UK BST.
            home_session.delivery_date = date(2027, 10, 25)
            home_session.start_at = datetime(2027, 10, 25, 12, 15, tzinfo=tz.utc)
            home_session.end_at = datetime(2027, 10, 25, 13, 15, tzinfo=tz.utc)
            home_session.save()
            saved, untouched_monthly, _ = self._save_marketing_preferences(home.pk)
            choices = {key: {'date': pref['date'], 'time': pref['time']} for key, pref in saved['preferences'].items()}
            choices['coaching:2027-10'] = {'date': '2027-10-25', 'time': '13:00'}
            service.save('apprenticeship', self.source.pk, {'action': 'save', 'revision': saved['revision'], 'contextKey': saved['contextKey'],
                'monthlyDay': 25, 'monthlyTime': '13:00', 'preferences': choices}, 'isolated-learner')
            self.finalise()
            changed = service.build('apprenticeship', self.source.pk)
            self.assertEqual(changed['preferences']['coaching:2027-10']['status'], 'needs_rescheduling')
            self.assertEqual(changed['preferences'][untouched_monthly]['status'], 'unverified_preference')
            self.assertIn('coaching:2027-10', {item['id'] for item in changed['scheduleNotification']['rescheduling']})
