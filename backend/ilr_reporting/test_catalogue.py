"""Synthetic, database-free tests for the Phase 2A ILR foundation."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from .build_catalogue import verify_sources
from .catalogue import code_status, options, release
from .lars import aim_status, search_standards, standard_status
from .rules import validate_aim


YEAR = "2026-27"
START = "2026-09-01"


def programme() -> dict:
    # All values are synthetic; the standard and learning aim references are
    # published LARS codes, not identifiers or values from a learner export.
    return {
        "collection_year": YEAR, "aim_type": "1", "funding_model": "36",
        "programme_type": "25", "standard_code": "1", "learn_aim_ref": "ZPROG001",
        "start_date": START, "planned_end_date": "2027-09-01",
        "completion_status": "1",
        "financial_records": [
            {"type": "TNP", "code": "1", "date": START, "amount": 10000},
            {"type": "TNP", "code": "2", "date": START, "amount": 1500},
        ],
        "hours_records": [{"type": "HRS", "code": "1", "amount": 250}],
        "fam_records": [{"type": "ACT", "code": "1", "date_from": START},
                        {"type": "SOF", "code": "105"}],
    }


def issue_codes(result: dict) -> set[str]:
    return {issue["code"] for issue in result["issues"] if issue["severity"] == "error"}


class ReferenceCatalogueTests(unittest.TestCase):
    def test_pinned_sources_and_release(self):
        checksums = verify_sources()
        self.assertIn("remaining-fam-pages-snapshot.zip", checksums)
        self.assertEqual(release(YEAR)["validation_release"], "v6")
        with self.assertRaises(ValueError):
            release("2025-26")

    def test_official_and_historical_funding_codes(self):
        codes = {row["code"] for row in options("funding_model", year=YEAR, start_date=START)}
        self.assertIn("39", codes)
        self.assertNotIn("35", codes)
        self.assertNotIn("70", codes)
        historical = code_status("funding_model", "35", year=YEAR, start_date=START)
        self.assertFalse(historical["selectable"])
        self.assertEqual(historical["valid_to"], "2024-07-31")
        unknown = code_status("funding_model", "70", year=YEAR, start_date=START)
        self.assertFalse(unknown["selectable"])

    def test_financial_and_hours_dependencies(self):
        common = {"year": YEAR, "start_date": START}
        self.assertEqual({x["code"] for x in options("financial_type", **common)}, {"TNP", "PMR", "RIP"})
        self.assertEqual({x["code"] for x in options("financial_code", financial_type="TNP", **common)}, {"1", "2", "3", "4"})
        self.assertEqual({x["code"] for x in options("financial_code", financial_type="PMR", **common)}, {"1", "2", "3"})
        self.assertEqual({x["code"] for x in options("financial_code", financial_type="RIP", **common)}, {"1"})
        self.assertFalse(code_status("financial_type", "ADP", **common)["selectable"])
        self.assertFalse(code_status("financial_code", "5", financial_type="TNP", **common)["selectable"])
        self.assertEqual({x["code"] for x in options("hours_code", hours_type="HRS", funding_model="36", **common)}, {"1", "3", "4"})

    def test_provider_delivery_occurrences_match_official_letters(self):
        self.assertEqual({row['code'] for row in options('provider_monitoring_occurrence',
                                                         year=YEAR, start_date=START)}, {'A', 'B', 'C', 'D'})
        self.assertFalse(code_status('provider_monitoring_occurrence', '1', year=YEAR,
                                     start_date=START)['selectable'])

    def test_learner_child_options_hide_unsupported_codes(self):
        common = {'year': YEAR, 'start_date': START, 'funding_model': '36',
                  'programme_type': '25', 'aim_type': '3', 'learner_child_record': True}
        self.assertNotIn('ACT', {row['code'] for row in options('fam_type', **common)})
        self.assertNotIn('DAM', {row['code'] for row in options('fam_type', **common)})
        self.assertIn('ACT', {row['code'] for row in options('fam_type', english_maths_component=True, **common)})
        self.assertIn('3', {row['code'] for row in options('hours_code', hours_type='HRS',
                                                          aim_type='1', completion_status='1',
                                                          **{key: value for key, value in common.items() if key != 'aim_type'})})

    def test_family_dates_and_legacy_display(self):
        self.assertTrue(code_status("fam_code", "1", fam_type="ACT", year=YEAR, start_date=START)["selectable"])
        self.assertFalse(code_status("fam_code", "117", fam_type="SOF", year=YEAR, start_date=START)["selectable"])
        self.assertFalse(code_status("fam_code", "1", fam_type="ACT", year=YEAR, funding_model="38")["selectable"])
        self.assertFalse(code_status("fam_code", "107", fam_type="SOF", year=YEAR, funding_model="36")["selectable"])
        self.assertEqual({x["code"] for x in options("fam_code", fam_type="SOF", year=YEAR, funding_model="36")}, {"105"})
        self.assertEqual({x["code"] for x in options("fam_code", fam_type="LDM", year=YEAR, funding_model="36", start_date=START, template_default=True)}, {"356"})
        self.assertEqual({x["code"] for x in options("fam_code", fam_type="ACT", year=YEAR, funding_model="36", start_date=START, template_default=True)}, {"1"})

    def test_lifecycle_and_aim_context_options(self):
        self.assertEqual(options("outcome", year=YEAR, completion_status="1"), [])
        self.assertFalse(code_status("outcome", "8", year=YEAR, completion_status="6")["selectable"])
        self.assertFalse(code_status("withdrawal_reason", "44", year=YEAR, completion_status="2")["selectable"])
        self.assertFalse(code_status("financial_type", "TNP", year=YEAR, funding_model="36", aim_type="3")["selectable"])
        self.assertFalse(code_status("programme_type", "25", year=YEAR, aim_type="4")["selectable"])

    def test_pinned_aim_and_end_reason_options_follow_official_conditions(self):
        common = {"year": YEAR, "start_date": START, "funding_model": "36",
                  "programme_type": "25", "aim_type": "1", "learn_aim_ref": "ZPROG001"}
        self.assertEqual({row["code"] for row in options("aim_type", **common)}, {"1", "3"})
        self.assertEqual(options("outcome", completion_status="1", **common), [])
        self.assertEqual({row["code"] for row in options("outcome", completion_status="2", **common)}, {"1", "3", "8"})
        for status in ("3", "6"):
            self.assertEqual({row["code"] for row in options("outcome", completion_status=status, **common)}, {"3"})
        self.assertEqual(options("outcome_grade", outcome="__not_returned__", **common), [])
        self.assertEqual(options("outcome_grade", outcome="8", **common), [])
        failure_grades = {"FL", "U", "N", "X", "Y"}
        self.assertEqual({row["code"] for row in options("outcome_grade", outcome="3", **common)}, failure_grades)
        self.assertFalse(failure_grades & {row["code"] for row in options("outcome_grade", outcome="1", **common)})
        withdrawn = {row["code"] for row in options("withdrawal_reason", completion_status="3", **common)}
        self.assertIn("44", withdrawn)
        self.assertNotIn("48", withdrawn)
        self.assertEqual(options("withdrawal_reason", completion_status="6", **common), [])

    def test_official_grade_and_industry_withdrawal_rules(self):
        record = programme()
        record.update(completion_status="2", outcome="8", outcome_grade="FL", actual_end_date=START)
        self.assertIn("OutGrade_04", issue_codes(validate_aim(record, stage="submission")))
        record.update(outcome="1", outcome_grade="FL")
        self.assertIn("OutGrade_05", issue_codes(validate_aim(record, stage="submission")))
        record.update(completion_status="3", outcome="3", outcome_grade="A", withdrawal_reason="48")
        codes = issue_codes(validate_aim(record, stage="submission"))
        self.assertIn("OutGrade_06", codes)
        self.assertIn("WithdrawReason_06", codes)


class LarsTests(unittest.TestCase):
    def test_single_digit_standard_code_resolves_to_pinned_title(self):
        self.assertEqual(search_standards("1", start_date=START), [
            {"code": "1", "label": "Network Engineer", "source": "LARS v12"},
        ])
        self.assertEqual(search_standards("101", start_date=START)[0],
                         {"code": "101", "label": "Retailer", "source": "LARS v12"})

    def test_published_programme_and_standard_component(self):
        self.assertTrue(standard_status("1", start_date=START)["valid"])
        self.assertTrue(aim_status("ZPROG001", funding_model="36", start_date=START)["valid"])
        self.assertTrue(aim_status("Z0001946", funding_model="36", start_date=START, standard_code="1")["valid"])
        self.assertFalse(aim_status("Z0001946", funding_model="36", start_date=START)["valid"])
        self.assertFalse(aim_status("NOTANOFFICIALAIM", funding_model="36", start_date=START)["valid"])

    def test_standard_programmes_require_any_even_with_apprenticeship_validity(self):
        periods = {"ZPROG001": [("2001-01-01", "", "")]}
        with patch("ilr_reporting.lars.validity", side_effect=lambda category:
                   periods if category == "APPRENTICESHIPS" else {}):
            self.assertFalse(aim_status("ZPROG001", funding_model="36", start_date=START,
                                        programme_type="25")["valid"])
            self.assertTrue(aim_status("ZPROG001", funding_model="36", start_date=START,
                                       programme_type="24")["valid"])

    def test_unlinked_generic_aim_still_requires_valid_context_and_dates(self):
        def check(**changes):
            args = dict(funding_model="36", programme_type="25", start_date=START, standard_code="651")
            return aim_status("Z0002040", **{**args, **changes})["valid"]
        self.assertTrue(check())
        self.assertFalse(check(standard_code="99999999"))
        self.assertFalse(check(programme_type="24"))
        self.assertFalse(check(funding_model="35"))
        self.assertFalse(check(start_date="2012-10-01"))
        with patch("ilr_reporting.lars.validity", return_value={"Z0002040": [
                ("2026-08-01", "2026-08-31", "2026-12-31")]}):
            self.assertFalse(check())
            self.assertFalse(check(previously_reported=True))
            self.assertTrue(check(restart=True))
            self.assertFalse(check(restart=True, actual_end_date="2027-01-01"))
            self.assertFalse(check(restart=True, start_date="2027-01-01"))
            self.assertTrue(check(start_date="2026-08-31", actual_end_date="2026-12-31"))

    def test_standard_link_does_not_override_expired_any_validity(self):
        with patch("ilr_reporting.lars.validity", side_effect=lambda category: {
            "Z0001946": [("2013-08-01", "2025-01-01", "2025-07-31")]
        } if category == "ANY" else {}):
            result = aim_status("Z0001946", funding_model="36", start_date=START, standard_code="1")
        self.assertFalse(result["valid"])


class RuleTests(unittest.TestCase):
    def test_only_a_recorded_restart_exempts_the_last_new_start_date(self):
        record = programme()
        with patch("ilr_reporting.lars.validity", return_value={"ZPROG001": [
                ("2020-08-01", "2026-08-31", "2027-09-30")]}):
            record["previously_reported"] = True
            self.assertIn("lars_applicability", issue_codes(validate_aim(record, stage="submission")))
            record["fam_records"].append({"type": "RES", "code": "1"})
            self.assertNotIn("lars_applicability", issue_codes(validate_aim(record, stage="submission")))
            record["actual_end_date"] = "2027-10-01"
            self.assertIn("lars_applicability", issue_codes(validate_aim(record, stage="submission")))

    def test_valid_continuing_programme(self):
        result = validate_aim(programme(), stage="submission")
        self.assertTrue(result["phase_2a_preflight_passed"], result["issues"])
        self.assertFalse(result["submission_ready"])
        self.assertEqual(result["requiredness"]["fam_records.ACT"], "required")

    def test_draft_missing_values_are_warnings(self):
        result = validate_aim({"collection_year": YEAR}, stage="draft")
        self.assertFalse(result["submission_ready"])
        self.assertTrue(result["issues"])
        self.assertTrue(all(x["severity"] == "warning" for x in result["issues"]))

    def test_invalid_financial_type_code_and_amount(self):
        record = programme()
        record["financial_records"] += [
            {"type": "ADP", "code": "1", "date": START, "amount": 5},
            {"type": "TNP", "code": "5", "date": START, "amount": "NaN"},
        ]
        codes = issue_codes(validate_aim(record, stage="submission"))
        self.assertIn("invalid_code", codes)
        self.assertIn("AFinType_02", codes)
        self.assertIn("invalid_amount", codes)

    def test_hours_cardinality_duplicates_and_minimum(self):
        record = programme()
        record["hours_records"] = [
            {"type": "HRS", "code": "1", "amount": 100},
            {"type": "HRS", "code": "1", "amount": 200},
            {"type": "HRS", "code": "2", "amount": 300},
            {"type": "HRS", "code": "4", "amount": 40},
        ]
        codes = issue_codes(validate_aim(record, stage="submission"))
        self.assertTrue({"max_occurs", "HRSType_18", "HRSAmount_03", "invalid_code"} <= codes)

    def test_act_first_date_and_transition(self):
        record = programme()
        record["fam_records"] = [{"type": "ACT", "code": "2", "date_from": "2026-09-02"}]
        codes = issue_codes(validate_aim(record, stage="submission"))
        self.assertTrue({"initial_date", "new_start_code"} <= codes)
        record["fam_records"] = [
            {"type": "ACT", "code": "1", "date_from": START},
            {"type": "ACT", "code": "1", "date_from": "2027-01-01"},
        ]
        self.assertIn("act_transition", issue_codes(validate_aim(record, stage="submission")))

    def test_string_historical_flag_cannot_bypass_new_start_rule(self):
        record = programme()
        record["previously_reported"] = "false"
        record["fam_records"][0]["code"] = "2"
        self.assertIn("new_start_code", issue_codes(validate_aim(record, stage="submission")))

    def test_completion_and_pending_outcome(self):
        record = programme()
        record.update(completion_status="2", outcome="8", actual_end_date="2027-08-01")
        record["hours_records"].append({"type": "HRS", "code": "3", "amount": 220})
        record["fam_records"][0]["date_to"] = "2027-08-01"
        self.assertTrue(validate_aim(record, stage="submission")["phase_2a_preflight_passed"])
        record["completion_status"] = "6"
        codes = issue_codes(validate_aim(record, stage="submission"))
        self.assertIn("CompStatus_06", codes)
        self.assertNotIn("Outcome_09", codes)  # Excluded for FM36 standard programme aims.

    def test_withdrawal_and_restarts(self):
        record = programme()
        record.update(completion_status="3", outcome="3", actual_end_date="2027-02-01")
        record["fam_records"][0]["date_to"] = "2027-02-01"
        record["hours_records"].append({"type": "HRS", "code": "3", "amount": 90})
        self.assertIn("required", issue_codes(validate_aim(record, stage="submission")))
        record["withdrawal_reason"] = "44"
        self.assertTrue(validate_aim(record, stage="submission")["phase_2a_preflight_passed"])
        record["fam_records"].append({"type": "RES", "code": "1"})
        self.assertTrue(validate_aim(record, stage="submission")["phase_2a_preflight_passed"])

    def test_funded_apprenticeship_requires_adult_sof_on_each_aim(self):
        record = programme()
        record["fam_records"].pop()
        self.assertIn("LearnDelFAMType_01", issue_codes(validate_aim(record, stage="submission")))
        record["fam_records"].append({"type": "SOF", "code": "107"})
        self.assertIn("LearnDelFAMType_09", issue_codes(validate_aim(record, stage="submission")))

    def test_child_records_are_structured(self):
        record = programme()
        record["financial_records"].append(None)
        with self.assertRaises(ValueError):
            validate_aim(record)

    def test_reported_financial_parent_requires_revision(self):
        record = programme()
        record["financial_records"][0].update(reported=True, original_type="PMR")
        self.assertIn("correction_required", issue_codes(validate_aim(record, stage="submission")))


if __name__ == "__main__":
    unittest.main()
