"""Explicit learner Sign + Next state for the apprenticeship ILR step."""
from django.db import DatabaseError, connections
from django.utils.dateparse import parse_datetime

from .models import ExtendedIlr, WizardIlrLearnerDetails
from .ilr_health import validate_ilr_additions
from .learner_profile_fields import valid_date_of_birth
from .wizard_layout import read_current

SCOPE = 'apprenticeship'
DEFAULT_CERTIFICATION = 'I certify that the information contained on this form is correct'
PAPERWORK_DECLARATION = 'By signing, I confirm the ILR accuracy declaration and authorise this signature to be used on my enrolment paperwork.'
_UNREAD = object()


def finalisation(learner_id):
    return WizardIlrLearnerDetails.objects.filter(
        learner_kind=SCOPE, learner_id=learner_id,
    ).only('ilr_finalised_at', 'ilr_finalised_by', 'ilr_signed_snapshot').first()


def signed_snapshot(learner_id, *, row=_UNREAD):
    if row is _UNREAD:
        row = finalisation(learner_id)
    if not row or not (row.ilr_finalised_at or
                       isinstance(row.ilr_signed_snapshot, dict) and row.ilr_signed_snapshot.get('correctionPending')):
        return None
    if not isinstance(row.ilr_signed_snapshot, dict) or not all(
        key in row.ilr_signed_snapshot for key in ('personalDetails', 'ilrDetails', 'finalisedAt')
    ):
        raise DatabaseError('Signed ILR snapshot is unavailable.')
    return row.ilr_signed_snapshot


def identity_conflict(learner, *, snapshot=_UNREAD, require_complete=True):
    """Describe a material mismatch without changing the signed ILR snapshot.

    A saved signature is evidence only for the identity captured at signing.
    Missing snapshot identity is also unsafe for automatic reuse.
    """
    if snapshot is _UNREAD:
        snapshot = signed_snapshot(learner.pk)
    if snapshot is None:
        return ''
    personal = snapshot.get('personalDetails') or {}
    if not isinstance(personal, dict):
        return 'The finalised ILR has no verifiable signer identity.'
    current_name = ' '.join(str(getattr(learner, 'username', '') or '').split()).casefold()
    signed_name = ' '.join(str(personal.get('firstName') or personal.get('givenNames') or '').split() +
                           str(personal.get('lastName') or personal.get('familyName') or '').split()).casefold()
    current_dob = str(getattr(learner, 'date_of_birth', '') or '')[:10]
    signed_dob = str(personal.get('dob') or personal.get('dateOfBirth') or '')[:10]
    if require_complete and (not current_name or not signed_name or not current_dob or not signed_dob):
        return 'The finalised ILR signer name or date of birth cannot be verified against the current learner record.'
    differences = []
    if current_name and signed_name and current_name != signed_name:
        differences.append('name')
    if current_dob and signed_dob and current_dob != signed_dob:
        differences.append('date of birth')
    return ('The finalised ILR signer ' + ' and '.join(differences) +
            ' differs from the current learner record. Verify identity and use the controlled ILR correction and fresh-signature process.') if differences else ''


def legacy_review_required(learner, learner_id, *, draft=_UNREAD):
    """Quarantine ambiguous *submitted wizard* signatures, not reusable samples.

    A historic signature plus a submitted/completed journey is not proof of the
    new Next event, so it must never be automatically finalised or re-signed
    for the learner. An explicit correction archives the original and requires
    the learner to supply a fresh signature themselves.
    """
    if str(getattr(learner, 'onboarding_status', '') or '').strip().casefold() not in {'submitted', 'completed'}:
        return False
    if draft is not _UNREAD:
        personal = draft.get('personalDetails') if isinstance(draft, dict) else None
        return isinstance(personal, dict) and bool(personal.get('signature'))
    signature = ExtendedIlr.objects.filter(learner_kind=SCOPE, learner_id=learner_id).values_list(
        'wizard_draft__personalDetails__signature', flat=True).first()
    return bool(signature)


def ilr_custom_keys(layout):
    return {item['key'] for step in layout.get('steps') or []
            if step.get('slug') == 'ilr-details'
            for item in step.get('items') or []
            if isinstance(item, dict) and not item.get('builtin') and item.get('key')}


def published_ilr_custom_keys():
    with connections['enrolment'].cursor() as cursor:
        current = read_current(cursor)
    return ilr_custom_keys(current[1]) if current else set()


def validate_correction_signature(draft, previous):
    """A retained signature declaration is not fresh assent to a correction."""
    pending = previous.get('correctionPending') or {}
    declaration = (draft.get('personalDetails') or {}).get('signatureDeclaration') or {}
    value = declaration.get('confirmedAt')
    try:
        signed = parse_datetime(value) if isinstance(value, str) else None
        started = parse_datetime(pending.get('startedAt', ''))
    except (TypeError, ValueError):
        signed = started = None
    if not signed or not started or signed.utcoffset() is None or started.utcoffset() is None or signed < started:
        raise ValueError('Sign the corrected ILR again before continuing.')


def validate_finalisation(draft, learner):
    """Recheck the material ILR requirements server-side before recording the event.

    The builder may hide optional questions, but never weakens the mandatory
    identity, status and explicit declaration checks below.
    """
    personal = draft.get('personalDetails') or {}
    details = draft.get('ilrDetails') or {}
    if not isinstance(personal, dict) or not isinstance(details, dict):
        raise ValueError('Complete the ILR before signing and continuing.')
    validate_ilr_additions(details, finalise=True)
    parts = str(getattr(learner, 'username', '') or '').rsplit(None, 1)
    required = {
        'Given names': personal.get('firstName', parts[0] if parts else ''),
        'Family name': personal.get('lastName', parts[1] if len(parts) > 1 else ''),
        'Email': personal.get('email', getattr(learner, 'email', '')),
        'Date of birth': personal.get('dob', learner.date_of_birth),
        'Title': personal.get('title', learner.title),
        'Current postcode': personal.get('currentPostcode', learner.current_postcode),
        'Country of residence': personal.get('country', getattr(learner, 'country', '')),
        'Address line 1': personal.get('addressLine1') if 'addressLine1' in personal else getattr(learner, 'address_line_1', ''),
        'Address line 3': personal.get('addressLine3') if 'addressLine3' in personal else getattr(learner, 'address_line_3', ''),
        'Telephone number': personal.get('phone', getattr(learner, 'phone_number', '')),
        'Legal sex': details.get('legalSex'),
        'Ethnicity': details.get('ethnicity'),
        'Highest qualification': details.get('highestQualification'),
        'Employment status': details.get('employmentStatus'),
        'State benefits': details.get('stateBenefits'),
    }
    missing = [name for name, value in required.items() if not str(value or '').strip()]
    if required['Email']:
        from django.core.validators import validate_email
        from django.core.exceptions import ValidationError
        try:
            validate_email(required['Email'])
        except ValidationError as exc:
            raise ValueError('Enter a valid email address.') from exc
    if required['Date of birth'] and not valid_date_of_birth(str(required['Date of birth'])):
        raise ValueError('Enter a valid date of birth in the past.')
    if not isinstance(details.get('longTermDisability'), bool):
        missing.append('Long-term disability')
    if not isinstance(details.get('fullTimeEducation'), bool):
        missing.append('Full-time education or training')
    years = details.get('yearsAtAddress')
    if details.get('sinceBirth') is not True and (
        isinstance(years, bool) or not isinstance(years, (int, float)) or not 0 <= years <= 120
    ):
        missing.append('How long have you been at this address (years)?')
    if details.get('employmentStatus') == 'In paid employment':
        if not details.get('employmentStartDate'):
            missing.append('Start date with employer')
        if not str(details.get('jobTitle') or '').strip():
            missing.append('Job title')
        if not isinstance(details.get('selfEmployed'), bool):
            missing.append('Are you self employed?')
    if details.get('fullTimeEducation') is True and not details.get('expectedLeavingDate'):
        missing.append('Expected leaving date')
    if details.get('employmentStatus') in {
        'Not in paid employment, looking for work and available to start work',
        'Not in paid employment, not looking for work and/or not available to start work',
    }:
        if not details.get('lengthOfUnemployment'):
            missing.append('Length of unemployment')
        if not isinstance(details.get('volunteers'), bool):
            missing.append('Do you volunteer?')
    if details.get('stateBenefits') and details['stateBenefits'] != 'None' and not details.get('benefitClaimBasis'):
        missing.append('Benefit claim basis')
    if missing:
        raise ValueError('Complete these ILR fields before signing: ' + ', '.join(missing) + '.')
    conflict = identity_conflict(learner, snapshot={'personalDetails': personal}, require_complete=False)
    if conflict:
        raise ValueError(conflict)

    # Reusable signature samples and legacy signature dates are not evidence of
    # assent. The declaration is tied to the wording shown at signing.
    with connections['enrolment'].cursor() as cursor:
        current = read_current(cursor)
    layout = current[1] if current else {}
    support_required = any(item.get('key') == 'ild.additionalSupport' and item.get('required') is True
                           and not item.get('hidden') for step in layout.get('steps') or []
                           if step.get('slug') == 'ilr-details' and not step.get('hidden')
                           for item in step.get('items') or [])
    if (support_required and details.get('longTermDisability') is True
            and not any(code in {'98', '99'} for code in details.get('healthConditionCodes') or [])
            and not str(details.get('additionalSupportDetails') or '').strip()):
        raise ValueError('Complete the required Additional support details before signing.')
    texts = layout.get('texts') or {}
    for step in layout.get('steps') or []:
        if step.get('slug') != 'ilr-details' or step.get('hidden'):
            continue
        for item in step.get('items') or []:
            if (item.get('builtin') or item.get('hidden') or not item.get('required')):
                continue
            answer = (draft.get('custom') or {}).get(item.get('key'))
            if answer is None or answer == '' or answer == []:
                raise ValueError(f"Complete the required ILR field: {item.get('label') or 'additional question'}.")
    certification = texts.get('ild.signature.certify') or DEFAULT_CERTIFICATION
    declaration = personal.get('signatureDeclaration') or {}
    expected = f'{certification}\n{PAPERWORK_DECLARATION}'
    if not (isinstance(personal.get('signature'), str) and personal['signature'].strip()
            and isinstance(declaration, dict) and declaration.get('text') == expected
            and isinstance(declaration.get('confirmedAt'), str) and declaration['confirmedAt'].strip()):
        raise ValueError('Sign and confirm the ILR declaration before continuing.')
