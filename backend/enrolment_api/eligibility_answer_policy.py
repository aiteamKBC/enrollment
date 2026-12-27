"""Authoritative Eligibility answers in the Extended ILR JSON document.

The former negative Q5 and more-than-50% answers have distinct keys and are
never interpreted as the new positive/at-least answers.
"""
from copy import deepcopy
from django.utils import timezone

HISTORY_KEY = '_eligibilityAnswerCorrections'
ORIGINAL_KEY = '_eligibilityAnswerSignedOriginal'
MANDATORY_SOURCE_PATHS = frozenset({
    'eligibility.residentPrev3Years',
    'additionalInformation.residenceForFullTimeEducation',
    'declarations.atLeast50PercentEngland',
})


def value_at(document, path):
    value = document
    for part in path.split('.'):
        value = value.get(part) if isinstance(value, dict) else None
    return value


def put(document, path, value):
    section, name = path.split('.', 1)
    document.setdefault(section, {})[name] = value


def source_values(source):
    return {f'{section}.{name}': value for section, fields in (source or {}).items()
            if isinstance(fields, dict) for name, value in fields.items()
            if value is not None and value != ''}


def effective_source(prefill, history):
    values = source_values((prefill or {}).get('_sourceAnswers'))
    for event in history or []:
        for path, change in (event.get('changes') or {}).items():
            if path in values or path in MANDATORY_SOURCE_PATHS:
                values[path] = change.get('after')
    return values


def display(answers, prefill, history, *, signed=False):
    result = deepcopy(answers or {})
    if not signed:
        for path, value in effective_source(prefill, history).items():
            put(result, path, value)
    return result


def accept(incoming, stored, prefill, history, *, admin, actor, signed=False):
    """Return canonical answers and auditable corrections, without a DB write."""
    if signed and not admin:
        if incoming != (stored or {}):
            raise ValueError('The signed Extended ILR is read-only for the learner.')
        return deepcopy(stored or {}), deepcopy(history or []), False
    result = deepcopy(incoming)
    source = effective_source(prefill, history)
    protected = set(source) | MANDATORY_SOURCE_PATHS
    changes = {}
    for path in protected:
        requested = value_at(result, path)
        old = value_at(stored or {}, path)
        canonical = source.get(path)
        if admin:
            if requested is not None and requested != canonical:
                changes[path] = {'before': canonical, 'after': requested}
            elif canonical is not None:
                put(result, path, canonical)
        else:
            if requested is not None and requested != canonical and requested != old:
                raise ValueError(f'{path} is protected. Ask an authorised administrator to correct it.')
            if canonical is not None:
                put(result, path, canonical)
            elif old is not None:
                put(result, path, old)
            elif requested is not None:
                raise ValueError(f'{path} is protected. Ask an authorised administrator to correct it.')
    updated = deepcopy(history or [])
    if changes:
        updated.append({'at': timezone.now().isoformat(), 'actorId': str(actor), 'changes': changes})
    return result, updated, bool(changes)
