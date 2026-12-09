"""Server-owned first-save dates for ILR answers without extra database columns.

The per-step row's Created_at records its first *any-field* save, which cannot
date an individual answer on older rows. Only a blank-to-answered learner save
observed under the learner lock establishes these timestamps.
"""
from datetime import date, datetime

from django.utils import timezone


EDUCATION_KEY = "ilrEducationLevelDate"
EMPLOYMENT_FIRST_SAVED_KEY = "ilrEmploymentStartFirstSavedAt"
SERVER_DATE_KEYS = frozenset({EDUCATION_KEY, EMPLOYMENT_FIRST_SAVED_KEY})


def first_save_updates(previous, prior_details, incoming, *, learner_write, now):
    """Capture once; never infer a date for an already populated legacy row."""
    if not learner_write or not isinstance(incoming, dict):
        return {}
    prior = {**(previous.get("ilrDetails") or {}), **(prior_details or {})}
    updates = {}
    if (EDUCATION_KEY not in previous
            and str(incoming.get("highestQualification") or "").strip()
            and not str(prior.get("highestQualification") or "").strip()):
        updates[EDUCATION_KEY] = {
            "firstSavedAt": now.isoformat(), "appliesFrom": timezone.localtime(now).date().isoformat(), "audit": [],
        }
    if (EMPLOYMENT_FIRST_SAVED_KEY not in previous
            and str(incoming.get("employmentStartDate") or "").strip()
            and not str(prior.get("employmentStartDate") or "").strip()):
        updates[EMPLOYMENT_FIRST_SAVED_KEY] = now.isoformat()
    return updates


def education_date(metadata):
    return str((metadata or {}).get("appliesFrom") or "") if isinstance(metadata, dict) else ""


def employment_first_saved_date(timestamp):
    if not isinstance(timestamp, str):
        return ""
    try:
        return timezone.localtime(datetime.fromisoformat(timestamp)).date().isoformat()
    except ValueError:
        return ""


def correct_education_date(previous, proposed, *, actor_id, actor, now):
    """Validate an admin correction and retain who changed which date."""
    if not isinstance(proposed, str):
        raise ValueError("Date Level Applies From must be a valid date.")
    if proposed:
        try:
            if date.fromisoformat(proposed).isoformat() != proposed:
                raise ValueError()
        except ValueError:
            raise ValueError("Date Level Applies From must be a valid date.")
    old = dict(previous) if isinstance(previous, dict) else {}
    if education_date(old) == proposed:
        return old
    event = {"actorId": actor_id, "actor": actor, "at": now.isoformat(),
             "previousValues": {"appliesFrom": education_date(old),
                                "firstSavedAt": old.get("firstSavedAt")}}
    return {**old, "appliesFrom": proposed, "audit": [*(old.get("audit") or []), event]}
