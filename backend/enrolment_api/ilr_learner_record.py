"""The learner-record values the ILR Learner Details step prefills.

The step asks only what the record does not already hold (ethnicity, prior
address, employment…). Everything the record does hold — name, date of birth,
current postcode and address lines, phone, email — is displayed from
enrolment."Created_users". Missing DOB can be entered in the ILR and written
back to the same learner record.

    GET /enrolment_api/ilr-learner-record/<kind>/<learner_id>/

Read-only. Same gate as the rest of the enrolment API: the learner themselves
or enrolment staff (see enrolment_api.auth).
"""
from django.db import DatabaseError
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from learner_api.models import CommercialUser, EnrolmentUser

from .auth import enrolment_login_required

KINDS = {"apprenticeship": EnrolmentUser, "commercial": CommercialUser}


def _s(value):
    return str(value or "").strip()


def learner_record(learner, *, resolve_eligibility=True):
    """The record fields, as the step displays them."""
    parts = _s(getattr(learner, 'username', None)).split()
    # The record holds one display name. Family name is its last word, matching
    # how the rest of the wizard splits it (WizardContext.makeInitialDraft).
    given, family = (" ".join(parts[:-1]), parts[-1]) if len(parts) > 1 else (_s(getattr(learner, 'username', None)), "")
    if resolve_eligibility and getattr(learner, 'pk', None) and getattr(learner, 'learner_type', '') != 'commercial':
        from .eligibility_link import verified_application
        source = verified_application(learner.pk)
        if source and _s(getattr(learner, 'username', None)) == ' '.join(filter(None, (source['first_name'], source['surname']))):
            given, family = source['first_name'], source['surname']
    return {
        "title": _s(getattr(learner, "title", None)),
        "country": _s(getattr(learner, "country", None)),
        "familyName": family,
        "givenNames": given,
        "dateOfBirth": _s(getattr(learner, 'date_of_birth', None)),
        "currentPostcode": _s(getattr(learner, 'current_postcode', None)),
        "addressLine1": _s(getattr(learner, 'address_line_1', None)) or _s(getattr(learner, 'address', None)),
        "addressLine2": _s(getattr(learner, 'address_line_2', None)),
        "addressLine3": _s(getattr(learner, 'address_line_3', None)),
        "addressLine4": _s(getattr(learner, 'address_line_4', None)),
        "telephone": _s(getattr(learner, 'phone_number', None)),
        "email": _s(getattr(learner, 'email', None)),
        "nationalInsuranceNumber": _s(getattr(learner, 'national_insurance_number', None)),
        "legalSex": _s(getattr(learner, 'legal_sex', None)),
    }


@enrolment_login_required
@require_GET
def ilr_learner_record(request, kind, learner_id):
    model = KINDS.get(kind)
    if model is None:
        return JsonResponse({"error": "Unknown learner kind."}, status=400)
    try:
        learner = model.objects.filter(pk=learner_id).first()
    except DatabaseError:
        return JsonResponse({"error": "The learner record could not be loaded."}, status=502)
    if learner is None:
        return JsonResponse({"error": "Learner not found."}, status=404)
    # Staff corrections are visible to both roles. The signed snapshot remains
    # historical evidence and is never rewritten to update this current view.
    result = learner_record(learner)
    if kind == 'apprenticeship':
        from .models import ExtendedIlr
        from .eligibility_prefill import defaults
        from .wizard_steps import read_ilr_details
        from .ilr_field_policy import resolve, public
        row = ExtendedIlr.objects.filter(learner_kind=kind, learner_id=learner_id).only('wizard_draft').first()
        policy, _ = resolve(learner, row.wizard_draft or {} if row else {}, defaults(int(learner_id), include_source=True),
                            read_ilr_details(kind, int(learner_id)))
        result['ilrFieldPolicy'] = public(policy)
    return JsonResponse(result)
