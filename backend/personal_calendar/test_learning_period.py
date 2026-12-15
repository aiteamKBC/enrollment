"""Dynamic support boundaries: pure academic inputs, no calendar/network writes."""
from copy import deepcopy
from datetime import date, datetime
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from .learning_period import resolve
from .requirements import requirements
from .scheduling import options, reconcile
from .availability import MockAvailability
from .policy import UK
from . import service, ownership, on_demand
from .models import LearningCalendar
from .tests import NOW, schedule

PROGRAMMES = ('ME_L4', 'MM_L6', 'APM_L4', 'PCP_L6')


def example(code='MM_L6', ppl=True):
    value = schedule()
    value.update(confirmedProgrammeId=code, period={'start':'2027-02-01','end':'2028-06-30'})
    value['meetingBasis'].update(hasPotentialPriorLearning=ppl)
    def module(mid, start, end, cohort='home'):
        return {'id':mid+'-delivery', 'academicModuleId':mid, 'moduleId':mid,
                'revisionId':mid+'-revision', 'name':mid, 'start':start, 'end':end, 'cohortId':cohort}
    modules = [module('strategy','2027-02-03','2027-06-09'), module('journey','2027-06-16','2027-10-12'),
               module('intelligence','2027-10-13','2028-01-26'), module('ai','2028-02-02','2028-05-30')]
    value['originalDeliveries'] = deepcopy(modules)
    value['deliveries'] = [*modules[:2], module('ai','2027-09-27','2028-01-23','older')] if ppl else modules
    value['contingentDeliveries'] = [modules[2]] if ppl else []
    return value


class LearningPeriodTests(SimpleTestCase):
    def test_example_all_four_dynamic_counts_and_original_period_unchanged(self):
        for code in PROGRAMMES:
            for ppl, mcm, pr in ((False,17,8),(True,12,6)):
                with self.subTest(code=code,ppl=ppl):
                    value=example(code,ppl);before=deepcopy(value)
                    scope=resolve(value);required,contingent,issues=requirements(value,NOW.date())
                    self.assertEqual(sum(r['type']=='coaching' for r in required),mcm)
                    self.assertEqual(sum(r['type']=='progress' for r in required),pr)
                    self.assertEqual(len(contingent),2 if ppl else 0)
                    self.assertEqual(scope['learningPeriod'],{'start':'2027-02-03','end':'2028-01-23'} if ppl else value['period'])
                    self.assertEqual(scope['mcmPeriod']['end'],'2028-01-31' if ppl else '2028-06-30')
                    self.assertTrue(all(r['minutes']==50 for r in required))
                    self.assertFalse(issues)
                    self.assertEqual(value,before)

    def test_extension_thresholds_month_lengths_leap_and_home_cap(self):
        for year,month,last in ((2028,1,31),(2027,2,28),(2028,2,29),(2027,4,30)):
            for remaining in (0,7,8,10,11,16):
                value=example();end=date(year,month,last-remaining).isoformat()
                value['period']={'start':'2027-01-01','end':'2028-06-30'}
                value['deliveries']=[{**value['deliveries'][0],'start':'2027-01-01','end':end}]
                result=resolve(value)
                self.assertEqual(result['finalMonthRemainingDays'],remaining)
                self.assertEqual(result['mcmPeriod']['end'],date(year,month,last).isoformat() if remaining<=10 else end)
                self.assertEqual(result['learningPeriod']['end'],end)
                self.assertEqual(result['mcmPeriod']['end'][:7],end[:7])
        value=example();value['period']['end']='2028-01-26'
        self.assertEqual(resolve(value)['mcmPeriod']['end'],'2028-01-26')

    def test_no_ppl_uses_home_dates_not_delivery_or_epa_dates(self):
        value=example(ppl=False);value['homeCohort']={**value['period'],'epaEnd':'2028-09-30'}
        self.assertEqual(resolve(value)['mcmPeriod'],value['period'])
        self.assertEqual(requirements(value,NOW.date())[0][-1]['type'],'progress')
        self.assertFalse(any(day>'2028-06-30' for r in requirements(value,NOW.date())[0] for day in r['dates']))

    def test_verified_approved_empty_plan_does_not_invent_dates_or_pending_choices(self):
        value=example();value.update(status='approved',deliveries=[],contingentDeliveries=[])
        result=resolve(value)
        self.assertTrue(result['noMeetingsRequired']);self.assertIsNone(result['learningPeriod'])
        self.assertIsNone(result['mcmPeriod']);self.assertEqual(requirements(value,NOW.date()),([],[],[]))

    def test_multiple_omissions_and_multiple_alternative_cohorts_only_use_remaining(self):
        value=example();value['deliveries']=value['deliveries'][1:]
        value['deliveries'][0]['cohortId']='older-one';value['deliveries'][1]['cohortId']='older-two'
        value['contingentDeliveries']+=value['originalDeliveries'][:1]
        scope=resolve(value)
        self.assertEqual(scope['learningPeriod'],{'start':'2027-06-16','end':'2028-01-23'})
        self.assertEqual(sum(r['type']=='coaching' for r in requirements(value,NOW.date())[0]),8)

    def test_ppl_without_shortening_and_approved_rejected_ppl_use_actual_approved_plan(self):
        value=example();value['deliveries'][-1]['end']=value['period']['end']
        self.assertEqual(resolve(value)['mcmPeriod']['end'],value['period']['end'])
        value=example();value.update(status='approved',deliveries=value['originalDeliveries'],contingentDeliveries=[])
        value['meetingBasis'].update(screeningReady=False,proposalComplete=False)
        result=resolve(value)
        self.assertEqual(result['mode'],'approved')
        self.assertEqual(result['learningPeriod']['end'],'2028-05-30')
        self.assertEqual(result['mcmPeriod']['end'],'2028-05-31')
        self.assertEqual(sum(r['type']=='progress' for r in requirements(value,NOW.date())[0]),8)

    def test_missing_screening_incomplete_invalid_and_missing_deliveries_never_guess(self):
        for changes,code in (({'meetingBasis':{}},'screening_unavailable'),
                ({'meetingBasis':{'screeningReady':True,'hasPotentialPriorLearning':True,'proposalComplete':False}},'proposal_incomplete'),
                ({'issues':[{'code':'delivery_changed'}]},'proposal_incomplete'),({'deliveries':[]},'learning_deliveries_unavailable')):
            value=example();value.update(changes)
            self.assertEqual(resolve(value)['issues'][0]['code'],code)
            self.assertEqual(requirements(value,NOW.date())[0],[])
        for start,end in (('2026-01-01','2027-06-01'),('2027-02-03','2029-01-01'),('2028-01-01','2027-01-01')):
            value=example();value['deliveries']=[{**value['deliveries'][0],'start':start,'end':end}]
            self.assertEqual(resolve(value)['status'],'unavailable')

    def test_partial_final_month_without_structural_dates_is_not_an_impossible_requirement(self):
        for code in PROGRAMMES:
            value=example(code);value['deliveries']=[{**value['deliveries'][0],'end':'2028-01-15'}]
            rows=requirements(value,NOW.date())[0]
            self.assertNotIn('coaching:2028-01',{r['id'] for r in rows})
            self.assertTrue(all(day<='2028-01-15' for r in rows for day in r['dates']))
        # Marketing 20th is the sole boundary date, a Saturday: no weekday.
        value=example();value['deliveries']=[{**value['deliveries'][0],'end':'2027-02-20'}]
        value['period']['end']='2027-02-20'
        self.assertFalse(any(r['type']=='coaching' for r in requirements(value,NOW.date())[0]))

    def test_staff_unavailability_does_not_remove_structurally_required_meeting(self):
        value=example();rows=requirements(value,NOW.date())[0]
        item=next(r for r in rows if r['type']=='coaching')
        with patch.object(MockAvailability,'available',return_value=False):
            slots=options(item,[],[],{},now=NOW,provider=MockAvailability())
        self.assertFalse(any(slots.values()))
        self.assertEqual(len(rows),len(requirements(value,NOW.date())[0]))

    def test_project_next_month_identity_boundary_and_no_tutor_fallback_in_extension(self):
        value=example('APM_L4');rows=requirements(value,NOW.date())[0]
        december=next(r for r in rows if r['id']=='coaching:2027-12')
        self.assertIn('2028-01-05',december['dates'])
        january=next(r for r in rows if r['id']=='coaching:2028-01')
        self.assertTrue(all(day<='2028-01-31' for day in january['dates']))
        owner=ownership.resolve(value,{'deliveries':{}},january,'2028-01-26')
        self.assertEqual(owner['code'],'delivery_gap')

    def test_reviews_use_selected_dates_and_contingent_dates_survive_shortened_boundary(self):
        value=example();rows,contingent,_=requirements(value,NOW.date())
        ai=[r for r in rows if r.get('moduleId')=='ai']
        self.assertEqual([r['windowStart'] for r in ai],['2027-10-01','2027-12-01'])
        self.assertEqual([r['windowStart'] for r in contingent],['2027-11-01','2028-01-01'])
        self.assertTrue(all(d<=value['deliveries'][-1]['end'] for r in ai for d in r['dates']))

    def test_backend_rejects_explicit_dates_outside_mcm_and_review_boundaries(self):
        from .recurring import generate, normalize, rules
        for code in PROGRAMMES:
            value=example(code);value['deliveries'][-1].update(start='2027-10-01',end='2028-01-10')
            required=requirements(value,NOW.date())[0]
            available={r['id']:options(r,[],[],{},now=NOW) for r in required}
            category=rules(value)['category']
            raw={'coaching':{'key':'last:4' if category=='project' else 'weekday:1:2027-02-23','time':'11:00'},
                 'progress':{'key':'week:1:2','time':'13:00'}}
            review=next(r for r in required if r['id']=='progress:ai:2')
            self.assertTrue(all(day<='2028-01-10' for day in review['dates']))
            result=generate(required,available,{},normalize(raw,category),category,
                            selections={review['id']:{'date':'2028-01-12','time':'13:00'}})
            self.assertFalse(result['complete']);self.assertNotIn(review['id'],result['preferences'])
            self.assertIn(review['id'],{i['id'] for i in result['issues']})
            feb=next(r for r in required if r['id']=='coaching:2027-02')
            result=generate(required,available,{},normalize(raw,category),category,
                            selections={feb['id']:{'date':'2028-02-25','time':'11:00'}})
            self.assertFalse(result['complete']);self.assertNotIn(feb['id'],result['preferences'])

    def test_reconcile_preserves_dates_uuid_confirmed_and_history(self):
        value=example();required=requirements(value,NOW.date())[0]
        original={'coaching:2027-02':{'date':'2027-02-23','time':'11:00','status':'unverified_preference','occurrenceId':'stable'},
            'coaching:2028-02':{'date':'2028-02-23','time':'11:00','status':'confirmed','externalEventId':'protected'},
            'coaching:2026-12':{'date':'2026-12-23','time':'11:00','start':'2026-12-23T11:00:00+00:00','status':'unverified_preference'}}
        result,summary=reconcile(original,required,[],now=NOW,coaching_scope=resolve(value)['mcmPeriod'])
        self.assertEqual(result['coaching:2027-02']['occurrenceId'],'stable')
        self.assertEqual(result['coaching:2028-02'],original['coaching:2028-02'])
        self.assertEqual(result['coaching:2026-12']['status'],'historical')
        self.assertEqual(original['coaching:2026-12']['status'],'unverified_preference')


class IncompleteScheduleTests(TestCase):
    def test_blocked_period_preserves_saved_records_and_prevents_preview_save_and_graph(self):
        value=example();value['meetingBasis']['proposalComplete']=False
        saved=LearningCalendar.objects.create(learner_kind='apprenticeship',learner_id=21,preferences={'coaching:2028-06':{'date':'2028-06-23','time':'11:00','status':'unverified_preference'}})
        before=deepcopy(saved.preferences)
        with patch('personal_calendar.academic.resolve',return_value=value),patch('personal_calendar.sessions.project',return_value=([],[],[],'sessions')),patch('personal_calendar.service.timezone.now',return_value=NOW):
            current=service.build('apprenticeship',21,reservation=None)
            self.assertFalse(current['reconciliationRequired']);self.assertFalse(current['preferencesComplete'])
            self.assertEqual(current['preferences'],before)
            with self.assertRaisesRegex(ValueError,'module selections'):
                service.preview(current,{'coaching':{'key':'weekday:1:2027-02-23','time':'11:00'}})
            with self.assertRaisesRegex(ValueError,'module selections'):
                service.save('apprenticeship',21,{'revision':current['revision'],'contextKey':current['contextKey'],'action':'reconcile'},'synthetic',prepared=current)
            with patch('personal_calendar.on_demand.Provider') as provider:
                with self.assertRaises(on_demand.Unavailable):on_demand.fetch(current,'apprenticeship',21,'synthetic')
                provider.assert_not_called()
        saved.refresh_from_db();self.assertEqual(saved.preferences,before)
