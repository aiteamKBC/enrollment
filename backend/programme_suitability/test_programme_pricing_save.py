from copy import deepcopy
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from . import test_programme_catalog as api_fixtures
from . import test_catalog_lms as source_fixtures
from .catalog_models import CatalogProgramme, CatalogSourceLink
from .catalog_lms import approve_import, apply_updates, check_updates


class ProgrammePricingSaveTests(TestCase):
    setUp = api_fixtures.CatalogApiTests.setUp
    session = api_fixtures.CatalogApiTests.session
    request = api_fixtures.CatalogApiTests.request

    def test_saves_pricing_for_manual_and_lms_programmes_and_updates_saved_quote(self):
        for source in ('manual', 'lms'):
            programme = CatalogProgramme.objects.create(name='Pricing fixture', code=source, level=6,
                                                       total_cost=27000, epa_cost=1350, source_system=source, description='Keep description')
            url = f'{api_fixtures.PROGRAMMES}{programme.pk}/pricing/'
            saved = self.request('patch', url, {'total_cost': '27000.00', 'epa_cost': '3400.00',
                                               'funding_band_maximum': '27000.00', 'lecture_hours': '3.00'}, revision=programme.revision)
            self.assertEqual(saved['epa_cost'], '3400.00')
            programme.refresh_from_db()
            self.assertEqual(str(programme.epa_cost), '3400.00')
            self.assertEqual(str(programme.lecture_hours), '3.00')
            detail = self.staff_client.get(f'{api_fixtures.PROGRAMMES}{programme.pk}/').json()['programme']
            self.assertEqual(detail['epa_cost'], '3400.00')
            self.assertEqual(detail['description'], 'Keep description')
            quote = self.staff_client.get(url).json()['pricing']
            self.assertEqual(quote['base_cost'], '23600.00')
            self.assertEqual(quote['allocations']['epa'], '3400.00')
            self.request('patch', url, {'epa_cost': '2000'}, 409, revision=1)
            self.request('patch', url, {'epa_cost': '2000'}, 428, revision=None)
            self.request('patch', url, {'funding_band_maximum': None}, revision=programme.revision)
            programme.refresh_from_db()
            self.assertIsNone(programme.funding_band_maximum)

    def test_rejects_invalid_amounts_unrelated_fields_and_archived_programmes(self):
        programme = CatalogProgramme.objects.create(**api_fixtures.PROGRAMME)
        url = f'{api_fixtures.PROGRAMMES}{programme.pk}/pricing/'
        for data in ({'epa_cost': '-1'}, {'epa_cost': '999999'}, {'total_cost': '0'}, {'epa_cost': '1.001'},
                     {'lecture_hours': '0'}, {'lecture_hours': '24.01'}, {'funding_band_maximum': '-1'},
                     {'name': 'Forbidden'}, {'source_system': 'manual'}):
            self.request('patch', url, data, 400, revision=programme.revision)
        programme.refresh_from_db()
        self.assertEqual(programme.revision, 1)
        programme.archived_at = timezone.now()
        programme.save(update_fields=['archived_at'])
        self.request('patch', url, {'epa_cost': '3400'}, 409, revision=programme.revision)

    @patch('programme_suitability.catalog_lms.preview_import')
    def test_lms_sync_keeps_saved_pricing_and_does_not_introduce_a_source_conflict(self, mocked_preview):
        mocked_preview.return_value = source_fixtures.preview()
        imported = approve_import('a' * 64, 'PROG-ME-L4', pricing=source_fixtures.PRICING, actor='fixture')
        programme = CatalogProgramme.objects.get(pk=imported['programme_id'])
        url = f'{api_fixtures.PROGRAMMES}{programme.pk}/pricing/'
        self.request('patch', url, {'epa_cost': '3400'}, revision=programme.revision)
        programme.refresh_from_db()
        link = CatalogSourceLink.objects.get(local_entity_type='programme')
        self.assertEqual(link.local_revision, programme.revision)
        changed = deepcopy(source_fixtures.snapshot())
        changed['programme']['name'] = 'New source name'
        changed['fingerprint'] = 'b' * 64
        with patch('programme_suitability.catalog_lms.read_catalogue_snapshot', return_value={'metrics': {}, 'performance_warnings': []}), \
                patch('programme_suitability.catalog_lms.normalize_snapshot', return_value=changed):
            diff = check_updates(programme)
            self.assertTrue(all(change['state'] == 'modified' for change in diff['changes']))
            apply_updates(programme, changed['fingerprint'], [change['key'] for change in diff['changes']], 'fixture', programme.revision)
        programme.refresh_from_db()
        self.assertEqual(str(programme.epa_cost), '3400.00')
        self.assertEqual(programme.name, 'New source name')
