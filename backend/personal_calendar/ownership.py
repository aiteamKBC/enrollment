"""Read-only local staff ownership. No external availability or assignment writes.

Ownership snapshots live in existing occurrence metadata and revision history.
They are scheduling evidence, not a second staff directory or academic schedule.
"""
from copy import deepcopy
from datetime import datetime
from uuid import UUID

from django.db.models import Q
from learner_api.models import LearnerProfile, TrainingPlanDocument
from programme_suitability.catalog_models import CatalogDelivery, CatalogGroup, CatalogModuleRevision
from programme_suitability.models import CohortGroupAllocation
from programme_suitability import staff_assignments
from .policy import UK
from .recurring import PROJECT, MARKETING

VERSION = 1


def uuid(value):
    try:
        return UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def unresolved(code, message, **source):
    return {'version': VERSION, 'status': 'unresolved', 'staffUuid': None,
            'code': code, 'message': message, **source}


def load(academic, kind, learner_id, using='default', *, profiles=None):
    """A bounded set of selected deliveries and only their assigned staff."""
    result = {'version': VERSION, 'deliveries': {}, 'group': None}
    programme = uuid(academic.get('programmeId'))
    if not programme or not staff_assignments.ready(using):
        result['group'] = unresolved('assignments_unavailable', 'Local staff assignments are not available.')
        return result
    selected = [*academic.get('deliveries', []), *academic.get('contingentDeliveries', [])]
    ids = {identity for d in selected if (identity := uuid(d.get('id')))}
    records = {str(d.pk): d for d in CatalogDelivery.objects.using(using).filter(
        pk__in=ids, module__programme_id=programme, group__cohort__programme_id=programme
    ).select_related('module', 'group__cohort__programme').only(
        'id','module_id','module_revision_id','group_id','local_tutor_id','staff_assignment_revision','archived_at',
        'module__id','module__archived_at','module__source_status',
        'group__id','group__cohort_id','group__archived_at','group__source_status',
        'group__cohort__id','group__cohort__programme_id','group__cohort__archived_at','group__cohort__source_status',
        'group__cohort__programme__id','group__cohort__programme__archived_at','group__cohort__programme__status')}
    older_pins = {uuid(d.get('revisionId')) for d in selected if d['id'] in records and str(records[d['id']].module_revision_id) != d.get('revisionId')}
    pins = {str(r): str(m) for r, m in CatalogModuleRevision.objects.using(using).filter(pk__in=older_pins).values_list('id', 'module_id')}
    group = None
    if academic.get('confirmedProgrammeId') in MARKETING:
        cohort = uuid((academic.get('homeCohort') or {}).get('id'))
        groups = list(CatalogGroup.objects.using(using).filter(cohort_id=cohort, cohort__programme_id=programme)
                      .select_related('cohort__programme').only(
                          'id','name','external_id','cohort_id','local_skills_coach_id','staff_assignment_revision','archived_at','source_status',
                          'cohort__id','cohort__programme_id','cohort__archived_at','cohort__source_status',
                          'cohort__programme__id','cohort__programme__external_id','cohort__programme__archived_at','cohort__programme__status')) if cohort else []
        allocations = list(CohortGroupAllocation.objects.using(using).filter(
            learner_id=learner_id, learner_kind=kind, status='assigned',
            pool__cohort_id__in=[str(cohort), (academic.get('homeCohort') or {}).get('externalId') or str(cohort)]
        ).values_list('group_id', flat=True)) if cohort else []
        profiles = profiles if profiles is not None else list(LearnerProfile.objects.using(using).filter(enrolment_id=learner_id)
                        .values('group_id', 'cohort_id', 'programme_id'))
        identities = [a for a in allocations if a]
        if len(profiles) > 1:
            identities.append('ambiguous-profile')
        if len(profiles) == 1 and profiles[0]['group_id']:
            profile = profiles[0]
            programme_ids = {None, '', str(programme), groups[0].cohort.programme.external_id if groups else ''}
            if profile['programme_id'] not in programme_ids or profile['cohort_id'] not in {None, '', str(cohort), (academic.get('homeCohort') or {}).get('externalId')}:
                identities.append('conflicting-cohort')
            else:
                identities.append(profile['group_id'])
        matches = []
        for identity in identities:
            found = [g for g in groups if str(identity) in {str(g.pk), g.external_id}]
            matches.append(found[0] if len(found) == 1 else None)
        # Legacy placement labels are exact, cohort-scoped and never a default.
        if not identities and academic.get('learnerGroup'):
            matches = [g for g in groups if g.name == academic['learnerGroup']]
        # Before Finish there may be no membership record yet. A single active
        # group in the verified HOME cohort identifies its support owner without
        # allocating a learner or bypassing roster/capacity/admission checks.
        # Never infer this from selected teaching deliveries (which may all be
        # alternatives), or replace a conflicting/stale explicit placement.
        if not identities and not academic.get('learnerGroup'):
            candidates = [g for g in groups if not staff_assignments.unavailable(g)]
            if len(candidates) == 1:
                matches = candidates
        if matches and all(g is not None for g in matches) and len({g.pk for g in matches}) == 1:
            group = matches[0]
        else:
            result['group'] = unresolved('group_unresolved', 'The learner\'s actual group membership is missing or inconsistent.')
    tutors = staff_assignments.directory('tutor', using, identities={d.local_tutor_id for d in records.values() if d.local_tutor_id})
    coaches = staff_assignments.directory('coach', using, identities={group.local_skills_coach_id} if group and group.local_skills_coach_id else set())
    people = {'tutor': {r['id']: r for r in tutors}, 'coach': {r['id']: r for r in coaches}}

    def assigned(record, role):
        identity = record.local_tutor_id if role == 'tutor' else record.local_skills_coach_id
        source = {'role': role, 'groupId': str(record.group_id if role == 'tutor' else record.pk),
                  'deliveryId': str(record.pk) if role == 'tutor' else None,
                  'assignmentRevision': record.staff_assignment_revision}
        if staff_assignments.unavailable(record):
            return unresolved('assignment_unavailable', 'The assigned curriculum record is inactive.', **source)
        person = people[role].get(str(identity))
        if not person or not person['eligible']:
            return unresolved('staff_ineligible' if identity else 'staff_missing',
                              (person or {}).get('issue') or 'An eligible local staff assignment is required.', **source)
        return {'version': VERSION, 'status': 'resolved', 'staffUuid': str(identity),
                'name': person['name'], 'email': person['email'], **source}

    if group:
        result['group'] = assigned(group, 'coach')
    for d in selected:
        record = records.get(d['id'])
        valid_pin = record and (str(record.module_revision_id) == d.get('revisionId') or
                               academic.get('status') == 'approved' and pins.get(d.get('revisionId')) == str(record.module_id))
        if not record or str(record.group_id) != d.get('groupId') or not valid_pin:
            owner = unresolved('delivery_changed', 'The exact selected delivery and pinned curriculum must be verified.')
        else:
            owner = assigned(record, 'tutor')
        result['deliveries'][d['id']] = owner
    return result


def resolve(academic, context, requirement, day):
    if academic.get('confirmedProgrammeId') in MARKETING:
        return deepcopy(context.get('group') or unresolved('group_unresolved', 'Actual group membership must be verified.'))
    if academic.get('confirmedProgrammeId') not in PROJECT:
        return unresolved('programme_unresolved', 'A supported confirmed programme is required.')
    if requirement['type'] == 'progress':
        selected = [d for d in [*academic.get('deliveries', []), *academic.get('contingentDeliveries', [])]
                    if d['id'] == requirement.get('deliveryId') and d['academicModuleId'] == requirement.get('moduleId')]
    else:
        selected = [d for d in academic.get('deliveries', []) if d['start'] <= day <= d['end']]
    # Do not select the first overlapping module or carry a Tutor across a gap.
    unique = {d['id']: d for d in selected}
    if len(unique) != 1:
        return unresolved('delivery_overlap' if unique else 'delivery_gap',
                          'Exactly one applicable selected module delivery is required on this meeting date.')
    delivery = next(iter(unique.values()))
    owner = deepcopy(context['deliveries'].get(delivery['id']) or
                     unresolved('delivery_unresolved', 'The exact selected module delivery must be verified.'))
    owner.update(deliveryId=delivery['id'], groupId=delivery.get('groupId'), revisionId=delivery.get('revisionId'))
    return owner


def annotate(requirements, academic, context):
    for item in requirements:
        item['ownershipByDate'] = {day: resolve(academic, context, item, day) for day in item['dates']}
        # No learner/global coach fallback. MCM ownership can vary by actual date.
        item['organiser'] = {}
        if item['type'] == 'progress' and item['dates']:
            owner = item['ownershipByDate'][item['dates'][0]]
            if owner['status'] == 'resolved':
                item['organiser'] = {k: owner.get(k) for k in ('staffUuid', 'name', 'email', 'role')}


def at(requirement, day):
    return deepcopy(requirement.get('ownershipByDate', {}).get(day) or
                    unresolved('ownership_unavailable', 'Responsible staff ownership has not been resolved.'))


def attach(preferences, required):
    by_id = {r['id']: r for r in required}
    for key, value in preferences.items():
        if key in by_id and value.get('date') and not value.get('externalEventId') and value.get('status') not in ('confirmed', 'historical', 'cancelled'):
            value['ownership'] = at(by_id[key], value['date'])
            value.get('requirement', {}).pop('ownershipByDate', None)
    return preferences


def held_ids(calendar, now, using='default'):
    """Only this learner's live commitments; never scan other learners."""
    if calendar is None:
        return set()
    from .models import MeetingReservation
    from django.db import connections
    from django.db.migrations.recorder import MigrationRecorder
    held = set()
    ready = MigrationRecorder(connections[using]).migration_qs.filter(app='personal_calendar', name='0005_meeting_reservations').exists()
    reservations = MeetingReservation.objects.using(using).filter(calendar_id=calendar.pk, learner_id=calendar.learner_id).filter(
        Q(status='confirmed_internally') | Q(status='temporarily_reserved', expires_at__gt=now)
    ).values_list('occurrence_ids', flat=True) if ready else []
    for ids in reservations:
        held.update(ids)
    if TrainingPlanDocument.objects.using(using).filter(
        learner_kind=calendar.learner_kind, learner_id=calendar.learner_id, status='active'
    ).exists():
        # Issued legacy documents may lack occurrence IDs. Preserve ownership of
        # their saved schedule until the existing revision workflow reviews it.
        held.add('*')
    return held


def reconcile(preferences, persisted, required, held, now):
    before = {k: deepcopy(v.get('ownership')) for k, v in persisted.items()}
    attach(preferences, required)
    issues = []
    definitions = {r['id']: r for r in required}
    for key, value in preferences.items():
        desired = value.get('ownership')
        old = persisted.get(key, {})
        frozen = ('*' in held or old.get('occurrenceId') in held or old.get('externalEventId')
                  or old.get('status') in ('confirmed', 'historical', 'cancelled')
                  or old.get('start') and datetime.fromisoformat(old['start']) <= now)
        # Protected records are still compared with today's assignment, without
        # replacing the snapshot that their booking/document/reservation used.
        definition = definitions.get(key)
        if definition and value.get('date'):
            desired = at(definition, value['date'])
        changed = before.get(key) != desired
        if frozen:
            if before.get(key) is not None:
                value['ownership'] = before[key]
            else:
                value.pop('ownership', None)
            if value.get('requirement') is not None:
                value['requirement']['organiser'] = deepcopy((old.get('requirement') or {}).get('organiser') or {})
            if definition is None and old.get('start') and datetime.fromisoformat(old['start']) > now:
                issues.append({'requirementId': key, 'code': 'ownership_commitment_academic_review',
                               'message': 'This future commitment is outside the current academic requirements; review it without transferring ownership.',
                               'protected': True})
        if desired and (desired['status'] != 'resolved' or frozen and changed or before.get(key) is not None and changed):
            code = 'ownership_commitment_review' if frozen and changed else 'ownership_changed' if desired['status'] == 'resolved' else desired.get('code', 'ownership_unresolved')
            issue = {'requirementId': key, 'code': code,
                     'message': 'Staff ownership changed or is unavailable; review the existing commitment without transferring it.' if frozen and changed else
                                'The responsible staff assignment changed; this provisional schedule is being revalidated.' if code == 'ownership_changed' else desired.get('message', ''),
                     'protected': bool(frozen)}
            issues.append(issue)
    return issues


class LocalStaffResources:
    """Future reservation adapter; calendar availability is deliberately absent."""
    def resources(self, occurrence):
        owner = occurrence.metadata.get('ownership') or {}
        if owner.get('status') != 'resolved' or not uuid(owner.get('staffUuid')):
            raise ValueError('Responsible staff ownership must be resolved before reserving this meeting.')
        return ('staff:' + owner['staffUuid'],)

    def confirmed_intervals(self, keys, window_start, window_end):
        # Existing reserved/confirmed leases are checked by the indexed resource
        # query. Outlook/Teams availability is outside this ownership phase.
        return ()
