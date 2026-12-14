"""Learner assignments use contacts scoped to one organisation."""
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.db import ProgrammingError
from django.test import RequestFactory, SimpleTestCase

from enrolment_api.auth import _employs
from learner_api import employers
from learner_api import organisation_contacts as contacts
from learner_api.employer_portal import _attach_learner_otjh_progress
from learner_api.mappers import ValidationError, _contact_id_fields
from learner_api.models import EnrolmentUser, OrganisationContact


class OrganisationLinkTests(SimpleTestCase):
    def test_organisation_picker_returns_selection_fields_only(self):
        request = RequestFactory().get("/learner_api/organisations/", {"view": "picker", "page": 1})
        with (
            patch("login.permissions.authenticate_request", return_value=SimpleNamespace(role="staff")),
            patch.object(employers, "_filtered_organisations") as organisations,
            patch.object(employers, "primary_contacts") as primary_contacts,
        ):
            query = organisations.return_value
            query.count.return_value = 1
            page = query.__getitem__.return_value
            page.values_list.return_value = [(12, "Example Provider", "Training Provider", "Confirmed", True, "12345678")]
            response = employers.organisations(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content), {
            "count": 1, "page": 1, "pageSize": employers.PAGE_SIZE,
            "results": [{"id": "12", "name": "Example Provider", "type": "Training Provider",
                         "status": "Confirmed", "isDefault": True, "ukprn": "12345678"}],
        })
        page.values_list.assert_called_once_with("pk", "name", "organisation_type", "status", "is_default", "ukprn")
        primary_contacts.assert_not_called()

    def test_contact_picker_returns_names_and_ids_for_the_requested_organisation(self):
        request = RequestFactory().get("/learner_api/organisations/12/contacts/", {"view": "picker"})
        with (
            patch("login.permissions.authenticate_request", return_value=SimpleNamespace(role="staff")),
            patch.object(employers, "_organisation_contacts") as organisation_contacts,
        ):
            ordered = organisation_contacts.return_value.order_by.return_value
            ordered.values_list.return_value = [(7, "Example Manager")]
            response = employers.organisation_contacts(request, pk=12)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content), {
            "results": [{"id": "7", "name": "Example Manager", "organisationId": "12"}],
        })
        organisation_contacts.assert_called_once_with(12)
        ordered.values_list.assert_called_once_with("pk", "contact_name")

    def test_both_roles_reject_a_contact_from_another_organisation(self):
        for field in contacts.ASSIGNMENTS:
            with self.subTest(field=field), patch.object(contacts, "lock_organisation",
                 return_value=SimpleNamespace(name="Company")), patch.object(OrganisationContact.objects, "using") as using:
                using.return_value.filter.return_value.first.return_value = None
                with self.assertRaisesRegex(ValidationError, "selected contact must belong"):
                    contacts.validate_assignments({"organisation_id": 3, field: 8})
                using.return_value.filter.assert_called_once_with(pk=8, organisation_id=3)

    def test_one_contact_can_fill_both_roles(self):
        fields = {"organisation_id": 3, "representative_contact_id": 8, "line_manager_contact_id": 8}
        person = OrganisationContact(contact_name="A Manager", contact_type=contacts.REPRESENTATIVE)
        with patch.object(contacts, "lock_organisation", return_value=SimpleNamespace(name="Company")), \
             patch.object(OrganisationContact.objects, "using") as using, patch.object(person, "save") as save:
            using.return_value.filter.return_value.first.return_value = person
            contacts.validate_assignments(fields)
        self.assertEqual(fields["organization"], "Company")
        self.assertEqual(fields["employer"], "Company")
        self.assertEqual(fields["line_manager"], "A Manager")
        self.assertEqual(person.contact_type, OrganisationContact.BOTH)
        save.assert_called_once()

    def test_changing_organisation_clears_stale_contact_assignments(self):
        fields = {"organisation_id": 4}
        prior = SimpleNamespace(organisation_id=3, representative_contact_id=7, line_manager_contact_id=8)
        with patch.object(contacts, "lock_organisation", return_value=SimpleNamespace(name="New Company")):
            contacts.validate_assignments(fields, prior)
        self.assertIsNone(fields["representative_contact_id"])
        self.assertIsNone(fields["line_manager_contact_id"])

    def test_only_the_manager_assignment_grants_access(self):
        with patch.object(EnrolmentUser.all_learners, "filter") as learners:
            manager = learners.return_value.values_list.return_value.first
            manager.return_value = 8
            self.assertTrue(_employs(SimpleNamespace(subject_id=8), 12))
            self.assertFalse(_employs(SimpleNamespace(subject_id=7), 12))
            learners.return_value.values_list.assert_called_with("line_manager_contact_id", flat=True)
            manager.return_value = None
            self.assertFalse(_employs(SimpleNamespace(subject_id=8), 12))

    def test_read_both_contact_ids_from_form_payload(self):
        self.assertEqual(_contact_id_fields({"representativeContactId": "7", "lineManagerContactId": 8}),
                         {"representative_contact_id": 7, "line_manager_contact_id": 8})

    def test_missing_optional_metrics_do_not_hide_assigned_learners(self):
        from psycopg.errors import UndefinedTable
        error = ProgrammingError("Missing metrics relation")
        error.__cause__ = UndefinedTable("Missing metrics relation")
        cards = [{"id": "1"}]
        with patch("learner_api.employer_portal.transaction.atomic"), \
             patch("learner_api.canonical_learning.metrics_bulk", side_effect=error):
            _attach_learner_otjh_progress(cards, [SimpleNamespace(pk=1)])
        self.assertEqual(cards, [{"id": "1", "otjhProgress": None}])
