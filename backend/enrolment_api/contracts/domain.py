"""Pure validation and transition rules for Contract of Services."""
from copy import deepcopy
from datetime import date
import re
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from .catalogue import BY_PATH, GROUPS


class ContractConflict(ValueError):
    pass


TRANSITIONS = {
    'draft': {'invited', 'correction_pending', 'ready_to_issue', 'cancelled'},
    'invited': {'draft', 'correction_pending', 'ready_to_issue', 'cancelled'},
    'correction_pending': {'draft', 'invited', 'cancelled'},
    'ready_to_issue': {'awaiting_employer_signature', 'correction_pending', 'cancelled'},
    'awaiting_employer_signature': {'awaiting_provider_signature', 'completed', 'cancelled'},
    'awaiting_provider_signature': {'completed', 'cancelled'},
    'completed': {'superseded'},
    'cancelled': set(), 'superseded': set(),
}
ANSWER_GROUPS = GROUPS
SENSITIVE_FIELDS = {
    ('organisation', 'name'), ('organisation', 'company_registration_number'),
    ('organisation', 'legal_entity'), ('learner', 'name'), ('learner', 'email'),
    ('representative', 'name'), ('representative', 'email'), ('programme', 'programme_ref'),
}


def transition(current, target):
    if target not in TRANSITIONS.get(current, set()):
        raise ContractConflict(f'Cannot move contract from {current} to {target}.')
    return target


def validated_answers(payload):
    if not isinstance(payload, dict) or set(payload) - set(ANSWER_GROUPS) - {'custom'}:
        raise ValueError('Unknown contract answer group.')
    clean = {}
    for group, fields in payload.items():
        if group == 'custom':
            if (not isinstance(fields, dict) or len(fields) > 160
                    or any(not re.fullmatch(r'[0-9a-f]{32}', key) or
                           (value is not None and (type(value) not in {str, bool, int} or
                            isinstance(value, str) and len(value) > 1000)) for key, value in fields.items())):
                raise ValueError('Invalid custom contract answers.')
            clean[group] = deepcopy(fields)
            continue
        if not isinstance(fields, dict) or set(fields) - ANSWER_GROUPS[group]:
            raise ValueError(f'Invalid {group} answers.')
        for key, value in fields.items():
            definition = BY_PATH[f'{group}.{key}']
            if value is None or value == '':
                continue
            if definition.kind == 'bool' and type(value) is not bool:
                raise ValueError(f'{group}.{key} must be a boolean.')
            if definition.kind == 'integer' and (type(value) is not int or value < (1 if (group, key) == ('organisation', 'size') else 0)):
                raise ValueError(f'{group}.{key} must be a positive integer.' if (group, key) == ('organisation', 'size') else f'{group}.{key} must be a non-negative integer.')
            if definition.kind == 'object' and not isinstance(value, dict):
                raise ValueError(f'{group}.{key} must be an object.')
            if definition.kind == 'date':
                try:
                    date.fromisoformat(value)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f'{group}.{key} must be an ISO date.') from exc
            if definition.kind == 'email':
                try:
                    validate_email(value)
                except (TypeError, ValidationError) as exc:
                    raise ValueError(f'{group}.{key} must be an email.') from exc
            if definition.kind in {'text', 'select'} and (not isinstance(value, str) or len(value) > 1000):
                raise ValueError(f'{group}.{key} must be text of at most 1000 characters.')
            if (group, key) == ('organisation', 'agreement_expiry_rule') and value not in {'no_expiry', 'full_programme'}:
                raise ValueError('Select a valid agreement expiry rule.')
            if (group, key) == ('funding', 'transfer_subsidy') and value not in {'under_315000', 'over_315000'}:
                raise ValueError('Select a valid levy transfer subsidy declaration.')
        clean[group] = deepcopy(fields)
    if len(str(clean)) > 32000:
        raise ValueError('Contract answers are too large.')
    return clean


def merge_answers(current, patch):
    result = validated_answers(current)
    for group, fields in validated_answers(patch).items():
        result.setdefault(group, {}).update(fields)
    return result


def issuance_missing(answers, pending_sensitive, *, verified_email=False, form_layout=None):
    answers = validated_answers(answers)
    representative = answers.get('representative', {})
    manager = answers.get('line_manager', {})
    declarations = answers.get('declarations', {})
    organisation = answers.get('organisation', {})
    learner = answers.get('learner', {})
    programme = answers.get('programme', {})
    redesign = bool(form_layout and any(row.get('key') == 'agreement' for row in form_layout))
    missing = []
    if pending_sensitive: missing.append('pending_sensitive_corrections')
    if not verified_email: missing.append('representative_email_verification')
    if not representative.get('name') or not representative.get('email') or not representative.get('authority_declared'):
        missing.append('representative_authority')
    for group, fields in ((organisation, ('name', 'address_1', 'city', 'postcode', 'size', 'levy_status', 'agreement_type',
                                          'agreement_expiry_rule' if redesign else 'agreement_expires_at')),
                          (learner, ('name', 'email', 'phone')),
                          (programme, ('programme_ref',))):
        missing.extend(f'{key}_missing' for key in fields if group.get(key) is None or group.get(key) == '')
    if organisation.get('agreement_type') == 'multiple':
        missing.append('multiple_programme_contract_needs_business_design')
    if organisation.get('agreement_type') not in {None, '', 'fixed', 'multiple'}:
        missing.append('agreement_type_invalid')
    if redesign:
        if type(organisation.get('size')) is not int or organisation['size'] < 1:
            missing.append('employee_count_must_be_positive')
        if organisation.get('agreement_expiry_rule') not in {'no_expiry', 'full_programme'}:
            missing.append('agreement_expiry_rule_invalid')
        for key in ('title', 'level', 'planned_start_date', 'planned_end_date', 'duration_months', 'total_cost'):
            if programme.get(key) in (None, ''):
                missing.append(f'programme_{key}_missing')
        schedule = programme.get('schedule')
        if not isinstance(schedule, dict) or not schedule.get('modules'):
            missing.append('programme_modules_missing')
        if programme.get('accepted') is not True:
            missing.append('programme_acceptance_missing')
    levy_status = str(organisation.get('levy_status') or '').strip().casefold()
    funding_route = answers.get('funding', {}).get('option')
    if redesign:
        funding = answers.get('funding', {})
        if funding_route not in {'levy', 'non_levy', 'levy_transfer'}:
            missing.append('funding_arrangement_missing')
        if funding_route == 'levy_transfer' and (
                funding.get('transfer_subsidy') not in {'under_315000', 'over_315000'}
                or not str(funding.get('sending_employer_name') or '').strip()):
            missing.append('levy_transfer_details_missing')
        if funding.get('eligibility_confirmed') is not True:
            missing.append('funding_eligibility_confirmation_missing')
    if ((levy_status in {'yes', 'true', 'levy', 'levy paying', 'levy payer'} and funding_route == 'non_levy')
            or (levy_status in {'no', 'false', 'non levy', 'non-levy', 'non levy paying', 'non-levy paying'}
                and funding_route == 'levy')):
        missing.append('funding_route_conflicts_with_levy_status')
    if not manager.get('same_as_representative') and not all(manager.get(k) for k in ('first_name', 'surname', 'email', 'phone')):
        missing.append('line_manager_identity')
    if not manager.get('confirmed'):
        missing.append('line_manager_confirmation')
    fs = answers.get('functional_skills', {})
    if type(fs.get('opt_in')) is not bool:
        missing.append('functional_skills_choice')
    if fs.get('opt_in') and not (fs.get('english') or fs.get('maths')):
        missing.append('functional_skills_subject')
    if (not form_layout or any(item['path'] == 'programme.delivery_model' and item['visible']
                               for section in form_layout for item in section['fields'])) and not programme.get('delivery_model'):
        missing.append('programme_delivery_model')
    manager_email = representative.get('email') if manager.get('same_as_representative') else manager.get('email')
    if learner.get('email') and str(representative.get('email') or '').strip().casefold() == str(learner['email']).strip().casefold():
        missing.append('learner_cannot_be_employer_signatory')
    if learner.get('email') and str(manager_email or '').strip().casefold() == str(learner['email']).strip().casefold():
        missing.append('learner_cannot_be_line_manager')
    if not declarations.get('employer') or not declarations.get('terms_accepted') or not declarations.get('terms_version'):
        missing.append('declarations_and_terms')
    if redesign and (declarations.get('accuracy') is not True or declarations.get('wage_compliance') is not True):
        missing.append('employer_commitments_missing')
    if form_layout:
        from .form_layout import field_applies
        for section in form_layout:
            if not section.get('visible', True):
                continue
            for item in section['fields']:
                if not field_applies(item, answers) or not item['required']:
                    continue
                group, key = item['path'].split('.', 1)
                if (group == 'line_manager' and key in {'first_name', 'surname', 'email', 'phone'}
                        and answers.get('line_manager', {}).get('same_as_representative') is True):
                    continue
                if (group == 'functional_skills' and key in {'english', 'maths', 'preferences'}
                        and answers.get('functional_skills', {}).get('opt_in') is not True):
                    continue
                value = answers.get(group, {}).get(key)
                if value is None or value == '' or (item['kind'] == 'bool' and value is not True
                        and item['path'] != 'functional_skills.opt_in'):
                    missing.append(f'{item["path"]}_missing')
    return missing


def completion_valid(*, issue_id, artifact_hash, employer_signature, provider_signature,
                     provider_required, pending_sensitive, manager_assigned, representative_email,
                     terms_version=None):
    if not issue_id or not artifact_hash or pending_sensitive or not manager_assigned:
        return False
    if (not employer_signature or employer_signature.pdf_sha256 != artifact_hash
            or not employer_signature.authority_declared
            or (terms_version is not None and employer_signature.consent_version != terms_version)
            or str(employer_signature.verified_email).strip().casefold() != str(representative_email).strip().casefold()):
        return False
    if provider_required and (not provider_signature or provider_signature.pdf_sha256 != artifact_hash
                              or not provider_signature.authority_declared):
        return False
    return True


def is_sensitive(target_kind, field_key):
    return (target_kind, field_key) in SENSITIVE_FIELDS
