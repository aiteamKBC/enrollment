"""Database-free validation and canonical snapshots for programme ILR defaults.

Templates contain reporting defaults only. Learner dates, outcomes, prices,
payments and personalised hours are deliberately absent from this contract.
"""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import date

from .catalogue import code_status, release
from .rules import aim_reference_issues

TOP_LEVEL = frozenset({
    "collection_year", "funding_model", "programme_type", "standard_code",
    "source_of_funding", "effective_from", "effective_to", "programme_aim",
    "component_aims", "delivery_monitoring_defaults",
})
AIM_FIELDS = frozenset({"id", "aim_type", "learn_aim_ref", "english_maths_component", "fam_defaults"})
FAM_FIELDS = frozenset({"type", "code"})
MONITORING_FIELDS = frozenset({"type", "code", "scope", "initiative_evidence"})
PROHIBITED_LEARNER_FIELDS = frozenset({
    "start_date", "planned_end_date", "actual_end_date", "outcome", "outcome_grade",
    "completion_status", "withdrawal_reason", "achievement_date", "financial_records",
    "hours_records", "employment_records", "learner_id", "learner_reference",
})


def validate_template(template: dict, *, stage: str = "draft") -> dict:
    if stage not in {"draft", "publish"}:
        raise ValueError("stage must be draft or publish")
    if not isinstance(template, dict):
        raise ValueError("Template must be an object")
    year = str(template.get("collection_year") or "")
    if year:
        release(year)
    issues: list[dict] = []

    def issue(path: str, code: str, message: str, *, missing: bool = False) -> None:
        issues.append({"path": path, "code": code, "message": message,
                       "severity": "warning" if missing and stage == "draft" else "error"})

    def required(path: str, value) -> None:
        if value in (None, "", []):
            issue(path, "required", "Required before this template can be published", missing=True)

    for key in sorted(set(template) - TOP_LEVEL):
        issue(key, "not_template_data", "Learner values and unrecognised fields cannot be stored as programme defaults")
    for key in ("collection_year", "funding_model", "programme_type", "standard_code",
                "source_of_funding", "effective_from", "programme_aim", "component_aims"):
        required(key, template.get(key))

    start = str(template.get("effective_from") or "")
    end = str(template.get("effective_to") or "")
    for path, value in (("effective_from", start), ("effective_to", end)):
        if value:
            try:
                date.fromisoformat(value)
            except ValueError:
                issue(path, "invalid_date", "Use a valid YYYY-MM-DD date")
    valid_start = bool(start and _valid_date(start))
    valid_end = bool(end and _valid_date(end))
    if valid_start and valid_end and end < start:
        issue("effective_to", "date_order", "Effective end cannot precede effective start")
    if year and valid_start:
        collection_start = f"{year[:4]}-08-01"
        collection_end = f"{int(year[:4]) + 1}-07-31"
        if not collection_start <= start <= collection_end:
            issue("effective_from", "collection_period", "Effective start must fall in the selected collection year")
        if valid_end and end > collection_end:
            issue("effective_to", "collection_period", "Effective end must fall in the selected collection year")

    funding = str(template.get("funding_model") or "")
    programme = str(template.get("programme_type") or "")
    standard = str(template.get("standard_code") or "")
    context = {"year": year, "start_date": start if valid_start else None,
               "funding_model": funding or None, "programme_type": programme or None}
    if year:
        for path, domain, code in (("funding_model", "funding_model", funding),
                                   ("programme_type", "programme_type", programme)):
            if code:
                option = code_status(domain, code, **context)
                if not option or not option["selectable"]:
                    issue(path, "invalid_code", (option or {}).get("reason") or "Official code is not applicable")
        sof = str(template.get("source_of_funding") or "")
        if sof:
            option = code_status("fam_code", sof, fam_type="SOF", **context)
            if not option or not option["selectable"]:
                issue("source_of_funding", "invalid_code", (option or {}).get("reason") or "SOF code is not applicable")
            if funding == "36" and sof != "105":
                issue("source_of_funding", "LearnDelFAMType_09", "FM36 apprenticeship aims require SOF 105")
    if funding and programme and (funding, programme) != ("36", "25"):
        issue("programme_type", "phase_2b_scope", "Publication currently supports FM36 and Programme Type 25")

    programme_aim = template.get("programme_aim")
    components = template.get("component_aims")
    if programme_aim is not None and not isinstance(programme_aim, dict):
        issue("programme_aim", "invalid_shape", "Programme aim must be an object")
        programme_aim = None
    if components is not None and not isinstance(components, list):
        issue("component_aims", "invalid_shape", "Component aims must be an array")
        components = None
    if components is not None and not all(isinstance(row, dict) for row in components):
        issue("component_aims", "invalid_shape", "Every component aim must be an object")
        components = None
    if programme_aim is not None:
        _check_aim(programme_aim, "programme_aim", "1", context, standard, end if valid_end else "", issue)
    references = {str(programme_aim.get('learn_aim_ref') or '').upper()} if programme_aim else set()
    ids = set()
    for index, aim in enumerate(components or []):
        path = f"component_aims.{index}"
        _check_aim(aim, path, "3", context, standard, end if valid_end else "", issue)
        reference = str(aim.get("learn_aim_ref") or "").upper()
        if reference in references and reference:
            issue(path + ".learn_aim_ref", "duplicate_aim", "This learning aim already appears in the template")
        references.add(reference)
        aim_id = aim.get("id")
        if aim_id and aim_id in ids:
            issue(path + ".id", "duplicate_aim_id", "Aim identifiers must be unique within a template")
        if aim_id:
            ids.add(aim_id)

    monitoring = template.get("delivery_monitoring_defaults") or []
    if not isinstance(monitoring, list) or not all(isinstance(row, dict) for row in monitoring):
        issue("delivery_monitoring_defaults", "invalid_shape", "Monitoring defaults must be an array of objects")
        monitoring = []
    if len(monitoring) > 6:
        issue("delivery_monitoring_defaults", "max_occurs", "At most six LDM defaults may be configured")
    seen_monitoring = set()
    for index, row in enumerate(monitoring):
        path = f"delivery_monitoring_defaults.{index}"
        for key in sorted(set(row) - MONITORING_FIELDS):
            issue(path + "." + key, "not_template_data", "This is not a monitoring template field")
        if row.get("type") != "LDM":
            issue(path + ".type", "not_applicable", "Only applicable LDM codes may be programme-wide defaults")
        code = str(row.get("code") or "")
        required(path + ".code", code)
        scope = row.get("scope")
        if scope not in {"programme", "components", "all_aims"}:
            issue(path + ".scope", "invalid_scope", "Choose programme, components or all aims")
        if code and (code != "356" or scope != "programme"):
            issue(path + ".code", "LearnDelFAMType_68",
                  "This phase permits only LDM 356 on the FM36 programme aim; other LDM defaults need eligibility rules")
        required(path + ".initiative_evidence", row.get("initiative_evidence"))
        if year and code:
            option = code_status("fam_code", code, fam_type="LDM", **context)
            if not option or not option["selectable"]:
                issue(path + ".code", "invalid_code", (option or {}).get("reason") or "LDM code is not applicable")
        key = (code, scope)
        if code and key in seen_monitoring:
            issue(path + ".code", "duplicate_monitoring", "This monitoring default is already present for the scope")
        seen_monitoring.add(key)
    return {"stage": stage, "collection_year": year or None, "issues": issues,
            "publishable": stage == "publish" and not any(row["severity"] == "error" for row in issues),
            "rule_coverage": "phase_2b_template_scope"}


def _valid_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _check_aim(aim: dict, path: str, expected_type: str, context: dict, standard: str,
               end: str, issue) -> None:
    for key in sorted(set(aim) - AIM_FIELDS):
        issue(path + "." + key, "not_template_data", "Learner-specific or unrecognised aim fields cannot be template defaults")
    aim_type = str(aim.get("aim_type") or "")
    reference = str(aim.get("learn_aim_ref") or "")
    if not aim_type:
        issue(path + ".aim_type", "required", "Aim type is required", missing=True)
    elif aim_type != expected_type:
        issue(path + ".aim_type", "invalid_aim_type", f"This section requires Aim Type {expected_type}")
    if not reference:
        issue(path + ".learn_aim_ref", "required", "Choose a published LARS learning aim", missing=True)
    if "english_maths_component" in aim and type(aim["english_maths_component"]) is not bool:
        issue(path + ".english_maths_component", "invalid_boolean", "Use a true or false value")
    if expected_type == "1" and aim.get("english_maths_component") is True:
        issue(path + ".english_maths_component", "not_applicable", "The programme aim is not an English/maths component")
    if context["year"] and context["start_date"]:
        identity = {"aim_type": aim_type, "learn_aim_ref": reference,
                    "funding_model": context["funding_model"], "programme_type": context["programme_type"],
                    "standard_code": standard}
        for check_date in (context["start_date"], end):
            if not check_date or not _valid_date(check_date):
                continue
            for error in aim_reference_issues(identity, start_date=check_date):
                issue(path + "." + error["path"], error["code"], error["message"])
    fam = aim.get("fam_defaults") or []
    if not isinstance(fam, list) or not all(isinstance(row, dict) for row in fam):
        issue(path + ".fam_defaults", "invalid_shape", "FAM defaults must be an array of objects")
        return
    seen = set()
    for index, row in enumerate(fam):
        fam_path = f"{path}.fam_defaults.{index}"
        for key in sorted(set(row) - FAM_FIELDS):
            issue(fam_path + "." + key, "not_template_data", "Dates and learner-specific FAM values belong on the learner aim")
        kind, code = str(row.get("type") or ""), str(row.get("code") or "")
        if not code:
            issue(fam_path + ".code", "required", "Choose an ACT code", missing=True)
        if kind != "ACT":
            issue(fam_path + ".type", "not_applicable", "Only ACT is an aim-level default in this phase")
        if expected_type == "3" and aim.get("english_maths_component") is not True:
            issue(fam_path + ".type", "not_applicable", "ACT defaults apply only to English/maths components")
        if context["year"] and code:
            option = code_status("fam_code", code, fam_type="ACT", **context)
            if not option or not option["selectable"]:
                issue(fam_path + ".code", "invalid_code", (option or {}).get("reason") or "ACT code is not applicable")
        if context["start_date"] and context["start_date"] >= "2026-08-01" and code and code != "1":
            issue(fam_path + ".code", "new_start_code", "New apprenticeship starts use ACT1")
        if kind in seen:
            issue(fam_path + ".type", "duplicate_fam", "Only one ACT default may be set per aim")
        seen.add(kind)
    if context["funding_model"] == "36" and context["programme_type"] == "25":
        needs_act = expected_type == "1" or aim.get("english_maths_component") is True
        if needs_act and not any(row.get("type") == "ACT" for row in fam):
            issue(path + ".fam_defaults", "required_act", "Add the applicable ACT default", missing=True)


def publication_snapshot(template: dict) -> tuple[dict, str]:
    """Canonical reporting defaults. DB row IDs and client editor IDs are excluded."""
    result = validate_template(template, stage="publish")
    if not result["publishable"]:
        raise ValueError("Template has publication errors")
    snapshot = {key: deepcopy(template[key]) for key in sorted(TOP_LEVEL) if key in template and key not in {'programme_aim', 'component_aims', 'delivery_monitoring_defaults'}}
    snapshot['effective_to'] = snapshot.get('effective_to') or None

    def aim_value(aim: dict) -> dict:
        return {
            'aim_type': str(aim['aim_type']),
            'learn_aim_ref': str(aim['learn_aim_ref']),
            'english_maths_component': aim.get('english_maths_component') is True,
            'fam_defaults': sorted(deepcopy(aim.get('fam_defaults') or []), key=lambda row: (row['type'], row['code'])),
        }

    snapshot['programme_aim'] = aim_value(template['programme_aim'])
    snapshot['component_aims'] = [aim_value(row) for row in template['component_aims']]
    snapshot['delivery_monitoring_defaults'] = sorted(
        deepcopy(template.get('delivery_monitoring_defaults') or []),
        key=lambda row: (row['scope'], row['type'], row['code']),
    )
    canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return snapshot, hashlib.sha256(canonical.encode("utf-8")).hexdigest()
