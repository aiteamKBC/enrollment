"""Cohort pathway drafts/publications and learner read models, never assignments.

Use the existing private JSON draft store and immutable wizard publications. A
cohort record is explicitly reviewed into a publication; legacy learner pins
continue to use their original configuration.
"""
from copy import deepcopy
from uuid import UUID

from .configuration import ConfigurationError
from .modules_rules import available_modules
from .pathway_catalogue import pcp, bindings, name_issues
from .rpl_review import digest

MATCHING = 'cohort_identity'


def identity(value):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ConfigurationError('A valid programme and cohort identity is required.')


def records(config):
    return pcp(config).get('cohortPathways', [])


def content(record):
    return {k: deepcopy(v) for k, v in record.items() if k not in ('catalogueSnapshot', 'baseFingerprint')}


def fingerprint(record):
    return digest(content(record)) if record else None


def configuration(record):
    from .modules_configuration import defaults
    config = defaults()
    definition = pcp(config)
    definition.update(pathways=deepcopy(record['pathways']), catalogueBindingsVersion=1,
                      catalogueMatching=MATCHING, catalogueCohortId=record['cohortId'])
    return config


def normalize(raw):
    """Structural validation without reading live curriculum for existing pins."""
    from .modules_configuration import validate
    if not isinstance(raw, list) or len(raw) > 500:
        raise ConfigurationError('Cohort pathways must be a list of independently scoped configurations.')
    result, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise ConfigurationError('Invalid cohort pathway configuration.')
        programme_id, cohort_id = identity(item.get('programmeId')), identity(item.get('cohortId'))
        if cohort_id in seen:
            raise ConfigurationError('Duplicate cohort pathway configuration.')
        seen.add(cohort_id)
        record = {'programmeId': programme_id, 'cohortId': cohort_id,
                  'cohortName': str(item.get('cohortName', ''))[:500], 'pathways': item.get('pathways', [])}
        record['pathways'] = pcp(validate(configuration(record)))['pathways']
        if 'baseFingerprint' in item:
            record['baseFingerprint'] = item['baseFingerprint']
        if isinstance(item.get('catalogueSnapshot'), dict):
            record['catalogueSnapshot'] = deepcopy(item['catalogueSnapshot'])
        result.append(record)
    return result


def source(programme_id, cohort_id):
    from .catalog_models import CatalogCohort
    from .pathway_catalogue import sources
    programme_id, cohort_id = identity(programme_id), identity(cohort_id)
    cohort = CatalogCohort.objects.filter(pk=cohort_id, programme_id=programme_id,
        archived_at__isnull=True, programme__archived_at__isnull=True,
        programme__external_id='PROG-PCP-L6', programme__source_system='lms').first()
    if not cohort:
        raise ConfigurationError('Select an active PCP cohort belonging to this programme.')
    result = sources(programme_id, cohort_id=cohort_id)
    result.update(cohortId=cohort_id, cohortName=cohort.name)
    return result


def options(source):
    """One choice per academic ID, retaining every scoped revision/delivery."""
    choices = {}
    for revision in source['revisions']:
        item = choices.setdefault(revision['moduleId'], {'moduleId': revision['moduleId'],
            'name': revision['moduleName'], 'bindings': [], 'deliveries': []})
        item['bindings'].append({'moduleId': revision['moduleId'], 'revisionId': revision['id']})
        item['deliveries'].extend(revision['deliveries'])
    return list(choices.values())


def seed(published, source):
    """Reuse known definition IDs/labels/order; never infer custom academic IDs.

    The standard rules are deliberately restored in NEW cohort drafts only.
    The global draft, publication and learner pins remain untouched.
    """
    from .modules_configuration import defaults
    paths = deepcopy(pcp(defaults())['pathways'])
    old_paths = {p['id']: p for p in pcp(published).get('pathways', [])}
    for path in paths:
        old = old_paths.get(path['id'], {})
        for key in ('title', 'description', 'recognition', 'order'):
            if key in old:
                path[key] = old[key]
        leaves = {m['id']: m for m in available_modules(old.get('modules', []))}
        for module in available_modules(path['modules']):
            # Only stable definition IDs transfer presentation. No name matching.
            if module['id'] in leaves:
                for key in ('title', 'description', 'order'):
                    module[key] = leaves[module['id']][key]
            module['catalogueBindings'] = []
        path['subtitle'] = 'Select 6 credits'
    return {'programmeId': source['programmeId'], 'cohortId': source['cohortId'],
            'cohortName': source['cohortName'], 'pathways': paths}


def review(record, source, reject_foreign=False):
    from .pathway_catalogue import inspect
    config = configuration(record)
    issues = name_issues(config)
    revisions = {r['id']: r for r in source['revisions']}
    academic = {o['moduleId']: o for o in options(source)}
    for path in record['pathways']:
        used = set()
        for module in available_modules(path['modules']):
            refs = bindings(module.get('catalogueBindings', []))
            ids = {r['moduleId'] for r in refs}
            if len(ids) > 1:
                issues.append(f"{path['title']} / {module['title']}: choose one academic module identity.")
            if used & ids:
                issues.append(f"{path['title']}: an academic module is mapped more than once.")
            used |= ids
            for ref in refs:
                revision = revisions.get(ref['revisionId'])
                if not revision or revision['moduleId'] != ref['moduleId']:
                    issue = f"{module['title']}: the mapping is outside this cohort or its active scheduled curriculum."
                    if reject_foreign:
                        raise ConfigurationError(issue)
                    issues.append(issue)
            if len(ids) == 1 and next(iter(ids)) in academic:
                expected = academic[next(iter(ids))]['bindings']
                if sorted(refs, key=str) != sorted(expected, key=str):
                    issues.append(f"{module['title']}: include this academic module's curriculum revisions across all applicable groups.")
    checked = inspect(config, source)
    checked['issues'] = list(dict.fromkeys(issues + checked['issues']))
    checked['publishable'] = not checked['issues']
    return checked


def freeze(record):
    from .pathway_catalogue import freeze as freeze_configuration
    current = source(record['programmeId'], record['cohortId'])
    check = review(record, current)
    if check['issues']:
        raise ConfigurationError(f"{current['cohortName']}: publication blocked. " + ' '.join(check['issues']))
    result = content(record)
    result['cohortName'] = current['cohortName']
    snapshot = pcp(freeze_configuration(configuration(result), source=current))['catalogueSnapshot']
    snapshot.update(cohortId=current['cohortId'], deliveries=[d for r in current['revisions'] for d in r['deliveries']])
    result['catalogueSnapshot'] = snapshot
    return result


def publish(config, previous):
    definition, old = pcp(config), pcp(previous)
    before = {r['cohortId']: r for r in old.get('cohortPathways', [])}
    after = {r['cohortId']: r for r in definition.get('cohortPathways', [])}
    if set(before) - set(after):
        raise ConfigurationError('Published cohort pathways cannot be removed. Keep their historical configurations.')
    frozen = []
    for cohort_id, record in after.items():
        prior = before.get(cohort_id)
        if prior and content(prior) == content(record):
            frozen.append(deepcopy(prior))
            continue
        if 'baseFingerprint' not in record or record['baseFingerprint'] != fingerprint(prior):
            raise ConfigurationError('A cohort pathway publication changed. Reload that cohort and review its current settings before publishing.')
        frozen.append(freeze(record))
    definition['cohortPathwaysVersion'] = 1
    definition['cohortPathways'] = frozen
    return config


def draft_key(actor, cohort_id):
    return f'{actor}:cohort-pathways:{identity(cohort_id)}'


def draft_list(actor, published):
    from .models import ModuleConfigurationDraft
    existing = {r['cohortId']: r for r in records(published)}
    result = []
    for draft in ModuleConfigurationDraft.objects.filter(actor_key__startswith=f'{actor}:cohort-pathways:').order_by('actor_key'):
        record = draft.configuration['cohort']
        prior = existing.get(record['cohortId'])
        stale = draft.configuration['baseFingerprint'] != fingerprint(prior)
        same = bool(prior and content(prior) == content(record))
        result.append({'record': {**record, 'baseFingerprint': draft.configuration['baseFingerprint']},
            'baseVersion': draft.base_version, 'updatedAt': draft.updated_at.isoformat(),
            'conflict': stale and not same, 'alreadyPublished': same})
    return result


def learner_configuration(config, row, *, placement=None):
    """Project the exact cohort publication, or preserve an existing learner pin."""
    definition = pcp(config)
    if not definition.get('cohortPathwaysVersion'):
        return config
    # Pinned projected configurations no longer contain a registry.
    from .your_modules import learner_data
    data = placement if placement is not None else learner_data(
        row.learner_kind, row.learner_id, require_layout=False, scope_pathway=False)
    if data['status'] != 'ready':
        raise ConfigurationError(data.get('message') or 'Your home cohort is pending. Admissions must confirm it before pathway selection.')
    record = next((r for r in records(config) if r['cohortId'] == data['homeCohort']['id']
                   and r['programmeId'] == data['programmeId']), None)
    if not record or not record.get('catalogueSnapshot'):
        raise ConfigurationError(f"Pathways for {data['homeCohort']['name']} are awaiting configuration and publication. No other cohort's mappings will be used.")
    result = deepcopy(config)
    target = pcp(result)
    for key in ('cohortPathwaysVersion', 'cohortPathways', 'pathwaySelectionMode', 'cohortCoverage'):
        target.pop(key, None)
    target.update(pathways=deepcopy(record['pathways']), catalogueBindingsVersion=1,
        catalogueMatching=MATCHING, catalogueCohortId=record['cohortId'], catalogueCohortName=record['cohortName'],
        catalogueSnapshot=deepcopy(record['catalogueSnapshot']))
    return result


def resolve_selection(config, row, choice):
    if pcp(config).get('catalogueMatching') != MATCHING:
        return config
    from .your_modules import learner_data
    from .catalog_models import CatalogModuleRevision
    data = learner_data(row.learner_kind, row.learner_id, require_layout=False, scope_pathway=False)
    if data['status'] != 'ready' or data['homeCohort']['id'] != pcp(config)['catalogueCohortId']:
        raise ConfigurationError('The saved pathway cohort differs from your current home cohort. Admissions must review it.')
    result = deepcopy(config)
    target = pcp(result)
    target['cohortCoverage'] = {}
    path = next(p for p in target['pathways'] if p['id'] == choice['pathway'])
    selected = set(choice['modulesByPathway'][path['id']])
    known = {r['catalogueKsbId'] for r in target['catalogueSnapshot']['records']}
    for module in available_modules(path['modules']):
        if module['id'] not in selected:
            continue
        refs = {(r['moduleId'], r['revisionId']) for r in module.get('catalogueBindings', [])}
        matches = [o for o in data['offerings'] if o['home'] and (o['moduleId'], o['revisionId']) in refs]
        if len(matches) != 1:
            raise ConfigurationError(f"{module['title']}: a unique published module delivery is unavailable in your home curriculum group. Admissions must review the mapping.")
        offer = matches[0]
        revision = CatalogModuleRevision.objects.get(pk=offer['revisionId'], module_id=offer['moduleId'])
        if any(not isinstance(k, dict) or k.get('id') not in known for k in revision.ksbs):
            raise ConfigurationError('A mapped curriculum references KSBs outside the published programme standard.')
        target['cohortCoverage'][f"{path['id']}:{module['id']}"] = sorted({k['id'] for k in revision.ksbs})
        # Pin the initial home curriculum; existing academic scheduling controls
        # the eligibility of alternative deliveries independently.
        module['catalogueBindings'] = [{'moduleId': offer['moduleId'], 'revisionId': offer['revisionId']}]
    return result
