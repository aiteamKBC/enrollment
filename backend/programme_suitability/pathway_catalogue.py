"""PCP names and cohort-scoped preference bindings; never academic assignments.

Old explicit-ID snapshots remain readable. New name-based drafts resolve the
selected modules in the learner's existing home curriculum at preference save.
"""
from copy import deepcopy
import unicodedata
from uuid import UUID

from .configuration import ConfigurationError
from .modules_rules import available_modules


def pcp(config):
    return next((p for p in (config or {}).get('programmes', []) if p.get('id') == 'PCP_L6'), {})


NAME_MATCHING = 'home_cohort_name'
WHOLE_PATHWAY = 'whole_pathway'


def name_key(value):
    """Whole-name equality; never abbreviations, fuzzy matches or tutor stripping."""
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split())


def name_configuration(config):
    result = deepcopy(config)
    definition = pcp(result)
    definition.update(catalogueBindingsVersion=1, catalogueMatching=NAME_MATCHING)
    definition.pop('catalogueSnapshot', None)
    definition.pop('cohortCoverage', None)
    for path in definition.get('pathways', []):
        for module in available_modules(path['modules']):
            module.pop('catalogueBindings', None)
    return result


def whole_pathway_configuration(config):
    """Prepare the editable Programme Structure draft, never a learner snapshot.

    Keep names, IDs, order and inactive history. Every visible module belongs to
    the selected path. Existing validators consume mandatory IDs and a derived
    total; there is no fixed six-credit requirement in this mode.
    """
    from .module_items import is_group
    result = name_configuration(config)
    definition = pcp(result)
    definition['pathwaySelectionMode'] = WHOLE_PATHWAY
    def required(items):
        for item in items:
            if is_group(item):
                required(item.get('items', []))
            else:
                item.update(selectable=True, isMandatory=True)
    for path in definition.get('pathways', []):
        required(path['modules'])
        path.update(allowModuleSelection=False, requiredOptionalModulesCount=0,
                    targetCredits=sum(m.get('credits') or 0 for m in available_modules(path['modules'])))
    return result


def name_issues(config):
    from .modules_configuration import defaults
    established = {p['id']: p for p in pcp(defaults())['pathways'] if p['active']}
    active = [p for p in pcp(config).get('pathways', []) if p.get('active')]
    issues = []
    if {p['id'] for p in active} != set(established):
        issues.append('Keep the three established PCP pathways.')
    for path in active:
        rules = established.get(path['id'])
        expected = {m['id']: m for m in available_modules(rules['modules'])} if rules else {}
        actual = {m['id']: m for m in available_modules(path['modules'])}
        settings = ('targetCredits', 'requiredOptionalModulesCount', 'allowModuleSelection')
        # Names and display order are editable, and staff can add optional
        # choices. Existing module requirements and six-credit rules survive.
        whole = pcp(config).get('pathwaySelectionMode') == WHOLE_PATHWAY
        changed_rules = (not rules or any(path.get(k) != rules.get(k) for k in settings)
            or any(mid not in actual or actual[mid].get('credits') != module.get('credits')
                   or bool(actual[mid].get('isMandatory')) != bool(module.get('isMandatory'))
                   for mid, module in expected.items())
            or any(module.get('isMandatory') or not module.get('credits', 0) > 0
                   for mid, module in actual.items() if mid not in expected))
        if whole:
            if not actual:
                issues.append(f"{path['title']}: add at least one module.")
            if path.get('allowModuleSelection') or path.get('requiredOptionalModulesCount') != 0 or any(not m.get('isMandatory') for m in actual.values()):
                issues.append(f"{path['title']}: all modules must be included in the selected pathway.")
        elif changed_rules:
            issues.append(f"{path['title']}: keep the existing mandatory, optional and six-credit rules.")
        seen = set()
        for module in available_modules(path['modules']):
            key = name_key(module['title'])
            if not key:
                issues.append(f"{path['title']}: enter a module name.")
            elif key in seen:
                issues.append(f"{path['title']}: module name '{module['title']}' appears more than once.")
            seen.add(key)
    return issues


def resolve_names(config, row, choice):
    """Bind selected names to this learner's current home delivery identities.

    Only the caller's existing assessment preference transaction persists this
    result. No catalogue, cohort, assignment or report record is written.
    """
    if pcp(config).get('catalogueMatching') != NAME_MATCHING:
        return config
    from .your_modules import learner_data
    data = learner_data(row.learner_kind, row.learner_id, require_layout=False, scope_pathway=False)
    if data['status'] != 'ready':
        raise ConfigurationError(data.get('message') or 'Your home-cohort modules are unavailable.')
    result = deepcopy(config)
    definition = pcp(result)
    definition['cohortCoverage'] = {}
    path = next(p for p in definition['pathways'] if p['id'] == choice['pathway'])
    selected = set(choice['modulesByPathway'][path['id']])
    names = {m['id']: name_key(m['name']) for m in data['modules']}
    home = [o for o in data['offerings'] if o['home']]
    errors, chosen = [], {}
    for candidate in definition['pathways']:
        for module in available_modules(candidate['modules']):
            module.pop('catalogueBindings', None)
    for module in available_modules(path['modules']):
        if module['id'] not in selected:
            continue
        matches = [o for o in home if names.get(o['moduleId']) == name_key(module['title'])]
        if len(matches) != 1:
            reason = 'No module with this name' if not matches else 'More than one matching module delivery'
            errors.append(f"{module['title']}: {reason} in your home cohort ({data['homeCohort']['name']}). Contact admissions to review the module name.")
            continue
        offering = matches[0]
        module['catalogueBindings'] = [{'moduleId': offering['moduleId'], 'revisionId': offering['revisionId']}]
        chosen[module['id']] = offering
    if errors:
        raise ConfigurationError(' '.join(errors))
    from .catalog_models import CatalogModuleRevision
    revisions = {str(r.pk): r for r in CatalogModuleRevision.objects.filter(pk__in=[o['revisionId'] for o in chosen.values()])}
    known = {r['catalogueKsbId'] for r in definition['catalogueSnapshot']['records']}
    for key, offering in chosen.items():
        revision = revisions.get(offering['revisionId'])
        if not revision or str(revision.module_id) != offering['moduleId']:
            raise ConfigurationError('A matching module curriculum changed. Reload and try again.')
        if any(not isinstance(k, dict) or k.get('id') not in known for k in revision.ksbs):
            raise ConfigurationError('A matching module references a KSB outside the published programme catalogue. Admissions must review its curriculum.')
        definition['cohortCoverage'][f"{path['id']}:{key}"] = sorted({k['id'] for k in revision.ksbs})
    return result


def bindings(raw):
    if not isinstance(raw, list) or len(raw) > 200:
        raise ConfigurationError('Academic bindings must be a list of module and curriculum revision IDs.')
    result = []
    for item in raw:
        if not isinstance(item, dict) or set(item) != {'moduleId', 'revisionId'}:
            raise ConfigurationError('Each academic binding needs an explicit moduleId and revisionId.')
        try:
            value = {key: str(UUID(item[key])) for key in ('moduleId', 'revisionId')}
        except (ValueError, TypeError, AttributeError):
            raise ConfigurationError('Academic bindings require valid UUIDs.')
        if value in result:
            raise ConfigurationError('Duplicate academic binding.')
        result.append(value)
    return result


def sources(programme_id=None, cohort_id=None):
    from .catalog_models import CatalogProgramme, CatalogModuleRevision, CatalogKsb, CatalogDelivery
    query = CatalogProgramme.objects.filter(external_id='PROG-PCP-L6', source_system='lms', archived_at__isnull=True)
    if programme_id:
        query = query.filter(pk=programme_id)
    programme = query.first()
    if not programme:
        raise ConfigurationError('Select the imported PCP programme in Programme Structure.')
    revisions = list(CatalogModuleRevision.objects.filter(module__programme=programme, module__archived_at__isnull=True)
                     .select_related('module').order_by('module__name', '-number'))
    ksbs = list(CatalogKsb.objects.filter(programme=programme, archived_at__isnull=True).order_by('code'))
    deliveries = list(CatalogDelivery.objects.filter(module__programme=programme, archived_at__isnull=True,
                      group__archived_at__isnull=True, group__cohort__archived_at__isnull=True)
                      .filter(**({'group__cohort_id': cohort_id} if cohort_id else {}))
                      .select_related('group__cohort'))
    if cohort_id:
        revisions = [r for r in revisions if r.module.source_status not in ('archived', 'deleted', 'inactive')
                     and any(d.module_revision_id == r.pk and d.group.source_status not in ('archived', 'deleted', 'inactive')
                             and d.group.cohort.source_status not in ('archived', 'deleted', 'inactive') for d in deliveries)]
        deliveries = [d for d in deliveries if d.group.source_status not in ('archived', 'deleted', 'inactive')
                      and d.group.cohort.source_status not in ('archived', 'deleted', 'inactive')]
    return {'programmeId': str(programme.pk), 'revisions': [
        {'id': str(r.pk), 'moduleId': str(r.module_id), 'name': r.name, 'moduleName': r.module.name,
         'number': r.number, 'externalId': r.module.external_id, 'ksbs': r.ksbs,
         'deliveries': [{'id': str(d.pk), 'cohortId': str(d.group.cohort_id), 'cohort': d.group.cohort.name,
                         'groupId': str(d.group_id), 'group': d.group.name}
                        for d in deliveries if d.module_revision_id == r.pk]} for r in revisions],
        'ksbs': [{'id': str(k.pk), 'code': k.code, 'description': k.description, 'kind': k.kind,
                  'standard': k.standard, 'standardVersion': k.standard_version} for k in ksbs]}


def module_name_options(source):
    """Offer actual local delivery names for an explicit staff choice, not fuzzy bindings."""
    options = {}
    for revision in source['revisions']:
        if not revision['deliveries']:
            continue
        name = revision['moduleName']
        entry = options.setdefault(name, {})
        for delivery in revision['deliveries']:
            cohort = entry.setdefault(delivery['cohortId'], {'id': delivery['cohortId'], 'name': delivery['cohort'], 'groups': set()})
            cohort['groups'].add(delivery['group'])
    return [{'name': name, 'cohorts': [{**cohort, 'groups': sorted(cohort['groups'])}
             for cohort in sorted(cohorts.values(), key=lambda item: (item['name'], item['id']))]}
            for name, cohorts in sorted(options.items(), key=lambda item: (name_key(item[0]), item[0]))]


def inspect(config, source):
    """Validate exact identities; return every unresolved item for draft review."""
    definition = pcp(config)
    if definition.get('catalogueMatching') == NAME_MATCHING:
        issues = name_issues(config)
        if not source['ksbs']:
            issues.append('The PCP KSB library is unavailable.')
        standards = {(k['standard'], k['standardVersion']) for k in source['ksbs']}
        if len(standards) != 1 or any(not a or not b for a, b in standards):
            issues.append('PCP requires one verified standard and version for its KSB library.')
        return {'issues': issues, 'coverage': {}, 'publishable': not issues}
    revisions = {r['id']: r for r in source['revisions']}
    ksbs = {k['id']: k for k in source['ksbs']}
    issues, coverage = [], {}
    from .modules_configuration import defaults
    established = {p['id']: p for p in pcp(defaults())['pathways'] if p['active']}
    active = [p for p in definition.get('pathways', []) if p.get('active')]
    if {p['id'] for p in active} != set(established):
        issues.append('Keep the three established active PCP pathways.')
    for path in definition.get('pathways', []):
        if not path.get('active'):
            continue
        used, mapped = set(), set()
        rules = established.get(path['id'])
        signature = lambda p: (p.get('targetCredits'), p.get('requiredOptionalModulesCount'),
            sorted((m['id'], m.get('credits'), bool(m.get('isMandatory'))) for m in available_modules(p['modules'])))
        if definition.get('catalogueMatching') == 'cohort_identity':
            issues.extend(name_issues(config))
        elif not rules or signature(path) != signature(rules):
            issues.append(f"{path['title']}: preserve the established six-credit mandatory and optional module rules.")
        for module in available_modules(path['modules']):
            refs = module.get('catalogueBindings') or []
            label = f"{path['title']} / {module['title']}"
            module_ids = {ref['moduleId'] for ref in refs}
            if used & module_ids:
                issues.append(f'{label}: academic module is mapped more than once within this pathway.')
            used |= module_ids
            if not refs:
                issues.append(f'{label}: academic module and revision not verified.')
            entries = {}
            for ref in refs:
                revision = revisions.get(ref['revisionId'])
                if not revision or revision['moduleId'] != ref['moduleId']:
                    issues.append(f'{label}: revision does not belong to this active PCP academic module.')
                    continue
                for entry in revision['ksbs']:
                    if not isinstance(entry, dict) or entry.get('id') not in ksbs:
                        issues.append(f'{label}: pinned curriculum references an unavailable KSB.')
                        continue
                    mapped.add(entry['id'])
                    entries[entry['id']] = ksbs[entry['id']]
            coverage[f"{path['id']}:{module['id']}"] = sorted(entries)
        missing = sorted(k['code'] for key, k in ksbs.items() if key not in mapped)
        if missing:
            issues.append(f"{path['title']}: required KSB coverage is unverified: {', '.join(missing)}.")
    if not ksbs:
        issues.append('The PCP KSB library is unavailable.')
    standards = {(k['standard'], k['standardVersion']) for k in ksbs.values()}
    if len(standards) != 1 or any(not a or not b for a, b in standards):
        issues.append('PCP requires one verified standard and version for its KSB library.')
    return {'issues': issues, 'coverage': coverage, 'publishable': not issues}


def freeze(config, source=None):
    """Called only by explicit existing wizard publication, not by draft saves."""
    from enrolment_api.skills_radar.catalogue import version, order
    from .rpl_review import digest
    source = source if source is not None else sources()
    check = inspect(config, source)
    if check['issues']:
        raise ConfigurationError('PCP publication blocked. ' + ' '.join(check['issues']))
    records = []
    for k in source['ksbs']:
        records.append({'id': f"{k['standard'].lower()}-v{k['standardVersion'].replace('.', '-')}-{k['code']}", 'catalogueKsbId': k['id'], 'code': k['code'],
                        'kind': {'knowledge': 'Knowledge', 'skill': 'Skill', 'behaviour': 'Behaviour'}.get(k['kind'].lower(), k['kind']),
                        'description': k['description'], 'standard': k['standard'], 'standardVersion': k['standardVersion']})
    records.sort(key=order)
    definition = pcp(config)
    definition['catalogueSnapshot'] = {'programmeId': 'PCP_L6', 'source': 'programme_structure',
        'version': digest({'definitions': version('PCP_L6', records), 'coverage': check['coverage'],
                           'pathways': definition['pathways']}), 'publishedAt': None, 'records': records,
        'coverage': check['coverage'], 'catalogueProgrammeId': source['programmeId']}
    return config


def publication(config, previous):
    definition, old = pcp(config), pcp(previous)
    if definition.get('cohortPathwaysVersion') or old.get('cohortPathwaysVersion'):
        from .cohort_pathways import publish
        publish(config, previous)
        # Preserve the global historical definition. A cohort review must never
        # rebase or replace an old programme-level draft/publication.
        global_part = lambda value: {k: v for k, v in value.items() if k not in ('cohortPathways', 'cohortPathwaysVersion')}
        if global_part(definition) != global_part(old):
            raise ConfigurationError('Review cohort pathways separately from historical programme-level settings.')
        return config
    if definition.get('catalogueMatching') == NAME_MATCHING:
        # Cohort matches are server-owned learner preferences, not global rules.
        definition.pop('cohortCoverage', None)
        for path in definition['pathways']:
            for module in available_modules(path['modules']):
                module.pop('catalogueBindings', None)
    if not definition.get('catalogueBindingsVersion'):
        if old.get('catalogueBindingsVersion'):
            raise ConfigurationError('Published Programme Structure pathway bindings cannot be removed.')
        return config
    # Unrelated publication must not silently refresh a frozen curriculum.
    comparable = lambda value: {k: v for k, v in value.items() if k != 'catalogueSnapshot'}
    if old.get('catalogueSnapshot') and comparable(definition) == comparable(old):
        definition['catalogueSnapshot'] = deepcopy(old['catalogueSnapshot'])
        return config
    return freeze(config)


def scope_proposal(row, data):
    """Filter the proposed read model. Never changes academic equivalence."""
    if row.selected_programme != 'PCP_L6' or not pcp(row.modules_configuration).get('catalogueSnapshot'):
        return data
    from enrolment_api.skills_radar.module_impact import selected_modules
    chosen = selected_modules(row)
    allowed = {(ref['moduleId'], ref['revisionId']) for item in chosen for ref in item.get('catalogueBindings', [])}
    if pcp(row.modules_configuration).get('catalogueMatching') in (NAME_MATCHING, 'cohort_identity'):
        home = {o['moduleId'] for o in data['offerings'] if o['home'] and (o['moduleId'], o['revisionId']) in allowed}
        # Existing proposal equivalence and candidate rules still control any
        # alternative. Matching a pathway name never approves an alternative.
        data['offerings'] = [o for o in data['offerings'] if
            (o['home'] and (o['moduleId'], o['revisionId']) in allowed) or
            (not o['home'] and o.get('requiredModuleId') in home)]
        data['modules'] = [m for m in data['modules'] if m['id'] in home]
        data['alternativeModules'] = [m for m in data['alternativeModules'] if any(o['moduleId'] == m['id'] for o in data['offerings'])]
        return data
    offers = [o for o in data['offerings'] if (o['moduleId'], o['revisionId']) in allowed]
    home = {o['moduleId'] for o in offers if o['home']}
    requirements = {}
    for item in chosen:
        ids = {ref['moduleId'] for ref in item.get('catalogueBindings', [])}
        targets = home & ids
        if len(targets) == 1:
            for identifier in ids:
                requirements[identifier] = next(iter(targets))
    for offering in offers:
        # Binding identifies the proposed requirement, not academic equivalence.
        # Existing equivalence/signature validation stays authoritative.
        offering['requiredModuleId'] = requirements.get(offering['moduleId'])
        offering['relevanceBasis'] = 'published_pathway_binding' if offering['requiredModuleId'] else 'unresolved'
    data['modules'] = [m for m in data['modules'] if m['id'] in home]
    data['offerings'] = offers
    data['alternativeModules'] = [m for m in data['alternativeModules'] if any(o['moduleId'] == m['id'] for o in offers)]
    return data
