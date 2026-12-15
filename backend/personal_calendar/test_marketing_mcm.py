"""Marketing date/time exceptions; all calendars and learners are synthetic."""
from copy import deepcopy
from datetime import date

from django.test import SimpleTestCase
from . import recurring, service
from .requirements import requirements
from .scheduling import options
from .test_recurring import fixture
from .tests import NOW


def prepared(code='MM_L6'):
    academic=fixture(code)
    academic['period']={'start':'2027-02-01','end':'2027-04-30'}
    required=requirements(academic,NOW.date())[0]
    available={r['id']:options(r,[],[],{},now=NOW) for r in required}
    return required,available


class MarketingMcmTests(SimpleTestCase):
    def generate(self, raw, available=None, selections=None, preferences=None):
        required,default=prepared()
        return recurring.generate(required,available if available is not None else default,preferences or {},
            recurring.normalize(raw,'marketing'),'marketing',selections=selections)

    def test_twentieth_to_end_inclusive_short_leap_months_and_study_boundaries(self):
        for code in ('ME_L4','MM_L6'):
            for year,month,last in ((2027,1,31),(2027,2,28),(2028,2,29),(2027,4,30)):
                academic=fixture(code)
                academic['period']={'start':f'{year}-{month:02}-01','end':f'{year}-{month:02}-{last}'}
                academic['deliveries'][0]['start']=academic['period']['start']
                item=next(r for r in requirements(academic,date(year,month,1))[0] if r['type']=='coaching')
                self.assertEqual(item['dates'],[f'{year}-{month:02}-{d}' for d in range(20,last+1)])
                self.assertEqual(item['minutes'],50)
            academic['period']={'start':'2027-04-23','end':'2027-04-27'}
            academic['deliveries'][0]['start']='2027-04-23'
            item=next(r for r in requirements(academic,date(2027,4,1))[0] if r['type']=='coaching')
            self.assertEqual(item['dates'],[f'2027-04-{d}' for d in range(23,28)])

    def test_missing_preferred_day_does_not_disable_global_pattern_or_move_month(self):
        raw={'coaching':{'key':'31','time':'11:00'}}
        required,available=prepared()
        choices=recurring.recurring_options(required,available,{},'marketing')['coaching']
        self.assertEqual([c['referenceDate'] for c in choices],[f'2027-02-{n}' for n in range(20,29)])
        self.assertTrue(all(c['disabled']==(c['weekday']>4) for c in choices))
        result=self.generate(raw)
        self.assertFalse(result['complete'])
        self.assertNotIn('coaching:2027-02',result['preferences'])
        self.assertEqual(result['preferences']['coaching:2027-03']['date'],'2027-03-31')
        feb=next(i for i in result['issues'] if i['id']=='coaching:2027-02')
        self.assertNotIn('2027-02-20',feb['alternativeDates'])
        self.assertIn('2027-02-22',feb['alternativeDates'])

    def test_busy_month_keeps_other_months_and_requires_explicit_time_selection(self):
        _,available=prepared()
        available['coaching:2027-02']['2027-02-25']=[{'time':'13:00'}]
        raw={'coaching':{'key':'weekday:3:2027-02-25','time':'11:00'}}
        result=self.generate(raw,available)
        self.assertFalse(result['complete'])
        self.assertNotIn('coaching:2027-02',result['preferences'])
        original=deepcopy(result['preferences'])
        raw['coaching']['exceptions']={'coaching:2027-02':{'time':'13:00'}}
        result=self.generate(raw,available,selections={k:{f:v[f] for f in ('date','time')} for k,v in original.items()})
        self.assertTrue(result['complete'])
        self.assertEqual(result['preferences']['coaching:2027-02']['date'],'2027-02-25')
        self.assertEqual(result['preferences']['coaching:2027-02']['time'],'13:00')
        for key,pref in original.items():self.assertEqual(result['preferences'][key],pref)

    def test_available_appointment_can_change_date_only_time_only_or_both(self):
        for exception,expected in (({'date':'2027-02-22'},('2027-02-22','11:00')),
                                   ({'time':'14:00'},('2027-02-25','14:00')),
                                   ({'date':'2027-02-23','time':'15:00'},('2027-02-23','15:00'))):
            initial=self.generate({'coaching':{'key':'weekday:3:2027-02-25','time':'11:00'}})
            retained={k:{f:v[f] for f in ('date','time')} for k,v in initial['preferences'].items() if k!='coaching:2027-02'}
            result=self.generate({'coaching':{'key':'weekday:3:2027-02-25','time':'11:00','exceptions':{'coaching:2027-02':exception}}},selections=retained)
            self.assertTrue(result['complete'])
            self.assertEqual(tuple(result['preferences']['coaching:2027-02'][f] for f in ('date','time')),expected)
            for key in retained:self.assertEqual(result['preferences'][key],initial['preferences'][key])

    def test_global_day_time_changes_recalculate_all_months_and_remove_old_overrides(self):
        for key,clock in (('weekday:0:2027-02-22','11:00'),('weekday:3:2027-02-25','13:00'),('weekday:1:2027-02-23','14:00')):
            result=self.generate({'coaching':{'key':key,'time':clock}})
            self.assertTrue(result['complete'])
            self.assertTrue(all(date.fromisoformat(v['date']).weekday()==int(key.split(':')[1]) and v['time']==clock for v in result['preferences'].values()))

    def test_invalid_date_time_foreign_month_and_unavailable_slot_cannot_be_saved(self):
        for exception in ({'date':'2027-02-19'},{'date':'2027-03-25'},{'date':'2027-05-25'}):
            result=self.generate({'coaching':{'key':'25','time':'11:00','exceptions':{'coaching:2027-02':exception}}})
            self.assertFalse(result['complete'])
            self.assertNotIn('coaching:2027-02',result['preferences'])
        for value in ({'date':'2027-02-30'},{'time':'05:00'},{'date':'2027-02-21','staffUuid':'invented'},[],50):
            with self.assertRaises(ValueError):
                recurring.normalize({'coaching':{'key':'25','time':'11:00','exceptions':{'coaching:2027-02':value}}},'marketing')
        _,available=prepared();available['coaching:2027-02']['2027-02-21']=[]
        result=self.generate({'coaching':{'key':'25','time':'11:00','exceptions':{'coaching:2027-02':{'date':'2027-02-21'}}}},available)
        self.assertNotIn('coaching:2027-02',result['preferences'])

    def test_retained_selection_is_not_silently_replaced_if_availability_changes(self):
        result=self.generate({'coaching':{'key':'25','time':'11:00'}})
        retained={k:{f:v[f] for f in ('date','time')} for k,v in result['preferences'].items()}
        _,available=prepared();available['coaching:2027-03']['2027-03-25']=[]
        result=self.generate({'coaching':{'key':'25','time':'11:00'}},available,selections=retained)
        self.assertFalse(result['complete']);self.assertNotIn('coaching:2027-03',result['preferences'])
        self.assertEqual(result['preferences']['coaching:2027-02']['date'],'2027-02-25')
        with self.assertRaises(ValueError):self.generate({'coaching':{'key':'25','time':'11:00'}},selections={'other-learner':{'date':'2027-02-25','time':'11:00'}})

    def test_month_without_any_available_date_blocks_only_completion_and_preserves_other_choices(self):
        _,available=prepared()
        available['coaching:2027-02']={day:[] for day in available['coaching:2027-02']}
        result=self.generate({'coaching':{'key':'25','time':'11:00'}},available)
        self.assertFalse(result['complete'])
        self.assertEqual(result['preferences']['coaching:2027-03']['date'],'2027-03-25')
        self.assertEqual(next(i for i in result['issues'] if i['id']=='coaching:2027-02')['alternativeDates'],{})

    def test_date_exceptions_do_not_change_progress_review_or_project_rules(self):
        for category,kind,key in (('project','coaching','last:4'),):
            with self.assertRaises(ValueError):recurring.normalize({kind:{'key':key,'time':'11:00','exceptions':{'x':{'date':'2027-02-25'}}}},category)
        for category in ('marketing','project'):
            self.assertEqual(recurring.normalize({'progress':{'key':'2','time':'11:00','exceptions':{'x':{'date':'2027-03-03'}}}},category)['progress']['exceptions']['x']['date'],'2027-03-03')
        for code in ('APM_L4','PCP_L6'):
            self.assertEqual(recurring.rules(fixture(code))['version'],4)
            self.assertEqual(recurring.rules(fixture(code))['weekdays'],[2,3,4])
        for code in ('ME_L4','MM_L6'):
            progress=[r for r in requirements(fixture(code),NOW.date())[0] if r['type']=='progress']
            self.assertTrue(all(int(d[-2:])<=14 for r in progress for d in r['dates']))

    def test_global_recalculation_preserves_confirmed_and_historical_records(self):
        required,available=prepared()
        current={'status':'ready','schedulingRules':{'category':'marketing'},'requirements':required,
            'preferences':{'coaching:2027-02':{'date':'2027-02-25','time':'11:00','status':'confirmed','externalEventId':'existing'},
                           'coaching:2027-03':{'date':'2027-03-25','time':'11:00','status':'historical'}}}
        before=deepcopy(current)
        result=service.preview(current,{'coaching':{'key':'20','time':'13:00'}},available=available)
        self.assertNotIn('coaching:2027-02',result['preferences'])
        self.assertNotIn('coaching:2027-03',result['preferences'])
        self.assertEqual(current,before)
