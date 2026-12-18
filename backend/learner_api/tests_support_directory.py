"""Staff/employer directory contracts without connecting to PostgreSQL."""
import inspect
import json
from uuid import UUID
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import RequestFactory, SimpleTestCase

from . import support_directory as directory
from .models import OrganisationContact, StaffUser


class SupportDirectoryTests(SimpleTestCase):
    def test_name_search_keeps_staff_and_employer_names_and_excludes_email_matches(self):
        params = {'search': '  Ada  Lovelace ', 'searchBy': 'name'}
        staff = str(directory.staff_directory_filtered(StaffUser.objects.all(), params).values('id').query)
        employers = str(directory.employer_directory_filtered(OrganisationContact.objects.all(), params).values('id').query)
        for sql in (staff, employers):
            self.assertIn('Ada', sql)
            self.assertIn('Lovelace', sql)
            self.assertNotIn('email', sql.casefold())
            self.assertNotIn('organisations', sql.casefold())

    def test_assignment_projection_respects_grants_and_required_contact_fields(self):
        people = [
            SimpleNamespace(pk=1, uuid=UUID(int=1), status='Active', username='Owner', email='owner@example.invalid', access='super-admin', access_extra=''),
            SimpleNamespace(pk=2, uuid=UUID(int=2), status='Active', username='Coach', email='coach@example.invalid', access='enrolment', access_extra='coach'),
            SimpleNamespace(pk=3, uuid=UUID(int=3), status='Active', username='Tutor', email='tutor@example.invalid', access='tutor', access_extra=''),
            SimpleNamespace(pk=4, uuid=UUID(int=4), status='Active', username='Job title only', email='title@example.invalid', access='curriculum', access_extra=''),
            SimpleNamespace(pk=5, uuid=UUID(int=5), status='Active', username='No email', email='', access='coach', access_extra=''),
        ]
        with patch('learner_api.skills_coach_eligibility.active_staff_ids', return_value={1, 2, 3, 4, 5}):
            choices = directory.staff_assignment_choices(people)
        self.assertEqual(choices, {
            'caseOwners': ['Owner'],
            'coaches': [
                {'id': str(UUID(int=2)), 'name': 'Coach', 'email': 'coach@example.invalid'},
            ],
        })

    def test_staff_filters_and_order_compile_before_slicing(self):
        filtered = directory.staff_directory_filtered(StaffUser.objects.all(), {
            "search": "Test", "name": "Name", "email": "example.test",
            "groups": "Group A~Group B", "statuses": "FullUser~Invited",
            "type": "Caseowner", "caseOwner": "Owner A",
        })
        sql = str(filtered.order_by("username", "id")[8:16].query)
        self.assertIn("LIMIT 8 OFFSET 8", sql)
        self.assertIn("LOWER(", sql)
        self.assertIn("TRIM(", sql)
        self.assertIn("LIKE", sql)

    def test_manager_search_and_group_are_subqueries(self):
        filtered = directory.employer_directory_filtered(OrganisationContact.objects.all(), {
            "search": "College", "groups": "Employer A~Employer B", "name": "Person",
        })
        sql = str(filtered.order_by("contact_name", "id")[:8].query)
        self.assertIn("LIMIT 8", sql)
        self.assertIn("Organisations", sql)
        self.assertIn("LIKE", sql)

    def test_non_learner_filters_exclude_both_sources(self):
        for params in ({"programme": "P"}, {"attendanceMode": "lazy"}, {"summary": "learners"}):
            self.assertTrue(directory.staff_directory_filtered(StaffUser.objects.all(), params).query.is_empty())
            self.assertTrue(directory.employer_directory_filtered(OrganisationContact.objects.all(), params).query.is_empty())

    def test_page_boundary_maps_only_visible_staff_and_managers(self):
        request = RequestFactory().get('/learner_api/directory-support/', {'limit': '3', 'offset': '5'})
        staff = MagicMock()
        staff.count.return_value = 6
        staff.order_by.return_value = staff
        staff.__getitem__.return_value = [object()]
        managers = MagicMock()
        managers.count.return_value = 4
        managers.order_by.return_value = managers
        manager_rows = [MagicMock(organisation_id=10), MagicMock(organisation_id=20)]
        managers.__getitem__.return_value = manager_rows
        with patch.object(directory, 'staff_directory_filtered', return_value=staff), \
             patch.object(directory, 'employer_directory_filtered', return_value=managers), \
             patch.object(directory, 'staff_directory_facets', return_value={'types': ['Admin'], 'caseOwners': ['Owner']}), \
             patch.object(directory.StaffUser.objects, 'all') as all_staff, \
             patch.object(directory.OrganisationContact.objects, 'filter') as contact_filter, \
             patch.object(directory, 'to_staff_row', return_value={'id': '1', 'name': 'Staff'}), \
             patch.object(directory, 'to_employer_row', side_effect=[
                 {'id': '2', 'name': 'Manager 1', 'email': '', 'employerGroupNames': ['A']},
                 {'id': '3', 'name': 'Manager 2', 'email': '', 'employerGroupNames': ['B']},
             ]), \
             patch.object(directory, '_resolve_groups', return_value={10: 'A', 20: 'B'}):
            all_staff.return_value.count.return_value = 9
            contact_filter.return_value.count.return_value = 5
            response = inspect.unwrap(directory.support_directory)(request)
        data = json.loads(response.content)
        self.assertEqual((data['count'], data['totalCount']), (10, 14))
        self.assertEqual([row['source'] for row in data['results']], ['staff', 'employer', 'employer'])
        staff.__getitem__.assert_called_once_with(slice(5, 8))
        managers.__getitem__.assert_called_once_with(slice(0, 2))
        staff.order_by.assert_called_once_with('username', 'id')
        managers.order_by.assert_called_once_with('contact_name', 'id')

    def test_reuses_only_the_counts_for_unfiltered_sources(self):
        for params, staff_matches, expected in (({}, 12000, 14000), ({'statuses': 'FullUser'}, 4000, 4000)):
            with self.subTest(params=params):
                self.assert_directory_counts(params, staff_matches, expected)

    def assert_directory_counts(self, params, staff_matches, expected):
        request = RequestFactory().get('/learner_api/directory-support/', {'limit': '0', **params})
        with patch.object(directory.StaffUser.objects, 'all') as all_staff, \
             patch.object(directory.OrganisationContact.objects, 'filter') as all_managers, \
             patch.object(directory, 'staff_directory_facets', return_value={'types': [], 'caseOwners': []}):
            staff = all_staff.return_value
            managers = all_managers.return_value
            staff.count.return_value = 12000
            staff.alias.return_value.filter.return_value.count.return_value = staff_matches
            managers.count.return_value = 2000
            managers.none.return_value.count.return_value = 0
            response = inspect.unwrap(directory.support_directory)(request)

        data = json.loads(response.content)
        self.assertEqual((data['count'], data['totalCount'], data['staffCount']), (expected, 14000, staff_matches))
        self.assertEqual(data['employerCount'], expected - staff_matches)
        staff.count.assert_called_once_with()
        managers.count.assert_called_once_with()

    def test_bad_limits_fail_before_any_read(self):
        with patch.object(directory, 'staff_directory_filtered') as filtering:
            for params in ({'limit': '-1'}, {'limit': '101'}, {'offset': '-1'}, {'limit': 'abc'}):
                response = inspect.unwrap(directory.support_directory)(RequestFactory().get('/learner_api/directory-support/', params))
                self.assertEqual(response.status_code, 400)
            filtering.assert_not_called()

    def test_results_only_support_search_skips_whole_directory_metadata(self):
        request = RequestFactory().get('/learner_api/directory-support/', {
            'limit': '0', 'search': 'synthetic', 'includeMetadata': 'false',
        })
        with patch.object(directory.StaffUser.objects, 'all') as all_staff, \
             patch.object(directory.OrganisationContact.objects, 'filter') as all_managers, \
             patch.object(directory, 'staff_directory_facets') as facets:
            staff = all_staff.return_value
            managers = all_managers.return_value
            staff.filter.return_value.count.return_value = 7
            managers.filter.return_value.count.return_value = 3
            response = inspect.unwrap(directory.support_directory)(request)

        self.assertEqual(json.loads(response.content), {
            'count': 10, 'staffCount': 7, 'employerCount': 3, 'results': [],
        })
        staff.count.assert_not_called()
        managers.count.assert_not_called()
        facets.assert_not_called()

    def test_learner_cannot_read_staff_or_manager_directory(self):
        request = RequestFactory().get('/learner_api/directory-support/', {'limit': '0'})
        with patch('login.permissions.authenticate_request', return_value=MagicMock(role='learner')), \
             patch.object(directory, 'staff_directory_filtered') as filtering:
            response = directory.support_directory(request)
        self.assertEqual(response.status_code, 403)
        filtering.assert_not_called()

    def test_learner_cannot_read_assignment_choices(self):
        request = RequestFactory().get('/learner_api/staff-assignment-options/')
        with patch('login.permissions.authenticate_request', return_value=MagicMock(role='learner')), \
             patch.object(directory, 'staff_assignment_choices') as choices:
            response = directory.staff_assignment_options(request)
        self.assertEqual(response.status_code, 403)
        choices.assert_not_called()
