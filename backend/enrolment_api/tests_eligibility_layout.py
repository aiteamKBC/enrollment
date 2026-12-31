"""Eligibility form builder: layout validation, column assignment, publishing,
and who may read or publish the layout.

SimpleTestCase with a recording fake cursor: no query reaches a database.
"""
import json
import os
from copy import deepcopy
from contextlib import nullcontext
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase

from enrolment_api import eligibility_form as ef
from enrolment_api import eligibility_layout as el
from enrolment_api.wizard_layout import LayoutError


class FakeCursor:
    """Records every statement; answers fetchone() from a queue."""

    def __init__(self, results=None):
        self.executed = []
        self.results = list(results or [])

    def execute(self, sql, params=None):
        self.executed.append((" ".join(sql.split()), params))

    def fetchone(self):
        return self.results.pop(0) if self.results else None

    def fetchall(self):
        return self.results.pop(0) if self.results else []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeConnections(dict):
    def __init__(self, cursor):
        super().__init__(enrolment=SimpleNamespace(cursor=lambda: cursor))


def standard_layout():
    """The standard form, as the builder sends it before any change."""
    return {
        "sections": [
            {"slug": slug, "title": title, "builtin": True, "hidden": False,
             "items": [{"key": key, "builtin": True, "hidden": False} for key in keys]}
            for slug, (title, keys) in el.BUILTIN_SECTIONS.items()
        ]
    }


class ActivationEmailLayoutTests(SimpleTestCase):
    def test_invitation_uses_the_applicants_submitted_version(self):
        cursor = FakeCursor(results=[("<p>Submitted version</p>",)])
        with patch.object(el, "connections", FakeConnections(cursor)):
            self.assertEqual(el.activation_email_for_application(42), "<p>Submitted version</p>")
        sql, params = cursor.executed[0]
        self.assertIn('l.id = a.layout_version', sql)
        self.assertIn('COALESCE', sql)
        self.assertEqual(params, [42])

    def test_unlinked_invitation_reads_latest_published_email(self):
        cursor = FakeCursor(results=[("<p>Current content</p>",)])
        with patch.object(el, "connections", FakeConnections(cursor)):
            self.assertEqual(el.activation_email_for_application(), "<p>Current content</p>")
        self.assertIn('ORDER BY id DESC LIMIT 1', cursor.executed[0][0])

    def test_html_is_versioned_but_excluded_from_public_layout(self):
        raw = standard_layout()
        raw["activationEmailHtml"] = "<p>{{greeting}} Please activate.</p>"
        saved, _ = el.normalize_layout(raw, None)
        self.assertEqual(saved["activationEmailHtml"], raw["activationEmailHtml"])
        self.assertNotIn("activationEmailHtml", el.public_layout(saved))

    def test_publishing_cannot_remove_a_previous_email(self):
        previous = standard_layout()
        previous["activationEmailHtml"] = "<p>Existing content</p>"
        with self.assertRaises(LayoutError):
            el.normalize_layout(standard_layout(), previous)

    def test_active_html_and_unsafe_links_are_rejected(self):
        for html in ("<script>alert(1)</script>", '<a href="javascript:alert(1)">click</a>', '<p onclick="alert(1)">Hi</p>'):
            raw = standard_layout()
            raw["activationEmailHtml"] = html
            with self.subTest(html=html), self.assertRaises(LayoutError):
                el.normalize_layout(raw, None)


def custom(label, type_="text", **extra):
    return {"key": extra.pop("key", "new_1"), "builtin": False, "hidden": False, "label": label, "type": type_, **extra}


def with_items(layout, slug, *items):
    for section in layout["sections"]:
        if section["slug"] == slug:
            section["items"].extend(items)
    return layout


def items_of(layout, slug):
    return next(s for s in layout["sections"] if s["slug"] == slug)["items"]


def item(layout, key):
    return next(i for s in layout["sections"] for i in s["items"] if i["key"] == key)


class ResidencyConfirmationTests(SimpleTestCase):
    def test_published_detailed_education_answer_replaces_duplicate_builtin(self):
        from enrolment_api.tests_eligibility_form import application

        raw = standard_layout()
        detailed = {
            "key": el.DETAILED_EDUCATION_KEY, "column": "custom_over_the_last_three_years_have_you_lived",
            "builtin": False, "type": "yesno", "hidden": False, "required": True,
            "label": "Over the last three years, have you lived in the UK mainly or entirely for full-time education?",
            "optionLabels": {"Yes": "Yes - I have lived in the UK mainly or solely for full-time education.",
                             "No": "No - I have not lived in the UK mainly or solely for full-time education."},
            "condition": {"field": "residentPrev3Years", "values": ["Yes"]},
        }
        items_of(raw, "residency").append(detailed)
        before = deepcopy(raw)
        visible = el.public_layout(raw)
        keys = [entry["key"] for entry in items_of(visible, "residency") if not entry.get("hidden")]
        self.assertEqual(keys.count(el.DETAILED_EDUCATION_KEY), 1)
        self.assertNotIn("residenceForFullTimeEducation", keys)
        self.assertNotIn("condition", item(visible, el.DETAILED_EDUCATION_KEY))
        self.assertEqual(item(visible, el.DETAILED_EDUCATION_KEY)["optionLabels"], detailed["optionLabels"])
        self.assertEqual(raw, before)
        row, errors = ef.clean_application(application(residentPrev3Years=False, yearsInUk="2",
            residenceForFullTimeEducation=True, custom={el.DETAILED_EDUCATION_KEY: False}), layout=raw)
        self.assertEqual(errors, {})
        self.assertIs(row[detailed["column"]], False)
        self.assertIsNone(row["residence_for_full_time_education"])
        _, errors = ef.clean_application(application(residentPrev3Years=True,
            residenceForFullTimeEducation=True, custom={}), layout=raw)
        self.assertIn(el.DETAILED_EDUCATION_KEY, errors)

    def test_legacy_layout_exposes_expected_leaving_date_after_education_without_changing_storage(self):
        from copy import deepcopy
        from enrolment_api.tests_eligibility_form import application

        raw = standard_layout()
        residency = items_of(raw, "residency")
        residency[:] = [entry for entry in residency if entry["key"] != "expectedLeavingDate"]
        before = deepcopy(raw)
        visible = el.public_layout(raw)
        keys = [entry["key"] for entry in items_of(visible, "residency")]
        self.assertEqual(keys[keys.index("fullTimeEducationPrior") + 1], "expectedLeavingDate")
        row, errors = ef.clean_application(application(fullTimeEducationPrior=True, expectedLeavingDate="2027-06-30"), layout=visible)
        self.assertEqual(errors, {})
        self.assertEqual(row["expected_leaving_date"].isoformat(), "2027-06-30")
        self.assertEqual(raw, before)

    def test_old_negative_residency_question_becomes_independent_positive_q5(self):
        from copy import deepcopy
        from enrolment_api.tests_eligibility_form import application

        for mode in ("missing", "hidden-moved"):
            with self.subTest(mode=mode):
                raw = standard_layout()
                residency = items_of(raw, "residency")
                residency[:] = [entry for entry in residency if entry["key"] != "residenceForFullTimeEducation"]
                if mode == "hidden-moved":
                    residency.append({"key": "residenceNotForEducation", "builtin": True, "hidden": True})
                before = deepcopy(raw)
                visible = el.public_layout(raw)
                keys = [entry["key"] for entry in items_of(visible, "residency")]
                self.assertIn("residentPrev3Years", keys)
                self.assertIn("residenceForFullTimeEducation", keys)
                self.assertFalse(item(visible, "residenceForFullTimeEducation")["hidden"])
                self.assertNotIn("residenceNotForEducation", keys)
                self.assertEqual(raw, before)
                _row, errors = ef.clean_application(application(residenceNotForEducation=None), layout=visible)
                self.assertNotIn("residenceNotForEducation", errors)
                row, errors = ef.clean_application(application(residentPrev3Years=False, yearsInUk="2", residenceNotForEducation="stale"), layout=visible)
                self.assertEqual(errors, {})
                self.assertIsNone(row["residence_not_for_education"])


class ThreeSectionLayoutTests(SimpleTestCase):
    def test_legacy_publication_and_republish_retire_programme_section_without_data_changes(self):
        from copy import deepcopy
        from enrolment_api.tests_eligibility_form import application, TODAY

        raw = standard_layout()
        programme = item(raw, "programme")
        programme.update(options=["Data Analyst Level 4"], required=True)
        items_of(raw, "personal-details").remove(programme)
        raw["sections"].append({"slug": "programme", "title": "Programme Suitability", "builtin": True,
                                "hidden": False, "items": [programme, {
                                    "key": "notPreviouslyCompletedProgramme", "builtin": True, "required": True,
                                }]})
        before = deepcopy(raw)
        for result in (el.public_layout(raw), el.normalize_layout(raw, raw)[0]):
            self.assertEqual([section["slug"] for section in result["sections"]],
                             ["personal-details", "employment", "residency"])
            self.assertIn(item(result, "programme"), items_of(result, "personal-details"))
            self.assertEqual(item(result, "programme")["options"], ["Data Analyst Level 4"])
            self.assertFalse(any(entry["key"] == "notPreviouslyCompletedProgramme"
                                 for section in result["sections"] for entry in section["items"]))
            row, errors = ef.clean_application(application(programme="Data Analyst Level 4",
                                                           notPreviouslyCompletedProgramme="stale"),
                                                today=TODAY, layout=result)
            self.assertEqual(errors, {})
            self.assertEqual(row["programme"], "Data Analyst Level 4")
            self.assertIsNone(row["not_previously_completed_programme"])
            _row, errors = ef.clean_application(application(programme=""), today=TODAY, layout=result)
            self.assertEqual(errors, {"programme": ef.REQUIRED})
            _row, errors = ef.clean_application(application(programme="forged"), today=TODAY, layout=result)
            self.assertEqual(errors, {"programme": "Choose one of the listed options."})
        self.assertEqual(raw, before)

    def test_retiring_container_preserves_custom_question_columns(self):
        raw = standard_layout()
        raw["sections"].append({"slug": "programme", "title": "Programme Suitability", "builtin": True,
                                "items": [custom("Career goals", key="cf_goals", column="custom_goals")]})
        normalized, columns = el.normalize_layout(raw, raw)
        self.assertEqual(item(normalized, "cf_goals")["column"], "custom_goals")
        self.assertIn(item(normalized, "cf_goals"), items_of(normalized, "personal-details"))
        self.assertEqual(columns, {"custom_goals": "text"})
        self.assertEqual(len(normalized["sections"]), 3)


class RegistryTests(SimpleTestCase):
    def test_every_builtin_question_sits_in_exactly_one_section(self):
        keys = [key for _title, keys in el.BUILTIN_SECTIONS.values() for key in keys]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(set(keys), (set(ef.FIELD_BY_KEY) - ef.RETIRED_PUBLIC_FIELDS - ef.LEGACY_ADDRESS_FIELDS) | el.NOTES)


class NormalizeLayoutTests(SimpleTestCase):
    def test_retired_residency_status_does_not_block_publishing_existing_rules(self):
        condition = {"mode": "any", "rules": [
            {"field": "residencyStatus", "operator": "is", "value": "Settled Status"},
            {"field": "nationality", "operator": "is", "value": "France"},
        ]}
        raw = with_items(standard_layout(), "residency", {"builtin": True, "key": "residencyStatus"},
                         custom("Details", key="new_details", condition=condition))
        for layout in (el.public_layout(raw), el.normalize_layout(raw, None)[0]):
            self.assertNotIn("residencyStatus", [entry["key"] for entry in items_of(layout, "residency")])
            self.assertEqual(next(entry for entry in items_of(layout, "residency")
                                  if entry.get("label") == "Details")["condition"], condition)

    def test_choice_rule_keeps_all_selected_answers_and_rejects_invalid_selections(self):
        rule = {"field": "nationality", "operator": "is_one_of", "values": ["France", "Germany"]}
        raw = with_items(standard_layout(), "residency", custom("Details", key="new_details", condition={
            "mode": "all", "rules": [rule],
        }))
        saved, _ = el.normalize_layout(raw, None)
        self.assertEqual(item(saved, "cf_details")["condition"]["rules"], [rule])
        for values, error in (([], "Select at least one"), (["Retired answer"], "the form no longer offers")):
            with self.subTest(values=values), self.assertRaisesMessage(LayoutError, error):
                rule["values"] = values
                el.normalize_layout(raw, None)

    def test_new_rules_require_earlier_visible_sources_and_valid_types(self):
        raw = with_items(standard_layout(), "residency",
                         custom("Choose", "yesno", key="new_choice"),
                         custom("Start", "date", key="new_date"),
                         custom("Details", key="new_details", condition={"mode": "all", "rules": [
                             {"field": "new_choice", "operator": "is", "value": "Yes"},
                             {"field": "new_date", "operator": "greater_than", "value": "2026-01-01"},
                         ]}))
        saved, _ = el.normalize_layout(raw, None)
        rules = item(saved, "cf_details")["condition"]["rules"]
        self.assertEqual([rule["field"] for rule in rules], ["cf_choose", "cf_start"])
        with self.assertRaisesMessage(LayoutError, "earlier question"):
            reversed_raw = with_items(standard_layout(), "residency",
                                      custom("Details", key="new_details", condition={"mode": "all", "rules": [
                                          {"field": "new_choice", "operator": "is", "value": "Yes"}]}),
                                      custom("Choose", "yesno", key="new_choice"))
            el.normalize_layout(reversed_raw, None)
        item(raw, "new_choice")["hidden"] = True
        with self.assertRaisesMessage(LayoutError, "hidden question"):
            el.normalize_layout(raw, None)

    def test_pictured_builtin_questions_cannot_be_hidden_or_removed(self):
        for key in ef.FORM_PROTECTED_FIELDS:
            with self.subTest(key=key):
                raw = standard_layout()
                item(raw, key)["hidden"] = True
                with self.assertRaisesRegex(LayoutError, "protected and cannot be removed"):
                    el.normalize_layout(raw, standard_layout())

                raw = standard_layout()
                for section in raw["sections"]:
                    section["items"] = [entry for entry in section["items"] if entry["key"] != key]
                restored, _ = el.normalize_layout(raw, standard_layout())
                self.assertFalse(item(restored, key)["hidden"])

        raw = standard_layout()
        item(raw, "employerAddressLine2")["required"] = False
        normalized, _ = el.normalize_layout(raw, standard_layout())
        self.assertFalse(item(normalized, "employerAddressLine2")["required"])

    def test_published_residential_address_heading_can_be_removed_or_renamed(self):
        previous = with_items(standard_layout(), "residency", custom(
            "Residential Address Line", "heading", key="cf_residential_address_line"))
        hidden = deepcopy(previous)
        item(hidden, "cf_residential_address_line")["hidden"] = True
        normalized, _ = el.normalize_layout(hidden, previous)
        self.assertTrue(item(normalized, "cf_residential_address_line")["hidden"])

        missing = deepcopy(previous)
        items_of(missing, "residency").pop()
        normalized, _ = el.normalize_layout(missing, previous)
        self.assertTrue(item(normalized, "cf_residential_address_line")["hidden"])

        renamed = deepcopy(previous)
        item(renamed, "cf_residential_address_line")["label"] = "Current residential address"
        normalized, _ = el.normalize_layout(renamed, previous)
        self.assertEqual(item(normalized, "cf_residential_address_line")["label"], "Current residential address")

    def test_legacy_title_is_removed_from_published_and_public_layouts(self):
        raw = standard_layout()
        raw["sections"][0]["items"].insert(2, {"key": "title", "builtin": True, "hidden": False})
        raw["texts"] = {"title.label": "Preferred title"}
        self.assertFalse(any(i["key"] == "title" for s in el.public_layout(raw)["sections"] for i in s["items"]))
        saved, _ = el.normalize_layout(raw, raw)
        self.assertFalse(any(i["key"] == "title" for s in saved["sections"] for i in s["items"]))
        self.assertNotIn("title.label", saved.get("texts", {}))

    def test_the_standard_form_needs_no_columns(self):
        layout, columns = el.normalize_layout(standard_layout(), None)
        self.assertEqual(columns, {})
        self.assertEqual([s["slug"] for s in layout["sections"]], list(el.BUILTIN_SECTIONS))
        self.assertEqual(layout["sections"][0]["title"], "Personal Details")
        self.assertFalse(item(layout, "residentialAddressLine1")["hidden"])
        self.assertFalse(item(layout, "postcode")["hidden"])

    def test_a_new_question_gets_a_key_and_column_from_the_server(self):
        raw = with_items(standard_layout(), "employment", custom("Years in role?", "number", key="new_x", column="first_name"))
        layout, columns = el.normalize_layout(raw, None)
        added = items_of(layout, "employment")[-1]
        self.assertEqual(added["key"], "cf_years_in_role")
        # The client's column is ignored: the server names it.
        self.assertEqual(added["column"], "custom_years_in_role")
        self.assertEqual(columns, {"custom_years_in_role": "numeric"})

    def test_each_type_maps_to_its_sql_type(self):
        raw = with_items(
            standard_layout(), "residency",
            custom("A", "text", key="new_a"), custom("B", "number", key="new_b"), custom("C", "date", key="new_c"),
            custom("D", "yesno", key="new_d"), custom("E", "dropdown", key="new_e", options=["x"]),
        )
        _layout, columns = el.normalize_layout(raw, None)
        self.assertEqual(columns, {
            "custom_a": "text", "custom_b": "numeric", "custom_c": "date", "custom_d": "boolean", "custom_e": "text",
        })

    def test_same_label_twice_gets_distinct_keys_and_columns(self):
        raw = with_items(standard_layout(), "residency", custom("Notes", key="new_a"), custom("Notes", key="new_b"))
        layout, columns = el.normalize_layout(raw, None)
        self.assertEqual([i["key"] for i in items_of(layout, "residency")[-2:]], ["cf_notes", "cf_notes_2"])
        self.assertEqual(set(columns), {"custom_notes", "custom_notes_2"})

    def test_a_published_question_keeps_its_key_column_and_type(self):
        first, _ = el.normalize_layout(with_items(standard_layout(), "residency", custom("Visa expiry", "date")), None)
        published = item(first, "cf_visa_expiry")
        again = with_items(standard_layout(), "residency", {**published, "label": "Visa expiry date"})
        layout, columns = el.normalize_layout(again, first)
        self.assertEqual(item(layout, "cf_visa_expiry")["column"], "custom_visa_expiry")
        self.assertEqual(item(layout, "cf_visa_expiry")["label"], "Visa expiry date")
        self.assertEqual(columns, {"custom_visa_expiry": "date"})
        with self.assertRaisesMessage(LayoutError, "its type cannot change"):
            el.normalize_layout(with_items(standard_layout(), "residency", {**published, "type": "text"}), first)

    def test_a_published_question_left_out_comes_back_hidden(self):
        first, _ = el.normalize_layout(with_items(standard_layout(), "residency", custom("Visa expiry", "date")), None)
        layout, columns = el.normalize_layout(standard_layout(), first)
        restored = item(layout, "cf_visa_expiry")
        self.assertTrue(restored["hidden"])
        self.assertEqual(restored["column"], "custom_visa_expiry")
        self.assertEqual(columns, {"custom_visa_expiry": "date"})

    def test_choice_screening_rule_is_saved_and_not_exposed_in_public_layout(self):
        raw = with_items(standard_layout(), "residency", custom(
            "Can you meet the attendance requirement?", "yesno", required=True,
            screeningRule={"eligibleAnswers": ["Yes"]},
        ))
        layout, _ = el.normalize_layout(raw, None)
        saved = item(layout, "cf_can_you_meet_the_attendance_requirement")
        self.assertEqual(saved["screeningRule"], {"eligibleAnswers": ["Yes"]})
        self.assertNotIn("screeningRule", item(el.public_layout(layout), saved["key"]))
        self.assertEqual(item(el.public_layout(layout, include_screening_rules=True), saved["key"])["screeningRule"],
                         {"eligibleAnswers": ["Yes"]})

    def test_yesno_display_labels_keep_stable_screening_answers(self):
        raw = with_items(standard_layout(), "residency", custom(
            "Can you complete it?", "yesno", required=True,
            optionLabels={"Yes": "Yes, I will complete it", "No": "No, I cannot"},
            screeningRule={"eligibleAnswers": ["Yes"]},
        ))
        layout, _ = el.normalize_layout(raw, None)
        saved = item(layout, "cf_can_you_complete_it")
        self.assertEqual(saved["optionLabels"], {"Yes": "Yes, I will complete it", "No": "No, I cannot"})
        self.assertEqual(saved["screeningRule"], {"eligibleAnswers": ["Yes"]})
        self.assertEqual(item(el.public_layout(layout), saved["key"])["optionLabels"], saved["optionLabels"])

    def test_yesno_display_labels_cannot_be_empty_or_identical(self):
        for labels in ({"Yes": "", "No": "No"}, {"Yes": "Same", "No": "same"}, {"Yes": "Yes"}):
            raw = with_items(standard_layout(), "residency", custom("Can you complete it?", "yesno", optionLabels=labels))
            with self.subTest(labels=labels), self.assertRaises(LayoutError):
                el.normalize_layout(raw, None)

    def test_choice_screening_rule_requires_both_outcomes_and_cannot_be_hidden(self):
        for rule in ({"eligibleAnswers": []}, {"eligibleAnswers": ["Yes", "No"]},
                     {"eligibleAnswers": ["Maybe"]}):
            raw = with_items(standard_layout(), "residency", custom(
                "Can attend?", "yesno", required=True, screeningRule=rule))
            with self.subTest(rule=rule), self.assertRaisesMessage(LayoutError, "passing answer"):
                el.normalize_layout(raw, None)
        for extra in ({"required": False}, {"hidden": True},
                      {"condition": {"field": "livesInUk", "values": ["Yes"]}}):
            raw = with_items(standard_layout(), "residency", custom(
                "Can attend?", "yesno", **{"required": True, "screeningRule": {"eligibleAnswers": ["Yes"]}, **extra}))
            with self.subTest(extra=extra), self.assertRaisesMessage(LayoutError, "mandatory, shown and unconditional"):
                el.normalize_layout(raw, None)
        raw = standard_layout()
        raw["sections"].append({"slug": "new-screening", "title": "Additional screening", "builtin": False,
                                "hidden": True, "items": [custom("Can attend?", "yesno", required=True,
                                                               screeningRule={"eligibleAnswers": ["Yes"]})]})
        with self.assertRaisesMessage(LayoutError, "affects eligibility"):
            el.normalize_layout(raw, None)

    def test_builtin_questions_left_out_are_restored_with_screening_section_visible(self):
        raw = standard_layout()
        raw["sections"] = [s for s in raw["sections"] if s["slug"] != "residency"]
        items_of(raw, "employment").remove(item(raw, "representativeEmail"))
        layout, _ = el.normalize_layout(raw, None)
        residency = next(s for s in layout["sections"] if s["slug"] == "residency")
        self.assertFalse(residency["hidden"])
        self.assertFalse(item(layout, "livesInUk")["hidden"])
        # Protected screening details are restored visibly when an older
        # published layout leaves them out.
        self.assertFalse(item(layout, "representativeEmail")["hidden"])

    def test_the_questions_that_identify_the_applicant_must_stay(self):
        raw = standard_layout()
        item(raw, "workEmail")["hidden"] = True
        with self.assertRaisesMessage(LayoutError, "'Work Email Address' identifies the applicant"):
            el.normalize_layout(raw, None)
        raw = standard_layout()
        raw["sections"][0]["hidden"] = True
        with self.assertRaisesMessage(LayoutError, "'First Name' identifies the applicant"):
            el.normalize_layout(raw, None)
        raw = standard_layout()
        item(raw, "surname")["required"] = False
        layout, _ = el.normalize_layout(raw, None)
        self.assertNotIn("required", item(layout, "surname"))

    def test_screening_questions_cannot_be_removed_or_hidden_with_their_section(self):
        for key in ef.SCREENING_PROTECTED_FIELDS - {"dateOfBirth"}:
            raw = standard_layout()
            item(raw, key)["hidden"] = True
            with self.subTest(key=key), self.assertRaisesMessage(LayoutError, "automatic screening"):
                el.normalize_layout(raw, None)

        raw = standard_layout()
        next(section for section in raw["sections"] if section["slug"] == "employment")["hidden"] = True
        with self.assertRaisesMessage(LayoutError, "automatic screening"):
            el.normalize_layout(raw, None)

    def test_missing_screening_question_is_restored_without_making_postcode_mandatory(self):
        raw = standard_layout()
        items_of(raw, "residency").remove(item(raw, "postcode"))
        layout, _ = el.normalize_layout(raw, None)
        self.assertFalse(item(layout, "postcode")["hidden"])
        self.assertFalse(ef.asked_questions(layout)[0]["postcode"]["required"])

    def test_old_public_layout_restores_screening_question_without_changing_stored_version(self):
        raw = standard_layout()
        item(raw, "postcode")["hidden"] = True
        before = deepcopy(raw)
        public = el.public_layout(raw)
        self.assertFalse(item(public, "postcode")["hidden"])
        self.assertFalse(ef.asked_questions(public)[0]["postcode"]["required"])
        self.assertEqual(raw, before)

    def test_builtin_items_keep_only_layout_settings(self):
        raw = standard_layout()
        item(raw, "phoneNumber").update(required=True, label="Hacked", column="first_name", options=["x"])
        item(raw, "programme").update(options=["  Data Analyst Level 4 ", "", "Data Analyst Level 4", "Marketing Manager Level 6"])
        layout, _ = el.normalize_layout(raw, None)
        self.assertEqual(item(layout, "phoneNumber"), {"key": "phoneNumber", "builtin": True, "hidden": False, "required": True})
        # Trimmed, blanks and repeats dropped.
        self.assertEqual(item(layout, "programme")["options"], ["Data Analyst Level 4", "Marketing Manager Level 6"])

    def test_moved_address_fields_are_kept_visible_in_residency(self):
        raw = standard_layout()
        item(raw, "residentialAddressLine1")["hidden"] = False
        item(raw, "postcode")["hidden"] = False
        layout, _ = el.normalize_layout(raw, None)
        self.assertFalse(item(layout, "residentialAddressLine1")["hidden"])
        self.assertFalse(item(layout, "postcode")["hidden"])
        self.assertEqual([s["slug"] for s in layout["sections"] for i in s["items"] if i["key"] == "residentialAddressLine1"], ["residency"])

    def test_a_choice_list_cannot_be_emptied(self):
        raw = standard_layout()
        item(raw, "programme")["options"] = ["", " "]
        with self.assertRaisesMessage(LayoutError, "at least one option"):
            el.normalize_layout(raw, None)

    def test_unknown_builtin_key_and_duplicates_are_refused(self):
        raw = with_items(standard_layout(), "residency", {"key": "password", "builtin": True})
        with self.assertRaisesMessage(LayoutError, "does not exist"):
            el.normalize_layout(raw, None)
        raw = with_items(standard_layout(), "residency", {"key": "firstName", "builtin": True})
        with self.assertRaisesMessage(LayoutError, "appears twice"):
            el.normalize_layout(raw, None)

    def test_a_condition_names_a_question_with_set_answers_and_one_of_its_answers(self):
        ok = with_items(standard_layout(), "personal-details",
                        custom("Which programme?", key="new_a", condition={"field": "attendedFundedTraining", "values": ["Yes"]}),
                        custom("Why marketing?", key="new_b", condition={"field": "programme", "values": ["Marketing Manager Level 6"]}))
        layout, _ = el.normalize_layout(ok, None)
        self.assertEqual(item(layout, "cf_why_marketing")["condition"], {"field": "programme", "values": ["Marketing Manager Level 6"]})

        free_text = with_items(standard_layout(), "personal-details", custom("X", key="new_a", condition={"field": "employerName", "values": ["Acme"]}))
        with self.assertRaisesMessage(LayoutError, "can only depend on a question with set answers"):
            el.normalize_layout(free_text, None)

        unknown = with_items(standard_layout(), "personal-details", custom("X", key="new_a", condition={"field": "livesInUk", "values": ["Maybe"]}))
        with self.assertRaisesMessage(LayoutError, "no longer offers: Maybe"):
            el.normalize_layout(unknown, None)

    def test_description_keeps_a_display_rule_without_answer_storage(self):
        condition = {"mode": "any", "rules": [
            {"field": "employmentStatus", "operator": "is", "value": value}
            for value in ef.EMPLOYMENT_STATUSES[1:]
        ]}
        raw = with_items(standard_layout(), "employment",
                         custom("Employment guidance", "description", key="new_guidance", condition=condition))
        saved, columns = el.normalize_layout(raw, None)
        guidance = item(saved, "cf_employment_guidance")
        self.assertEqual(guidance["condition"], condition)
        self.assertNotIn("column", guidance)
        self.assertFalse(guidance["required"])
        self.assertNotIn("custom_employment_guidance", columns)
        republished, _ = el.normalize_layout(saved, saved)
        self.assertEqual(item(republished, "cf_employment_guidance")["condition"], condition)

    def test_information_card_publishes_its_theme_and_content_without_answer_storage(self):
        condition = {"field": "employmentStatus", "values": ["Self employment"]}
        raw = with_items(standard_layout(), "employment", custom(
            "Before applying", "information", key="new_information", body="Have your **details** ready.",
            theme="mint", required=True, condition=condition,
        ))
        saved, columns = el.normalize_layout(raw, None)
        key = "cf_before_applying"
        card = item(el.public_layout(saved), key)
        self.assertEqual(card["body"], "Have your **details** ready.")
        self.assertEqual(card["theme"], "mint")
        self.assertEqual(card["condition"], condition)
        self.assertFalse(card["required"])
        self.assertNotIn("column", card)
        self.assertEqual(columns, {})
        self.assertNotIn(key, {question["key"] for question in ef.asked_questions(saved)[1]})
        item(saved, key)["theme"] = "invalid"
        with self.assertRaisesMessage(LayoutError, "Choose a theme"):
            el.normalize_layout(saved, saved)

    def test_heading_keeps_a_display_rule_without_answer_storage(self):
        condition = {"mode": "all", "rules": [
            {"field": "employmentStatus", "operator": "is", "value": "Self employment"}
        ]}
        raw = with_items(standard_layout(), "employment",
                         custom("Self-employment details", "heading", key="new_heading", condition=condition))
        saved, columns = el.normalize_layout(raw, None)
        heading = item(saved, "cf_self_employment_details")
        self.assertEqual(heading["condition"], condition)
        self.assertNotIn("column", heading)
        self.assertFalse(heading["required"])
        self.assertEqual(columns, {})
        republished, _ = el.normalize_layout(saved, saved)
        self.assertEqual(item(republished, "cf_self_employment_details")["condition"], condition)

    def test_removing_an_answer_a_condition_relies_on_is_refused(self):
        raw = with_items(standard_layout(), "personal-details",
                         custom("Why marketing?", key="new_b", condition={"field": "programme", "values": ["Marketing Manager Level 6"]}))
        item(raw, "programme")["options"] = ["Associate Project Manager Level 4"]
        with self.assertRaisesMessage(LayoutError, "no longer offers: Marketing Manager Level 6"):
            el.normalize_layout(raw, None)

    def test_a_condition_on_a_question_added_in_the_same_publish_follows_its_new_key(self):
        raw = with_items(standard_layout(), "residency",
                         custom("Visa type", "dropdown", key="new_a", options=["Skilled", "Other"]),
                         custom("Which other visa?", key="new_b", condition={"field": "new_a", "values": ["Other"]}))
        layout, _ = el.normalize_layout(raw, None)
        self.assertEqual(item(layout, "cf_which_other_visa")["condition"]["field"], "cf_visa_type")

    def test_questions_depending_on_each_other_in_a_loop_are_refused(self):
        raw = with_items(standard_layout(), "residency",
                         custom("A", "yesno", key="new_a", condition={"field": "new_b", "values": ["Yes"]}),
                         custom("B", "yesno", key="new_b", condition={"field": "new_a", "values": ["Yes"]}))
        with self.assertRaisesMessage(LayoutError, "loop"):
            el.normalize_layout(raw, None)

    def test_custom_sections_get_a_server_slug_and_keep_it(self):
        raw = standard_layout()
        raw["sections"].append({"slug": "new-section-1", "title": "Extra details", "builtin": False, "hidden": False,
                                "description": "Anything else", "items": [custom("Notes")]})
        layout, _ = el.normalize_layout(raw, None)
        extra = layout["sections"][-1]
        self.assertRegex(extra["slug"], r"^custom-extra-details-[0-9a-f]{4}$")
        self.assertEqual(extra["description"], "Anything else")
        again, _ = el.normalize_layout(layout, layout)
        self.assertEqual(again["sections"][-1]["slug"], extra["slug"])

    def test_a_section_needs_a_name(self):
        raw = standard_layout()
        raw["sections"].append({"slug": "new-1", "title": " ", "builtin": False, "items": []})
        with self.assertRaisesMessage(LayoutError, "A section name is required"):
            el.normalize_layout(raw, None)

    def test_edited_wording_preserves_blank_optional_help_but_drops_blank_labels(self):
        raw = standard_layout()
        raw["texts"] = {"firstName.label": "Given name", "firstName.hint": "  ", "workEmail.label": ""}
        layout, _ = el.normalize_layout(raw, None)
        self.assertEqual(el.public_layout(layout)["texts"], {"firstName.label": "Given name", "firstName.hint": ""})


class PublishedVersionHistoryTests(SimpleTestCase):
    def test_history_lists_published_rows_but_excludes_archived_drafts(self):
        now = datetime(2026, 11, 23, tzinfo=timezone.utc)
        cursor = FakeCursor([[(13, 'published', now, 'Admin'), (11, 'archived', now, 'Other')]])
        versions = el.list_published_versions(cursor)
        self.assertEqual([entry['version'] for entry in versions], [13, 11])
        self.assertEqual(versions[1]['publishedBy'], 'Other')
        self.assertIn("published_at IS NOT NULL", cursor.executed[0][0])
        self.assertNotIn('"Layout"', cursor.executed[0][0])

    def test_archived_published_layout_can_be_copied_but_drafts_cannot(self):
        original = standard_layout()
        cursor = FakeCursor([(11, original, 'archived'), None])
        self.assertEqual(el.read_published_version(cursor, 11)['layout'], original)
        self.assertIsNone(el.read_published_version(cursor, 12))
        self.assertEqual(cursor.executed[0][1], [11])
        self.assertIn("published_at IS NOT NULL", cursor.executed[0][0])

    def test_copy_preserves_historical_custom_question_identifiers(self):
        previous = standard_layout()
        historical = with_items(standard_layout(), 'residency', {
            'key': 'cf_original', 'column': 'custom_original', 'builtin': False,
            'hidden': False, 'label': 'Renamed question', 'type': 'text', 'required': False,
        })
        historical['copiedFromVersion'] = 4
        restored, _ = el.normalize_layout(historical, previous, historical)
        field = item(restored, 'cf_original')
        self.assertEqual(field['column'], 'custom_original')
        self.assertNotIn('copiedFromVersion', restored)

    def test_only_staff_can_fetch_a_historical_layout(self):
        request = RequestFactory().get('/enrolment_api/eligibility-form-layout/versions/11/')
        request.login_account = SimpleNamespace(is_active=True, role='learner', subject_id=41, subject_type='learner')
        request.user = SimpleNamespace(is_authenticated=False)
        with patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '1'}), patch.object(el, 'connections') as conns:
            self.assertEqual(el.eligibility_form_layout_version(request, 11).status_code, 404)
            conns.__getitem__.assert_not_called()


class TableTests(SimpleTestCase):
    def test_custom_questions_do_not_add_sql_columns(self):
        cursor = FakeCursor()
        ef.upgrade_table(cursor)
        self.assertFalse(any('custom_' in sql for sql, _ in cursor.executed))


class PublishViewTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        for p in (
            patch.dict(os.environ, {"ENROLMENT_API_REQUIRE_AUTH": "0"}),
            patch.object(el.transaction, "atomic", lambda **_: nullcontext()),
        ):
            p.start()
            self.addCleanup(p.stop)

    def _put(self, body, cursor, **headers):
        headers.setdefault("HTTP_X_REQUESTED_WITH", "XMLHttpRequest")
        request = self.factory.put("/enrolment_api/eligibility-form-layout/publish/", data=json.dumps(body),
                                   content_type="application/json", **headers)
        with patch.object(el, "connections", FakeConnections(cursor)):
            return el.publish_eligibility_form_layout(request)

    def test_publishes_a_new_version_without_adding_answer_columns(self):
        now = datetime(2026, 10, 15, tzinfo=timezone.utc)
        # to_regclass (exists), latest row (none yet), INSERT ... RETURNING
        cursor = FakeCursor([("x",), None, (3, now)])
        layout = with_items(standard_layout(), "employment", custom("Years in role", "number"))
        res = self._put({"baseVersion": None, "layout": layout}, cursor)
        self.assertEqual(res.status_code, 200, res.content)
        data = json.loads(res.content)
        self.assertEqual(data["version"], 3)
        self.assertEqual(item(data["layout"], "cf_years_in_role")["column"], "custom_years_in_role")
        sql = [s for s, _ in cursor.executed]
        self.assertFalse(any("ALTER TABLE enrolment.eligibility_form" in s for s in sql))
        self.assertTrue(any("status='published'" in s for s in sql))
        self.assertTrue(sql[-1].startswith('INSERT INTO enrolment."Eligibility_Form_Layouts"'))

    def test_refuses_when_someone_else_published_first(self):
        cursor = FakeCursor([("x",), (5, standard_layout(), None, "someone")])
        res = self._put({"baseVersion": 4, "layout": standard_layout()}, cursor)
        self.assertEqual(res.status_code, 409)
        self.assertFalse(any(s.startswith("INSERT") or "ALTER" in s for s, _ in cursor.executed))

    def test_invalid_layout_is_a_400_with_the_reason(self):
        cursor = FakeCursor([("x",), None])
        raw = standard_layout()
        item(raw, "firstName")["hidden"] = True
        res = self._put({"baseVersion": None, "layout": raw}, cursor)
        self.assertEqual(res.status_code, 400)
        self.assertIn("identifies the applicant", json.loads(res.content)["error"])
        self.assertFalse(any(s.startswith("INSERT") or "ALTER" in s for s, _ in cursor.executed))

    def test_requires_the_csrf_header(self):
        cursor = FakeCursor()
        request = self.factory.put("/enrolment_api/eligibility-form-layout/publish/", data="{}", content_type="application/json")
        with patch.object(el, "connections", FakeConnections(cursor)):
            self.assertEqual(el.publish_eligibility_form_layout(request).status_code, 403)
        self.assertEqual(cursor.executed, [])


class LayoutAccessTests(SimpleTestCase):
    """Anyone may read the form in force without names; only enrolment staff see who published it, or publish."""

    def setUp(self):
        self.factory = RequestFactory()
        p = patch.dict(os.environ, {"ENROLMENT_API_REQUIRE_AUTH": "1"})
        p.start()
        self.addCleanup(p.stop)

    def _as_learner(self, request):
        request.login_account = SimpleNamespace(is_active=True, role="learner", subject_id=41, subject_type="learner")
        request.user = SimpleNamespace(is_authenticated=False)
        return request

    def test_the_public_layout_carries_no_names_or_dates(self):
        cursor = FakeCursor([("x",), (6, standard_layout(), datetime(2026, 10, 15, tzinfo=timezone.utc), "Staff Member")])
        request = self.factory.get("/enrolment_api/public/eligibility-form-layout/")
        request.user = SimpleNamespace(is_authenticated=False)
        with patch.object(el, "connections", FakeConnections(cursor)):
            res = el.public_eligibility_form_layout(request)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(set(json.loads(res.content)), {"layout", "version"})
        self.assertNotIn("Staff Member", res.content.decode())

    def test_the_public_layout_keeps_moved_fields_in_residency(self):
        raw = standard_layout()
        item(raw, "residentialAddressLine1")["hidden"] = False
        item(raw, "postcode")["hidden"] = False
        cursor = FakeCursor([("x",), (6, raw, datetime(2026, 10, 15, tzinfo=timezone.utc), "Staff Member")])
        request = self.factory.get("/enrolment_api/public/eligibility-form-layout/")
        request.user = SimpleNamespace(is_authenticated=False)
        with patch.object(el, "connections", FakeConnections(cursor)):
            res = el.public_eligibility_form_layout(request)
        body = json.loads(res.content)
        self.assertFalse(item(body["layout"], "residentialAddressLine1")["hidden"])
        self.assertFalse(item(body["layout"], "postcode")["hidden"])
        self.assertEqual([s["slug"] for s in body["layout"]["sections"] for i in s["items"] if i["key"] == "residentialAddressLine1"], ["residency"])

    def test_the_public_layout_is_null_until_something_is_published(self):
        cursor = FakeCursor([(None,)])  # no layout table yet
        with patch.object(el, "connections", FakeConnections(cursor)):
            res = el.public_eligibility_form_layout(self.factory.get("/enrolment_api/public/eligibility-form-layout/"))
        self.assertEqual(json.loads(res.content), {"layout": None, "version": None})

    def test_learners_cannot_read_the_builder_layout_or_publish(self):
        for view, request in (
            (el.eligibility_form_layout, self.factory.get("/enrolment_api/eligibility-form-layout/")),
            (el.publish_eligibility_form_layout, self.factory.put(
                "/enrolment_api/eligibility-form-layout/publish/", data="{}", content_type="application/json",
                HTTP_X_REQUESTED_WITH="XMLHttpRequest")),
        ):
            with patch.object(el, "connections") as conns:
                res = view(self._as_learner(request))
            self.assertEqual(res.status_code, 404)
            conns.__getitem__.assert_not_called()

    def test_anonymous_cannot_read_the_builder_layout(self):
        request = self.factory.get("/enrolment_api/eligibility-form-layout/")
        request.user = SimpleNamespace(is_authenticated=False)
        self.assertEqual(el.eligibility_form_layout(request).status_code, 401)
