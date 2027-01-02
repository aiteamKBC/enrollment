"""Phase 7 guards that do not need any live or isolated database connection."""
import os
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import RequestFactory, SimpleTestCase
from django.urls import Resolver404, resolve

from login.api_gate import rule_for
from . import http_api, prerequisite, template_management
from .domain import ContractConflict
from .form_layout import default_layout, redesign_layout, validate_layout


class Phase7GuardTests(SimpleTestCase):
    def test_retired_routes_are_unregistered(self):
        for path in ('admin/templates/revisions/', 'admin/templates/revisions/compare/',
                     'admin/templates/revisions/fork/', 'admin/templates/preview/',
                     'admin/templates/preview/pdf/', 'external/draft/confirm/',
                     'external/invitations/00000000-0000-4000-8000-000000000001/otp/'):
            with self.subTest(path=path), self.assertRaises(Resolver404):
                resolve(f'/{path}', urlconf='enrolment_api.contracts.urls')

    def test_explicit_checkpoint_settings_are_supported_on_legacy_and_current_layouts(self):
        for layout in (default_layout(), redesign_layout(refined=True)):
            with self.subTest(section=layout[0]['key']):
                field = next(row for row in layout[0]['fields'] if row['path'] == 'organisation.name')
                field['saveCheckpoint'] = True
                validated = validate_layout(layout)
                saved = next(row for row in validated[0]['fields'] if row['path'] == 'organisation.name')
                self.assertIs(saved['saveCheckpoint'], True)
                terms = next(row for row in layout[-1]['fields'] if row['path'] == 'declarations.terms_accepted')
                terms['saveCheckpoint'] = True
                with self.assertRaisesRegex(ContractConflict, 'save checkpoint'):
                    validate_layout(layout)

    def test_external_gate_is_narrow_and_default_off(self):
        path = '/enrolment_api/contracts/external/draft/'
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('CONTRACT_PHASE7_API_ENABLED', None)
            self.assertIsNotNone(rule_for(path))
        with patch.dict(os.environ, {'CONTRACT_PHASE7_API_ENABLED': '1'}):
            self.assertIsNone(rule_for(path))
            self.assertIsNotNone(rule_for('/enrolment_api/contracts/admin/'))
            self.assertIsNotNone(rule_for('/enrolment_api/eligibility-applications/'))

    def test_isolated_guard_rejects_other_settings(self):
        with patch.dict(os.environ, {'CONTRACT_PHASE7_API_ENABLED': '1'}):
            self.assertFalse(http_api.isolated_database())

    def test_standard_guard_requires_explicit_approval_and_complete_schema(self):
        with patch.dict(os.environ, {
                'CONTRACT_STANDARD_RUNTIME_ENABLED': '1',
                'CONTRACT_STANDARD_SCHEMA_APPROVED': '0'}):
            self.assertFalse(http_api.standard_database())
        connection = MagicMock()
        connection.settings_dict = {'ENGINE': 'django.db.backends.postgresql'}
        cursor = connection.cursor.return_value.__enter__.return_value
        models = (http_api.Contract, http_api.ContractScope, http_api.EmployerMembership,
                  http_api.ManagerAssignment, http_api.ContractInvitation,
                  http_api.ContractSignature,
                  http_api.ContractRequirement, http_api.ContractEvent,
                  http_api.Organisation, http_api.OrganisationContact,
                  http_api.TemplateDraft, http_api.TemplateDraftRevision, http_api.TemplateVersion)
        columns = [(model._meta.db_table.rsplit('"', 1)[-1], field.column)
                   for model in models for field in model._meta.concrete_fields]
        with patch.dict(os.environ, {
                'CONTRACT_STANDARD_RUNTIME_ENABLED': '1',
                'CONTRACT_STANDARD_SCHEMA_APPROVED': '1'}), \
             patch.object(http_api.settings, 'CONTRACT_PHASE7_ISOLATED', False, create=True), \
             patch.object(http_api, 'connections', {'enrolment': connection}):
            cursor.fetchall.return_value = [row for row in columns if row != ('Organisations', 'Name')]
            self.assertFalse(http_api.standard_database())
            cursor.fetchall.return_value = columns
            self.assertTrue(http_api.standard_database())

    def test_standard_rollout_follows_published_layout_and_automatic_cutoff(self):
        layout = {'contractRollout': {'minLearnerId': 1612, 'legacyVersion': 26},
                  'steps': [{'slug': 'contract-of-services', 'hidden': False}]}
        connection = MagicMock()
        with patch('enrolment_api.contracts.http_api.isolated_database', return_value=False), \
             patch.object(prerequisite, 'connections', {'enrolment': connection}), \
             patch('enrolment_api.wizard_layout.read_current', return_value=(27, layout, None, None)):
            self.assertFalse(prerequisite.selected_for_rollout(1611))
            self.assertTrue(prerequisite.selected_for_rollout(1612))
            layout['steps'][0]['hidden'] = True
            self.assertFalse(prerequisite.selected_for_rollout(1612))

    def test_new_learner_without_assessment_evidence_has_not_started(self):
        learner = SimpleNamespace(english_assessments=None, maths_assessments=None,
                                  ict_assessments=None)
        rows = MagicMock()
        rows.exclude.return_value = rows
        rows.exists.return_value = False
        rows.only.return_value = []
        with patch.object(prerequisite.BksbInitialAssessment.objects, 'using') as using:
            using.return_value.filter.return_value = rows
            self.assertFalse(prerequisite.assessment_started(1628, learner))

    def test_existing_bksb_attempt_remains_started(self):
        rows = MagicMock()
        rows.exclude.return_value = rows
        rows.exists.return_value = True
        with patch.object(prerequisite.BksbInitialAssessment.objects, 'using') as using:
            using.return_value.filter.return_value = rows
            self.assertTrue(prerequisite.assessment_started(1628))

    def test_admin_requires_staff_role_and_grant(self):
        request = RequestFactory().get('/enrolment_api/contracts/admin/')
        request.login_account = SimpleNamespace(pk=1, role='learner', subject_type='learner', is_active=True)
        with patch.object(http_api, '_accesses_of', return_value={'enrolment'}):
            self.assertIsNone(http_api.admin_account(request))
        request.login_account = SimpleNamespace(pk=1, role='admin', subject_type='staff', is_active=True)
        with patch.object(http_api, '_accesses_of', return_value=set()):
            self.assertIsNone(http_api.admin_account(request))
        with patch.object(http_api, '_accesses_of', return_value={'enrolment'}):
            self.assertIs(http_api.admin_account(request), request.login_account)

    def test_incomplete_legal_content_cannot_publish(self):
        blank = template_management.blank_content()
        with self.assertRaises(ContractConflict):
            template_management.validate_content(blank, publishing=True)
        blank.update(termsVersion='synthetic', termsParts=[{'number': number,
            'heading': f'Fictional part {number}', 'body': 'Fictional test only'} for number in range(1, 6)],
                     completeParts=[1, 2, 3, 4, 5],
                     contractDeclarations=[{'key': key, 'text': key, 'required': True}
                                           for key in ('authority', 'employer', 'terms')])
        self.assertEqual(template_management.validate_content(blank, publishing=True)['termsVersion'], 'synthetic')
        blank['termsParts'][4]['body'] = ''
        with self.assertRaises(ContractConflict):
            template_management.validate_content(blank, publishing=True)
        blank['termsParts'][4]['body'] = 'Fictional test only'
        blank['contractDeclarations'][0]['required'] = False
        with self.assertRaises(ContractConflict):
            template_management.validate_content(blank, publishing=True)

    def test_optional_consent_cannot_become_mandatory(self):
        content = template_management.blank_content()
        content['contractDeclarations'] = [{'key': 'logo', 'text': 'Fictional consent', 'required': True}]
        with self.assertRaises(ContractConflict):
            template_management.validate_content(content)

    def test_builder_fields_are_checked_and_rendered_without_changing_terms(self):
        import fitz
        from .pdf_test_fixtures import render_fixture_pdf
        content = template_management.blank_content()
        content['termsVersion'] = 'FICTIONAL-UNIT-TEST'
        content['termsParts'] = [{'number': number, 'heading': f'Part {number}',
                                  'body': f'Fictional original clause {number}.'} for number in range(1, 6)]
        content['builderSections'] = [{'key': 'parties', 'heading': 'Fictional parties supplement',
                                       'body': 'Employer: {{organisation.name}}.'}]
        clean = template_management.validate_content(content)
        self.assertEqual(clean['termsParts'], content['termsParts'])
        pdf = fitz.open(stream=render_fixture_pdf(clean), filetype='pdf')
        text = '\n'.join(page.get_text() for page in pdf)
        self.assertIn('Fictional Example Employer Ltd', text)
        self.assertIn('Fictional original clause 5.', text)
        content['builderSections'][0]['body'] = '{{login.password}}'
        with self.assertRaises(ContractConflict):
            template_management.validate_content(content)

    def test_builder_sections_clauses_and_placeholders_render_without_mutating_legal_parts(self):
        import fitz
        from .pdf import _builder_text
        from .pdf_test_fixtures import render_fixture_pdf
        from reportlab.lib.styles import ParagraphStyle
        content = template_management.blank_content()
        content['termsVersion'] = 'FICTIONAL-EDITOR-TEST'
        content['termsParts'] = [{'number': number, 'heading': f'Part {number}',
                                  'body': f'Fictional legal source {number}.'} for number in range(1, 6)]
        content['builderSections'] = [
            {'key': 'parties', 'heading': 'Parties', 'body': '', 'clauses': [
                {'id': 'first', 'body': 'The employer is {{organisation.name}}.'},
                {'id': 'second', 'body': 'The provider is {{provider.name}}.'}]},
            {'key': 'custom-12345678', 'heading': 'Fictional appendix', 'body': '', 'clauses': [
                {'id': 'third', 'body': '- First item\n- Second item'}]},
        ]
        clean = template_management.validate_content(content)
        self.assertEqual(clean['termsParts'], content['termsParts'])
        self.assertEqual([row['key'] for row in clean['builderSections']], ['parties', 'custom-12345678'])
        pdf = fitz.open(stream=render_fixture_pdf(clean), filetype='pdf')
        rendered = '\n'.join(page.get_text() for page in pdf)
        self.assertIn('Fictional Example Employer Ltd', rendered)
        self.assertIn('Kent Business College Ltd', rendered)
        self.assertLess(rendered.index('The employer is'), rendered.index('The provider is'))
        self.assertIn('Fictional legal source 5.', rendered)
        with self.assertRaises(ContractConflict):
            _builder_text([], '{{organisation.address_1}}', {}, {'legal': ParagraphStyle('test')},
                          require_values=True)
        content['builderSections'][0]['clauses'][0]['body'] = '{{login.password}}'
        with self.assertRaises(ContractConflict):
            template_management.validate_content(content)
        content['builderSections'][0]['clauses'][0]['body'] = 'Valid text'
        content['disabledBuilderSections'] = ['signatures']
        with self.assertRaises(ContractConflict):
            template_management.validate_content(content)
        content['contractDeclarations'] = [{'key': 'data_processing', 'text': 'Unspecified consent', 'required': False}]
        with self.assertRaises(ContractConflict):
            template_management.validate_content(content)

    def test_versioned_form_layout_preserves_catalogue_and_drives_pdf(self):
        import fitz
        from copy import deepcopy
        from .form_layout import default_layout
        from .pdf_test_fixtures import render_fixture_pdf
        original = default_layout()
        content = template_management.blank_content()
        layout = deepcopy(original)
        programme = next(row for row in layout if row['key'] == 'programme')
        title = next(row for row in programme['fields'] if row['path'] == 'programme.title')
        reference = next(row for row in programme['fields'] if row['path'] == 'programme.programme_ref')
        title['label'] = 'Approved programme display name'
        programme['fields'].remove(title)
        programme['fields'].insert(0, title)
        custom = {'path': 'custom.' + 'a' * 32, 'label': 'Workplace learning preference',
                  'description': 'Fictional question for review.', 'kind': 'text',
                  'required': False, 'visible': True, 'options': []}
        programme['fields'].append(custom)
        content['formLayout'] = layout
        clean = template_management.validate_content(content)
        self.assertEqual(clean['formLayout'], layout)
        self.assertEqual(original, default_layout())
        pdf = fitz.open(stream=render_fixture_pdf(clean), filetype='pdf')
        rendered = '\n'.join(page.get_text() for page in pdf)
        self.assertIn('Approved programme display name', rendered)
        self.assertIn('Workplace learning preference', rendered)
        self.assertNotIn('Programme reference', rendered)
        self.assertIn('February 2027', rendered)
        self.assertIn('June 2028', rendered)
        self.assertIn('£6,000.00', rendered)
        self.assertIn('Non-Levy Employer', rendered)
        self.assertNotIn('Delivery model', rendered)
        content['formLayout'][2]['fields'] = [row for row in programme['fields']
            if row['path'] != 'programme.title']
        with self.assertRaises(ContractConflict):
            template_management.validate_content(content)

    def test_form_layout_rejects_prefill_and_signature_rule_changes(self):
        from .form_layout import default_layout
        layout = default_layout()
        employer = next(row for row in layout if row['key'] == 'employer')
        name = next(row for row in employer['fields'] if row['path'] == 'organisation.name')
        name['visible'] = False
        with self.assertRaises(ContractConflict):
            template_management.validate_content({**template_management.blank_content(), 'formLayout': layout})
        layout = default_layout()
        name = next(row for row in layout[0]['fields'] if row['path'] == 'organisation.name')
        name['required'] = False
        with self.assertRaises(ContractConflict):
            template_management.validate_content({**template_management.blank_content(), 'formLayout': layout})
        layout = default_layout()
        custom = {'path': 'custom.' + 'b' * 32, 'label': 'Required preference',
                  'description': '', 'kind': 'text', 'required': True,
                  'visible': True, 'options': []}
        layout[2]['fields'].append(custom)
        from .domain import issuance_missing
        self.assertIn('custom.' + 'b' * 32 + '_missing', issuance_missing({'custom': {}},
            form_layout=layout))

    def test_original_source_draft_preserves_available_text_and_cannot_publish(self):
        root = Path(__file__).resolve().parents[3]
        source_path = root / 'docs/contracts/reference/Contract Terms - Original Text.md'
        generated = json.loads((root / 'frontend/src/features/contracts/originalTerms.generated.json').read_text(encoding='utf-8'))
        self.assertEqual([part['number'] for part in generated['termsParts']], [1, 2, 3, 4, 5])
        if source_path.exists():
            source = source_path.read_text(encoding='utf-8')
            self.assertEqual(generated['sourceHash'], hashlib.sha256(source.encode('utf-8')).hexdigest())
            for part in generated['termsParts']:
                self.assertIn(part['body'], source)
            for statement in generated['sourceStatements'].values():
                self.assertIn(statement, source)
        else:
            # The private legal reference is deliberately excluded from release.
            self.assertRegex(generated['sourceHash'], r'^[0-9a-f]{64}$')
        clean = template_management.validate_content(generated)
        self.assertEqual(clean['termsParts'], generated['termsParts'])
        self.assertEqual(clean['sourceStatements'], generated['sourceStatements'])
        self.assertTrue(clean['termsText'].startswith('## Contract Terms - Part 1\n\n**1. Definitions'))
        self.assertNotIn('EDITORIAL SOURCE NOTE', clean['termsText'])
        self.assertTrue(clean['missingClauses'])
        with self.assertRaises(ContractConflict):
            template_management.validate_content(generated, publishing=True)
        falsely_reviewed = {**generated, 'completeParts': [1, 2, 3, 4, 5]}
        with self.assertRaises(ContractConflict):
            template_management.validate_content(falsely_reviewed, publishing=True)
