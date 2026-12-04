import os
import unittest
from decimal import Decimal
from copy import deepcopy
from unittest.mock import MagicMock, patch

from . import lms_programme_reviews_source as source


def snapshot(pid='fixture-programme'):
    return {
        'programme_id': pid,
        'templates': [dict(id='r1', programme_id=pid, name='Fixture review', enabled=True,
                           recurrence_interval=12, recurrence_unit='weeks', schedule_anchor_date='2027-01-01',
                           occurrence_count=3, review_type_id='t1', applicability={'condition': 'fixture'}),
                      dict(id='r2', programme_id=pid, name='Disabled fixture', enabled=False, review_type_id=None)],
        'types': [dict(id='t1', name='Fixture type', code='FIXTURE')],
        'sections': [dict(id='s2', review_id='r1', title='Second', display_order=2),
                     dict(id='s1', review_id='r1', title='First', display_order=1)],
        'fields': [dict(id='f2', review_id='r1', section_id='s1', display_order=2, parent_field_id='f1', condition_value='yes', configuration={'options': ['a', 'b']}),
                   dict(id='f1', review_id='r1', section_id='s1', display_order=1, parent_field_id=None)],
    }


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cur = self.conn.cursor.return_value.__enter__.return_value
        self.cur.fetchone.return_value = {'read_only': 'on'}
        self.meta = [dict(table_name=t, column_name=c, readable=True, schema_usage=True)
                     for t, columns in source.TABLE_COLUMNS.items() for c in columns]
        self.patch = patch.object(source, '_connect', return_value=self.conn)
        self.patch.start(); self.addCleanup(self.patch.stop)

    def responses(self, data=None):
        data = data or snapshot()
        self.cur.fetchall.side_effect = [self.meta, [{'programme_id': data['programme_id']}],
                                        data['templates'], data['types'], data['sections'], data['fields']]

    def test_complete_select_only_read_only_bounded_parameterised_snapshot(self):
        self.responses()
        result = source.read_review_snapshot('fixture-programme')
        self.assertEqual(result, snapshot())
        self.assertTrue(self.conn.read_only)
        for call in self.cur.execute.call_args_list:
            query = call.args[0]
            text = query if isinstance(query, str) else query.as_string()
            self.assertTrue(text.lstrip().upper().startswith('SELECT'))
            self.assertNotIn('fixture-programme', text)
            self.assertNotIn('learner', text)
        self.conn.commit.assert_not_called()
        self.conn.rollback.assert_called_once(); self.conn.close.assert_called_once()

    def test_missing_table_column_and_permissions_are_distinct(self):
        variants = [([], 'reviews_table_unavailable'),
                    ([r for r in self.meta if (r['table_name'], r['column_name']) != ('review_templates', 'name')], 'reviews_columns_unavailable'),
                    ([r | {'readable': False} for r in self.meta], 'reviews_select_denied')]
        for rows, code in variants:
            self.cur.fetchall.side_effect = None; self.cur.fetchall.return_value = rows
            with self.assertRaises(source.ReviewsSourceError) as caught:
                source.read_review_snapshot('fixture-programme')
            self.assertEqual(caught.exception.code, code)

    def test_cross_programme_and_orphan_relationships_rejected(self):
        for mutate in [lambda d: d['templates'][0].update(programme_id='other'),
                       lambda d: d['templates'][0].update(review_type_id='missing'),
                       lambda d: d['fields'][0].update(section_id='missing'),
                       lambda d: d['fields'][0].update(parent_field_id='missing'),
                       lambda d: d['sections'].append(deepcopy(d['sections'][0]))]:
            data = snapshot(); mutate(data)
            with self.assertRaises(source.ReviewsSourceError): source.validate_snapshot(data, 'fixture-programme')

    def test_read_failure_is_sanitized_and_does_not_return_partial_data(self):
        self.cur.execute.side_effect = RuntimeError('secret fixture password')
        with self.assertRaises(source.ReviewsSourceError) as caught: source.read_review_snapshot('fixture-programme')
        self.assertNotIn('secret', str(caught.exception))
        self.conn.rollback.assert_called_once()

    def test_decimal_configuration_remains_json_serializable_and_precise(self):
        import json
        data = snapshot(); data['templates'][0]['expected_otjh'] = Decimal('2.50')
        self.responses(data)
        result = source.read_review_snapshot('fixture-programme')
        self.assertEqual(result['templates'][0]['expected_otjh'], '2.50')
        json.dumps(result)


class ConnectionTests(unittest.TestCase):
    def test_isolated_connection_pins_branch_tls_and_timeouts(self):
        with patch.dict(os.environ, {'LMS_REVIEWS_READONLY_DATABASE_URL': f'postgresql://fixture:secret@{source.SOURCE_HOST}/neondb?sslmode=disable'}, clear=True), patch.object(source.psycopg, 'connect') as connect:
            source._connect()
            options = connect.call_args.kwargs
            self.assertEqual(options['host'], source.SOURCE_HOST)
            self.assertEqual(options['sslmode'], 'verify-full')
            self.assertEqual(options['connect_timeout'], 5)
            self.assertFalse(options['autocommit'])
            self.assertEqual(options['options'], '')
            self.assertEqual(connect.return_value.adapters.register_loader.call_args_list[0].args,
                             ('json', source.JsonLoader))
            self.assertEqual(connect.return_value.adapters.register_loader.call_args_list[1].args,
                             ('jsonb', source.JsonbLoader))

    def test_production_wrong_database_injected_options_and_absent_source_fail_closed(self):
        for url in ['', 'postgresql://a:b@production.neon.tech/neondb',
                    f'postgresql://a:b@{source.SOURCE_HOST}/other',
                    f'postgresql://a:b@{source.SOURCE_HOST}/neondb?options=unsafe']:
            with patch.dict(os.environ, {'LMS_REVIEWS_READONLY_DATABASE_URL': url}, clear=True), patch.object(source.psycopg, 'connect') as connect:
                with self.assertRaises(source.ReviewsSourceError): source._connect()
                connect.assert_not_called()

    def test_existing_reader_requires_exact_project_branch_database(self):
        with patch.dict(os.environ, {'LMS_READONLY_DATABASE_URL': f'postgresql://a:b@{source.SOURCE_HOST}/neondb',
                                    'LMS_READONLY_BRANCH_ID': 'production'}, clear=True), patch.object(source.lms_readonly, '_connect_safely') as connect:
            with self.assertRaises(source.ReviewsSourceError): source._connect()
            connect.assert_not_called()
