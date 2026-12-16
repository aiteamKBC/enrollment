"""Weekday recurrence and compatibility; no real records or external requests."""
from copy import deepcopy
from datetime import date, datetime, timedelta
from django.test import SimpleTestCase
from . import recurring, service
from .requirements import requirements
from .scheduling import options, assess_preference
from .test_recurring import fixture
from .tests import NOW


def prepared(code='MM_L6', start='2027-02-01', end='2027-06-30'):
    academic=fixture(code)
    academic['period']={'start':start,'end':end}
    academic['deliveries'][0].update(start=start,end=end)
    required=requirements(academic,date.fromisoformat(start))[0]
    slots={item['id']:options(item,[],[],{},now=NOW) for item in required}
    return required,slots


def plan(required,slots,key='weekday:1:2027-02-23',exceptions=None,preferences=None):
    return recurring.generate(required,slots,preferences or {},recurring.normalize(
        {'coaching':{'key':key,'time':'11:00','exceptions':exceptions or {}}},'marketing'),'marketing')


class MarketingWeekdayTests(SimpleTestCase):
    def test_approved_tuesday_dates_for_both_programmes(self):
        for code in ('ME_L4','MM_L6'):
            required,slots=prepared(code)
            result=plan(required,slots)
            self.assertTrue(result['complete'])
            self.assertEqual([p['date'] for key,p in sorted(result['preferences'].items())],
                ['2027-02-23','2027-03-23','2027-04-20','2027-05-25','2027-06-22'])
            self.assertTrue(all(datetime.fromisoformat(p['end'])-datetime.fromisoformat(p['start'])==timedelta(minutes=50) for p in result['preferences'].values()))

    def test_exact_later_reference_date_is_preserved_without_changing_later_month_rule(self):
        required,slots=prepared(start='2027-03-01',end='2027-05-31')
        result=plan(required,slots,'weekday:1:2027-03-30')
        self.assertEqual([p['date'] for key,p in sorted(result['preferences'].items())],['2027-03-30','2027-04-20','2027-05-25'])
        choices=recurring.recurring_options(required,slots,{},'marketing')['coaching']
        self.assertEqual([c['referenceDate'] for c in choices if c['weekday']==1],['2027-03-23','2027-03-30'])
        self.assertEqual(len({c['key'] for c in choices}),len(choices))

    def test_weekends_visible_disabled_and_rejected_even_with_seven_day_staff_hours(self):
        required,slots=prepared()
        choices=recurring.recurring_options(required,slots,{},'marketing')['coaching']
        self.assertEqual(choices[0]['label'],'Saturday — 20 Feb')
        self.assertEqual(choices[1]['label'],'Sunday — 21 Feb')
        self.assertTrue(all(c['disabled']==(c['weekday']>4) for c in choices))
        for key in ('weekday:5:2027-02-20','weekday:6:2027-02-21'):
            with self.assertRaises(ValueError):plan(required,slots,key)
        self.assertEqual(slots['coaching:2027-02']['2027-02-20'],[])
        # Even a forged slot matrix cannot authorize a weekend exception.
        slots['coaching:2027-02']['2027-02-20']=[{'time':'11:00'}]
        result=plan(required,slots,exceptions={'coaching:2027-02':{'date':'2027-02-20'}})
        self.assertNotIn('coaching:2027-02',result['preferences'])

    def test_busy_first_occurrence_does_not_silently_move_to_second_occurrence(self):
        required,slots=prepared()
        slots['coaching:2027-03']['2027-03-23']=[]
        result=plan(required,slots)
        self.assertFalse(result['complete'])
        self.assertNotIn('coaching:2027-03',result['preferences'])
        issue=next(i for i in result['issues'] if i['id']=='coaching:2027-03')
        self.assertIn('2027-03-30',issue['alternativeDates'])
        fixed=plan(required,slots,exceptions={'coaching:2027-03':{'date':'2027-03-30'}})
        self.assertTrue(fixed['complete'])
        self.assertEqual(fixed['preferences']['coaching:2027-03']['date'],'2027-03-30')
        for key in result['preferences']:self.assertEqual(fixed['preferences'][key],result['preferences'][key])

    def test_time_only_date_only_and_combined_exceptions_preserve_other_months(self):
        required,slots=prepared()
        original=plan(required,slots)
        for override,expected in (({'time':'14:00'},('2027-03-23','14:00')),
            ({'date':'2027-03-30'},('2027-03-30','11:00')),({'date':'2027-03-29','time':'13:00'},('2027-03-29','13:00'))):
            result=plan(required,slots,exceptions={'coaching:2027-03':override})
            self.assertTrue(result['complete'])
            self.assertEqual(tuple(result['preferences']['coaching:2027-03'][f] for f in ('date','time')),expected)
            for key in original['preferences']:
                if key!='coaching:2027-03':self.assertEqual(result['preferences'][key],original['preferences'][key])

    def test_month_lengths_leap_year_and_clipped_study_windows(self):
        for code in ('ME_L4','MM_L6'):
            for start,end,anchor in [('2028-02-01','2028-03-31','2028-02-29'),
                ('2027-04-01','2027-05-31','2027-04-20'),('2027-06-24','2027-06-27','2027-06-25')]:
                required,slots=prepared(code,start,end)
                weekday=date.fromisoformat(anchor).weekday()
                result=plan(required,slots,f'weekday:{weekday}:{anchor}')
                self.assertTrue(result['complete'])
                self.assertEqual(next(iter(result['preferences'].values()))['date'],anchor)
                self.assertTrue(all(start<=p['date']<=end and int(p['date'][-2:])>=20 for p in result['preferences'].values()))

    def test_original_reference_skips_confirmed_historical_and_external_meetings(self):
        required,slots=prepared()
        preferences={'coaching:2027-02':{'status':'confirmed'},'coaching:2027-03':{'status':'historical'},
            'coaching:2027-04':{'externalEventId':'protected'}}
        choices=recurring.recurring_options(required,slots,preferences,'marketing')['coaching']
        self.assertTrue(all(c['referenceDate'].startswith('2027-05') for c in choices))

    def test_new_reference_is_validated_and_existing_weekday_anchor_survives_next_reference_month(self):
        required,slots=prepared()
        current={'status':'ready','schedulingRules':{'category':'marketing'},'requirements':required,'preferences':{}}
        with self.assertRaisesRegex(ValueError,'first applicable'):
            service.preview(current,{'coaching':{'key':'weekday:1:2027-03-23','time':'11:00'}},available=slots)
        current['preferences']={'coaching:2027-02':{'status':'confirmed','date':'2027-02-23','time':'11:00'}}
        current['recurringPreferences']={'coaching':{'key':'weekday:1:2027-02-23','time':'11:00'}}
        before=deepcopy(current)
        result=service.preview(current,current['recurringPreferences'],available=slots)
        self.assertTrue(result['complete'])
        self.assertNotIn('coaching:2027-02',result['preferences'])
        self.assertEqual(result['preferences']['coaching:2027-03']['date'],'2027-03-23')
        self.assertEqual(current,before)

    def test_legacy_numeric_keys_are_not_reinterpreted_as_weekdays(self):
        required,slots=prepared()
        raw={'coaching':{'key':'25','time':'11:00','exceptions':{'coaching:2027-04':{'date':'2027-04-26'}}}}
        self.assertEqual(recurring.normalize(raw,'marketing'),raw)
        result=plan(required,slots,'25',raw['coaching']['exceptions'])
        self.assertTrue(result['complete'])
        self.assertEqual(result['preferences']['coaching:2027-03']['date'],'2027-03-25')
        self.assertEqual(result['preferences']['coaching:2027-04']['date'],'2027-04-26')
        self.assertNotIn('weekday:',result['recurring']['coaching']['key'])

    def test_no_availability_disables_completion_not_the_weekday_preference(self):
        required,slots=prepared()
        slots['coaching:2027-03']={d:[] for d in slots['coaching:2027-03']}
        choices=recurring.recurring_options(required,slots,{},'marketing')['coaching']
        tuesday=next(c for c in choices if c['weekday']==1)
        self.assertFalse(tuesday['disabled'])
        self.assertTrue(any(t['coverage']>0 for t in tuesday['times']))
        self.assertFalse(plan(required,slots)['complete'])

    def test_bad_keys_do_not_enter_the_schedule(self):
        for key in ('weekday:0:2027-02-23','weekday:1:2027-02-16','weekday:1:2027-02-30','weekday:7:2027-02-23',{},None):
            with self.assertRaises(ValueError):recurring.normalize({'coaching':{'key':key,'time':'11:00'}},'marketing')

    def test_weekend_only_boundary_has_no_structurally_applicable_meeting(self):
        academic=fixture('ME_L4')
        academic['period']={'start':'2027-02-20','end':'2027-02-21'}
        academic['deliveries'][0].update(start='2027-02-20',end='2027-02-21')
        required,_,issues=requirements(academic,date(2027,2,20))
        self.assertFalse(any(item['type']=='coaching' for item in required))
        self.assertFalse(any(issue['code']=='monthly_date_exception' for issue in issues))

    def test_london_dst_and_legacy_weekend_validation(self):
        required,slots=prepared()
        result=plan(required,slots)
        self.assertTrue(result['preferences']['coaching:2027-02']['start'].endswith('+00:00'))
        self.assertTrue(result['preferences']['coaching:2027-04']['start'].endswith('+01:00'))
        feb=next(r for r in required if r['id']=='coaching:2027-02')
        self.assertEqual(assess_preference(feb,{'date':'2027-02-20','time':'11:00'},[],[],now=NOW),'needs_rescheduling')
