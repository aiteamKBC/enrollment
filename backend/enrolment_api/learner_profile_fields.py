"""Wizard write-through fields on the existing learner profile, never identity keys."""
import re
from datetime import date
from django.utils import timezone

PROFILE_FIELDS = {
    'title': ('title', 30), 'country': ('country', 100),
    'currentPostcode': ('current_postcode', 12),
    'addressLine1': ('address_line_1', 200), 'addressLine2': ('address_line_2', 200),
    'addressLine3': ('address_line_3', 100), 'addressLine4': ('address_line_4', 100),
    'phone': ('phone_number', 40),
}


def valid_date_of_birth(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        return False
    try:
        birth = date.fromisoformat(value)
    except ValueError:
        return False
    today = timezone.localdate()
    age = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
    return 0 <= age <= 120 and birth < today


def clean_profile(personal, learner, *, editable_dob=False, allow_owned_clears=False):
    from .eligibility_form import COUNTRY_OPTIONS
    from .postcode_lookup import is_valid, formatted
    values = {}
    if 'dob' in personal:
        birth = personal['dob']
        if not isinstance(birth, str):
            raise ValueError('Enter a valid date of birth in the past.')
        stored = str(getattr(learner, 'date_of_birth', '') or '').strip()
        if stored and not editable_dob:
            if birth and birth != stored:
                raise ValueError('Date of birth is already recorded and cannot be changed here.')
        elif birth:
            if not valid_date_of_birth(birth):
                raise ValueError('Enter a valid date of birth in the past.')
            values['date_of_birth'] = birth
        elif editable_dob:
            values['date_of_birth'] = ''
    for key, (attribute, limit) in PROFILE_FIELDS.items():
        if key not in personal:
            continue
        if not isinstance(personal[key], str):
            raise ValueError(f'{key} must be text.')
        value = ' '.join(personal[key].split())
        if len(value) > limit:
            raise ValueError(f'Keep {key} to {limit} characters or fewer.')
        values[attribute] = value
    country = values.get('country', getattr(learner, 'country', '') or '')
    if 'country' in values and country and country not in COUNTRY_OPTIONS and country != getattr(learner, 'country', ''):
        raise ValueError('Choose a listed country.')
    postcode = values.get('current_postcode')
    if 'currentPostcode' in personal and not postcode and not allow_owned_clears:
        # The wizard posts its full draft on every Next, including the empty
        # postcode seeded before the learner reaches ILR. Leave an existing
        # profile value alone and require an answer when ILR is finalised.
        values.pop('current_postcode', None)
    if postcode and country == 'United Kingdom':
        if not is_valid(postcode):
            raise ValueError('Enter a valid UK postcode.')
        values['current_postcode'] = formatted(postcode)
    phone = values.get('phone_number')
    if phone and (not re.fullmatch(r'\+?[0-9 ()-]+', phone) or not 7 <= len(re.sub(r'\D', '', phone)) <= 15):
        raise ValueError('Enter a valid mobile number.')
    return values


def transport_profile(values):
    transported = {key: values[attribute] for key, (attribute, _limit) in PROFILE_FIELDS.items() if attribute in values}
    if 'date_of_birth' in values:
        transported['dob'] = values['date_of_birth']
    return transported


def without_profile_fields(personal):
    # Keep the wizard snapshot as the learner's latest explicit answer. The
    # typed profile columns are the durable record, while this existing draft
    # contract preserves deliberate clears and prevents an older Eligibility
    # prefill from replacing an edit on refresh.
    return dict(personal)
