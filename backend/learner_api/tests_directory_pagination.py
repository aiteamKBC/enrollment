"""Directory paging contracts without connecting to PostgreSQL."""
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import RequestFactory, SimpleTestCase

from . import views
from .directory import directory_count_key, learner_directory_filtered, learner_directory_queryset, read_directory_count, sign_directory_count
from .mappers import EDIT_DETAIL_FIELDS, ValidationError, validate_choices, write_staff_fields
from .models import EnrolmentUser


class DirectoryPagingTests(SimpleTestCase):
    def test_status_validation_uses_distinct_display_labels_for_existing_api_fields(self):
        validate_choices({'status': 'FullUser', 'programmeStatus': 'Active'})
        with self.assertRaisesRegex(ValidationError, 'Invalid Subscription status:'):
            validate_choices({'status': 'Active'})
        with self.assertRaisesRegex(ValidationError, 'Invalid Status:'):
            validate_choices({'programmeStatus': 'FullUser'})
        with self.assertRaisesRegex(ValidationError, 'Invalid Subscription status:'):
            write_staff_fields({'status': 'Active'})

    def test_directory_without_actions_skips_plan_and_account_queries(self):
        request = RequestFactory().get('/learner_api/enrolment-users/', {
            'limit': '8', 'includeActionMetadata': 'false', 'includeMetadata': 'false',
        })
        source = MagicMock()
        source.count.return_value = 1
        source.__getitem__.return_value = [object()]
        with patch.dict('os.environ', {'LEARNER_API_REQUIRE_AUTH': '0'}), \
             patch.object(views, 'learner_directory_queryset', return_value=source) as queryset, \
             patch.object(views, 'to_list_row', return_value={'id': '1'}) as mapper, \
             patch.object(views, '_annotate_account_state') as accounts:
            response = views.enrolment_users(request)

        self.assertEqual(json.loads(response.content), {'count': 1, 'results': [{'id': '1'}]})
        queryset.assert_called_once_with('', include_action_metadata=False)
        mapper.assert_called_once_with(source.__getitem__.return_value[0], include_action_metadata=False)
        accounts.assert_not_called()
        sql = str(learner_directory_queryset(include_action_metadata=False).query)
        self.assertNotIn('"Learning_plan"', sql)
        self.assertNotIn('"Training_plan"', sql)

    def test_edit_details_use_the_edit_projection(self):
        request = RequestFactory().get('/learner_api/enrolment-users/8/fields/')
        with patch('login.permissions.authenticate_request', return_value=SimpleNamespace(role='staff')), \
             patch.object(EnrolmentUser.all_learners, 'only') as only, \
             patch.object(views, 'to_edit_fields', return_value={'id': '8'}) as mapper:
            row = only.return_value.filter.return_value.first.return_value
            response = views.enrolment_user_fields(request, 8)

        self.assertEqual(json.loads(response.content), {'id': '8'})
        only.assert_called_once_with(*EDIT_DETAIL_FIELDS)
        mapper.assert_called_once_with(row)
        sql = str(EnrolmentUser.all_learners.only(*EDIT_DETAIL_FIELDS).query)
        self.assertNotIn('"Learning_plan"', sql)
        self.assertNotIn('"Training_plan"', sql)
        self.assertIn('"National_insurance_number"', sql)

    def test_name_search_uses_only_the_display_name_and_accepts_words(self):
        source = learner_directory_queryset()
        name_only = str(learner_directory_filtered(source, {'search': '  Ada  Lovelace ', 'searchBy': 'name'}).values('id').query)
        legacy = str(learner_directory_filtered(source, {'search': 'Lovelace'}).values('id').query)
        self.assertIn('Ada', name_only)
        self.assertIn('Lovelace', name_only)
        self.assertNotIn('"Email"', name_only)
        self.assertNotIn('"Group"', name_only)
        self.assertNotIn('"Programme"', name_only)
        self.assertIn('"Email"', legacy)
        filtered = str(learner_directory_filtered(source, {'search': 'Ada', 'searchBy': 'name', 'programme': 'Project A', 'groups': 'Group A'}).values('id').query)
        self.assertIn('"Programme"', filtered)
        self.assertIn('"Group"', filtered)

    def test_count_token_is_scoped_to_query_and_account_and_expires(self):
        def request(offset=0, search='Ada', pk=4):
            built = RequestFactory().get('/learner_api/enrolment-users/', {'searchBy': 'name', 'search': search, 'limit': 8, 'offset': offset})
            built.login_account = SimpleNamespace(pk=pk, role='staff', subject_type='staff', subject_id=pk)
            return built

        key = directory_count_key(request())
        snapshot = sign_directory_count(key, 42)
        token = snapshot['countToken']
        self.assertEqual(read_directory_count(directory_count_key(request(offset=8)), token), snapshot)
        self.assertIsNone(read_directory_count(directory_count_key(request(search='Grace')), token))
        self.assertIsNone(read_directory_count(directory_count_key(request(pk=5)), token))
        self.assertIsNone(read_directory_count(key, token + 'changed'))
        from time import time
        with patch('django.core.signing.time.time', return_value=time() + 31):
            self.assertIsNone(read_directory_count(key, token))

    def test_pagination_uses_the_snapshot_and_recounts_if_the_slice_shrank(self):
        request = RequestFactory().get('/learner_api/enrolment-users/', {
            'searchBy': 'name', 'search': 'Ada', 'limit': 8, 'offset': 8, 'includeMetadata': 'false',
        })
        request.login_account = SimpleNamespace(pk=4, role='staff', subject_type='staff', subject_id=4)
        snapshot = sign_directory_count(directory_count_key(request), 9)
        request.GET = request.GET.copy()
        request.GET['countToken'] = snapshot['countToken']
        source = MagicMock()
        filtered = source.filter.return_value
        filtered.__getitem__.return_value = [object()]
        with patch.dict('os.environ', {'LEARNER_API_REQUIRE_AUTH': '0'}), \
             patch.object(views, 'learner_directory_queryset', return_value=source), \
             patch.object(views, 'to_list_row', return_value={'id': '9'}), \
             patch.object(views, '_annotate_account_state'):
            self.assertEqual(json.loads(views.enrolment_users(request).content)['countToken'], snapshot['countToken'])
            filtered.count.assert_not_called()
            filtered.__getitem__.return_value = []
            filtered.count.return_value = 8
            updated = json.loads(views.enrolment_users(request).content)

        self.assertEqual((updated['count'], updated['results']), (8, []))
        self.assertNotEqual(updated['countToken'], snapshot['countToken'])
        filtered.count.assert_called_once_with()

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
        filtered.count.assert_called_once_with()
        filtered.__getitem__.assert_called_once_with(slice(16, 24))
        self.assertEqual(mapper.call_count, 8)
        self.assertEqual(len(accounts.call_args.args[0]), 8)
        filtering.assert_called_once_with(source.return_value, request.GET)

    def test_unfiltered_learner_page_reuses_total_for_the_last_page(self):
        request = RequestFactory().get('/learner_api/enrolment-users/', {
            'limit': '8', 'offset': '50000', 'search': ' ', 'type': 'all', 'summary': 'learners',
        })
        source = MagicMock()
        source.__getitem__.return_value = [object()]
        with patch.dict('os.environ', {'LEARNER_API_REQUIRE_AUTH': '0'}), \
             patch.object(views, 'learner_directory_queryset', return_value=source), \
             patch.object(views, 'learner_directory_totals', return_value={'totalCount': 50001, 'activeCount': 19}), \
             patch.object(views, 'learner_directory_facets', return_value={}), \
             patch.object(views, 'to_list_row', return_value={'id': '50001'}), \
             patch.object(views, '_annotate_account_state'):
            response = views.enrolment_users(request)

        data = json.loads(response.content)
        self.assertEqual((data['count'], data['totalCount'], data['activeCount']), (50001, 50001, 19))
        self.assertEqual(data['results'], [{'id': '50001'}])
        source.__getitem__.assert_called_once_with(slice(50000, 50008))
        source.count.assert_not_called()

    def test_bad_page_limits_are_rejected_without_a_query(self):
        with patch.dict('os.environ', {'LEARNER_API_REQUIRE_AUTH': '0'}), \
             patch.object(views, 'learner_directory_queryset') as source:
            for params in ({'limit': '0'}, {'limit': '101'}, {'offset': '-1'}, {'limit': 'abc'}):
                response = views.enrolment_users(RequestFactory().get('/learner_api/enrolment-users/', params))
                self.assertEqual(response.status_code, 400)
            source.assert_not_called()

    def test_results_only_search_counts_matches_without_directory_metadata(self):
        request = RequestFactory().get('/learner_api/enrolment-users/', {
            'limit': '8', 'offset': '16', 'search': 'synthetic', 'includeMetadata': 'false',
        })
        source = MagicMock()
        filtered = source.filter.return_value
        filtered.count.return_value = 17
        filtered.__getitem__.return_value = [object()]
        with patch.dict('os.environ', {'LEARNER_API_REQUIRE_AUTH': '0'}), \
             patch.object(views, 'learner_directory_queryset', return_value=source), \
             patch.object(views, 'learner_directory_totals') as totals, \
             patch.object(views, 'learner_directory_facets') as facets, \
             patch.object(views, 'to_list_row', return_value={'id': '17'}), \
             patch.object(views, '_annotate_account_state'):
            response = views.enrolment_users(request)

        self.assertEqual(json.loads(response.content), {'count': 17, 'results': [{'id': '17'}]})
        filtered.count.assert_called_once_with()
        filtered.__getitem__.assert_called_once_with(slice(16, 24))
        source.count.assert_not_called()
        totals.assert_not_called()
        facets.assert_not_called()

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

