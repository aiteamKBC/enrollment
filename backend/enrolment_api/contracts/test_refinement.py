"""Synthetic regressions for the successor layout without private legal sources."""
from copy import deepcopy

import fitz
from django.test import SimpleTestCase

from enrolment_api.document_templates.registry import digest
from .domain import ContractConflict, issuance_missing
from .form_layout import field_applies, redesign_layout
from .pdf import render_issued
from .pdf_test_fixtures import render_fixture_pdf
from .template_management import blank_content, redesigned_content, validate_content


class ContractRefinementTests(SimpleTestCase):
    def setUp(self):
        self.previous = redesigned_content(blank_content())
        self.previous_hash = digest(self.previous)
        self.content = deepcopy(self.previous)
        self.content['formLayout'] = redesign_layout(refined=True)
        self.content = validate_content(self.content)

    def test_predecessor_remains_valid_and_successor_is_unapproved(self):
        self.assertEqual(digest(self.previous), self.previous_hash)
        self.assertEqual(digest(validate_content(self.previous)), self.previous_hash)
        self.assertNotEqual(digest(self.content), self.previous_hash)
        self.assertEqual(self.previous['schemaVersion'], self.content['schemaVersion'])
        self.assertEqual(len(self.content['formLayout']), 6)
        self.assertEqual(self.content['legalStatus'], 'draft')
        self.assertEqual(len({item['path'] for section in self.content['formLayout']
                              for item in section['fields']}), 61)

    def test_shared_standard_and_each_terms_part_are_distinct_mandatory_answers(self):
        layout = self.content['formLayout']
        by_path = {item['path']: item for section in layout for item in section['fields']}
        for path in ['programme.standard_sequence_shared', 'programme.accepted',
                     *[f'declarations.terms_part_{n}_accepted' for n in range(1, 6)]]:
            self.assertTrue(by_path[path]['required'])
            self.assertTrue(by_path[path]['visible'])
        missing = issuance_missing({}, verified_email=True, form_layout=layout)
        for path in ['programme.standard_sequence_shared',
                     *[f'declarations.terms_part_{n}_accepted' for n in range(1, 6)]]:
            self.assertIn(f'{path}_missing', missing)
        self.assertNotIn('programme.standard_sequence_shared_missing',
                         issuance_missing({}, verified_email=True,
                                          form_layout=self.previous['formLayout']))

    def test_funding_conditions_and_seven_criteria_remain(self):
        by_path = {item['path']: item for section in self.content['formLayout']
                   for item in section['fields']}
        self.assertEqual(len(by_path['funding.eligibility_confirmed']['description'].splitlines()), 7)
        for route in ('levy', 'non_levy'):
            self.assertFalse(field_applies(by_path['funding.transfer_subsidy'],
                                           {'funding': {'option': route}}))
        self.assertTrue(field_applies(by_path['funding.transfer_subsidy'],
                                      {'funding': {'option': 'levy_transfer'}}))
        self.assertTrue(field_applies(by_path['funding.sending_employer_name'],
                                      {'funding': {'option': 'levy_transfer'}}))

    def test_synthetic_pdf_shows_confirmation_but_unapproved_terms_cannot_issue(self):
        pdf = render_fixture_pdf(self.content)
        with fitz.open(stream=pdf, filetype='pdf') as document:
            text = ' '.join(' '.join(page.get_text() for page in document).split())
            self.assertIn('proposed training sequence have been shared', text)
            self.assertIn('Funding eligibility criteria', text)
        with self.assertRaises(ContractConflict):
            render_issued({'templateContent': self.content,
                           'termsVersion': self.content['termsVersion'],
                           'contractAnswers': {}}, issue_id='fictional', issued_at=None)
