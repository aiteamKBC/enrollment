"""Explicit LMS import and manual sync for the Programme Catalogue."""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, time
from decimal import Decimal, InvalidOperation
from hashlib import sha256

from django.db import DatabaseError, connection, transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from enrollment_service.lms_catalogue_source import (
    SOURCE_BRANCH_ID, SOURCE_PROJECT_ID, SOURCE_SYSTEM,
    canonical_fingerprint, read_catalogue_snapshot,
)
from .catalog_models import (
    CatalogCohort, CatalogDelivery, CatalogGroup, CatalogKsb, CatalogModule,
    CatalogProgramme, CatalogSourceLink, CatalogWeeklyTopic, delivery_end,
    inclusive_month_end, validate_delivery_dates,
)
from .catalog_services import (
    calculate_cohort_schedule, validate_group_times, validate_module_topics,
    write_module_content,
)
from .catalog_serializers import ModuleCommercialCountsSerializer


ENTITY_MODELS = {
    'programme': CatalogProgramme,
    'cohort': CatalogCohort,
    'group': CatalogGroup,
    'ksb': CatalogKsb,
    'module_template': CatalogModule,
    'module_delivery': CatalogDelivery,
    'weekly_topic': CatalogWeeklyTopic,
}
WEEKDAYS = {name.lower(): index for index, name in enumerate(
    ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'), 1
)}


class CatalogLmsError(RuntimeError):
    def __init__(self, message, code, status=400, **details):
        self.code = code
        self.status = status
        self.details = details
        super().__init__(message)


def _level(value):
    match = re.search(r'[1-8]', str(value or ''))
    if not match:
        raise CatalogLmsError('The LMS programme has no supported apprenticeship level.', 'lms_missing_level')
    return int(match.group())


def _time(value, field):
    try:
        parsed = time.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise CatalogLmsError(f'The LMS {field} is missing or invalid.', 'lms_invalid_schedule') from exc
    return parsed.isoformat(timespec='minutes')


def _date(value, field):
    try:
        return date.fromisoformat(value[:10])
    except (TypeError, ValueError) as exc:
        raise CatalogLmsError(f'The LMS {field} is missing or invalid.', 'lms_invalid_date') from exc


def _iso_date(value, field):
    return _date(value, field).isoformat()


def _optional_iso_date(value, field):
    return _iso_date(value, field) if value not in (None, '') else None


def _otj_decimal(value):
    if value is None:
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise CatalogLmsError('The LMS component planned OTJ value is invalid.', 'lms_invalid_otj_hours', 409) from exc
    if not number.is_finite() or number < 0:
        raise CatalogLmsError('The LMS component planned OTJ value is invalid.', 'lms_invalid_otj_hours', 409)
    return number


def _decimal_text(value):
    return format(value, 'f')


_WEIGHT_COUNTS = ('mapping_count', 'hard_count', 'soft_count', 'possible_count', 'main_count', 'secondary_count')
_WEIGHT_TOTALS = ('total_weight', 'hard_weight', 'soft_weight', 'possible_weight', 'main_weight', 'secondary_weight')


def _mapping_weight(value):
    try:
        if value['missing_weight_count'] != 0:
            raise ValueError('A source mapping has no weight.')
        counts = {key: value[key] for key in _WEIGHT_COUNTS}
        has_possible_classification = ('possible_classification_count' in value or
                                       'possible_classification_weight' in value)
        if has_possible_classification:
            counts['possible_classification_count'] = value['possible_classification_count']
        elif counts['possible_count'] == 0:
            counts['possible_classification_count'] = 0
        else:
            raise ValueError('Possible mappings have no classification breakdown.')
        if any(type(item) is not int or item < 0 for item in counts.values()):
            raise ValueError('Invalid source mapping counts.')
        weights = {key: value[key] for key in _WEIGHT_TOTALS}
        weights['possible_classification_weight'] = (value['possible_classification_weight']
                                                     if has_possible_classification else '0')
        if any(not isinstance(item, str) for item in weights.values()):
            raise ValueError('Source weights must retain their decimal representation.')
        numbers = {key: Decimal(item) for key, item in weights.items()}
        if any(not number.is_finite() or number < 0 for number in numbers.values()):
            raise ValueError('Invalid source mapping weight.')
        if any(counts[count_key] == 0 and numbers[weight_key] != 0 for count_key, weight_key in (
                ('hard_count', 'hard_weight'), ('soft_count', 'soft_weight'),
                ('possible_count', 'possible_weight'), ('main_count', 'main_weight'),
                ('secondary_count', 'secondary_weight'),
                ('possible_classification_count', 'possible_classification_weight'))):
            raise ValueError('A source weight has no corresponding mappings.')
        if (counts['mapping_count'] == 0 or
                sum(counts[key] for key in ('hard_count', 'soft_count', 'possible_count')) != counts['mapping_count'] or
                counts['main_count'] + counts['secondary_count'] +
                counts['possible_classification_count'] != counts['mapping_count'] or
                sum(numbers[key] for key in ('hard_weight', 'soft_weight', 'possible_weight')) != numbers['total_weight'] or
                sum(numbers[key] for key in ('main_weight', 'secondary_weight',
                                            'possible_classification_weight')) != numbers['total_weight']):
            raise ValueError('Incomplete source mapping breakdown.')
        result = {**{key: counts[key] for key in _WEIGHT_COUNTS},
                  **{key: weights[key] for key in _WEIGHT_TOTALS}}
        if counts['possible_classification_count']:
            result['possible_classification_count'] = counts['possible_classification_count']
            result['possible_classification_weight'] = weights['possible_classification_weight']
        return result
    except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
        raise CatalogLmsError('The LMS KSB weight aggregation is incomplete or invalid.',
                              'lms_ksb_weight_incomplete', 409) from exc


def normalize_snapshot(raw, *, programme_id, cohort_start_date=None, standard_ref=None, standard_version=None):
    source_programme = raw['programme']
    if source_programme['programme_id'] != programme_id:
        raise CatalogLmsError('The LMS returned a different programme.', 'lms_source_identity_conflict', 409)
    if source_programme['status'] != 'active':
        raise CatalogLmsError('The selected LMS programme is not active.', 'lms_programme_inactive', 409)

    resolved = raw.get('resolved_standard') or {}
    resolved_ref = resolved.get('standard_ref') or source_programme.get('standard_ref') or standard_ref
    resolved_version = resolved.get('standard_version') or source_programme.get('standard_version') or standard_version
    standard_options = [{
        'standard_ref': row['standard_ref'], 'standard_version': row['standard_version'],
        'mapped_ksb_count': row.get('mapped_ksb_count'),
    } for row in raw.get('standard_options', [])]

    if 'cohorts' in raw:
        cohort_rows, group_rows, module_rows = raw['cohorts'], raw['groups'], raw['modules']
    else:
        # Transitional compatibility for already accepted date-scoped snapshots.
        hierarchy = raw.get('hierarchy', [])
        cohort_rows = [{
            'cohort_id': row['cohort_id'], 'cohort_name': row['cohort_name'],
            'start_date': row['start_date'], 'end_date': row['end_date'],
            'duration_months': row['duration_months'], 'epa_months': row['epa_months'],
            'apprenticeship_end_date': row['apprenticeship_end_date'],
            'status': row['cohort_status'], 'updated_at': row['cohort_updated_at'],
        } for row in hierarchy]
        group_rows = [{
            'group_id': row['group_id'], 'group_name': row['group_name'], 'cohort_id': row['cohort_id'],
            'session_week_day': row['session_week_day'], 'session_start_time': row['session_start_time'],
            'session_end_time': row['session_end_time'], 'status': row['group_status'],
            'updated_at': row['group_updated_at'],
        } for row in hierarchy if row.get('group_id')]
        module_rows = [{
            'module_catalogue_id': row['module_catalogue_id'], 'cohort_id': row['cohort_id'],
            'group_id': row['group_id'], 'title': row['module_title'],
            'description': row.get('module_description') or '',
            'sessions_number': row['sessions_number'], 'start_date': row['module_start_date'],
            'end_date': row['module_end_date'], 'status': row['module_status'],
            'source_type': row.get('source_type'), 'source_id': row.get('source_id'),
            'updated_at': row['module_updated_at'],
        } for row in hierarchy if row.get('module_catalogue_id')]

    cohorts, groups, modules = {}, {}, {}
    for row in cohort_rows:
        cohort_id = row['cohort_id']
        cohorts[cohort_id] = {
            'id': cohort_id, 'name': row['cohort_name'],
            'start_date': _iso_date(row['start_date'], 'cohort start date'),
            'training_end_date': _iso_date(row['end_date'], 'cohort training end date'),
            'training_duration_months': row['duration_months'], 'epa_period': row['epa_months'],
            'apprenticeship_end_date': _iso_date(row['apprenticeship_end_date'], 'apprenticeship end date') if row['apprenticeship_end_date'] else None,
            'source_status': row['status'], 'source_revision': str(row['updated_at']),
        }

    for row in group_rows:
        group_id = row['group_id']
        weekday = WEEKDAYS.get(str(row['session_week_day'] or '').strip().lower())
        groups[group_id] = {
            'id': group_id, 'cohort_id': row['cohort_id'], 'name': row['group_name'], 'weekday': weekday,
            'start_time': (_time(row['session_start_time'], 'group start time')
                           if row['session_start_time'] not in (None, '') else None),
            'end_time': (_time(row['session_end_time'], 'group end time')
                         if row['session_end_time'] not in (None, '') else None),
            'source_status': row['status'], 'source_revision': str(row['updated_at']),
        }

    for row in module_rows:
        module_id = row['module_catalogue_id']
        cohort_id, group_id = row.get('cohort_id'), row.get('group_id')
        relationship = 'group_scheduled' if group_id else 'cohort_scheduled' if cohort_id else 'programme_module'
        start_date = _optional_iso_date(row.get('start_date'), 'module start date')
        end_date = _optional_iso_date(row.get('end_date'), 'module end date')
        modules[module_id] = {
            'id': module_id, 'cohort_id': cohort_id, 'group_id': group_id,
            'name': row.get('title', row.get('module_title')), 'sessions': row['sessions_number'],
            'description': row.get('description', row.get('module_description')) or '',
            'start_date': start_date, 'end_date': end_date,
            'source_status': row.get('status', row.get('module_status')),
            'relationship': relationship, 'lms_source_type': row.get('source_type') or '',
            'lms_source_id': row.get('source_id') or '',
            'delivery_eligible': bool(group_id and start_date and end_date),
            'source_revision': str(row.get('updated_at', row.get('module_updated_at'))),
            'weekly_topics': [], 'ksb_ids': [], 'ksb_weights': {},
        }

    components_by_week = {}
    for row in raw.get('components', []):
        hours = _otj_decimal(row.get('expected_otjh'))
        components_by_week.setdefault(row['week_id'], []).append({
            'id': str(row['id']), 'type': row['type'], 'source_status': row['status'],
            'planned_otj_hours': _decimal_text(hours) if hours is not None else None,
            'hours_state': 'available' if hours is not None else 'missing',
        })

    for week in raw['weeks']:
        module = modules.get(week['module_catalogue_id'])
        if module is not None:
            components = components_by_week.get(week['id'], [])
            active_components = [item for item in components if item['source_status'] == 'active']
            if week['status'] == 'inactive':
                weekly_total, hours_state = Decimal('0.00'), 'excluded_inactive_week'
            elif components and all(item['source_status'] == 'inactive' for item in components):
                weekly_total, hours_state = Decimal('0.00'), 'excluded_inactive_components'
            elif not active_components or any(item['planned_otj_hours'] is None for item in active_components):
                weekly_total, hours_state = None, 'missing'
            else:
                weekly_total = sum(Decimal(item['planned_otj_hours']) for item in active_components)
                hours_state = 'available'
            module['weekly_topics'].append({
                'id': week['id'], 'week': week['week_number'], 'content': week['title'],
                'source_status': week['status'], 'source_revision': str(week['updated_at']),
                'planned_otj_hours': _decimal_text(weekly_total) if weekly_total is not None else None,
                'hours_state': hours_state, 'components': components,
            })

    ksbs = {}
    for row in raw['ksbs']:
        source_id = str(row['id'])
        ksbs[source_id] = {
            'id': source_id, 'code': row['ksb_code'], 'kind': row['ksb_type'],
            'description': row['ksb_description'], 'standard': row['standard_ref'],
            'standard_version': row['standard_version'], 'source_revision': str(row['updated_at']),
        }
        if not isinstance(row.get('module_weights'), list):
            raise CatalogLmsError('The LMS KSB weight aggregation is missing.', 'lms_ksb_weight_incomplete', 409)
        weighted = {}
        for item in row['module_weights']:
            module_id = item.get('module_id') if isinstance(item, dict) else None
            if not isinstance(module_id, str):
                raise CatalogLmsError('The LMS KSB weight aggregation is invalid.', 'lms_ksb_weight_incomplete', 409)
            if module_id in weighted:
                raise CatalogLmsError('The LMS returned duplicate module KSB weights.', 'lms_ksb_weight_incomplete', 409)
            weighted[module_id] = _mapping_weight(item)
        if set(weighted) != set(row['module_ids']):
            raise CatalogLmsError('The LMS module KSB weights do not match its coverage.',
                                  'lms_ksb_weight_incomplete', 409)
        for module_id in row['module_ids']:
            if module_id in modules:
                modules[module_id]['ksb_ids'].append(source_id)
                modules[module_id]['ksb_weights'][source_id] = weighted[module_id]
    for module in modules.values():
        module['weekly_topics'].sort(key=lambda item: (item['week'], item['id']))
        module['ksb_ids'].sort()
        weeks = module['weekly_topics']
        if not weeks:
            total, hours_state = None, 'missing_curriculum'
        elif any(item['planned_otj_hours'] is None for item in weeks):
            total, hours_state = None, 'incomplete'
        else:
            total = sum(Decimal(item['planned_otj_hours']) for item in weeks)
            hours_state = 'available'
        module['source_curriculum'] = {
            'description': module['description'],
            'hours_state': hours_state,
            'planned_otj_hours': _decimal_text(total) if total is not None else None,
            'week_count': len(weeks),
            'weeks': [{key: value for key, value in item.items() if key != 'source_revision'} for item in weeks],
        }
        duplicates = _duplicate_weeks(module)
        if duplicates:
            module['source_curriculum'].update(
                scheduling_state='blocked_duplicate_weeks', duplicate_week_numbers=duplicates,
            )

    programme = {
        'id': programme_id, 'name': source_programme['name'], 'code': programme_id,
        'level': _level(source_programme['level']), 'description': source_programme['description'] or '',
        'standard': resolved_ref or '', 'standard_version': resolved_version or '',
        'standard_options': standard_options,
        'standard_resolution_required': not bool(resolved_ref and resolved_version),
        'required_otjh': (str(source_programme.get('required_otjh'))
                          if source_programme.get('required_otjh') is not None else None),
        'source_revision': str(source_programme['updated_at']),
        '_scope': {'scope_version': 'full_programme'},
    }
    normalized = {
        'programme': programme,
        'cohorts': sorted(cohorts.values(), key=lambda item: (item['start_date'], item['id'])),
        'groups': sorted(groups.values(), key=lambda item: item['id']),
        'modules': sorted(modules.values(), key=lambda item: item['id']),
        'ksbs': sorted(ksbs.values(), key=lambda item: item['code']),
    }
    normalized['counts'] = {
        'programmes': 1, 'cohorts': len(cohorts), 'groups': len(groups),
        'modules': len(modules),
        'weekly_topics': sum(len(item['weekly_topics']) for item in modules.values()),
        'components': sum(len(topic['components']) for item in modules.values() for topic in item['weekly_topics']),
        'active_components': sum(
            component['source_status'] == 'active'
            for item in modules.values() for topic in item['weekly_topics'] for component in topic['components']
        ),
        'scheduled_modules': sum(bool(item['cohort_id']) for item in modules.values()),
        'unassigned_modules': sum(not item['cohort_id'] for item in modules.values()),
        'ksbs': len(ksbs),
    }
    normalized['fingerprint'] = canonical_fingerprint(normalized)
    return normalized


def _state(entity_type, row):
    ignored = {'source_revision'}
    if entity_type != 'programme':
        ignored.add('_scope')
    state = {key: value for key, value in row.items() if key not in ignored and key != 'import_status'}
    if entity_type == 'module_template':
        return {
            **{key: state[key] for key in (
                'id', 'name', 'sessions', 'ksb_ids', 'cohort_id', 'group_id',
                'start_date', 'end_date', 'source_status', 'relationship',
                'lms_source_type', 'lms_source_id',
            )},
            'ksb_weights': state['ksb_weights'],
            'source_curriculum': state['source_curriculum'],
            'weekly_topics': [{
                'id': topic['id'], 'week': topic['week'], 'content': topic['content'],
            } for topic in state['weekly_topics']],
        }
    if entity_type == 'module_delivery':
        return {key: state[key] for key in ('id', 'cohort_id', 'group_id', 'start_date', 'end_date', 'source_status')}
    return state


def _entities(snapshot):
    result = {('programme', snapshot['programme']['id']): snapshot['programme']}
    for entity_type, key in [('cohort', 'cohorts'), ('group', 'groups'), ('ksb', 'ksbs')]:
        result.update({(entity_type, row['id']): row for row in snapshot[key]})
    for module in snapshot['modules']:
        result[('module_template', module['id'])] = module
        if _can_schedule(module):
            result[('module_delivery', module['id'])] = module
        for topic in module['weekly_topics']:
            result[('weekly_topic', topic['id'])] = {**topic, 'module_id': module['id']}
    return result


def _actor(request):
    account = getattr(request, 'login_account', None)
    return str(getattr(account, 'id', '') or getattr(account, 'subject_id', '') or '')


def _source_links():
    return CatalogSourceLink.objects.filter(
        source_system=SOURCE_SYSTEM, source_project_id=SOURCE_PROJECT_ID,
        source_branch_id=SOURCE_BRANCH_ID,
    )


def _existing_enrolment_values(snapshot, links):
    """Return Enrolment-owned values for a linked programme without consulting LMS."""
    programme_link = links.get(('programme', snapshot['programme']['id'], 'programme'))
    if programme_link is None:
        return None
    programme = CatalogProgramme.objects.get(pk=programme_link.local_record_id)
    module_links = {
        source_id: links.get(('module_template', source_id, 'module_template'))
        for source_id in (module['id'] for module in snapshot['modules'])
    }
    module_ids = [link.local_record_id for link in module_links.values() if link is not None]
    modules = {str(module.pk): module for module in CatalogModule.objects.filter(pk__in=module_ids)}
    counts = {}
    for source_id, link in module_links.items():
        if link is None:
            continue
        module = modules.get(str(link.local_record_id))
        if module is not None:
            counts[source_id] = {'reviews': module.reviews, 'books': module.books}
    missing_pricing = [
        field for field in ('total_cost', 'epa_cost')
        if getattr(programme, field) is None
    ]
    return {
        'programme_id': str(programme.pk),
        'pricing': {
            'total_cost': str(programme.total_cost) if programme.total_cost is not None else None,
            'epa_cost': str(programme.epa_cost) if programme.epa_cost is not None else None,
            'funding_band_maximum': (
                str(programme.funding_band_maximum) if programme.funding_band_maximum is not None else None
            ),
            'epao': programme.epao or None,
        },
        'pricing_complete': not missing_pricing,
        'missing_pricing_fields': missing_pricing,
        'module_counts': counts,
    }


def preview_import(programme_id, cohort_start_date=None, standard_ref=None, standard_version=None, *, links_ready=True):
    raw = read_catalogue_snapshot(programme_id, cohort_start_date, standard_ref, standard_version)
    snapshot = normalize_snapshot(
        raw, programme_id=programme_id, cohort_start_date=cohort_start_date,
        standard_ref=standard_ref, standard_version=standard_version,
    )
    entities = _entities(snapshot)
    links = ({(row.source_entity_type, row.source_entity_id, row.local_entity_type): row
              for row in _source_links().filter(source_entity_id__in=[key[1] for key in entities])}
             if links_ready else {})
    conflicts = []
    for entity_type, source_id in entities:
        local_types = [entity_type]
        status = 'linked' if any((entity_type, source_id, local) in links for local in local_types) else 'new'
        if entity_type == 'programme' and status == 'new' and CatalogProgramme.objects.filter(code=programme_id).exists():
            status = 'conflict'
            conflicts.append(f'Programme code {programme_id} already belongs to an unlinked catalogue record.')
        entities[(entity_type, source_id)]['import_status'] = status
    missing, blocking = [], []
    if not snapshot['cohorts']:
        blocking.append('No cohorts were found for this programme.')
    if snapshot['programme']['standard_resolution_required']:
        blocking.append('Choose one of the LMS standard and version options before import.')
    invalid_groups = [group['name'] for group in snapshot['groups']
                      if not group['weekday'] or not group['start_time'] or not group['end_time']]
    if invalid_groups:
        missing.append('One or more LMS groups has no complete weekly schedule; missing values were preserved.')
    if any(not module['weekly_topics'] for module in snapshot['modules']):
        missing.append('One or more modules has no active weekly topics.')
    missing.extend(_scheduling_warnings(snapshot))
    if any(any(type(topic.get('week')) is not int or not 1 <= topic['week'] <= 520
               for topic in module['weekly_topics']) for module in snapshot['modules']):
        missing.append(
            'One or more LMS weeks is outside the supported scheduling range 1–520; '
            'the source week and hours remain preserved in the curriculum revision but are not scheduled locally.'
        )
    return {
        'snapshot': snapshot, 'preview_fingerprint': snapshot['fingerprint'],
        'existing_programme': _existing_enrolment_values(snapshot, links),
        'conflicts': conflicts, 'missing_fields': [*blocking, *missing],
        'can_import': not conflicts and bool(snapshot['cohorts']) and not blocking,
        'metrics': raw['metrics'], 'performance_warnings': raw['performance_warnings'],
    }


def _link(entity_type, source, local_type, local, actor):
    state = _state(entity_type, source)
    CatalogSourceLink.objects.update_or_create(
        source_system=SOURCE_SYSTEM, source_project_id=SOURCE_PROJECT_ID,
        source_branch_id=SOURCE_BRANCH_ID, source_entity_type=entity_type,
        source_entity_id=source['id'], local_entity_type=local_type,
        defaults={
            'local_record_id': local.pk, 'accepted_state': state,
            'accepted_fingerprint': canonical_fingerprint(state),
            'source_revision': source.get('source_revision', ''),
            'local_revision': getattr(local, 'revision', 1),
            'last_synced_at': timezone.now(), 'last_synced_by': actor,
        },
    )


def _programme_values(source, pricing):
    try:
        total = Decimal(str(pricing['total_cost']))
        epa = Decimal(str(pricing['epa_cost']))
    except (KeyError, ValueError, TypeError, ArithmeticError) as exc:
        raise ValidationError({'pricing': 'Enter valid Total per apprentice and EPA cost values.'}) from exc
    if total < 0 or epa < 0 or epa > total or total != total.to_integral_value() or epa != epa.to_integral_value():
        raise ValidationError({'pricing': 'Costs must be whole pounds and EPA cost cannot exceed the total.'})
    funding = pricing.get('funding_band_maximum')
    if funding in (None, ''):
        funding = None
    else:
        funding = Decimal(str(funding))
        if funding < 0 or funding != funding.to_integral_value():
            raise ValidationError({'funding_band_maximum': 'Enter a whole-pound funding band maximum.'})
    return {
        'name': source['name'], 'code': source['code'], 'level': source['level'],
        'description': source['description'], 'total_cost': total, 'epa_cost': epa,
        'epao': str(pricing.get('epao') or '').strip(), 'funding_band_maximum': funding,
        'status': CatalogProgramme.Status.DRAFT,
    }


def _create_cohort(programme, source, *, persist=True):
    start = _date(source['start_date'], 'cohort start date')
    duration = source['training_duration_months']
    if type(duration) is not int or not 1 <= duration <= 120:
        raise CatalogLmsError(f'Cohort {source["name"]} has an invalid duration.', 'lms_invalid_duration')
    automatic_end = inclusive_month_end(start, duration)
    source_end = _date(source['training_end_date'], 'cohort training end date')
    automatic_apprenticeship = (inclusive_month_end(start, duration + source['epa_period'])
                                if source['epa_period'] is not None else None)
    source_apprenticeship = (_date(source['apprenticeship_end_date'], 'apprenticeship end date')
                             if source['apprenticeship_end_date'] else None)
    schedule = calculate_cohort_schedule(
        start, duration, source['epa_period'],
        training_end_override=source_end if source_end != automatic_end else None,
        apprenticeship_end_override=(source_apprenticeship if source_apprenticeship != automatic_apprenticeship else None),
    )
    return (CatalogCohort.objects.create if persist else CatalogCohort)(
        programme=programme, name=source['name'], start_date=start,
        epa_period=source['epa_period'], source_status=source.get('source_status', ''),
        source_apprenticeship_end_date=source_apprenticeship, **schedule,
        source_system=SOURCE_SYSTEM, external_id=source['id'],
        source_revision=source['source_revision'], last_synced_at=timezone.now(),
    )


def _create_group(cohort, source, *, persist=True):
    start = time.fromisoformat(source['start_time']) if source['start_time'] else None
    end = time.fromisoformat(source['end_time']) if source['end_time'] else None
    if start is not None and end is not None:
        validate_group_times(start, end)
    numbered = re.fullmatch(r'\s*(?:G|Group\s*)([1-9][0-9]*)\s*', source['name'], re.I)
    return (CatalogGroup.objects.create if persist else CatalogGroup)(
        cohort=cohort, name=source['name'], weekday=source['weekday'],
        allocation_priority=int(numbered.group(1)) if numbered else 1000,
        start_time=start, end_time=end, source_status=source.get('source_status', ''), source_system=SOURCE_SYSTEM,
        external_id=source['id'], source_revision=source['source_revision'], last_synced_at=timezone.now(),
    )


def _create_ksb(programme, source, *, persist=True):
    return (CatalogKsb.objects.create if persist else CatalogKsb)(
        programme=programme, code=source['code'], description=source['description'],
        kind=source['kind'], standard=source['standard'], standard_version=source['standard_version'],
        source_system=SOURCE_SYSTEM, external_id=source['id'],
        source_revision=source['source_revision'], last_synced_at=timezone.now(),
    )


def _module_source_values(source):
    return {
        'source_cohort_external_id': source.get('cohort_id') or '',
        'source_group_external_id': source.get('group_id') or '',
        'source_status': source.get('source_status') or '',
        'source_relationship': source.get('relationship') or '',
        'lms_source_type': source.get('lms_source_type') or '',
        'lms_source_id': source.get('lms_source_id') or '',
        'scheduled_start_date': (_date(source['start_date'], 'module start date')
                                 if source.get('start_date') else None),
        'scheduled_end_date': (_date(source['end_date'], 'module end date')
                               if source.get('end_date') else None),
    }


def _duplicate_weeks(source):
    counts = Counter(item['week'] for item in source['weekly_topics']
                     if type(item.get('week')) is int and 1 <= item['week'] <= 520)
    return sorted(week for week, count in counts.items() if count > 1)


def _can_schedule(source):
    return source['delivery_eligible'] and not _duplicate_weeks(source)


def _scheduling_warnings(snapshot):
    cohorts = {row['id']: row['name'] for row in snapshot['cohorts']}
    groups = {row['id']: row['name'] for row in snapshot['groups']}
    return [
        f'Module "{module["name"]}" ({module["id"]}), '
        f'cohort {cohorts.get(module.get("cohort_id"), "unassigned")}, '
        f'group {groups.get(module.get("group_id"), "unassigned")}: '
        f'duplicate active week numbers {", ".join(map(str, duplicates))}. '
        'All source data will be retained; local topics and new delivery for this module '
        'are paused until the source is corrected and the sync changes are approved.'
        for module in snapshot['modules'] if (duplicates := _duplicate_weeks(module))
    ]


def _catalogue_topics(source):
    """Return schedulable topics while preserving every raw week in source_curriculum."""
    if _duplicate_weeks(source):
        return []
    return [item for item in source['weekly_topics']
            if type(item.get('week')) is int and 1 <= item['week'] <= 520]


def _replace_topic_links(module, source, actor):
    """Replace current source-ID mappings; old curriculum revisions remain immutable."""
    from .catalog_import_storage import source_link
    # Rebuild together so source IDs can swap week numbers without violating the
    # unique local identity constraint, and removed/inactive IDs cannot linger.
    _source_links().filter(local_entity_type='weekly_topic', local_record_id__in=module.weekly_topics.values('pk')).delete()
    by_week = {topic.week: topic for topic in module.weekly_topics.filter(archived_at__isnull=True)}
    links = [source_link('weekly_topic', {**topic, 'module_id': source['id']}, 'weekly_topic', by_week[topic['week']], actor)
             for topic in _catalogue_topics(source)]
    CatalogSourceLink.objects.bulk_create(links, batch_size=500)


def _create_module(programme, source, ksb_by_source, counts=None, *, persist=True):
    catalogue_topics = _catalogue_topics(source)
    weeks = max(1, source['sessions'] or 0, *(topic['week'] for topic in catalogue_topics))
    validate_module_topics(weeks, [item['week'] for item in catalogue_topics])
    module = (CatalogModule.objects.create if persist else CatalogModule)(
        programme=programme, name=source['name'], weeks=weeks, lectures=source['sessions'],
        books=counts['books'] if counts is not None else None,
        reviews=counts['reviews'] if counts is not None else None,
        **_module_source_values(source),
        source_system=SOURCE_SYSTEM, external_id=source['id'],
        source_revision=source['source_revision'], last_synced_at=timezone.now(),
    )
    if not persist:
        return module, None
    topics = [{'week': item['week'], 'content': item['content']} for item in catalogue_topics]
    revision = write_module_content(
        module, ksb_ids=[ksb_by_source[item].pk for item in source['ksb_ids']], topics=topics,
        ksb_weights={str(ksb_by_source[item].pk): source['ksb_weights'][item] for item in source['ksb_ids']},
        source_curriculum=source['source_curriculum'],
    )
    return module, revision


def approve_import(preview_fingerprint, programme_id, cohort_start_date=None, standard_ref=None, standard_version=None,
                   pricing=None, actor='', *, module_counts=None, acknowledge_performance_warnings=False):
    preview = preview_import(programme_id, cohort_start_date, standard_ref, standard_version)
    if preview['preview_fingerprint'] != preview_fingerprint:
        raise CatalogLmsError('The LMS data changed after preview. Preview the import again.', 'lms_preview_stale', 409)
    if preview['performance_warnings'] and not acknowledge_performance_warnings:
        raise CatalogLmsError(
            'Review and acknowledge the reported LMS performance warnings before import.',
            'lms_performance_review_required', 409,
            performance_warnings=preview['performance_warnings'],
        )
    if not preview['can_import']:
        raise CatalogLmsError('Resolve the import conflicts before approval.', 'lms_import_conflict', 409)
    # Revalidate LMS before opening the local write transaction.
    try:
        with transaction.atomic():
            _acquire_import_lock(programme_id)
            return _approve_import_snapshot(preview, programme_id, pricing, actor, module_counts)
    except DatabaseError as exc:
        if getattr(exc.__cause__, 'sqlstate', None) == '55P03':
            raise CatalogLmsError('The catalogue is busy with another change. Wait for it to finish, then retry the import.',
                                  'lms_import_running', 409) from exc
        raise


def _acquire_import_lock(programme_id):
    if connection.vendor != 'postgresql':
        return
    identity = f'{SOURCE_PROJECT_ID}:{SOURCE_BRANCH_ID}:{programme_id}'.encode()
    key = int.from_bytes(sha256(identity).digest()[:8], byteorder='big', signed=True)
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_try_advisory_xact_lock(%s)', [key])
        if not cursor.fetchone()[0]:
            raise CatalogLmsError('An import is already running for this programme. Wait for it to finish.',
                                  'lms_import_running', 409)
        cursor.execute("SET LOCAL lock_timeout = '5s'")


def _approve_import_snapshot(preview, programme_id, pricing, actor, module_counts):
    snapshot = preview['snapshot']
    existing_link = _source_links().select_for_update().filter(
        source_entity_type='programme', source_entity_id=programme_id, local_entity_type='programme',
    ).first()
    if existing_link:
        programme = CatalogProgramme.objects.get(pk=existing_link.local_record_id)
        return {
            'programme_id': str(programme.pk), 'created': False, 'counts': snapshot['counts'],
            'pricing_reused': True,
        }

    expected_modules = {module['id'] for module in snapshot['modules']}
    if module_counts is None:
        module_counts = {}
    if not isinstance(module_counts, dict):
        raise ValidationError({'module_counts': 'Module counts must be an object.'})
    unknown_modules = set(module_counts) - expected_modules
    if unknown_modules:
        raise ValidationError({'module_counts': 'Counts were supplied for a module outside this preview.'})
    validated_counts = {}
    for module_id, values in module_counts.items():
        serializer = ModuleCommercialCountsSerializer(data=values)
        serializer.is_valid(raise_exception=True)
        validated_counts[module_id] = serializer.validated_data

    programme = CatalogProgramme.objects.create(
        **_programme_values(snapshot['programme'], pricing), source_system=SOURCE_SYSTEM,
        external_id=programme_id, source_revision=snapshot['programme']['source_revision'],
        last_synced_at=timezone.now(),
    )
    from .catalog_import_storage import import_children
    import_children(programme, snapshot, validated_counts, actor)
    return {'programme_id': str(programme.pk), 'created': True, 'counts': snapshot['counts']}


def _field_changes(previous, current):
    changes = []
    for key in sorted(set(previous) | set(current)):
        if key == 'ksb_weights':
            before, after = previous.get(key) or {}, current.get(key) or {}
            for ksb_id in sorted(set(before) | set(after)):
                if before.get(ksb_id) != after.get(ksb_id):
                    effective_changed = _hard_weight(before.get(ksb_id)) != _hard_weight(after.get(ksb_id))
                    changes.append({'field': f'KSB {ksb_id} ' +
                                    ('mapping weight' if effective_changed else 'source mapping details'),
                                    'impact': 'hard_readiness' if effective_changed else 'source_audit_only',
                                    'before': before.get(ksb_id), 'after': after.get(ksb_id)})
        elif previous.get(key) != current.get(key):
            changes.append({'field': key, 'before': previous.get(key), 'after': current.get(key)})
    return changes


def _hard_weight(value):
    if not isinstance(value, dict) or 'hard_count' not in value or 'hard_weight' not in value:
        return None
    return value['hard_count'], value['hard_weight']


def _module_curriculum_changed(previous, current):
    if any(previous.get(key) != current.get(key)
           for key in ('name', 'sessions', 'ksb_ids', 'weekly_topics', 'source_curriculum')):
        return True
    old_weights, new_weights = previous.get('ksb_weights') or {}, current.get('ksb_weights') or {}
    return any(_hard_weight(old_weights.get(ksb_id)) != _hard_weight(new_weights.get(ksb_id))
               for ksb_id in set(old_weights) | set(new_weights))


def _review_values(entity_type, value):
    if value is None:
        return None
    fields = {
        'programme': ('name', 'level', 'description'),
        'cohort': ('name', 'start_date', 'training_end_date', 'training_duration_months',
                   'epa_period', 'apprenticeship_end_date', 'source_status'),
        'group': ('name', 'weekday', 'start_time', 'end_time', 'source_status'),
        'ksb': ('code', 'description', 'kind'),
        'module_template': ('name', 'start_date', 'end_date', 'sessions', 'source_status'),
        'module_delivery': ('start_date', 'end_date', 'source_status'),
    }.get(entity_type, ())
    result = {field: value.get(field) for field in fields if field in value}
    if entity_type == 'module_template':
        curriculum = value.get('source_curriculum') or {}
        result.update({
            'planned_otj_hours': curriculum.get('planned_otj_hours'),
            'curriculum_weeks': curriculum.get('week_count'),
            'hours_state': curriculum.get('hours_state'),
        })
    return result


def repin_future_deliveries(module, revision):
    """Use the approved revision for scheduled delivery, leaving started history intact."""
    if revision.source_curriculum.get('scheduling_state') == 'blocked_duplicate_weeks':
        return 0
    upcoming = list(CatalogDelivery.objects.select_for_update().filter(
        module=module, archived_at__isnull=True, start_date__gt=timezone.localdate(),
    ))
    if not upcoming:
        return 0
    links = {row.local_record_id: row for row in _source_links().select_for_update().filter(
        local_entity_type='module_delivery', local_record_id__in=[item.pk for item in upcoming],
    )}
    if any(delivery.pk not in links or links[delivery.pk].local_revision != delivery.revision
           for delivery in upcoming):
        raise CatalogLmsError('A scheduled module link changed. Reload before updating its revision.',
                              'catalog_revision_conflict', 409)
    CatalogDelivery.objects.filter(pk__in=[item.pk for item in upcoming]).update(
        module_revision=revision, revision=F('revision') + 1, updated_at=timezone.now(),
    )
    _source_links().filter(pk__in=[row.pk for row in links.values()]).update(
        local_revision=F('local_revision') + 1, updated_at=timezone.now(),
    )
    return len(upcoming)


def check_updates(programme):
    root = _source_links().filter(local_entity_type='programme', local_record_id=programme.pk).first()
    if not root:
        raise CatalogLmsError('This programme is not linked to LMS.', 'lms_not_linked', 404)
    standard_ref = root.accepted_state.get('standard')
    standard_version = root.accepted_state.get('standard_version')
    raw = read_catalogue_snapshot(root.source_entity_id, None, standard_ref or None, standard_version or None)
    snapshot = normalize_snapshot(
        raw, programme_id=root.source_entity_id,
        standard_ref=standard_ref, standard_version=standard_version,
    )
    current = _entities(snapshot)
    cohort_ids = list(programme.cohorts.values_list('id', flat=True))
    group_ids = list(CatalogGroup.objects.filter(cohort_id__in=cohort_ids).values_list('id', flat=True))
    module_ids = list(programme.curriculum_modules.values_list('id', flat=True))
    topic_ids = list(CatalogWeeklyTopic.objects.filter(module_id__in=module_ids).values_list('id', flat=True))
    delivery_ids = list(CatalogDelivery.objects.filter(group_id__in=group_ids).values_list('id', flat=True))
    ksb_ids = list(programme.ksbs.values_list('id', flat=True))
    local_ids = [programme.pk, *cohort_ids, *group_ids, *module_ids, *topic_ids, *delivery_ids, *ksb_ids]
    links = list(_source_links().filter(local_record_id__in=local_ids))
    local_records = {
        kind: model.objects.in_bulk([link.local_record_id for link in links if link.local_entity_type == kind])
        for kind, model in ENTITY_MODELS.items() if kind != 'weekly_topic'
    }
    changes = []
    unchanged_count = 0
    seen = set()
    for link in links:
        if link.source_entity_type == 'weekly_topic':
            # Weekly Topic changes are represented once in the parent module's
            # field-level diff so one approval creates exactly one revision.
            continue
        key = (link.source_entity_type, link.source_entity_id)
        seen.add((link.source_entity_type, link.source_entity_id, link.local_entity_type))
        source = current.get(key)
        if source is None:
            blocked = current.get(('module_template', link.source_entity_id))
            if link.local_entity_type == 'module_delivery' and blocked and _duplicate_weeks(blocked):
                # A source conflict pauses new scheduling; it does not delete
                # an existing delivery or rewrite its historical curriculum.
                unchanged_count += 1
                continue
            changes.append({'key': f'{link.source_entity_type}:{link.source_entity_id}:{link.local_entity_type}',
                            'state': 'missing_source', 'entity_type': link.source_entity_type,
                            'source_id': link.source_entity_id, 'fields': []})
            continue
        fields = _field_changes(link.accepted_state, _state(link.source_entity_type, source))
        local = local_records[link.local_entity_type].get(link.local_record_id)
        state = 'conflict' if local is None or getattr(local, 'revision', 1) != link.local_revision else 'modified' if fields else 'unchanged'
        if state != 'unchanged':
            changes.append({'key': f'{link.source_entity_type}:{link.source_entity_id}:{link.local_entity_type}',
                            'state': state, 'entity_type': link.source_entity_type,
                            'source_id': link.source_entity_id, 'fields': fields})
        else:
            unchanged_count += 1
    for (entity_type, source_id), source in current.items():
        if entity_type == 'weekly_topic':
            continue
        local_type = entity_type
        if (entity_type, source_id, local_type) not in seen:
            changes.append({'key': f'{entity_type}:{source_id}:{local_type}', 'state': 'new',
                            'entity_type': entity_type, 'source_id': source_id, 'fields': []})
    accepted_by_key = {(link.source_entity_type, link.source_entity_id, link.local_entity_type): link.accepted_state
                       for link in links}
    for change in changes:
        entity_type, source_id = change['entity_type'], change['source_id']
        accepted = accepted_by_key.get((entity_type, source_id, change['key'].rsplit(':', 1)[-1]))
        incoming = current.get((entity_type, source_id))
        template_name = (current.get(('module_template', source_id)) or
                         accepted_by_key.get(('module_template', source_id, 'module_template')) or {}).get('name')
        change['display_name'] = ((incoming or {}).get('name') or (accepted or {}).get('name') or
                                  (incoming or {}).get('code') or (accepted or {}).get('code') or template_name or source_id)
        change['existing_values'] = _review_values(entity_type, accepted)
        change['incoming_values'] = _review_values(entity_type, incoming)
    return {
        'programme_id': str(programme.pk), 'preview_fingerprint': snapshot['fingerprint'],
        'changes': changes, 'unchanged_count': unchanged_count,
        'has_changes': bool(changes), 'snapshot': snapshot,
        'metrics': raw['metrics'], 'performance_warnings': raw['performance_warnings'],
        'scheduling_warnings': _scheduling_warnings(snapshot),
    }


@transaction.atomic
def apply_updates(programme, preview_fingerprint, selected_keys, actor, expected_revision, *, archive_keys=()):
    locked = CatalogProgramme.objects.select_for_update().get(pk=programme.pk)
    if locked.revision != expected_revision:
        raise CatalogLmsError('The programme changed after the update review.', 'catalog_revision_conflict', 409)
    comparison = check_updates(locked)
    if comparison['preview_fingerprint'] != preview_fingerprint:
        raise CatalogLmsError('The LMS data changed after the update review.', 'lms_preview_stale', 409)
    selected = set(selected_keys)
    archives = set(archive_keys)
    available = {item['key']: item for item in comparison['changes']}
    if not selected.issubset(available) or not archives.issubset(available):
        raise CatalogLmsError('One or more selected changes is no longer available.', 'lms_change_invalid', 409)
    if any(available[key]['state'] in ('conflict', 'missing_source') for key in selected):
        raise CatalogLmsError('Conflicts and missing source records require manual review and cannot be applied automatically.', 'lms_change_conflict', 409)
    if any(available[key]['state'] != 'missing_source' or available[key]['entity_type'] == 'programme' for key in archives):
        raise CatalogLmsError('Only missing child records can be explicitly archived.', 'lms_archive_invalid', 409)

    entities = _entities(comparison['snapshot'])
    applied = 0
    links_by_source = {(item.source_entity_type, item.source_entity_id, item.local_entity_type): item
                       for item in _source_links().select_for_update()}

    def linked(entity_type, source_id):
        link = links_by_source.get((entity_type, source_id, entity_type))
        return ENTITY_MODELS[entity_type].objects.get(pk=link.local_record_id) if link else None

    new_changes = [available[key] for key in selected if available[key]['state'] == 'new']
    for entity_type in ('cohort', 'group', 'ksb', 'module_template'):
        for change in [item for item in new_changes if item['entity_type'] == entity_type]:
            source = entities[(entity_type, change['source_id'])]
            if entity_type == 'cohort':
                local = _create_cohort(locked, source)
            elif entity_type == 'group':
                parent = linked('cohort', source['cohort_id'])
                if parent is None:
                    raise CatalogLmsError('Select the new parent cohort before its group.', 'lms_change_dependency', 409)
                local = _create_group(parent, source)
            elif entity_type == 'ksb':
                local = _create_ksb(locked, source)
            elif entity_type == 'module_template':
                ksb_map = {source_id: linked('ksb', source_id) for source_id in source['ksb_ids']}
                if any(value is None for value in ksb_map.values()):
                    raise CatalogLmsError('Select all new module KSBs before the module.', 'lms_change_dependency', 409)
                local, _revision = _create_module(locked, source, ksb_map)
                for topic, local_topic in zip(_catalogue_topics(source), local.weekly_topics.order_by('week', 'id')):
                    _link('weekly_topic', {**topic, 'module_id': source['id']}, 'weekly_topic', local_topic, actor)
            _link(entity_type, source, entity_type, local, actor)
            links_by_source[(entity_type, source['id'], entity_type)] = _source_links().get(
                source_entity_type=entity_type, source_entity_id=source['id'], local_entity_type=entity_type,
            )
            applied += 1

    # Updates to existing linked records are intentionally field allowlisted.
    for key in selected:
        change = available[key]
        if change['state'] == 'new':
            continue
        entity_type, source_id = change['entity_type'], change['source_id']
        source = entities[(entity_type, source_id)]
        local_type = key.rsplit(':', 1)[-1]
        link = _source_links().select_for_update().get(
            source_entity_type=entity_type, source_entity_id=source_id, local_entity_type=local_type,
        )
        local = ENTITY_MODELS[local_type].objects.select_for_update().get(pk=link.local_record_id)
        if local_type == 'programme':
            for field in ('name', 'level', 'description'):
                if field == 'description' and local.description_is_local:
                    continue
                setattr(local, field, source[field])
        elif local_type == 'cohort':
            start = _date(source['start_date'], 'cohort start date')
            automatic = inclusive_month_end(start, source['training_duration_months'])
            source_end = _date(source['training_end_date'], 'cohort training end date')
            automatic_apprenticeship = (inclusive_month_end(
                start, source['training_duration_months'] + source['epa_period'],
            ) if source['epa_period'] is not None else None)
            source_apprenticeship = (_date(source['apprenticeship_end_date'], 'apprenticeship end date')
                                     if source['apprenticeship_end_date'] else None)
            schedule = calculate_cohort_schedule(
                start, source['training_duration_months'], source['epa_period'], cohort=local,
                training_end_override=source_end if source_end != automatic else None,
                apprenticeship_end_override=(source_apprenticeship
                                             if source_apprenticeship != automatic_apprenticeship else None),
            )
            local.name, local.start_date = source['name'], start
            local.epa_period = source['epa_period']
            local.source_apprenticeship_end_date = source_apprenticeship
            local.source_status = source.get('source_status', '')
            for field, value in schedule.items():
                setattr(local, field, value)
        elif local_type == 'group':
            local.name, local.weekday = source['name'], source['weekday']
            local.start_time = time.fromisoformat(source['start_time']) if source['start_time'] else None
            local.end_time = time.fromisoformat(source['end_time']) if source['end_time'] else None
            local.source_status = source.get('source_status', '')
            if local.start_time is not None and local.end_time is not None:
                validate_group_times(local.start_time, local.end_time)
        elif local_type == 'ksb':
            for field in ('code', 'description', 'kind', 'standard', 'standard_version'):
                setattr(local, field, source[field])
        elif local_type == 'module_template':
            current_state = _state(entity_type, source)
            source_values = _module_source_values(source)
            schedule_changed = any(getattr(local, field) != value for field, value in source_values.items())
            for field, value in source_values.items():
                setattr(local, field, value)
            if not _module_curriculum_changed(link.accepted_state, current_state):
                # Preserve source-only Soft/Possible changes for auditing without
                # creating a new curriculum revision or repinning delivery.
                if schedule_changed:
                    local.revision += 1
                local.source_revision, local.last_synced_at = source['source_revision'], timezone.now()
                local.save()
                link.accepted_state = current_state
                link.accepted_fingerprint = canonical_fingerprint(current_state)
                link.source_revision = source['source_revision']
                link.local_revision = local.revision
                link.last_synced_at, link.last_synced_by = timezone.now(), actor
                link.save()
                applied += 1
                continue
            ksb_links = _source_links().filter(local_entity_type='ksb', source_entity_id__in=source['ksb_ids'])
            catalogue_topics = _catalogue_topics(source)
            topics = [{'week': item['week'], 'content': item['content']} for item in catalogue_topics]
            local.name = source['name']
            local.weeks = max(1, source['sessions'] or 0, *(item['week'] for item in catalogue_topics))
            local.lectures = source['sessions']
            validate_module_topics(local.weeks, [item['week'] for item in catalogue_topics])
            local.revision += 1
            local.source_revision, local.last_synced_at = source['source_revision'], timezone.now()
            local.save()
            weight_ids = {item.source_entity_id: str(item.local_record_id) for item in ksb_links}
            if set(weight_ids) != set(source['ksb_ids']):
                raise CatalogLmsError('The linked KSB definitions are incomplete.', 'lms_change_dependency', 409)
            new_revision = write_module_content(
                local, ksb_ids=[weight_ids[item] for item in source['ksb_ids']], topics=topics,
                ksb_weights={weight_ids[item]: source['ksb_weights'][item] for item in source['ksb_ids']},
                source_curriculum=source['source_curriculum'],
            )
            if not _duplicate_weeks(source):
                repin_future_deliveries(local, new_revision)
            _replace_topic_links(local, source, actor)
            link.local_revision = local.revision
            link.accepted_state, link.accepted_fingerprint = _state(entity_type, source), canonical_fingerprint(_state(entity_type, source))
            link.source_revision, link.last_synced_at, link.last_synced_by = source['source_revision'], timezone.now(), actor
            link.save()
            applied += 1
            continue
        elif local_type in ('module_delivery', 'weekly_topic'):
            # Delivery dates and topics are applied through the template revision update;
            # existing deliveries deliberately retain their pinned revision.
            if local_type == 'module_delivery':
                local.start_date = _date(source['start_date'], 'module start date')
                end = _date(source['end_date'], 'module end date')
                validate_delivery_dates(
                    local.start_date, end, local.group.cohort.start_date,
                    local.group.cohort.effective_training_end_date, weeks=local.module_revision.weeks,
                )
                local.end_date_override = end if end != delivery_end(local.start_date, local.module_revision.weeks) else None
            else:
                local.week, local.content = source['week'], source['content']
        local.revision = getattr(local, 'revision', 0) + 1 if hasattr(local, 'revision') else getattr(local, 'revision', 1)
        local.source_revision = source.get('source_revision', getattr(local, 'source_revision', '')) if hasattr(local, 'source_revision') else ''
        if hasattr(local, 'last_synced_at'):
            local.last_synced_at = timezone.now()
        local.save()
        if local_type == 'ksb':
            for module in local.curriculum_modules.filter(source_system=SOURCE_SYSTEM, archived_at__isnull=True):
                module.revision += 1
                module.save(update_fields=['revision', 'updated_at'])
                new_revision = write_module_content(module)
                repin_future_deliveries(module, new_revision)
                _source_links().filter(local_entity_type='module_template', local_record_id=module.pk).update(
                    local_revision=module.revision, last_synced_at=timezone.now(), last_synced_by=actor,
                )
        link.local_revision = getattr(local, 'revision', 1)
        link.accepted_state, link.accepted_fingerprint = _state(entity_type, source), canonical_fingerprint(_state(entity_type, source))
        link.source_revision, link.last_synced_at, link.last_synced_by = source.get('source_revision', ''), timezone.now(), actor
        link.save()
        applied += 1
    # Apply corrected template revisions before scheduling newly eligible modules,
    # including source schedules whose start date is already in the past.
    for change in [item for item in new_changes if item['entity_type'] == 'module_delivery']:
        source = entities[('module_delivery', change['source_id'])]
        group = linked('group', source['group_id'])
        module = linked('module_template', source['id'])
        if group is None or module is None:
            raise CatalogLmsError('Select the new module template and parent group before its delivery.', 'lms_change_dependency', 409)
        revision = module.revisions.first()
        start, end = _date(source['start_date'], 'module start date'), _date(source['end_date'], 'module end date')
        validate_delivery_dates(
            start, end, group.cohort.start_date, group.cohort.effective_training_end_date,
            weeks=revision.weeks,
        )
        local = CatalogDelivery.objects.create(
            group=group, module=module, module_revision=revision, start_date=start,
            end_date_override=end if end != delivery_end(start, revision.weeks) else None,
            source_system=SOURCE_SYSTEM, external_id=source['id'],
            source_revision=source['source_revision'], last_synced_at=timezone.now(),
        )
        _link('module_delivery', source, 'module_delivery', local, actor)
        applied += 1
    for key in archives:
        change = available[key]
        local_type = key.rsplit(':', 1)[-1]
        link = _source_links().select_for_update().get(
            source_entity_type=change['entity_type'], source_entity_id=change['source_id'],
            local_entity_type=local_type,
        )
        local = ENTITY_MODELS[local_type].objects.select_for_update().get(pk=link.local_record_id)
        if local_type == 'group':
            from .allocation_service import has_active_assignments
            if has_active_assignments(local):
                raise CatalogLmsError('Resolve active learner assignments before archiving this group.',
                                      'group_has_assignments', 409)
        if local_type == 'cohort':
            from .allocation_service import has_active_assignments
            if any(has_active_assignments(group) for group in local.groups.select_related('cohort__programme').all()):
                raise CatalogLmsError('Resolve active learner assignments before archiving this cohort.',
                                      'cohort_has_assignments', 409)
        if not hasattr(local, 'archived_at'):
            raise CatalogLmsError('This missing source record cannot be archived automatically.', 'lms_archive_invalid', 409)
        if local.archived_at is None:
            local.archived_at = timezone.now()
            if hasattr(local, 'revision'):
                local.revision += 1
            local.save()
        link.local_revision = getattr(local, 'revision', 1)
        link.last_synced_at, link.last_synced_by = timezone.now(), actor
        link.save(update_fields=['local_revision', 'last_synced_at', 'last_synced_by', 'updated_at'])
        applied += 1
    locked.revision += 1
    locked.save(update_fields=['revision', 'updated_at'])
    _source_links().filter(local_entity_type='programme', local_record_id=locked.pk).update(
        local_revision=locked.revision, last_synced_at=timezone.now(), last_synced_by=actor,
    )
    return {'applied': applied, 'programme_id': str(locked.pk), 'programme_revision': locked.revision}
