"""Synthetic, database-free tests for programme ILR template preflight."""
from __future__ import annotations

import copy
import unittest

from .template_rules import publication_snapshot, validate_template
from .template_workflow import TemplateConflict, TemplateInvalid, prepare_draft_save, prepare_publication


def synthetic_template() -> dict:
    return {
        "collection_year": "2026-27", "funding_model": "36", "programme_type": "25",
        "standard_code": "1", "source_of_funding": "105",
        "effective_from": "2026-09-01", "effective_to": "2027-06-30",
        "programme_aim": {"aim_type": "1", "learn_aim_ref": "ZPROG001",
                          "fam_defaults": [{"type": "ACT", "code": "1"}]},
        "component_aims": [
            {"aim_type": "3", "learn_aim_ref": "Z0001946", "english_maths_component": False,
             "fam_defaults": []},
        ],
        "delivery_monitoring_defaults": [],
    }


def errors(result: dict) -> set[str]:
    return {row["code"] for row in result["issues"] if row["severity"] == "error"}


class TemplateRulesTests(unittest.TestCase):
    def test_publish_valid_programme_and_component(self):
        result = validate_template(synthetic_template(), stage="publish")
        self.assertTrue(result["publishable"], result["issues"])

    def test_incomplete_draft_is_saved_but_cannot_publish(self):
        draft = {"collection_year": "2026-27", "component_aims": []}
        result = validate_template(draft, stage="draft")
        self.assertFalse(result["publishable"])
        self.assertTrue(result["issues"])
        self.assertTrue(all(row["severity"] == "warning" for row in result["issues"]))
        self.assertFalse(validate_template(draft, stage="publish")["publishable"])

    def test_duplicate_components_are_blocked(self):
        draft = synthetic_template()
        draft["component_aims"].append(copy.deepcopy(draft["component_aims"][0]))
        self.assertIn("duplicate_aim", errors(validate_template(draft, stage="publish")))

    def test_invalid_codes_and_lars_dates_are_blocked(self):
        draft = synthetic_template()
        draft["source_of_funding"] = "117"  # published historical code, expired for new starts
        draft["component_aims"][0]["learn_aim_ref"] = "NOTANOFFICIALAIM"
        codes = errors(validate_template(draft, stage="publish"))
        self.assertIn("invalid_code", codes)
        self.assertIn("lars_applicability", codes)

    def test_valid_official_sof_can_still_be_wrong_for_fm36(self):
        draft = synthetic_template()
        draft["source_of_funding"] = "107"
        self.assertIn("LearnDelFAMType_09", errors(validate_template(draft, stage="publish")))

    def test_wrong_aim_roles_and_missing_act_are_blocked(self):
        draft = synthetic_template()
        draft["programme_aim"]["aim_type"] = "3"
        draft["programme_aim"]["fam_defaults"] = []
        draft["component_aims"][0]["aim_type"] = "1"
        codes = errors(validate_template(draft, stage="publish"))
        self.assertTrue({"invalid_aim_type", "required_act"} <= codes)

    def test_learner_values_cannot_enter_template(self):
        draft = synthetic_template()
        draft["financial_records"] = [{"type": "TNP", "code": "1", "amount": 10000}]
        draft["component_aims"][0]["outcome"] = "1"
        draft["programme_aim"]["fam_defaults"][0]["date_from"] = "2026-09-01"
        self.assertIn("not_template_data", errors(validate_template(draft, stage="publish")))

    def test_english_maths_component_requires_act(self):
        draft = synthetic_template()
        draft["component_aims"][0]["english_maths_component"] = True
        self.assertIn("required_act", errors(validate_template(draft, stage="publish")))
        draft["component_aims"][0]["fam_defaults"] = [{"type": "ACT", "code": "1"}]
        self.assertTrue(validate_template(draft, stage="publish")["publishable"])

    def test_act_default_requires_code(self):
        draft = synthetic_template()
        draft["programme_aim"]["fam_defaults"][0]["code"] = ""
        self.assertIn("required", errors(validate_template(draft, stage="publish")))

    def test_monitoring_requires_official_code_scope_and_evidence(self):
        draft = synthetic_template()
        draft["delivery_monitoring_defaults"] = [
            {"type": "LDM", "code": "999", "scope": "all_aims", "initiative_evidence": ""},
        ]
        codes = errors(validate_template(draft, stage="publish"))
        self.assertTrue({"invalid_code", "required"} <= codes)

    def test_own_employee_monitoring_is_programme_only(self):
        draft = synthetic_template()
        draft["delivery_monitoring_defaults"] = [
            {"type": "LDM", "code": "356", "scope": "programme",
             "initiative_evidence": "Provider confirms this programme is for its own employees"},
        ]
        self.assertTrue(validate_template(draft, stage="publish")["publishable"])
        draft["delivery_monitoring_defaults"][0]["scope"] = "all_aims"
        self.assertIn("LearnDelFAMType_68", errors(validate_template(draft, stage="publish")))

    def test_snapshot_is_separate_and_stable(self):
        draft = synthetic_template()
        snapshot, digest = publication_snapshot(draft)
        draft["component_aims"][0]["learn_aim_ref"] = "CHANGED"
        self.assertEqual(snapshot["component_aims"][0]["learn_aim_ref"], "Z0001946")
        self.assertEqual(len(digest), 64)
        self.assertEqual(publication_snapshot(snapshot)[1], digest)

    def test_snapshot_keeps_sof_act_and_ldm_without_editor_ids(self):
        draft = synthetic_template()
        draft['programme_aim']['id'] = 'editor-only-id'
        draft['delivery_monitoring_defaults'] = [{
            'type': 'LDM', 'code': '356', 'scope': 'programme',
            'initiative_evidence': 'Synthetic own employee eligibility evidence',
        }]
        snapshot, digest = publication_snapshot(draft)
        self.assertEqual(snapshot['source_of_funding'], '105')
        self.assertEqual(snapshot['programme_aim']['fam_defaults'], [{'type': 'ACT', 'code': '1'}])
        self.assertEqual(snapshot['delivery_monitoring_defaults'][0]['code'], '356')
        self.assertNotIn('id', snapshot['programme_aim'])
        self.assertEqual(publication_snapshot(snapshot)[1], digest)

    def test_programme_and_component_cannot_repeat_lars_reference(self):
        draft = synthetic_template()
        draft['component_aims'][0]['learn_aim_ref'] = 'ZPROG001'
        self.assertIn('duplicate_aim', errors(validate_template(draft, stage='publish')))

    def test_versioned_draft_and_publication_plans_do_not_mutate_prior_version(self):
        draft = prepare_draft_save(None, expected_revision=0, template=synthetic_template())
        first = prepare_publication(draft, expected_revision=1, latest_version=0)
        self.assertEqual(first["version"], 1)
        next_template = copy.deepcopy(draft["template"])
        next_template["delivery_monitoring_defaults"] = []
        draft_two = prepare_draft_save(draft, expected_revision=1, template=next_template)
        second = prepare_publication(draft_two, expected_revision=2, latest_version=1)
        self.assertEqual(second["version"], 2)
        self.assertEqual(first["snapshot"]["programme_aim"]["learn_aim_ref"], "ZPROG001")
        self.assertEqual(first["snapshot_sha256"], second["snapshot_sha256"])
        with self.assertRaises(TemplateConflict):
            prepare_draft_save(draft_two, expected_revision=1, template=next_template)

    def test_invalid_draft_and_publication_are_rejected(self):
        incomplete = {"collection_year": "2026-27"}
        saved = prepare_draft_save(None, expected_revision=0, template=incomplete)
        with self.assertRaises(TemplateInvalid):
            prepare_publication(saved, expected_revision=1, latest_version=0)
        invalid = synthetic_template()
        invalid["funding_model"] = "70"
        with self.assertRaises(TemplateInvalid):
            prepare_draft_save(None, expected_revision=0, template=invalid)


if __name__ == "__main__":
    unittest.main()
