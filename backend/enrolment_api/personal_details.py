"""Current identity belongs to Created_users; unsigned paperwork to Extended_ILR.

The retired personal-details projection is never queried here. Signed snapshots
remain immutable evidence, not the source of today's identity/contact values.
"""
from datetime import date
from types import SimpleNamespace

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from .models import ExtendedIlr

LEGACY_TABLE = 'Wizard_Personal_Details'
ARCHIVE_KEY = '_retiredPersonalDetails'
UPLOADS_KEY = '_personalUploads'
IDENTITY_KEYS = frozenset({
    'firstName', 'lastName', 'email', 'phone', 'address', 'dob', 'age', 'sex',
    'title', 'country', 'currentPostcode', 'addressLine1', 'addressLine2',
    'addressLine3', 'addressLine4',
})


def current_personal(learner, personal=None):
    """Overlay current staff-owned values; preserve answers/signature evidence."""
    from .ilr_learner_record import learner_record
    record = learner_record(learner, resolve_eligibility=False)
    dob = record['dateOfBirth']
    try:
        born = date.fromisoformat(dob)
        today = timezone.localdate()
        age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    except (TypeError, ValueError):
        age = None
    return {**(personal or {}),
            'firstName': record['givenNames'], 'lastName': record['familyName'],
            'email': record['email'], 'phone': record['telephone'], 'dob': dob, 'age': age,
            'address': '\n'.join(filter(None, [record[f'addressLine{i}'] for i in range(1, 5)])),
            'sex': record['legalSex'],
            **{key: record[key] for key in ('title', 'country', 'currentPostcode',
                                          'addressLine1', 'addressLine2', 'addressLine3', 'addressLine4')}}


def personal_answers(kind, learner_id):
    value = ExtendedIlr.objects.filter(learner_kind=kind, learner_id=learner_id).values_list(
        'wizard_draft__personalDetails', flat=True).first()
    return dict(value) if isinstance(value, dict) else {}


def save_personal_answers(kind, learner_id, personal):
    """Standalone projection callers retain the draft contract without a second table."""
    with transaction.atomic(using='enrolment'):
        row, _ = ExtendedIlr.objects.select_for_update().get_or_create(
            learner_kind=kind, learner_id=learner_id)
        draft = dict(row.wizard_draft or {})
        if draft.get('personalDetails') != personal:
            row.wizard_draft = {**draft, 'personalDetails': dict(personal)}
            row.save(update_fields=['wizard_draft', 'updated_at'])


def personal_record(kind, learner_id, *, row=None):
    """Compatibility shape for signature/activity consumers; no legacy-table read."""
    if row is None:
        row = ExtendedIlr.objects.filter(learner_kind=kind, learner_id=learner_id).first()
    personal = (row.wizard_draft or {}).get('personalDetails') if row else None
    if not isinstance(personal, dict):
        return None
    dates = {}
    for key, target in (('dob', 'date_of_birth'), ('signatureDate', 'signature_date')):
        try:
            dates[target] = parse_date(str(personal.get(key) or ''))
        except ValueError:
            dates[target] = None
    archives = (row.wizard_draft or {}).get(ARCHIVE_KEY) or {}
    original = next(iter(archives.values()), {}) if len(archives) == 1 else {}
    return SimpleNamespace(
        first_name=personal.get('firstName') or '', last_name=personal.get('lastName') or '',
        email=personal.get('email') or '', phone=personal.get('phone') or '', address=personal.get('address') or '',
        age=personal.get('age'), sex=personal.get('sex') or '', signature=personal.get('signature') or '',
        created_at=parse_datetime(original['Created_at']) if original.get('Created_at') else row.created_at,
        updated_at=parse_datetime(original['Updated_at']) if original.get('Updated_at') else row.updated_at,
        **dates)
