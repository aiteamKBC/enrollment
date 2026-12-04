from unittest.mock import patch

from django.utils import timezone
from django.test import TestCase

from . import test_programme_catalog as api_fixtures
from .catalog_models import CatalogProgramme, CatalogSourceLink
from .catalog_lms import approve_import, check_updates, apply_updates
from .test_catalog_lms import preview, snapshot, PRICING, MODULE_COUNTS
from datetime import date
from copy import deepcopy

PROGRAMME = api_fixtures.PROGRAMME
PROGRAMMES = api_fixtures.PROGRAMMES

class ProgrammeDetailsTests(TestCase):
    setUp = api_fixtures.CatalogApiTests.setUp
    session = api_fixtures.CatalogApiTests.session
    request = api_fixtures.CatalogApiTests.request
    create = api_fixtures.CatalogApiTests.create

    def test_save_details_for_manual_and_lms_programmes(self):
        for source in ('manual', 'lms'):
            programme = CatalogProgramme.objects.create(**{**PROGRAMME, 'code': source}, source_system=source)
            link = CatalogSourceLink.objects.create(
                source_system='lms', source_project_id='fixture', source_branch_id='fixture',
                source_entity_type='programme', source_entity_id=source,
                local_entity_type='programme', local_record_id=programme.pk,
                accepted_fingerprint='a' * 64, accepted_state={'description': 'Source description'},
                local_revision=programme.revision, last_synced_at=timezone.now(),
            )
            data = {'description': 'Local description', 'epao': 'EPA fixture', 'epao_registration_number': 'REG-123',
                    'epao_address': 'Line one\nLine two', 'epao_telephone': '+44 20 1234 5678', 'epao_website': 'https://example.org',
                    'standard': 'ST0596 v1.0', 'custom_fields': [{'label': 'Awarding body', 'value': 'Example body'}]}
            result = self.request('patch', f'{PROGRAMMES}{programme.pk}/details/', data, revision=programme.revision)
            self.assertEqual({key: result[key] for key in data}, data)
            programme.refresh_from_db(); link.refresh_from_db()
            self.assertEqual(programme.description_is_local, source == 'lms')
            self.assertEqual(link.local_revision, programme.revision)
            self.assertEqual(link.accepted_fingerprint, 'a' * 64)
            stored = self.staff_client.get(f'{PROGRAMMES}{programme.pk}/').json()['programme']
            self.assertEqual(stored['epao_address'], data['epao_address'])
            self.assertEqual(stored['standard'], data['standard'])
            self.assertEqual(stored['custom_fields'], data['custom_fields'])
            self.request('patch', f'{PROGRAMMES}{programme.pk}/details/', {'epao': 'Stale'}, 409, revision=1)
            self.request('patch', f'{PROGRAMMES}{programme.pk}/details/', {'code': 'forbidden'}, 400, revision=programme.revision)
            self.request('patch', f'{PROGRAMMES}{programme.pk}/details/', {'epao_website': 'ftp://example.org'}, 400, revision=programme.revision)
            cleared = {key: [] if key == 'custom_fields' else '' for key in data}
            blank = self.request('patch', f'{PROGRAMMES}{programme.pk}/details/', cleared, revision=programme.revision)
            self.assertEqual({key: blank[key] for key in data}, cleared)

    def test_custom_fields_reject_invalid_names_and_do_not_change_other_programmes(self):
        programme = CatalogProgramme.objects.create(**PROGRAMME)
        other = CatalogProgramme.objects.create(**{**PROGRAMME, 'code': 'other'})
        url = f'{PROGRAMMES}{programme.pk}/details/'
        invalid = [
            [{'label': '', 'value': ''}], [{'label': '   ', 'value': ''}],
            [{'label': 'Standard', 'value': 'Duplicate built-in'}],
            [{'label': 'Extra', 'value': ''}, {'label': ' extra ', 'value': ''}],
            [{'label': 'x' * 101, 'value': ''}], [{'label': 'Extra', 'value': 'x' * 4001}],
            [{'label': f'Field {i}', 'value': ''} for i in range(51)], None, {'label': 'Wrong shape'},
        ]
        for fields in invalid:
            self.request('patch', url, {'custom_fields': fields}, 400, revision=programme.revision)
        self.request('patch', url, {'standard': 'Local standard', 'custom_fields': [{'label': '  Extra  ', 'value': ''}]}, revision=programme.revision)
        programme.refresh_from_db(); other.refresh_from_db()
        self.assertEqual(programme.custom_fields, [{'label': 'Extra', 'value': ''}])
        self.assertEqual(other.standard, '')
        self.assertEqual(other.custom_fields, [])


    @patch('programme_suitability.catalog_lms.preview_import')
    def test_lms_sync_preserves_local_details(self, mocked_preview):
        mocked_preview.return_value = preview()
        imported = approve_import('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41', module_counts=MODULE_COUNTS)
        programme = CatalogProgramme.objects.get(pk=imported['programme_id'])
        self.request('patch', f'{PROGRAMMES}{programme.pk}/details/', {'description': 'Local description', 'epao': 'Local EPA',
                     'epao_registration_number': 'REG-1', 'standard': 'Local standard',
                     'custom_fields': [{'label': 'Extra', 'value': 'Local value'}]}, revision=programme.revision)
        programme.refresh_from_db()
        changed = deepcopy(snapshot())
        changed['programme']['name'] = 'Updated source name'
        changed['programme']['description'] = 'Updated source description'
        changed['fingerprint'] = 'b' * 64
        with patch('programme_suitability.catalog_lms.read_catalogue_snapshot', return_value={'metrics': {}, 'performance_warnings': []}), \
                patch('programme_suitability.catalog_lms.normalize_snapshot', return_value=changed):
            changes = check_updates(programme)['changes']
            self.assertTrue(changes)
            self.assertTrue(all(change['state'] != 'conflict' for change in changes))
            apply_updates(programme, changed['fingerprint'], [change['key'] for change in changes], '41', programme.revision)
        programme.refresh_from_db()
        self.assertEqual(programme.name, 'Updated source name')
        self.assertEqual(programme.description, 'Local description')
        self.assertEqual(programme.epao, 'Local EPA')
        self.assertEqual(programme.epao_registration_number, 'REG-1')
        self.assertEqual(programme.standard, 'Local standard')
        self.assertEqual(programme.custom_fields, [{'label': 'Extra', 'value': 'Local value'}])


