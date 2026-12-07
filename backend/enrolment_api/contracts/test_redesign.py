"""Read-only regressions for the unapproved seven-step successor format."""
from copy import deepcopy

import fitz
from django.test import SimpleTestCase

from .domain import ContractConflict, issuance_missing, validated_answers
from .form_layout import field_applies
from .pdf import render_builder_preview
from .template_management import blank_content, redesigned_content, validate_content


class ContractRedesignTests(SimpleTestCase):
    def setUp(self):
        self.original = blank_content()
        self.content = redesigned_content(self.original)
        self.layout = self.content['formLayout']

    def test_original_format_remains_valid_and_successor_is_unapproved(self):
        self.assertEqual(validate_content(self.original)['schemaVersion'], 1)
        self.assertEqual(self.content['schemaVersion'], 2)
        self.assertEqual(self.content['legalStatus'], 'draft')
        self.assertEqual(len(self.layout), 6)
        self.assertEqual([row['title'] for row in self.layout], [
            'Agreement & Parties', 'Apprenticeship Programme & Modules',
            'Funding Arrangement & Eligibility', 'Line Manager & Functional Skills',
            'Employer Responsibilities', 'Terms, Privacy & Declarations'])
        self.assertEqual(len({item['path'] for section in self.layout for item in section['fields']}), 55)

    def test_expiry_and_employee_count_are_typed_and_old_date_is_preserved_hidden(self):
        by_path = {item['path']: item for section in self.layout for item in section['fields']}
        self.assertEqual([row['value'] for row in by_path['organisation.agreement_expiry_rule']['options']],
                         ['no_expiry', 'full_programme'])
        self.assertFalse(by_path['organisation.agreement_expires_at']['visible'])
        self.assertTrue(by_path['organisation.size']['required'])
        with self.assertRaises(ValueError):
            validated_answers({'organisation': {'size': 0}})
        self.assertEqual(validated_answers({'organisation': {'size': 1}})['organisation']['size'], 1)

    def test_conditional_funding_and_functional_skills_do_not_infer_answers(self):
        by_path = {item['path']: item for section in self.layout for item in section['fields']}
        self.assertFalse(field_applies(by_path['funding.transfer_subsidy'], {'funding': {'option': 'levy'}}))
        self.assertTrue(field_applies(by_path['funding.transfer_subsidy'], {'funding': {'option': 'levy_transfer'}}))
        self.assertFalse(field_applies(by_path['functional_skills.english'], {'functional_skills': {'opt_in': False}}))
        self.assertTrue(field_applies(by_path['functional_skills.english'], {'functional_skills': {'opt_in': True}}))
        missing = issuance_missing({}, False, verified_email=True, form_layout=self.layout)
        self.assertIn('functional_skills_choice', missing)
        self.assertIn('funding_arrangement_missing', missing)
        self.assertIn('programme_modules_missing', missing)

    def test_publication_stays_blocked_for_incomplete_legal_text(self):
        with self.assertRaises(ContractConflict):
            validate_content(self.content, publishing=True)

    def test_available_legal_wording_is_copied_without_edits(self):
        original = deepcopy(self.original)
        original['termsParts'] = [{'number': 1, 'heading': 'Original Part 1',
                                   'body': '**1. Original clause**\nOriginal contractual wording.'}]
        original['sourceStatements'] = {'marketing': 'Original optional marketing wording.'}
        original = validate_content(original)
        changed = redesigned_content(original)
        self.assertEqual(changed['termsParts'], original['termsParts'])
        self.assertEqual(changed['sourceHash'], original['sourceHash'])
        self.assertEqual(changed['contractDeclarations'][-1],
                         {'key': 'marketing', 'text': 'Original optional marketing wording.', 'required': False})

    def test_pdf_contains_seven_sections_modules_and_authored_builder_clauses(self):
        content = deepcopy(self.content)
        content['builderSections'] = [{
            'key': 'parties', 'heading': 'Fictional builder note',
            'body': 'The provider is {{provider.name}}.', 'clauses': [],
        }]
        # Use the Builder validator so the test exercises supported authored content.
        content = validate_content(content)
        document = fitz.open(stream=render_builder_preview(content), filetype='pdf')
        text = '\n'.join(page.get_text() for page in document)
        for heading in ('Agreement & Parties', 'Apprenticeship Programme & Modules',
                        'Funding Arrangement & Eligibility', 'Line Manager & Functional Skills',
                        'Employer Responsibilities', 'Terms, Privacy & Declarations', 'Review & Sign'):
            self.assertIn(heading, text)
        self.assertIn('Fictional module one', text)
        self.assertIn('Fictional builder note', text)
        self.assertIn('The provider is Kent Business College', text)
