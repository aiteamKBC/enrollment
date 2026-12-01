"""Versioned form configuration and PDF coverage without database access."""
from copy import deepcopy
from datetime import datetime, timezone

from django.test import SimpleTestCase

from .domain import ContractConflict, issuance_missing, validated_answers
from .form_layout import default_layout, field_applies, validate_layout
from .pdf import render_issued
from .test_phase8 import fictional_content


FIELD = 'custom.11111111111111111111111111111111'
SECTION = 'custom-22222222222222222222222222222222'


def layout_with_custom():
    layout = default_layout()
    layout.insert(2, {'key': SECTION, 'title': 'Fictional workplace details',
        'description': 'Test-only employer question.', 'visible': True,
        'fields': [{'path': FIELD, 'label': 'Fictional training location',
            'description': 'Use a test answer.', 'kind': 'text', 'required': True,
            'visible': True, 'when': {'path': 'line_manager.same_as_representative', 'equals': False},
            'includeInPdf': True, 'options': []}]})
    return layout


class DynamicBuilderTests(SimpleTestCase):
    def test_funding_route_must_match_known_levy_status(self):
        levy = {'organisation': {'levy_status': 'yes'}, 'funding': {'option': 'non_levy'}}
        non_levy = {'organisation': {'levy_status': 'no'}, 'funding': {'option': 'levy'}}
        transfer = {'organisation': {'levy_status': 'no'}, 'funding': {'option': 'levy_transfer'}}
        self.assertIn('funding_route_conflicts_with_levy_status', issuance_missing(levy, False))
        self.assertIn('funding_route_conflicts_with_levy_status', issuance_missing(non_levy, False))
        self.assertNotIn('funding_route_conflicts_with_levy_status', issuance_missing(transfer, False))

    def test_custom_section_condition_and_required_answer(self):
        layout = validate_layout(layout_with_custom())
        self.assertEqual(layout[2]['key'], SECTION)
        answers = {'line_manager': {'same_as_representative': False}}
        self.assertTrue(field_applies(layout[2]['fields'][0], answers))
        self.assertIn(f'{FIELD}_missing', issuance_missing(answers, False, form_layout=layout))
        answers['custom'] = {FIELD.split('.')[1]: 'Fictional site'}
        self.assertNotIn(f'{FIELD}_missing', issuance_missing(answers, False, form_layout=layout))
        answers['line_manager']['same_as_representative'] = True
        self.assertFalse(field_applies(layout[2]['fields'][0], answers))
        self.assertNotIn(f'{FIELD}_missing', issuance_missing({'line_manager': {'same_as_representative': True}},
            False, form_layout=layout))

    def test_system_mappings_and_funding_codes_remain_protected(self):
        layout = layout_with_custom()
        funding = next(item for section in layout for item in section['fields'] if item['path'] == 'funding.option')
        funding['options'][0]['description'] = 'Fictional presentation change.'
        self.assertEqual(validate_layout(layout)[3]['fields'][5]['options'][0]['value'], 'levy')
        funding['options'][0]['value'] = 'invented'
        with self.assertRaises(ContractConflict): validate_layout(layout)
        layout = layout_with_custom()
        name = next(item for section in layout for item in section['fields'] if item['path'] == 'organisation.name')
        name['includeInPdf'] = False
        with self.assertRaises(ContractConflict): validate_layout(layout)

    def test_custom_display_types_and_invalid_conditions(self):
        layout = layout_with_custom()
        field = layout[2]['fields'][0]
        field.update(kind='headline', required=False, when=None)
        self.assertEqual(validate_layout(layout)[2]['fields'][0]['kind'], 'headline')
        field['required'] = True
        with self.assertRaises(ContractConflict): validate_layout(layout)
        field.update(kind='text', required=False, when={'path': 'declarations.employer', 'equals': True})
        with self.assertRaises(ContractConflict): validate_layout(layout)
        self.assertEqual(validated_answers({'custom': {FIELD.split('.')[1]: 3}})['custom'][FIELD.split('.')[1]], 3)

    def test_pdf_reflects_custom_section_order_and_exclusions(self):
        import fitz
        content = fictional_content()
        layout = layout_with_custom()
        layout[2]['fields'][0]['required'] = False
        content['formLayout'] = validate_layout(layout)
        answers = {'organisation': {'name': 'Fictional Example Ltd'},
            'representative': {'name': 'Morgan Example', 'email': 'morgan@example.test', 'phone': '07000 000010'},
            'line_manager': {'same_as_representative': True, 'name': 'Morgan Example'},
            'functional_skills': {'opt_in': True, 'english': True, 'maths': False},
            'custom': {FIELD.split('.')[1]: 'Fictional site'}}
        snapshot = {'templateContent': deepcopy(content), 'termsVersion': content['termsVersion'],
                    'contractAnswers': deepcopy(answers)}
        pdf = render_issued(snapshot, issue_id='fictional-builder',
                            issued_at=datetime(2026, 11, 30, tzinfo=timezone.utc))
        with fitz.open(stream=pdf, filetype='pdf') as document:
            text = '\n'.join(page.get_text() for page in document)
        self.assertLess(text.index('Fictional workplace details'), text.index('Programme & Funding'))
        self.assertNotIn('Fictional training location', text)  # conditional rule is false
        self.assertGreaterEqual(text.count('morgan@example.test'), 2)  # representative and derived manager email
        self.assertGreaterEqual(text.count('07000 000010'), 2)
        self.assertIn('Not provided / not applicable', text)  # optional company number
        self.assertIn('Fictional employer declaration', text)
        self.assertIn('I confirm the employer declaration', text)
        answers['line_manager']['same_as_representative'] = False
        snapshot['contractAnswers'] = answers
        with fitz.open(stream=render_issued(snapshot, issue_id='fictional-builder',
                           issued_at=datetime(2026, 11, 30, tzinfo=timezone.utc)), filetype='pdf') as document:
            text = '\n'.join(page.get_text() for page in document)
        self.assertIn('Fictional training location', text)
        self.assertIn('Fictional site', text)
        content['formLayout'][2]['fields'][0]['includeInPdf'] = False
        snapshot['templateContent'] = content
        with fitz.open(stream=render_issued(snapshot, issue_id='fictional-builder',
                           issued_at=datetime(2026, 11, 30, tzinfo=timezone.utc)), filetype='pdf') as document:
            text = '\n'.join(page.get_text() for page in document)
        self.assertNotIn('Fictional training location', text)
        answers['functional_skills'] = {'opt_in': False, 'english': True, 'maths': True}
        snapshot['contractAnswers'] = answers
        with fitz.open(stream=render_issued(snapshot, issue_id='fictional-builder',
                           issued_at=datetime(2026, 11, 30, tzinfo=timezone.utc)), filetype='pdf') as document:
            text = '\n'.join(page.get_text() for page in document)
        self.assertNotIn('English\nYes', text)
