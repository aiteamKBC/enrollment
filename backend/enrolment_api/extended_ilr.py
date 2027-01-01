"""Extended ILR + wizard draft read/write endpoint.

GET  /enrolment_api/extended-ilr/<kind>/<id>/   -> {answers, draft, meta}
PUT  /enrolment_api/extended-ilr/<kind>/<id>/   -> upsert, returns the same shape

`answers` is the wizard's IlrForm document and `draft` is every other wizard step
(personal details, skills radar, PLR, CV/job, policies), both stored verbatim as
jsonb. The server does not enumerate their fields — the ILR is reworded whenever
the ESFA revises it, and mirroring every question here would mean a backend change
for each edit. What the server does own is the envelope: which learner the row
belongs to, and the signature/completion flags other features report on, which are
derived from the document on every write so they cannot drift from it.

`draft` is optional on write: omitting it leaves any stored draft untouched, so a
caller that only has ILR data cannot silently wipe the other steps.
"""
import json
from copy import deepcopy
from .eligibility_answer_policy import HISTORY_KEY as ANSWER_HISTORY_KEY, ORIGINAL_KEY as ANSWER_ORIGINAL_KEY
from uuid import uuid4

from django.core import signing
from django.db import DatabaseError, connections, transaction
from django.utils import timezone
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

from learner_api.models import CommercialUser, EnrolmentUser

from .auth import enrolment_login_required
from .wizard_progress import preserve_progress
from .plr_uln import can_edit_uln, valid_uln, reserve_uln, UlnAssignmentError
from .plr_record_changes import DELETED_KEY, SERVER_PLR_KEYS, RecordChangeError, apply_change
from .models import ExtendedIlr, WizardIlrLearnerDetails
from .ilr_finalisation import legacy_review_required, published_ilr_custom_keys, signed_snapshot, validate_finalisation, validate_correction_signature
from .ilr_health import validate_ilr_additions
from .ilr_learner_record import learner_record
from .skills_radar.catalogue import CatalogueError
from .wizard_steps import (
    ILR_DETAILS_KEY,
    ilr_details_draft,
    ilr_details_row,
    project_draft,
    read_ilr_details,
    read_projection,
    read_plr,
    log_plr_error,
    PLR_LOAD_ERROR,
    without_ilr_details,
)
from .learner_profile_fields import clean_profile, transport_profile, without_profile_fields
from .personal_details import ARCHIVE_KEY, UPLOADS_KEY, current_personal
from . import ilr_field_policy
from .wizard_layout import LayoutError, project_custom_fields, read_version, record_layout_progress
from .employment_status_history import (
    HISTORY_KEY,
    append_record,
    apply_effective,
    staff_record_for_write,
    strip_staff_fields,
    public_history,
)
from .ilr_effective_dates import (
    EDUCATION_KEY, EMPLOYMENT_FIRST_SAVED_KEY, SERVER_DATE_KEYS,
    correct_education_date, education_date, employment_first_saved_date, first_save_updates,
)

KINDS = {"apprenticeship": EnrolmentUser, "commercial": CommercialUser}

# Guardrail against a runaway payload filling the column. Covers `answers` plus
# `draft` together — the ILR is ~8KB, but the draft carries the skills-radar
# assessments (one entry per KSB) and signature data URLs, so allow headroom.
MAX_ANSWERS_BYTES = 2 * 1024 * 1024


def _error(message, status):
    return JsonResponse({"error": message}, status=status)


def _save_radar_ratings(kind, learner_id, learner_model, draft, ratings, layout_version, correction_token, include_impact):
    """Commit a learner's rating patch through the shared wizard lock and projection."""
    from programme_suitability.programme_change import stale_draft_message
    from .skills_radar.service import prepare_answers, read_legacy_radar

    learner_id = int(learner_id)
    scope = {'learner_kind': kind, 'learner_id': learner_id}
    with transaction.atomic(using='enrolment'):
        learner = learner_model.objects.select_for_update().get(pk=learner_id)
        row = ExtendedIlr.objects.filter(**scope).first()
        stored = (row.wizard_draft or {}) if row else {}
        if message := stale_draft_message(kind, learner_id, draft, stored=stored):
            return _error(message, 409)
        if correction_token:
            signed = signed_snapshot(learner_id) if kind == 'apprenticeship' else None
            if (signed or {}).get('correctionPending'):
                return _error('Only an authorised administrator can correct a completed ILR.', 403)
            return _error('This ILR correction has already finished. Reload before saving.', 409)
        layout = None
        if layout_version is not None:
            with connections['enrolment'].cursor() as cursor:
                publication = read_version(cursor, layout_version)
            if publication is None:
                return _error('The wizard version used for these answers is unavailable. Reload the wizard before saving.', 409)
            layout = publication[1]
        prior_radar = stored.get('skillsRadar')
        if prior_radar is None:
            prior_radar = read_legacy_radar(kind, learner_id) or {}
        previous = (prior_radar.get('assessments') or {}) if isinstance(prior_radar, dict) else {}
        changed = any(level != (previous.get(key) or {}).get('level') for key, level in ratings.items())
        incoming = {'skillsRadar': {
            'standardId': (prior_radar.get('standardId') if isinstance(prior_radar, dict) else '') or draft['skillsRadar'].get('standardId', ''),
            'catalogueToken': draft['skillsRadar'].get('catalogueToken'),
            'assessments': {key: {**(previous.get(key) or {}), 'ksbId': key, 'level': level} for key, level in ratings.items()},
        }}
        prepare_answers(kind, learner, incoming, {**stored, 'skillsRadar': prior_radar})
        saved_radar = incoming['skillsRadar']
        merged = {**stored, 'skillsRadar': saved_radar}
        if kind == 'apprenticeship' and changed:
            merged['yourModulesProposal'] = None
        if row is None:
            row = ExtendedIlr.objects.create(**scope, learner_name=_s(learner.username), wizard_draft=merged)
        elif merged != stored:
            row.wizard_draft = merged
            row.save(update_fields=['wizard_draft', 'updated_at'])
        if kind == 'apprenticeship' and learner.programme_status == 'Fresh user':
            learner.programme_status = 'Onboarding'
            learner.save(update_fields=['programme_status'])
        project_draft(kind, learner_id, incoming, personal_stored=True, radar_rating_ids=ratings.keys())
        project_custom_fields(kind, learner_id, merged, answers=row.answers, layout=layout)

    response = {'draft': {'skillsRadar': saved_radar, 'yourModulesProposal': merged.get('yourModulesProposal')},
                'meta': {'updatedAt': row.updated_at.isoformat() if row.updated_at else ''}}
    if include_impact:
        from .skills_radar.curriculum_impact import learner_module_impact, screening_payload
        from .skills_radar.screening import read_setting
        try:
            response['radarImpact'] = screening_payload(learner_module_impact(kind, learner_id, radar=saved_radar), read_setting())
        except DatabaseError:
            # The ratings have committed. A failed result read can be retried on its own.
            response['radarImpact'] = None
    return JsonResponse(response)


def _s(value):
    return "" if value is None else str(value).strip()


def _signature_state(answers):
    """Derive the flat signature/completion columns from the answers document.

    Kept server-side so the flags always agree with the stored document even if a
    client sends them inconsistently (or not at all).
    """
    learner = answers.get("learnerSignature") or {}
    provider = answers.get("providerSignature") or {}
    learner_signed = bool(learner.get("signatureUrl"))
    provider_signed = bool(provider.get("signatureUrl"))
    return {
        "learner_signed": learner_signed,
        "learner_signed_date": _s(learner.get("date")) or None,
        "provider_signed": provider_signed,
        "provider_signed_date": _s(provider.get("date")) or None,
        # "Completed" means the compliance artefact is finished: both parties signed.
        "completed": learner_signed and provider_signed,
    }


def _next_of_kin_state(answers):
    """The next of kin's own address as columns; cleared when it is the learner's."""
    kin = answers.get("nextOfKin") or {}
    own_address = kin.get("sameAddressAsLearner") is False
    return {
        "next_of_kin_postcode": (_s(kin.get("postcode")) or None) if own_address else None,
        "next_of_kin_address": (_s(kin.get("address")) or None) if own_address else None,
    }


def _payload(row):
    return {
        "answers": row.answers or {},
        "draft": {key: value for key, value in (row.wizard_draft or {}).items() if key not in SERVER_PLR_KEYS},
        "meta": {
            "learnerKind": row.learner_kind,
            "learnerId": row.learner_id,
            "learnerName": _s(row.learner_name),
            "learnerSigned": row.learner_signed,
            "learnerSignedDate": _s(row.learner_signed_date),
            "providerSigned": row.provider_signed,
            "providerSignedDate": _s(row.provider_signed_date),
            "completed": row.completed,
            "updatedAt": row.updated_at.isoformat() if row.updated_at else "",
        },
    }


def _empty_payload(kind, learner_id, learner_name):
    """Shape returned when a learner has no saved ILR yet — a 200, not a 404.

    The wizard opens on a blank form for every learner, so "nothing saved" is a
    normal state, not an error the UI should have to special-case.
    """
    return {
        "answers": None,
        "draft": None,
        "meta": {
            "learnerKind": kind,
            "learnerId": learner_id,
            "learnerName": learner_name,
            "learnerSigned": False,
            "learnerSignedDate": "",
            "providerSigned": False,
            "providerSignedDate": "",
            "completed": False,
            "updatedAt": "",
        },
    }


_UNREAD_ILR = object()


def read_extended_ilr(kind, learner_id, learner_name, show_signed_snapshot=False, learner=None,
                      show_admin_dates=False, *, ilr_row=_UNREAD_ILR):
    """The GET payload, as a plain dict.

    Split out from the view so the wizard-bootstrap endpoint can compose this
    with the learner's board in one response without re-implementing the
    fallbacks below or paying a second HTTP round-trip. Raises DatabaseError,
    which the caller is expected to turn into its own error response.
    """
    # The reads below already provide canonical PLR records and effective ILR details.
    if ilr_row is _UNREAD_ILR:
        ilr_row = ExtendedIlr.objects.filter(learner_kind=kind, learner_id=learner_id).first()
    payload = _read_extended_ilr_row(kind, learner_id, learner_name, False, row=ilr_row)
    stored_draft = (ilr_row.wizard_draft or {}) if ilr_row else {}
    plr = read_plr(kind, int(learner_id), snapshot=stored_draft)
    payload['draft'] = {**(payload.get('draft') or {}), 'plr': plr}
    # The ILR Learner Details step lives in its own table, never in this row's
    # draft snapshot, so it is read from there and handed back alongside.
    details_row = ilr_details_row(kind, int(learner_id))
    details = ilr_details_draft(details_row) if details_row else None
    if details is not None:
        history = (payload.get("draft") or {}).get(HISTORY_KEY) or []
        effective = dict(apply_effective(details, history))
        if show_admin_dates and not show_signed_snapshot:
            effective["dateLevelAppliesFrom"] = education_date((payload.get("draft") or {}).get(EDUCATION_KEY))
            if not effective.get("dateStatusApplies"):
                effective["dateStatusApplies"] = employment_first_saved_date(
                    (payload.get("draft") or {}).get(EMPLOYMENT_FIRST_SAVED_KEY))
        payload["draft"] = {
            **(payload.get("draft") or {}),
            ILR_DETAILS_KEY: effective,
        }
    if kind == 'apprenticeship' and show_signed_snapshot:
        snapshot = signed_snapshot(int(learner_id), row=details_row)
        pending = (snapshot or {}).get('correctionPending') or {}
        payload['meta']['ilrCorrectionToken'] = pending.get('id', '')
        payload['meta']['ilrFinalisedAt'] = snapshot.get('finalisedAt', '') if snapshot else ''
        payload['meta']['ilrLegacyReadOnly'] = bool(
            not snapshot and learner and legacy_review_required(learner, int(learner_id), draft=stored_draft)
        )
        if snapshot:
            payload['draft'] = {**(payload.get('draft') or {}),
                                'personalDetails': snapshot['personalDetails'],
                                ILR_DETAILS_KEY: effective if details is not None else snapshot[ILR_DETAILS_KEY]}
            custom = dict((payload['draft'].get('custom') or {}))
            custom = {**(snapshot.get('ilrCustom') or {}), **custom}
            payload['draft']['custom'] = custom
    if HISTORY_KEY in (payload.get('draft') or {}):
        payload['draft'] = {**payload['draft'], HISTORY_KEY: public_history(payload['draft'][HISTORY_KEY])}
    if payload.get('draft'):
        payload['draft'] = {key: value for key, value in payload['draft'].items() if key not in SERVER_DATE_KEYS}
    from .eligibility_prefill import add_defaults
    add_defaults(payload, kind, int(learner_id), include_source=True)
    if kind == 'apprenticeship' and payload.get('prefill'):
        from .eligibility_answer_policy import display
        payload['answers'] = display(
            payload.get('answers'), payload['prefill'], stored_draft.get(ANSWER_HISTORY_KEY),
            signed=bool(ilr_row and (ilr_row.learner_signed or ilr_row.provider_signed or ilr_row.completed)))
    if learner is not None:
        payload['draft'] = {**(payload.get('draft') or {}), 'personalDetails': current_personal(
            learner, (payload.get('draft') or {}).get('personalDetails'))}
    if learner is not None and kind == 'apprenticeship':
        policy, displayed = ilr_field_policy.public_read(learner, payload['draft'], payload.get('prefill'))
        payload['meta']['ilrFieldPolicy'] = policy
        payload['draft'].update(displayed)
    if kind == 'apprenticeship' and payload.get('prefill'):
        from .wizard_prefill import wizard_defaults
        extended_signed = bool(ilr_row and (ilr_row.learner_signed or ilr_row.provider_signed or ilr_row.completed))
        meta = payload['meta']
        with connections['enrolment'].cursor() as cursor:
            configured = wizard_defaults(
                cursor, int(learner_id), payload,
                signed_ilr=bool(meta.get('ilrFinalisedAt') or meta.get('ilrLegacyReadOnly') or extended_signed),
                signed_extended=extended_signed,
            )
        if configured:
            payload['wizardPrefill'] = configured
    if payload.get('prefill'):
        payload['prefill'].pop('_sourceDraft', None)
        payload['prefill'].pop('_sourceAnswers', None)
    if payload.get('draft'):
        payload['draft'] = {key: value for key, value in payload['draft'].items()
                            if key not in (ARCHIVE_KEY, UPLOADS_KEY, ANSWER_HISTORY_KEY, ANSWER_ORIGINAL_KEY, *ilr_field_policy.SERVER_KEYS)}
    return payload


def _begin_ilr_correction(kind, learner_id, learner_name, learner, account, signed):
    """Called under the learner row lock. Keep the old signed version immutable.

    Only a learner's explicit correction action starts this transaction. Existing
    answers in every other step and issued documents are left untouched.
    """
    payload = _read_extended_ilr_row(kind, learner_id, learner_name)
    current = deepcopy(payload.get('draft') or {})
    original = deepcopy(signed) if signed else {
        'personalDetails': deepcopy(current.get('personalDetails') or {}),
        ILR_DETAILS_KEY: deepcopy(read_ilr_details(kind, learner_id) or {}),
        'ilrCustom': {key: value for key, value in (current.get('custom') or {}).items()
                      if key in published_ilr_custom_keys()},
        'finalisedAt': '', 'historical': True,
    }
    if 'finalisedBy' not in original:
        original['finalisedBy'] = WizardIlrLearnerDetails.objects.filter(
            learner_kind=kind, learner_id=learner_id).values_list('ilr_finalised_by', flat=True).first()
    pending = {'id': str(uuid4()), 'startedAt': timezone.now().isoformat(), 'startedBy': account.id}
    # Signature images and declarations must be given again, never reused or
    # automatically dated. The previous originals remain in ilr_signed_snapshot.
    personal = {**original['personalDetails'], 'signature': '', 'signatureDate': '', 'signatureDeclaration': None}
    details = {**original[ILR_DETAILS_KEY], 'signature': None, 'signatureDate': ''}
    current.update(personalDetails=personal, ilrDetails=details)
    current['custom'] = {**(current.get('custom') or {}), **(original.get('ilrCustom') or {})}
    project_draft(kind, learner_id, {'personalDetails': personal, ILR_DETAILS_KEY: details})
    ExtendedIlr.objects.update_or_create(learner_kind=kind, learner_id=learner_id,
                                       defaults={'learner_name': learner_name, 'wizard_draft': without_ilr_details(current)})
    updated = WizardIlrLearnerDetails.objects.filter(learner_kind=kind, learner_id=learner_id).update(
        ilr_signed_snapshot={**original, 'correctionPending': pending})
    if updated != 1:
        raise DatabaseError('ILR details row missing during correction.')
    return read_extended_ilr(kind, learner_id, learner_name, True, learner)


def _read_extended_ilr_row(kind, learner_id, learner_name, include_ilr_and_plr=True, *, row=_UNREAD_ILR):
    if row is _UNREAD_ILR:
        row = ExtendedIlr.objects.filter(learner_kind=kind, learner_id=learner_id).first()
    if row is None:
        # No ILR row, but the per-step tables may still hold a partly-filled
        # wizard (e.g. a learner who only completed Personal Details).
        payload = _empty_payload(kind, int(learner_id), learner_name)
        projected = read_projection(kind, int(learner_id), include_ilr_and_plr=include_ilr_and_plr)
        if projected:
            payload["draft"] = projected
        return payload

    payload = _payload(row)
    # Rows written before Wizard_draft existed have an empty draft; rebuild it
    # from the per-step tables so nothing looks lost in the wizard.
    if not payload["draft"]:
        payload["draft"] = read_projection(kind, int(learner_id), include_ilr_and_plr=include_ilr_and_plr)
    # Personal details now live in this same draft. A projection read cannot
    # recover a missing personalDetails section and would load unrelated tables.
    if payload['draft'] and 'skillsRadar' not in payload['draft']:
        # Older partial draft writers may have left radar answers only in the
        # per-step tables. Recover them without replacing other saved sections.
        from .skills_radar.service import read_legacy_radar
        radar = read_legacy_radar(kind, int(learner_id))
        if radar is not None:
            payload['draft'] = {**payload['draft'], 'skillsRadar': radar}
    return payload


@enrolment_login_required
@csrf_exempt
def extended_ilr(request, kind, learner_id):
    model = KINDS.get(kind)
    if model is None:
        return _error(f"Unknown learner kind '{kind}'. Expected one of: {', '.join(sorted(KINDS))}.", 400)

    try:
        learner = model.objects.filter(pk=learner_id).first()
    except DatabaseError:
        return _error('The learner could not be loaded. Please try again.', 503)
    if learner is None:
        return _error("Learner not found.", 404)
    learner_name = _s(learner.username)

    if request.method == "GET":
        try:
            own = getattr(getattr(request, 'login_account', None), 'role', None) == 'learner'
            account = getattr(request, 'login_account', None)
            admin_dates = bool(account and account.role == 'admin' and account.subject_type == 'staff'
                               and account.is_active) or bool(getattr(getattr(request, 'user', None), 'is_superuser', False))
            payload = read_extended_ilr(kind, learner_id, learner_name, own, learner,
                                        show_admin_dates=admin_dates)
            payload['meta']['canEditUln'] = can_edit_uln(request)
            return JsonResponse(payload)
        except DatabaseError:
            return _error('Your answers could not be loaded. Please try again.', 503)

    if request.method in ("PUT", "PATCH", "POST"):
        if not request.body:
            return _error("Request body is required.", 400)
        if len(request.body) > MAX_ANSWERS_BYTES:
            return _error("Payload too large.", 413)
        try:
            body = json.loads(request.body)
        except ValueError:
            return _error("Request body must be valid JSON.", 400)
        if not isinstance(body, dict):
            return _error("Request body must be a JSON object.", 400)
        validate_extended = body.get('validateExtendedIlr', False)
        if not isinstance(validate_extended, bool):
            return _error("'validateExtendedIlr' must be a boolean.", 400)
        revise = body.get('reviseIlr') is True
        if revise and set(body) - {'reviseIlr', 'expectedIlrFinalisedAt'}:
            return _error('Start the ILR correction separately before saving answers.', 400)
        uln_update = body.get('ulnUpdate')
        record_change = body.get('plrRecordChange')
        if 'plrRecordChange' in body:
            if not can_edit_uln(request):
                return _error('Only an authorized enrolment Admin can edit or delete PLR records.', 403)
            if (not isinstance(record_change, dict) or record_change.get('action') not in ('edit', 'delete')
                    or not isinstance(record_change.get('id'), str) or not record_change['id']
                    or not isinstance(record_change.get('expected'), dict)
                    or not isinstance(body.get('draft'), dict) or not isinstance(body['draft'].get('plr'), dict)):
                return _error('Provide a valid PLR record operation.', 400)
        if 'ulnUpdate' in body:
            if not can_edit_uln(request):
                return _error('Only an authorized enrolment Admin can update the ULN.', 403)
            if (not isinstance(uln_update, dict) or not valid_uln(uln_update.get('value'))
                    or not isinstance(uln_update.get('expected'), str)):
                return _error('ULN must be empty or contain exactly 10 digits.', 400)
            if (not isinstance(body.get('draft'), dict) or not isinstance(body['draft'].get('plr'), dict)
                    or not isinstance(body['draft']['plr'].get('records'), list)):
                return _error('Load the Personal Learning Record before updating its ULN.', 400)

        # `answers` is the ILR step and is optional, mirroring `draft` below: a
        # client that only wants to save the other steps omits it, and the
        # stored answers (and the signature/`completed` flags derived from them)
        # are left untouched rather than wiped. Only a full replacement is ever
        # applied — the ILR is a signed compliance record, so a *partial*
        # answers object must never land here and silently drop the rest. We
        # therefore no longer fall back to treating the whole body as answers:
        # that fallback meant an ILR-unaware caller sending {draft: ...} had its
        # entire body (draft and all) written into `answers`, corrupting the
        # record and clearing the signed flags.
        answers = body.get("answers")
        if answers is not None and not isinstance(answers, dict):
            return _error("'answers' must be a JSON object.", 400)
        contact = answers.get('contact') if answers is not None else None
        whatsapp = contact.get('byWhatsApp') if isinstance(contact, dict) else None
        if whatsapp is not None and not isinstance(whatsapp, bool):
            return _error('Choose Yes or No for contact by WhatsApp.', 400)

        # The wizard's other steps. Optional for the same reason: omitting the
        # key leaves any stored draft alone rather than wiping it.
        draft = body.get("draft")
        if draft is not None and not isinstance(draft, dict):
            return _error("'draft' must be a JSON object.", 400)
        if draft is not None:
            draft = {key: value for key, value in draft.items() if key not in (*ilr_field_policy.SERVER_KEYS, ANSWER_HISTORY_KEY, ANSWER_ORIGINAL_KEY)}
        if validate_extended and draft is None:
            return _error('Provide the wizard draft when continuing from Extended ILR.', 400)
        merge_draft = body.get('mergeDraft', False)
        if not isinstance(merge_draft, bool) or (merge_draft and (
                draft is None or body.get('finalizeIlr') or body.get('reviseIlr')
                or body.get('skillsRadarCheckpoint') or body.get('submitted')
                or 'ulnUpdate' in body or 'plrRecordChange' in body)):
            return _error('Partial drafts cannot finalise or change controlled records.', 400)
        if draft is not None:
            reserved = set(SERVER_PLR_KEYS) | SERVER_DATE_KEYS
            draft = {key: value for key, value in draft.items() if key not in reserved}

        layout_version = body.get("layoutVersion")
        if layout_version is not None and (not isinstance(layout_version, int) or isinstance(layout_version, bool) or layout_version < 1):
            return _error("'layoutVersion' must be a positive integer or null.", 400)
        layout_token = body.get("layoutToken")
        if layout_version is not None:
            try:
                token_data = signing.loads(layout_token, salt="enrolment.wizard-layout.learner-version")
            except (signing.BadSignature, TypeError):
                return _error("The wizard version reference is invalid. Reload the wizard before saving.", 409)
            if token_data != {"kind": kind, "learnerId": int(learner_id), "version": layout_version}:
                return _error("The wizard version reference does not match this learner. Reload before saving.", 409)
        checkpoint = body.get("skillsRadarCheckpoint", False)
        submitted = body.get("submitted", False)
        if not isinstance(checkpoint, bool) or not isinstance(submitted, bool):
            return _error("'skillsRadarCheckpoint' and 'submitted' must be boolean values.", 400)
        if submitted and _s(getattr(learner, "onboarding_status", "")).lower() not in {"submitted", "completed"}:
            return _error("The learner must be marked submitted before recording the submitted wizard version.", 409)

        if answers is None and draft is None and not (checkpoint or submitted or revise):
            return _error("Provide 'answers' and/or 'draft' to save.", 400)

        account = getattr(request, 'login_account', None)
        learner_owner_write = bool(account and account.role == 'learner')
        learner_write = bool(learner_owner_write and kind == 'apprenticeship')
        admin_correction = kind == 'apprenticeship' and ilr_field_policy.admin_actor(request)
        if draft is not None and ILR_DETAILS_KEY in draft:
            if kind == 'apprenticeship':
                if not isinstance(draft[ILR_DETAILS_KEY], dict):
                    return _error('ILR details must be an object.', 400)
            else:
                try:
                    validate_ilr_additions(draft[ILR_DETAILS_KEY])
                except ValueError as exc:
                    return _error(str(exc), 400)

        radar_autosave = body.get('skillsRadarAutosave', False)
        include_impact = body.get('includeRadarImpact', False)
        if type(radar_autosave) is not bool or type(include_impact) is not bool or (include_impact and not radar_autosave):
            return _error('Provide a valid Skills Radar autosave.', 400)
        if radar_autosave:
            from .wizard_steps import LEVEL_SCORES
            if not learner_owner_write:
                return _error('Only the learner can save their Skills Radar answers here.', 403)
            radar = (draft or {}).get('skillsRadar')
            ratings = radar.get('assessments') if isinstance(radar, dict) else None
            if (not merge_draft or answers is not None or validate_extended or revise or
                    set(draft or {}) - {'skillsRadar', 'programmeChangeRevision'} or
                    not isinstance(ratings, dict) or not ratings or any(
                        not key or not isinstance(level, str) or level not in LEVEL_SCORES for key, level in ratings.items())):
                return _error('Provide valid Skills Radar ratings to save.', 400)
            try:
                return _save_radar_ratings(kind, learner_id, model, draft, ratings, layout_version,
                                           body.get('ilrCorrectionToken'), include_impact)
            except model.DoesNotExist:
                return _error('Learner not found.', 404)
            except DatabaseError:
                return _error('Your answers could not be saved. Please try again.', 503)
            except (CatalogueError, LayoutError) as exc:
                return _error(str(exc), 409)
        if draft is not None and 'yourModulesProposal' in draft:
            if not learner_write:
                # Staff review this learner-owned proposal without replacing it.
                draft = {key: value for key, value in draft.items() if key != 'yourModulesProposal'}
            elif draft['yourModulesProposal'] is not None:
                from programme_suitability.your_modules import learner_data
                from programme_suitability.your_modules_proposal import context, validate, ProposalError
                try:
                    module_data = learner_data(kind, int(learner_id))
                    if module_data['status'] != 'ready':
                        draft = {**draft, 'yourModulesProposal': None}
                    else:
                        module_context = context(kind, int(learner_id), module_data,
                                                 radar_draft=draft.get('skillsRadar'))
                        if not module_context['excludedModuleIds']:
                            draft = {**draft, 'yourModulesProposal': None, 'yourModulesSelectionRequired': False}
                        elif (isinstance(draft['yourModulesProposal'], dict) and
                                draft['yourModulesProposal'].get('contextKey') != module_context['contextKey']):
                            # Cohort rollover, edited Radar answers or new
                            # catalogue content clears the earlier proposal.
                            draft = {**draft, 'yourModulesProposal': None}
                        else:
                            draft = {**draft, 'yourModulesProposal': validate(
                                module_data, module_context, draft['yourModulesProposal'])}
                except ProposalError as exc:
                    return _error(str(exc), 409)
                except DatabaseError:
                    return _error('Could not verify Your Modules. Please retry.', 503)
        if learner_owner_write and draft is not None and isinstance(draft.get(ILR_DETAILS_KEY), dict):
            # Never accept staff-owned funding identifiers back from a learner's
            # browser, including a stale copy returned by an earlier GET.
            draft = {**draft, ILR_DETAILS_KEY: {
                key: value for key, value in strip_staff_fields(draft[ILR_DETAILS_KEY]).items()
                if key != 'dateLevelAppliesFrom'}}
        finalise = body.get('finalizeIlr') is True
        if revise:
            return _error('Only an authorised administrator can correct a completed ILR.', 403)
        if revise and not learner_write:
            return _error('Only the apprenticeship learner can start their ILR correction.', 403)
        if finalise and not learner_write:
            return _error('Only the apprenticeship learner can finalise their ILR.', 403)
        if finalise and (not draft or not isinstance(draft.get('personalDetails'), dict)
                         or not isinstance(draft.get(ILR_DETAILS_KEY), dict)):
            return _error('Complete the ILR before signing and continuing.', 400)

        if draft is not None and 'programmeModules' in draft:
            from programme_suitability.configuration import ConfigurationError
            from programme_suitability.modules_service import validate_choices
            try:
                draft['programmeModules'] = validate_choices(kind, int(learner_id), draft['programmeModules'])
            except ConfigurationError as exc:
                return _error(str(exc), 400)
            except DatabaseError:
                return _error('Could not verify module choices. Please retry.', 503)

        try:
            with transaction.atomic(using="enrolment"):
                plr_error = None
                if uln_update is not None:
                    reserve_uln(uln_update['value'], int(learner_id))
                if learner_write or draft is not None or uln_update is not None or record_change is not None:
                    # All freshness reads and writes share this learner lock.
                    learner = model.objects.select_for_update().get(pk=learner_id)
                policy_state = None
                policy_saved_row = None
                policy_prefill = None
                policy_signed = None
                if kind == 'apprenticeship' and draft is not None:
                    # Older wizard tabs can still submit this retired answer.
                    # Keep its stored value, but never treat it as a new edit.
                    if isinstance(draft.get(ILR_DETAILS_KEY), dict):
                        draft = {**draft, ILR_DETAILS_KEY: {
                            key: value for key, value in draft[ILR_DETAILS_KEY].items()
                            if key != 'postcodePriorToEnrolment'}}
                    policy_saved_row = ExtendedIlr.objects.filter(learner_kind=kind, learner_id=learner_id).first()
                    policy_saved = dict(policy_saved_row.wizard_draft or {}) if policy_saved_row else {}
                    policy_details = read_ilr_details(kind, int(learner_id))
                    from .ilr_health import HISTORICAL_PRIOR_ATTAINMENT
                    selected_level = (draft.get(ILR_DETAILS_KEY) or {}).get('highestQualification')
                    if (selected_level in HISTORICAL_PRIOR_ATTAINMENT
                            and selected_level != (policy_details or {}).get('highestQualification')):
                        return _error('Choose a current Education Level option.', 400)
                    from .eligibility_prefill import defaults as eligibility_defaults
                    policy_prefill = eligibility_defaults(int(learner_id), include_source=True)
                    policy_signed = signed_snapshot(int(learner_id))
                    if policy_signed:
                        # Signed evidence is the signature authority even for a
                        # historical partial writer that omitted this section.
                        personal = dict(policy_saved.get('personalDetails') or {})
                        for name in ilr_field_policy.SIGNATURE_KEYS:
                            if name in policy_signed['personalDetails']:
                                personal[name] = policy_signed['personalDetails'][name]
                        policy_saved['personalDetails'] = personal
                    try:
                        policy_state, policy_canonical = ilr_field_policy.accept(
                            learner, policy_saved, draft, policy_prefill, request,
                            details=policy_details,
                            finalised=bool(policy_signed),
                            custom_keys=published_ilr_custom_keys() if draft.get('custom') else ())
                    except ilr_field_policy.PolicyError as exc:
                        return _error(str(exc), 403)
                    for section in ('personalDetails', ILR_DETAILS_KEY):
                        if isinstance(draft.get(section), dict):
                            draft = {**draft, section: {**policy_canonical[section], **draft[section]}}
                    if isinstance(draft.get('custom'), dict):
                        draft = {**draft, 'custom': {**policy_canonical['custom'], **draft['custom']}}
                    if isinstance(draft.get('personalDetails'), dict):
                        draft['personalDetails'] = ilr_field_policy.personal_aliases(
                            draft['personalDetails'], draft.get(ILR_DETAILS_KEY) or policy_canonical[ILR_DETAILS_KEY])
                elif learner_owner_write and isinstance((draft or {}).get('personalDetails'), dict):
                    # Neither an old tab nor a forged draft owns current identity.
                    draft = {**draft, 'personalDetails': current_personal(learner, draft['personalDetails'])}
                if kind == 'apprenticeship' and isinstance((draft or {}).get(ILR_DETAILS_KEY), dict):
                    # Validate the effective answers after protected eligibility
                    # values are restored. Working hours depend on employment status.
                    try:
                        validate_ilr_additions(draft[ILR_DETAILS_KEY])
                    except ValueError as exc:
                        return _error(str(exc), 400)
                plr_state = read_plr(kind, int(learner_id)) if (
                    not merge_draft or 'plr' in (draft or {})) else {}
                if plr_state.get('loadError'):
                    plr_error = plr_state['loadError']
                if record_change is not None and (plr_error or (draft or {}).get('plr', {}).get('loadError')):
                    return _error(PLR_LOAD_ERROR, 503)
                if uln_update is not None:
                    if plr_error or (draft or {}).get('plr', {}).get('loadError'):
                        return _error(PLR_LOAD_ERROR, 503)
                    if plr_state['uln'] != uln_update['expected']:
                        return _error('The ULN has changed. Reload the enrolment page before updating it.', 409)
                if isinstance((draft or {}).get('plr'), dict) and not plr_error:
                    # Ignore stale/forged ULNs in ordinary drafts from either interface.
                    draft = {**draft, 'plr': {**draft['plr'], 'uln': uln_update['value'] if uln_update else plr_state['uln']}}
                if submitted and plr_error:
                    return _error(PLR_LOAD_ERROR, 503)
                layout_snapshot = None
                if layout_version is not None:
                    with connections["enrolment"].cursor() as cursor:
                        version_row = read_version(cursor, layout_version)
                    if version_row is None:
                        return _error("The wizard version used for these answers is unavailable. Reload the wizard before saving.", 409)
                    layout_snapshot = version_row[1]
                # Serialize *every* learner save with Sign + Next. An old tab
                # cannot win a race after the signed snapshot is committed.
                # Main's catalogue pinning also requires this lock for drafts.
                if learner_write or draft is not None:
                    from programme_suitability.programme_change import stale_draft_message
                    stale = stale_draft_message(kind, int(learner_id), draft)
                    if stale:
                        return _error(stale, 409)
                signed = (policy_signed if policy_state is not None else signed_snapshot(int(learner_id))) if kind == 'apprenticeship' else None
                legacy = bool(learner_write and not signed and legacy_review_required(learner, int(learner_id)))
                pending = (signed or {}).get('correctionPending') or {}
                previous_signed = signed if pending else None
                if revise:
                    if pending or not (signed or legacy):
                        return _error('Reload the ILR before starting a correction.', 409)
                    if body.get('expectedIlrFinalisedAt') != ((signed or {}).get('finalisedAt') or ''):
                        return _error('Your ILR has changed. Reload before correcting it.', 409)
                    if signed:
                        try:
                            # A legacy snapshot must contain the required values
                            # itself; a fallback from today's profile is not a
                            # complete historical signed copy.
                            strict = {**signed, 'personalDetails': {**dict.fromkeys(
                                ('dob', 'title', 'currentPostcode', 'country', 'addressLine1', 'addressLine3', 'phone'), ''),
                                **signed['personalDetails']}}
                            validate_finalisation(strict, learner)
                        except ValueError:
                            pass  # A historical incomplete version may be completed and re-signed.
                        else:
                            return _error('Your ILR is complete and signed. You can review it, but it can no longer be changed.', 409)
                    return JsonResponse(_begin_ilr_correction(kind, int(learner_id), learner_name, learner, account, signed))
                if pending:
                    # Retired learner correction drafts never reopen a completed
                    # ILR or replace its original signature/finalisation event.
                    if finalise or body.get('ilrCorrectionToken') or any(
                            key in (draft or {}) for key in ('personalDetails', ILR_DETAILS_KEY)):
                        return _error('Only an authorised administrator can correct a completed ILR.', 403)
                elif body.get('ilrCorrectionToken'):
                    return _error('This ILR correction has already finished. Reload before saving.', 409)
                if signed and admin_correction and finalise:
                    return _error('An administrator cannot replace the learner\'s signed ILR.', 409)
                if signed and not admin_correction:
                    for key in ('personalDetails', ILR_DETAILS_KEY):
                        expected = (policy_canonical[key] if policy_state is not None else
                                    current_personal(learner, signed[key]) if key == 'personalDetails' else signed[key])
                        if draft is not None and key in draft and any(
                                value != expected.get(name) for name, value in draft[key].items()):
                            return _error('Your ILR has been signed and can no longer be changed.', 409)
                    protected_custom_keys = published_ilr_custom_keys()
                    incoming_custom = (draft or {}).get('custom') or {}
                    # The signed snapshot is immutable evidence, not today's
                    # authorised answer after an Admin correction. The policy
                    # already validates changes against current stored answers.
                    current_custom = (policy_canonical.get('custom') or {}) if policy_state is not None else {}
                    if any(key in incoming_custom and incoming_custom[key] != current_custom.get(key)
                           for key in protected_custom_keys):
                        return _error('Your ILR has been signed and can no longer be changed.', 409)
                    if finalise:
                        try:
                            validate_finalisation({**signed,
                                'personalDetails': current_personal(learner, signed['personalDetails']),
                                ILR_DETAILS_KEY: policy_canonical[ILR_DETAILS_KEY] if policy_state is not None else signed[ILR_DETAILS_KEY]}, learner)
                        except ValueError:
                            return _error('Complete the required ILR answers using correction and sign again before continuing.', 409)
                        return JsonResponse(read_extended_ilr(kind, learner_id, learner_name, True, learner))
                    # Later wizard steps stay editable. Do not rewrite signed
                    # sections (or staff's later corrections) from this learner
                    # request, even when it carries an unchanged stale copy.
                    draft = {key: value for key, value in draft.items()
                             if key not in ('personalDetails', ILR_DETAILS_KEY)} if draft is not None else None
                    if draft is not None and 'custom' in draft:
                        draft['custom'] = {key: value for key, value in (draft['custom'] or {}).items()
                                           if key not in protected_custom_keys}
                elif legacy:
                    if finalise or (draft is not None and any(key in draft for key in ('personalDetails', ILR_DETAILS_KEY))):
                        return _error('This historical ILR is read-only pending review.', 409)
                    protected_custom_keys = published_ilr_custom_keys()
                    if any(key in protected_custom_keys for key in ((draft or {}).get('custom') or {})):
                        return _error('This historical ILR is read-only pending review.', 409)
                elif finalise:
                    try:
                        validate_finalisation(draft, learner)
                        if previous_signed:
                            validate_correction_signature(draft, previous_signed)
                    except ValueError as exc:
                        return _error(str(exc), 400)

                profile = {}
                if isinstance((draft or {}).get('personalDetails'), dict) and (not signed or admin_correction) and not legacy and (not learner_owner_write or kind == 'apprenticeship'):
                    personal = draft['personalDetails']
                    try:
                        profile = clean_profile(personal if kind == 'apprenticeship' else {
                            key: personal[key] for key in ('dob', 'phone') if key in personal
                            and (key != 'phone' or not str(learner.phone_number or '').strip())
                        }, learner, editable_dob=kind == 'apprenticeship', allow_owned_clears=kind == 'apprenticeship')
                    except ValueError as exc:
                        return _error(str(exc), 400)
                    draft = {**draft, 'personalDetails': without_profile_fields(personal)}
                    profile = {key: value for key, value in profile.items() if getattr(learner, key, None) != value}
                    if kind == 'apprenticeship':
                        try:
                            profile.update(ilr_field_policy.identity_updates(personal, draft.get(ILR_DETAILS_KEY) or {}, learner))
                        except ilr_field_policy.PolicyError as exc:
                            return _error(str(exc), 400)
                        normalised = transport_profile(profile)
                        normalised.update({key: ' '.join(personal[key].split()) for key in ('firstName', 'lastName')
                                           if key in personal})
                        draft['personalDetails'].update(normalised)
                        if policy_state:
                            for key, value in normalised.items():
                                entry = policy_state[ilr_field_policy.KEY]['fields'].get(f'personalDetails.{key}')
                                if entry:
                                    entry['valueHash'] = ilr_field_policy.fingerprint(value)
                defaults = {"learner_name": learner_name}
                stored_row = None
                answer_saved_row = (policy_saved_row if policy_saved_row is not None else
                                    ExtendedIlr.objects.filter(learner_kind=kind, learner_id=learner_id).first())
                answer_history = None
                answer_original = None
                if answers is not None:
                    from .extended_ilr_validation import validate_next_of_kin_email
                    try:
                        validate_next_of_kin_email(answers, ((draft or {}).get('personalDetails') or {}).get('email') or getattr(learner, 'email', ''))
                    except ValueError as exc:
                        return _error(str(exc), 400)
                    if kind == 'apprenticeship':
                        from .eligibility_answer_policy import accept
                        source = policy_prefill
                        if source is None:
                            from .eligibility_prefill import defaults as eligibility_defaults
                            source = eligibility_defaults(int(learner_id), include_source=True)
                        old_draft = (answer_saved_row.wizard_draft or {}) if answer_saved_row else {}
                        old_answers = (getattr(answer_saved_row, 'answers', None) or {}) if answer_saved_row else {}
                        signed_answers = bool(answer_saved_row and (getattr(answer_saved_row, 'learner_signed', False)
                            or getattr(answer_saved_row, 'provider_signed', False) or getattr(answer_saved_row, 'completed', False)))
                        try:
                            answers, answer_history, corrected = accept(
                                answers, old_answers, source, old_draft.get(ANSWER_HISTORY_KEY),
                                admin=admin_correction, actor=ilr_field_policy.actor_id(request), signed=signed_answers)
                        except ValueError as exc:
                            return _error(str(exc), 403)
                        if corrected and signed_answers and ANSWER_ORIGINAL_KEY not in old_draft:
                            answer_original = deepcopy(old_answers)
                    defaults["answers"] = answers
                    defaults.update(_signature_state(answers))
                    defaults.update(_next_of_kin_state(answers))
                if draft is not None:
                    stored_row = answer_saved_row
                    previous = (stored_row.wizard_draft or {}) if stored_row else {}
                    if validate_extended or (submitted and kind == 'apprenticeship'):
                        from .extended_ilr_validation import validate_extended_ilr
                        if layout_snapshot is None:
                            from .wizard_layout import effective_layout
                            with connections['enrolment'].cursor() as cursor:
                                current_layout = effective_layout(cursor, kind, int(learner_id))
                            validation_layout = current_layout[1] if current_layout else {}
                        else:
                            validation_layout = layout_snapshot
                        try:
                            validate_extended_ilr(answers if answers is not None else stored_row.answers if stored_row else {},
                                                  validation_layout, {**previous, **draft})
                        except ValueError as exc:
                            return _error(str(exc), 400)
                    incoming_details = draft.get(ILR_DETAILS_KEY) if isinstance(draft.get(ILR_DETAILS_KEY), dict) else None
                    first_dates = first_save_updates(
                        previous, read_ilr_details(kind, int(learner_id)) if learner_owner_write and incoming_details is not None else None,
                        incoming_details, learner_write=learner_owner_write, now=timezone.now())
                    if incoming_details is not None and 'dateLevelAppliesFrom' in incoming_details:
                        admin_account = getattr(request, 'login_account', None)
                        admin_write = bool(admin_account and admin_account.role == 'admin'
                                           and admin_account.subject_type == 'staff') or bool(
                            getattr(getattr(request, 'user', None), 'is_superuser', False))
                        if admin_write:
                            try:
                                first_dates[EDUCATION_KEY] = correct_education_date(
                                    previous.get(EDUCATION_KEY) or first_dates.get(EDUCATION_KEY),
                                    incoming_details['dateLevelAppliesFrom'],
                                    actor_id=getattr(admin_account, 'subject_id', None)
                                    or getattr(getattr(request, 'user', None), 'pk', None),
                                    actor=str(getattr(admin_account, 'email', '')
                                              or getattr(getattr(request, 'user', None), 'username', '')),
                                    now=timezone.now())
                            except ValueError as exc:
                                return _error(str(exc), 400)
                        draft = {**draft, ILR_DETAILS_KEY: {
                            key: value for key, value in incoming_details.items() if key != 'dateLevelAppliesFrom'}}
                    for key in SERVER_DATE_KEYS:
                        if key in previous:
                            draft[key] = previous[key]
                        elif key in first_dates:
                            draft[key] = first_dates[key]
                    if EDUCATION_KEY in first_dates:
                        draft[EDUCATION_KEY] = first_dates[EDUCATION_KEY]
                    deleted_records = previous.get(DELETED_KEY) or {}
                    # PLR has its own savepoint. A failed read/write must never
                    # turn an unavailable collection into a replacement list.
                    if isinstance(draft.get('plr'), dict) and draft['plr'].get('loadError'):
                        plr_error = PLR_LOAD_ERROR
                    history = previous.get(HISTORY_KEY) or []
                    if not learner_owner_write and isinstance(draft.get(ILR_DETAILS_KEY), dict):
                        try:
                            managed_record = staff_record_for_write(
                                draft[ILR_DETAILS_KEY], learner, history
                            )
                            history = append_record(history, managed_record)
                        except ValueError as exc:
                            return _error(str(exc), 400)
                    # Reserved staff history survives every whole
                    # draft replacement. It is not a learner layout item.
                    if history or HISTORY_KEY in previous:
                        draft = {**draft, HISTORY_KEY: history}
                    stored = previous
                    if 'skillsRadar' in draft and 'skillsRadar' not in stored:
                        from .skills_radar.service import read_legacy_radar
                        radar = read_legacy_radar(kind, int(learner_id))
                        if radar is not None:
                            stored = {**stored, 'skillsRadar': radar}
                    from .skills_radar.service import prepare_answers
                    if not merge_draft or 'skillsRadar' in draft:
                        prepare_answers(kind, learner, draft, stored)
                    if 'plr' in draft and not plr_error:
                        try:
                            with transaction.atomic(using='enrolment'):
                                # Already read under the SAME learner lock above.
                                canonical = plr_state
                                if canonical.get('loadError'):
                                    raise DatabaseError('PLR unavailable')
                                plr_projection = {key: value for key, value in draft['plr'].items() if key != 'uln'}
                                if uln_update is not None:
                                    plr_projection['uln'] = uln_update['value']
                                trusted_types = {r['id']: r.get('recordType') or 'Manual' for r in (previous.get('plr') or {}).get('records', []) if isinstance(r, dict) and isinstance(r.get('id'), str)}
                                existing_records = {r['id']: r for r in canonical['records']}
                                needs_projection = bool(uln_update is not None or record_change is not None or 'plr' not in previous)
                                for index, record in enumerate(plr_projection.get('records') or []):
                                    record = record if isinstance(record, dict) else {}
                                    reference = str(record.get('id') or f'idx-{index}').strip()
                                    existing_record = existing_records.get(reference)
                                    if existing_record is None or (not existing_record.get('recordType') and not any(
                                        existing_record.get(key) for key in ('subject', 'qualificationType', 'placeOfStudy',
                                                                          'level', 'awardDate', 'grade', 'credits', 'startDate', 'endDate'))):
                                        needs_projection = True
                                        break
                                if needs_projection:
                                    project_draft(kind, int(learner_id), {'plr': plr_projection}, plr_deleted_refs=deleted_records, plr_record_types=trusted_types)
                                    canonical = read_plr(kind, int(learner_id))
                                if canonical.get('loadError'):
                                    raise DatabaseError('PLR unavailable')
                                if record_change is not None:
                                    canonical, deleted_records = apply_change(kind, int(learner_id), record_change, canonical, deleted_records)
                                draft = {**draft, 'plr': canonical}
                        except DatabaseError as exc:
                            log_plr_error(exc, 'save')
                            plr_error = PLR_LOAD_ERROR
                    if (submitted or record_change is not None) and plr_error:
                        raise DatabaseError('PLR unavailable during submission')
                    if plr_error:
                        draft = {key: value for key, value in draft.items() if key != 'plr'}
                    if 'cvJob' in draft:
                        from .cv_job_documents import normalise_gcse_choice
                        draft['cvJob'] = normalise_gcse_choice(kind, int(learner_id), draft['cvJob'])
                    if signed or legacy or merge_draft:
                        merged = {**previous, **without_ilr_details(draft)}
                        if 'custom' in draft:
                            merged['custom'] = {**(previous.get('custom') or {}), **(draft['custom'] or {})}
                        defaults["wizard_draft"] = merged
                    else:
                        defaults["wizard_draft"] = without_ilr_details(draft)
                    if 'plr' not in draft and 'plr' in previous:
                        defaults['wizard_draft'] = {**defaults['wizard_draft'], 'plr': previous['plr']}
                    if not learner_write and 'yourModulesProposal' in previous:
                        defaults['wizard_draft']['yourModulesProposal'] = previous['yourModulesProposal']
                    for key in SERVER_PLR_KEYS:
                        if key in previous:
                            defaults['wizard_draft'] = {**defaults['wizard_draft'], key: previous[key]}
                    for key in (ARCHIVE_KEY, UPLOADS_KEY):
                        if key in previous:
                            defaults['wizard_draft'][key] = previous[key]
                        else:
                            defaults['wizard_draft'].pop(key, None)
                    if deleted_records:
                        defaults['wizard_draft'] = {**defaults['wizard_draft'], DELETED_KEY: deleted_records}
                    defaults['wizard_draft'] = preserve_progress(defaults['wizard_draft'], previous)
                    if kind == 'apprenticeship' and 'personalDetails' not in defaults['wizard_draft'] and 'personalDetails' in previous:
                        defaults['wizard_draft']['personalDetails'] = previous['personalDetails']
                    for reserved in (*ilr_field_policy.SERVER_KEYS, ANSWER_HISTORY_KEY, ANSWER_ORIGINAL_KEY):
                        if policy_state is not None and reserved in policy_state:
                            defaults['wizard_draft'][reserved] = policy_state[reserved]
                        elif reserved in previous:
                            defaults['wizard_draft'][reserved] = previous[reserved]
                if answer_history is not None:
                    previous_document = (answer_saved_row.wizard_draft or {}) if answer_saved_row else {}
                    document = dict(defaults.get('wizard_draft', previous_document))
                    document[ANSWER_HISTORY_KEY] = answer_history
                    if answer_original is not None:
                        document[ANSWER_ORIGINAL_KEY] = answer_original
                    elif ANSWER_ORIGINAL_KEY in previous_document:
                        document[ANSWER_ORIGINAL_KEY] = previous_document[ANSWER_ORIGINAL_KEY]
                    defaults['wizard_draft'] = document
                    if stored_row is None:
                        stored_row = answer_saved_row
                if stored_row is not None:
                    # Already read under the learner lock above. A second
                    # update_or_create adds a redundant SELECT and savepoints.
                    row = stored_row
                    for key, value in defaults.items():
                        setattr(row, key, value)
                    row.save(update_fields=[*defaults, 'updated_at'])
                else:
                    row, _ = ExtendedIlr.objects.update_or_create(
                        learner_kind=kind,
                        learner_id=learner_id,
                        defaults=defaults,
                    )
                # Opening the wizard does not advance a Fresh learner. The
                # first committed draft save does, in the same transaction.
                if learner_write and draft is not None and learner.programme_status == 'Fresh user':
                    learner.programme_status = 'Onboarding'
                    learner.save(update_fields=['programme_status'])
                # Same transaction as the document, so the queryable per-step
                # tables can never disagree with the draft they came from.
                if draft is not None:
                    projected_draft = {key: value for key, value in draft.items() if key != 'plr'}
                    if isinstance(projected_draft.get(ILR_DETAILS_KEY), dict):
                        projected_draft[ILR_DETAILS_KEY] = {
                            key: value for key, value in projected_draft[ILR_DETAILS_KEY].items()
                            if key != 'postcodePriorToEnrolment'}
                    project_draft(kind, int(learner_id), projected_draft,
                                  personal_stored=True)
                    # The wizard builder's custom fields, into their own columns.
                    # Conditions on Extended ILR questions read the stored answers.
                    # Conditions may depend on another section. Evaluate them
                    # against the complete merged draft, even for partial saves.
                    project_custom_fields(kind, int(learner_id),
                                          {**row.wizard_draft, **draft} if merge_draft else draft,
                                          answers=row.answers, layout=layout_snapshot)
                if profile:
                    for attribute, value in profile.items():
                        setattr(learner, attribute, value)
                    learner.save(update_fields=list(profile))
                    if {'username', 'email'} & profile.keys():
                        from login.services import sync_account
                        sync_account('learner', learner.pk, subject=learner)
                if finalise:
                    finalised_at = timezone.now()
                    custom_keys = published_ilr_custom_keys()
                    record = learner_record(learner)
                    personal_snapshot = dict(draft['personalDetails'])
                    for key, record_key in {'dob': 'dateOfBirth', 'title': 'title',
                                            'currentPostcode': 'currentPostcode', 'country': 'country',
                                            'addressLine1': 'addressLine1', 'addressLine2': 'addressLine2',
                                            'addressLine3': 'addressLine3', 'addressLine4': 'addressLine4',
                                            'phone': 'telephone'}.items():
                        personal_snapshot.setdefault(key, record.get(record_key, ''))
                    snapshot = {
                        'personalDetails': personal_snapshot,
                        ILR_DETAILS_KEY: draft[ILR_DETAILS_KEY],
                        'ilrCustom': {key: value for key, value in (draft.get('custom') or {}).items()
                                      if key in custom_keys},
                        'learnerRecord': record,
                        'finalisedAt': finalised_at.isoformat(),
                        'finalisedBy': account.id,
                    }
                    if previous_signed:
                        # Retain every previous signature and its exact original
                        # snapshot. Never rewrite historical documents or dates.
                        original = {key: value for key, value in previous_signed.items()
                                    if key not in ('previousVersions', 'correctionPending')}
                        snapshot['previousVersions'] = [*(previous_signed.get('previousVersions') or []), original]
                    updated = WizardIlrLearnerDetails.objects.filter(
                        learner_kind=kind, learner_id=learner_id,
                    ).update(ilr_finalised_at=finalised_at,
                             ilr_finalised_by=account.id,
                             ilr_signed_snapshot=snapshot)
                    if updated != 1:
                        raise DatabaseError('ILR details row missing during finalisation.')
                if checkpoint or submitted:
                    with connections["enrolment"].cursor() as cursor:
                        record_layout_progress(
                            cursor,
                            kind,
                            int(learner_id),
                            layout_version,
                            checkpoint=checkpoint,
                            submitted=submitted,
                        )
        except DatabaseError:
            return _error('Your answers could not be saved. Please try again.', 503)
        except RecordChangeError as exc:
            return _error(str(exc), exc.status)
        except UlnAssignmentError as exc:
            return _error(str(exc), 409)
        except LayoutError as exc:
            return _error(str(exc), 409)
        except CatalogueError as exc:
            return _error(str(exc), 409)

        response = _payload(row)
        response['draft'] = {key: value for key, value in (response.get('draft') or {}).items()
                             if key not in SERVER_DATE_KEYS}
        if HISTORY_KEY in response['draft']:
            response['draft'][HISTORY_KEY] = public_history(response['draft'][HISTORY_KEY])
        response['meta']['canEditUln'] = can_edit_uln(request)
        if 'meta' in response and learner_write:
            response['meta']['ilrFinalisedAt'] = (snapshot['finalisedAt'] if finalise
                                                   else signed.get('finalisedAt', '') if signed else '')
            response['meta']['ilrLegacyReadOnly'] = legacy
            response['meta']['ilrCorrectionToken'] = pending.get('id', '') if not finalise else ''
        if 'draft' in response and draft is not None:
            stored = response['draft'] or {}
            if merge_draft and ILR_DETAILS_KEY not in draft:
                # The response primes the frontend's full wizard cache. Never
                # omit an unchanged signed/canonical section from that snapshot.
                unchanged_details = signed.get(ILR_DETAILS_KEY) if signed else read_ilr_details(kind, int(learner_id))
                if unchanged_details is not None:
                    stored = {**stored, ILR_DETAILS_KEY: unchanged_details}
            if ILR_DETAILS_KEY in draft:
                stored = {
                    **stored,
                    ILR_DETAILS_KEY: apply_effective(
                        draft[ILR_DETAILS_KEY], stored.get(HISTORY_KEY) or []
                    ),
                }
                admin_account = getattr(request, 'login_account', None)
                if (admin_account and admin_account.role == 'admin') or getattr(
                        getattr(request, 'user', None), 'is_superuser', False):
                    details_response = stored[ILR_DETAILS_KEY]
                    details_response['dateLevelAppliesFrom'] = education_date(
                        (row.wizard_draft or {}).get(EDUCATION_KEY))
                    if not details_response.get('dateStatusApplies'):
                        details_response['dateStatusApplies'] = employment_first_saved_date(
                            (row.wizard_draft or {}).get(EMPLOYMENT_FIRST_SAVED_KEY))
            if profile:
                stored = {**stored, 'personalDetails': {**(stored.get('personalDetails') or {}),
                                                       **transport_profile(profile)}}
            response['draft'] = stored
        if plr_error:
            response['draft'] = {**(response.get('draft') or {}), 'plr': {'loadError': plr_error}}
        response['draft'] = {**(response.get('draft') or {}), 'personalDetails': current_personal(
            learner, (response.get('draft') or {}).get('personalDetails'))}
        if kind == 'apprenticeship':
            if policy_state is None:
                from .eligibility_prefill import defaults as eligibility_defaults
                policy_prefill = eligibility_defaults(int(learner_id), include_source=True)
            policy_draft = {**response['draft'], **{key: row.wizard_draft.get(key) for key in ilr_field_policy.SERVER_KEYS
                                                   if key in (row.wizard_draft or {})}}
            policy, displayed = ilr_field_policy.public_read(learner, policy_draft, policy_prefill)
            response['meta']['ilrFieldPolicy'] = policy
            response['draft'].update(displayed)
        response['draft'] = {key: value for key, value in response['draft'].items()
                             if key not in (ARCHIVE_KEY, UPLOADS_KEY, ANSWER_HISTORY_KEY, ANSWER_ORIGINAL_KEY, *ilr_field_policy.SERVER_KEYS)}
        return JsonResponse(response)

    return _error("Method not allowed.", 405)
