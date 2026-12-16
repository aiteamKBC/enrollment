"""Week/weekdays and individual PR overrides; synthetic academic input only."""
from copy import deepcopy
from datetime import date, datetime, timedelta
from unittest.mock import patch
from django.test import SimpleTestCase
from . import recurring, service
from .requirements import requirements
from .scheduling import options
from .test_recurring import fixture
from .tests import NOW

PROGRAMMES=('ME_L4','MM_L6','APM_L4','PCP_L6')

def prepared(code):
 academic=fixture(code)
 required=requirements(academic,NOW.date())[0]
 available={item['id']:options(item,[],[],{},now=NOW) for item in required}
 return required,available

def plan(code,week=1,weekday=2,exceptions=None,preferences=None,selections=None):
 required,available=prepared(code)
 return recurring.generate(required,available,preferences or {},recurring.normalize({'progress':{
  'key':f'week:{week}:{weekday}','time':'13:00','exceptions':exceptions or {}}},recurring.rules(fixture(code))['category']),
  recurring.rules(fixture(code))['category'],selections=selections)

class ReviewPreferenceTests(SimpleTestCase):
 def test_marketing_review_weekdays_do_not_depend_on_mcm_weekday_preferences(self):
  with patch('personal_calendar.recurring.MARKETING_MCM_WEEKDAYS',(2,)):
   self.assertEqual(recurring.review_weekdays('marketing'),[0,1,2,3,4])

 def test_first_and_second_weeks_for_all_four_programmes(self):
  for code in PROGRAMMES:
   for week,dates in ((1,['2027-03-03','2027-05-05']),(2,['2027-03-10','2027-05-12'])):
    result=plan(code,week)
    self.assertTrue(result['complete'])
    self.assertEqual([v['date'] for _,v in sorted(result['preferences'].items())],dates)
    self.assertTrue(all(datetime.fromisoformat(v['end'])-datetime.fromisoformat(v['start'])==timedelta(minutes=50) for v in result['preferences'].values()))
  for code in PROGRAMMES[:2]:
   self.assertEqual([v['date'] for _,v in sorted(plan(code,1,1)['preferences'].items())],['2027-03-02','2027-05-04'])
   self.assertEqual([v['date'] for _,v in sorted(plan(code,2,1)['preferences'].items())],['2027-03-09','2027-05-11'])

 def test_programme_weekday_intersection_never_expands_and_mcm_rules_stay_unchanged(self):
  for code in PROGRAMMES:
   project=code in PROGRAMMES[2:];rules=recurring.rules(fixture(code))
   self.assertEqual(rules['reviewWeekdays'],[2,3,4] if project else [0,1,2,3,4])
   self.assertEqual(rules['version'],4 if project else 6)
   self.assertEqual(rules['weekdays'],[2,3,4] if project else list(range(7)))
   for weekday in range(7):
    if weekday not in rules['reviewWeekdays']:
     with self.assertRaises(ValueError):plan(code,1,weekday)

 def test_reference_lists_ineligible_weekdays_and_weekends_as_disabled(self):
  for code in PROGRAMMES:
   required,available=prepared(code);category=recurring.rules(fixture(code))['category']
   choices=recurring.recurring_options(required,available,{},category)['progress']
   self.assertEqual(len(choices),14)
   self.assertEqual(choices[0]['referenceDate'],'2027-03-01')
   self.assertEqual(choices[1]['label'],'Tuesday — 2 Mar')
   self.assertTrue(all(c['disabled']==(c['weekday'] not in recurring.review_weekdays(category)) for c in choices))
   self.assertEqual({c['week'] for c in choices},{1,2})

 def test_busy_preferred_review_never_moves_to_the_other_week(self):
  for code in PROGRAMMES:
   required,available=prepared(code);category=recurring.rules(fixture(code))['category']
   available['progress:a:1']['2027-03-03']=[]
   raw={'progress':{'key':'week:1:2','time':'13:00'}}
   result=recurring.generate(required,available,{},recurring.normalize(raw,category),category)
   self.assertFalse(result['complete']);self.assertNotIn('progress:a:1',result['preferences'])
   self.assertEqual(result['preferences']['progress:a:2']['date'],'2027-05-05')
   self.assertIn('2027-03-10',result['issues'][0]['alternativeDates'])
   choices=recurring.recurring_options(required,available,{},category)['progress']
   self.assertFalse(next(c for c in choices if c['key']=='week:1:2')['disabled'])

 def test_individual_week_date_time_and_combined_edits_preserve_other_review(self):
  for code in PROGRAMMES:
   base=plan(code)
   for change,expected in (({'date':'2027-03-10'},('2027-03-10','13:00')),
    ({'date':'2027-03-04'},('2027-03-04','13:00')),({'time':'14:00'},('2027-03-03','14:00')),
    ({'date':'2027-03-11','time':'11:00'},('2027-03-11','11:00'))):
    retained={'progress:a:2':{'date':'2027-05-05','time':'13:00'}}
    result=plan(code,exceptions={'progress:a:1':change},selections=retained)
    self.assertTrue(result['complete'])
    self.assertEqual(tuple(result['preferences']['progress:a:1'][k] for k in ('date','time')),expected)
    self.assertEqual(result['preferences']['progress:a:2'],base['preferences']['progress:a:2'])

 def test_forged_slot_matrices_do_not_allow_weekends_or_project_monday(self):
  for code in PROGRAMMES:
   required,available=prepared(code);category=recurring.rules(fixture(code))['category']
   for day in (['2027-03-01','2027-03-02','2027-03-06'] if category=='project' else ['2027-03-06','2027-03-07']):
    item=next(r for r in required if r['id']=='progress:a:1')
    item['dates'].append(day);available[item['id']][day]=[{'time':'13:00'}]
    raw={'progress':{'key':'week:1:2','time':'13:00','exceptions':{item['id']:{'date':day}}}}
    self.assertFalse(recurring.generate(required,available,{},recurring.normalize(raw,category),category)['complete'])

 def test_project_mcm_and_pr_overlap_is_not_hidden_by_switching_review_week(self):
  required,available=prepared('PCP_L6')
  selected=[r for r in required if r['id'] in ('coaching:2027-02','progress:a:1')]
  raw={'coaching':{'key':'next:4','time':'13:00'},'progress':{'key':'week:1:4','time':'13:00'}}
  result=recurring.generate(selected,available,{},recurring.normalize(raw,'project'),'project')
  self.assertFalse(result['complete']);self.assertNotIn('progress:a:1',result['preferences'])
  self.assertEqual(result['preferences']['coaching:2027-02']['date'],'2027-03-05')
  raw['progress']['exceptions']={'progress:a:1':{'date':'2027-03-12'}}
  resolved=recurring.generate(selected,available,{},recurring.normalize(raw,'project'),'project')
  self.assertTrue(resolved['complete']);self.assertEqual(resolved['preferences']['coaching:2027-02'],result['preferences']['coaching:2027-02'])

 def test_actual_alternative_delivery_dates_determine_review_months(self):
  for code in PROGRAMMES:
   academic=fixture(code);academic['deliveries'][0].update(start='2027-06-15',end='2027-11-30',id='alternative-delivery')
   required=requirements(academic,NOW.date())[0];reviews=[r for r in required if r['type']=='progress']
   self.assertEqual([r['windowStart'] for r in reviews],['2027-07-01','2027-09-01'])
   self.assertTrue(all(r['deliveryId']=='alternative-delivery' for r in reviews))

 def test_legacy_keys_and_historical_records_are_not_converted(self):
  raw={'progress':{'key':'2','time':'13:00','exceptions':{'progress:a:1':'14:00'}}}
  self.assertEqual(recurring.normalize(raw,'marketing'),raw)
  required,available=prepared('MM_L6')
  current={'status':'ready','schedulingRules':{'category':'marketing'},'requirements':required,
   'preferences':{'progress:a:1':{'date':'2027-03-06','time':'13:00','status':'confirmed','externalEventId':'protected'},
    'progress:a:2':{'date':'2027-05-09','time':'13:00','status':'historical'}}}
  before=deepcopy(current)
  result=service.preview(current,{'progress':{'key':'week:2:2','time':'14:00'}},available=available)
  self.assertFalse(result['preferences']);self.assertEqual(current,before)

 def test_invalid_patterns_and_cross_window_overrides_fail(self):
  for key in ('week:0:2','week:3:2','week:1:7','week:1:02','week:1'):
   with self.assertRaises(ValueError):recurring.normalize({'progress':{'key':key,'time':'13:00'}},'project')
  for day in ('2027-03-15','2027-02-03','2027-05-05'):
   self.assertFalse(plan('APM_L4',exceptions={'progress:a:1':{'date':day}})['complete'])

 def test_study_bounds_and_dst_remain_enforced(self):
  academic=fixture('MM_L6');academic['period']['end']='2027-05-07'
  required=requirements(academic,NOW.date())[0];available={r['id']:options(r,[],[],{},now=NOW) for r in required}
  result=recurring.generate(required,available,{},recurring.normalize({'progress':{'key':'week:2:2','time':'13:00'}},'marketing'),'marketing')
  self.assertFalse(result['complete']);self.assertNotIn('progress:a:2',result['preferences'])
  valid=plan('MM_L6');self.assertTrue(valid['preferences']['progress:a:1']['start'].endswith('+00:00'))
  self.assertTrue(valid['preferences']['progress:a:2']['start'].endswith('+01:00'))
