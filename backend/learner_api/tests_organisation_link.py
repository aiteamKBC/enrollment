"""Learner assignments use contacts scoped to one organisation."""
from types import SimpleNamespace
from unittest.mock import patch

from django.db import ProgrammingError
from django.test import SimpleTestCase

from enrolment_api.auth import _employs
from learner_api import organisation_contacts as contacts
from learner_api.employer_portal import _attach_learner_otjh_progress
from learner_api.mappers import ValidationError, _contact_id_fields
from learner_api.models import EnrolmentUser, OrganisationContact


class OrganisationLinkTests(SimpleTestCase):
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
