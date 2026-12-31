"""Validate ILR learner-details additions against the published DfE categories.

LLDDCat codes: https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LLDDandHealthProblem/field/LLDDCat
Code 15 is retained for the requested historical option, but expired in 2025;
it must not be silently substituted for a current reporting code.
"""
from decimal import Decimal, InvalidOperation
import re


HEALTH_CODES = frozenset({
    '4', '5', '6', '7', '8', '9', '10', '11', '12', '13', '14', '15',
    '16', '17', '18', '93', '94', '95', '96', '97', '98', '99',
})
ADHD_HEALTH_OPTION = 'ADHD'
HEALTH_OPTIONS = HEALTH_CODES | {ADHD_HEALTH_OPTION}
NONDISCLOSURE_CODES = frozenset({'98', '99'})
OTHER_CODES = frozenset({'93', '94', '95', '96', '97'})
NI_RE = re.compile(r'^[A-CEGHJ-PR-TW-Z]{2}\s?\d{2}\s?\d{2}\s?\d{2}\s?[A-D]$', re.I)
CURRENT_PRIOR_ATTAINMENT = frozenset({
    'No qualifications', 'Entry level', 'Level 1', 'Full level 2',
    'Full level 3', 'Level 4', 'Level 5', 'Level 6', 'Level 7 and above',
})
HISTORICAL_PRIOR_ATTAINMENT = frozenset({'Other qualification, level not known', 'Not known'})


def validate_ilr_additions(details, *, finalise=False):
    """Reject invalid new values on save; require completed answers at Sign + Next.

    Missing keys are valid for historical drafts. Explicitly supplied values are
    always checked, including from staff, without changing staff permissions.
    """
    if not isinstance(details, dict):
        raise ValueError('ILR details must be an object.')
    codes = details.get('healthConditionCodes', [])
    primary = details.get('primaryHealthConditionCode', '')
    support = details.get('additionalSupportDetails', '')
    if not isinstance(codes, list) or any(not isinstance(code, str) or code not in HEALTH_OPTIONS for code in codes):
        raise ValueError('Choose listed health conditions.')
    if len(codes) != len(set(codes)):
        raise ValueError('Choose each health condition only once.')
    reportable_codes = [code for code in codes if code in HEALTH_CODES]
    if not isinstance(primary, str) or (primary and (primary not in reportable_codes or primary in NONDISCLOSURE_CODES)):
        raise ValueError('Choose a primary condition from your selected conditions.')
    if not isinstance(support, str) or len(support) > 4000:
        raise ValueError('Keep additional support details to 4,000 characters or fewer.')
    if any(code in NONDISCLOSURE_CODES for code in codes) and (len(codes) != 1 or primary or support.strip()):
        raise ValueError('A nondisclosure choice cannot be combined with other health answers.')
    health = details.get('longTermDisability')
    if health is not None and not isinstance(health, bool):
        raise ValueError('Choose Yes or No for the health question.')
    if health is not True and (codes or primary or support.strip()):
        raise ValueError('Clear health follow-up answers unless the health answer is Yes.')
    if finalise and health is True:
        if ADHD_HEALTH_OPTION in codes and not reportable_codes:
            raise ValueError('Select an ILR category alongside ADHD before signing.')
        if not reportable_codes or (reportable_codes[0] not in NONDISCLOSURE_CODES and not primary):
            raise ValueError('Select your health conditions and a primary condition before signing.')

    hours = details.get('workingHoursPerWeek', '')
    if hours is None:
        hours = ''
    if hours != '':
        if isinstance(hours, bool) or not isinstance(hours, (str, int, float, Decimal)):
            raise ValueError('Enter valid working hours per week.')
        try:
            number = Decimal(str(hours))
        except InvalidOperation as exc:
            raise ValueError('Enter valid working hours per week.') from exc
        if not number.is_finite() or number <= 0 or number > 168 or number.as_tuple().exponent < -2:
            raise ValueError('Working hours per week must be greater than 0 and no more than 168, with at most two decimal places.')
        if details.get('employmentStatus') != 'In paid employment':
            raise ValueError('Clear working hours when not in paid employment.')
    elif finalise and details.get('employmentStatus') == 'In paid employment':
        raise ValueError('Enter your working hours per week before signing.')

    ni = details.get('niNumber', '')
    if ni is not None and not isinstance(ni, str):
        raise ValueError('Enter a valid National Insurance number.')
    if isinstance(ni, str):
        ni = ni.strip()
    if ni and (not isinstance(ni, str) or not NI_RE.fullmatch(ni.strip())):
        raise ValueError('Enter a valid National Insurance number.')
    if finalise and not ni:
        raise ValueError('Enter a valid National Insurance number before signing.')
    sex = details.get('legalSex')
    if sex and sex not in {'Male', 'Female', 'Other', 'Prefer not to say'}:
        raise ValueError('Choose a listed Legal Sex option.')
    qualification = details.get('highestQualification')
    if qualification and qualification not in CURRENT_PRIOR_ATTAINMENT | HISTORICAL_PRIOR_ATTAINMENT:
        raise ValueError('Choose a listed Education Level option.')


def working_hours_value(value):
    return Decimal(str(value)) if value not in (None, '') else None
