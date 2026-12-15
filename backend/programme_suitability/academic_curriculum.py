"""Read-only, cohort-wide Skills Radar coverage from local pinned revisions.

Placement and academic configuration use Suitability's existing readers. Dates,
staff, seats and the group-specific scheduling proposal are deliberately outside
this projection. Equivalent group mappings are compared, never added together.
"""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace
from uuid import UUID

from django.db.models.fields.json import KeyTransform
from django.db.models.functions import Lower

from enrollment_service.lms_catalogue_source import SOURCE_BRANCH_ID, SOURCE_PROJECT_ID
from programme_suitability.catalog_models import CatalogDelivery, CatalogGroup, CatalogKsb, CatalogSourceLink
from programme_suitability.configuration import ConfigurationError
from programme_suitability.enrolment_catalogue import academic_configuration, enabled as catalogue_enabled
from programme_suitability.models import Assessment
from programme_suitability.your_modules import learner_data

from enrolment_api.skills_radar.module_impact import selected_modules


def unavailable(reason, programme=None, message=None, **scope):
    message = message or {
        'catalogue_curriculum_inconsistent': 'Module KSB coverage or screening metadata differs between groups in your cohort. The enrolment team must review Programme Structure.',
        'module_selection_unavailable': 'Your saved academic module selection could not be verified. Please contact the enrolment team.',
        'module_binding_unavailable': 'A saved module cannot be linked to a verified pinned curriculum revision. Please contact the enrolment team.',
    }.get(reason, 'Curriculum mapping could not be verified. Please contact the enrolment team.')
    return dict(status='unavailable', reason=reason, message=message, coverageScope='cohort',
                programmeId=programme, modules=[], **scope)


def _identity(delivery):
    module = delivery.module
    if module.source_system == 'lms':
        return ('lms', module.lms_source_type or 'module_template', module.lms_source_id or module.external_id)
    return ('local', str(module.pk))


def _weight_identity(weight):
    """Formatting differences do not make equal numeric metadata conflict."""
    if not isinstance(weight, dict):
        return None
    result = []
    for key, value in sorted(weight.items()):
        if key.endswith('_weight'):
            try:
                numeric = Decimal(str(value))
                value = str(numeric.normalize()) if numeric.is_finite() else str(value)
            except (InvalidOperation, ValueError):
                value = str(value)
        # Counts remain typed: an invalid bool/string is not a verified integer.
        result.append((key, type(value).__name__, str(value)))
    return tuple(result)


def _signature(delivery):
    entries = delivery.module_revision.ksbs
    if not isinstance(entries, list):
        raise ValueError('revision_ksb_invalid')
    identities = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError('revision_ksb_invalid')
        identifier = str(UUID(str(entry.get('id'))))
        identities.append((identifier, _weight_identity(entry.get('mapping_weight'))))
    if len({item[0] for item in identities}) != len(identities):
        raise ValueError('revision_ksb_ambiguous')
    return tuple(sorted(identities, key=lambda item: item[0]))


def _selection(row, placement):
    version, config = academic_configuration(row)
    from programme_suitability.cohort_pathways import learner_configuration
    if row.selected_programme == 'PCP_L6':
        config = learner_configuration(config, row, placement=placement)
    from programme_suitability.modules_service import saved_choices, selection_complete
    choice = saved_choices(row.learner_kind, row.learner_id, assessment=row) if row.selected_programme == 'PCP_L6' else None
    pin = SimpleNamespace(selected_programme=row.selected_programme, modules_configuration=config,
                          modules_configuration_version=version, modules_selection=choice)
    if row.selected_programme == 'PCP_L6' and not selection_complete(pin, choice):
        raise ValueError('module_selection_unavailable')
    return version, config, selected_modules(pin)


def _selected_keys(items, deliveries, programme):
    """Explicit pins/verified IDs only; legacy all-module routes use the cohort.

    For non-PCP catalogue routes Suitability displays the cohort's actual module
    set. Old wizard slugs need not be guessed from titles to recover that set.
    PCP subsets always need a saved, verified module/revision relationship.
    """
    by_key = {_identity(d) for d in deliveries}
    matches = []
    explicit = False
    for item in items:
        refs = {(str(r.get('moduleId')), str(r.get('revisionId'))) for r in item.get('catalogueBindings', [])}
        found = [d for d in deliveries if (str(d.module_id), str(d.module_revision_id)) in refs] if refs else [
            d for d in deliveries if item['id'] in (str(d.module_id), d.module.external_id)]
        explicit = explicit or bool(refs)
        matches.append((item, found))
    if not explicit and programme != 'PCP_L6' and catalogue_enabled():
        # These programmes have no learner-selectable subset. Suitability's
        # actual cohort modules win over a mixture of old slugs and valid IDs.
        # An explicit published revision binding remains a pin, never replaced.
        preferred = {(str(d.module_id), str(d.module_revision_id)) for _item, found in matches for d in found}
        return {key: key for key in by_key}, preferred
    aliases, preferred = {}, set()
    for item, found in matches:
        if not found:
            raise ValueError('module_binding_unavailable')
        logical = ('selection', item['id'])
        for delivery in found:
            key = _identity(delivery)
            if key in aliases and aliases[key] != logical:
                raise ValueError('module_binding_ambiguous')
            aliases[key] = logical
            preferred.add((str(delivery.module_id), str(delivery.module_revision_id)))
    return aliases, preferred


def learner_curriculum(kind, learner_id, *, assessment=None, placement=None):
    if assessment is not None and (assessment.learner_kind != kind or assessment.learner_id != learner_id):
        raise ValueError('Assessment does not belong to the requested learner.')
    row = assessment if assessment is not None else Assessment.objects.filter(
        learner_id=learner_id, learner_kind=kind).annotate(
            programme_definitions=KeyTransform('programmes', 'configuration')).only(
                'learner_id', 'learner_kind', 'selected_programme', 'selection_confirmed_at',
                'modules_configuration', 'modules_configuration_version', 'modules_selection').first()
    programme = row.selected_programme if row else None
    if not row or not row.selection_confirmed_at:
        return unavailable('programme_not_confirmed', programme)
    placement = placement if placement is not None else learner_data(
        kind, learner_id, require_layout=False, scope_pathway=False, assessment=row, placement_only=True)
    if placement['status'] != 'ready':
        return unavailable('catalogue_placement_unavailable', programme, placement['message'])
    scope = dict(cohortId=placement['homeCohort']['id'], cohortName=placement['homeCohort']['name'],
                 catalogueProgrammeId=placement['programmeId'])
    try:
        version, config, items = _selection(row, placement)
    except (ConfigurationError, ValueError) as exc:
        return unavailable('module_selection_unavailable', programme,
                           str(exc) if isinstance(exc, ConfigurationError) else None, **scope)
    groups = list(CatalogGroup.objects.filter(
        cohort_id=scope['cohortId'], archived_at__isnull=True).annotate(
            coverage_status=Lower('source_status')).exclude(
                coverage_status__in=('cancelled', 'deleted', 'archived')).values_list('id', flat=True))
    if not groups:
        return unavailable('catalogue_curriculum_unavailable', programme, **scope)
    deliveries = list(CatalogDelivery.objects.filter(
        group_id__in=groups, archived_at__isnull=True, module__archived_at__isnull=True,
        module__programme_id=scope['catalogueProgrammeId']).select_related('module', 'module_revision').only(
            'group_id', 'module_id', 'module_revision_id', 'start_date', 'module__external_id',
            'module__source_system', 'module__lms_source_type', 'module__lms_source_id',
            'module_revision__module_id', 'module_revision__number', 'module_revision__name', 'module_revision__ksbs',
            'module_revision__weeks', 'module_revision__lectures'))
    if not deliveries:
        return unavailable('catalogue_curriculum_unavailable', programme, **scope)
    imported = [d.module_id for d in deliveries if d.module.source_system == 'lms']
    links = {r['local_record_id']: r['source_entity_id'] for r in CatalogSourceLink.objects.filter(
        local_record_id__in=imported, local_entity_type='module_template', source_entity_type='module_template',
        source_system='lms', source_project_id=SOURCE_PROJECT_ID, source_branch_id=SOURCE_BRANCH_ID
    ).values('local_record_id', 'source_entity_id')}
    try:
        aliases, preferred = _selected_keys(items, deliveries, programme)
    except ValueError as exc:
        return unavailable(str(exc), programme, **scope)
    by_group = {group: {} for group in groups}
    equivalents = defaultdict(list)
    signatures = {}
    for delivery in deliveries:
        key = aliases.get(_identity(delivery))
        if key is None:
            continue
        if delivery.module_revision.module_id != delivery.module_id:
            return unavailable('catalogue_curriculum_inconsistent', programme, **scope)
        if delivery.module.source_system == 'lms' and links.get(delivery.module_id) != delivery.module.external_id:
            return unavailable('module_provenance_unavailable', programme, **scope)
        try:
            signature = _signature(delivery)
        except (ValueError, TypeError, AttributeError):
            return unavailable('revision_ksb_invalid', programme, **scope)
        if key in signatures and signatures[key] != signature:
            return unavailable('catalogue_curriculum_inconsistent', programme, **scope)
        if key in by_group[delivery.group_id]:
            return unavailable('catalogue_curriculum_inconsistent', programme, **scope)
        signatures[key] = signature
        by_group[delivery.group_id][key] = signature
        equivalents[key].append(delivery)
    if not equivalents or any(set(mapping) != set(equivalents) for mapping in by_group.values()):
        return unavailable('catalogue_curriculum_inconsistent', programme, **scope)
    ksb_ids = {identifier for signature in signatures.values() for identifier, _weight in signature}
    definitions = {str(k.pk): k for k in CatalogKsb.objects.filter(
        id__in=ksb_ids, programme_id=scope['catalogueProgrammeId'], archived_at__isnull=True
    ).only('id', 'code', 'description', 'kind', 'standard', 'standard_version')}
    if set(definitions) != ksb_ids:
        return unavailable('revision_ksb_unavailable', programme, **scope)
    standards = {(k.standard, k.standard_version) for k in definitions.values()}
    if len(standards) > 1 or any(not standard or not revision for standard, revision in standards):
        return unavailable('standard_version_conflict', programme, **scope)
    modules = []
    for key, matches in sorted(equivalents.items(), key=lambda item: (min(d.start_date for d in item[1]), item[0])):
        delivery = min(matches, key=lambda d: ((str(d.module_id), str(d.module_revision_id)) not in preferred,
                                              str(d.module_id), str(d.module_revision_id)))
        entries = delivery.module_revision.ksbs
        if len({definitions[str(UUID(e['id']))].code for e in entries}) != len(entries):
            return unavailable('revision_ksb_ambiguous', programme, **scope)
        module_id = key[1] if key[0] == 'selection' else str(delivery.module_id)
        modules.append(dict(id=module_id, name=delivery.module_revision.name, status='ready',
            catalogueModuleId=str(delivery.module_id), revisionId=str(delivery.module_revision_id),
            catalogueModuleIds=sorted({str(d.module_id) for d in matches}),
            revisionIds=sorted({str(d.module_revision_id) for d in matches}),
            revisionNumber=delivery.module_revision.number, weeks=delivery.module_revision.weeks,
            sessions=delivery.module_revision.lectures,
            ksbs=[dict(id=str(UUID(e['id'])), code=definitions[str(UUID(e['id']))].code,
                       description=e.get('description') or definitions[str(UUID(e['id']))].description,
                       kind=definitions[str(UUID(e['id']))].kind, standard=definitions[str(UUID(e['id']))].standard,
                       standardVersion=definitions[str(UUID(e['id']))].standard_version,
                       **({'weight': e['mapping_weight']} if 'mapping_weight' in e else {})) for e in entries]))
    return dict(status='ready', coverageScope='cohort', programmeId=programme, **scope,
                catalogueProgrammeName=placement['programmeName'], configurationVersion=version,
                modules=modules, _configuration=config)
