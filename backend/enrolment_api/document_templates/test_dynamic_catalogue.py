import copy
import json
import uuid
from types import SimpleNamespace
from django.test import RequestFactory, SimpleTestCase, TestCase
from unittest.mock import patch

from . import service
from . import views
from .models import TemplateDraft, TemplateVersion
from .registry import seed, seeds


class DynamicSuitabilityRplCatalogueTests(SimpleTestCase):
    def test_suitability_rpl_report_is_catalogued_as_shared_dynamic_review(self):
        with patch.object(service, 'ready', return_value=False):
            entry = next(row for row in service.index()['results'] if row['templateId'] == 'suitability-rpl-report')
        self.assertEqual(entry['title'], 'Suitability & RPL Report')
        self.assertEqual(entry['fullTitle'], 'Suitability & Recognition of Prior Learning Report')
        self.assertEqual(entry['category'], 'Review')
        self.assertEqual(entry['programmes'], [])
        self.assertTrue(entry['dynamic'])
        self.assertIsNone(entry['publishedVersion'])
        self.assertIsNone(entry['draft'])

    def test_dynamic_report_is_not_exposed_as_a_static_template_seed(self):
        from .registry import seeds

        self.assertNotIn('suitability-rpl-report', seeds()['templates'])


class SharedStorageCatalogueTests(TestCase):
    """Synthetic storage only: specialised contract content is never rewritten."""
    databases = {'default', 'enrolment'}

    def setUp(self):
        from enrolment_api.contracts.template_management import blank_content
        self.content = blank_content()
        self.draft = TemplateDraft.objects.create(template_id='contract-of-services', document_key='contract-of-services',
            base_version='new', revision=1, content=self.content, updated_by='Synthetic administrator')

    def test_contract_draft_does_not_break_the_documents_api_or_change_saved_content(self):
        request = RequestFactory().get('/enrolment_api/document-templates/')
        request.user = SimpleNamespace(is_authenticated=True, is_staff=True)
        response = views.templates(request)
        self.assertEqual(response.status_code, 200, response.content)
        result = json.loads(response.content)
        self.assertEqual(len(result['results']), len(seeds()['templates']) + 1)
        self.assertEqual({row['category'] for row in result['results']}, {'Compliance', 'Review'})
        self.assertNotIn('contract-of-services', [row['templateId'] for row in result['results']])
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.content, self.content)
        self.assertEqual(self.draft.revision, 1)

    def test_published_contract_keeps_its_own_reader_without_breaking_static_templates(self):
        from enrolment_api.contracts import template_management
        row = TemplateVersion.objects.create(template_id='contract-of-services', document_key='contract-of-services',
            number=1, content=self.content, content_hash='synthetic-content-hash', published_by='Synthetic administrator')
        self.assertNotIn('contract-of-services', service.current_versions())
        self.assertEqual(len(service.index()['results']), len(seeds()['templates']) + 1)
        overview = template_management.overview()
        self.assertEqual(overview['current']['id'], str(row.pk))
        self.assertEqual(overview['draft']['content'], self.content)
        row.refresh_from_db()
        self.assertEqual(row.content, self.content)

    def test_existing_programme_variants_still_appear_with_a_contract_draft_present(self):
        content = copy.deepcopy(seed('ilr'))
        identifier = f'ilr@{uuid.uuid4()}'
        content.update(templateId=identifier, programmes=['ME_L4'])
        TemplateDraft.objects.create(template_id=identifier, document_key='ilr', base_version='new',
            revision=1, content=content, updated_by='Synthetic administrator')
        result = service.index()
        variant = next(row for row in result['results'] if row['templateId'] == identifier)
        self.assertEqual(variant['category'], 'Compliance')
        self.assertEqual(variant['programmes'], ['ME_L4'])
