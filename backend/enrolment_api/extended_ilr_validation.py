"""Required Extended ILR answers at Next/submission, never on ordinary draft saves."""
import math
import re

from .wizard_layout import _is_shown, custom_fields
from .phone_validation import valid_phone

# Stable registry identities and existing JSON paths; no new storage columns.
FIELDS = {
    'contactPost': 'contact.byPost', 'contactPhone': 'contact.byPhone', 'contactEmail': 'contact.byEmail',
    'contactWhatsApp': 'contact.byWhatsApp',
    'nokName': 'nextOfKin.fullName', 'nokRelationship': 'nextOfKin.relationship',
    'nokEmail': 'nextOfKin.email', 'nokPhone': 'nextOfKin.phone', 'nokSameAddress': 'nextOfKin.sameAddressAsLearner',
    'employedInEngland': 'eligibility.employedInEngland', 'countryOfResidence': 'eligibility.countryOfResidence',
    'ukEeaNational': 'eligibility.ukEeaNational', 'nationality': 'eligibility.nationality',
    'resident3Years': 'eligibility.residentPrev3Years', 'yearsInUk': 'eligibility.yearsInUk',
    'workPermit': 'eligibility.requiresWorkPermit', 'residencyStatus': 'eligibility.residencyStatus',
    'evidence': 'eligibility.evidenceDescription',
    'employerName': 'employer.organisationName', 'employerPostcode': 'employer.postcode',
    'employerAddress': 'employer.address', 'employerCity': 'employer.city',
    'lineManagerName': 'employer.lineManagerName', 'lineManagerEmail': 'employer.lineManagerEmail',
    'lineManagerPhone': 'employer.lineManagerPhone', 'otherTraining': 'otherTraining.attended12m',
    'caring': 'circumstances.caringResponsibilities', 'otherCircumstances': 'circumstances.other',
    'careLeaver': 'circumstances.careLeaver',
    'residenceForEducation': 'additionalInformation.residenceForFullTimeEducation', 'ehcp': 'additionalInformation.ehcp',
    'atLeast50Percent': 'declarations.atLeast50PercentEngland', 'wageRate': 'declarations.wageRateBand',
    'knownByOtherName': 'declarations.knownByOtherName', 'plrAccessAware': 'declarations.plrAccessAware',
}
BOOLEAN = {'contactPost', 'contactPhone', 'contactEmail', 'contactWhatsApp', 'nokSameAddress', 'employedInEngland',
           'ukEeaNational', 'resident3Years', 'workPermit', 'otherTraining', 'careLeaver',
           'residenceForEducation', 'atLeast50Percent', 'knownByOtherName', 'plrAccessAware'}


def value_at(data, path):
    for part in path.split('.'):
        data = data.get(part) if isinstance(data, dict) else None
    return data


def validate_next_of_kin_email(answers, learner_email):
    contact = value_at(answers or {}, 'nextOfKin.email')
    if (isinstance(contact, str) and isinstance(learner_email, str)
            and contact.strip() and learner_email.strip()
            and contact.strip().casefold() == learner_email.strip().casefold()):
        raise ValueError('Emergency contact email must differ from the learner email address.')


def validate_cv_programme_understanding(answers, draft):
    """Require the relocated questions before the authoritative Submit write."""
    cv = (draft or {}).get('cvJob') or {}
    cv = cv if isinstance(cv, dict) else {}
    custom = (draft or {}).get('custom') or {}
    custom = custom if isinstance(custom, dict) else {}
    missing = []
    for key, custom_key, old_path in (
        ('programmeUnderstanding', 'cf_understanding_of_the_programme', 'understanding.programmeUnderstanding'),
        ('careerProgression', 'cf_career_progression', 'understanding.careerProgression'),
        ('jobRoleRelevance', 'cf_job_role_and_the_programme', 'additionalInformation.jobRoleRelevance'),
    ):
        value = cv[key] if key in cv else custom.get(custom_key) or value_at(answers, old_path)
        if not isinstance(value, str) or not value.strip():
            missing.append('cvJob.' + key)
    if missing:
        raise ValueError('Complete the required CV/Job Description answers: ' + ', '.join(missing) + '.')


def validate_extended_ilr(answers, layout=None, draft=None):
    layout = layout or {}
    steps = layout.get('steps') or []
    step = next((step for step in steps if step.get('slug') == 'ilr'), {})
    if step.get('hidden'):
        return
    indexed = custom_fields(layout)
    items = {key: item for key, (item, _) in indexed.items()}
    ctx = (items, {key: slug for key, (_, slug) in indexed.items()},
           {step.get('slug') for step in steps if step.get('hidden')},
           {item.get('key') for step in steps for item in step.get('items') or []
            if item.get('hidden') or step.get('hidden')})
    configured = {item.get('key'): item for item in step.get('items') or []}
    missing = []
    for name, path in FIELDS.items():
        key = 'xilr.' + name
        item = configured.get(key, {'key': key})
        if not _is_shown(item, ctx, draft or {}, answers):
            continue
        if name == 'contactWhatsApp' and item.get('required') is not True:
            continue
        if name == 'yearsInUk' and value_at(answers, 'eligibility.residentPrev3Years') is not False:
            continue
        if name == 'workPermit' and value_at(answers, 'eligibility.ukEeaNational') is not False:
            continue
        value = value_at(answers, path)
        valid = isinstance(value, bool) if name in BOOLEAN else isinstance(value, str) and bool(value.strip())
        if name == 'yearsInUk':
            valid = type(value) in (int, float) and math.isfinite(value) and value >= 0
        if valid and name in {'nokEmail', 'lineManagerEmail'}:
            valid = bool(re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]{2,}', value.strip()))
        if valid and name in {'nokPhone', 'lineManagerPhone'}:
            valid = valid_phone(value)
        if not valid:
            missing.append(path)
        if name == 'nokSameAddress' and value is False:
            missing.extend('nextOfKin.' + part for part in ('postcode', 'address')
                           if not str(value_at(answers, 'nextOfKin.' + part) or '').strip())
        if name == 'otherTraining' and value is True and not str(value_at(answers, 'otherTraining.completedWhen') or '').strip():
            missing.append('otherTraining.completedWhen')
    for key, (item, slug) in indexed.items():
        if slug == 'ilr' and item.get('required') and _is_shown(item, ctx, draft or {}, answers):
            value = (draft or {}).get('custom', {}).get(key)
            if value is None or value == '' or value == []:
                missing.append(item.get('label') or key)
    if missing:
        raise ValueError('Complete the required Extended ILR answers: ' + ', '.join(missing) + '.')
