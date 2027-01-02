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
REDESIGN_SECTIONS = (
    ('agreement', 'Agreement & Parties', 'Review the provider, employer, representative, apprentice and agreement particulars.'),
    ('programme', 'Apprenticeship Programme & Modules', 'Review the assigned programme, modules, dates and cost.'),
    ('funding', 'Funding Arrangement & Eligibility', 'Choose the funding arrangement and confirm the eligibility criteria.'),
    ('manager', 'Line Manager & Functional Skills', 'Nominate a Line Manager and decide on additional Functional Skills.'),
    ('responsibilities', 'Employer Responsibilities', 'Review the employer commitments and confirm wage and funding compliance.'),
    ('declarations', 'Terms, Privacy & Declarations', 'Read the legal terms and make the required declarations and optional choices.'),
)
REDESIGN_PATHS = {
    'organisation.agreement_expiry_rule', 'programme.level', 'programme.accepted',
    'programme.standard_sequence_shared',
    'funding.transfer_subsidy', 'funding.sending_employer_name', 'funding.eligibility_confirmed',
    'declarations.wage_compliance', 'declarations.accuracy', 'declarations.marketing_consent',
    'declarations.terms_part_1_accepted', 'declarations.terms_part_2_accepted',
    'declarations.terms_part_3_accepted', 'declarations.terms_part_4_accepted',
    'declarations.terms_part_5_accepted',
}
REFINEMENT_PATHS = {'programme.standard_sequence_shared'} | {
    f'declarations.terms_part_{number}_accepted' for number in range(1, 6)}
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
    'organisation.agreement_expiry_rule': 'Set expiry date for this agreement',
    'learner.name': 'Full name', 'learner.email': 'Email', 'learner.phone': 'Phone',
    'programme.programme_ref': 'Programme reference', 'programme.title': 'Apprenticeship Programme Name',
    'programme.schedule': 'Published cohort schedule', 'programme.schedule_version': 'Published schedule version',
    'programme.delivery_model': 'Delivery model',
    'programme.planned_start_date': 'Planned Start Date',
    'programme.planned_end_date': 'Planned End Date',
    'programme.duration_months': 'Programme Duration',
    'programme.total_cost': 'Total Programme Cost',
    'programme.level': 'Programme level', 'programme.accepted': 'Do you accept this programme as its face value?',
    'programme.standard_sequence_shared': 'I confirm that the Apprenticeship Standard content and proposed training sequence have been shared with me.',
    'funding.option': 'Funding & Payment',
    'funding.transfer_subsidy': 'Subsidy received in the previous three-year period',
    'funding.sending_employer_name': 'Sending Employer company name',
    'funding.eligibility_confirmed': 'I confirm the seven funding eligibility criteria above',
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
    **{f'declarations.terms_part_{number}_accepted': f'I have read and accept Terms and Conditions Part {number}' for number in range(1, 6)},
    'declarations.terms_version': 'Terms version',
    'declarations.logo_consent': 'Optional: allow use of our company logo in marketing',
    'declarations.data_processing_consent': 'Data processing consent (inactive)',
    'declarations.wage_compliance': 'I confirm that I will comply with all applicable Apprenticeship Funding Rules, National Minimum Wage and National Living Wage requirements.',
    'declarations.accuracy': 'I confirm that the information in this agreement is accurate and complete.',
    'declarations.marketing_consent': 'I agree to receive optional marketing communications from Kent Business College.',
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
    'organisation.agreement_expiry_rule': [
        {'value': 'no_expiry', 'label': 'No Expiry Date – Termination is based on either party\'s request.'},
        {'value': 'full_programme', 'label': 'Effective for the full duration of the apprenticeship programme.'},
    ],
    'funding.transfer_subsidy': [
        {'value': 'under_315000', 'label': 'Under £315,000.'},
        {'value': 'over_315000', 'label': 'More than £315,000.'},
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
FUNDING_CRITERIA = (
    'The apprentice is at least 16 years old.',
    'The apprentice is not in full-time education at the apprenticeship start.',
    'A student loan is not used to fund this apprenticeship.',
    'The apprentice is not taking another government-funded programme or apprenticeship at the same time.',
    'The apprentice meets applicable UK residency and immigration requirements, including residence and work rights.',
    'The apprentice has the right to work and paid PAYE employment in England.',
    'At least 50% of the apprentice’s working hours are in England.',
)
EMPLOYER_RESPONSIBILITIES = (
    'Employ and pay the apprentice lawfully throughout the programme.',
    'Release the apprentice for planned off-the-job training and provide workplace support and equipment.',
    'Support learner development and take part in quarterly progress reviews.',
    'Comply with applicable funding requirements and cooperate with training, assessment and audits.',
    'Notify Kent Business College about breaks in learning and withdrawals.',
)


def field_applies(item, answers):
    """Evaluate a versioned, single-answer visibility rule without executing code."""
    if not item.get('visible', True):
        return False
    condition = item.get('when')
    if not condition:
        return True
    group, key = condition['path'].split('.', 1)
    return answers.get(group, {}).get(key) == condition['equals']


def section_for(path, *, redesign=False):
    group, key = path.split('.', 1)
    if redesign:
        if key == 'authority_declared' or group == 'declarations' and key not in {'wage_compliance'}:
            return 'declarations'
        if group in {'representative', 'organisation', 'learner'}: return 'agreement'
        if group == 'programme': return 'programme'
        if group == 'funding': return 'funding'
        if group in {'line_manager', 'functional_skills'}: return 'manager'
        return 'responsibilities'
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
        if path in REDESIGN_PATHS:
            continue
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


def redesign_layout(*, refined=False):
    """The six employer form sections; Review & Sign is the seventh step.

    The original Revision 3 layout remains reproducible; successor-only
    confirmations are introduced explicitly in the refinement workflow.
    """
    result = [{'key': key, 'title': title, 'description': description, 'fields': []}
              for key, title, description in REDESIGN_SECTIONS]
    by_key = {row['key']: row for row in result}
    old = {field['path']: deepcopy(field) for section in default_layout()
           for field in section['fields']}
    hidden = {'organisation.agreement_expires_at', 'programme.programme_ref',
              'programme.schedule_version', 'programme.delivery_model',
              'functional_skills.preferences', 'line_manager.name',
              'line_manager.change_reviewed', 'declarations.terms_version',
              'declarations.data_processing_consent'}
    for field in FIELDS:
        path = field.path
        if path in REFINEMENT_PATHS and not refined:
            continue
        item = old.get(path) or {'path': path, 'label': LABELS[path], 'description': '',
                                  'kind': field.kind, 'required': field.required,
                                  'visible': True, 'options': deepcopy(OPTIONS.get(path, []))}
        item['visible'] = path not in hidden
        if path in hidden:
            item['required'] = False
        if path == 'programme.schedule':
            item.update(label='Assigned programme modules', required=True, visible=True)
        elif path == 'organisation.agreement_expiry_rule':
            item['label'] = 'Agreement expiry rule'
            item['description'] = ('The apprenticeship programme period includes training, EPA preparation '
                                   'and the end-point assessment period.')
        elif path == 'programme.accepted':
            item['label'] = 'I accept the programme and assigned modules shown above'
            item['description'] = 'Confirm the actual programme and modules shown above.'
        elif path == 'programme.standard_sequence_shared':
            item['description'] = ('This confirms sharing of the Standard content and proposed sequence; '
                                   'it is separate from accepting the indicative programme.')
        elif path == 'funding.option':
            item['options'] = deepcopy(OPTIONS[path])
            item['options'][0]['description'] += ' Original pay-bill threshold: above £3 million; funding-band limits apply.'
            item['options'][1]['description'] += ' Original pay-bill threshold: below £3 million; co-investment may apply.'
        elif path in {'funding.transfer_subsidy', 'funding.sending_employer_name'}:
            item['when'] = {'path': 'funding.option', 'equals': 'levy_transfer'}
            if path == 'funding.transfer_subsidy':
                item['description'] = ('Confirm the subsidy position against the original £315,000 threshold '
                                       'over the previous three-year period. The exact boundary requires legal review.')
        elif path == 'funding.eligibility_confirmed':
            item['description'] = '\n'.join(f'{number}. {text}' for number, text in enumerate(FUNDING_CRITERIA, 1))
        elif path == 'declarations.wage_compliance':
            item['description'] = '\n'.join(f'• {text}' for text in EMPLOYER_RESPONSIBILITIES)
        elif path == 'functional_skills.opt_in':
            item['label'] = 'Would you like this learner to undertake an additional Functional Skills programme?'
            item['description'] = ('Yes: additional fully funded English and/or Maths, with two extra hours of '
                                   'classes per week, subject to applicable funding requirements. '
                                   'No: I do not wish to opt in for this learner.')
        elif path in {'functional_skills.english', 'functional_skills.maths'}:
            item['when'] = {'path': 'functional_skills.opt_in', 'equals': True}
        by_key[section_for(path, redesign=True)]['fields'].append(item)
    order = {
        'agreement': [
            'organisation.name', 'organisation.address_1', 'organisation.address_2',
            'organisation.city', 'organisation.county', 'organisation.postcode',
            'organisation.company_registration_number', 'organisation.size', 'organisation.levy_status',
            'representative.name', 'representative.email', 'representative.phone', 'representative.position',
            'learner.name', 'learner.email', 'learner.phone',
            'organisation.agreement_type', 'organisation.agreement_expiry_rule',
        ],
        'programme': [
            'programme.title', 'programme.level', 'programme.schedule',
            'programme.planned_start_date', 'programme.planned_end_date',
            'programme.duration_months', 'programme.total_cost',
            'programme.standard_sequence_shared', 'programme.accepted',
        ],
        'manager': [
            'line_manager.same_as_representative', 'line_manager.first_name',
            'line_manager.surname', 'line_manager.email', 'line_manager.phone',
            'line_manager.confirmed', 'functional_skills.opt_in',
            'functional_skills.english', 'functional_skills.maths',
        ],
        'declarations': [
            'representative.authority_declared', 'declarations.accuracy',
            'declarations.employer', 'declarations.terms_accepted',
            *[f'declarations.terms_part_{number}_accepted' for number in range(1, 6)],
            'declarations.marketing_consent', 'declarations.logo_consent',
        ],
    }
    for section in result:
        preferred = order.get(section['key'])
        if preferred:
            section['fields'].sort(key=lambda item: preferred.index(item['path'])
                                   if item['path'] in preferred else len(preferred))
    return result


def _validate_checkpoint(item, section_key):
    enabled = item.get('saveCheckpoint', False)
    field = BY_PATH.get(item['path'])
    if type(enabled) is not bool or (enabled and (
            section_key == 'declarations' or not item['visible']
            or item['kind'] in DISPLAY_KINDS | {'object'}
            or field and field.mode in {'locked', 'system'})):
        raise ContractConflict('A save checkpoint needs a visible editable field outside the declarations section.')


def _validate_redesign_layout(raw):
    """Keep the approved core structure and every mapped field, while permitting
    Builder wording edits, custom questions and safe conditional presentation."""
    core = [row[0] for row in REDESIGN_SECTIONS]
    if not isinstance(raw, list) or not 6 <= len(raw) <= 18:
        raise ContractConflict('All six employer form sections are required.')
    keys = [row.get('key') for row in raw if isinstance(row, dict)]
    if len(keys) != len(raw) or len(set(keys)) != len(keys) or keys[:6] != core or any(
            key not in core and not CUSTOM_SECTION.fullmatch(str(key)) for key in keys):
        raise ContractConflict('The seven-section contract structure cannot be changed.')
    baseline = {item['path']: item for section in redesign_layout(refined=True) for item in section['fields']}
    seen, clean = set(), []
    for section in raw:
        if (not isinstance(section, dict) or set(section) - {'key', 'title', 'description', 'fields', 'visible'}
                or not {'key', 'title', 'description', 'fields'}.issubset(section)
                or not isinstance(section['title'], str) or not section['title'].strip()
                or len(section['title']) > 120 or not isinstance(section['description'], str)
                or len(section['description']) > 1000 or not isinstance(section['fields'], list)
                or len(section['fields']) > 70 or type(section.get('visible', True)) is not bool
                or section['key'] in core and section.get('visible') is False):
            raise ContractConflict('Contract form section settings are invalid.')
        rows = []
        for item in section['fields']:
            if (not isinstance(item, dict) or set(item) - {'path', 'label', 'description', 'kind', 'required', 'visible', 'options', 'when', 'includeInPdf', 'saveCheckpoint'}
                    or not {'path', 'label', 'description', 'kind', 'required', 'visible', 'options'}.issubset(item)
                    or not isinstance(item['path'], str) or item['path'] in seen
                    or not isinstance(item['label'], str) or not item['label'].strip() or len(item['label']) > 240
                    or not isinstance(item['description'], str) or len(item['description']) > 1500
                    or type(item['required']) is not bool or type(item['visible']) is not bool
                    or type(item.get('includeInPdf', True)) is not bool
                    or item['kind'] not in CUSTOM_KINDS | {'object'}
                    or not isinstance(item['options'], list) or len(item['options']) > 20):
                raise ContractConflict('A contract form field has invalid settings.')
            _validate_checkpoint(item, section['key'])
            path = item['path']
            expected = baseline.get(path)
            if expected:
                if (section['key'] != section_for(path, redesign=True) or item['kind'] != expected['kind']
                        or item['visible'] != expected['visible'] or item['required'] != expected['required']
                        or item.get('when') != expected.get('when')
                        or item.get('includeInPdf', True) is not True
                        or [option.get('value') for option in item['options']] !=
                           [option['value'] for option in expected['options']]):
                    raise ContractConflict('Protected contract field settings cannot be changed.')
            elif not CUSTOM_PATH.fullmatch(path) or section['key'] == 'declarations':
                raise ContractConflict('Unknown contract form field.')
            elif (item['kind'] in DISPLAY_KINDS and item['required']
                  or (item['kind'] in {'select', 'radio'}) != bool(item['options'])
                  or item['options'] and len(item['options']) < 2):
                raise ContractConflict('Custom question settings are invalid.')
            options = []
            for option in item['options']:
                if (not isinstance(option, dict) or set(option) not in ({'value', 'label'}, {'value', 'label', 'description'})
                        or not isinstance(option['value'], str) or not re.fullmatch(r'[a-z0-9_-]{1,40}', option['value'])
                        or not isinstance(option['label'], str) or not option['label'].strip()
                        or len(option['label']) > 120
                        or 'description' in option and (not isinstance(option['description'], str) or len(option['description']) > 500)):
                    raise ContractConflict('Contract choice options are invalid.')
                options.append(deepcopy(option))
            if len({option['value'] for option in options}) != len(options):
                raise ContractConflict('Contract choice values must be unique.')
            seen.add(path)
            rows.append({**item, 'label': item['label'].strip(), 'options': options})
        clean.append({**section, 'title': section['title'].strip(), 'fields': rows})
    if set(baseline) - seen - REFINEMENT_PATHS:
        raise ContractConflict('Mapped contract fields cannot be deleted.')
    by_path = {item['path']: item for section in clean for item in section['fields']}
    for item in by_path.values():
        condition = item.get('when')
        if condition is None:
            continue
        if (not isinstance(condition, dict) or set(condition) != {'path', 'equals'}
                or condition['path'] == item['path'] or condition['path'] not in by_path
                or not by_path[condition['path']]['visible']
                or by_path[condition['path']]['kind'] != 'bool' and not by_path[condition['path']]['options']):
            raise ContractConflict('Conditional visibility is invalid.')
        source = by_path[condition['path']]
        if (source['kind'] == 'bool' and type(condition['equals']) is not bool
                or source['options'] and condition['equals'] not in [o['value'] for o in source['options']]):
            raise ContractConflict('Conditional choice is invalid.')
    return clean


def validate_layout(raw):
    if raw is None:
        return legacy_layout()
    if isinstance(raw, list) and any(isinstance(row, dict) and row.get('key') == 'agreement' for row in raw):
        return _validate_redesign_layout(raw)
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
            if (not isinstance(item, dict) or set(item) - {'path', 'label', 'description', 'kind', 'required', 'visible', 'options', 'when', 'includeInPdf', 'saveCheckpoint'}
                    or not {'path', 'label', 'description', 'kind', 'required', 'visible', 'options'}.issubset(item)
                    or not isinstance(item['path'], str) or item['path'] in seen
                    or not isinstance(item['label'], str) or not item['label'].strip() or len(item['label']) > 240
                    or not isinstance(item['description'], str) or len(item['description']) > 1000
                    or item['kind'] not in CUSTOM_KINDS | {'object'}
                    or type(item['required']) is not bool or type(item['visible']) is not bool
                    or type(item.get('includeInPdf', True)) is not bool
                    or not isinstance(item['options'], list) or len(item['options']) > 20):
                raise ContractConflict('A contract form field has invalid settings.')
            _validate_checkpoint(item, section['key'])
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
                if condition and (field.required or field.mode in {'master', 'locked', 'system'} or path.startswith(('declarations.', 'funding.'))):
                    raise ContractConflict('Protected contract fields cannot be conditional.')
                if item.get('includeInPdf') is False and (field.required or field.mode in {'master', 'locked', 'system'}
                        or path.startswith(('declarations.', 'funding.'))):
                    raise ContractConflict('Protected contract fields must appear in the PDF.')
                if item['kind'] != field.kind:
                    raise ContractConflict('Existing contract field types cannot be changed.')
                if section['key'] != section_for(path):
                    raise ContractConflict('Existing contract fields cannot move between workflow sections.')
                if field.required and not item['required']:
                    raise ContractConflict('Mandatory contract fields cannot become optional.')
                if field.mode in {'system', 'master', 'locked'} and path not in DERIVED_PROGRAMME_PATHS and item['required'] != field.required:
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
                if (path not in {'declarations.terms_version', 'declarations.data_processing_consent', 'programme.programme_ref'} and (field.required or field.mode in {'master', 'locked'} or path in {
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
    if set(BY_PATH) - REDESIGN_PATHS - seen - (NEW_PATHS if legacy else set()):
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
