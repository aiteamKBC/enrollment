"""50-minute correction, legacy protection and full-interval conflict regressions."""
from copy import deepcopy
from datetime import datetime, timedelta
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings

from . import service
from .models import LearningCalendar, LearningCalendarRevision
from .policy import policy, local_interval
from .requirements import requirements
from .scheduling import options, reconcile
from .test_recurring import fixture, plan, NOW
from . import test_recurring as fixtures


class DurationRulesTests(SimpleTestCase):
    @override_settings(PERSONAL_CALENDAR_POLICY={'coaching_minutes':30,'review_minutes':60,'meeting_minutes':90,'slot_minutes':30})
    def test_single_duration_overrides_obsolete_duration_settings_not_start_interval(self):
        self.assertEqual(policy()['meeting_minutes'],50)
        self.assertEqual(policy()['coaching_minutes'],50)
        self.assertEqual(policy()['review_minutes'],50)
        self.assertEqual(policy()['slot_minutes'],30)

    def test_full_fifty_minutes_including_tail_conflicts_and_exact_end_boundary(self):
        value=fixture('PCP_L6')
        teaching=[{'start':'2027-02-24T11:40:00+00:00','end':'2027-02-24T12:30:00+00:00'}]
        result=plan(value, {'coaching':{'key':'last:2','time':'11:00'}}, teaching)
        self.assertFalse(result['complete'])
        self.assertIn('coaching:2027-02',[i['id'] for i in result['issues']])
        teaching=[{'start':'2027-03-03T11:50:00+00:00','end':'2027-03-03T12:30:00+00:00'}]
        review=plan(value, {'progress':{'key':'2','time':'11:00'}}, teaching)
        self.assertTrue(review['complete'])
        self.assertEqual(review['preferences']['progress:a:1']['date'],'2027-03-03')
        self.assertTrue(review['preferences']['progress:a:1']['end'].startswith('2027-03-03T11:50:00'))
        for item in requirements(value,NOW.date())[0]:
            choices=options(item,[],[],{},now=NOW)
            for slots in choices.values():
                self.assertNotIn('16:30',[s['time'] for s in slots])

    def test_both_projected_meetings_revalidated_at_fifty_minutes(self):
        value=fixture('PCP_L6'); required=requirements(value,NOW.date())[0]
        old={}
        for key,clock,minutes in [('coaching:2027-02','11:00',30),('progress:a:1','11:30',60)]:
            start,end=local_interval('2027-03-03',clock,minutes)
            old[key]={'date':'2027-03-03','time':clock,'start':start.isoformat(),'end':end.isoformat(),'status':'unverified_preference'}
        updated,summary=reconcile(old,required,[],now=NOW)
        self.assertIn('coaching:2027-02',summary['affected'])
        self.assertEqual(updated['coaching:2027-02']['date'],old['coaching:2027-02']['date'])
        self.assertTrue(updated['coaching:2027-02']['end'].startswith('2027-03-03T11:50:00'))
        self.assertEqual(old['coaching:2027-02']['end'],'2027-03-03T11:30:00+00:00')
        # Confirmed meetings remain conflicts even when their academic
        # requirement is no longer part of the current projected schedule.
        old.pop('progress:a:1')
        start,end=local_interval('2027-03-03','11:40',60)
        old['removed-but-confirmed']={'start':start.isoformat(),'end':end.isoformat(),'status':'confirmed','externalEventId':'existing'}
        updated,summary=reconcile(old,required,[],now=NOW)
        self.assertIn('coaching:2027-02',summary['affected'])
        self.assertEqual(updated['removed-but-confirmed'],old['removed-but-confirmed'])


# Exercise the legacy JSON adapter; real learner-linked 50-minute occurrence
# storage is independently covered by the PostgreSQL occurrence suite.
@override_settings(PERSONAL_CALENDAR_OCCURRENCE_STORAGE=False)
class DurationStorageTests(TestCase):
    setUp=fixtures.RecurringPersistenceTests.setUp

    def test_all_programmes_saved_reloaded_and_calendar_events_are_exactly_fifty(self):
        for programme in ('ME_L4','MM_L6','PCP_L6','APM_L4'):
            with self.subTest(programme=programme):
                self.value=fixture(programme)
                learner_id={'ME_L4':1,'MM_L6':2,'PCP_L6':3,'APM_L4':4}[programme]
                current=service.build('apprenticeship',learner_id)
                saved=service.save('apprenticeship',learner_id,{'action':'save_recurring','revision':current['revision'],'contextKey':current['contextKey'],
                    'recurring':{'coaching':{'key':'last:2' if programme in ('PCP_L6','APM_L4') else '25','time':'11:00'},
                                 'progress':{'key':'2','time':'13:00'}}},'learner')
                self.assertTrue(saved['preferencesComplete'])
                self.assertEqual(service.build('apprenticeship',learner_id)['preferences'],saved['preferences'])
                for pref in saved['preferences'].values():
                    self.assertEqual(datetime.fromisoformat(pref['end'])-datetime.fromisoformat(pref['start']),timedelta(minutes=50))
                    self.assertEqual(pref['requirement']['minutes'],50)
                for event in saved['events']:
                    if event['type'] in ('coaching','progress'):
                        self.assertEqual(datetime.fromisoformat(event['end'])-datetime.fromisoformat(event['start']),timedelta(minutes=50))

    def test_reconciliation_preserves_history_and_confirmed_meetings_and_flags_new_conflict(self):
        initial=service.build('apprenticeship',5)
        old={}
        for key,day,clock,minutes,status,external in [
            ('coaching:2027-02','2027-02-25','11:00',30,'unverified_preference',None),
            ('coaching:2027-03','2027-03-25','11:00',30,'confirmed','existing-event'),
            ('progress:old:1','2026-12-01','11:00',60,'historical',None)]:
            start,end=local_interval(day,clock,minutes)
            old[key]={'date':day,'time':clock,'start':start.isoformat(),'end':end.isoformat(),'status':status,'externalEventId':external}
        snapshot={**initial['snapshot'],'schedulingRules':{'version':2,'category':'marketing','programmeId':'ME_L4'}}
        calendar=LearningCalendar.objects.create(learner_kind='apprenticeship',learner_id=5,academic_fingerprint='old-duration',academic_snapshot=snapshot,preferences=deepcopy(old))
        LearningCalendarRevision.objects.create(calendar=calendar,number=1,academic_snapshot=snapshot,preferences=deepcopy(old),summary={},actor='original')
        teaching=[{'start':'2027-02-25T11:40:00+00:00','end':'2027-02-25T12:30:00+00:00'}]
        with patch('personal_calendar.sessions.project',return_value=(teaching,[],[],'updated')):
            current=service.build('apprenticeship',5)
            self.assertTrue(current['scheduleNotification']['durationChanged'])
            self.assertEqual(current['preferences']['coaching:2027-02']['status'],'needs_rescheduling')
            self.assertTrue(current['preferences']['coaching:2027-02']['end'].startswith('2027-02-25T11:50:00'))
            saved=service.save('apprenticeship',5,{'action':'reconcile','revision':current['revision'],'contextKey':current['contextKey']},'learner')
        self.assertEqual(saved['preferences']['coaching:2027-03'],old['coaching:2027-03'])
        self.assertEqual(saved['preferences']['progress:old:1'],old['progress:old:1'])
        self.assertEqual(LearningCalendarRevision.objects.first().preferences,old)
        self.assertEqual(LearningCalendar.objects.get().preferences['coaching:2027-02']['end'],'2027-02-25T11:50:00+00:00')
