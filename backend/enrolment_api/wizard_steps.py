"""Fan the wizard draft out into the per-step tables, and read it back.

The draft document (ExtendedIlr.wizard_draft) stays the source of truth for
"reopen exactly what was typed". These tables are the queryable projection of it,
so reporting doesn't have to dig through jsonb — see apply_enrolment_wizard_tables
for the rationale.

Writes run inside the caller's transaction. KSBs and policy acknowledgements
retain their existing replacement behavior. PLR drafts add entries only;
authorized record operations own changes and deletions so stale drafts are safe.
"""
import logging
from contextlib import nullcontext
from django.db import DatabaseError, connections, router, transaction

from .ilr_health import working_hours_value
from .learner_uploads import latest_approved_cv
from .models import (
    WizardCvJob,
    WizardIlrLearnerDetails,
    WizardKsbAssessment,
    WizardPlr,
    WizardPlrRecord,
    WizardPolicyAck,
    WizardSkillsRadar,
    ExtendedIlr,
)
from .plr_record_changes import DELETED_KEY, IMPORT_KEY, merge_records
from .plr_uln_storage import read_uln, write_uln

logger = logging.getLogger(__name__)

PLR_LOAD_ERROR = 'Personal Learning Record could not be loaded. Please retry.'


def log_plr_error(exc, operation):
    # Database messages/SQL parameters can contain learner data. Log diagnostics
    # without the exception text; the request logger supplies the request ID.
    cause = exc.__cause__
    logger.error('PLR %s failed: error_type=%s sqlstate=%s', operation,
                 type(exc).__name__, getattr(cause, 'sqlstate', None) or 'unknown')


def read_plr(kind, learner_id, *, snapshot=None):
    """A failed section is explicit, never represented as an empty collection.

    The savepoint also keeps a PostgreSQL error from poisoning a surrounding
    enrolment transaction, so subsequent sections can still be read.
    """
    scope = {'learner_kind': kind, 'learner_id': learner_id}
    try:
        with transaction.atomic(using='enrolment'):
            uln = read_uln(kind, learner_id)
            records = list(WizardPlrRecord.objects.filter(**scope).only(
                'record_ref', 'place_of_study', 'qualification_type', 'subject', 'level', 'award_date',
                'credits', 'grade', 'record_type', 'start_date', 'end_date',
            ).order_by('id'))
            if snapshot is None:
                stored = ExtendedIlr.objects.filter(**scope).first()
                snapshot = (stored.wizard_draft or {}) if stored else {}
            result = {
                'uln': uln,
                'records': [{
                    'id': r.record_ref, 'placeOfStudy': r.place_of_study or '',
                    'qualificationType': r.qualification_type or '', 'subject': r.subject or '',
                    'level': r.level or '', 'awardDate': str(r.award_date) if r.award_date else '',
                    'credits': r.credits if r.record_type == 'Imported' else r.credits or 0, 'grade': r.grade or '', 'recordType': r.record_type or '',
                    'startDate': str(r.start_date) if r.start_date else '',
                    'endDate': str(r.end_date) if r.end_date else '',
                } for r in records],
            }
            deleted = snapshot.get(DELETED_KEY) or {}
            result['records'] = merge_records((snapshot.get('plr') or {}).get('records') or [], result['records'], deleted)
            sources = snapshot.get(IMPORT_KEY) or {}
            if any(source.get('source') == 'CV' for source in sources.values() if isinstance(source, dict)):
                documents = WizardCvJob.objects.filter(**scope).values_list('documents', flat=True).first()
                current_cv = latest_approved_cv(documents)
                active_cv_id = current_cv['id'] if current_cv and (
                    (current_cv.get('plrCvImport') or {}).get('status') != 'name_unconfirmed'
                ) else None
                dismissed = {(sources.get(ref) or {}).get('qualificationKey', ref) for ref in deleted}
                result['records'] = [record for record in result['records']
                                     if (source := sources.get(record['id']) or {}).get('source') != 'CV'
                                     or (active_cv_id and source.get('documentId') == active_cv_id
                                         and source.get('qualificationKey', record['id']) not in dismissed)]
            for record in result['records']:
                source = sources.get(record['id']) or {}
                if source.get('source') == 'CV':
                    record.update(source='CV', sourceFilename=source.get('filename') or '')
                else:
                    record.pop('source', None)
                    record.pop('sourceFilename', None)
                if source:
                    record.update({key: source.get(key, '') for key in ('sourceSection', 'completionStatus', 'outcomeStatus')})
            return result
    except DatabaseError as exc:
        log_plr_error(exc, 'read')
        return {'loadError': PLR_LOAD_ERROR}

# The 9-point self-assessment scale (see COMPETENCE_LEVELS in the frontend), plus
# the three legacy 5-point values so assessments saved before the scale was
# widened still round-trip instead of being silently dropped.
RAG_LEVELS = {
    "champion",
    "mastery",
    "expert",
    "proficient",
    "consistently",
    "frequently",
    "occasionally",
    "rarely",
    "never",
    # legacy
    "always",
    "often",
    "sometimes",
}

# Numeric score per level, so the DB can be queried/reported on without the
# client having to send it. Legacy values map onto the nearest new score.
LEVEL_SCORES = {
    "champion": 9, "mastery": 8, "expert": 7, "proficient": 6, "consistently": 5,
    "frequently": 4, "occasionally": 3, "rarely": 2, "never": 1,
    "always": 8, "often": 5, "sometimes": 3,
}


def _s(value):
    """Trimmed string, or None for blank — keeps '' out of nullable text columns."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _date(value):
    """'YYYY-MM-DD' or None. Anything unparseable becomes None rather than raising:
    a malformed optional date must not fail the learner's whole save."""
    text = _s(value)
    if not text:
        return None
    # Django accepts an ISO string for a DateField; reject anything else early so
    # the error surfaces here rather than as a DB-level cast failure.
    parts = text.split("-")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return text
    return None


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _bool(value):
    """True/False, or None for unanswered — a Yes/No the learner skipped."""
    return value if isinstance(value, bool) else None


def _dict(value):
    return value if isinstance(value, dict) else {}


def _list(value):
    return value if isinstance(value, list) else []


def _project_row(model, *, defaults, **scope):
    """Keep row locking and creation safety without rewriting unchanged answers.

    The wizard normally already holds its learner transaction. Reusing it
    avoids per-section nested savepoints on every Next. Standalone callers
    still get an atomic operation and the same unique-key creation handling.
    """
    using = router.db_for_write(model)
    atomic = nullcontext() if connections[using].in_atomic_block else transaction.atomic(using=using)
    with atomic:
        row, created = model.objects.using(using).select_for_update().get_or_create(**scope, defaults=defaults)
        if not created:
            changed = [key for key, value in defaults.items()
                       if getattr(row, key) != model._meta.get_field(key).to_python(value)]
            if changed:
                for key in changed:
                    setattr(row, key, defaults[key])
                # Preserve auto_now/pre_save behaviour when real answers change.
                automatic = [field.name for field in model._meta.local_concrete_fields if getattr(field, 'auto_now', False)]
                row.save(using=using, update_fields=[*changed, *automatic])
        return row, created


def project_draft(kind, learner_id, draft, *, plr_deleted_refs=(), plr_record_types=None, personal_stored=False,
                  radar_rating_ids=None):
    """Write `draft` into the per-step tables for one learner.

    Absent sections are skipped, not cleared: a client that only sends
    personalDetails must not wipe the learner's PLR records.
    """
    draft = _dict(draft)
    scope = {"learner_kind": kind, "learner_id": learner_id}

    if "personalDetails" in draft and not personal_stored:
        from .personal_details import save_personal_answers
        save_personal_answers(kind, learner_id, _dict(draft["personalDetails"]))

    if ILR_DETAILS_KEY in draft:
        d = _dict(draft[ILR_DETAILS_KEY])
        _project_row(WizardIlrLearnerDetails,
            **scope,
            defaults={
                "years_at_address": _int(d.get("yearsAtAddress")),
                "at_address_since_birth": _bool(d.get("sinceBirth")),
                **({"postcode_prior_to_enrolment": _s(d["postcodePriorToEnrolment"])}
                   if "postcodePriorToEnrolment" in d else {}),
                "national_insurance_number": _s(d.get("niNumber")),
                "ni_number_applied": _bool(d.get("niApplied")),
                "legal_sex": _s(d.get("legalSex")),
                "pronouns": _s(d.get("pronouns")),
                "ethnicity": _s(d.get("ethnicity")),
                "long_term_disability": _bool(d.get("longTermDisability")),
                **({"health_condition_codes": d["healthConditionCodes"]} if "healthConditionCodes" in d else {}),
                **({"primary_health_condition_code": d["primaryHealthConditionCode"]} if "primaryHealthConditionCode" in d else {}),
                **({"additional_support_details": d["additionalSupportDetails"]} if "additionalSupportDetails" in d else {}),
                "highest_qualification": _s(d.get("highestQualification")),
                "employment_status": _s(d.get("employmentStatus")),
                "employment_start_date": _date(d.get("employmentStartDate")),
                "job_title": _s(d.get("jobTitle")),
                "self_employed": _bool(d.get("selfEmployed")),
                "full_time_education": _bool(d.get("fullTimeEducation")),
                **({"working_hours_per_week": working_hours_value(d["workingHoursPerWeek"])} if "workingHoursPerWeek" in d else {}),
                "expected_leaving_date": _date(d.get("expectedLeavingDate")),
                "length_of_unemployment": _s(d.get("lengthOfUnemployment")),
                "volunteers": _bool(d.get("volunteers")),
                "state_benefits": _s(d.get("stateBenefits")),
                "benefit_claim_basis": _s(d.get("benefitClaimBasis")),
                "declaration_signature": _s(d.get("signature")),
                "declaration_signed_date": _date(d.get("signatureDate")),
            },
        )

    if "skillsRadar" in draft:
        sr = _dict(draft["skillsRadar"])
        _project_row(WizardSkillsRadar,
            **scope, defaults={"standard_id": _s(sr.get("standardId"))}
        )

        assessments = _dict(sr.get("assessments"))
        # One learner-scoped read instead of an upsert/read/savepoint per
        # unchanged assessment on every unrelated wizard Next.
        existing = {row.ksb_id: row for row in WizardKsbAssessment.objects.filter(**scope)}
        seen = []
        new_rows = []
        for ksb_id, raw in assessments.items():
            row = existing.get(str(ksb_id))
            if radar_rating_ids is not None and row is not None and ksb_id not in radar_rating_ids:
                continue
            a = _dict(raw)
            plan = _dict(a.get("actionPlan"))
            level = _s(a.get("level"))
            if level and level.lower() not in RAG_LEVELS:
                level = None  # ignore an unknown RAG value rather than storing junk
            values = {
                "level": level.lower() if level else None,
                "score": LEVEL_SCORES.get(level.lower()) if level else None,
                "note": _s(a.get("note")),
                "action_text": _s(plan.get("text")),
                "action": _s(plan.get("action")),
                "goal": _s(plan.get("goal")),
                "due_date": _date(plan.get("dueDate")),
                "evidence_files": _list(a.get("evidenceFiles")),
            }
            if row is None:
                if radar_rating_ids is None:
                    WizardKsbAssessment.objects.update_or_create(**scope, ksb_id=str(ksb_id), defaults=values)
                else:
                    new_rows.append(WizardKsbAssessment(**scope, ksb_id=str(ksb_id), **values))
            else:
                changed = {key: value for key, value in values.items()
                           if (getattr(row, key).isoformat() if key == 'due_date' and getattr(row, key) else getattr(row, key)) != value}
                if changed:
                    for key, value in changed.items():
                        setattr(row, key, value)
                    row.save(update_fields=[*changed, 'updated_at'])
            seen.append(str(ksb_id))
        if radar_rating_ids is None:
            # A full section write can clear assessments. A rating patch only adds or updates them.
            WizardKsbAssessment.objects.filter(**scope).exclude(ksb_id__in=seen).delete()
        elif new_rows:
            # The caller holds the learner lock, including for backfilling legacy projections.
            WizardKsbAssessment.objects.bulk_create(new_rows)

    if "plr" in draft:
        plr = _dict(draft["plr"])
        # An omitted ULN means preserve it, rather than clear it on an unrelated save.
        if 'uln' in plr:
            write_uln(kind, learner_id, plr['uln'])
        else:
            WizardPlr.objects.update_or_create(**scope, defaults={})

        for i, raw in enumerate(_list(plr.get("records"))):
            r = _dict(raw)
            # Fall back to the index so a record with no client id still gets a
            # stable key instead of colliding on ''.
            ref = _s(r.get("id")) or f"idx-{i}"
            if ref in plr_deleted_refs:
                continue
            record_type = (plr_record_types.get(ref, 'Manual') if plr_record_types is not None else _s(r.get('recordType')) or 'Manual')
            record, created = WizardPlrRecord.objects.get_or_create(
                **scope,
                record_ref=ref,
                defaults={
                    "place_of_study": _s(r.get("placeOfStudy")),
                    "qualification_type": _s(r.get("qualificationType")),
                    "subject": _s(r.get("subject")),
                    "level": _s(r.get("level")),
                    "award_date": _date(r.get("awardDate")),
                    "credits": _int(r.get("credits")),
                    "grade": _s(r.get("grade")),
                    "record_type": record_type,
                    "start_date": _date(r.get("startDate")),
                    "end_date": _date(r.get("endDate")),
                },
            )
            if not created and not record.record_type and not any(getattr(record, key) for key in (
                    'subject', 'qualification_type', 'place_of_study', 'level', 'award_date', 'grade', 'credits', 'start_date', 'end_date')):
                # Fill an evidence-only placeholder once, preserving its files.
                defaults = {
                    'place_of_study': _s(r.get('placeOfStudy')), 'qualification_type': _s(r.get('qualificationType')),
                    'subject': _s(r.get('subject')), 'level': _s(r.get('level')), 'award_date': _date(r.get('awardDate')),
                    'credits': _int(r.get('credits')), 'grade': _s(r.get('grade')), 'record_type': record_type,
                    'start_date': _date(r.get('startDate')), 'end_date': _date(r.get('endDate')),
                }
                for key, value in defaults.items():
                    setattr(record, key, value)
                record.save(update_fields=[*defaults, 'updated_at'])
        # Existing entries are changed only by explicit, authorized record operations.

    if "cvJob" in draft:
        cv = _dict(draft["cvJob"])
        _project_row(WizardCvJob,
            **scope,
            defaults={
                "cv_file": _s(cv.get("cvFile")),
                "experience_text": _s(cv.get("experienceText")),
                "pm_qualifications": _s(cv.get("pmQualifications")),
                "functional_skills_enrol": _s(cv.get("functionalSkillsEnrol")),
                "highest_qualification": _s(cv.get("highestQualification")),
                "highest_qualification_field": _s(cv.get("highestQualificationField")),
                "has_field_qualification": _bool(cv.get("hasFieldQualification")),
                "highest_field_qualification": _s(cv.get("highestFieldQualification")),
                "gcse_english": _bool(cv.get("gcseEnglish")),
                "gcse_maths": _bool(cv.get("gcseMaths")),
            },
        )

    if "policies" in draft:
        from django.utils import timezone

        acknowledged = _dict(_dict(draft["policies"]).get("acknowledged"))
        seen = []
        for policy_id, value in acknowledged.items():
            is_ack = bool(value)
            row, _created = _project_row(WizardPolicyAck,
                **scope, policy_id=str(policy_id), defaults={"acknowledged": is_ack}
            )
            # Only stamp the first time it flips to acknowledged, so re-saving the
            # wizard doesn't keep moving the acknowledgement date.
            if is_ack and row.acknowledged_at is None:
                row.acknowledged_at = timezone.now()
                row.save(update_fields=["acknowledged_at"])
            elif not is_ack and row.acknowledged_at is not None:
                row.acknowledged_at = None
                row.save(update_fields=["acknowledged_at"])
            seen.append(str(policy_id))
        WizardPolicyAck.objects.filter(**scope).exclude(policy_id__in=seen).delete()


#: The ILR Learner Details step's key in the wizard draft. Stored ONLY in
#: enrolment."Wizard_Ilr_Learner_Details" — never in enrolment."Extended_ILR",
#: whose Wizard_draft snapshot has this key removed before it is written (see
#: extended_ilr.py). The ILR and the Extended ILR are separate records.
ILR_DETAILS_KEY = "ilrDetails"


def without_ilr_details(draft):
    """The draft as enrolment."Extended_ILR" may store it: no ILR Learner Details."""
    return {key: value for key, value in _dict(draft).items() if key != ILR_DETAILS_KEY}


def read_ilr_details(kind, learner_id):
    """This learner's ILR Learner Details in draft shape, or None if never saved."""
    row = ilr_details_row(kind, learner_id)
    return ilr_details_draft(row) if row else None


def ilr_details_row(kind, learner_id):
    return WizardIlrLearnerDetails.objects.filter(learner_kind=kind, learner_id=learner_id).first()


def ilr_details_draft(row):
    """One Wizard_Ilr_Learner_Details row in the draft's ilrDetails shape."""
    return {
        "yearsAtAddress": row.years_at_address,
        "sinceBirth": row.at_address_since_birth,
        "postcodePriorToEnrolment": row.postcode_prior_to_enrolment or "",
        "niNumber": row.national_insurance_number or "",
        "niApplied": row.ni_number_applied,
        "legalSex": row.legal_sex or "",
        "pronouns": row.pronouns or "",
        "ethnicity": row.ethnicity or "",
        "longTermDisability": row.long_term_disability,
        "healthConditionCodes": row.health_condition_codes or [],
        "primaryHealthConditionCode": row.primary_health_condition_code or "",
        "additionalSupportDetails": row.additional_support_details or "",
        "highestQualification": row.highest_qualification or "",
        "employmentStatus": row.employment_status or "",
        "employmentStartDate": str(row.employment_start_date) if row.employment_start_date else "",
        "jobTitle": row.job_title or "",
        "selfEmployed": row.self_employed,
        "fullTimeEducation": row.full_time_education,
        "workingHoursPerWeek": str(row.working_hours_per_week) if row.working_hours_per_week is not None else "",
        "expectedLeavingDate": str(row.expected_leaving_date) if row.expected_leaving_date else "",
        "lengthOfUnemployment": row.length_of_unemployment or "",
        "volunteers": row.volunteers,
        "stateBenefits": row.state_benefits or "",
        "benefitClaimBasis": row.benefit_claim_basis or "",
        "signature": row.declaration_signature or None,
        "signatureDate": str(row.declaration_signed_date) if row.declaration_signed_date else "",
    }


def read_projection(kind, learner_id, *, include_ilr_and_plr=True):
    """Rebuild the draft shape from the per-step tables.

    Used as a fallback for rows saved before the projection existed, and as the
    canonical read once these tables are the system of record.
    """
    scope = {"learner_kind": kind, "learner_id": learner_id}
    out = {}

    from .personal_details import personal_answers
    personal = personal_answers(kind, learner_id)
    if personal:
        out["personalDetails"] = personal

    if include_ilr_and_plr:
        ilr_details = WizardIlrLearnerDetails.objects.filter(**scope).first()
        if ilr_details:
            out[ILR_DETAILS_KEY] = ilr_details_draft(ilr_details)

    sr = WizardSkillsRadar.objects.filter(**scope).first()
    ksbs = list(WizardKsbAssessment.objects.filter(**scope))
    if sr or ksbs:
        out["skillsRadar"] = {
            "standardId": (sr.standard_id if sr else "") or "",
            "assessments": {
                k.ksb_id: {
                    "ksbId": k.ksb_id,
                    "level": k.level,
                    "evidenceFiles": k.evidence_files or [],
                    "note": k.note or "",
                    "actionPlan": (
                        {
                            "text": k.action_text or "",
                            "action": k.action or "",
                            "goal": k.goal or "",
                            "dueDate": str(k.due_date) if k.due_date else "",
                        }
                        if (k.action_text or k.action or k.goal or k.due_date)
                        else None
                    ),
                }
                for k in ksbs
            },
        }

    if include_ilr_and_plr:
        out['plr'] = read_plr(kind, learner_id)

    cv = WizardCvJob.objects.filter(**scope).first()
    if cv:
        out["cvJob"] = {
            "cvFile": cv.cv_file or "",
            "experienceText": cv.experience_text or "",
            "pmQualifications": cv.pm_qualifications or "",
            "functionalSkillsEnrol": cv.functional_skills_enrol or "",
            "highestQualification": cv.highest_qualification or "",
            "highestQualificationField": cv.highest_qualification_field or "",
            "hasFieldQualification": cv.has_field_qualification,
            "highestFieldQualification": cv.highest_field_qualification or "",
            "gcseEnglish": cv.gcse_english,
            "gcseMaths": cv.gcse_maths,
        }

    acks = list(WizardPolicyAck.objects.filter(**scope))
    if acks:
        out["policies"] = {"acknowledged": {a.policy_id: a.acknowledged for a in acks}}

    return out
