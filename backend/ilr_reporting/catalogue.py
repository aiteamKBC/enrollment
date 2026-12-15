"""Read-only, year-versioned code options shared by APIs and validators."""
from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).parent / "data"
SUPPORTED_YEARS = {"2026-27": DATA / "catalogue_2026_27.json"}
DEPENDENT = {"financial_code": "financial_type", "hours_code": "hours_type", "fam_code": "fam_type"}
FUNDING_PROGRAMMES = {
    "25": {"30", "31"}, "36": {"25"}, "37": {"32"},
    "38": {"33"}, "39": {"34"}, "35": {"33"},
}


@lru_cache(maxsize=4)
def release(year: str) -> dict:
    try:
        path = SUPPORTED_YEARS[year]
    except KeyError as exc:
        raise ValueError(f"Unsupported ILR collection year: {year}") from exc
    return json.loads(path.read_text(encoding="utf-8"))


def _in_date(option: dict, start_date: str | None) -> bool:
    if not start_date:
        return True
    value = date.fromisoformat(start_date)
    return ((not option["valid_from"] or value >= date.fromisoformat(option["valid_from"]))
            and (not option["valid_to"] or value <= date.fromisoformat(option["valid_to"])))


def options(
    field: str, *, year: str, start_date: str | None = None, funding_model: str | None = None,
    programme_type: str | None = None, aim_type: str | None = None, completion_status: str | None = None,
    outcome: str | None = None, learn_aim_ref: str | None = None,
    financial_type: str | None = None, hours_type: str | None = None, fam_type: str | None = None,
    prescribed_he: bool = False, existing_code: str | None = None,
    template_default: bool = False, learner_child_record: bool = False,
    english_maths_component: bool = False,
) -> list[dict]:
    catalogue = release(year)
    if field not in catalogue["domains"]:
        raise ValueError(f"Unknown ILR reference field: {field}")
    parent_code = {"financial_code": financial_type, "hours_code": hours_type, "fam_code": fam_type}.get(field)
    result = []
    found_existing = False
    for item in catalogue["domains"][field]:
        if field in DEPENDENT and item.get("parent") != parent_code:
            continue
        reason = None
        if not _in_date(item, start_date):
            reason = "Outside the code's effective dates"
        elif field == "aim_type" and funding_model == "36" and item["code"] not in {"1", "3"}:
            reason = "Not an apprenticeship programme or component aim"
        elif field == "programme_type" and funding_model in FUNDING_PROGRAMMES and item["code"] not in FUNDING_PROGRAMMES[funding_model]:
            reason = "Not applicable to the selected funding model"
        elif field == "programme_type" and aim_type in {"4", "5"}:
            reason = "This aim type does not carry a programme type"
        elif field == "outcome" and completion_status == "1":
            reason = "Continuing aims do not return an outcome"
        elif field == "outcome" and completion_status in {"3", "6"} and item["code"] in {"1", "8"}:
            reason = "Withdrawal and agreed breaks cannot have this outcome"
        elif field == "outcome_grade" and (completion_status == "1" or outcome in {"__not_returned__", "8"}):
            reason = "OutGrade_04: an outcome grade is not returned when the outcome is absent or pending"
        elif field == "outcome_grade" and outcome == "3" and item["code"] not in {"FL", "U", "N", "X", "Y"}:
            reason = "OutGrade_06: no achievement permits only FL, U, N, X or Y"
        elif field == "outcome_grade" and outcome == "1" and item["code"] in {"FL", "U", "N", "X", "Y"}:
            reason = "OutGrade_05: these grades cannot accompany an achieved outcome"
        elif field == "withdrawal_reason" and completion_status and completion_status != "3":
            reason = "Withdrawal reason applies only to withdrawn aims"
        elif field == "withdrawal_reason" and item["code"] == "48" and learn_aim_ref is not None and learn_aim_ref != "ZWRKX002":
            reason = "WithdrawReason_06: code 48 is only for an industry placement aim"
        elif field == "financial_type" and funding_model and (funding_model != "36" or aim_type not in {None, "1"}):
            reason = "Financial records belong on funded apprenticeship programme aims"
        elif field == "hours_type" and funding_model and (funding_model != "36" or aim_type not in {None, "1"}):
            reason = "Apprenticeship hours belong on the programme aim"
        elif field == "hours_code" and funding_model == "36" and item["code"] not in {"1", "3", "4"}:
            reason = "Not an apprenticeship hours code"
        elif field == "withdrawal_reason" and item["code"] in {"42", "45"} and not prescribed_he:
            reason = "Only applicable to prescribed HE aims"
        elif field == "outcome" and item["code"] == "2" and not prescribed_he:
            reason = "Partial achievement is only applicable to prescribed HE aims"
        elif field == "fam_type" and funding_model == "36" and item["code"] not in {"SOF", "EEF", "RES", "LSF", "LDM", "DAM", "ACT", "EVI"}:
            reason = "Not in the funded apprenticeship FAM set"
        elif field == "fam_type" and learner_child_record and item["code"] not in {"SOF", "ACT", "RES", "EEF", "LSF", "LDM"}:
            reason = "This FAM type is not in the current learner editor scope"
        elif field == "fam_type" and learner_child_record and item["code"] == "ACT" and aim_type == "3" and not english_maths_component:
            reason = "ACT applies to the programme aim or English/maths components"
        elif field == "fam_code" and fam_type == "ACT" and funding_model and funding_model != "36":
            reason = "ACT is collected for funded apprenticeships"
        elif field == "fam_code" and fam_type == "SOF" and funding_model == "36" and item["code"] != "105":
            reason = "FM36 apprenticeship aims require SOF 105 (LearnDelFAMType_09)"
        elif field == "fam_code" and template_default and fam_type == "LDM" and item["code"] != "356":
            reason = "Only LDM 356 is a supported programme default in this phase"
        elif field == "fam_code" and template_default and fam_type == "ACT" and start_date and start_date >= "2026-08-01" and item["code"] != "1":
            reason = "New apprenticeship starts use ACT1"
        selectable = reason is None
        if item["code"] == existing_code:
            found_existing = True
        if selectable or item["code"] == existing_code:
            result.append({**item, "selectable": selectable, "reason": reason})
    if existing_code and not found_existing:
        result.append({"code": existing_code, "label": f"Historical code {existing_code}",
                       "valid_from": None, "valid_to": None, "source": None, "parent": parent_code,
                       "selectable": False, "reason": "Not present in the selected year's official catalogue"})
    return result


def code_status(field: str, code: str, **context) -> dict | None:
    return next((item for item in options(field, existing_code=code, **context) if item["code"] == code), None)
