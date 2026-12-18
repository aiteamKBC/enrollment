from datetime import date
from types import SimpleNamespace
from unittest import TestCase

from .duration import DurationError, calculate_dates


class ProgrammeDurationTests(TestCase):
    def setUp(self):
        self.cohort = SimpleNamespace(pk='home', start_date=date(2027, 2, 1),
            effective_training_end_date=date(2028, 6, 30), training_duration_months=17,
            epa_period=5, epa_unit='months')
        self.plan = {'available': True, 'homeCohort': {'id': 'home', 'start': '2027-02-01', 'end': '2028-06-30'},
            'modules': [
                {'moduleId': 'strategy', 'plannedHours': '190', 'deliveryId': 'strategy-home'},
                {'moduleId': 'commercial', 'plannedHours': '131.53', 'deliveryId': 'commercial-home',
                 'durationWeeks': 16, 'start': '2027-10-13', 'end': '2028-01-26'},
                {'moduleId': 'ai', 'plannedHours': '133', 'deliveryId': 'ai-home'},
            ], 'deliveries': [
                {'id': 'strategy-home', 'requiredModuleId': 'strategy', 'start': '2027-02-03', 'end': '2027-06-09'},
                {'id': 'commercial-home', 'requiredModuleId': 'commercial', 'start': '2027-10-13', 'end': '2028-01-26'},
                {'id': 'ai-home', 'requiredModuleId': 'ai', 'start': '2028-02-02', 'end': '2028-05-30'},
                {'id': 'ai-alt', 'requiredModuleId': 'ai', 'start': '2027-09-27', 'end': '2028-01-23'},
            ]}

    def calculate(self, **changes):
        args = {'start_date': '2026-12-18', 'reductions': [], 'selections': [], 'projected_hours': '454.53'}
        args.update(changes)
        return calculate_dates(self.plan, self.cohort, **args)

    def test_booking_date_and_evidenced_admin_date_recalculate_both_ends(self):
        booked = self.calculate()
        manual = self.calculate(start_date='2027-02-01')
        self.assertEqual(booked['originalPracticalEndDate'], '2028-05-17')
        self.assertEqual(manual['originalPracticalEndDate'], '2028-06-30')
        self.assertEqual(booked['practicalTrainingEndDate'], '2028-05-30')
        self.assertEqual(booked['apprenticeshipEndDate'], '2028-10-30')
        self.assertEqual(manual['apprenticeshipEndDate'], '2028-11-30')

    def test_full_module_reduction_and_alternative_delivery(self):
        result = self.calculate(
            reductions=[{'moduleId': 'commercial', 'reducedHours': '131.53'}],
            selections=[{'moduleId': 'ai', 'deliveryId': 'ai-alt'}],
            projected_hours='323')
        self.assertEqual(result['nominalRemovedWeeks'], 16)
        self.assertEqual(result['calendarReductionDays'], 106)
        self.assertEqual(result['practicalTrainingEndDate'], '2028-02-01')
        self.assertEqual(result['apprenticeshipEndDate'], '2028-07-01')
        self.assertEqual(result['lastRequiredActivityDate'], '2028-01-23')

    def test_remaining_home_delivery_limits_shortening(self):
        result = self.calculate(reductions=[{'moduleId': 'commercial', 'reducedHours': '131.53'}],
                                projected_hours='323')
        self.assertEqual(result['practicalTrainingEndDate'], '2028-05-30')
        self.assertTrue(result['scheduleLimited'])
        self.assertEqual(result['actualShorteningDays'], 0)

    def test_overlapping_exclusions_count_union_once(self):
        self.plan['modules'].append({'moduleId': 'overlap', 'plannedHours': '10', 'deliveryId': 'overlap-home',
                                     'durationWeeks': 3, 'start': '2028-01-10', 'end': '2028-01-30'})
        self.plan['deliveries'].append({'id': 'overlap-home', 'requiredModuleId': 'overlap',
                                        'start': '2028-01-10', 'end': '2028-01-30'})
        result = self.calculate(reductions=[{'moduleId': 'commercial', 'reducedHours': '131.53'},
                                            {'moduleId': 'overlap', 'reducedHours': '10'}],
                                selections=[{'moduleId': 'ai', 'deliveryId': 'ai-alt'}], projected_hours='313')
        self.assertEqual(result['nominalRemovedWeeks'], 19)
        self.assertEqual(result['calendarReductionDays'], 110)

    def test_funding_floor_and_schedule_integrity_fail_closed(self):
        with self.assertRaisesRegex(DurationError, '187-hour'):
            self.calculate(projected_hours='186.99')
        with self.assertRaisesRegex(DurationError, 'after a required'):
            self.calculate(start_date='2027-03-01')
        self.cohort.effective_training_end_date = date(2028, 7, 1)
        with self.assertRaisesRegex(DurationError, 'changed after'):
            self.calculate()

    def test_month_end_and_minimum_practical_period(self):
        self.cohort.start_date = date(2027, 1, 31)
        self.plan['homeCohort']['start'] = '2027-01-31'
        self.cohort.training_duration_months = 8
        self.assertEqual(self.calculate(start_date='2027-02-01')['originalPracticalEndDate'], '2027-09-30')
        self.plan['modules'][2].update({'durationWeeks': 17, 'start': '2028-02-02', 'end': '2028-05-30'})
        with self.assertRaisesRegex(DurationError, 'funding minimum'):
            self.calculate(start_date='2027-02-01',
                reductions=[{'moduleId': 'commercial', 'reducedHours': '131.53'},
                            {'moduleId': 'ai', 'reducedHours': '133'}], projected_hours='190')

    def test_part_time_work_extends_the_minimum_using_calendar_days(self):
        result = self.calculate(weekly_hours='20')
        self.assertEqual(result['minimumPracticalEndDate'], '2027-12-17')
        with self.assertRaisesRegex(DurationError, 'funding minimum'):
            self.calculate(weekly_hours='10')
