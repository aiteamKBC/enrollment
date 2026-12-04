from copy import deepcopy
from unittest.mock import patch

from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.core.exceptions import ValidationError

from . import catalog_lms as lms
from . import test_catalog_lms as fixtures
from .catalog_models import CatalogDelivery, CatalogModule, CatalogProgramme, CatalogSourceLink, CatalogWeeklyTopic
from .catalog_services import validate_delivery


def normalized(raw):
    return lms.normalize_snapshot(raw, programme_id='PROG-ME-L4')


def duplicate_source():
    raw = fixtures.raw_snapshot()
    raw['weeks'].append({**raw['weeks'][0], 'id': 'duplicate-w1', 'title': 'Other source week 1'})
    raw['components'].append({**raw['components'][0], 'id': 'duplicate-component', 'week_id': 'duplicate-w1'})
    return raw


def imported(snapshot):
    with patch.object(lms, 'preview_import', return_value=fixtures.preview(snapshot)):
        result = lms.approve_import('a' * 64, 'PROG-ME-L4', pricing=fixtures.PRICING, actor='fixture')
    return CatalogProgramme.objects.get(pk=result['programme_id'])


def compare(programme, snapshot):
    with patch.object(lms, 'read_catalogue_snapshot', return_value={'metrics': {}, 'performance_warnings': []}), \
            patch.object(lms, 'normalize_snapshot', return_value=snapshot):
        return lms.check_updates(programme)


def apply(programme, snapshot):
    with patch.object(lms, 'read_catalogue_snapshot', return_value={'metrics': {}, 'performance_warnings': []}), \
            patch.object(lms, 'normalize_snapshot', return_value=snapshot):
        diff = lms.check_updates(programme)
        keys = [change['key'] for change in diff['changes'] if change['state'] in ('new', 'modified')]
        result = lms.apply_updates(programme, snapshot['fingerprint'], keys, 'fixture', programme.revision)
    programme.refresh_from_db()
    return result


class ImportRecoveryTests(TestCase):
    def test_preview_identifies_duplicates_before_writes_and_preserves_all_source_rows(self):
        raw = duplicate_source()
        raw.update(metrics={}, performance_warnings=[])
        with patch.object(lms, 'read_catalogue_snapshot', return_value=raw):
            preview = lms.preview_import('PROG-ME-L4')
        self.assertTrue(preview['can_import'])
        warning = ' '.join(preview['missing_fields'])
        self.assertIn('duplicate active week numbers 1', warning)
        self.assertIn('Social Media', warning)
        self.assertIn('Group 1', warning)
        self.assertNotIn('outside the supported', warning)
        self.assertEqual(len(preview['snapshot']['modules'][0]['source_curriculum']['weeks']), 3)
        self.assertFalse(CatalogProgramme.objects.exists())

    def test_conflicting_module_imports_raw_data_without_blocking_a_valid_module(self):
        raw = duplicate_source()
        other = {**raw['hierarchy'][0], 'module_catalogue_id': 'm2', 'module_title': 'Valid module'}
        raw['hierarchy'].append(other)
        raw['weeks'].append({**raw['weeks'][0], 'id': 'm2-week', 'module_catalogue_id': 'm2'})
        programme = imported(normalized(raw))
        blocked = programme.curriculum_modules.get(external_id='m1')
        revision = blocked.revisions.get()
        self.assertEqual(revision.source_curriculum['duplicate_week_numbers'], [1])
        self.assertEqual(len(revision.source_curriculum['weeks']), 3)
        self.assertTrue(any(component['id'] == 'duplicate-component'
                            for week in revision.source_curriculum['weeks'] for component in week['components']))
        self.assertEqual(revision.weekly_topics, [])
        self.assertEqual(list(CatalogDelivery.objects.values_list('module__external_id', flat=True)), ['m2'])
        self.assertEqual(CatalogSourceLink.objects.filter(local_entity_type='module_template').count(), 2)

    def test_fixing_source_restores_topics_and_delivery_using_latest_revision_even_in_the_past(self):
        raw = duplicate_source()
        for key in ('start_date', 'end_date', 'apprenticeship_end_date'):
            raw['hierarchy'][0][key] = raw['hierarchy'][0][key].replace('2027', '2020').replace('2028', '2021')
        for key in ('module_start_date', 'module_end_date'):
            raw['hierarchy'][0][key] = raw['hierarchy'][0][key].replace('2027', '2020')
        programme = imported(normalized(raw))
        module = CatalogModule.objects.get()
        original = module.revisions.get()
        self.assertFalse(CatalogDelivery.objects.exists())
        raw['weeks'] = [week for week in raw['weeks'] if week['id'] != 'duplicate-w1']
        corrected = normalized(raw)
        self.assertEqual({(c['entity_type'], c['state']) for c in compare(programme, corrected)['changes']},
                         {('module_template', 'modified'), ('module_delivery', 'new')})
        apply(programme, corrected)
        module.refresh_from_db()
        delivery = CatalogDelivery.objects.get()
        self.assertEqual(delivery.module_revision_id, module.revisions.first().pk)
        self.assertEqual(module.weekly_topics.filter(archived_at__isnull=True).count(), 2)
        self.assertNotIn('duplicate_week_numbers', module.revisions.first().source_curriculum)
        original.refresh_from_db()
        self.assertEqual(len(original.source_curriculum['weeks']), 3)
        self.assertEqual(compare(programme, corrected)['changes'], [])
        apply(programme, corrected)
        self.assertEqual((CatalogModule.objects.count(), CatalogDelivery.objects.count(), module.revisions.count()), (1, 1, 2))

    def test_source_id_replacement_removal_and_week_swaps_rebuild_current_links_only(self):
        raw = fixtures.raw_snapshot()
        programme = imported(normalized(raw))
        module = CatalogModule.objects.get()
        original = module.revisions.get()
        raw['weeks'][0]['id'] = 'replacement-w1'
        raw['weeks'][0]['week_number'] = 2
        raw['weeks'][1]['week_number'] = 1
        apply(programme, normalized(raw))
        self.assertEqual(set(CatalogSourceLink.objects.filter(local_entity_type='weekly_topic').values_list('source_entity_id', flat=True)),
                         {'replacement-w1', 'w2'})
        raw['weeks'] = [raw['weeks'][0]]
        apply(programme, normalized(raw))
        self.assertEqual(list(module.weekly_topics.filter(archived_at__isnull=True).values_list('week', flat=True)), [2])
        self.assertTrue(module.weekly_topics.filter(week=1, archived_at__isnull=False).exists())
        self.assertEqual(list(CatalogSourceLink.objects.filter(local_entity_type='weekly_topic').values_list('source_entity_id', flat=True)), ['replacement-w1'])
        original.refresh_from_db()
        self.assertEqual(len(original.weekly_topics), 2)
        self.assertEqual(compare(programme, normalized(raw))['changes'], [])

    def test_new_conflict_preserves_existing_delivery_and_its_pinned_revision(self):
        programme = imported(normalized(fixtures.raw_snapshot()))
        delivery = CatalogDelivery.objects.get()
        pinned = delivery.module_revision_id
        diff = compare(programme, normalized(duplicate_source()))
        self.assertEqual([(c['entity_type'], c['state']) for c in diff['changes']], [('module_template', 'modified')])
        apply(programme, normalized(duplicate_source()))
        delivery.refresh_from_db()
        self.assertEqual(delivery.module_revision_id, pinned)
        self.assertIsNone(delivery.archived_at)
        self.assertEqual(CatalogModule.objects.get().revisions.first().source_curriculum['scheduling_state'], 'blocked_duplicate_weeks')
        self.assertEqual(lms.repin_future_deliveries(CatalogModule.objects.get(), CatalogModule.objects.get().revisions.first()), 0)

    def test_conflicting_curriculum_cannot_be_manually_scheduled(self):
        programme = imported(normalized(duplicate_source()))
        module = CatalogModule.objects.get()
        group = programme.cohorts.get().groups.get()
        with self.assertRaises(ValidationError):
            validate_delivery(programme, group.pk, module.pk, group.cohort.start_date)

    def test_sync_preserves_out_of_range_weeks_without_late_validation_failure(self):
        raw = fixtures.raw_snapshot()
        programme = imported(normalized(raw))
        raw['weeks'].append({**raw['weeks'][0], 'id': 'out-of-range', 'week_number': 800})
        apply(programme, normalized(raw))
        self.assertEqual(CatalogModule.objects.get().revisions.first().source_curriculum['weeks'][-1]['week'], 800)
        self.assertFalse(CatalogWeeklyTopic.objects.filter(week=800).exists())

    def test_bulk_import_query_count_is_bounded_for_1200_topics(self):
        raw = fixtures.raw_snapshot()
        row = raw['hierarchy'][0]
        raw['hierarchy'], raw['weeks'], raw['components'] = [], [], []
        for index in range(12):
            module_id = f'm-{index}'
            raw['hierarchy'].append({**row, 'module_catalogue_id': module_id, 'sessions_number': 100,
                                     'module_start_date': None, 'module_end_date': None})
            raw['weeks'].extend({'id': f'{module_id}-w-{week}', 'module_catalogue_id': module_id, 'week_number': week,
                                 'title': f'Week {week}', 'status': 'active', 'updated_at': '2026-12-01'}
                                for week in range(1, 101))
        raw['ksbs'][0]['module_ids'] = []
        raw['ksbs'][0]['module_weights'] = []
        snapshot = normalized(raw)
        with CaptureQueriesContext(connection) as captured:
            imported(snapshot)
        writes = [q for q in captured.captured_queries if q['sql'].startswith(('INSERT', 'UPDATE'))]
        self.assertLess(len(writes), 45)
        self.assertEqual(CatalogWeeklyTopic.objects.count(), 1200)
        self.assertEqual(CatalogSourceLink.objects.filter(local_entity_type='weekly_topic').count(), 1200)

    def test_late_batch_failure_rolls_back_the_entire_import(self):
        with patch('programme_suitability.catalog_import_storage.CatalogModuleRevision.objects.bulk_create', side_effect=RuntimeError('fixture')):
            with self.assertRaises(RuntimeError):
                imported(fixtures.snapshot())
        self.assertFalse(CatalogProgramme.objects.exists())
        self.assertFalse(CatalogWeeklyTopic.objects.exists())
        self.assertFalse(CatalogSourceLink.objects.exists())


class ImportLockTests(SimpleTestCase):
    @patch.object(lms, 'connection')
    def test_another_import_gets_an_immediate_actionable_conflict(self, database):
        database.vendor = 'postgresql'
        cursor = database.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = (False,)
        with self.assertRaises(lms.CatalogLmsError) as failure:
            lms._acquire_import_lock('fixture-programme')
        self.assertEqual((failure.exception.code, failure.exception.status), ('lms_import_running', 409))
        self.assertEqual(cursor.execute.call_count, 1)
        self.assertIn('pg_try_advisory_xact_lock', cursor.execute.call_args.args[0])
