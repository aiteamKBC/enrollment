"""Read-only, source-labelled prefill for a preliminary contract draft."""
from copy import deepcopy
from datetime import date
import re
from django.utils import timezone
from django.db import connections, router

from learner_api.models import Employer, EnrolmentUser, Organisation
from learner_api.organisation_contacts import primary_contacts
from enrolment_api.eligibility_link import verified_application
from programme_suitability.models import Assessment
from programme_suitability.programme_identity import find_structure_programme
from programme_suitability.programme_structure import learner_published_layout, resolve_published
from enrolment_api.document_templates.registry import PROGRAMMES

from .catalogue import BY_PATH
from .domain import ContractConflict
from .models import ManagerAssignment

DB = 'enrolment'


def _present(value):
    return value is not None and value != '' and value != [] and value != {}


def _value(record, key):
    return record.get(key) if isinstance(record, dict) else getattr(record, key, None)


def _id(record):
    return str(_value(record, 'id') or _value(record, 'pk') or '')


def _programme_ref(value):
    """Translate only the project's explicit code/title catalogue, never guess."""
    name = str(value or '').strip()
    if name in PROGRAMMES:
        return name
    matches = [code for code, title in PROGRAMMES.items() if title.casefold() == name.casefold()]
    return matches[0] if len(matches) == 1 else None


def _catalogue_programme(code, definition):
    """Resolve the published programme's catalogue identity without guessed pricing."""
    from programme_suitability.catalog_models import CatalogProgramme
    alias = router.db_for_read(CatalogProgramme) or DB
    if not definition or definition.get('id') != code or CatalogProgramme._meta.db_table not in connections[alias].introspection.table_names():
        return None
    records = CatalogProgramme.objects.using(alias).filter(
        archived_at__isnull=True, status__in=('draft', 'active'))
    identity = str(definition.get('catalogueId') or '').strip()
    if identity:
        from uuid import UUID
        try:
            record = records.filter(pk=UUID(identity)).first()
        except ValueError:
            record = records.filter(code__iexact=identity).first()
        return record if _catalogue_identity_matches(definition, record) else None
    expected_code = 'PROG-' + code.replace('_', '-')
    matches = list(records.filter(code__in=(code, expected_code))[:2])
    return matches[0] if len(matches) == 1 and _catalogue_identity_matches(definition, matches[0]) else None


def _catalogue_identity_matches(definition, record):
    """An explicit catalogue link must still describe the same programme."""
    def normalized(value):
        return ' '.join(re.findall(r'\w+', str(value or '').casefold()))
    return bool(record and normalized(definition.get('title'))
                and normalized(definition.get('title')) == normalized(record.name))


def _catalogue_cohort(programme, structure_row):
    from programme_suitability.catalog_models import CatalogCohort
    alias = router.db_for_read(CatalogCohort) or DB
    if not programme or CatalogCohort._meta.db_table not in connections[alias].introspection.table_names():
        return None
    if structure_row.get('startDate') and not _iso_date(structure_row['startDate']):
        return None
    matches = CatalogCohort.objects.using(alias).filter(programme_id=programme.pk,
        archived_at__isnull=True,
        name__iexact=str(structure_row.get('name') or '').strip())
    if structure_row.get('startDate'):
        matches = matches.filter(start_date=_iso_date(structure_row['startDate']))
    rows = list(matches[:2])
    return rows[0] if len(rows) == 1 else None


def _cohort_duration_months(cohort):
    """Only a month-based EPA yields an exact total in calendar months."""
    return (cohort.apprenticeship_duration_months
            if cohort and getattr(cohort, 'epa_unit', 'months') == 'months' else None)


def _funding_from_levy(value):
    value = str(value or '').strip().casefold()
    if value in {'yes', 'true', 'levy', 'levy paying', 'levy payer'}:
        return 'levy'
    if value in {'no', 'false', 'non levy', 'non-levy', 'non levy paying', 'non-levy paying'}:
        return 'non_levy'
    return None


def _iso_date(value):
    try:
        return date.fromisoformat(str(value)).isoformat() if value else None
    except (TypeError, ValueError):
        return None


def build_prefill(*, learner, organisation, eligibility=None, contact=None, manager=None,
                  manager_source=None, assessment=None, published=None,
                  published_version=None, catalogue_lookup=None, catalogue_cohort_lookup=None,
                  module_data=None, module_descriptions=None, at=None):
    """All arguments are read-only records; the caller verifies their relationships."""
    if not learner or not organisation or str(_value(learner, 'organisation_id')) != _id(organisation):
        raise ContractConflict('Learner and organisation must be linked.')
    at = (at or timezone.now()).isoformat()
    answers, fields, conflicts = {}, {}, []
    learner_id, org_id = _id(learner), _id(organisation)
    eligibility = eligibility or {}
    application_id = _id(eligibility)
    employer_name = str(_value(eligibility, 'employer_name') or '').strip()
    org_name = str(_value(organisation, 'name') or '').strip()
    eligibility_org_matches = not employer_name or employer_name.casefold() == org_name.casefold()
    if employer_name and org_name and not eligibility_org_matches:
        conflicts.append({'field': 'organisation.name', 'current': org_name,
                          'eligibility': employer_name, 'action': 'review_company_identity'})

    def put(path, candidates):
        field = BY_PATH[path]
        candidates = [(value, entity, source_field, record_id) for value, entity, source_field, record_id in candidates if _present(value)]
        if not candidates:
            return
        value, entity, source_field, record_id = candidates[0]
        if isinstance(value, str):
            value = value.strip()
        answers.setdefault(field.section, {})[field.key] = deepcopy(value)
        fields[path] = {'field_key': path, 'value': deepcopy(value), 'source_entity': entity,
                        'source_field': source_field, 'source_record_id': str(record_id),
                        'prefilled_at': at, 'requirement': field.mode,
                        'confirmation_status': 'not_applicable',
                        'correction_required': False}
        if len(candidates) > 1 and any(str(other[0]).strip().casefold() != str(value).strip().casefold()
                                       for other in candidates[1:]):
            conflicts.append({'field': path, 'chosen_source': f'{entity}.{source_field}',
                              'other_sources': [f'{c[1]}.{c[2]}' for c in candidates[1:] if str(c[0]).strip().casefold() != str(value).strip().casefold()],
                              'action': 'confirm_or_request_correction'})

    def c(value, entity, field, record_id):
        return (value, entity, field, record_id)

    def eligible(key):
        return [c(_value(eligibility, key), 'eligibility_application', key, application_id)] if application_id and eligibility_org_matches else []

    def org(key):
        return [c(_value(organisation, key), 'organisation', key, org_id)]

    put('organisation.name', org('name'))
    for path, org_field, eligibility_field in (
        ('address_1', 'address_1', 'employer_address_line1'), ('address_2', 'address_2', 'employer_address_line2'),
        ('city', 'city_town', 'employer_town_city'), ('county', 'county', 'employer_county'),
        ('postcode', 'post_code', 'employer_postcode')):
        put(f'organisation.{path}', org(org_field))
    for path, org_field in (('size', 'approx_no_of_employees'), ('levy_status', 'levy_status')):
        put(f'organisation.{path}', org(org_field))
    # Levy status is master data; the representative must choose the actual
    # funding arrangement independently, including a possible levy transfer.
    def contact_source(key):
        return [c(_value(contact, key), 'organisation_contact', key, _id(contact))] if contact else []

    org_rep_name = str(_value(contact, 'contact_name') or '').strip()
    org_rep_email = str(_value(contact, 'contact_email') or '').strip()
    eligible_rep_name = str(_value(eligibility, 'representative_name') or '').strip()
    eligible_rep_email = str(_value(eligibility, 'representative_email') or '').strip()
    name_matches = bool(eligible_rep_name and org_rep_name.casefold() == eligible_rep_name.casefold())
    email_matches = bool(eligible_rep_email and org_rep_email.casefold() == eligible_rep_email.casefold())
    allow_name_fallback = bool(not org_rep_name and (not org_rep_email or email_matches))
    allow_email_fallback = bool(not org_rep_email and (not org_rep_name or name_matches))
    if eligibility_org_matches and ((not org_rep_name and not allow_name_fallback) or
                                    (not org_rep_email and not allow_email_fallback)):
        conflicts.append({'field': 'representative.identity', 'action': 'review_contact_identity'})
    put('representative.name', contact_source('contact_name'))
    put('representative.email', contact_source('contact_email'))
    put('representative.phone', contact_source('contact_phone'))
    put('representative.position', contact_source('contact_role'))

    first, surname = _value(eligibility, 'first_name'), _value(eligibility, 'surname')
    eligibility_name = ' '.join(str(p).strip() for p in (first, surname) if _present(p))
    for path, learner_field, eligibility_field, alternate in (
        ('name', 'username', 'first_name+surname', eligibility_name),
        ('email', 'email', 'work_email', _value(eligibility, 'work_email')),
        ('phone', 'phone_number', 'phone_number', _value(eligibility, 'phone_number'))):
        put(f'learner.{path}', [c(_value(learner, learner_field), 'learner', learner_field, learner_id)])

    confirmed = bool(assessment and _value(assessment, 'selection_confirmed_at') and _value(assessment, 'selected_programme'))
    programme_candidates = []
    if confirmed:
        programme_candidates.append(c(_programme_ref(_value(assessment, 'selected_programme')), 'programme_assessment', 'selected_programme', _id(assessment)))
    programme_candidates += [c(_programme_ref(_value(learner, 'target_programme')), 'learner', 'target_programme', learner_id),
                             c(_programme_ref(_value(learner, 'programme')), 'learner', 'programme', learner_id)]
    put('programme.programme_ref', programme_candidates)
    programme_ref = answers.get('programme', {}).get('programme_ref')
    catalogued = None
    if published and programme_ref:
        snapshot = resolve_published(published, compare_legacy=False)['snapshot']
        definition = find_structure_programme(snapshot, programme_ref)
        if definition:
            catalogued = catalogue_lookup(programme_ref, definition) if catalogue_lookup else None
            if definition.get('catalogueId') and catalogue_lookup and catalogued is None:
                conflicts.append({'field': 'programme.title', 'action': 'staff_review_programme_source_mismatch'})
            put('programme.title', [c(definition.get('title'), 'published_structure', 'programme.title', definition.get('id'))])
            if catalogued:
                put('programme.level', [c(getattr(catalogued, 'level', None), 'programme_catalogue', 'level', catalogued.pk)])
            cohort_name = str(_value(learner, 'cohort') or '').strip()
            assignment = _value(assessment, 'review') or {}
            assignment = assignment.get('programmeAssignment') or {} if isinstance(assignment, dict) else {}
            assigned_id = (assignment.get('cohortId') if assignment.get('status') == 'APPLIED'
                           and assignment.get('programmeId') in {programme_ref, definition.get('id'), definition.get('curriculumProgrammeId')}
                           and cohort_name == assignment.get('cohortName') else None)
            matches = [row for row in definition.get('cohorts', []) if
                       row.get('id') == assigned_id] if assigned_id else [
                row for row in definition.get('cohorts', []) if cohort_name and
                str(row.get('name') or '').strip().casefold() == cohort_name.casefold()]
            if len(matches) == 1:
                row = matches[0]
                catalog_cohort = catalogue_cohort_lookup(catalogued, row) if catalogue_cohort_lookup else None
                if catalogued and catalogue_cohort_lookup and catalog_cohort is None:
                    conflicts.append({'field': 'programme.planned_start_date', 'action': 'staff_review_programme_source_mismatch'})
                if any(row.get(key) and not _iso_date(row[key]) for key in ('startDate', 'endDate')):
                    catalog_cohort = None
                    conflicts.append({'field': 'programme.planned_start_date', 'action': 'staff_review_invalid_cohort_date'})
                structure_start = _iso_date(row.get('startDate'))
                structure_end = _iso_date(row.get('endDate'))
                if catalog_cohort and (
                    (structure_start and structure_start != catalog_cohort.start_date.isoformat()) or
                    (structure_end and structure_end != catalog_cohort.apprenticeship_end_date.isoformat()) or
                    (row.get('durationMonths') and _cohort_duration_months(catalog_cohort) and
                     str(row['durationMonths']) != str(_cohort_duration_months(catalog_cohort)))
                ):
                    conflicts.append({'field': 'programme.planned_start_date', 'action': 'staff_review_programme_source_mismatch'})
                start = structure_start or (catalog_cohort.start_date.isoformat() if catalog_cohort else None)
                end = structure_end or (catalog_cohort.apprenticeship_end_date.isoformat() if catalog_cohort else None)
                put('programme.planned_start_date', [c(start,
                    'published_structure' if structure_start else 'programme_catalogue',
                    'programme.cohorts.startDate' if structure_start else 'cohort.start_date',
                    row.get('id') if structure_start else catalog_cohort.pk if catalog_cohort else '')])
                put('programme.planned_end_date', [c(end,
                    'published_structure' if structure_end else 'programme_catalogue',
                    'programme.cohorts.endDate' if structure_end else 'cohort.apprenticeship_end_date',
                    row.get('id') if structure_end else catalog_cohort.pk if catalog_cohort else '')])
                structure_duration = (definition.get('durationMonths')
                    if definition.get('durationUnit') in (None, 'months') else None)
                if row.get('durationMonths'):
                    duration_source = c(row['durationMonths'], 'published_structure',
                                        'programme.cohorts.durationMonths', row.get('id'))
                elif structure_duration:
                    duration_source = c(structure_duration, 'published_structure',
                                        'programme.durationMonths', definition.get('id'))
                elif _cohort_duration_months(catalog_cohort):
                    duration_source = c(_cohort_duration_months(catalog_cohort),
                                        'programme_catalogue', 'cohort.apprenticeship_duration_months', catalog_cohort.pk)
                elif module_data is not None:
                    duration_source = c(catalogued.duration_months if catalogued else None,
                                        'programme_catalogue', 'duration_months', catalogued.pk if catalogued else '')
                put('programme.duration_months', [duration_source])
                schedule = {key: row[key] for key in (
                    'id', 'name', 'startDate', 'endDate', 'duration', 'durationMonths',
                    'deliveryModel', 'deliveryNotes') if _present(row.get(key))}
                modules = [
                    {'title': module['title'], **({'sessions': module['sessions']}
                     if _present(module.get('sessions')) else {})}
                    for module in row.get('modules', [])
                    if isinstance(module, dict) and _present(module.get('title'))
                    and module.get('active', True)
                ]
                if modules:
                    schedule['modules'] = modules
                if module_data and module_data.get('status') == 'ready' and catalogued and (
                        str(module_data.get('programmeId')) == str(catalogued.pk)
                        and str((module_data.get('homeCohort') or {}).get('id')) == str(catalog_cohort.pk if catalog_cohort else '')):
                    context = module_data.get('proposalContext') or {}
                    excluded = set(context.get('excludedModuleIds') or [])
                    candidates = {item['id']: item for item in module_data.get('modules', [])
                                  if isinstance(item, dict) and item.get('id') and item.get('name')
                                  and item['id'] not in excluded}
                    if module_data.get('requiresModuleSelection'):
                        proposal = module_data.get('submittedProposal') or {}
                        selections = proposal.get('selections') if isinstance(proposal, dict) else None
                        ordered_ids = [*context.get('fixedModuleIds', []),
                                       *(item.get('moduleId') for item in selections or []
                                         if isinstance(item, dict))]
                        valid_selection = (proposal.get('complete') is True
                            and proposal.get('contextKey') == context.get('contextKey')
                            and context.get('selectionKnown') is True
                            and set(ordered_ids) == set(candidates)
                            and len(ordered_ids) == len(candidates))
                        resolved = [candidates[key] for key in ordered_ids] if valid_selection else []
                    else:
                        resolved = [item for item in module_data.get('modules', [])
                                    if isinstance(item, dict) and item.get('id') in candidates]
                    if resolved:
                        schedule['modules'] = [{'id': item['id'], 'title': item['name'],
                                                **({'weeks': item['weeks']} if type(item.get('weeks')) is int else {}),
                                                **({'description': module_descriptions[item['id']]}
                                                   if module_descriptions and module_descriptions.get(item['id']) else {})}
                                               for item in resolved]
                    else:
                        schedule.pop('modules', None)
                        conflicts.append({'field': 'programme.schedule', 'action': 'staff_review_assigned_modules'})
                elif module_data is not None:
                    # The old cohort row is not evidence of the learner's actual
                    # Your Modules selection. It remains internal provenance only.
                    schedule.pop('modules', None)
                    conflicts.append({'field': 'programme.schedule', 'action': 'staff_review_assigned_modules'})
                module_source = bool(module_data and module_data.get('status') == 'ready' and schedule.get('modules'))
                put('programme.schedule', [c(schedule, 'your_modules' if module_source else 'published_structure',
                    'modules' if module_source else 'programme.cohorts', learner_id if module_source else definition.get('id'))])
                put('programme.schedule_version', [c(published_version, 'published_layout', 'version', published_version)])
            else:
                conflicts.append({'field': 'programme.planned_start_date', 'action': 'staff_review_assigned_cohort'})
        else:
            conflicts.append({'field': 'programme.title', 'action': 'staff_review_programme_structure'})
    if catalogued:
        put('programme.total_cost', [c(str(catalogued.total_cost), 'programme_catalogue',
            'total_cost', catalogued.pk)])
    for path in ('programme.title', 'programme.planned_start_date', 'programme.planned_end_date',
                 'programme.duration_months', 'programme.total_cost'):
        group, key = path.split('.')
        if not _present(answers.get(group, {}).get(key)):
            conflicts.append({'field': path, 'action': 'staff_review_missing_programme_detail'})

    if manager:
        manager_id = _id(manager)
        source = manager_source or 'existing_manager'
        for path, attr in (('first_name', 'first_name'), ('surname', 'surname'), ('name', 'full_name'),
                           ('email', 'email'), ('phone', 'mobile')):
            value = _value(manager, attr)
            if attr == 'full_name' and not value:
                value = ' '.join(str(_value(manager, part) or '').strip() for part in ('first_name', 'surname')).strip()
            put(f'line_manager.{path}', [c(value, 'employer', attr, manager_id)])

    return {'answers': answers, 'source': {'fields': fields, 'conflicts': conflicts,
            'learner': {'id': learner_id}, 'organisation': {'id': org_id},
            'representative': {'organisation_id': org_id, 'application_id': application_id or None},
            'programme': {'ref': programme_ref, 'published_version': published_version},
            'existing_manager': {'id': _id(manager), 'source': manager_source} if manager else None}}


def prepare_prefill(learner_id):
    """Resolve existing models without writing or provisioning an account."""
    learner = EnrolmentUser.all_learners.using(DB).get(pk=learner_id)
    if not learner.organisation_id:
        raise ContractConflict('Learner has no linked organisation.')
    organisation = Organisation.objects.using(DB).get(pk=learner.organisation_id)
    eligibility = verified_application(learner_id)
    contact = primary_contacts([organisation.pk]).get(organisation.pk)
    assessment = Assessment.objects.using(DB).filter(learner_id=learner_id, learner_kind='apprenticeship').first()
    assignment = ManagerAssignment.objects.using(DB).filter(learner_id=learner_id, organisation_id=organisation.pk,
        ended_at__isnull=True, membership__verification_status='verified', membership__ended_at__isnull=True).first()
    manager = Employer.objects.using(DB).filter(pk=assignment.membership.employer_id).first() if assignment else None
    manager_source = 'active_manager_assignment' if manager else None
    if not manager and learner.employer_id:
        candidate = Employer.objects.using(DB).filter(pk=learner.employer_id).first()
        if candidate and str(organisation.pk) in {str(value) for value in (candidate.employer_group_ids or [])}:
            manager, manager_source = candidate, 'linked_legacy_manager'
    published_version, published, _ = learner_published_layout('apprenticeship', learner_id)
    from programme_suitability.your_modules import learner_data
    try:
        review = assessment.review if assessment and isinstance(assessment.review, dict) else {}
        submitted = review.get('yourModulesProposal')
        if review.get('learnerFinishCompleted') and isinstance(submitted, dict) and submitted.get('data') and submitted.get('saved'):
            module_data = {**submitted['data'], 'proposalContext': submitted['state'],
                           'submittedProposal': submitted['saved'],
                           'proposalStatus': 'approved' if submitted.get('status') == 'assessed' else 'under_review'}
        else:
            module_data = learner_data('apprenticeship', learner_id)
            if module_data.get('status') == 'ready':
                from programme_suitability.your_modules_proposal import context
                module_data['proposalContext'] = context('apprenticeship', learner_id, module_data)
    except LookupError:
        module_data = {'status': 'unavailable', 'modules': []}
    # CatalogModule has no description column. Your Modules supplies canonical
    # titles and weeks; leave descriptions absent rather than inventing them.
    descriptions = {}
    return build_prefill(learner=learner, organisation=organisation, eligibility=eligibility, contact=contact,
        manager=manager, manager_source=manager_source, assessment=assessment,
        published=published, published_version=published_version,
        catalogue_lookup=_catalogue_programme, catalogue_cohort_lookup=_catalogue_cohort,
        module_data=module_data, module_descriptions=descriptions)
