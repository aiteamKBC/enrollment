"""The Individual Learner Record — issue, sign and retrieve.

The ILR is the learner's identity, eligibility and funding record. Two parties
sign it:

  * the learner, via the learning declaration (their information is accurate,
    and they agree to their PLR being shared with the provider and funding
    bodies), and
  * the provider, via the Provider/Sub-contractor declaration (identity,
    immigration permission and eligibility evidence have been seen).

The employer has no part in an ILR and never sees it — which is why this has no
employer party and is not projected into the employer portal.

Content is assembled from what we already hold:
  * page 1 learner details  -> the learner record + the enrolment wizard's
    personal-details step
  * ULN / prior attainment  -> the RPL review, where they are captured
  * the Extended ILR block  -> enrolment."Extended_ILR".Answers

Those values are SNAPSHOT onto the row when the ILR is issued, so a learner
editing their wizard answers afterwards cannot rewrite a signed record. Fields
we hold no source for are left blank rather than guessed.

    GET  /learner_api/ilr-document/<pk>/          details + document
    POST /learner_api/ilr-document/<pk>/issue/    create/reissue
    POST /learner_api/ilr-document/<pk>/sign/     one party signs
"""
import json
import logging
import copy

from django.db import DatabaseError, transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from enrolment_api.document_templates import service as template_service
from enrolment_api.document_templates.initial_issue import initial_issue

from enrolment_api.auth import enrolment_login_required

from .learner_progression import advance_learner

from .mappers import _s
from .models import EnrolmentUser, IlrDocument

logger = logging.getLogger(__name__)

SIGNING_PARTIES = ("learner", "provider")
MAX_SIGNATURE_CHARS = 400_000


def _error(message, status):
    return JsonResponse({"error": message}, status=status)


def _iso(value):
    return value.isoformat() if value else ""


# ---------------------------------------------------------------------------
# Assembling the record
# ---------------------------------------------------------------------------
def _wizard_personal(learner_id):
    """The enrolment wizard's personal-details step, if the learner reached it."""
    try:
        from enrolment_api.models import WizardPersonalDetails

        return WizardPersonalDetails.objects.filter(learner_id=learner_id).first()
    except DatabaseError:
        logger.exception("_wizard_personal: lookup failed")
        return None


def _rpl_detail(learner_id):
    """The RPL review, which is where ULN and prior attainment are captured."""
    try:
        from .models import RplReviewDetail

        return RplReviewDetail.objects.filter(learner_id=learner_id, review__learner_id=learner_id).exclude(review__status='cancelled').order_by('-updated_at', '-id').first()
    except DatabaseError:
        logger.exception("_rpl_detail: lookup failed")
        return None


def _wizard_plr(learner_id):
    try:
        from enrolment_api.plr_uln_storage import canonical_enabled, read_uln
        if canonical_enabled():
            from types import SimpleNamespace
            with transaction.atomic(using='enrolment'):
                return SimpleNamespace(uln=read_uln(None, learner_id))
        from enrolment_api.models import WizardPlr
        return WizardPlr.objects.filter(learner_id=learner_id).first()
    except DatabaseError as exc:
        from enrolment_api.wizard_steps import log_plr_error
        log_plr_error(exc, 'ILR ULN read')
        return None


def _wizard_ilr_details(learner_id):
    """The wizard's ILR Learner Details step, if the learner reached it."""
    try:
        from enrolment_api.models import WizardIlrLearnerDetails

        return WizardIlrLearnerDetails.objects.filter(learner_id=learner_id).first()
    except DatabaseError:
        logger.exception("_wizard_ilr_details: lookup failed")
        return None


def _years_at_address(details):
    if details is None:
        return ""
    if details.at_address_since_birth:
        return "Since birth"
    return "" if details.years_at_address is None else str(details.years_at_address)


def _extended_ilr(learner_id):
    """The Extended ILR questionnaire the learner completed in the wizard."""
    try:
        from enrolment_api.models import ExtendedIlr

        return ExtendedIlr.objects.filter(learner_id=learner_id).first()
    except DatabaseError:
        logger.exception("_extended_ilr: lookup failed")
        return None


def derive_learner_details(learner):
    """Page 1 of the form. Blank where we hold no source, never guessed."""
    from enrolment_api.document_templates.learner_sources import working_hours_per_week
    from enrolment_api.plr_uln_storage import canonical_enabled

    personal = _wizard_personal(learner.pk)
    rpl = _rpl_detail(learner.pk)
    # The ILR Learner Details step: the answers the record itself has no column
    # for. The record still wins wherever it holds a value.
    details = _wizard_ilr_details(learner.pk)
    plr = _wizard_plr(learner.pk)
    extended = _extended_ilr(learner.pk)
    from enrolment_api.employment_status_history import HISTORY_KEY, STATUS_CODES, effective_record, ilr_records
    from enrolment_api.ilr_effective_dates import EDUCATION_KEY, education_date
    saved_draft = getattr(extended, "wizard_draft", None) or {}
    history = saved_draft.get(HISTORY_KEY) or []
    employment = effective_record(history)

    # The wizard's own name/DOB win: the learner entered them on their own
    # record, whereas the console row may carry a single display name.
    first = _s(getattr(personal, "first_name", ""))
    last = _s(getattr(personal, "last_name", ""))
    if not (first or last):
        parts = _s(learner.username).split()
        first, last = (" ".join(parts[:-1]), parts[-1]) if len(parts) > 1 else (_s(learner.username), "")

    address_lines = [
        _s(learner.address_line_1) or _s(learner.address) or _s(getattr(personal, 'address', '')),
        _s(learner.address_line_2),
        _s(learner.address_line_3),
        _s(learner.address_line_4),
    ]

    return {
        "learnerReferenceNumber": _s(getattr(learner, "reference_number", "")),
        "uln": (_s(getattr(plr, 'uln', '')) if canonical_enabled()
                else _s(getattr(rpl, "uln", "")) or _s(getattr(plr, 'uln', ''))),
        "familyName": last,
        "givenNames": first,
        "dateOfBirth": _iso(getattr(personal, "date_of_birth", None)) or _s(learner.date_of_birth),
        "address1": address_lines[0],
        "address2": address_lines[1],
        "address3": address_lines[2],
        "address4": address_lines[3],
        "yearsAtAddress": _years_at_address(details),
        "telephone": _s(learner.phone_number) or _s(getattr(personal, "phone", "")),
        "email": _s(learner.email) or _s(getattr(personal, "email", "")),
        "currentPostcode": _s(learner.current_postcode),
        "postcodePriorToEnrolment": _s(getattr(details, "postcode_prior_to_enrolment", "")),
        "nationalInsuranceNumber": _s(learner.national_insurance_number)
        or _s(getattr(details, "national_insurance_number", "")),
        "sex": _s(getattr(personal, "sex", "")) or _s(learner.legal_sex) or _s(getattr(details, "legal_sex", "")),
        "ethnicity": _s(getattr(details, "ethnicity", "")),
        # Health / education / employment: from the ILR Learner Details step.
        # Prior attainment prefers the RPL review, where it is assessed.
        "longTermDisability": getattr(details, "long_term_disability", None),
        "priorAttainment": _s(getattr(rpl, "reported_attainment", ""))
        or _s(getattr(details, "highest_qualification", "")),
        "dateLevelAppliesFrom": education_date(saved_draft.get(EDUCATION_KEY)),
        "employmentStatus": _s(employment.get("employmentStatus")) or _s(getattr(details, "employment_status", "")),
        "employmentStatusCode": STATUS_CODES.get(_s(employment.get("employmentStatus")) or _s(getattr(details, "employment_status", "")), ""),
        "employmentStatusRecords": ilr_records(history),
        "employmentStartDate": _s(employment.get("employmentStartDate")) if "employmentStartDate" in employment else _iso(getattr(details, "employment_start_date", None)),
        "dateStatusApplies": _s(employment.get("dateStatusApplies")),
        "agreementIdentifier": _s(employment.get("agreementIdentifier")),
        "jobTitle": _s(employment.get("jobTitle")) if "jobTitle" in employment else _s(getattr(details, "job_title", "")),
        "edrsErn": _s(employment.get("employerIdentifier")),
        "selfEmployed": employment.get("selfEmployed") if "selfEmployed" in employment else getattr(details, "self_employed", None),
        "fullTimeEducationPrior": employment.get("fullTimeEducation") if "fullTimeEducation" in employment else getattr(details, "full_time_education", None),
        "workingHoursPerWeek": _s(employment.get("workingHoursPerWeek")) if "workingHoursPerWeek" in employment else working_hours_per_week(details),
        "lengthOfUnemployment": _s(employment.get("lengthOfUnemployment")) if "lengthOfUnemployment" in employment else _s(getattr(details, "length_of_unemployment", "")),
        "stateBenefits": _s(employment.get("stateBenefits")) if "stateBenefits" in employment else _s(getattr(details, "state_benefits", "")),
        "benefitClaimBasis": _s(employment.get("benefitClaimBasis")) if "benefitClaimBasis" in employment else _s(getattr(details, "benefit_claim_basis", "")),
        # Historical templates used these keys. Keep their original blank
        # semantics: working hours are not silently re-described as contracted
        # hours, and the retired small-employer question has no current source.
        "contractedHoursPerWeek": "",
        "isSmallEmployer": None,
    }


def derive_answers(learner):
    """The Extended ILR questionnaire, as the wizard stored it."""
    row = _extended_ilr(learner.pk)
    answers = getattr(row, "answers", None)
    result = copy.deepcopy(answers) if isinstance(answers, dict) else {}
    eligibility = result.get('eligibility')
    if isinstance(eligibility, dict) and 'residentPrev3Years' in eligibility:
        # The retained original PDF and existing template identifier use the
        # older spelling. Resolve it in the new snapshot, never in wizard data.
        eligibility['residentPrevious3Years'] = eligibility['residentPrev3Years']
    kin = result.get('nextOfKin')
    if isinstance(kin, dict) and kin.get('sameAddressAsLearner') is True:
        personal = _wizard_personal(learner.pk)
        kin['postcode'] = _s(learner.current_postcode)
        kin['address'] = '\n'.join(filter(None, [_s(learner.address_line_1) or _s(learner.address) or _s(getattr(personal, 'address', '')),
                                               _s(learner.address_line_2), _s(learner.address_line_3), _s(learner.address_line_4)]))
    return result


# ---------------------------------------------------------------------------
# Serialising
# ---------------------------------------------------------------------------
def _party_json(signature, name, at):
    return {
        "signed": bool(_s(signature)),
        "name": _s(name),
        "signedAt": at.isoformat() if at else None,
    }


def _document_json(document):
    if document is None:
        return None
    payload = {
        "id": str(document.id),
        "status": _s(document.status),
        "fullySigned": bool(document.fully_signed),
        "createdAt": document.created_at.isoformat() if document.created_at else None,
        "updatedAt": document.updated_at.isoformat() if document.updated_at else None,
        # The frozen content — what was signed.
        "learnerDetails": document.learner_details or {},
        "answers": document.answers or {},
        "signatures": {
            "learner": _party_json(
                document.learner_signature,
                document.learner_signed_name,
                document.learner_signed_at,
            ),
            "provider": _party_json(
                document.provider_signature,
                document.provider_signed_name,
                document.provider_signed_at,
            ),
        },
        "marks": {
            "learner": _s(document.learner_signature),
            "provider": _s(document.provider_signature),
        },
    }


    return template_service.with_template('ilr', document, payload)


def _active_document(learner_kind, learner_id, lock=False):
    """The learner's active ILR. `lock=True` takes a row lock for the caller's
    transaction — only valid inside `transaction.atomic(using="enrolment")`."""
    qs = IlrDocument.objects.filter(
        learner_kind=learner_kind,
        learner_id=learner_id,
        status=IlrDocument.STATUS_ACTIVE,
    )
    if lock:
        qs = qs.select_for_update()
    return qs.first()


def _learner_kind(learner):
    return _s(getattr(learner, "learner_type", "")) or "apprenticeship"


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@enrolment_login_required
@csrf_exempt
def ilr_document(request, pk):
    """The learner's ILR document, plus the details a new one would carry."""
    if request.method != "GET":
        return _error("Method not allowed.", 405)

    try:
        learner = EnrolmentUser.all_learners.filter(pk=pk).first()
        if learner is None:
            return _error("Learner not found.", 404)

        details = derive_learner_details(learner)
        answers = derive_answers(learner)
        document = _active_document(_learner_kind(learner), learner.pk)
    except DatabaseError as exc:
        logger.exception("ilr_document: build failed")
        return _error(f"Database error: {exc}", 502)

    return JsonResponse({
        "learner": {
            "id": str(learner.id),
            "name": _s(learner.username),
            "programmeStatus": _s(learner.programme_status),
        },
        # What a freshly issued ILR would state, from live data.
        "learnerDetails": details,
        "answers": answers,
        "document": _document_json(document),
    })


@enrolment_login_required
@csrf_exempt
@initial_issue('ilr')
def issue_ilr(request, pk):
    """Issue the ILR, snapshotting the current details and answers onto a row."""
    if request.method != "POST":
        return _error("Method not allowed.", 405)

    try:
        learner = EnrolmentUser.all_learners.filter(pk=pk).first()
        if learner is None:
            return _error("Learner not found.", 404)
        if not template_service.final_learner_document_ready(learner):
            return _error("Final learner documents become available after successful Wizard Finish.", 409)

        kind = _learner_kind(learner)
        details = derive_learner_details(learner)
        answers = derive_answers(learner)

        # `using="enrolment"` is required — a bare atomic() opens on `default`
        # and leaves this supersede+create unprotected. See BE-1.
        with transaction.atomic(using="enrolment"):
            existing = _active_document(kind, learner.pk, lock=True)
            if existing is not None:
                existing.status = IlrDocument.STATUS_SUPERSEDED
                existing.save(update_fields=["status", "updated_at"])

            document = IlrDocument.objects.create(
                learner_kind=kind,
                learner_id=learner.pk,
                learner_details=details,
                answers=answers,
            )
            template_service.bind_issue('ilr', document, learner, _document_json(document))
    except template_service.TemplateError as exc:
        return _error(str(exc), 409)
    except DatabaseError as exc:
        logger.exception("issue_ilr: failed")
        return _error(f"Database error: {exc}", 502)

    return JsonResponse({"document": _document_json(document)}, status=201)


@enrolment_login_required
@csrf_exempt
def sign_ilr(request, pk, _revision_source=None):
    """Record the learner's or the provider's signature on the ILR.

    Posting an empty signature withdraws that party's sign-off.
    """
    if request.method != "POST":
        return _error("Method not allowed.", 405)

    try:
        payload = json.loads(request.body or b"{}")
    except ValueError:
        return _error("Request body must be valid JSON.", 400)
    if not isinstance(payload, dict):
        return _error("Request body must be a JSON object.", 400)

    party = _s(payload.get("party")).lower()
    if party not in SIGNING_PARTIES:
        allowed = "', '".join(SIGNING_PARTIES)
        return _error(f"party must be one of '{allowed}'.", 400)

    signature = _s(payload.get("signature"))
    name = _s(payload.get("name"))
    if signature:
        if len(signature) > MAX_SIGNATURE_CHARS:
            return _error("That signature image is too large.", 400)
        if not signature.startswith("data:image/"):
            return _error("signature must be a PNG data URL.", 400)
        if not name:
            return _error("name is required when signing.", 400)

    try:
        learner = EnrolmentUser.all_learners.filter(pk=pk).first()
        if learner is None:
            return _error("Learner not found.", 404)

        # Lock the row for the read-modify-write so a concurrent learner/provider
        # sign can't overwrite the other's signature. See BE-4.
        with transaction.atomic(using="enrolment"):
            document = _revision_source if _revision_source is not None else _active_document(_learner_kind(learner), learner.pk, lock=True)
            if document is None:
                return _error("No ILR has been issued for this learner yet.", 404)

            from enrolment_api.document_templates.revisions import signing_locked
            if signing_locked('ilr', document, party, signature):
                return _error('This historical document is locked. Create a new learner revision for changes.', 409)

            now = timezone.now() if signature else None
            if party == "learner":
                document.learner_signature = signature
                document.learner_signed_name = name if signature else ""
                document.learner_signed_at = now
            else:
                document.provider_signature = signature
                document.provider_signed_name = name if signature else ""
                document.provider_signed_at = now

            document.recalculate_signed()
            document.save()
            template_service.archive_render('ilr', document, _document_json(document), name)
        promoted = advance_learner(learner)
    except DatabaseError as exc:
        logger.exception("sign_ilr: failed")
        return _error(f"Database error: {exc}", 502)

    return JsonResponse({
        "document": _document_json(document),
        "programmeStatus": _s(learner.programme_status),
        "programmeStatusChangedTo": promoted,
    })
