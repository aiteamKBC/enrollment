"""Staff-owned ILR employment-status history stored in the existing draft JSON.

The wizard's learner-owned employment questions remain in
Wizard_Ilr_Learner_Details.  Official AgreemId/DateEmpStatApp values are a
separate, dated staff record. New status changes append a snapshot; corrections
to an existing date retain the previous values and actor in its audit trail.
"""
from datetime import date
import re

from learner_api.mappers import _s
from learner_api.models import Organisation


HISTORY_KEY = "ilrEmploymentStatusHistory"
STAFF_DETAIL_KEYS = frozenset({"agreementIdentifier", "dateStatusApplies"})
SNAPSHOT_KEYS = ("employmentStatus", "employmentStartDate", "jobTitle", "selfEmployed",
                 "fullTimeEducation", "workingHoursPerWeek", "lengthOfUnemployment",
                 "volunteers", "stateBenefits", "benefitClaimBasis", "agreementIdentifier",
                 "dateStatusApplies")
STATUS_CODES = {
    "In paid employment": "10",
    "Not in paid employment, looking for work and available to start work": "11",
    "Not in paid employment, not looking for work and/or not available to start work": "12",
    "Not known / not provided": "98",
}
AGREEMENT_RE = re.compile(r"[A-Za-z0-9]{1,7}")
EMPLOYER_RE = re.compile(r"[0-9]{9}")


def strip_staff_fields(details):
    """Return learner details without values a learner is not allowed to own."""
    return {key: value for key, value in (details or {}).items() if key not in STAFF_DETAIL_KEYS}


def public_history(history):
    """Keep edit audit identities out of learner and wizard draft responses."""
    return [{key: value for key, value in item.items() if key != "audit"}
            for item in (history or []) if isinstance(item, dict)]


def organisation_for(learner):
    organisation_id = getattr(learner, "organisation_id", None)
    return Organisation.objects.filter(pk=organisation_id).first() if organisation_id else None


def validate_staff_record(details, learner):
    """Build a status snapshot, or None when staff supplied no managed values."""
    status = _s((details or {}).get("employmentStatus"))
    agreement = _s((details or {}).get("agreementIdentifier"))
    applies = _s((details or {}).get("dateStatusApplies"))
    if not agreement and not applies:
        return None
    if not applies:
        raise ValueError("Date Status Applies is required for a staff-managed employment status record.")
    try:
        date.fromisoformat(applies)
    except ValueError:
        raise ValueError("Date Status Applies must be a valid date in YYYY-MM-DD format.")
    organisation = organisation_for(learner)
    paid = status.casefold() == "in paid employment"
    if paid and organisation is None:
        raise ValueError("Link the learner to the correct organisation before saving an employed status.")
    if paid and not agreement:
        agreement = _s(getattr(organisation, "apprenticeship_agreement_id", ""))
    if agreement and not AGREEMENT_RE.fullmatch(agreement):
        raise ValueError("Agreement Identifier must be 1-7 alphanumeric characters.")

    employer_identifier = _s(getattr(organisation, "edrs_ern_number", ""))
    # Snapshot the organisation's stored identifier, including the creation
    # default when no identifier was supplied.
    if employer_identifier and not EMPLOYER_RE.fullmatch(employer_identifier):
        raise ValueError("The learner's organisation EDRS/ERN must contain exactly 9 digits.")
    if paid and not employer_identifier:
        raise ValueError("The learner's organisation needs an EDRS/ERN before saving an employed status.")
    return {
        "employmentStatus": status,
        "dateStatusApplies": applies,
        "agreementIdentifier": agreement,
        "organisationId": getattr(organisation, "pk", None),
        "employerIdentifier": employer_identifier,
    }


def append_record(history, record):
    """Append idempotently; an existing effective date is immutable."""
    clean = [item for item in (history or []) if isinstance(item, dict)]
    if record is None:
        return clean
    same_date = [item for item in clean if _s(item.get("dateStatusApplies")) == record["dateStatusApplies"]]
    if same_date:
        if same_date[-1] == record:
            return clean
        raise ValueError(
            "An employment status record already exists for this date. Use a new effective date to preserve history."
        )
    return [*clean, record]


def staff_record_for_write(details, learner, history):
    """Reuse an unchanged historical snapshot without re-resolving its employer."""
    applies = _s((details or {}).get("dateStatusApplies"))
    agreement = _s((details or {}).get("agreementIdentifier"))
    status = _s((details or {}).get("employmentStatus"))
    for item in history or []:
        if (isinstance(item, dict)
                and _s(item.get("dateStatusApplies")) == applies
                and _s(item.get("agreementIdentifier")) == agreement
                and _s(item.get("employmentStatus")) == status):
            return item
    return validate_staff_record(details, learner)


def effective_record(history, on_date=None):
    """Latest record applying on a date; future records do not leak early."""
    target = on_date or date.today()
    candidates = []
    for item in history or []:
        if not isinstance(item, dict):
            continue
        try:
            applies = date.fromisoformat(_s(item.get("dateStatusApplies")))
        except ValueError:
            continue
        if applies <= target:
            candidates.append((applies, item))
    return max(candidates, key=lambda pair: pair[0])[1] if candidates else {}


def apply_effective(details, history, on_date=None):
    current = effective_record(history, on_date)
    if not current:
        return details
    return {
        **(details or {}),
        "employmentStatus": _s(current.get("employmentStatus")) or _s((details or {}).get("employmentStatus")),
        "dateStatusApplies": _s(current.get("dateStatusApplies")),
        "agreementIdentifier": _s(current.get("agreementIdentifier")),
        "edrsErn": _s(current.get("employerIdentifier")),
    }


def onboarding_record(onboarding, initial_date):
    """Project a dated learner answer without writing a staff history record."""
    if not onboarding or _s(onboarding.get("employmentStatus")) not in STATUS_CODES:
        return None
    try:
        if date.fromisoformat(initial_date).isoformat() != initial_date:
            return None
    except (TypeError, ValueError):
        return None
    return {**{key: onboarding.get(key) for key in SNAPSHOT_KEYS if key in onboarding},
            "dateStatusApplies": initial_date, "source": "onboarding"}


def display_records(history, onboarding=None, on_date=None, initial_date=""):
    """Dated snapshots plus one onboarding answer when no staff history exists."""
    records = [dict(item) for item in (history or []) if isinstance(item, dict)]
    records.sort(key=lambda item: _s(item.get("dateStatusApplies")), reverse=True)
    if not records and onboarding and _s(onboarding.get("employmentStatus")):
        records.append(onboarding_record(onboarding, initial_date) or {
            **{key: onboarding.get(key) for key in SNAPSHOT_KEYS if key in onboarding},
            "dateStatusApplies": "", "source": "onboarding"})
        records[0]["pendingReview"] = not bool(records[0]["dateStatusApplies"])
    current = effective_record(records, on_date)
    for record in records:
        record["statusCode"] = STATUS_CODES.get(_s(record.get("employmentStatus")), "")
        record["current"] = bool(current and record.get("dateStatusApplies") == current.get("dateStatusApplies"))
    return records


def replace_record(history, previous_date, record, audit_event):
    """Replace one dated item and retain its previous values in an immutable audit event."""
    clean = [dict(item) for item in (history or []) if isinstance(item, dict)]
    matches = [index for index, item in enumerate(clean) if _s(item.get("dateStatusApplies")) == previous_date]
    if len(matches) != 1:
        raise ValueError("The employment status record has changed. Refresh and try again.")
    if any(_s(item.get("dateStatusApplies")) == record["dateStatusApplies"]
           for index, item in enumerate(clean) if index != matches[0]):
        raise ValueError("An employment status record already exists for this effective date.")
    previous = clean[matches[0]]
    audit = [*(previous.get("audit") or []), {**audit_event, "previousValues": {
        key: value for key, value in previous.items() if key != "audit"}}]
    clean[matches[0]] = {**record, "audit": audit}
    return clean


def ilr_records(history, on_date=None, programme_start=None):
    """Dated 2026-27 ILR values, with LOE only from evidenced employment dates."""
    target = on_date or date.today()
    records = []
    for item in history or []:
        if not isinstance(item, dict):
            continue
        try:
            applies = date.fromisoformat(_s(item.get("dateStatusApplies")))
        except ValueError:
            continue
        if applies > target:
            continue
        status = STATUS_CODES.get(_s(item.get("employmentStatus")))
        if not status:
            continue
        monitoring = []
        if status == "10":
            try:
                hours = float(item.get("workingHoursPerWeek"))
            except (TypeError, ValueError):
                hours = None
            if hours is not None and hours >= 0:
                monitoring.append({"type": "EII", "code": "5" if hours <= 10 else
                                   "6" if hours <= 20 else "7" if hours <= 30 else "8"})
            if item.get("selfEmployed") is True:
                monitoring.append({"type": "SEI", "code": "1"})
            if programme_start:
                try:
                    employed_since = date.fromisoformat(_s(item.get("employmentStartDate")))
                    measured_at = max(date.fromisoformat(str(programme_start)), applies)
                except ValueError:
                    employed_since = None
                if employed_since and employed_since <= measured_at:
                    months = (measured_at.year - employed_since.year) * 12 + measured_at.month - employed_since.month
                    if measured_at.day < employed_since.day:
                        months -= 1
                    monitoring.append({"type": "LOE", "code": "1" if months <= 3 else
                                       "2" if months <= 6 else "3" if months <= 12 else "4"})
        if status != "98" and item.get("fullTimeEducation") is True:
            monitoring.append({"type": "PEI", "code": "1"})
        if status == "11":
            length = _s(item.get("lengthOfUnemployment"))
            for code, phrase in (("1", "less than 6 months"), ("2", "6-11 months"),
                                 ("3", "12-23 months"), ("4", "24-35 months"),
                                 ("5", "36 months or more")):
                if phrase in length:
                    monitoring.append({"type": "LOU", "code": code})
                    break
        benefit = _s(item.get("stateBenefits")).casefold()
        if status != "98" and benefit and benefit != "none":
            benefit_code = ("1" if "jobseeker" in benefit else "4" if "universal credit" in benefit
                            else "5" if "employment and support allowance" in benefit
                            else "6" if "another state benefit" in benefit else "")
            if benefit_code:
                monitoring.append({"type": "BSI", "code": benefit_code})
        records.append({"employmentStatusCode": status, "employmentStatus": item["employmentStatus"],
                        "dateStatusApplies": applies.isoformat(),
                        "employerIdentifier": _s(item.get("employerIdentifier")),
                        "agreementIdentifier": _s(item.get("agreementIdentifier")),
                        "monitoring": monitoring})
    return sorted(records, key=lambda record: record["dateStatusApplies"])
