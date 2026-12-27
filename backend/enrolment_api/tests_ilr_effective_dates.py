from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from . import extended_ilr
from .employment_status_history import display_records
from .ilr_effective_dates import (
    EDUCATION_KEY, EMPLOYMENT_FIRST_SAVED_KEY, correct_education_date,
    education_date, employment_first_saved_date, first_save_updates,
)


@override_settings(TIME_ZONE="Europe/London")
class EffectiveDateTests(SimpleTestCase):
    def setUp(self):
        self.now = datetime(2026, 6, 2, 23, 30, tzinfo=timezone.utc)

    def test_first_learner_save_dates_each_answer_independently(self):
        dates = first_save_updates({}, {}, {
            "highestQualification": "Full level 3", "employmentStartDate": "2020-01-01",
        }, learner_write=True, now=self.now)
        self.assertEqual(education_date(dates[EDUCATION_KEY]), "2026-06-03")
        self.assertEqual(employment_first_saved_date(dates[EMPLOYMENT_FIRST_SAVED_KEY]), "2026-06-03")
        self.assertNotEqual(employment_first_saved_date(dates[EMPLOYMENT_FIRST_SAVED_KEY]), "2020-01-01")

    def test_existing_answer_without_timestamp_is_left_for_admin_review(self):
        dates = first_save_updates({}, {
            "highestQualification": "Full level 3", "employmentStartDate": "2020-01-01",
        }, {"highestQualification": "Full level 3", "employmentStartDate": "2020-01-01"},
            learner_write=True, now=self.now)
        self.assertEqual(dates, {})

    def test_repeated_save_and_staff_save_do_not_reset_dates(self):
        previous = {EDUCATION_KEY: {"firstSavedAt": self.now.isoformat(), "appliesFrom": "2026-05-01"},
                    EMPLOYMENT_FIRST_SAVED_KEY: self.now.isoformat()}
        incoming = {"highestQualification": "Full level 3", "employmentStartDate": "2020-01-01"}
        self.assertEqual(first_save_updates(previous, {}, incoming, learner_write=True, now=self.now), {})
        self.assertEqual(first_save_updates({}, {}, incoming, learner_write=False, now=self.now), {})

    def test_admin_correction_audits_previous_value_and_identity(self):
        original = {"firstSavedAt": self.now.isoformat(), "appliesFrom": "2026-06-03", "audit": []}
        corrected = correct_education_date(original, "2026-05-01", actor_id=7,
                                           actor="admin@example.org", now=self.now)
        self.assertEqual(education_date(corrected), "2026-05-01")
        self.assertEqual(corrected["firstSavedAt"], original["firstSavedAt"])
        self.assertEqual(corrected["audit"][0]["previousValues"]["appliesFrom"], "2026-06-03")
        self.assertEqual(corrected["audit"][0]["actorId"], 7)
        self.assertEqual(correct_education_date(corrected, "2026-05-01", actor_id=7,
                                                actor="admin@example.org", now=self.now), corrected)
        with self.assertRaises(ValueError):
            correct_education_date(original, "01/05/2026", actor_id=7,
                                   actor="admin@example.org", now=self.now)

    def test_onboarding_status_uses_capture_date_for_admin_history(self):
        rows = display_records([], {"employmentStatus": "In paid employment"}, initial_date="2026-06-03")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["dateStatusApplies"], "2026-06-03")
        self.assertFalse(rows[0]["pendingReview"])

    def test_admin_reads_effective_dates_without_leaking_server_metadata(self):
        stored = {EDUCATION_KEY: {"appliesFrom": "2026-06-03", "firstSavedAt": self.now.isoformat()},
                  EMPLOYMENT_FIRST_SAVED_KEY: self.now.isoformat()}
        with patch.object(extended_ilr, "_read_extended_ilr_row", side_effect=lambda *_, **__: deepcopy({"meta": {}, "draft": stored})), \
                patch.object(extended_ilr, "read_plr", return_value={"uln": "", "records": []}), \
                patch.object(extended_ilr, "ilr_details_row", return_value=object()), \
                patch.object(extended_ilr, "ilr_details_draft", return_value={"highestQualification": "Full level 3",
                                                                              "employmentStartDate": "2020-01-01"}), \
                patch("enrolment_api.eligibility_prefill.add_defaults"):
            row = type('DraftRow', (), {'wizard_draft': stored})()
            admin = extended_ilr.read_extended_ilr("apprenticeship", 17, "Test Learner",
                                                   show_admin_dates=True, ilr_row=row)
            staff = extended_ilr.read_extended_ilr("apprenticeship", 17, "Test Learner", ilr_row=row)
        self.assertEqual(admin["draft"]["ilrDetails"]["dateLevelAppliesFrom"], "2026-06-03")
        self.assertEqual(admin["draft"]["ilrDetails"]["dateStatusApplies"], "2026-06-03")
        self.assertNotIn(EDUCATION_KEY, admin["draft"])
        self.assertNotIn(EMPLOYMENT_FIRST_SAVED_KEY, admin["draft"])
        self.assertNotIn("dateLevelAppliesFrom", staff["draft"]["ilrDetails"])
