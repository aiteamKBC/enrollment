"""Admin management of dated ILR employment snapshots in the existing draft JSON."""
import json
from datetime import date

from django.db import DatabaseError, transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect

from .auth import enrolment_login_required
from .employment_status_history import (
    HISTORY_KEY, SNAPSHOT_KEYS, STATUS_CODES, append_record, display_records,
    onboarding_record, replace_record, validate_staff_record,
)
from .extended_ilr import KINDS
from .models import ExtendedIlr
from .ilr_effective_dates import EMPLOYMENT_FIRST_SAVED_KEY, employment_first_saved_date
from .wizard_steps import read_ilr_details


def _validate_monitoring(details):
    """Keep staff changes aligned with the learner step and 2026-27 monitoring."""
    status = details["employmentStatus"]
    if status == "Not known / not provided":
        return
    if details.get("fullTimeEducation") not in (True, False):
        raise ValueError("Choose whether the learner was in full-time education.")
    benefit = str(details.get("stateBenefits") or "")
    if benefit not in {"None", "Jobseeker’s Allowance (JSA)",
                       "Employment and Support Allowance – Work Related Activity Group (ESA WRAG)",
                       "Universal Credit", "Another state benefit"}:
        raise ValueError("Choose a valid state benefit.")
    if benefit != "None" and details.get("benefitClaimBasis") not in {"In my own right", "As part a joint claim"}:
        raise ValueError("Choose the benefit claim basis.")
    if status == "In paid employment":
        try:
            date.fromisoformat(str(details.get("employmentStartDate") or ""))
        except ValueError:
            raise ValueError("Enter a valid employment start date.")
        if not str(details.get("jobTitle") or "").strip():
            raise ValueError("Enter the job title.")
        if details.get("selfEmployed") not in (True, False):
            raise ValueError("Choose whether the learner is self-employed.")
        hours = str(details.get("workingHoursPerWeek") or "")
        try:
            valid_hours = 0 < float(hours) <= 168 and len(hours.partition(".")[2]) <= 2
        except ValueError:
            valid_hours = False
        if not valid_hours:
            raise ValueError("Enter valid working hours per week (more than 0 and at most 168).")
    elif status.startswith("Not in paid employment"):
        if details.get("lengthOfUnemployment") not in {
            "Learner has been unemployed for less than 6 months",
            "Learner has been unemployed for 6-11 months",
            "Learner has been unemployed for 12-23 months",
            "Learner has been unemployed for 24-35 months",
            "Learner has been unemployed for 36 months or more",
        }:
            raise ValueError("Choose the length of unemployment.")
        if details.get("volunteers") not in (True, False):
            raise ValueError("Choose whether the learner volunteers.")


def _admin(request):
    account = getattr(request, "login_account", None)
    if account is not None:
        return account.role == "admin" and account.subject_type == "staff" and account.is_active
    return bool(getattr(getattr(request, "user", None), "is_superuser", False))


def _response(row, onboarding):
    history = (row.wizard_draft or {}).get(HISTORY_KEY) if row else []
    first_saved = employment_first_saved_date((row.wizard_draft or {}).get(EMPLOYMENT_FIRST_SAVED_KEY)) if row else ""
    return {"records": display_records(history, onboarding, initial_date=first_saved), "canEdit": True}


@enrolment_login_required
@csrf_protect
def employment_status_records(request, kind, learner_id):
    if request.method not in {"GET", "POST", "PATCH"}:
        return JsonResponse({"error": "Method not allowed."}, status=405)
    if not _admin(request):
        return JsonResponse({"error": "Administrators only."}, status=403)
    model = KINDS.get(kind)
    if model is None:
        return JsonResponse({"error": "Unknown learner kind."}, status=400)
    try:
        learner = model.objects.filter(pk=learner_id).first()
        if learner is None:
            return JsonResponse({"error": "Learner not found."}, status=404)
        onboarding = read_ilr_details(kind, learner_id) or {}
        if request.method == "GET":
            row = ExtendedIlr.objects.filter(learner_kind=kind, learner_id=learner_id).first()
            return JsonResponse(_response(row, onboarding))
        if len(request.body) > 16384:
            return JsonResponse({"error": "Payload too large."}, status=413)
        try:
            payload = json.loads(request.body)
            if not isinstance(payload, dict):
                raise ValueError("Invalid record.")
            values = payload.get("record")
            if not isinstance(values, dict):
                raise ValueError("An employment status record is required.")
            status = str(values.get("employmentStatus") or "").strip()
            if status not in STATUS_CODES:
                raise ValueError("Choose a valid employment status.")
            applies = str(values.get("dateStatusApplies") or "").strip()
            if not applies or date.fromisoformat(applies).isoformat() != applies:
                raise ValueError("Enter a valid Date Employment Status Applies.")
            previous_date = str(payload.get("previousDate") or "").strip()
            if request.method == "PATCH" and "previousDate" not in payload:
                raise ValueError("Select the record to edit.")
            if request.method == "POST" and "previousDate" in payload:
                raise ValueError("Use Edit to change an existing record.")
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            return JsonResponse({"error": str(exc)}, status=400)

        with transaction.atomic(using="enrolment"):
            # Lock the learner as well as the draft row: the wizard uses this
            # same learner lock, including before an ExtendedIlr row exists.
            learner = model.objects.select_for_update().get(pk=learner_id)
            onboarding = read_ilr_details(kind, learner_id) or {}
            row = ExtendedIlr.objects.select_for_update().filter(
                learner_kind=kind, learner_id=learner_id).first()
            draft = dict(row.wizard_draft or {}) if row else {}
            history = list(draft.get(HISTORY_KEY) or [])
            initial = onboarding_record(onboarding, employment_first_saved_date(
                draft.get(EMPLOYMENT_FIRST_SAVED_KEY))) if not history else None
            if not history and onboarding and onboarding.get("employmentStatus"):
                if request.method == "POST" and initial is None:
                    return JsonResponse({"error": "Set the onboarding status effective date with Edit before adding another record."}, status=400)
                if request.method == "POST" and applies <= initial["dateStatusApplies"]:
                    return JsonResponse({"error": "Choose a date after the initial onboarding employment status."}, status=400)
                if previous_date:
                    return JsonResponse({"error": "The initial status has no effective date yet. Refresh and try again."}, status=409)
            elif request.method == "PATCH" and not previous_date:
                return JsonResponse({"error": "The initial status has already been dated. Refresh and try again."}, status=409)

            previous = next((item for item in history if isinstance(item, dict)
                             and item.get("dateStatusApplies") == previous_date), None)
            if request.method == "PATCH" and previous_date and previous is None:
                return JsonResponse({"error": "The record has changed. Refresh and try again."}, status=409)
            baseline = previous or (onboarding if not history else {})
            details = {key: values.get(key, baseline.get(key)) for key in SNAPSHOT_KEYS}
            details["employmentStatus"] = status
            details["dateStatusApplies"] = applies
            if status != "In paid employment":
                details.update(employmentStartDate="", jobTitle="", selfEmployed=None,
                               workingHoursPerWeek="")
            if not status.startswith("Not in paid employment"):
                details.update(lengthOfUnemployment="", volunteers=None)
            if details.get("stateBenefits") == "None":
                details["benefitClaimBasis"] = ""
            if status == "Not known / not provided":
                details.update(fullTimeEducation=None, stateBenefits="", benefitClaimBasis="")
            try:
                initial_snapshot = None
                if request.method == "POST" and initial is not None:
                    _validate_monitoring(initial)
                    initial_snapshot = validate_staff_record(initial, learner)
                    initial_snapshot.update({key: initial[key] for key in SNAPSHOT_KEYS
                                             if key not in initial_snapshot and initial.get(key) is not None})
                    initial_snapshot["source"] = "onboarding"
                _validate_monitoring(details)
                record = validate_staff_record(details, learner)
                record.update({key: details[key] for key in SNAPSHOT_KEYS
                               if key not in record and details.get(key) is not None})
                if previous and previous.get("source") == "onboarding":
                    record["source"] = "onboarding"
                account = getattr(request, "login_account", None)
                event = {"actorId": getattr(account, "subject_id", None)
                         or getattr(getattr(request, "user", None), "pk", None),
                         "actor": str(getattr(account, "email", "") or getattr(getattr(request, "user", None), "username", "")),
                         "at": timezone.now().isoformat()}
                if request.method == "PATCH" and previous_date:
                    history = replace_record(history, previous_date, record, event)
                elif request.method == "PATCH":
                    record["source"] = "onboarding"
                    record["audit"] = [{**event, "previousValues": {
                        key: value for key, value in onboarding.items() if key in SNAPSHOT_KEYS}}]
                    history = append_record(history, record)
                else:
                    if initial_snapshot is not None:
                        history = append_record(history, {**initial_snapshot, "audit": [{
                            **event, "previousValues": {key: value for key, value in onboarding.items()
                                                         if key in SNAPSHOT_KEYS}}]})
                    history = append_record(history, {**record, "audit": [{**event, "previousValues": None}]})
            except ValueError as exc:
                return JsonResponse({"error": str(exc)}, status=400)
            draft[HISTORY_KEY] = history
            if row is None:
                row = ExtendedIlr(learner_kind=kind, learner_id=learner_id,
                                  learner_name=learner.username, answers={}, wizard_draft=draft)
            else:
                row.wizard_draft = draft
            row.save()
            return JsonResponse(_response(row, onboarding))
    except DatabaseError:
        return JsonResponse({"error": "Employment status could not be saved. Please try again."}, status=503)
