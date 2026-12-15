"""Directory paging contracts without connecting to PostgreSQL."""
import json
from unittest.mock import MagicMock, patch

from django.test import RequestFactory, SimpleTestCase

from . import views
from .directory import learner_directory_filtered, learner_directory_queryset


class DirectoryPagingTests(SimpleTestCase):
    def test_unpaged_contract_remains_available_for_bulk_and_wizard(self):
        request = RequestFactory().get('/learner_api/enrolment-users/')
        source = [object(), object()]
        with patch.dict('os.environ', {'LEARNER_API_REQUIRE_AUTH': '0'}), \
             patch.object(views, 'learner_directory_queryset', return_value=source), \
             patch.object(views, 'to_list_row', side_effect=lambda row: {'id': str(source.index(row) + 1)}), \
             patch.object(views, '_annotate_account_state'), \
             patch.object(views, 'learner_directory_totals') as totals:
            response = views.enrolment_users(request)

        self.assertEqual(json.loads(response.content), {'count': 2, 'results': [{'id': '1'}, {'id': '2'}]})
        totals.assert_not_called()

    def test_paged_response_maps_only_the_requested_slice(self):
        request = RequestFactory().get('/learner_api/enrolment-users/', {
            'limit': '8', 'offset': '16', 'search': 'synthetic', 'summary': 'learners',
        })
        filtered = MagicMock()
        filtered.count.return_value = 37
        filtered.__getitem__.return_value = [object() for _ in range(8)]
        facets = {'programmes': ['A'], 'caseOwners': [], 'types': ['User'], 'cohorts': [], 'groups': []}
        with patch.dict('os.environ', {'LEARNER_API_REQUIRE_AUTH': '0'}), \
             patch.object(views, 'learner_directory_queryset') as source, \
             patch.object(views, 'learner_directory_totals', return_value={'totalCount': 42, 'activeCount': 19}), \
             patch.object(views, 'learner_directory_facets', return_value=facets), \
             patch.object(views, 'learner_directory_filtered', return_value=filtered) as filtering, \
             patch.object(views, 'to_list_row', side_effect=lambda _row: {'id': '1'}) as mapper, \
             patch.object(views, '_annotate_account_state') as accounts:
            response = views.enrolment_users(request)

        self.assertEqual(response.status_code, 200)
        data = json.loads(response.content)
        self.assertEqual((data['count'], data['totalCount'], data['activeCount']), (37, 42, 19))
        self.assertEqual(len(data['results']), 8)
        self.assertEqual(data['facets'], facets)
        filtered.__getitem__.assert_called_once_with(slice(16, 24))
        self.assertEqual(mapper.call_count, 8)
        self.assertEqual(len(accounts.call_args.args[0]), 8)
        filtering.assert_called_once_with(source.return_value, request.GET)

    def test_bad_page_limits_are_rejected_without_a_query(self):
        with patch.dict('os.environ', {'LEARNER_API_REQUIRE_AUTH': '0'}), \
             patch.object(views, 'learner_directory_queryset') as source:
            for params in ({'limit': '0'}, {'limit': '101'}, {'offset': '-1'}, {'limit': 'abc'}):
                response = views.enrolment_users(RequestFactory().get('/learner_api/enrolment-users/', params))
                self.assertEqual(response.status_code, 400)
            source.assert_not_called()

    def test_filter_options_remain_staff_only(self):
        request = RequestFactory().get('/learner_api/enrolment-users/directory-options/', {'programme': 'A'})
        with patch('login.permissions.authenticate_request', return_value=MagicMock(role='learner')), \
             patch.object(views, 'learner_directory_queryset') as source:
            response = views.enrolment_directory_options(request)
            self.assertEqual(response.status_code, 403)
            source.assert_not_called()

    def test_filter_query_compiles_and_is_sliced_before_evaluation(self):
        queryset = learner_directory_filtered(learner_directory_queryset(), {
            'search': 'synthetic', 'groups': ' A ~ B ', 'type': 'User',
            'programme': ' Programme A ', 'cohort': ' Cohort A ',
            'caseOwner': ' Owner A ', 'programmeStatus': 'Active', 'summary': 'active',
        })
        sql = str(queryset[8:16].query)
        self.assertIn('LIMIT 8 OFFSET 8', sql)
        self.assertIn('LOWER(', sql)
        self.assertIn('TRIM(', sql)

    def test_recorded_filter_compiles_as_a_database_predicate(self):
        connection = MagicMock()
        connection.cursor.return_value.__enter__.return_value.fetchone.return_value = ('attendance_preferences',)
        with patch('learner_api.directory.connections', {'enrolment': connection}):
            queryset = learner_directory_filtered(learner_directory_queryset(), {'attendanceMode': 'lazy'})
        sql = str(queryset.query)
        self.assertIn('attendance_preferences', sql)
        self.assertIn('EXISTS', sql)

    def test_attendance_modes_can_be_limited_to_visible_learner_ids(self):
        from .attendance_mode import attendance_modes

        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        with patch('login.permissions.authenticate_request', return_value=MagicMock(role='staff')), \
             patch('learner_api.attendance_mode.connections', {'enrolment': connection}), \
             patch('learner_api.attendance_mode._ready', return_value=True), \
             patch('learner_api.attendance_mode.rows', return_value=[]):
            response = attendance_modes(RequestFactory().get('/learner_api/attendance-mode/', {'ids': '12,13'}))
            invalid = attendance_modes(RequestFactory().get('/learner_api/attendance-mode/', {'ids': '12,abc'}))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(invalid.status_code, 400)
        cursor.execute.assert_called_once_with(
            'SELECT * FROM "Learner".attendance_preferences WHERE learner_id = ANY(%s)', [[12, 13]],
        )

