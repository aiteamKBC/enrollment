"""Server-owned ILR provenance in the existing Extended_ILR draft JSON.

Verified Eligibility values and recorded administrative corrections remain
authoritative. Empty answers without Eligibility evidence belong to the learner
until signing; unknown populated master-record values remain unverified.
"""
from copy import deepcopy
from datetime import date
from hashlib import sha256
import json

from django.utils import timezone

KEY = '_ilrFieldProvenance'
HISTORY_KEY = '_ilrCorrectionHistory'
SERVER_KEYS = frozenset({KEY, HISTORY_KEY})
PROTECTED = frozenset({'eligibility', 'administrator', 'staff', 'unverified'})
PERSONAL_RECORD = {
    'firstName': 'givenNames', 'lastName': 'familyName', 'email': 'email',
    'phone': 'telephone', 'dob': 'dateOfBirth', 'title': 'title', 'country': 'country',
    'currentPostcode': 'currentPostcode',
    **{f'addressLine{i}': f'addressLine{i}' for i in range(1, 5)},
}
MODEL_PATHS = {
    'username': ('personalDetails.firstName', 'personalDetails.lastName'),
    'email': ('personalDetails.email',), 'phone_number': ('personalDetails.phone',),
    'date_of_birth': ('personalDetails.dob',), 'title': ('personalDetails.title',),
    'country': ('personalDetails.country',), 'current_postcode': ('personalDetails.currentPostcode',),
    **{f'address_line_{i}': (f'personalDetails.addressLine{i}',) for i in range(1, 5)},
    'address': ('personalDetails.addressLine1',),
    'legal_sex': ('ilrDetails.legalSex',), 'national_insurance_number': ('ilrDetails.niNumber',),
}
SIGNATURE_KEYS = frozenset({'signature', 'signatureDate', 'signatureDeclaration'})
DERIVED_PERSONAL = frozenset({'age', 'address', 'sex'})
CONTRACT_IDENTITY = frozenset(f'personalDetails.{key}' for key in ('firstName', 'lastName', 'email', 'phone'))


class PolicyError(ValueError):
    pass


def admin_actor(request):
    account = getattr(request, 'login_account', None)
    if account:
        return bool(getattr(account, 'is_active', False) and account.role == 'admin'
                    and getattr(account, 'subject_type', None) == 'staff')
    user = getattr(request, 'user', None)
    return bool(user and user.is_authenticated and user.is_active and user.is_superuser)


def actor_id(request):
    account = getattr(request, 'login_account', None)
    return str(getattr(account, 'id', '') or getattr(getattr(request, 'user', None), 'pk', ''))


def present(value):
    return value is not None and value != '' and value != []


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, default=str, separators=(',', ':')).encode()).hexdigest()


def get(document, path):
    section, name = path.split('.', 1)
    return (document.get(section) or {}).get(name)


def put(document, path, value):
    section, name = path.split('.', 1)
    document.setdefault(section, {})[name] = value


def record_values(learner):
    from .ilr_learner_record import learner_record
    record = learner_record(learner, resolve_eligibility=False)
    values = {f'personalDetails.{key}': record.get(source, '') for key, source in PERSONAL_RECORD.items()}
    values.update({'ilrDetails.legalSex': record.get('legalSex', ''),
                   'ilrDetails.niNumber': record.get('nationalInsuranceNumber', '')})
    return values


def personal_aliases(personal, details):
    """Legacy transport aliases are derived, never another identity write path."""
    try:
        born = date.fromisoformat(personal.get('dob', ''))
        today = timezone.localdate()
        age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    except (TypeError, ValueError):
        age = None
    return {**personal, 'age': age, 'sex': details.get('legalSex') or '',
            'address': '\n'.join(str(personal.get(f'addressLine{i}') or '') for i in range(1, 5)
                                 if personal.get(f'addressLine{i}'))}


def identity_updates(personal, details, learner):
    """Validated write-through for fields already authorised by accept()."""
    from django.core.validators import validate_email
    from django.core.exceptions import ValidationError
    result = {}
    if 'firstName' in personal or 'lastName' in personal:
        if any(key in personal and not isinstance(personal[key], str) for key in ('firstName', 'lastName')):
            raise PolicyError('Enter the learner name as text.')
        current = record_values(learner)
        name = ' '.join(' '.join(str(personal.get(key, current[f'personalDetails.{key}']) or '').split())
                        for key in ('firstName', 'lastName')).strip()
        if len(name) > 255:
            raise PolicyError('Keep the learner name to 255 characters or fewer.')
        if name != getattr(learner, 'username', ''):
            result['username'] = name
    if 'email' in personal and (not isinstance(personal['email'], str)
                               or not personal['email'] and getattr(learner, 'email', '')):
        raise PolicyError('Enter a valid email address.')
    if personal.get('email') and personal['email'] != getattr(learner, 'email', ''):
        try:
            validate_email(personal['email'])
        except ValidationError as exc:
            raise PolicyError('Enter a valid email address.') from exc
        from learner_api.profile_email import assert_available_for_email_change
        assert_available_for_email_change(learner.email, personal['email'])
        result['email'] = personal['email']
    for key, attribute in (('legalSex', 'legal_sex'), ('niNumber', 'national_insurance_number')):
        if key in details and str(details[key] or '') != str(getattr(learner, attribute, '') or ''):
            result[attribute] = details[key]
    return result


def resolve(learner, saved, prefill=None, details=None, custom_keys=()):
    """Return ownership plus canonical values, without writing or exposing audit actors."""
    saved = saved or {}
    ledger = saved.get(KEY) or {}
    entries = deepcopy(ledger.get('fields') or {})
    document = deepcopy({key: saved.get(key) or {} for key in ('personalDetails', 'ilrDetails', 'custom')})
    if details is not None:
        document['ilrDetails'] = dict(details)
    master = record_values(learner)
    application = (prefill or {}).get('_sourceDraft', (prefill or {}).get('draft')) or {}
    source_id = (prefill or {}).get('applicationId')
    for supplied_personal in (saved.get('personalDetails') or {}, application.get('personalDetails') or {}):
        full_name = ' '.join(str(supplied_personal.get(key) or '').strip() for key in ('firstName', 'lastName')).strip()
        if full_name and full_name == str(getattr(learner, 'username', '') or '').strip():
            for key in ('firstName', 'lastName'):
                if key in supplied_personal:
                    master[f'personalDetails.{key}'] = supplied_personal[key]
    paths = set(entries) | set(master)
    paths -= {f'personalDetails.{name}' for name in DERIVED_PERSONAL}
    for section in ('personalDetails', 'ilrDetails'):
        paths.update(f'{section}.{name}' for name in document[section]
                     if name not in SIGNATURE_KEYS and (section != 'personalDetails' or name not in DERIVED_PERSONAL))
        paths.update(f'{section}.{name}' for name, value in (application.get(section) or {}).items()
                     if present(value) and (section != 'personalDetails' or name not in DERIVED_PERSONAL))
    paths.update(f'custom.{name}' for name in custom_keys)
    fields = {}
    for path in sorted(paths):
        previous = entries.get(path) or {}
        value = master[path] if path in master else get(document, path)
        # Master NI/legal sex are defaults only; their explicit ILR answers may
        # be learner-owned. Personal identity is written through on every save.
        if (path.startswith('ilrDetails.') and get(document, path) is not None
                and not (path in master and previous.get('source') in {'administrator', 'staff'})):
            value = get(document, path)
        source = previous.get('source')
        supplied = get(application, path)
        eligibility_value = bool(source_id and present(supplied))
        if path in CONTRACT_IDENTITY:
            source = source if source in {'administrator', 'staff'} else 'staff'
        elif not present(value) and not eligibility_value:
            # A blank field cannot remain locked by stale provenance. The
            # signed snapshot is checked separately when accepting a write.
            source = 'learner'
        elif source in {'administrator', 'staff'}:
            pass  # explicit correction evidence outranks the old application
        elif eligibility_value:
            source = 'eligibility'
            value = supplied
            previous = {'sourceId': str(source_id)}
        elif source in {'learner', 'eligibility', 'unverified'}:
            if path.startswith('personalDetails.') and previous.get('valueHash') != fingerprint(value):
                source = 'unverified'  # an untracked external write is never granted learner ownership
        elif present(value):
            source = 'unverified'
        else:
            source = 'learner'  # unclaimed field; ownership is recorded only on an actual save
        fields[path] = {'source': source, 'readOnly': source in PROTECTED,
                        **({'sourceId': previous['sourceId']} if previous.get('sourceId') else {})}
        if value is not None:
            put(document, path, value)
    document['personalDetails'] = personal_aliases(document['personalDetails'], document['ilrDetails'])
    return {'version': 1, 'fields': fields}, document


def public(policy):
    return {'version': 1, 'fields': {path: {'source': item['source'], 'readOnly': item['readOnly']}
                                   for path, item in policy['fields'].items()}}


def accept(learner, saved, incoming, prefill, request, *, details=None, finalised=False, custom_keys=()):
    """Validate writes and return a new ledger. Caller persists it atomically after validation."""
    policy, canonical = resolve(learner, saved, prefill, details, custom_keys)
    admin = admin_actor(request)
    owner = getattr(getattr(request, 'login_account', None), 'role', None) == 'learner'
    fields = deepcopy((saved.get(KEY) or {}).get('fields') or {})
    changes = {}
    now = timezone.now().isoformat()
    for section in ('personalDetails', 'ilrDetails', 'custom'):
        if section in incoming and not isinstance(incoming[section], dict):
            raise PolicyError(f'{section} must contain a valid answers object.')
        for name, value in (incoming.get(section) or {}).items():
            if section == 'personalDetails' and name in DERIVED_PERSONAL:
                continue  # derived transport aliases, never a second identity editing channel
            path = f'{section}.{name}'
            old = get(canonical, path)
            if section in ('personalDetails', 'ilrDetails') and name in SIGNATURE_KEYS:
                if (not owner or finalised) and value != old:
                    raise PolicyError('Only the learner can supply their ILR signature.')
                continue
            # Custom fields from other steps are outside the ILR policy.
            if section == 'custom' and path not in policy['fields']:
                continue
            field = policy['fields'].get(path, {'source': 'learner', 'readOnly': False})
            changed = fingerprint(value) != fingerprint(old)
            if changed and not admin and (finalised or not owner or field['readOnly']):
                raise PolicyError(f'{name} is protected. Ask an authorised administrator to correct it.')
            source = 'administrator' if admin and changed else field['source']
            previous = fields.get(path) or {}
            retained = previous if previous.get('source') == source and previous.get('valueHash') == fingerprint(old) else {}
            fields[path] = {**retained, 'source': source, 'valueHash': fingerprint(value),
                            **({'sourceId': field['sourceId']} if field.get('sourceId') else {}),
                            **({'actorId': actor_id(request), 'at': now} if changed else {})}
            if admin and changed:
                changes[path] = {'before': old, 'after': value}
    # Persist source evidence even when a protected default was not part of a partial draft.
    for path, field in policy['fields'].items():
        if path not in fields or (fields[path].get('source') != field['source'] and path not in changes):
            fields[path] = {**{k: v for k, v in field.items() if k != 'readOnly'},
                            'valueHash': fingerprint(get(canonical, path))}
    history = deepcopy(saved.get(HISTORY_KEY) or [])
    if changes:
        history.append({'actorId': actor_id(request), 'at': now, 'changes': changes})
    return {KEY: {'version': 1, 'fields': fields}, HISTORY_KEY: history}, canonical


def public_read(learner, draft, prefill=None):
    policy, displayed = resolve(learner, draft, prefill, (draft or {}).get('ilrDetails'))
    return public(policy), displayed


def record_staff_profile(learner, attributes, request, *, creating=False, before=None):
    """Explicit staff write provenance, in the same enrolment transaction/learner lock."""
    if (getattr(learner, 'learner_type', '') or 'apprenticeship') != 'apprenticeship':
        return
    paths = {path for attr in attributes for path in MODEL_PATHS.get(attr, ())}
    if not paths:
        return
    values = record_values(learner)
    paths = {path for path in paths if (present(values.get(path)) if creating else
             fingerprint((before or {}).get(path)) != fingerprint(values.get(path)))}
    if not paths:
        return
    from .models import ExtendedIlr
    from .ilr_finalisation import signed_snapshot
    if not admin_actor(request) and not creating and signed_snapshot(learner.pk):
        raise PolicyError('Only an authorised administrator can correct finalised ILR details.')
    row, _ = ExtendedIlr.objects.select_for_update().get_or_create(learner_kind='apprenticeship', learner_id=learner.pk)
    draft = dict(row.wizard_draft or {})
    ledger = deepcopy(draft.get(KEY) or {'version': 1, 'fields': {}})
    changes = {}
    now = timezone.now().isoformat()
    for path in paths:
        value = values.get(path)
        if creating and not present(value):
            continue  # an empty default in a creation form does not claim the learner's first answer
        if not creating and fingerprint((before or {}).get(path)) == fingerprint(value):
            continue
        ledger['fields'][path] = {'source': 'administrator' if admin_actor(request) else 'staff',
                                  'actorId': actor_id(request), 'at': now, 'valueHash': fingerprint(value)}
        if not creating:
            changes[path] = {'before': (before or {}).get(path), 'after': value}
    history = list(draft.get(HISTORY_KEY) or [])
    if changes:
        history.append({'actorId': actor_id(request), 'at': now, 'changes': changes})
    detail_updates = {path.split('.', 1)[1]: values[path] for path in paths if path.startswith('ilrDetails.')}
    if detail_updates:
        from .models import WizardIlrLearnerDetails
        columns = {'legalSex': 'legal_sex', 'niNumber': 'national_insurance_number'}
        WizardIlrLearnerDetails.objects.filter(learner_kind='apprenticeship', learner_id=learner.pk).update(
            **{columns[key]: value for key, value in detail_updates.items()})
        draft['ilrDetails'] = {**(draft.get('ilrDetails') or {}), **detail_updates}
    row.wizard_draft = {**draft, KEY: ledger, HISTORY_KEY: history}
    row.save(update_fields=['wizard_draft', 'updated_at'])
