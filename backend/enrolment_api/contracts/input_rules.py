"""Runtime input policy, separate from immutable published contractual content."""
import re
from learner_api.constants import LEVY_STATUS_CHOICES
from .catalogue import BY_PATH

INLINE_CORRECTIONS = frozenset({
    'organisation.address_1','organisation.address_2','organisation.city','organisation.county',
    'organisation.postcode','organisation.size','organisation.levy_status',
    'representative.phone','representative.position','learner.phone',
})
PHONE_FIELDS = frozenset({'representative.phone','learner.phone','line_manager.phone'})


def input_error(path, value):
    if value is None or value == '':
        return None  # Incomplete drafts remain saveable; issuance enforces required answers.
    if path == 'organisation.size' and (type(value) is not int or value < 1):
        return 'Enter a whole number greater than zero.'
    if path == 'organisation.levy_status' and str(value).strip().casefold() not in {
            'levy','non levy','non-levy','levy paying','levy payer','non levy paying',
            'non-levy paying','yes','no','true','false'}:
        return 'Select Levy or Non levy.'
    if path == 'organisation.company_registration_number' and (
            not isinstance(value,str) or not re.fullmatch(r'(?=.*[0-9])[A-Za-z0-9]{8}',value.strip())):
        return 'Enter an 8-character company registration number, or leave it blank.'
    if path == 'organisation.agreement_type' and value not in {'fixed','multiple'}:
        return 'Select an available agreement type.'
    if path in PHONE_FIELDS:
        phone = str(value).strip()
        base = re.split(r'\s*(?:ext\.?|x)\s*',phone,maxsplit=1,flags=re.I)
        if (not re.fullmatch(r'\+?[0-9 ()/.\-]+',base[0]) or
                not 7 <= len(re.sub(r'\D','',base[0])) <= 15 or
                len(base)>1 and not re.fullmatch(r'\d{1,6}',base[1])):
            return 'Enter a valid phone number, including the area or country code.'
    return None


def validate_input(path, value):
    if problem := input_error(path,value):
        raise ValueError(f'{path}: {problem}')


def validate_patch(patch):
    for group, fields in patch.items():
        for key,value in fields.items():
            validate_input(f'{group}.{key}',value)


def presentation_rules():
    return {'levyStatuses':list(LEVY_STATUS_CHOICES),'inlineCorrections':sorted(INLINE_CORRECTIONS)}
