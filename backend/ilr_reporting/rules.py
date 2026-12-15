"""Pure 2026/27 ILR draft and submission preflight rules for aim records.

The pinned DfE validation CSV remains the full rule inventory. This module
implements the Phase 2A subset; unimplemented rules are reported in the API
contract and must be closed before provider export is enabled.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from .catalogue import code_status, release
from .lars import aim_status, standard_status


def aim_reference_issues(record: dict, *, start_date: str, previously_reported: bool = False) -> list[dict]:
    """Shared programme/component and LARS checks for learner aims and templates."""
    issues = []
    funding = str(record.get("funding_model") or "")
    programme = str(record.get("programme_type") or "")
    aim_type = str(record.get("aim_type") or "")
    reference = str(record.get("learn_aim_ref") or "")
    standard_code = str(record.get("standard_code") or "")

    def add(path: str, code: str, message: str) -> None:
        issues.append({"path": path, "code": code, "message": message, "severity": "error"})

    if funding == "36" and programme == "25":
        if standard_code and start_date:
            try:
                standard = standard_status(standard_code, start_date=start_date,
                                           previously_reported=previously_reported)
                if not standard["valid"]:
                    add("standard_code", "lars_standard", standard["reason"])
            except ValueError:
                pass  # The caller reports malformed dates.
        if aim_type == "1" and reference and reference != "ZPROG001":
            add("learn_aim_ref", "programme_aim_ref", "The apprenticeship programme aim uses ZPROG001")
        if aim_type == "3" and reference == "ZPROG001":
            add("learn_aim_ref", "component_aim_ref", "A component needs its own LARS learning aim")
    if reference and start_date and funding:
        try:
            lars = aim_status(reference, funding_model=funding, start_date=start_date,
                              previously_reported=previously_reported,
                              programme_type=programme,
                              restart=any(isinstance(row, dict) and row.get("type") == "RES"
                                          and str(row.get("code")) == "1" for row in record.get("fam_records") or []),
                              actual_end_date=str(record.get("actual_end_date") or ""))
            if not lars["valid"]:
                add("learn_aim_ref", "lars_applicability", lars["reason"])
        except ValueError:
            pass
    return issues


def validate_aim(record: dict, *, stage: str = "draft") -> dict:
    if stage not in {"draft", "submission"}:
        raise ValueError("stage must be draft or submission")
    year = str(record.get("collection_year") or "2026-27")
    release(year)
    issues: list[dict] = []
    requiredness: dict[str, str] = {}
    aim_type = str(record.get("aim_type") or "")
    funding = str(record.get("funding_model") or "")
    programme = str(record.get("programme_type") or "")
    start = record.get("start_date") or ""
    status = str(record.get("completion_status") or "")
    historical = record.get("previously_reported") is True
    prescribed_he = record.get("prescribed_he") is True
    is_fm36 = funding == "36" and programme == "25"
    is_programme = aim_type == "1"
    is_component = aim_type == "3"

    def add(path: str, code: str, message: str, *, conditional: bool = False, warning: bool = False) -> None:
        issues.append({"path": path, "code": code, "message": message,
                       "severity": "warning" if warning or (stage == "draft" and conditional) else "error"})

    def required(path: str, condition: bool = True) -> None:
        requiredness[path] = "required" if condition else "not_applicable"
        if condition and record.get(path) in (None, ""):
            add(path, "required", "Required for a submission-ready aim", conditional=True)

    for field in ("aim_type", "funding_model", "learn_aim_ref", "start_date", "planned_end_date", "completion_status"):
        required(field)
    required("programme_type", aim_type in {"1", "3"})
    required("standard_code", is_fm36 and aim_type in {"1", "3"})
    required("actual_end_date", status in {"2", "3", "6"})
    required("outcome", status in {"2", "3", "6"})
    required("withdrawal_reason", status == "3")
    required("achievement_date", is_fm36 and is_programme and status == "2" and str(record.get("outcome") or "") == "1")
    # SOF is represented as a FAM child in XML; expose its requiredness to the
    # learner aim summary without creating a second source of truth.
    requiredness["source_of_funding"] = "required" if funding == "36" else "unclassified"

    context = {"year": year, "start_date": start or None, "funding_model": funding or None,
               "programme_type": programme or None, "aim_type": aim_type or None,
               "completion_status": status or None,
               "outcome": str(record.get("outcome") or "__not_returned__"),
               "learn_aim_ref": str(record.get("learn_aim_ref") or ""),
               "prescribed_he": prescribed_he}
    fields = {"aim_type": "aim_type", "funding_model": "funding_model",
              "programme_type": "programme_type", "completion_status": "completion_status",
              "outcome": "outcome", "withdrawal_reason": "withdrawal_reason",
              "outcome_grade": "outcome_grade"}
    for path, domain in fields.items():
        value = str(record.get(path) or "")
        if value:
            try:
                option = code_status(domain, value, **context)
            except ValueError:
                add(path, "invalid_date", "Start date is not a valid ISO date")
                break
            if option is None or not option["selectable"]:
                rule = "invalid_code"
                if path == "outcome_grade":
                    if context["outcome"] in {"__not_returned__", "8"}:
                        rule = "OutGrade_04"
                    elif context["outcome"] == "1" and value in {"FL", "U", "N", "X", "Y"}:
                        rule = "OutGrade_05"
                    elif context["outcome"] == "3" and value not in {"FL", "U", "N", "X", "Y"}:
                        rule = "OutGrade_06"
                elif path == "withdrawal_reason" and value == "48" and context["learn_aim_ref"] != "ZWRKX002":
                    rule = "WithdrawReason_06"
                add(path, rule, (option or {}).get("reason") or "Code is invalid in this context")
    for field in ("start_date", "planned_end_date", "actual_end_date", "achievement_date"):
        if record.get(field):
            try:
                date.fromisoformat(str(record[field]))
            except ValueError:
                add(field, "invalid_date", "Use a valid YYYY-MM-DD date")
    if start and record.get("planned_end_date") and str(record["planned_end_date"]) < start:
        add("planned_end_date", "date_order", "Planned end must be after the learning start")
    if status == "1" and record.get("outcome") and not is_fm36:
        add("outcome", "CompStatus_05", "Continuing aims must not return an outcome")
    if status in {"3", "6"} and str(record.get("outcome") or "") in {"1", "8"}:
        add("outcome", "CompStatus_06", "Withdrawal or break cannot have achieved or pending outcome")
    if str(record.get("outcome") or "") == "8" and status != "2" and not (is_fm36 and is_programme):
        add("completion_status", "Outcome_09", "Pending outcome requires completion status 2")
    if status != "3" and record.get("withdrawal_reason"):
        add("withdrawal_reason", "not_applicable", "Withdrawal reason is only returned for status 3")
    if aim_type in {"4", "5"} and record.get("programme_type"):
        add("programme_type", "not_applicable", "This aim type does not carry a programme type")
    if record.get("achievement_date") and (not is_fm36 or not is_programme):
        add("achievement_date", "AchDate_14", "Apprenticeship achievement date belongs on the programme aim")
    issues.extend(aim_reference_issues(record, start_date=str(start), previously_reported=historical))

    financial = record.get("financial_records") or []
    hours = record.get("hours_records") or []
    fam = record.get("fam_records") or []
    if not all(isinstance(group, list) for group in (financial, hours, fam)):
        raise ValueError("Child records must be arrays")
    if not all(isinstance(row, dict) for group in (financial, hours, fam) for row in group):
        raise ValueError("Each child record must be an object")
    for index, row in enumerate(financial):
        path = f"financial_records.{index}"
        if row.get("reported") and row.get("original_type") and row["original_type"] != row.get("type"):
            add(path + ".type", "correction_required", "A reported financial type needs an authorised correction revision")
        if not is_fm36 or not is_programme:
            add(path, "not_applicable", "Financial records belong on funded apprenticeship programme aims")
        kind, code = str(row.get("type") or ""), str(row.get("code") or "")
        if not kind or not code or not row.get("date") or row.get("amount") in (None, ""):
            add(path, "incomplete", "Financial type, code, date and amount are required", conditional=True)
        if kind and not (code_status("financial_type", kind, **context) or {}).get("selectable"):
            add(path + ".type", "invalid_code", "Unsupported financial type")
        if code and not (code_status("financial_code", code, financial_type=kind, **context) or {}).get("selectable"):
            add(path + ".code", "AFinType_02", "Code is not valid for the selected financial type")
        if row.get("date"):
            try:
                date.fromisoformat(str(row["date"]))
            except ValueError:
                add(path + ".date", "invalid_date", "Use a valid YYYY-MM-DD date")
        if row.get("amount") not in (None, ""):
            try:
                amount = Decimal(str(row["amount"]))
                if not amount.is_finite() or amount != amount.to_integral_value() or amount < 0:
                    raise InvalidOperation
                if kind == "RIP" and code == "1" and not (Decimal(5) <= amount <= Decimal(18000)):
                    add(path + ".amount", "AFinType_15_16", "RIP1 must be between £5 and £18,000")
            except (InvalidOperation, ValueError):
                add(path + ".amount", "invalid_amount", "Enter a non-negative whole-pound amount")
    price_rows = [r for r in financial if r.get("type") == "TNP"]
    for index, row in enumerate(price_rows):
        if row.get("date") and str(row["date"]) < start:
            add(f"financial_records.{index}.date", "price_before_start", "Negotiated price effective date cannot precede programme start")
    if is_fm36 and is_programme:
        if not any(r.get('date') == start for r in price_rows):
            add("financial_records", "AFinType_13", "A TNP price record must apply from programme start", conditional=True)
        if not any(str(r.get('code')) in {'2', '4'} for r in price_rows):
            add("financial_records", "AFinType_10", "An assessment price TNP2 or TNP4 should be recorded",
                conditional=True, warning=True)
        if not historical and not any(str(r.get('code')) == '1' and r.get('date') == start for r in price_rows):
            add('financial_records', 'initial_training_price', 'Review the initial learner-specific TNP1 training price', conditional=True)
        if not historical and not any(str(r.get('code')) == '2' and r.get('date') == start for r in price_rows):
            add('financial_records', 'initial_assessment_price', 'Review the initial learner-specific TNP2 assessment price', conditional=True)
    if any(str(r.get("code")) in {"3", "4"} for r in price_rows):
        first_residual = min(str(r.get("date") or "9999") for r in price_rows if str(r.get("code")) in {"3", "4"})
        for index, row in enumerate(financial):
            if row.get("type") == "TNP" and str(row.get("code")) in {"1", "2"} and str(row.get("date") or "") > first_residual:
                add(f"financial_records.{index}.code", "residual_price_sequence", "Later price records must remain residual")
    if any(r.get("type") == "PMR" and str(r.get("code")) == "2" for r in financial) and not any(str(r.get("code")) in {"2", "4"} for r in price_rows):
        add("financial_records", "AFinType_07", "Assessment payment needs an assessment price record")
    if any(r.get("type") == "PMR" and str(r.get("code")) == "1" for r in financial) and not any(str(r.get("code")) in {"1", "3"} for r in price_rows):
        add("financial_records", "training_payment_price", "Training payment needs a training price record")

    if len(hours) > 3:
        add("hours_records", "max_occurs", "An aim can have at most three hours records")
    seen_hours = set()
    for index, row in enumerate(hours):
        path = f"hours_records.{index}"
        if row.get("reported") and row.get("original_type") and row["original_type"] != row.get("type"):
            add(path + ".type", "correction_required", "A reported hours type needs an authorised correction revision")
        kind, code = str(row.get("type") or ""), str(row.get("code") or "")
        if not is_fm36 or not is_programme:
            add(path, "not_applicable", "Apprenticeship hours belong on the programme aim")
        if not kind or not code or row.get("amount") in (None, ""):
            add(path, "incomplete", "Hours type, code and whole-hour amount are required", conditional=True)
        if kind and not (code_status("hours_type", kind, **context) or {}).get("selectable"):
            add(path + ".type", "invalid_code", "Unknown hours type")
        if code and not (code_status("hours_code", code, hours_type=kind, **context) or {}).get("selectable"):
            add(path + ".code", "invalid_code", "Hours code does not apply to this aim")
        key = (kind, code)
        if kind and code and key in seen_hours:
            add(path + ".code", "HRSType_18", "Each hours code can occur only once per aim")
        seen_hours.add(key)
        if row.get("amount") not in (None, ""):
            try:
                amount = Decimal(str(row["amount"]))
                if not amount.is_finite() or amount != amount.to_integral_value() or amount < 0:
                    raise InvalidOperation
                if is_fm36 and code == "1" and start >= "2025-08-01" and not any(r.get("type") == "RES" for r in fam) and amount < 187:
                    add(path + ".amount", "HRSAmount_03", "Planned OTJ hours for this start must be at least 187")
            except (InvalidOperation, ValueError):
                add(path + ".amount", "invalid_amount", "Enter non-negative whole hours")
    if is_fm36 and is_programme and stage == "submission":
        if start >= "2019-08-01" and not any(str(r.get("code")) == "1" for r in hours):
            add("hours_records", "HRSType_01", "Planned OTJ hours must be returned")
        if status == '2' and start >= '2019-08-01' and not any(r.get('type') == 'RES' for r in fam) and not any(
                r.get('type') == 'HRS' and str(r.get('code')) == '3' for r in hours):
            add('hours_records', 'HRSType_08', 'Actual OTJ hours must be returned at completion')
        if status == '3' and start >= '2022-08-01' and not any(
                r.get('type') == 'HRS' and str(r.get('code')) == '3' for r in hours):
            add('hours_records', 'HRSType_09', 'Actual OTJ hours must be returned at withdrawal')

    counts: dict[str, int] = {}
    for index, row in enumerate(fam):
        path = f"fam_records.{index}"
        if row.get("reported") and row.get("original_type") and row["original_type"] != row.get("type"):
            add(path + ".type", "correction_required", "A reported FAM type needs an authorised correction revision")
        kind, code = str(row.get("type") or ""), str(row.get("code") or "")
        counts[kind] = counts.get(kind, 0) + 1
        if not kind or not code:
            add(path, "incomplete", "FAM type and code are required", conditional=True)
        if kind and not (code_status("fam_type", kind, **context) or {}).get("selectable"):
            add(path + ".type", "invalid_code", "FAM type does not apply to this aim")
        if code and not (code_status("fam_code", code, fam_type=kind, **context) or {}).get("selectable"):
            add(path + ".code", "invalid_code", "FAM code is invalid for this type/date")
        if kind in {"ACT", "LSF"}:
            if not row.get("date_from"):
                add(path + ".date_from", "required", "Date applies from is required", conditional=True)
        if kind == "LSF" and not row.get("date_to"):
            add(path + ".date_to", "required", "Learning support needs a date-to", conditional=True)
        for field in ("date_from", "date_to"):
            if row.get(field):
                try:
                    date.fromisoformat(str(row[field]))
                except ValueError:
                    add(path + "." + field, "invalid_date", "Use a valid YYYY-MM-DD date")
        if row.get("date_from") and row.get("date_to") and str(row["date_to"]) < str(row["date_from"]):
            add(path + ".date_to", "date_order", "Date-to cannot precede date-from")
    for kind, limit in (("SOF", 1), ("RES", 1), ("EEF", 1), ("LDM", 6)):
        if counts.get(kind, 0) > limit:
            add("fam_records", "max_occurs", f"{kind} allows at most {limit} record(s)")
    if funding == "36" and stage == "submission":
        sof_rows = [row for row in fam if row.get("type") == "SOF"]
        if not sof_rows:
            add("fam_records.SOF", "LearnDelFAMType_01", "A source of funding record is required on each aim")
        elif any(str(row.get("code") or "") != "105" for row in sof_rows):
            add("fam_records.SOF", "LearnDelFAMType_09", "FM36 apprenticeship aims require SOF 105")
    act_rows = sorted((r for r in fam if r.get("type") == "ACT"), key=lambda r: str(r.get("date_from") or ""))
    act_required = is_fm36 and (is_programme or (is_component and record.get("english_maths_component") is True))
    requiredness["fam_records.ACT"] = "required" if act_required else "not_applicable"
    if act_required and not act_rows and stage == "submission":
        add("fam_records.ACT", "required", "ACT is required on programme and English/maths aims")
    if act_rows and not act_required:
        add("fam_records.ACT", "not_applicable", "ACT does not apply to this aim")
    for index, row in enumerate(act_rows):
        if index == 0:
            if start and row.get("date_from") != start:
                add("fam_records.ACT", "initial_date", "First ACT date-from must equal aim start")
            if start >= "2026-08-01" and not historical and str(row.get("code")) != "1":
                add("fam_records.ACT", "new_start_code", "New apprenticeship starts use ACT1")
        else:
            prior = act_rows[index - 1]
            try:
                if date.fromisoformat(str(prior.get("date_to"))) + timedelta(days=1) != date.fromisoformat(str(row.get("date_from"))):
                    add("fam_records.ACT", "act_transition", "ACT periods must meet without gap or overlap")
            except (TypeError, ValueError):
                add("fam_records.ACT", "act_transition", "Previous ACT needs a date-to before a new period")
        if row.get("date_to") and index == len(act_rows) - 1 and not record.get("actual_end_date"):
            add("fam_records.ACT", "date_to_not_applicable", "Current ACT stays open until another ACT or actual end")
    if act_rows and record.get("actual_end_date"):
        if not act_rows[-1].get("date_to"):
            add("fam_records.ACT", "closing_date", "Final ACT date-to is needed at the aim actual end", conditional=True)
        elif act_rows[-1]["date_to"] != record["actual_end_date"]:
            add("fam_records.ACT", "closing_date", "Final ACT date-to must match the aim actual end")

    preflight_passed = stage == "submission" and not any(i["severity"] == "error" for i in issues)
    return {"collection_year": year, "stage": stage, "requiredness": requiredness,
            "issues": issues, "phase_2a_preflight_passed": preflight_passed,
            "submission_ready": False, "rule_coverage": "phase_2a_subset"}
