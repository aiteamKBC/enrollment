import json
import os
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import RequestFactory, SimpleTestCase

from .employment_status_records import _validate_monitoring, employment_status_records


class EmploymentStatusEndpointTests(SimpleTestCase):
    def test_paid_and_unemployed_records_require_their_monitoring_answers(self):
        paid = {"employmentStatus": "In paid employment", "fullTimeEducation": False,
                "stateBenefits": "None", "employmentStartDate": "2026-08-01",
                "jobTitle": "Coordinator", "selfEmployed": False, "workingHoursPerWeek": "37.5"}
        _validate_monitoring(paid)
        with self.assertRaisesMessage(ValueError, "working hours"):
            _validate_monitoring({**paid, "workingHoursPerWeek": ""})
        looking = {"employmentStatus": "Not in paid employment, looking for work and available to start work",
                   "fullTimeEducation": False, "stateBenefits": "None", "volunteers": False,
                   "lengthOfUnemployment": "Learner has been unemployed for 6-11 months"}
        _validate_monitoring(looking)
        with self.assertRaisesMessage(ValueError, "length of unemployment"):
            _validate_monitoring({**looking, "lengthOfUnemployment": ""})

    def setUp(self):
        self.factory = RequestFactory()
        self.learner = SimpleNamespace(pk=17, username="Test Learner")
        self.model = MagicMock()
        self.model.objects.filter.return_value.first.return_value = self.learner
        self.model.objects.select_for_update.return_value.get.return_value = self.learner
        self.admin = SimpleNamespace(role="admin", subject_type="staff", is_active=True,
                                     subject_id=7, email="admin@example.test")

    def call(self, method="get", payload=None, account=None):
        request = getattr(self.factory, method)("/enrolment_api/employment-status/apprenticeship/17/",
            data=json.dumps(payload) if payload is not None else None,
            content_type="application/json")
        request.login_account = account or self.admin
        request._dont_enforce_csrf_checks = True
        return employment_status_records(request, "apprenticeship", 17)

    @patch.dict(os.environ, {"ENROLMENT_API_REQUIRE_AUTH": "0"})
    @patch("enrolment_api.employment_status_records.KINDS")
    def test_staff_without_admin_role_cannot_read_or_write(self, kinds):
        kinds.get.return_value = self.model
        staff = SimpleNamespace(role="staff", subject_type="staff", is_active=True)
        self.assertEqual(self.call(account=staff).status_code, 403)
        self.assertEqual(self.call("post", {"record": {}}, staff).status_code, 403)

    @patch.dict(os.environ, {"ENROLMENT_API_REQUIRE_AUTH": "0"})
    @patch("enrolment_api.employment_status_records.read_ilr_details")
    @patch("enrolment_api.employment_status_records.ExtendedIlr")
    @patch("enrolment_api.employment_status_records.KINDS")
    def test_get_shows_single_initial_onboarding_answer(self, kinds, extended, read_details):
        kinds.get.return_value = self.model
        read_details.return_value = {"employmentStatus": "In paid employment"}
        extended.objects.filter.return_value.first.return_value = None
        response = self.call()
        records = json.loads(response.content)["records"]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["statusCode"], "10")
        self.assertEqual(records[0]["source"], "onboarding")

    @patch.dict(os.environ, {"ENROLMENT_API_REQUIRE_AUTH": "0"})
    @patch("enrolment_api.employment_status_records.transaction.atomic", return_value=nullcontext())
    @patch("enrolment_api.employment_status_records.read_ilr_details", return_value={"employmentStatus": "Not known / not provided"})
    @patch("enrolment_api.employment_status_records.ExtendedIlr")
    @patch("enrolment_api.employment_status_records.KINDS")
    def test_initial_edit_is_audited_then_same_date_add_is_rejected(self, kinds, extended, _details, _atomic):
        kinds.get.return_value = self.model
        row = SimpleNamespace(wizard_draft={}, save=MagicMock())
        extended.objects.select_for_update.return_value.filter.return_value.first.return_value = row
        first = self.call("patch", {"previousDate": "", "record": {
            "employmentStatus": "Not known / not provided", "dateStatusApplies": "2026-09-01"}})
        self.assertEqual(first.status_code, 200)
        history = row.wizard_draft["ilrEmploymentStatusHistory"]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["audit"][0]["actorId"], 7)
        self.assertEqual(history[0]["audit"][0]["previousValues"]["employmentStatus"], "Not known / not provided")
        duplicate = self.call("post", {"record": {
            "employmentStatus": "Not known / not provided", "dateStatusApplies": "2026-09-01"}})
        self.assertEqual(duplicate.status_code, 400)
        self.assertEqual(len(row.wizard_draft["ilrEmploymentStatusHistory"]), 1)
        row.save.assert_called_once()

    @patch.dict(os.environ, {"ENROLMENT_API_REQUIRE_AUTH": "0"})
    @patch("enrolment_api.employment_status_records.transaction.atomic", return_value=nullcontext())
    @patch("enrolment_api.employment_status_history.organisation_for")
    @patch("enrolment_api.employment_status_records.read_ilr_details")
    @patch("enrolment_api.employment_status_records.ExtendedIlr")
    @patch("enrolment_api.employment_status_records.KINDS")
    def test_later_status_materialises_dated_onboarding_once_without_agreement(
            self, kinds, extended, details, organisation_for, _atomic):
        kinds.get.return_value = self.model
        details.return_value = {"employmentStatus": "In paid employment",
            "employmentStartDate": "2026-01-01", "jobTitle": "Coordinator",
            "selfEmployed": False, "fullTimeEducation": False,
            "workingHoursPerWeek": "37.5", "stateBenefits": "None"}
        organisation_for.return_value = SimpleNamespace(
            pk=7, edrs_ern_number="123456789", apprenticeship_agreement_id="")
        row = SimpleNamespace(wizard_draft={
            "ilrEmploymentStartFirstSavedAt": "2026-09-01T12:00:00+00:00"}, save=MagicMock())
        extended.objects.select_for_update.return_value.filter.return_value.first.return_value = row
        later = {"employmentStatus": "Not known / not provided", "dateStatusApplies": "2026-10-01"}
        response = self.call("post", {"record": later})
        self.assertEqual(response.status_code, 200, response.content)
        history = row.wizard_draft["ilrEmploymentStatusHistory"]
        self.assertEqual([item["dateStatusApplies"] for item in history], ["2026-09-01", "2026-10-01"])
        self.assertEqual(history[0]["agreementIdentifier"], "")
        self.assertEqual(history[0]["source"], "onboarding")
        duplicate = self.call("post", {"record": later})
        self.assertEqual(duplicate.status_code, 400)
        self.assertEqual(len(row.wizard_draft["ilrEmploymentStatusHistory"]), 2)
        row.save.assert_called_once()

    @patch.dict(os.environ, {"ENROLMENT_API_REQUIRE_AUTH": "0"})
    @patch("enrolment_api.employment_status_records.transaction.atomic", return_value=nullcontext())
    @patch("enrolment_api.employment_status_history.organisation_for")
    @patch("enrolment_api.employment_status_records.read_ilr_details", return_value={})
    @patch("enrolment_api.employment_status_records.ExtendedIlr")
    @patch("enrolment_api.employment_status_records.KINDS")
    def test_provided_agreement_id_survives_draft_save(self, kinds, extended, _details,
                                                       organisation_for, _atomic):
        kinds.get.return_value = self.model
        organisation_for.return_value = SimpleNamespace(
            pk=7, edrs_ern_number="123456789", apprenticeship_agreement_id="")
        row = SimpleNamespace(wizard_draft={}, save=MagicMock())
        extended.objects.select_for_update.return_value.filter.return_value.first.return_value = row
        record = {"employmentStatus": "In paid employment", "dateStatusApplies": "2026-09-01",
                  "employmentStartDate": "2026-01-01", "jobTitle": "Coordinator",
                  "selfEmployed": False, "fullTimeEducation": False,
                  "workingHoursPerWeek": "37.5", "stateBenefits": "None",
                  "agreementIdentifier": "ABC123"}
        response = self.call("post", {"record": record})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(row.wizard_draft["ilrEmploymentStatusHistory"][0]["agreementIdentifier"], "ABC123")
        self.assertEqual(json.loads(response.content)["records"][0]["agreementIdentifier"], "ABC123")
