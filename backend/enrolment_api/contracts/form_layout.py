"""Versioned presentation of the existing contract field catalogue.

Field paths and modes still come from catalogue.py. Layout edits never create a
new master-data mapping or change a contractual validation rule.
"""
from copy import deepcopy
import re

from .catalogue import BY_PATH, FIELDS
from .domain import ContractConflict

SECTIONS = (
    ('employer', 'Employer & organisation', 'Confirm the employer representative and organisation details.'),
    ('learner', 'Learner details', 'Check the learner covered by this agreement.'),
    ('programme', 'Programme & Funding', 'Review the indicative programme details and select the funding arrangement.'),
    ('manager', 'Line Manager & preferences', 'Nominate the person who will support this learner.'),
    ('declarations', 'Declarations & terms', 'Review declarations and the approved legal text when available.'),
)
LABELS = {
    'representative.name': 'Full name', 'representative.email': 'Work email',
    'representative.phone': 'Phone', 'representative.position': 'Position',
    'representative.authority_declared': 'I am authorised to sign on behalf of the employer',
    'organisation.name': 'Organisation name', 'organisation.address_1': 'Address line 1',
    'organisation.address_2': 'Address line 2', 'organisation.city': 'Town or city',
    'organisation.county': 'County', 'organisation.postcode': 'Postcode',
    'organisation.company_registration_number': 'Company Registration Number, if applicable',
    'organisation.size': 'Number of employees', 'organisation.levy_status': 'Levy status',
    'organisation.agreement_type': 'Agreement type', 'organisation.agreement_expires_at': 'Agreement expiry date',
    'learner.name': 'Full name', 'learner.email': 'Email', 'learner.phone': 'Phone',
    'programme.programme_ref': 'Programme reference', 'programme.title': 'Apprenticeship Programme Name',
    'programme.schedule': 'Published cohort schedule', 'programme.schedule_version': 'Published schedule version',
    'programme.delivery_model': 'Delivery model',
    'programme.planned_start_date': 'Planned Start Date',
    'programme.planned_end_date': 'Planned End Date',
    'programme.duration_months': 'Programme Duration',
    'programme.total_cost': 'Total Programme Cost',
    'funding.option': 'Funding & Payment',
    'functional_skills.opt_in': 'Include additional Functional Skills',
    'functional_skills.english': 'English', 'functional_skills.maths': 'Maths',
    'functional_skills.preferences': 'Functional Skills preferences',
    'line_manager.same_as_representative': "I am also the learner's Line Manager",
    'line_manager.first_name': 'First name', 'line_manager.surname': 'Surname',
    'line_manager.name': 'Full name', 'line_manager.email': 'Work email',
    'line_manager.phone': 'Phone', 'line_manager.confirmed': 'I confirm this Line Manager nomination',
    'line_manager.change_reviewed': 'Existing manager change reviewed',
    'declarations.employer': 'I confirm the employer declaration',
    'declarations.terms_accepted': 'I accept the approved Terms and Conditions',
    'declarations.terms_version': 'Terms version',
    'declarations.logo_consent': 'Optional: allow use of our company logo in marketing',
    'declarations.data_processing_consent': 'Data processing consent (inactive)',
}
OPTIONS = {
    'organisation.agreement_type': [
        {'value': 'fixed', 'label': 'Fixed programme'},
        {'value': 'multiple', 'label': 'Multiple programmes — staff review required'},
    ],
    'funding.option': [
        {'value': 'levy', 'label': 'Levy Employer', 'description': "Funded through your organisation's apprenticeship levy account, subject to available funds."},
        {'value': 'non_levy', 'label': 'Non-Levy Employer', 'description': 'Government-supported funding with an employer contribution where applicable.'},
        {'value': 'levy_transfer', 'label': 'Levy Transfer', 'description': 'Funded through a transfer of apprenticeship levy funds from another employer.'},
    ],
}
NEW_PATHS = {'programme.planned_start_date', 'programme.planned_end_date',
             'programme.duration_months', 'programme.total_cost', 'funding.option'}
HIDDEN_PROGRAMME_PATHS = {'programme.programme_ref', 'programme.schedule',
                          'programme.schedule_version', 'programme.delivery_model'}
DERIVED_PROGRAMME_PATHS = (NEW_PATHS - {'funding.option'}) | {'programme.title'}
CUSTOM_PATH = re.compile(r'^custom\.[0-9a-f]{32}$')
CUSTOM_SECTION = re.compile(r'^custom-[0-9a-f]{32}$')
CUSTOM_KINDS = {'text', 'integer', 'date', 'email', 'phone', 'bool', 'select', 'radio',
                'headline', 'description', 'divider'}
DISPLAY_KINDS = {'headline', 'description', 'divider'}


def field_applies(item, answers):
    """Evaluate a versioned, single-answer visibility rule without executing code."""
    if not item.get('visible', True):
        return False
    condition = item.get('when')
    if not condition:
        return True
    group, key = condition['path'].split('.', 1)
    return answers.get(group, {}).get(key) == condition['equals']


def section_for(path):
    group, key = path.split('.', 1)
    if group in {'representative', 'organisation'}:
        return 'declarations' if key == 'authority_declared' else 'employer'
    if group == 'learner': return 'learner'
    if group == 'programme': return 'programme'
    if group == 'funding': return 'programme'
    if group in {'line_manager', 'functional_skills'}: return 'manager'
    return 'declarations'


def default_layout():
    result = [{'key': key, 'title': title, 'description': description, 'fields': []}
              for key, title, description in SECTIONS]
    by_key = {row['key']: row for row in result}
    for field in FIELDS:
        path = field.path
        visible = path not in {'declarations.terms_version', 'declarations.data_processing_consent'} | HIDDEN_PROGRAMME_PATHS
        by_key[section_for(path)]['fields'].append({
            'path': path, 'label': LABELS[path], 'description': '',
            'kind': field.kind,
            'required': field.required or path in DERIVED_PROGRAMME_PATHS | {'funding.option'}, 'visible': visible,
            'options': deepcopy(OPTIONS.get(path, [])),
        })
    programme = by_key['programme']
    order = ['programme.title', 'programme.planned_start_date', 'programme.planned_end_date',
             'programme.duration_months', 'programme.total_cost', 'funding.option']
    programme['fields'].sort(key=lambda row: order.index(row['path']) if row['path'] in order else len(order))
    next(row for row in programme['fields'] if row['path'] == 'programme.total_cost')['description'] = (
        'Indicative total, subject to Initial Assessment and Recognition of Prior Learning.')
    return result


def legacy_layout():
    """Keep contracts pinned before the funding refinement on their original form."""
    result = default_layout()
    section = next(row for row in result if row['key'] == 'programme')
    section['title'] = 'Programme & schedule'
    section['description'] = 'Review the intended apprenticeship and available schedule.'
    for field in section['fields']:
        if field['path'] in HIDDEN_PROGRAMME_PATHS:
            field['visible'] = True
            field['required'] = field['path'] in {'programme.programme_ref', 'programme.delivery_model'}
        if field['path'] in NEW_PATHS:
            field['visible'] = False
            field['required'] = False
        if field['path'] == 'programme.title':
            field['label'] = 'Programme'
            field['required'] = False
    old_order = ['programme.programme_ref', 'programme.title', 'programme.schedule',
                 'programme.schedule_version', 'programme.delivery_model']
    section['fields'].sort(key=lambda field: old_order.index(field['path'])
                           if field['path'] in old_order else len(old_order))
    return result


def validate_layout(raw):
    if raw is None:
        return legacy_layout()
    if not isinstance(raw, list) or not len(SECTIONS) <= len(raw) <= 18:
        raise ContractConflict('All five contract form sections are required.')
    expected_sections = {row[0] for row in SECTIONS}
    keys = [row.get('key') for row in raw if isinstance(row, dict)]
    if (len(keys) != len(raw) or len(set(keys)) != len(keys)
            or not expected_sections.issubset(keys)
            or any(key not in expected_sections and not CUSTOM_SECTION.fullmatch(str(key)) for key in keys)):
        raise ContractConflict('Contract form section identities cannot be changed.')
    visible_paths = {item.get('path') for section in raw if isinstance(section, dict)
                     for item in section.get('fields', []) if isinstance(item, dict) and item.get('visible')}
    legacy = ('programme.programme_ref' in visible_paths
              and 'programme.delivery_model' in visible_paths
              and not visible_paths.intersection(NEW_PATHS))
    baseline = legacy_layout() if legacy else default_layout()
    seen = set()
    clean = []
    for section in raw:
        if (not isinstance(section, dict) or set(section) - {'key', 'title', 'description', 'fields', 'visible'}
                or not {'key', 'title', 'description', 'fields'}.issubset(section)
                or not isinstance(section['title'], str) or not section['title'].strip()
                or len(section['title']) > 120 or not isinstance(section['description'], str)
                or len(section['description']) > 1000 or not isinstance(section['fields'], list)
                or len(section['fields']) > 60 or type(section.get('visible', True)) is not bool
                or section['key'] in expected_sections and section.get('visible') is False):
            raise ContractConflict('Contract form section settings are invalid.')
        rows = []
        for item in section['fields']:
            if (not isinstance(item, dict) or set(item) - {'path', 'label', 'description', 'kind', 'required', 'visible', 'options', 'when', 'includeInPdf'}
                    or not {'path', 'label', 'description', 'kind', 'required', 'visible', 'options'}.issubset(item)
                    or not isinstance(item['path'], str) or item['path'] in seen
                    or not isinstance(item['label'], str) or not item['label'].strip() or len(item['label']) > 240
                    or not isinstance(item['description'], str) or len(item['description']) > 1000
                    or item['kind'] not in CUSTOM_KINDS | {'object'}
                    or type(item['required']) is not bool or type(item['visible']) is not bool
                    or type(item.get('includeInPdf', True)) is not bool
                    or not isinstance(item['options'], list) or len(item['options']) > 20):
                raise ContractConflict('A contract form field has invalid settings.')
            path = item['path']
            condition = item.get('when')
            if condition is not None and (not isinstance(condition, dict)
                    or set(condition) != {'path', 'equals'}
                    or not isinstance(condition['path'], str)
                    or condition['path'] == path
                    or type(condition['equals']) not in {str, bool, int}
                    or isinstance(condition['equals'], str) and len(condition['equals']) > 100):
                raise ContractConflict('A conditional visibility rule is invalid.')
            if item['required'] and not item['visible'] and path not in {'declarations.terms_version', 'programme.programme_ref'}:
                raise ContractConflict('A required question cannot be hidden.')
            if path in BY_PATH:
                field = BY_PATH[path]
                if condition and (field.required or field.mode in {'correction', 'system'} or path.startswith(('declarations.', 'funding.'))):
                    raise ContractConflict('Protected contract fields cannot be conditional.')
                if item.get('includeInPdf') is False and (field.required or field.mode in {'correction', 'system'}
                        or path.startswith(('declarations.', 'funding.'))):
                    raise ContractConflict('Protected contract fields must appear in the PDF.')
                if item['kind'] != field.kind:
                    raise ContractConflict('Existing contract field types cannot be changed.')
                if section['key'] != section_for(path):
                    raise ContractConflict('Existing contract fields cannot move between workflow sections.')
                if field.required and not item['required']:
                    raise ContractConflict('Mandatory contract fields cannot become optional.')
                if field.mode in {'system', 'correction'} and path not in DERIVED_PROGRAMME_PATHS and item['required'] != field.required:
                    raise ContractConflict('System and prefilled field requirements are fixed.')
                if path in {'declarations.logo_consent', 'declarations.data_processing_consent',
                            'line_manager.same_as_representative'} and item['required']:
                    raise ContractConflict('Optional consent and nomination choices cannot become mandatory.')
                baseline_section = next(row for row in baseline if row['key'] == section['key'])
                baseline_field = next(row for row in baseline_section['fields'] if row['path'] == path)
                if field.mode == 'system' and item['visible'] != baseline_field['visible']:
                    raise ContractConflict('System-generated field visibility is fixed.')
                if path in HIDDEN_PROGRAMME_PATHS | DERIVED_PROGRAMME_PATHS | {'funding.option'} and item['visible'] != baseline_field['visible']:
                    raise ContractConflict('Programme presentation fields are fixed for this template version.')
                if path in DERIVED_PROGRAMME_PATHS | {'funding.option'} and item['required'] != baseline_field['required']:
                    raise ContractConflict('Programme and funding requirements are fixed for this template version.')
                if (path not in {'declarations.terms_version', 'declarations.data_processing_consent', 'programme.programme_ref'} and (field.required or field.mode == 'correction' or path in {
                    'functional_skills.opt_in', 'line_manager.same_as_representative',
                    'declarations.employer', 'declarations.terms_accepted',
                    'representative.authority_declared'})) and not item['visible']:
                    raise ContractConflict('Protected contract fields must remain visible.')
                if path in {'declarations.terms_version', 'declarations.data_processing_consent'} and item['visible']:
                    raise ContractConflict('System metadata and inactive consent cannot be exposed as questions.')
                original_values = [option['value'] for option in OPTIONS.get(path, [])]
                if original_values and [option.get('value') for option in item['options']] != original_values:
                    raise ContractConflict('Existing dropdown values cannot be changed.')
                if not original_values and item['options']:
                    raise ContractConflict('This existing field has no configurable options.')
            elif CUSTOM_PATH.fullmatch(path):
                if section['key'] == 'declarations':
                    raise ContractConflict('Custom questions cannot be contractual declarations.')
                if item['kind'] not in CUSTOM_KINDS:
                    raise ContractConflict('Unsupported custom field type.')
                if item['kind'] in DISPLAY_KINDS and item['required']:
                    raise ContractConflict('Display elements cannot be required.')
                if (item['kind'] in {'select', 'radio'}) != bool(item['options']):
                    raise ContractConflict('Custom choice options are required only for choices.')
                if len(item['options']) and len(item['options']) < 2:
                    raise ContractConflict('A custom choice needs at least two options.')
            else:
                raise ContractConflict('Unknown contract form field.')
            options = []
            for option in item['options']:
                if (not isinstance(option, dict) or set(option) not in ({'value', 'label'}, {'value', 'label', 'description'})
                        or not isinstance(option['value'], str) or not re.fullmatch(r'[a-z0-9_-]{1,40}', option['value'])
                        or not isinstance(option['label'], str) or not option['label'].strip()
                        or len(option['label']) > 120
                        or 'description' in option and (not isinstance(option['description'], str) or len(option['description']) > 500)):
                    raise ContractConflict('Dropdown options are invalid.')
                if path == 'funding.option' and 'description' not in option:
                    raise ContractConflict('Funding options need a description.')
                if path == 'funding.option' and not option['description'].strip():
                    raise ContractConflict('Funding option descriptions cannot be empty.')
                options.append({'value': option['value'], 'label': option['label'].strip(),
                                **({'description': option['description'].strip()} if 'description' in option else {})})
            if len({option['value'] for option in options}) != len(options):
                raise ContractConflict('Dropdown option values must be distinct.')
            if path in BY_PATH and not OPTIONS.get(path) and options:
                raise ContractConflict('Existing field options cannot be added.')
            seen.add(path)
            rows.append({**item, 'label': item['label'].strip(), 'options': options})
        clean.append({**section, 'title': section['title'].strip(), 'fields': rows})
    if set(BY_PATH) - seen - (NEW_PATHS if legacy else set()):
        raise ContractConflict('Existing contract fields cannot be deleted from the template.')
    if legacy and NEW_PATHS - seen:
        programme = next(row for row in clean if row['key'] == 'programme')
        old_fields = {row['path']: row for row in legacy_layout()[2]['fields']}
        programme['fields'].extend(deepcopy(old_fields[path]) for path in NEW_PATHS - seen)
    known_paths = set(seen)
    by_path = {item['path']: item for section in clean for item in section['fields']}
    conditions = {}
    for section in clean:
        for item in section['fields']:
            condition = item.get('when')
            if condition and (condition['path'] not in known_paths
                    or condition['path'].startswith('declarations.')
                    or condition['path'].startswith('programme.')
                    or condition['path'].startswith('representative.authority_declared')):
                raise ContractConflict('Conditional visibility must refer to an available answer field.')
            if condition:
                source = by_path[condition['path']]
                if (source['kind'] != 'bool' and not source['options']) or not source['visible']:
                    raise ContractConflict('Conditions must refer to a visible choice or checkbox.')
                if source['kind'] == 'bool' and type(condition['equals']) is not bool:
                    raise ContractConflict('A checkbox condition must use Yes or No.')
                if source['options'] and condition['equals'] not in [row['value'] for row in source['options']]:
                    raise ContractConflict('Condition value is not an available choice.')
                conditions[item['path']] = condition['path']
    for path in conditions:
        cursor, chain = path, set()
        while cursor in conditions:
            if cursor in chain:
                raise ContractConflict('Conditional visibility cannot contain a cycle.')
            chain.add(cursor)
            cursor = conditions[cursor]
    return clean


def custom_fields(layout):
    return {item['path']: item for section in layout for item in section['fields']
            if section.get('visible', True) and item['path'].startswith('custom.')}
