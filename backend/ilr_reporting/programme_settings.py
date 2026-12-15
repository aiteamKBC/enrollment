"""Programme ILR defaults and the catalogue mapping used by learner entry."""
import uuid

from django.db import transaction

from .catalogue import release
from .lars import aims
from .template_repository import _programme, current_draft, publish_template, save_draft
from .template_rules import publication_snapshot, validate_template
from .template_workflow import TemplateInvalid

COMPONENTS = {'2026-27': {'651': 'Z0002040', '349': 'Z0001977', '348': 'Z0002077', '128': 'Z0001976'}}


def standard_code(programme):
    if not programme:
        return ''
    references = {str(item.get('value') or '').strip() for item in programme.custom_fields or []
                  if isinstance(item, dict) and str(item.get('label', '')).strip().casefold() == 'apprenticeship reference'}
    if len(references) > 1:
        return ''
    value = next(iter(references), (programme.standard or '').strip())
    return value if value.isdigit() and len(value) <= 8 else ''


def assessment_code(programme):
    # Programme Structure accepts longer free text than the ILR field.
    value = programme.epao_registration_number.strip() if programme else ''
    return value if len(value) <= 20 else ''


def defaults(programme, year, component=None):
    release(year)
    standard = standard_code(programme)
    if component is None:
        component = COMPONENTS.get(year, {}).get(standard, '')
    return {'collection_year': year, 'effective_from': year[:4] + '-08-01',
            'effective_to': f'{int(year[:4]) + 1}-07-31', 'standard_code': standard,
            'funding_model': '36', 'programme_type': '25', 'source_of_funding': '105',
            'programme_aim': {'aim_type': '1', 'learn_aim_ref': 'ZPROG001',
                              'fam_defaults': [{'type': 'ACT', 'code': '1'}]},
            'component_aims': [{'aim_type': '3', 'learn_aim_ref': component,
                                'english_maths_component': False, 'fam_defaults': []}] if component else [],
            'delivery_monitoring_defaults': []}


def _components(template):
    rows = template.get('component_aims') if isinstance(template, dict) else None
    if rows is None:
        return []
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError('The saved component aims need review before these settings can be edited.')
    return rows


def settings_data(programme, year, saved):
    template = (saved.get('template') or {}) if saved else defaults(programme, year)
    if not isinstance(template, dict):
        raise ValueError('The saved ILR settings need review before they can be edited.')
    components = _components(template)
    component = str(components[0].get('learn_aim_ref') or '') if components else ''
    mapping = {'standard_code': standard_code(programme), 'organisation': programme.epao,
               'registration': programme.epao_registration_number}
    issues = validate_template({**template, 'standard_code': mapping['standard_code']}, stage='publish')['issues']
    return {'revision': saved['revision'] if saved else 0, 'mapping': mapping,
            'component': component, 'titles': {code: aims()[code].title for code in ('ZPROG001', component) if code in aims()},
            'warnings': list(dict.fromkeys(issue['message'] for issue in issues))}


@transaction.atomic
def programme_settings(programme_id, year, *, body=None, revision=None, actor=None):
    programme = _programme(programme_id, lock=body is not None)
    stored = current_draft(programme_id, year)
    if body is not None:
        if set(body) != {'component'} or not isinstance(body['component'], str):
            raise ValueError('Choose a component learning aim.')
        code = body['component'].strip().upper()
        if code not in aims() or code == 'ZPROG001':
            raise ValueError('Choose a recognised LARS component learning aim.')
        template = defaults(programme, year, code)
        if stored:
            old = stored['template'] or {}
            if not isinstance(old, dict):
                raise ValueError('The saved ILR settings need review before they can be edited.')
            components = _components(old)
            if len(components) > 1 or any(row.get('english_maths_component') for row in components):
                raise ValueError('This existing template has additional component rules and needs individual review.')
            template['delivery_monitoring_defaults'] = old.get('delivery_monitoring_defaults', [])
            if (revision == stored['revision'] and template == old
                    and programme.ilr_template_versions.filter(collection_year=year, source_draft_revision=revision,
                                                               sealed_at__isnull=False).exists()):
                return settings_data(programme, year, stored)
        try:
            stored = save_draft(programme_id, year, expected_revision=revision, template=template, actor=actor)
        except TemplateInvalid as exc:
            raise ValueError(next(item['message'] for item in exc.validation['issues'] if item['severity'] == 'error')) from exc
        if validate_template(template, stage='publish')['publishable']:
            publish_template(programme_id, year, expected_revision=stored['revision'],
                             reviewed_hash=publication_snapshot(template)[1], publication_key=uuid.uuid4(), actor=actor)
    return settings_data(programme, year, stored)
