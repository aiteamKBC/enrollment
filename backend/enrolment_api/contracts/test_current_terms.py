"""The employer-signed snapshot must remain immutable when approvals change."""
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from .current_terms import approved_terms_conflict


class CurrentTermsTests(SimpleTestCase):
    def setUp(self):
        self.learner = SimpleNamespace(learner_start_date='2026-12-18',
                                       apprenticeship_end_date='2028-07-01')
        self.programme = {'planned_start_date': '2027-02-01',
                          'planned_end_date': '2028-11-30', 'total_cost': '9000.00'}
        self.review = {'programmeDatesApproval': {'status': 'approved',
                       'startDate': '2026-12-18', 'apprenticeshipEndDate': '2028-07-01'}}

    def test_later_approved_dates_flag_the_frozen_contract(self):
        with patch('programme_suitability.learner_price.approved_quote', return_value=None):
            self.assertIn('dates differ', approved_terms_conflict(self.programme, self.learner, self.review))

    def test_later_approved_price_flags_the_frozen_contract(self):
        self.programme.update(planned_start_date='2026-12-18', planned_end_date='2028-07-01')
        with patch('programme_suitability.learner_price.approved_quote', return_value={'total_cost': '7068.74'}):
            self.assertIn('price differs', approved_terms_conflict(self.programme, self.learner, self.review))

    def test_unapproved_values_do_not_retroactively_block_a_signed_issue(self):
        with patch('programme_suitability.learner_price.approved_quote', return_value=None):
            self.assertEqual(approved_terms_conflict(self.programme, self.learner, {}), '')
