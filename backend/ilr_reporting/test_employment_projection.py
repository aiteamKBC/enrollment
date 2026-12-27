"""Dated onboarding employment answers in the editable ILR projection."""
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from enrolment_api.employment_status_history import HISTORY_KEY
from enrolment_api.ilr_effective_dates import EMPLOYMENT_FIRST_SAVED_KEY
from ilr_reporting.phase4b_service import _learner_reporting_fields


class EmploymentProjectionTests(SimpleTestCase):
    def test_dated_onboarding_is_projected_once_without_creating_history(self):
        details = SimpleNamespace(pk=2, highest_qualification='', health_condition_codes=[],
                                  legal_sex='', ethnicity='', long_term_disability=None,
                                  postcode_prior_to_enrolment='', national_insurance_number='')
        draft = {EMPLOYMENT_FIRST_SAVED_KEY: '2026-12-27T10:00:00+00:00'}
        extended = SimpleNamespace(pk=3, updated_at=SimpleNamespace(isoformat=lambda: 'updated'),
                                   wizard_draft=draft)
        learner = SimpleNamespace(legal_sex='', date_of_birth='', current_postcode='',
                                  national_insurance_number='', address_line_1='',
                                  address_line_2='', address_line_3='', address_line_4='',
                                  phone_number='', email='')
        prepared = {'details': details, 'personal': None, 'extended': extended,
                    'plr': None, 'programme_start': date(2026, 12, 30)}
        onboarding = {'employmentStatus': 'Not known / not provided'}
        with patch('ilr_reporting.phase4b_service.ilr_details_draft', return_value=onboarding):
            result = _learner_reporting_fields(4, learner, prepared=prepared)
        self.assertEqual([(row['employmentStatusCode'], row['dateStatusApplies'])
                          for row in result['employment_records']], [('98', '2026-12-27')])
        self.assertNotIn(HISTORY_KEY, draft)
        with patch('ilr_reporting.phase4b_service.ilr_details_draft',
                   return_value={'employmentStatus': 'In paid employment', 'jobTitle': 'Tutor'}):
            changed = _learner_reporting_fields(4, learner, prepared=prepared)
        self.assertNotEqual(result['source_manifest']['wizard_details'],
                            changed['source_manifest']['wizard_details'])

        draft[HISTORY_KEY] = [{'employmentStatus': 'Not known / not provided',
                               'dateStatusApplies': '2026-12-27'}]
        with patch('ilr_reporting.phase4b_service.ilr_details_draft', return_value=onboarding):
            result = _learner_reporting_fields(4, learner, prepared=prepared)
        self.assertEqual(len(result['employment_records']), 1)
