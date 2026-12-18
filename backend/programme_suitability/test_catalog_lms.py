import os
from copy import deepcopy
from datetime import date
from unittest.mock import patch

from django.test import Client, SimpleTestCase, TestCase

from enrollment_service.lms_readonly import LmsReadUnavailable
from enrollment_service.lms_catalogue_source import canonical_fingerprint, catalogue_query_sql
from learner_api.models import StaffUser
from login.models import LoginAccount
from login.sessions import COOKIE_NAME, issue_session
from .catalog_lms import (
    CatalogLmsError, _existing_enrolment_values, apply_updates, approve_import, check_updates, normalize_snapshot,
)
from .catalog_models import (
    CatalogDelivery, CatalogGroup, CatalogModule, CatalogModuleRevision, CatalogProgramme, CatalogSourceLink,
)


def raw_snapshot():
    return {
        'programme': {
            'programme_id': 'PROG-ME-L4', 'name': 'Marketing Executive Level 4',
            'level': 'Level 4', 'description': 'Marketing', 'status': 'active',
            'standard_ref': 'ST0596', 'standard_version': '1.0',
            'updated_at': '2026-11-24T10:00:00+00:00',
        },
        'hierarchy': [{
            'cohort_id': 'c1', 'cohort_name': 'Feb 2027', 'start_date': '2027-01-01',
            'end_date': '2028-01-31', 'duration_months': 13, 'epa_months': 5,
            'apprenticeship_end_date': '2028-06-30', 'cohort_status': 'planned',
            'cohort_updated_at': '2026-11-24T10:00:00',
            'group_id': 'g1', 'group_name': 'Group 1', 'session_week_day': 'Friday',
            'session_start_time': '09:00', 'session_end_time': '11:00', 'group_status': 'active',
            'group_updated_at': '2026-11-24T10:00:00',
            'module_catalogue_id': 'm1', 'module_title': 'Social Media',
            'module_description': 'Module description', 'sessions_number': 2,
            'module_start_date': '2027-06-21', 'module_end_date': '2027-07-04',
            'module_status': 'active', 'module_updated_at': '2026-11-24T10:00:00',
        }],
        'weeks': [
            {'id': 'w1', 'module_catalogue_id': 'm1', 'week_number': 1, 'title': 'Introduction', 'display_order': 0, 'status': 'active', 'updated_at': '2026-11-24T10:00:00'},
            {'id': 'w2', 'module_catalogue_id': 'm1', 'week_number': 2, 'title': 'Reading Week', 'display_order': 1, 'status': 'active', 'updated_at': '2026-11-24T10:00:00'},
        ],
        'components': [
            {'id': 'a1', 'week_id': 'w1', 'module_catalogue_id': 'm1', 'type': 'live_session',
             'expected_otjh': '0.00', 'status': 'active'},
            {'id': 'a2', 'week_id': 'w2', 'module_catalogue_id': 'm1', 'type': 'reading',
             'expected_otjh': '2.50', 'status': 'active'},
            {'id': 'a3', 'week_id': 'w2', 'module_catalogue_id': 'm1', 'type': 'video',
             'expected_otjh': '99.00', 'status': 'inactive'},
        ],
        'ksbs': [{
            'id': '130', 'ksb_code': 'B1', 'ksb_type': 'Behaviour',
            'ksb_description': 'See projects through', 'standard_ref': 'ST0596',
            'standard_version': '1.0', 'updated_at': '2026-11-24T10:00:00',
            'module_ids': ['m1'],
            'module_weights': [{
                'module_id': 'm1', 'total_weight': '1060.00', 'mapping_count': 27,
                'missing_weight_count': 0, 'hard_count': 26, 'soft_count': 1, 'possible_count': 0,
                'hard_weight': '1040.00', 'soft_weight': '20.00', 'possible_weight': '0',
                'main_count': 26, 'secondary_count': 1,
                'main_weight': '1040.00', 'secondary_weight': '20.00',
            }],
        }],
    }


def snapshot():
    return normalize_snapshot(
        raw_snapshot(), programme_id='PROG-ME-L4', cohort_start_date=date(2027, 1, 1),
        standard_ref='ST0596', standard_version='1.0',
    )


def preview(value=None):
    value = value or snapshot()
    return {
        'snapshot': value, 'preview_fingerprint': 'a' * 64, 'can_import': True,
        'conflicts': [], 'missing_fields': [], 'metrics': {'query_count': 6},
        'performance_warnings': [],
    }


PRICING = {'total_cost': '6000', 'epa_cost': '1000', 'funding_band_maximum': '7000', 'epao': 'EPA Org'}
MODULE_COUNTS = {'m1': {'reviews': 4, 'books': 2}}


class LmsCatalogueQueryTests(SimpleTestCase):
    def test_complete_programme_queries_are_bounded_and_component_hours_are_explicit(self):
        queries = catalogue_query_sql()
        self.assertEqual(len(queries), 8)
        self.assertTrue(all('SELECT *' not in query.upper() for query in queries))
        self.assertTrue(all('LIMIT ' in query.upper() for query in queries))
        self.assertNotIn('start_date >=', '\n'.join(queries))
        self.assertIn('m.start_date', queries[3])
        self.assertIn('m.end_date', queries[3])
        self.assertIn('c.expected_otjh::text', queries[5])
        self.assertIn('GROUP BY c.module_catalogue_id, km.standard_ksb_id', queries[7])
        self.assertIn('SUM(km.weight)::text AS total_weight', queries[7])
        self.assertIn("km.classification = 'possible'", queries[7])
        self.assertIn("w.status = 'active'", queries[7])
        self.assertIn('w.id = c.week_id', queries[7])

    def test_normalization_preserves_reading_week_and_distinct_module_coverage(self):
        result = snapshot()
        self.assertEqual(result['counts'], {
            'programmes': 1, 'cohorts': 1, 'groups': 1, 'modules': 1,
            'weekly_topics': 2, 'components': 3, 'active_components': 2,
            'scheduled_modules': 1, 'unassigned_modules': 0, 'ksbs': 1,
        })
        self.assertEqual(result['modules'][0]['weekly_topics'][1]['content'], 'Reading Week')
        self.assertEqual(result['modules'][0]['ksb_ids'], ['130'])
        self.assertEqual(result['modules'][0]['ksb_weights']['130']['total_weight'], '1060.00')
        self.assertEqual((result['modules'][0]['ksb_weights']['130']['hard_count'],
                          result['modules'][0]['ksb_weights']['130']['soft_count']), (26, 1))
        self.assertNotIn('possible_classification_count', result['modules'][0]['ksb_weights']['130'])
        curriculum = result['modules'][0]['source_curriculum']
        self.assertEqual(curriculum['description'], 'Module description')
        self.assertEqual(curriculum['planned_otj_hours'], '2.50')
        self.assertEqual(curriculum['weeks'][0]['planned_otj_hours'], '0.00')
        self.assertEqual(curriculum['weeks'][1]['planned_otj_hours'], '2.50')
        self.assertEqual(len(curriculum['weeks'][1]['components']), 2)

    def test_null_module_dates_are_preserved_without_cohort_inference(self):
        source = raw_snapshot()
        source['hierarchy'][0]['module_start_date'] = None
        source['hierarchy'][0]['module_end_date'] = None
        result = normalize_snapshot(source, programme_id='PROG-ME-L4')
        module = result['modules'][0]
        self.assertIsNone(module['start_date'])
        self.assertIsNone(module['end_date'])
        self.assertFalse(module['delivery_eligible'])

    def test_programme_module_without_cohort_preserves_relationship_status_and_source_metadata(self):
        source = raw_snapshot()
        row = source.pop('hierarchy')[0]
        source['cohorts'] = [{
            'cohort_id': row['cohort_id'], 'cohort_name': row['cohort_name'],
            'start_date': row['start_date'], 'end_date': row['end_date'],
            'duration_months': row['duration_months'], 'epa_months': row['epa_months'],
            'apprenticeship_end_date': row['apprenticeship_end_date'],
            'status': 'inactive', 'updated_at': row['cohort_updated_at'],
        }]
        source['groups'] = []
        source['modules'] = [{
            'module_catalogue_id': row['module_catalogue_id'], 'cohort_id': None, 'group_id': None,
            'title': row['module_title'], 'sessions_number': row['sessions_number'],
            'start_date': None, 'end_date': None, 'status': 'draft',
            'source_type': 'mba-legacy', 'source_id': 'legacy-17', 'updated_at': row['module_updated_at'],
        }]
        result = normalize_snapshot(source, programme_id='PROG-ME-L4')
        module = result['modules'][0]
        self.assertEqual(result['cohorts'][0]['source_status'], 'inactive')
        self.assertEqual((module['relationship'], module['source_status']), ('programme_module', 'draft'))
        self.assertEqual((module['lms_source_type'], module['lms_source_id']), ('mba-legacy', 'legacy-17'))
        self.assertEqual(result['counts']['unassigned_modules'], 1)
        self.assertFalse(module['delivery_eligible'])

    def test_missing_component_hours_and_missing_curriculum_are_not_zero(self):
        source = raw_snapshot()
        source['components'][1]['expected_otjh'] = None
        result = normalize_snapshot(source, programme_id='PROG-ME-L4')
        curriculum = result['modules'][0]['source_curriculum']
        self.assertEqual(curriculum['weeks'][0]['planned_otj_hours'], '0.00')
        self.assertEqual(curriculum['weeks'][0]['hours_state'], 'available')
        self.assertIsNone(curriculum['weeks'][1]['planned_otj_hours'])
        self.assertEqual(curriculum['weeks'][1]['hours_state'], 'missing')
        self.assertIsNone(curriculum['planned_otj_hours'])
        self.assertEqual(curriculum['hours_state'], 'incomplete')

        source['weeks'] = []
        source['components'] = []
        result = normalize_snapshot(source, programme_id='PROG-ME-L4')
        curriculum = result['modules'][0]['source_curriculum']
        self.assertIsNone(curriculum['planned_otj_hours'])
        self.assertEqual(curriculum['hours_state'], 'missing_curriculum')

    def test_explicitly_inactive_components_contribute_zero_without_masking_unknown_hours(self):
        source = raw_snapshot()
        source['components'][1]['status'] = 'inactive'
        source['components'][1]['expected_otjh'] = None
        result = normalize_snapshot(source, programme_id='PROG-ME-L4')
        curriculum = result['modules'][0]['source_curriculum']
        week = curriculum['weeks'][1]
        self.assertEqual(week['source_status'], 'active')
        self.assertEqual(week['hours_state'], 'excluded_inactive_components')
        self.assertEqual(week['planned_otj_hours'], '0.00')
        self.assertEqual(week['components'][0]['hours_state'], 'missing')
        self.assertEqual(curriculum['planned_otj_hours'], '0.00')
        self.assertEqual(curriculum['hours_state'], 'available')

        source['components'] = source['components'][:1]
        result = normalize_snapshot(source, programme_id='PROG-ME-L4')
        self.assertIsNone(result['modules'][0]['source_curriculum']['planned_otj_hours'])

        source['components'].append({**raw_snapshot()['components'][1], 'status': 'unknown', 'expected_otjh': None})
        result = normalize_snapshot(source, programme_id='PROG-ME-L4')
        self.assertIsNone(result['modules'][0]['source_curriculum']['planned_otj_hours'])

    def test_explicitly_inactive_week_contributes_zero(self):
        source = raw_snapshot()
        source['weeks'][1]['status'] = 'inactive'
        source['components'][1]['expected_otjh'] = None
        result = normalize_snapshot(source, programme_id='PROG-ME-L4')
        curriculum = result['modules'][0]['source_curriculum']
        self.assertEqual(curriculum['weeks'][1]['planned_otj_hours'], '0.00')
        self.assertEqual(curriculum['weeks'][1]['hours_state'], 'excluded_inactive_week')
        self.assertEqual(curriculum['planned_otj_hours'], '0.00')

    def test_possible_classification_is_validated_without_losing_any_weight_class(self):
        source = raw_snapshot()
        value = source['ksbs'][0]['module_weights'][0]
        value.update({
            'mapping_count': 821, 'hard_count': 274, 'soft_count': 274, 'possible_count': 273,
            'total_weight': '19170.00', 'hard_weight': '10960.00',
            'soft_weight': '5480.00', 'possible_weight': '2730.00',
            'main_count': 274, 'secondary_count': 274,
            'possible_classification_count': 273,
            'main_weight': '10960.00', 'secondary_weight': '5480.00',
            'possible_classification_weight': '2730.00',
        })
        result = normalize_snapshot(source, programme_id='PROG-ME-L4',
                                    cohort_start_date=date(2027, 1, 1),
                                    standard_ref='ST0596', standard_version='1.0')
        self.assertEqual(result['modules'][0]['ksb_weights']['130']['hard_weight'], '10960.00')
        self.assertEqual(result['modules'][0]['ksb_weights']['130']['possible_classification_count'], 273)
        for invalid in ({'possible_classification_count': 272},
                        {'possible_classification_weight': '2729.00'},
                        {'missing_weight_count': 1}):
            broken = deepcopy(source)
            broken['ksbs'][0]['module_weights'][0].update(invalid)
            with self.assertRaises(CatalogLmsError):
                normalize_snapshot(broken, programme_id='PROG-ME-L4',
                                   cohort_start_date=date(2027, 1, 1),
                                   standard_ref='ST0596', standard_version='1.0')
        broken = deepcopy(source)
        broken['ksbs'][0]['module_weights'][0].update({'hard_count': 0, 'soft_count': 548,
                                                         'hard_weight': '10960.00'})
        with self.assertRaises(CatalogLmsError):
            normalize_snapshot(broken, programme_id='PROG-ME-L4',
                               cohort_start_date=date(2027, 1, 1),
                               standard_ref='ST0596', standard_version='1.0')
        broken = deepcopy(source)
        del broken['ksbs'][0]['module_weights'][0]['possible_classification_count']
        with self.assertRaises(CatalogLmsError):
            normalize_snapshot(broken, programme_id='PROG-ME-L4',
                               cohort_start_date=date(2027, 1, 1),
                               standard_ref='ST0596', standard_version='1.0')

    def test_filter_uses_actual_start_date(self):
        value = raw_snapshot()
        value['hierarchy'][0]['cohort_name'] = 'December 2026 label'
        result = normalize_snapshot(
            value, programme_id='PROG-ME-L4', cohort_start_date=date(2027, 1, 1),
            standard_ref='ST0596', standard_version='1.0',
        )
        self.assertEqual(result['cohorts'][0]['start_date'], '2027-01-01')

    def test_zero_weight_is_distinct_from_missing_historical_weight(self):
        source = raw_snapshot()
        values = source['ksbs'][0]['module_weights'][0]
        for key in ('total_weight', 'hard_weight', 'main_weight'):
            values[key] = '0.00'
        values['soft_weight'] = values['secondary_weight'] = '0.00'
        result = normalize_snapshot(source, programme_id='PROG-ME-L4', cohort_start_date=date(2027, 1, 1),
                                    standard_ref='ST0596', standard_version='1.0')
        self.assertEqual(result['modules'][0]['ksb_weights']['130']['total_weight'], '0.00')
        del source['ksbs'][0]['module_weights']
        with self.assertRaises(CatalogLmsError):
            normalize_snapshot(source, programme_id='PROG-ME-L4', cohort_start_date=date(2027, 1, 1),
                               standard_ref='ST0596', standard_version='1.0')


class LmsCataloguePersistenceTests(TestCase):
    @patch('programme_suitability.catalog_lms.preview_import')
    def test_other_programme_import_preserves_shared_ksb_with_independent_hard_only_and_soft_possible_weights(self, mocked_preview):
        raw = raw_snapshot()
        raw['programme'].update({'programme_id': 'PROG-OTHER-L4', 'name': 'Another Programme',
                                 'standard_ref': 'ST0123'})
        raw['ksbs'][0]['standard_ref'] = 'ST0123'
        second_row = deepcopy(raw['hierarchy'][0])
        second_row.update({'module_catalogue_id': 'm2', 'module_title': 'Second module'})
        raw['hierarchy'].append(second_row)
        raw['weeks'].extend([{**item, 'id': f"{item['id']}-second", 'module_catalogue_id': 'm2'}
                             for item in deepcopy(raw['weeks'])])
        hard_only = raw['ksbs'][0]['module_weights'][0]
        hard_only.update({'mapping_count': 1, 'hard_count': 1, 'soft_count': 0, 'possible_count': 0,
                          'total_weight': '40.00', 'hard_weight': '40.00', 'soft_weight': '0',
                          'possible_weight': '0', 'main_count': 1, 'secondary_count': 0,
                          'main_weight': '40.00', 'secondary_weight': '0'})
        soft_possible = {**hard_only, 'module_id': 'm2', 'mapping_count': 2,
                         'hard_count': 0, 'soft_count': 1, 'possible_count': 1,
                         'total_weight': '30.00', 'hard_weight': '0', 'soft_weight': '20.00',
                         'possible_weight': '10.00', 'main_count': 0, 'secondary_count': 1,
                         'possible_classification_count': 1, 'main_weight': '0',
                         'secondary_weight': '20.00', 'possible_classification_weight': '10.00'}
        raw['ksbs'][0]['module_ids'] = ['m1', 'm2']
        raw['ksbs'][0]['module_weights'].append(soft_possible)
        normalized = normalize_snapshot(raw, programme_id='PROG-OTHER-L4',
                                        cohort_start_date=date(2027, 1, 1),
                                        standard_ref='ST0123', standard_version='1.0')
        self.assertEqual(normalized['counts']['modules'], 2)
        self.assertEqual(normalized['counts']['ksbs'], 1)
        mocked_preview.return_value = preview(normalized)
        scope = ('a' * 64, 'PROG-OTHER-L4', date(2027, 1, 1), 'ST0123', '1.0', PRICING, '41')
        counts = {'m1': {'reviews': 0, 'books': 0}, 'm2': {'reviews': 1, 'books': 0}}
        approve_import(*scope, module_counts=counts)
        approve_import(*scope, module_counts=counts)
        self.assertEqual((CatalogProgramme.objects.count(), CatalogModule.objects.count(),
                          CatalogDelivery.objects.count()), (1, 2, 2))
        first = CatalogModule.objects.get(external_id='m1').revisions.first()
        second = CatalogModule.objects.get(external_id='m2').revisions.first()
        self.assertEqual(first.ksbs[0]['id'], second.ksbs[0]['id'])
        self.assertEqual(first.ksbs[0]['mapping_weight']['hard_weight'], '40.00')
        self.assertEqual(second.ksbs[0]['mapping_weight']['hard_weight'], '0')
        self.assertEqual(second.ksbs[0]['mapping_weight']['possible_weight'], '10.00')
        self.assertEqual((CatalogModule.objects.get(external_id='m2').reviews,
                          CatalogModule.objects.get(external_id='m2').books), (1, 0))

    @patch('programme_suitability.catalog_lms.preview_import')
    def test_stale_import_preview_is_rejected_before_writes(self, mocked_preview):
        mocked_preview.return_value = preview() | {'preview_fingerprint': 'b' * 64}
        with self.assertRaises(CatalogLmsError) as failure:
            approve_import('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41', module_counts=MODULE_COUNTS)
        self.assertEqual(failure.exception.code, 'lms_preview_stale')
        self.assertFalse(CatalogProgramme.objects.exists())

    @patch('programme_suitability.catalog_lms.preview_import')
    def test_import_is_persistent_linked_and_idempotent(self, mocked_preview):
        mocked_preview.return_value = preview()
        first = approve_import('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41', module_counts=MODULE_COUNTS)
        second = approve_import(
            'a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0',
            {'total_cost': '9999', 'epa_cost': '9999', 'funding_band_maximum': '9999', 'epao': 'Wrong'},
            '41', module_counts={'m1': {'reviews': 0, 'books': 0}},
        )
        self.assertTrue(first['created'])
        self.assertFalse(second['created'])
        self.assertTrue(second['pricing_reused'])
        self.assertEqual(CatalogProgramme.objects.count(), 1)
        self.assertEqual(CatalogModule.objects.count(), 1)
        self.assertEqual(CatalogDelivery.objects.count(), 1)
        self.assertEqual(CatalogSourceLink.objects.filter(source_entity_type='weekly_topic').count(), 2)
        self.assertEqual(CatalogDelivery.objects.get().module_revision.source_curriculum['planned_otj_hours'], '2.50')
        programme = CatalogProgramme.objects.get()
        module = CatalogModule.objects.get()
        self.assertEqual((str(programme.total_cost), str(programme.epa_cost), programme.epao),
                         ('6000.00', '1000.00', 'EPA Org'))
        self.assertEqual((module.reviews, module.books), (4, 2))

        links = {(row.source_entity_type, row.source_entity_id, row.local_entity_type): row
                 for row in CatalogSourceLink.objects.all()}
        saved = _existing_enrolment_values(snapshot(), links)
        self.assertEqual(saved['pricing']['funding_band_maximum'], '7000.00')
        self.assertEqual(saved['module_counts']['m1'], {'reviews': 4, 'books': 2})

    @patch('programme_suitability.catalog_lms.normalize_snapshot')
    @patch('programme_suitability.catalog_lms.read_catalogue_snapshot')
    @patch('programme_suitability.catalog_lms.preview_import')
    def test_module_date_changes_are_detected_and_applied_without_new_curriculum_revision(
            self, mocked_preview, mocked_read, mocked_normalize):
        mocked_preview.return_value = preview()
        imported = approve_import(
            'a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0',
            PRICING, '41', module_counts=MODULE_COUNTS,
        )
        programme = CatalogProgramme.objects.get(pk=imported['programme_id'])
        local_group = CatalogGroup.objects.get()
        local_group.maximum_capacity = 37
        local_group.allocation_priority = 5
        local_group.accept_new_learners = False
        local_group.save(update_fields=['maximum_capacity', 'allocation_priority', 'accept_new_learners'])
        changed = deepcopy(snapshot())
        changed['modules'][0]['start_date'] = '2027-07-05'
        changed['modules'][0]['end_date'] = '2027-07-18'
        changed['fingerprint'] = 'b' * 64
        mocked_read.return_value = {'metrics': {'query_count': 10}, 'performance_warnings': []}
        mocked_normalize.return_value = changed

        changes = check_updates(programme)['changes']
        selected = [item['key'] for item in changes]
        self.assertEqual(
            {(item['entity_type'], frozenset(field['field'] for field in item['fields'])) for item in changes},
            {
                ('module_template', frozenset(('start_date', 'end_date'))),
                ('module_delivery', frozenset(('start_date', 'end_date'))),
            },
        )

        apply_updates(programme, changed['fingerprint'], selected, '41', programme.revision)
        module = CatalogModule.objects.get()
        delivery = CatalogDelivery.objects.get()
        self.assertEqual((module.scheduled_start_date, module.scheduled_end_date),
                         (date(2027, 7, 5), date(2027, 7, 18)))
        self.assertEqual((delivery.start_date, delivery.end_date),
                         (date(2027, 7, 5), date(2027, 7, 18)))
        self.assertEqual(module.revisions.count(), 1)
        self.assertEqual(check_updates(programme)['changes'], [])
        local_group.refresh_from_db()
        self.assertEqual((local_group.maximum_capacity, local_group.allocation_priority,
                          local_group.accept_new_learners), (37, 5, False))

    @patch('programme_suitability.catalog_lms.preview_import')
    def test_three_class_weight_breakdown_is_pinned_without_duplicating_records(self, mocked_preview):
        expanded = snapshot()
        weight = expanded['modules'][0]['ksb_weights']['130']
        weight.update({
            'mapping_count': 3, 'hard_count': 1, 'soft_count': 1, 'possible_count': 1,
            'total_weight': '70.00', 'hard_weight': '40.00',
            'soft_weight': '20.00', 'possible_weight': '10.00',
            'main_count': 1, 'secondary_count': 1,
            'possible_classification_count': 1,
            'main_weight': '40.00', 'secondary_weight': '20.00',
            'possible_classification_weight': '10.00',
        })
        mocked_preview.return_value = preview(expanded)
        scope = ('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41')
        approve_import(*scope, module_counts=MODULE_COUNTS)
        approve_import(*scope, module_counts=MODULE_COUNTS)
        pinned = CatalogDelivery.objects.get().module_revision.ksbs[0]['mapping_weight']
        self.assertEqual((pinned['hard_weight'], pinned['soft_weight'], pinned['possible_weight']),
                         ('40.00', '20.00', '10.00'))
        self.assertEqual(pinned['possible_classification_count'], 1)
        self.assertEqual((CatalogProgramme.objects.count(), CatalogModule.objects.count(),
                          CatalogDelivery.objects.count()), (1, 1, 1))

    @patch('programme_suitability.catalog_lms.preview_import')
    def test_admin_owned_module_counts_are_saved_in_first_pinned_revision(self, mocked_preview):
        mocked_preview.return_value = preview()
        approve_import('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41', module_counts=MODULE_COUNTS)
        module = CatalogModule.objects.get()
        self.assertEqual((module.reviews, module.books), (4, 2))
        self.assertEqual((module.revisions.first().reviews, module.revisions.first().books), (4, 2))
        self.assertEqual(module.revisions.first().ksbs[0]['mapping_weight']['total_weight'], '1060.00')
        self.assertEqual(module.lectures, 2)

    @patch('programme_suitability.catalog_lms.preview_import')
    def test_blank_optional_funding_band_is_persisted_as_missing(self, mocked_preview):
        mocked_preview.return_value = preview()
        pricing = {**PRICING, 'funding_band_maximum': ''}
        approve_import('a' * 64, 'PROG-ME-L4', None, None, None, pricing, '41', module_counts=MODULE_COUNTS)
        self.assertIsNone(CatalogProgramme.objects.get().funding_band_maximum)

    @patch('programme_suitability.catalog_lms.preview_import')
    def test_out_of_range_source_week_is_audited_without_becoming_a_schedulable_topic(self, mocked_preview):
        source = raw_snapshot()
        source['weeks'][1]['week_number'] = 999999
        normalized = normalize_snapshot(source, programme_id='PROG-ME-L4')
        mocked_preview.return_value = preview(normalized)

        approve_import(
            'a' * 64, 'PROG-ME-L4', None, None, None, PRICING, '41',
            module_counts=MODULE_COUNTS,
        )

        revision = CatalogModuleRevision.objects.get()
        self.assertEqual([week['week'] for week in revision.source_curriculum['weeks']], [1, 999999])
        self.assertEqual(list(revision.module.weekly_topics.values_list('week', flat=True)), [1])
        self.assertEqual(CatalogSourceLink.objects.filter(source_entity_type='weekly_topic').count(), 1)

    @patch('programme_suitability.catalog_lms.preview_import')
    def test_missing_counts_remain_missing_and_partial_counts_are_rejected(self, mocked_preview):
        mocked_preview.return_value = preview()
        scope = ('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41')
        for counts in ({'m1': {'reviews': 0}}, {'m1': {'reviews': None, 'books': 0}}):
            with self.assertRaises(Exception):
                approve_import(*scope, module_counts=counts)
            self.assertFalse(CatalogProgramme.objects.exists())
        approve_import(*scope, module_counts=None)
        module = CatalogModule.objects.get()
        self.assertEqual((module.reviews, module.books), (None, None))
        self.assertEqual((module.revisions.first().reviews, module.revisions.first().books), (None, None))

    @patch('programme_suitability.catalog_lms.preview_import')
    def test_explicit_zero_counts_are_preserved(self, mocked_preview):
        mocked_preview.return_value = preview()
        scope = ('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41')
        approve_import(*scope, module_counts={'m1': {'reviews': 0, 'books': 0}})
        module = CatalogModule.objects.get()
        self.assertEqual((module.reviews, module.books), (0, 0))
        self.assertEqual((module.revisions.first().reviews, module.revisions.first().books), (0, 0))

    @patch('programme_suitability.catalog_lms.preview_import')
    def test_each_new_module_may_omit_counts_without_becoming_zero(self, mocked_preview):
        expanded = snapshot()
        second = deepcopy(expanded['modules'][0])
        second['id'], second['name'] = 'm2', 'Second LMS module'
        second['weekly_topics'] = [{**topic, 'id': f"{topic['id']}-second"} for topic in second['weekly_topics']]
        expanded['modules'].append(second)
        mocked_preview.return_value = preview(expanded)
        scope = ('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41')
        approve_import(*scope, module_counts=MODULE_COUNTS)
        self.assertEqual({row.external_id: (row.reviews, row.books) for row in CatalogModule.objects.all()},
                         {'m1': (4, 2), 'm2': (None, None)})

    @patch('programme_suitability.catalog_lms.preview_import')
    def test_atomic_import_rolls_back_invalid_group_schedule(self, mocked_preview):
        broken = snapshot()
        broken['groups'][0]['end_time'] = '08:00'
        mocked_preview.return_value = preview(broken)
        with self.assertRaises(Exception):
            approve_import('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41', module_counts=MODULE_COUNTS)
        self.assertFalse(CatalogProgramme.objects.exists())
        self.assertFalse(CatalogSourceLink.objects.exists())

    @patch('programme_suitability.catalog_lms.check_updates')
    @patch('programme_suitability.catalog_lms.preview_import')
    def test_module_sync_creates_revision_and_repins_future_delivery(self, mocked_preview, mocked_check):
        mocked_preview.return_value = preview()
        result = approve_import('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41', module_counts=MODULE_COUNTS)
        programme = CatalogProgramme.objects.get(pk=result['programme_id'])
        delivery = CatalogDelivery.objects.get()
        pinned_revision = delivery.module_revision_id
        CatalogModule.objects.update(books=3, reviews=4)
        changed = deepcopy(snapshot())
        changed['modules'][0]['name'] = 'Social Media updated'
        changed['modules'][0]['weekly_topics'][0]['content'] = 'Updated introduction'
        key = 'module_template:m1:module_template'
        mocked_check.return_value = {
            'preview_fingerprint': 'b' * 64, 'snapshot': changed,
            'changes': [{'key': key, 'state': 'modified', 'entity_type': 'module_template', 'source_id': 'm1', 'fields': [{'field': 'name', 'before': 'Social Media', 'after': 'Social Media updated'}]}],
        }
        apply_updates(programme, 'b' * 64, [key], '41', programme.revision)
        delivery.refresh_from_db()
        module = CatalogModule.objects.get()
        self.assertNotEqual(delivery.module_revision_id, pinned_revision)
        self.assertEqual(module.revisions.count(), 2)
        self.assertEqual(module.revisions.first().name, 'Social Media updated')
        self.assertEqual((module.books, module.reviews), (3, 4))

    @patch('programme_suitability.catalog_lms.normalize_snapshot')
    @patch('programme_suitability.catalog_lms.read_catalogue_snapshot')
    @patch('programme_suitability.catalog_lms.preview_import')
    def test_existing_import_backfills_weights_without_recreating_links_or_history(self, mocked_preview, mocked_read, mocked_normalize):
        mocked_preview.return_value = preview()
        imported = approve_import('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41',
                                  module_counts=MODULE_COUNTS)
        programme = CatalogProgramme.objects.get(pk=imported['programme_id'])
        module = CatalogModule.objects.get()
        delivery = CatalogDelivery.objects.get()
        first_revision = delivery.module_revision
        old_ksbs = deepcopy(first_revision.ksbs)
        old_ksbs[0].pop('mapping_weight')
        first_revision.ksbs = old_ksbs
        first_revision.save(update_fields=['ksbs'])
        link = CatalogSourceLink.objects.get(local_entity_type='module_template')
        old_state = deepcopy(link.accepted_state)
        old_state.pop('ksb_weights')
        link.accepted_state = old_state
        link.accepted_fingerprint = canonical_fingerprint(old_state)
        link.save(update_fields=['accepted_state', 'accepted_fingerprint', 'updated_at'])
        link_count = CatalogSourceLink.objects.count()
        mocked_read.return_value = {'metrics': {'query_count': 6}, 'performance_warnings': []}
        current = snapshot()
        mocked_normalize.return_value = current
        changes = check_updates(programme)['changes']
        module_changes = [item for item in changes if item['entity_type'] == 'module_template']
        self.assertEqual(len(module_changes), 1)
        self.assertEqual(module_changes[0]['state'], 'modified')
        self.assertEqual(module_changes[0]['fields'][0]['field'], 'KSB 130 mapping weight')
        self.assertIsNone(module_changes[0]['fields'][0]['before'])
        with patch('programme_suitability.catalog_lms.timezone.localdate', return_value=date(2028, 1, 1)):
            apply_updates(programme, current['fingerprint'], [module_changes[0]['key']], '41', programme.revision)
        delivery.refresh_from_db()
        module.refresh_from_db()
        self.assertEqual(delivery.module_revision_id, first_revision.pk)
        self.assertNotIn('mapping_weight', first_revision.ksbs[0])
        self.assertEqual(module.revisions.first().ksbs[0]['mapping_weight']['total_weight'], '1060.00')
        self.assertEqual((module.books, module.reviews), (2, 4))
        self.assertEqual((CatalogProgramme.objects.count(), CatalogModule.objects.count(), CatalogDelivery.objects.count()), (1, 1, 1))
        self.assertEqual(CatalogSourceLink.objects.count(), link_count)
        self.assertEqual(check_updates(programme)['changes'], [])

    @patch('programme_suitability.catalog_lms.normalize_snapshot')
    @patch('programme_suitability.catalog_lms.read_catalogue_snapshot')
    @patch('programme_suitability.catalog_lms.preview_import')
    def test_weight_change_sync_is_idempotent_and_repins_future_delivery(self, mocked_preview, mocked_read, mocked_normalize):
        mocked_preview.return_value = preview()
        imported = approve_import('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41',
                                  module_counts=MODULE_COUNTS)
        programme = CatalogProgramme.objects.get(pk=imported['programme_id'])
        delivery = CatalogDelivery.objects.get()
        prior_revision = delivery.module_revision_id
        changed = deepcopy(snapshot())
        weight = changed['modules'][0]['ksb_weights']['130']
        weight['total_weight'] = '1080.00'
        weight['hard_weight'] = weight['main_weight'] = '1060.00'
        changed['fingerprint'] = 'b' * 64
        mocked_read.return_value = {'metrics': {'query_count': 6}, 'performance_warnings': []}
        mocked_normalize.return_value = changed
        difference = check_updates(programme)['changes']
        self.assertEqual(len(difference), 1)
        self.assertEqual(difference[0]['fields'][0]['after']['total_weight'], '1080.00')
        apply_updates(programme, changed['fingerprint'], [difference[0]['key']], '41', programme.revision)
        delivery.refresh_from_db()
        self.assertNotEqual(delivery.module_revision_id, prior_revision)
        self.assertEqual(delivery.module_revision.ksbs[0]['mapping_weight']['total_weight'], '1080.00')
        self.assertEqual((delivery.module_revision.books, delivery.module_revision.reviews), (2, 4))
        self.assertEqual(check_updates(programme)['changes'], [])
        self.assertEqual(CatalogModule.objects.get().revisions.count(), 2)

    @patch('programme_suitability.catalog_lms.normalize_snapshot')
    @patch('programme_suitability.catalog_lms.read_catalogue_snapshot')
    @patch('programme_suitability.catalog_lms.preview_import')
    def test_soft_only_source_change_is_audited_without_curriculum_revision(self, mocked_preview, mocked_read, mocked_normalize):
        mocked_preview.return_value = preview()
        imported = approve_import('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41',
                                  module_counts=MODULE_COUNTS)
        programme = CatalogProgramme.objects.get(pk=imported['programme_id'])
        module = CatalogModule.objects.get()
        delivery = CatalogDelivery.objects.get()
        pinned = delivery.module_revision_id
        original_revision = module.revision
        mocked_read.return_value = {'metrics': {'query_count': 6}, 'performance_warnings': []}
        changed = deepcopy(snapshot())
        weight = changed['modules'][0]['ksb_weights']['130']
        weight['soft_weight'] = weight['secondary_weight'] = '30.00'
        weight['total_weight'] = '1070.00'
        changed['fingerprint'] = 'b' * 64
        mocked_normalize.return_value = changed
        diff = check_updates(programme)['changes']
        self.assertEqual(len(diff), 1)
        self.assertEqual(diff[0]['fields'][0]['impact'], 'source_audit_only')
        self.assertEqual(diff[0]['fields'][0]['field'], 'KSB 130 source mapping details')
        apply_updates(programme, changed['fingerprint'], [diff[0]['key']], '41', programme.revision)
        module.refresh_from_db()
        delivery.refresh_from_db()
        self.assertEqual(module.revision, original_revision)
        self.assertEqual(module.revisions.count(), 1)
        self.assertEqual(delivery.module_revision_id, pinned)
        self.assertEqual(check_updates(programme)['changes'], [])
        link = CatalogSourceLink.objects.get(local_entity_type='module_template')
        self.assertEqual(link.accepted_state['ksb_weights']['130']['soft_weight'], '30.00')
        self.assertEqual(delivery.module_revision.ksbs[0]['mapping_weight']['soft_weight'], '20.00')

        hard_changed = deepcopy(changed)
        hard_weight = hard_changed['modules'][0]['ksb_weights']['130']
        hard_weight['hard_weight'] = hard_weight['main_weight'] = '1080.00'
        hard_weight['total_weight'] = '1110.00'
        hard_changed['fingerprint'] = 'c' * 64
        mocked_normalize.return_value = hard_changed
        programme.refresh_from_db()
        hard_diff = check_updates(programme)['changes']
        self.assertEqual(hard_diff[0]['fields'][0]['impact'], 'hard_readiness')
        with patch('programme_suitability.catalog_lms.timezone.localdate', return_value=date(2028, 1, 1)):
            apply_updates(programme, hard_changed['fingerprint'], [hard_diff[0]['key']], '41', programme.revision)
        module.refresh_from_db()
        delivery.refresh_from_db()
        self.assertEqual(module.revisions.count(), 2)
        self.assertEqual(delivery.module_revision_id, pinned)
        self.assertEqual(module.revisions.first().ksbs[0]['mapping_weight']['hard_weight'], '1080.00')
        self.assertEqual((module.books, module.reviews), (2, 4))

    @patch('programme_suitability.catalog_lms.normalize_snapshot')
    @patch('programme_suitability.catalog_lms.read_catalogue_snapshot')
    @patch('programme_suitability.catalog_lms.preview_import')
    def test_selective_new_three_class_module_does_not_apply_unselected_group_change(self, mocked_preview, mocked_read, mocked_normalize):
        mocked_preview.return_value = preview()
        imported = approve_import('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41',
                                  module_counts=MODULE_COUNTS)
        programme = CatalogProgramme.objects.get(pk=imported['programme_id'])
        first_delivery = CatalogDelivery.objects.get()
        first_revision = first_delivery.module_revision_id
        changed = deepcopy(snapshot())
        changed['groups'][0]['weekday'] = 1
        second = deepcopy(changed['modules'][0])
        second['id'], second['name'] = 'm2', 'New three-class module'
        second['weekly_topics'] = [{**topic, 'id': f"{topic['id']}-second"} for topic in second['weekly_topics']]
        weight = second['ksb_weights']['130']
        weight.update({'mapping_count': 3, 'hard_count': 1, 'soft_count': 1, 'possible_count': 1,
                       'hard_weight': '40.00', 'soft_weight': '20.00', 'possible_weight': '10.00',
                       'total_weight': '70.00', 'main_count': 1, 'secondary_count': 1,
                       'possible_classification_count': 1, 'main_weight': '40.00',
                       'secondary_weight': '20.00', 'possible_classification_weight': '10.00'})
        changed['modules'].append(second)
        changed['fingerprint'] = 'b' * 64
        mocked_read.return_value = {'metrics': {'query_count': 6}, 'performance_warnings': []}
        mocked_normalize.return_value = changed
        diff = check_updates(programme)['changes']
        self.assertEqual({(item['entity_type'], item['state']) for item in diff},
                         {('group', 'modified'), ('module_template', 'new'), ('module_delivery', 'new')})
        selected = [item['key'] for item in diff if item['entity_type'].startswith('module_')]
        apply_updates(programme, changed['fingerprint'], selected, '41', programme.revision)
        first_delivery.refresh_from_db()
        self.assertEqual(first_delivery.module_revision_id, first_revision)
        self.assertEqual((CatalogModule.objects.count(), CatalogDelivery.objects.count()), (2, 2))
        new_module = CatalogModule.objects.get(external_id='m2')
        self.assertEqual((new_module.reviews, new_module.books), (None, None))
        self.assertEqual((new_module.revisions.first().reviews, new_module.revisions.first().books), (None, None))
        self.assertEqual(new_module.revisions.first().ksbs[0]['mapping_weight']['hard_weight'], '40.00')
        self.assertEqual(new_module.revisions.first().ksbs[0]['mapping_weight']['possible_weight'], '10.00')
        programme.refresh_from_db()
        remaining = check_updates(programme)['changes']
        self.assertEqual([(item['entity_type'], item['state']) for item in remaining], [('group', 'modified')])

    @patch('programme_suitability.catalog_lms.preview_import')
    def test_sync_rejects_stale_local_programme_revision(self, mocked_preview):
        mocked_preview.return_value = preview()
        result = approve_import('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41', module_counts=MODULE_COUNTS)
        programme = CatalogProgramme.objects.get(pk=result['programme_id'])
        expected = programme.revision
        CatalogProgramme.objects.filter(pk=programme.pk).update(revision=expected + 1)
        with self.assertRaises(CatalogLmsError) as failure:
            apply_updates(programme, 'b' * 64, ['module_template:m1:module_template'], '41', expected)
        self.assertEqual(failure.exception.code, 'catalog_revision_conflict')


@patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '1', 'API_REQUIRE_AUTH': '1'})
class LmsCatalogueApiTests(TestCase):
    url = '/enrolment_api/programme-structure/catalog/lms/preview/'

    def setUp(self):
        staff = StaffUser.objects.create(id=880, username='Import Admin', access='enrolment')
        account = LoginAccount.objects.create(
            id=880, subject_type='staff', subject_id=staff.id, role='staff',
            email='import-admin@example.test', is_active=True,
        )
        self.client = Client(enforce_csrf_checks=True)
        self.client.cookies[COOKIE_NAME] = issue_session(account)[0]
        self.csrf = self.client.get('/learner_api/enrollment-csrf/').json()['csrfToken']
        self.payload = {
            'programme_id': 'PROG-ME-L4', 'cohort_start_date': '2027-01-01',
            'standard_ref': 'ST0596', 'standard_version': '1.0',
        }

    def post(self):
        return self.client.post(
            self.url, self.payload, content_type='application/json', HTTP_X_CSRFTOKEN=self.csrf,
        )

    def test_import_endpoints_require_authenticated_enrolment_staff(self):
        self.assertEqual(Client().post(self.url, self.payload, content_type='application/json').status_code, 401)

    @patch('enrolment_api.programme_catalog.preview_import')
    @patch('enrolment_api.programme_catalog.catalogue_lms_schema_ready', return_value=False)
    def test_preview_remains_read_only_when_link_migration_is_pending(self, _ready, mocked_preview):
        mocked_preview.return_value = preview()
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()['can_import'])
        self.assertIn('migration 0019', response.json()['missing_fields'][-1])
        self.assertFalse(CatalogProgramme.objects.exists())

    @patch('enrolment_api.programme_catalog.preview_import', side_effect=LmsReadUnavailable('connection_timeout'))
    def test_source_failures_are_distinct_and_do_not_write(self, _preview):
        response = self.post()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['code'], 'connection_timeout')
        self.assertFalse(CatalogProgramme.objects.exists())

    @patch('programme_suitability.catalog_lms.preview_import')
    def test_import_api_keeps_omitted_counts_missing_and_reuses_linked_pricing(self, mocked_preview):
        mocked_preview.return_value = preview()
        payload = self.payload | {'preview_fingerprint': 'a' * 64, 'pricing': PRICING}
        url = '/enrolment_api/programme-structure/catalog/lms/import/'
        missing_pricing = self.client.post(
            url, self.payload | {'preview_fingerprint': 'a' * 64},
            content_type='application/json', HTTP_X_CSRFTOKEN=self.csrf,
        )
        self.assertEqual(missing_pricing.status_code, 400, missing_pricing.content[:700])
        self.assertIn('pricing', missing_pricing.json()['fields'])
        created = self.client.post(url, payload, content_type='application/json', HTTP_X_CSRFTOKEN=self.csrf)
        self.assertEqual(created.status_code, 201, created.content[:700])
        self.assertEqual((CatalogModule.objects.get().reviews, CatalogModule.objects.get().books), (None, None))

        reused = self.client.post(
            url, self.payload | {'preview_fingerprint': 'a' * 64},
            content_type='application/json', HTTP_X_CSRFTOKEN=self.csrf,
        )
        self.assertEqual(reused.status_code, 200, reused.content[:700])
        self.assertTrue(reused.json()['pricing_reused'])
        self.assertEqual(str(CatalogProgramme.objects.get().total_cost), '6000.00')

    @patch('programme_suitability.catalog_lms.preview_import')
    def test_counts_patch_persists_and_reprices_future_delivery(self, mocked_preview):
        mocked_preview.return_value = preview()
        imported = approve_import('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41',
                                  module_counts={'m1': {'reviews': 0, 'books': 0}})
        programme_id = imported['programme_id']
        module = CatalogModule.objects.get()
        delivery = CatalogDelivery.objects.get()
        CatalogModule.objects.filter(pk=module.pk).update(reviews=None, books=None)
        CatalogModuleRevision.objects.filter(pk=delivery.module_revision_id).update(reviews=None, books=None)
        module.refresh_from_db()
        first_revision = delivery.module_revision_id
        link_count = CatalogSourceLink.objects.count()
        path = f'/enrolment_api/programme-structure/catalog/programmes/{programme_id}/'
        module_url = path + f'modules/{module.pk}/'
        pricing_url = path + f'pricing/?group_id={delivery.group_id}'
        self.assertIsNone(self.client.get(pricing_url).json()['pricing']['rates']['review'])

        response = self.client.patch(module_url, {'reviews': 4, 'books': 2}, content_type='application/json',
                                     HTTP_IF_MATCH=f'"{module.revision}"', HTTP_X_CSRFTOKEN=self.csrf)
        self.assertEqual(response.status_code, 200, response.content[:700])
        self.assertEqual((response.json()['reviews'], response.json()['books']), (4, 2))
        module.refresh_from_db()
        delivery.refresh_from_db()
        self.assertNotEqual(delivery.module_revision_id, first_revision)
        self.assertEqual((delivery.module_revision.reviews, delivery.module_revision.books), (4, 2))
        self.assertEqual((CatalogModule.objects.get(pk=module.pk).reviews,
                          CatalogModule.objects.get(pk=module.pk).books), (4, 2))
        self.assertEqual(CatalogSourceLink.objects.count(), link_count)
        refreshed = self.client.get(path).json()
        self.assertEqual((refreshed['modules'][0]['reviews'], refreshed['modules'][0]['books']), (4, 2))
        rates = self.client.get(pricing_url).json()['pricing']['rates']
        self.assertEqual((rates['review'], rates['book']), ('187.50', '125.00'))
        self.assertEqual(self.client.patch(module_url, {'reviews': 5, 'books': 2}, content_type='application/json',
                                           HTTP_IF_MATCH='"1"', HTTP_X_CSRFTOKEN=self.csrf).status_code, 409)
        self.assertEqual(self.client.patch(module_url, {'name': 'Changed by hand'}, content_type='application/json',
                                           HTTP_IF_MATCH=f'"{module.revision}"', HTTP_X_CSRFTOKEN=self.csrf).status_code, 400)
        self.assertEqual(self.client.patch(module_url, {'reviews': None, 'books': 0}, content_type='application/json',
                                           HTTP_IF_MATCH=f'"{module.revision}"', HTTP_X_CSRFTOKEN=self.csrf).status_code, 400)

    @patch('programme_suitability.catalog_lms.normalize_snapshot')
    @patch('programme_suitability.catalog_lms.read_catalogue_snapshot')
    @patch('programme_suitability.catalog_lms.preview_import')
    def test_admin_counts_do_not_create_sync_conflict_or_duplicates(self, mocked_preview, mocked_read, mocked_normalize):
        mocked_preview.return_value = preview()
        imported = approve_import('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41',
                                  module_counts=MODULE_COUNTS)
        programme = CatalogProgramme.objects.get(pk=imported['programme_id'])
        module = CatalogModule.objects.get()
        delivery = CatalogDelivery.objects.get()
        module_url = f'/enrolment_api/programme-structure/catalog/programmes/{programme.pk}/modules/{module.pk}/'
        response = self.client.patch(module_url, {'reviews': 6, 'books': 3}, content_type='application/json',
                                     HTTP_IF_MATCH=f'"{module.revision}"', HTTP_X_CSRFTOKEN=self.csrf)
        self.assertEqual(response.status_code, 200, response.content[:700])
        mocked_read.return_value = {'metrics': {'query_count': 6}, 'performance_warnings': []}
        mocked_normalize.return_value = snapshot()
        self.assertEqual(check_updates(programme)['changes'], [])
        self.assertEqual((CatalogModule.objects.count(), CatalogDelivery.objects.count()), (1, 1))
        self.assertEqual(CatalogSourceLink.objects.filter(local_entity_type='module_template').count(), 1)

        changed = deepcopy(snapshot())
        changed['modules'][0]['name'] = 'Updated LMS title'
        key = 'module_template:m1:module_template'
        with patch('programme_suitability.catalog_lms.check_updates', return_value={
            'preview_fingerprint': 'b' * 64, 'snapshot': changed,
            'changes': [{'key': key, 'state': 'modified', 'entity_type': 'module_template',
                         'source_id': 'm1', 'fields': [{'field': 'name', 'before': 'Social Media', 'after': 'Updated LMS title'}]}],
        }):
            apply_updates(programme, 'b' * 64, [key], '41', programme.revision)
        module.refresh_from_db()
        delivery.refresh_from_db()
        self.assertEqual((module.reviews, module.books), (6, 3))
        self.assertEqual((module.revisions.first().reviews, module.revisions.first().books), (6, 3))
        self.assertEqual((delivery.module_revision.reviews, delivery.module_revision.books), (6, 3))
        self.assertEqual((CatalogProgramme.objects.count(), CatalogModule.objects.count(), CatalogDelivery.objects.count()), (1, 1, 1))

    @patch('programme_suitability.catalog_lms.preview_import')
    def test_count_edit_keeps_started_delivery_revision(self, mocked_preview):
        mocked_preview.return_value = preview()
        imported = approve_import('a' * 64, 'PROG-ME-L4', date(2027, 1, 1), 'ST0596', '1.0', PRICING, '41',
                                  module_counts=MODULE_COUNTS)
        module = CatalogModule.objects.get()
        delivery = CatalogDelivery.objects.get()
        first_revision = delivery.module_revision_id
        url = (f'/enrolment_api/programme-structure/catalog/programmes/{imported["programme_id"]}/'
               f'modules/{module.pk}/')
        with patch('enrolment_api.programme_catalog.timezone.localdate', return_value=date(2028, 1, 1)):
            response = self.client.patch(url, {'reviews': 7, 'books': 5}, content_type='application/json',
                                         HTTP_IF_MATCH=f'"{module.revision}"', HTTP_X_CSRFTOKEN=self.csrf)
        self.assertEqual(response.status_code, 200, response.content[:700])
        delivery.refresh_from_db()
        module.refresh_from_db()
        self.assertEqual(delivery.module_revision_id, first_revision)
        self.assertEqual((delivery.module_revision.reviews, delivery.module_revision.books), (4, 2))
        self.assertEqual((module.revisions.first().reviews, module.revisions.first().books), (7, 5))
        self.assertEqual(module.revisions.first().ksbs[0]['mapping_weight']['total_weight'], '1060.00')
