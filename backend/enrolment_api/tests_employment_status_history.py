from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from learner_api.mappers import ValidationError, write_fields, write_organisation_fields
from learner_api.views import _check_learner_reference
from learner_api.ilr_document import derive_learner_details

from .employment_status_history import (
    append_record,
    apply_effective,
    effective_record,
    display_records,
    ilr_records,
    public_history,
    replace_record,
    strip_staff_fields,
    staff_record_for_write,
    validate_staff_record,
)


class EmploymentStatusHistoryTests(SimpleTestCase):
    def test_wizard_responses_do_not_expose_admin_audit(self):
        history = [{"dateStatusApplies": "2026-09-01", "audit": [{"actorId": 7}]}]
        self.assertEqual(public_history(history), [{"dateStatusApplies": "2026-09-01"}])
        self.assertIn("audit", history[0])

    def test_onboarding_answer_is_shown_once_until_it_is_dated(self):
        onboarding = {"employmentStatus": "In paid employment", "employmentStartDate": "2026-08-01"}
        initial = display_records([], onboarding)
        self.assertEqual(len(initial), 1)
        self.assertEqual(initial[0]["source"], "onboarding")
        self.assertEqual(initial[0]["dateStatusApplies"], "")
        dated = {**onboarding, "dateStatusApplies": "2026-09-01", "source": "onboarding"}
        self.assertEqual(len(display_records([dated], onboarding)), 1)

    def test_edit_audits_previous_values_and_rejects_date_collision(self):
        original = {"employmentStatus": "In paid employment", "dateStatusApplies": "2026-09-01"}
        revised = {**original, "employmentStatus": "Not known / not provided"}
        result = replace_record([original], "2026-09-01", revised, {"actorId": 9, "at": "now"})
        self.assertEqual(result[0]["audit"][0]["previousValues"], original)
        self.assertEqual(result[0]["audit"][0]["actorId"], 9)
        self.assertEqual(original["employmentStatus"], "In paid employment")
        later = {"employmentStatus": "In paid employment", "dateStatusApplies": "2026-11-01"}
        self.assertEqual(replace_record([original, later], "2026-09-01", revised, {})[1], later)
        with self.assertRaisesMessage(ValueError, "already exists"):
            replace_record([original, {"dateStatusApplies": "2026-10-01"}], "2026-09-01",
                           {**revised, "dateStatusApplies": "2026-10-01"}, {})

    def test_2026_27_export_monitoring_uses_current_codes_and_excludes_future(self):
        records = ilr_records([
            {"employmentStatus": "In paid employment", "dateStatusApplies": "2026-09-01",
             "workingHoursPerWeek": "32", "selfEmployed": True, "stateBenefits": "Universal Credit"},
            {"employmentStatus": "Not in paid employment, looking for work and available to start work",
             "dateStatusApplies": "2026-10-01", "lengthOfUnemployment": "Learner has been unemployed for 6-11 months",
             "stateBenefits": "Employment and Support Allowance – Work Related Activity Group (ESA WRAG)"},
            {"employmentStatus": "Not known / not provided", "dateStatusApplies": "2027-01-01"},
        ], date(2026, 12, 8))
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["monitoring"], [
            {"type": "EII", "code": "8"}, {"type": "SEI", "code": "1"}, {"type": "BSI", "code": "4"}])
        self.assertEqual(records[1]["monitoring"], [
            {"type": "LOU", "code": "2"}, {"type": "BSI", "code": "5"}])

    def test_apprenticeship_length_of_employment_uses_evidenced_start_date(self):
        history = [{"employmentStatus": "In paid employment", "dateStatusApplies": "2026-09-09",
                    "employmentStartDate": "2026-01-10", "workingHoursPerWeek": "35"}]
        rows = ilr_records(history, date(2026, 12, 8), programme_start=date(2026, 9, 10))
        self.assertIn({"type": "LOE", "code": "3"}, rows[0]["monitoring"])
        history[0]["employmentStartDate"] = ""
        rows = ilr_records(history, date(2026, 12, 8), programme_start=date(2026, 9, 10))
        self.assertNotIn("LOE", [item["type"] for item in rows[0]["monitoring"]])

    def test_effective_status_does_not_replace_learner_onboarding_answers(self):
        existing = {"employmentStatus": "In paid employment", "jobTitle": "Old role", "workingHoursPerWeek": "40"}
        new = {"employmentStatus": "Not known / not provided", "dateStatusApplies": "2026-09-01",
               "jobTitle": "", "workingHoursPerWeek": ""}
        projected = apply_effective(existing, [new], date(2026, 12, 8))
        self.assertEqual(projected["jobTitle"], "Old role")
        self.assertEqual(projected["workingHoursPerWeek"], "40")

    @patch("learner_api.ilr_document._extended_ilr")
    @patch("learner_api.ilr_document._wizard_plr")
    @patch("learner_api.ilr_document._wizard_ilr_details")
    @patch("learner_api.ilr_document._rpl_detail")
    @patch("learner_api.ilr_document._wizard_personal")
    def test_live_document_uses_effective_snapshot_without_changing_signed_documents(
            self, personal, rpl, wizard_details, plr, extended):
        personal.return_value = None
        rpl.return_value = None
        plr.return_value = None
        wizard_details.return_value = SimpleNamespace(
            employment_status="In paid employment", employment_start_date=date(2025, 1, 1),
            job_title="Old job", self_employed=False, full_time_education=False,
            working_hours_per_week=40, length_of_unemployment="", state_benefits="None",
            benefit_claim_basis="", at_address_since_birth=False, years_at_address=2)
        extended.return_value = SimpleNamespace(wizard_draft={
            "ilrEmploymentStatusHistory": [{
                "employmentStatus": "Not in paid employment, looking for work and available to start work",
                "dateStatusApplies": "2026-09-01", "employmentStartDate": "", "jobTitle": "",
                "selfEmployed": None, "workingHoursPerWeek": "", "fullTimeEducation": False,
                "lengthOfUnemployment": "Learner has been unemployed for less than 6 months",
                "volunteers": False, "stateBenefits": "None",
            }]})
        learner = SimpleNamespace(pk=1, username="Test Learner", date_of_birth="", address_line_1="",
            address="", address_line_2="", address_line_3="", address_line_4="",
            phone_number="", email="test@example.test", current_postcode="",
            national_insurance_number="", legal_sex="")
        details = derive_learner_details(learner)
        self.assertEqual(details["employmentStatusCode"], "11")
        self.assertEqual(details["jobTitle"], "")
        self.assertEqual(details["employmentStartDate"], "")
        self.assertEqual(details["employmentStatusRecords"][0]["monitoring"], [{"type": "LOU", "code": "1"}])

    def test_learner_cannot_round_trip_staff_owned_values(self):
        self.assertEqual(
            strip_staff_fields({
                "employmentStatus": "In paid employment",
                "dateStatusApplies": "2026-08-01",
                "agreementIdentifier": "ABC123",
            }),
            {"employmentStatus": "In paid employment"},
        )

    def test_effective_date_selects_latest_non_future_record(self):
        history = [
            {"dateStatusApplies": "2026-01-01", "agreementIdentifier": "OLD"},
            {"dateStatusApplies": "2026-09-01", "agreementIdentifier": "NOW"},
            {"dateStatusApplies": "2027-01-01", "agreementIdentifier": "FUTURE"},
        ]
        self.assertEqual(effective_record(history, date(2026, 11, 22))["agreementIdentifier"], "NOW")
        self.assertEqual(apply_effective({}, history, date(2025, 12, 31)), {})

    def test_history_is_idempotent_and_same_date_cannot_be_rewritten(self):
        record = {"dateStatusApplies": "2026-09-01", "agreementIdentifier": "ABC"}
        self.assertEqual(append_record([record], dict(record)), [record])
        with self.assertRaisesMessage(ValueError, "preserve history"):
            append_record([record], {**record, "agreementIdentifier": "XYZ"})

    @patch("enrolment_api.employment_status_history.validate_staff_record")
    def test_unchanged_record_does_not_re_resolve_current_employer(self, validate):
        record = {
            "employmentStatus": "In paid employment",
            "dateStatusApplies": "2026-09-01",
            "agreementIdentifier": "ABC",
            "organisationId": 7,
            "employerIdentifier": "123456789",
        }
        self.assertIs(staff_record_for_write(record, SimpleNamespace(), [record]), record)
        validate.assert_not_called()

    @patch("enrolment_api.employment_status_history.organisation_for")
    def test_staff_record_snapshots_valid_organisation_identifier(self, organisation_for):
        organisation_for.return_value = SimpleNamespace(pk=7, edrs_ern_number="123456789", apprenticeship_agreement_id="ORG123")
        record = validate_staff_record({
            "employmentStatus": "In paid employment",
            "dateStatusApplies": "2026-09-01",
            "agreementIdentifier": "AB12",
        }, SimpleNamespace())
        self.assertEqual(record["organisationId"], 7)
        self.assertEqual(record["employerIdentifier"], "123456789")

    @patch("enrolment_api.employment_status_history.organisation_for")
    def test_employed_record_can_use_organisation_agreement_default(self, organisation_for):
        organisation_for.return_value = SimpleNamespace(
            pk=7, edrs_ern_number="123456789", apprenticeship_agreement_id="ORG123"
        )
        record = validate_staff_record({
            "employmentStatus": "In paid employment",
            "dateStatusApplies": "2026-09-01",
            "agreementIdentifier": "",
        }, SimpleNamespace())
        self.assertEqual(record["agreementIdentifier"], "ORG123")

    @patch("enrolment_api.employment_status_history.organisation_for")
    def test_paid_draft_can_save_without_an_agreement_identifier(self, organisation_for):
        organisation_for.return_value = SimpleNamespace(
            pk=7, edrs_ern_number="123456789", apprenticeship_agreement_id="")
        record = validate_staff_record({
            "employmentStatus": "In paid employment", "dateStatusApplies": "2026-09-01",
            "agreementIdentifier": "",
        }, SimpleNamespace())
        self.assertEqual(record["agreementIdentifier"], "")
        self.assertEqual(record["employerIdentifier"], "123456789")

    @patch("enrolment_api.employment_status_history.organisation_for")
    def test_invalid_values_are_rejected(self, organisation_for):
        organisation_for.return_value = SimpleNamespace(pk=7, edrs_ern_number="invalid", apprenticeship_agreement_id="AB12")
        with self.assertRaisesMessage(ValueError, "exactly 9 digits"):
            validate_staff_record({"dateStatusApplies": "2026-09-01", "agreementIdentifier": "AB12"}, SimpleNamespace())
        organisation_for.return_value = None
        with self.assertRaisesMessage(ValueError, "1-7 alphanumeric"):
            validate_staff_record({"dateStatusApplies": "2026-09-01", "agreementIdentifier": "TOO-LONG"}, SimpleNamespace())


class IlrIdentifierValidationTests(SimpleTestCase):
    def test_learner_reference_rules(self):
        self.assertEqual(write_fields({"learnerReferenceNumber": "ABC 123"})["reference_number"], "ABC 123")
        self.assertNotIn("reference_number", write_fields({}))
        for invalid in ("", "ABC-123", "1234567890123"):
            if invalid == "":
                self.assertEqual(write_fields({"learnerReferenceNumber": invalid})["reference_number"], "")
            else:
                with self.assertRaises(ValidationError):
                    write_fields({"learnerReferenceNumber": invalid})

    def test_learner_reference_is_backend_assigned_and_stable_on_update(self):
        with self.assertRaisesMessage(ValidationError, "assigned automatically"):
            _check_learner_reference({"reference_number": "ABC123"})
        existing = SimpleNamespace(pk=42, reference_number='ABC123')
        _check_learner_reference({"reference_number": "ABC123"}, existing)
        with self.assertRaisesMessage(ValidationError, "permanent"):
            _check_learner_reference({"reference_number": "XYZ123"}, existing)

    def test_organisation_official_identifier_rules(self):
        self.assertEqual(write_organisation_fields({"edrsErnNumber": "999999999"})["edrs_ern_number"], "999999999")
        self.assertEqual(write_organisation_fields({"apprenticeshipAgreementId": "A12B"})["apprenticeship_agreement_id"], "A12B")
        with self.assertRaises(ValidationError):
            write_organisation_fields({"edrsErnNumber": "123"})
        with self.assertRaises(ValidationError):
            write_organisation_fields({"apprenticeshipAgreementId": "ABC-1"})

    def test_organisation_identifier_default_applies_only_on_creation(self):
        for values in ({}, {"edrsErnNumber": None}, {"edrsErnNumber": "  "}):
            with self.subTest(values=values):
                fields = write_organisation_fields({"name": "Employer", **values}, require_create=True)
                self.assertEqual(fields["edrs_ern_number"], "999999999")
        self.assertEqual(write_organisation_fields(
            {"name": "Employer", "edrsErnNumber": "012345678"}, require_create=True
        )["edrs_ern_number"], "012345678")
        self.assertNotIn("edrs_ern_number", write_organisation_fields({"name": "Employer"}))
        self.assertEqual(write_organisation_fields({"edrsErnNumber": ""})["edrs_ern_number"], "")
