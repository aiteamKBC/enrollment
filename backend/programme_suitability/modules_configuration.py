"""Modules share the existing wizard publication/version; defaults are seed data."""
import copy
import json
import math
import re
from pathlib import Path

from .configuration import ConfigurationError, PROGRAMMES
from .module_items import is_group, corrected_pmo_group

KEY = 'programmeModules'
IDENTIFIER = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$')


def defaults():
    return json.loads(Path(__file__).with_name('modules_defaults.json').read_text(encoding='utf-8'))


def legacy_defaults():
    return json.loads(Path(__file__).with_name('modules_legacy_defaults.json').read_text(encoding='utf-8'))


def _text(value, label, required=False):
    if not isinstance(value, str) or len(value) > 12000 or (required and not value.strip()):
        raise ConfigurationError(f'{label} must be valid text' + (' and cannot be empty.' if required else '.'))
    return value.strip()


def _id(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ConfigurationError('Provide a stable alphanumeric module/pathway identifier.')
    return value


def _number(value, label, integer=False, nullable=True):
    if value is None and nullable:
        return None
    try:
        finite = isinstance(value, (int, float)) and math.isfinite(value)
    except OverflowError:
        finite = False
    if isinstance(value, bool) or not finite or value < 0 or (integer and type(value) is not int):
        raise ConfigurationError(f'{label} must be a non-negative ' + ('integer.' if integer else 'number.'))
    return value


def _flag(raw, name, default):
    value = raw.get(name, default)
    if type(value) is not bool:
        raise ConfigurationError(f'{name} must be true or false.')
    return value


def _modules(raw, seen=None, ancestors=None, depth=0):
    if not isinstance(raw, list) or depth > 32:
        raise ConfigurationError('Modules must be a valid nested list without circular references.')
    seen = set() if seen is None else seen
    ancestors = set() if ancestors is None else ancestors
    out = []
    for item in raw:
        if not isinstance(item, dict) or id(item) in ancestors:
            raise ConfigurationError('Invalid or circular module hierarchy.')
        mid = _id(item.get('id'))
        if mid in seen:
            raise ConfigurationError(f'Duplicate module identifier: {mid}.')
        seen.add(mid)
        if any(key in item for key in ('parentId', 'programmeId', 'pathwayId')):
            raise ConfigurationError('Module associations must use their containing programme/pathway and nested items.')
        if 'itemType' in item and item['itemType'] not in ('GROUP', 'MODULE'):
            raise ConfigurationError('Item type must be GROUP or MODULE.')
        if is_group(item):
            if item.get('sessions') is not None or item.get('credits') is not None or _flag(item, 'selectable', False) or _flag(item, 'isMandatory', False):
                raise ConfigurationError('Module groups cannot have sessions, credits, selectable or mandatory settings.')
            out.append({'id': mid, 'itemType': 'GROUP', 'title': _text(item.get('title'), 'Group name', True),
                        'description': _text(item.get('description', ''), 'Group description'),
                        'order': _number(item.get('order', len(out)), 'Group order', integer=True, nullable=False),
                        'active': _flag(item, 'active', True),
                        'items': _modules(item.get('items', []), seen, ancestors | {id(item)}, depth + 1)})
            continue
        if 'items' in item:
            raise ConfigurationError('Only GROUP items may contain child modules.')
        value = {'id': mid, 'title': _text(item.get('title'), 'Module name', True),
                 'description': _text(item.get('description', ''), 'Module description'),
                 'sessions': _number(item.get('sessions'), 'Sessions', integer=True),
                 'order': _number(item.get('order', len(out)), 'Order', integer=True, nullable=False),
                 'active': _flag(item, 'active', True), 'selectable': _flag(item, 'selectable', False),
                 'isMandatory': _flag(item, 'isMandatory', False)}
        if item.get('itemType') == 'MODULE':
            value['itemType'] = 'MODULE'
        if value['isMandatory'] and (not value['selectable'] or item.get('items')):
            raise ConfigurationError('Only selectable actual modules can be mandatory; group headings cannot be mandatory.')
        if item.get('credits') is not None:
            value['credits'] = _number(item['credits'], 'Credits', nullable=False)
        if 'catalogueBindings' in item:
            from .pathway_catalogue import bindings
            value['catalogueBindings'] = bindings(item['catalogueBindings'])
        out.append(value)
    return out


def validate(raw, publishing=False):
    if not isinstance(raw, dict) or type(raw.get('schemaVersion')) is not int or raw['schemaVersion'] not in (1, 2) or not isinstance(raw.get('programmes'), list):
        raise ConfigurationError('Provide a valid version 1 or 2 programme modules configuration.')
    programmes, placed = [], set()
    for programme in raw['programmes']:
        if not isinstance(programme, dict) or not isinstance(programme.get('id'), str) or programme['id'] not in PROGRAMMES or programme['id'] in placed:
            raise ConfigurationError('Modules must reference each supported programme exactly once.')
        pid = programme['id']
        placed.add(pid)
        paths, path_ids = [], set()
        raw_paths = programme.get('pathways', [])
        if not isinstance(raw_paths, list) or (pid != 'PCP_L6' and raw_paths):
            raise ConfigurationError('Only PCP supports pathway configuration.')
        for pathway in raw_paths:
            if not isinstance(pathway, dict):
                raise ConfigurationError('Invalid pathway.')
            path_id = _id(pathway.get('id'))
            if path_id in path_ids:
                raise ConfigurationError(f'Duplicate pathway identifier: {path_id}.')
            path_ids.add(path_id)
            paths.append({'id': path_id, 'title': _text(pathway.get('title'), 'Pathway name', True),
                          **{key: _text(pathway.get(key, ''), f'Pathway {key}') for key in ('subtitle', 'description', 'recognition')},
                          'targetCredits': _number(pathway.get('targetCredits'), 'Target credits'),
                          'requiredOptionalModulesCount': _number(pathway.get('requiredOptionalModulesCount'), 'Required optional module count', integer=True),
                          'order': _number(pathway.get('order', len(paths)), 'Pathway order', integer=True, nullable=False),
                          'active': _flag(pathway, 'active', True),
                          'allowModuleSelection': _flag(pathway, 'allowModuleSelection', True),
                          'modules': _modules(pathway.get('modules', []))})
            if raw['schemaVersion'] == 2 and paths[-1]['active'] and paths[-1]['requiredOptionalModulesCount'] is None:
                raise ConfigurationError('Set the required optional module count for every active PCP pathway.')
            if publishing and paths[-1]['active'] and paths[-1]['requiredOptionalModulesCount'] is None:
                from .modules_rules import available_modules
                if any(m.get('isMandatory') for m in available_modules(paths[-1]['modules'])):
                    raise ConfigurationError('Set the required optional module count before publishing mandatory modules.')
            if paths[-1]['active'] and paths[-1]['requiredOptionalModulesCount'] is not None:
                def check_groups(items):
                    for item in items:
                        if is_group(item) and (item.get('selectable') or item.get('credits', 0) != 0):
                            raise ConfigurationError('Parent group headings must not be selectable or credited modules.')
                        check_groups(item.get('items', []))
                check_groups(paths[-1]['modules'])
                from .modules_rules import validate_pathway_rules
                validate_pathway_rules(paths[-1])
        programmes.append({'id': pid, 'title': _text(programme.get('title'), 'Programme title', True),
                           'modules': _modules(programme.get('modules', [])), 'pathways': paths})
        if 'pathwaySelectionMode' in programme:
            if pid != 'PCP_L6' or programme['pathwaySelectionMode'] != 'whole_pathway' or programme.get('catalogueMatching') != 'home_cohort_name':
                raise ConfigurationError('Unsupported pathway selection mode.')
            from .modules_rules import available_modules
            def active_items(items):
                return [leaf for item in items if item['active']
                        for leaf in (active_items(item.get('items', [])) if is_group(item) else [item])]
            for path in paths:
                if path['active'] and (path['allowModuleSelection'] or path['requiredOptionalModulesCount'] != 0
                        or not available_modules(path['modules'])
                        or any(not m['isMandatory'] or not m['selectable'] for m in active_items(path['modules']))):
                    raise ConfigurationError('All modules in a whole pathway must be required.')
            programmes[-1]['pathwaySelectionMode'] = 'whole_pathway'
        if 'catalogueBindingsVersion' in programme:
            if pid != 'PCP_L6' or type(programme['catalogueBindingsVersion']) is not int or programme['catalogueBindingsVersion'] != 1:
                raise ConfigurationError('Programme Structure pathway bindings are supported for PCP only.')
            programmes[-1]['catalogueBindingsVersion'] = 1
            if 'catalogueMatching' in programme:
                from .pathway_catalogue import NAME_MATCHING
                if programme['catalogueMatching'] not in (NAME_MATCHING, 'cohort_identity'):
                    raise ConfigurationError('Unsupported pathway module matching rule.')
                programmes[-1]['catalogueMatching'] = programme['catalogueMatching']
                if programme['catalogueMatching'] == 'cohort_identity':
                    from .cohort_pathways import identity
                    programmes[-1]['catalogueCohortId'] = identity(programme.get('catalogueCohortId'))
                    if 'catalogueCohortName' in programme:
                        programmes[-1]['catalogueCohortName'] = _text(programme['catalogueCohortName'], 'Cohort name')
                    if isinstance(programme.get('cohortCoverage'), dict):
                        programmes[-1]['cohortCoverage'] = copy.deepcopy(programme['cohortCoverage'])
            if isinstance(programme.get('catalogueSnapshot'), dict):
                programmes[-1]['catalogueSnapshot'] = copy.deepcopy(programme['catalogueSnapshot'])
        if 'cohortPathwaysVersion' in programme or 'cohortPathways' in programme:
            if pid != 'PCP_L6' or type(programme.get('cohortPathwaysVersion')) is not int or programme['cohortPathwaysVersion'] != 1:
                raise ConfigurationError('Cohort pathways are supported for PCP only.')
            from .cohort_pathways import normalize
            programmes[-1].update(cohortPathwaysVersion=1, cohortPathways=normalize(programme.get('cohortPathways')))
    if placed != set(PROGRAMMES):
        raise ConfigurationError('Configure ME L4, MM L6, APM L4 and PCP L6.')
    return {'schemaVersion': raw['schemaVersion'], 'programmes': programmes}


def _retain_modules(previous, current, placed=None):
    if placed is None:
        def identifiers(items):
            return {mid for item in items for mid in [item['id'], *identifiers(item.get('items', []))]}
        placed = identifiers(current)

    def retained_branch(item):
        value = copy.deepcopy(item)
        if 'items' in value:
            value['items'] = [retained_branch(child) for child in value['items'] if child['id'] not in placed]
        return value

    by_id = {item['id']: item for item in current}
    for old in previous:
        if old['id'] not in by_id:
            # A moved module already exists elsewhere in this same pathway.
            if old['id'] not in placed:
                current.append({**retained_branch(old), 'active': False})
        elif old.get('items'):
            item = by_id[old['id']]
            item.setdefault('items', [])
            _retain_modules(old['items'], item['items'], placed)


def integrate_layout(raw, previous, layout):
    if KEY in raw and raw[KEY] is None:
        raise ConfigurationError('Modules configuration cannot be cleared; deactivate its content instead.')
    value = raw.get(KEY, (previous or {}).get(KEY))
    if value is None:
        return
    config = validate(value, publishing=True)
    # Retention must still work when correcting an older misconfigured parent.
    old = validate(corrected_pmo_group((previous or {}).get(KEY) or defaults()))
    for programme in config['programmes']:
        prior = next(p for p in old['programmes'] if p['id'] == programme['id'])
        _retain_modules(prior['modules'], programme['modules'])
        by_id = {p['id']: p for p in programme['pathways']}
        for path in prior['pathways']:
            if path['id'] not in by_id:
                programme['pathways'].append({**copy.deepcopy(path), 'active': False})
            else:
                _retain_modules(path['modules'], by_id[path['id']]['modules'])
    from .pathway_catalogue import publication
    layout[KEY] = publication(validate(config, publishing=True), old)


def with_modules(layout):
    if layout is None:
        return None
    return {**layout, KEY: copy.deepcopy(layout.get(KEY) or defaults())}
