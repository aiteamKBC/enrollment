"""Enrolment-owned catalogue cohort and group allocation.

The existing capacity pool and allocation row remain the sole seat ledger.  All
writes use the default Enrolment connection; LMS is never queried or written.
"""
import json
import re
from datetime import date
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from learner_api.models import EnrolmentUser, LearnerProfile
from .catalog_models import CatalogCohort, CatalogDelivery, CatalogGroup
from .models import Assessment, CohortGroupAllocation, CohortGroupAllocationEvent, CohortGroupPool
from .enrolment_catalogue import cohort_for, programme_for
from .programme_assignment import assignment_database


class AllocationError(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _fail(code, message):
    raise AllocationError(code, message)


def _group_key(group, pool):
    # Old verified pools use LMS source ids; new catalogue pools use local UUIDs.
    if pool and group.external_id and pool.cohort_id == group.cohort.external_id:
        return group.external_id
    return str(group.pk)


def _pool(cohort, *, using='default'):
    programme = cohort.programme
    legacy = None
    if programme.external_id and cohort.external_id:
        legacy = CohortGroupPool.objects.using(using).select_for_update().filter(
            programme_id=programme.external_id, cohort_id=cohort.external_id,
        ).first()
    if legacy:
        return legacy
    # The programme/cohort keys are stable catalogue UUIDs, never labels.
    pool, _ = CohortGroupPool.objects.using(using).get_or_create(
        programme_id=str(programme.pk), cohort_id=str(cohort.pk),
    )
    return CohortGroupPool.objects.using(using).select_for_update().get(pk=pool.pk)


def _groups(cohort, *, using='default'):
    return list(CatalogGroup.objects.using(using).filter(
        cohort=cohort, archived_at__isnull=True,
    ).select_related('cohort').order_by('id'))


def _derived_roster_issue(pool, group, *, using='default'):
    """A missing baseline is safe only when no historical placement is hidden."""
    if (group.occupancy_verified_at is not None or group.occupancy_verification_evidence.strip()
            or group.occupancy_verified_members is not None):
        return 'Review the saved group membership baseline.'
    if pool and pool.verified_members is not None:
        return 'Review the historical cohort membership baseline.'
    if _profile_candidates(group, using=using).filter(enrolment_id__isnull=True).exists():
        return 'Review learner profiles without a linked enrolment.'
    identifiers = {str(group.pk), *([group.external_id] if group.external_id else [])}
    assigned = CohortGroupAllocation.objects.using(using).filter(
        group_id__in=identifiers, status='assigned')
    if pool:
        if assigned.exclude(pool=pool).exists() or assigned.filter(pool=pool).exclude(
                group_id=_group_key(group, pool)).exists():
            return 'Review allocations with conflicting group identities.'
    elif assigned.exists():
        return 'Review allocations without a matching cohort pool.'
    return ''


def _roster(pool, groups, *, using='default'):
    # The legacy cohort-wide pool roster belongs to the retained PCP reader.
    # Catalogue allocation keeps its own per-group baseline so activation of
    # one future group cannot rewrite or invalidate a historical pool roster.
    roster = {}
    for group in groups:
        members = group.occupancy_verified_members
        if (group.occupancy_verified_at is None or not group.occupancy_verification_evidence.strip()
                or not isinstance(members, list)
                or any(type(pk) is not int or pk <= 0 for pk in members)
                or len(members) != len(set(members))):
            continue
        roster[_group_key(group, pool)] = members
    duplicates = set()
    owners = {}
    for key, members in roster.items():
        for learner_id in members:
            if learner_id in owners:
                duplicates.update((key, owners[learner_id]))
            else:
                owners[learner_id] = key
    roster = {key: members for key, members in roster.items() if key not in duplicates}
    for group in groups:
        key = _group_key(group, pool)
        if key not in roster and not _derived_roster_issue(pool, group, using=using):
            # Confirmed ledger rows are added by _occupied. An empty baseline is
            # derived only after checking historical and unlinked placements.
            roster[key] = []
    return roster


def _profile_candidates(group, *, using='default'):
    programme_ids = [str(group.cohort.programme_id)] + (
        [group.cohort.programme.external_id] if group.cohort.programme.external_id else [])
    cohort_ids = [str(group.cohort_id)] + (
        [group.cohort.external_id] if group.cohort.external_id else [])
    group_ids = [str(group.pk)] + ([group.external_id] if group.external_id else [])
    return LearnerProfile.objects.using(using).filter(
        Q(programme_id__in=programme_ids, cohort_id__in=cohort_ids, group_id__in=group_ids)
        | Q(programme__iexact=group.cohort.programme.name,
            cohort__iexact=group.cohort.name, group_name__iexact=group.name),
    )


def _membership_candidates(group, *, using='default'):
    """Existing placements visible through stable IDs or profile/account labels."""
    accounts = set(EnrolmentUser.all_learners.using(using).filter(
        programme__iexact=group.cohort.programme.name,
        cohort__iexact=group.cohort.name, group__iexact=group.name,
    ).values_list('pk', flat=True))
    profiles = set(_profile_candidates(group, using=using).exclude(
        enrolment_id__isnull=True,
    ).values_list('enrolment_id', flat=True))
    return accounts | profiles


def _occupied(pool, group, roster, *, using='default'):
    key = _group_key(group, pool)
    current = {learner_id: (pool_id, group_id, seat, status) for learner_id, pool_id, group_id, seat, status in
               CohortGroupAllocation.objects.using(using).filter(
                   Q(pool=pool) | Q(learner_id__in=roster[key]),
               ).values_list('learner_id', 'pool_id', 'group_id', 'seat', 'status')}
    baseline = {learner_id for learner_id in roster[key]
                if learner_id not in current or current[learner_id][0] == pool.pk
                and current[learner_id][1] == key and current[learner_id][3] == 'assigned'}
    seats = [(learner_id, seat) for learner_id, (pool_id, group_id, seat, status) in current.items()
             if pool_id == pool.pk and group_id == key and status == 'assigned']
    members = baseline | {learner_id for learner_id, _ in seats}
    # A staff placement made before ledger cutover must not disappear from the
    # capacity count merely because the pool was certified earlier.
    visible = _membership_candidates(group, using=using)
    if not visible <= members:
        _fail('memberships_unverified', 'Group occupancy changed after verification. Reconcile memberships before allocating.')
    taken = {seat for _, seat in seats if seat is not None}
    # Historical verified members reserve the lowest positions. Their stable
    # learner ids are unioned with ledger ids, so a mirrored learner counts once.
    taken.update(range(1, len(baseline) + 1))
    return members, taken


def _offerings(group, *, using='default'):
    deliveries = list(CatalogDelivery.objects.using(using).filter(
        group=group, archived_at__isnull=True, module__archived_at__isnull=True,
    ).select_related('module_revision', 'module').order_by('start_date', 'id'))
    if not deliveries or any(d.module_revision.module_id != d.module_id for d in deliveries):
        return None
    return [dict(deliveryId=str(d.pk), moduleId=str(d.module_id),
                 revisionId=str(d.module_revision_id), groupId=str(group.pk),
                 startDate=d.start_date.isoformat(), endDate=d.end_date.isoformat())
            for d in deliveries]


def _curriculum_signature(group, *, using='default', include_dates=False):
    if group is None:
        return None
    deliveries = CatalogDelivery.objects.using(using).filter(
        group=group, archived_at__isnull=True, module__archived_at__isnull=True,
    ).select_related('module_revision').only(
        'id','module_id','module_revision_id','start_date','end_date_override',
        'module_revision__id','module_revision__name','module_revision__weeks','module_revision__ksbs',
        'module_revision__weekly_topics','module_revision__source_curriculum')
    modules = {}
    for delivery in deliveries:
        revision = delivery.module_revision
        item = {
            'module': str(delivery.module_id),
            'name': revision.name, 'weeks': revision.weeks,
            'ksbs': revision.ksbs, 'weeklyTopics': revision.weekly_topics,
            'sourceCurriculum': revision.source_curriculum,
        }
        if include_dates:
            item.update(startDate=delivery.start_date.isoformat(), endDate=delivery.end_date.isoformat())
        signature = json.dumps(item, sort_keys=True, default=str)
        key = str(delivery.module_id)
        if key in modules and modules[key] != signature:
            return None
        modules[key] = signature
    if not modules:
        return None
    return tuple(sorted(modules.values()))


def _cohort_academic_signature(cohort, *, using='default'):
    """Delivery dates differ by group; academic modules must not."""
    signatures = set()
    for group in _groups(cohort, using=using):
        if group.source_status.casefold() in {'cancelled', 'deleted', 'archived'}:
            continue
        signature = _curriculum_signature(group, using=using)
        if signature is None:
            _fail('catalogue_curriculum_inconsistent', 'A cohort group has no verified module curriculum.')
        signatures.add(signature)
    if len(signatures) != 1:
        _fail('catalogue_curriculum_inconsistent', 'Cohort groups have different academic curricula. Correct Programme Structure before allocation.')
    return next(iter(signatures))


def _material_context(cohort, group, *, using='default'):
    return {
        'cohortId': str(cohort.pk), 'groupId': str(group.pk) if group else None,
        'cohortStartDate': cohort.start_date.isoformat(),
        'trainingEndDate': cohort.effective_training_end_date.isoformat(),
        'curriculum': _curriculum_signature(group, using=using, include_dates=True),
    }


def _flag_material_change(row, before_cohort, before_group, after_cohort, after_group, *, reason, using='default'):
    if row is None or before_cohort is None or after_cohort is None:
        return
    if before_cohort.pk == after_cohort.pk:
        return  # A group timetable change is not an academic curriculum review.
    before = _material_context(before_cohort, before_group, using=using)
    after = _material_context(after_cohort, after_group, using=using)
    differences = [key for key in ('cohortStartDate', 'trainingEndDate', 'curriculum')
                   if before[key] != after[key]]
    if not differences:
        return
    marker = {'status': 'review_required', 'reason': reason,
              'changedFields': differences, 'before': {k: v for k, v in before.items() if k != 'curriculum'},
              'after': {k: v for k, v in after.items() if k != 'curriculum'},
              'at': timezone.now().isoformat()}
    review = dict(row.review or {})
    review['curriculumChangeReview'] = marker
    row.review = review
    row.history = [*(row.history or []), {'action': 'CURRICULUM_CHANGE_REVIEW_REQUIRED', **marker}]
    row.save(using=using, update_fields=['review', 'history'])


def resolve_curriculum_group(cohort, learner_id, *, using='default', profile_group_id=None):
    """Return an assigned, common, or approved reference pinned curriculum."""
    groups = _groups(cohort, using=using)
    allocated = CohortGroupAllocation.objects.using(using).filter(
        learner_id=learner_id, status='assigned',
    ).select_related('pool').first()
    if allocated and allocated.pool.cohort_id in {str(cohort.pk), cohort.external_id}:
        matches = [group for group in groups if allocated.group_id in {str(group.pk), group.external_id}]
        if len(matches) == 1:
            return matches[0], 'assigned'
    if profile_group_id is None:
        profile_group_id = LearnerProfile.objects.using(using).filter(
            enrolment_id=learner_id).values_list('group_id', flat=True).first()
    if profile_group_id:
        matches = [group for group in groups if str(profile_group_id) in {str(group.pk), group.external_id}]
        if len(matches) == 1:
            return matches[0], 'existing_membership'
    current = [group for group in groups if group.source_status.casefold() not in
               {'cancelled', 'deleted', 'archived'}]
    if len(current) == 1:
        return current[0], 'common'
    eligible = [group for group in current if _offerings(group, using=using) is not None]
    signatures = {}
    for group in eligible:
        signature = _curriculum_signature(group, using=using)
        if signature:
            signatures[str(group.pk)] = signature
    if signatures and len(signatures) == len(eligible) and len(set(signatures.values())) == 1:
        return sorted(eligible, key=_priority)[0], 'common'
    if cohort.reference_group_id:
        matches = [group for group in eligible if group.pk == cohort.reference_group_id]
        if len(matches) == 1 and signatures.get(str(matches[0].pk)):
            return matches[0], 'reference'
    return None, 'curriculum_reference_required'


def curriculum_reference_options(cohort, *, using='default'):
    """Show a reference choice only for genuinely differing pinned curricula."""
    groups = [group for group in _groups(cohort, using=using)
              if group.source_status.casefold() not in {'cancelled', 'deleted', 'archived'}
              and _offerings(group, using=using) is not None]
    signatures = {str(group.pk): _curriculum_signature(group, using=using) for group in groups}
    return {'referenceRequired': len(set(signatures.values())) > 1,
            'eligibleGroupIds': list(signatures)}


def _priority(group):
    number = re.match(r'\s*(?:G|Group\s*)([1-9][0-9]*)\b', group.name, re.I)
    return (int(number.group(1)) if number else 10**9, group.name.casefold(), str(group.pk))


def _state(allocation):
    if allocation is None:
        return {}
    return dict(status=allocation.status, programmeId=allocation.pool.programme_id,
                cohortId=allocation.pool.cohort_id, groupId=allocation.group_id or None,
                groupName=allocation.group_name or None, seat=allocation.seat,
                offerings=allocation.offerings)


def _write_state(row, source, pool, status, group=None, seat=None, offerings=None,
                 *, actor, reason='', using='default'):
    allocation = CohortGroupAllocation.objects.using(using).select_for_update().filter(learner_id=source.pk).first()
    before = _state(allocation)
    key = _group_key(group, pool) if group else ''
    if allocation is not None and (allocation.pool_id, allocation.status, allocation.group_id, allocation.seat) == (
            pool.pk, status, key, seat):
        return allocation
    values = dict(pool=pool, learner_kind=source.learner_type or 'apprenticeship', status=status,
                  group_id=key, group_name=group.name if group else '', seat=seat,
                  pathway=row.pathway if row else '', academic_ids=[], offerings=offerings or [],
                  configuration_version=row.modules_configuration_version or 0 if row else 0,
                  selection_revision=row.modules_revision if row else 0)
    if allocation is None:
        allocation = CohortGroupAllocation.objects.using(using).create(
            learner_id=source.pk, managed_by_auto_allocation=True, **values,
        )
    else:
        for field, value in values.items():
            setattr(allocation, field, value)
        allocation.save(using=using)
    CohortGroupAllocationEvent.objects.using(using).create(
        allocation=allocation, event_type=status, actor=actor, reason=reason,
        before=before, after=_state(allocation),
    )
    return allocation


def _profile(source, cohort, group=None, *, using='default'):
    profiles = list(LearnerProfile.objects.using(using).filter(enrolment_id=source.pk)[:2])
    if len(profiles) > 1:
        _fail('profile_ambiguous', 'Multiple learner profiles need administrator review.')
    if not profiles:
        return
    profile = profiles[0]
    changes = {}
    for field, value in dict(programme=cohort.programme.name, programme_id=str(cohort.programme_id),
                             cohort=cohort.name, cohort_id=str(cohort.pk),
                             group_name=group.name if group else '', group_id=str(group.pk) if group else None).items():
        if getattr(profile, field) != value:
            changes[field] = value
    if changes:
        for field, value in changes.items():
            setattr(profile, field, value)
        profile.save(using=using, update_fields=[*changes, 'updated_at'])


def _review(row, status, cohort, *, using='default', reason=''):
    if row is None:
        return
    review = dict(row.review or {})
    placement = dict(review.get('programmeAssignment') or {})
    if cohort:
        placement.update(cohortId=str(cohort.pk), cohortName=cohort.name,
                         cohortSource='programme_catalogue')
        review['programmeAssignment'] = placement
    review['allocationStatus'] = dict(status=status, reason=reason, at=timezone.now().isoformat(),
                                      cohortId=str(cohort.pk) if cohort else None)
    row.review = review
    row.history = [*(row.history or []), {'action': 'ALLOCATION_STATUS', **review['allocationStatus']}]
    row.save(using=using, update_fields=['review', 'history'])


def _selected_cohort(row, source, *, using='default'):
    definition = next((p for p in row.configuration.get('programmes', [])
                       if p['id'] == row.selected_programme), None)
    programme = programme_for(definition, using) if definition else None
    if programme is None or not row.confirmed_at or not row.selection_confirmed_at:
        return None, None
    if source.programme and source.programme.casefold() != programme.name.casefold():
        return programme, None
    reference = (row.review or {}).get('programmeAssignment') or {}
    candidates = CatalogCohort.objects.using(using).filter(programme=programme, archived_at__isnull=True)
    cohort = candidates.filter(pk=reference['cohortId']).first() if reference.get('cohortId') else None
    if cohort and source.cohort and source.cohort.casefold() != cohort.name.casefold():
        cohort = None
    if cohort is None and source.cohort:
        names = list(candidates.filter(name__iexact=source.cohort)[:2])
        cohort = names[0] if len(names) == 1 else None
    return programme, cohort


def _next_cohort(programme, today, *, using='default'):
    candidates = list(CatalogCohort.objects.using(using).filter(
        programme=programme, archived_at__isnull=True, start_date__gt=today,
    ).order_by('start_date', 'id'))
    eligible = [cohort for cohort in candidates if any(
        group.allocation_enabled and group.accept_new_learners
        and group.source_status.casefold() not in {'cancelled', 'deleted', 'archived'}
        and _offerings(group, using=using) is not None
        for group in _groups(cohort, using=using)
    ) and cohort.source_status.casefold() not in {'cancelled', 'deleted', 'archived', 'inactive'}]
    if len(eligible) > 1 and eligible[0].start_date == eligible[1].start_date:
        return None
    return eligible[0] if eligible else None


def _assign(row, source, cohort, *, actor, reason='', requested_group=None, auto=True, using='default'):
    pool = _pool(cohort, using=using)
    groups = _groups(cohort, using=using)
    # Lock every candidate in a stable order, including settings edits. Manual
    # and automatic writers use the same order and the same connection.
    locked = list(CatalogGroup.objects.using(using).select_for_update().filter(
        pk__in=[g.pk for g in groups],
    ).select_related('cohort').order_by('pk'))
    groups = sorted(locked, key=_priority)
    roster = _roster(pool, groups, using=using)
    candidates = [g for g in groups if (not auto or g.allocation_enabled and g.accept_new_learners)
                  and g.source_status.casefold() not in {'cancelled', 'deleted', 'archived'}
                  and _group_key(g, pool) in roster]
    if auto and requested_group is None:
        # Prefer a home group with the coach selected before final allocation;
        # all normal occupancy, capacity and curriculum checks still run below.
        from .models import LearnerCoachAssignment
        coach = LearnerCoachAssignment.objects.using(using).filter(
            learner_id=source.pk, mode__in=['provisional', 'individual'],
            staff__isnull=False).values_list('staff_id', flat=True).first()
        if coach:
            candidates.sort(key=lambda group: (group.local_skills_coach_id != coach, _priority(group)))
    if requested_group is not None:
        candidates = [g for g in candidates if g.pk == requested_group.pk]
        if not candidates:
            _fail('group_ineligible', 'Resolve this group’s placements before assigning a learner.')
    any_schedule = False
    for group in candidates:
        offerings = _offerings(group, using=using)
        if offerings is None:
            if requested_group is not None:
                _fail('group_schedule_unavailable', 'The selected group has no complete pinned curriculum.')
            continue
        any_schedule = True
        try:
            members, taken = _occupied(pool, group, roster, using=using)
        except AllocationError:
            if requested_group is not None:
                raise
            allocation = _write_state(row, source, pool, 'review_required', actor=actor,
                                      reason='Occupancy changed after verification.', using=using)
            _review(row, 'review_required', cohort, using=using, reason='memberships_unverified')
            return allocation
        if source.pk in members:
            # Existing membership is deliberately outside the forward-only
            # ledger; never mirror or move a historical learner here.
            if requested_group is not None:
                _fail('existing_membership', 'Existing group membership is protected from this workflow.')
            allocation = _write_state(row, source, pool, 'review_required', actor=actor,
                                      reason='Existing membership is protected.', using=using)
            _review(row, 'review_required', cohort, using=using, reason='existing_membership')
            return allocation
        from .approved_plan import capacity_load
        if capacity_load(group, members, using) >= group.maximum_capacity:
            continue
        seat = next(i for i in range(1, group.maximum_capacity + 1) if i not in taken)
        allocation = _write_state(row, source, pool, 'assigned', group, seat, offerings,
                                  actor=actor, reason=reason, using=using)
        source.group = group.name
        source.save(using=using, update_fields=['group'])
        _profile(source, cohort, group, using=using)
        from learner_api.coach_assignment_state import sync_after_allocation
        sync_after_allocation(source, group, actor=actor, using=using)
        _review(row, 'assigned', cohort, using=using)
        return allocation
    configured = [group for group in groups if roster is not None
                  and _group_key(group, pool) in roster
                  and _offerings(group, using=using) is not None
                  and group.source_status.casefold() not in {'cancelled', 'deleted', 'archived'}]
    status = 'awaiting_group' if (candidates and any_schedule) or configured else 'review_required'
    if requested_group is not None:
        _fail('capacity_unavailable', 'The selected group has no available seat.')
    reason_code = 'groups_full_or_closed' if status == 'awaiting_group' else 'group_schedule_unavailable'
    allocation = _write_state(row, source, pool, status, actor=actor,
                              reason=reason_code, using=using)
    _review(row, status, cohort, using=using, reason=reason_code)
    return allocation


@transaction.atomic(using='default')
def submit_onboarding(learner_id, *, today=None):
    """Submit for assessor review without consuming a confirmed group seat."""
    row = Assessment.objects.using('default').select_for_update().filter(learner_id=learner_id).first()
    if row is not None:
        assignment_database(row)
    source = EnrolmentUser.all_learners.using('default').select_for_update().get(pk=learner_id)
    existing = CohortGroupAllocation.objects.using('default').select_for_update().filter(learner_id=learner_id).first()
    if str(source.onboarding_status or '').casefold() in {'submitted', 'completed'}:
        return existing
    if row is None:
        _fail('suitability_missing', 'Confirm Programme Suitability before finishing onboarding.')
    programme, cohort = _selected_cohort(row, source)
    if programme is None or cohort is None:
        _review(row, 'review_required', None, reason='cohort_missing_or_ambiguous')
        return {'status': 'review_required', 'reason': 'cohort_missing_or_ambiguous'}
    if existing is not None and existing.status == 'assigned':
        return existing
    if str(source.group or '').strip() or LearnerProfile.objects.using('default').filter(
            enrolment_id=learner_id).exclude(group_id__isnull=True).exclude(group_id='').exists():
        _review(row, 'review_required', cohort, reason='existing_group_membership')
        return {'status': 'review_required', 'reason': 'existing_group_membership'}
    today = today or timezone.now().astimezone(ZoneInfo('Europe/London')).date()
    target, label = cohort_for(programme, today)
    if target is None or target.source_status.casefold() in {'cancelled', 'deleted', 'archived', 'inactive'}:
        _review(row, 'review_required', cohort, reason='current_intake_missing_or_ambiguous')
        return {'status': 'review_required', 'reason': 'current_intake_missing_or_ambiguous', 'target': label}
    if target.pk != cohort.pk:
        _cohort_academic_signature(target)
        old = {'cohortId': str(cohort.pk), 'cohortName': cohort.name}
        new = {'cohortId': str(target.pk), 'cohortName': target.name}
        source.cohort = target.name
        source.save(using='default', update_fields=['cohort'])
        _profile(source, target)
        _review(row, 'provisional', target, reason='intake_window_closed')
        marker = {'status': 'pending', 'reason': 'intake_window_closed', 'previous': old,
                  'current': new, 'assessmentDate': row.confirmed_at.astimezone(ZoneInfo('Europe/London')).date().isoformat(),
                  'finishDate': today.isoformat(), 'skillsRadarReviewed': False,
                  'yourModulesReviewed': False, 'at': timezone.now().isoformat()}
        row.review = {**(row.review or {}), 'cohortReview': marker}
        row.history = [*(row.history or []), {'action': 'PROVISIONAL_COHORT_CHANGED', **marker}]
        row.save(using='default', update_fields=['review', 'history'])
        return {**marker, 'status': 'cohort_changed'}
    marker = (row.review or {}).get('cohortReview') or {}
    if marker.get('status') == 'pending':
        return {**marker, 'status': 'cohort_review_required'}
    _cohort_academic_signature(cohort)
    from .learning_plan_storage import protected_plan
    if protected_plan(source, list(LearnerProfile.objects.using('default').filter(enrolment_id=source.pk))):
        from .wizard_finish import FinishModulesError
        raise FinishModulesError('An existing module plan needs admissions review before automatic group assignment.')
    from .your_modules_proposal import ProposalError, for_finish
    try:
        module_proposal = for_finish(learner_id)
    except ProposalError as exc:
        _fail('your_modules_review_required', str(exc))
    pool = _pool(cohort)
    allocation = _write_state(row, source, pool, 'awaiting_group',
                              actor='learner-onboarding', reason='Awaiting Suitability and RPL approval')
    _review(row, 'awaiting_group', cohort, reason='awaiting_suitability_rpl_approval')
    from .approved_plan import defer
    defer(row, source)
    source.onboarding_status = 'Submitted'
    source.save(using='default', update_fields=['onboarding_status'])
    row.refresh_from_db(using='default')
    row.review = {**(row.review or {}), 'learnerFinishCompleted': {
        'cohortId': str(cohort.pk), 'at': timezone.now().isoformat()}}
    if module_proposal:
        # Record the validated proposal independently of the official group plan.
        # Formal RPL decisions continue through their existing approval workflow.
        row.review['yourModulesProposal'] = {**module_proposal,
            'status': 'provisional', 'submittedAt': timezone.now().isoformat()}
    row.save(using='default', update_fields=['review'])
    from learner_api.coach_assignment_state import assign_provisional_after_submission
    assign_provisional_after_submission(source, cohort, row,
                                        actor='learner-onboarding', using='default')
    return allocation


@transaction.atomic(using='default')
def acknowledge_cohort_review(learner_id, step, cohort_id):
    """Acknowledge current, server-verified curriculum without changing answers."""
    fields = {'skillsRadar': 'skillsRadarReviewed', 'yourModules': 'yourModulesReviewed'}
    if step not in fields:
        _fail('invalid_review_step', 'Choose Skills Radar or Your Modules.')
    row = Assessment.objects.using('default').select_for_update().filter(
        learner_id=learner_id, learner_kind='apprenticeship').first()
    source = EnrolmentUser.all_learners.using('default').select_for_update().filter(pk=learner_id).first()
    marker = (row.review or {}).get('cohortReview') if row else None
    if (not source or not isinstance(marker, dict) or marker.get('status') != 'pending'
            or marker.get('current', {}).get('cohortId') != str(cohort_id)
            or str(source.onboarding_status or '').casefold() in {'submitted', 'completed'}):
        _fail('cohort_review_stale', 'Reload the current cohort before reviewing its curriculum.')
    cohort = CatalogCohort.objects.using('default').filter(pk=cohort_id, archived_at__isnull=True).first()
    if cohort is None or str(source.cohort or '') != cohort.name:
        _fail('cohort_review_stale', 'The saved cohort changed. Reload the wizard.')
    _cohort_academic_signature(cohort)
    if step == 'skillsRadar':
        from enrolment_api.skills_radar.module_impact import learner_module_impact
        impact = learner_module_impact('apprenticeship', learner_id)
        if (impact.get('status') != 'ready' or impact.get('cohortId') != str(cohort.pk)
                or not impact.get('modules') or any(item.get('status') != 'ready' for item in impact['modules'])
                or not impact.get('savedLevels')):
            _fail('skills_radar_review_incomplete', 'Save and review Skills Radar for the new cohort first.')
    else:
        from .your_modules import learner_data
        modules = learner_data('apprenticeship', learner_id)
        if modules.get('status') != 'ready' or modules.get('homeCohort', {}).get('id') != str(cohort.pk):
            _fail('your_modules_review_incomplete', 'Review Your Modules for the new cohort first.')
    marker = {**marker, fields[step]: True}
    if marker['skillsRadarReviewed'] and marker['yourModulesReviewed']:
        marker['status'] = 'reviewed'
    row.review = {**row.review, 'cohortReview': marker}
    row.history = [*(row.history or []), {'action': 'COHORT_CURRICULUM_REVIEWED',
                    'step': step, 'cohortId': str(cohort.pk), 'at': timezone.now().isoformat()}]
    row.save(using='default', update_fields=['review', 'history'])
    return marker


@transaction.atomic(using='default')
def manual_change(learner_id, cohort_id, group_id, *, actor, reason):
    if not reason or not reason.strip():
        _fail('reason_required', 'A reason is required for a manual placement change.')
    row = Assessment.objects.using('default').select_for_update().filter(learner_id=learner_id).first()
    source = EnrolmentUser.all_learners.using('default').select_for_update().get(pk=learner_id)
    existing = CohortGroupAllocation.objects.using('default').select_for_update().filter(learner_id=learner_id).first()
    if existing is not None and not existing.managed_by_auto_allocation:
        _fail('historical_assignment_protected', 'Existing assignments cannot be changed through the new allocation workflow.')
    review = row.review if row and isinstance(row.review, dict) else {}
    if (review.get('trainingPlanApproval') or {}).get('status') == 'approved':
        _fail('approved_plan_protected', 'Reconcile the approved Training Plan before changing its home placement.')
    awaiting_assessment = ((review.get('trainingPlanApproval') or {}).get('status') == 'awaiting_assessment'
                           and str(source.onboarding_status or '').casefold() in {'submitted', 'completed'})
    if existing is None and (review.get('allocationStatus') or {}).get('status') != 'review_required' and not awaiting_assessment:
        _fail('forward_only', 'Manual allocation is available after a new onboarding allocation review.')
    if existing is None and (str(source.group or '').strip() or LearnerProfile.objects.using('default').filter(
            enrolment_id=learner_id).exclude(group_id__isnull=True).exclude(group_id='').exists()):
        _fail('historical_assignment_protected', 'Existing group membership cannot be changed through the new allocation workflow.')
    programme, current = _selected_cohort(row, source) if row else (None, None)
    if programme is None:
        _fail('programme_unresolved', 'The learner programme needs administrator review.')
    if str(source.programme or '').casefold() != programme.name.casefold():
        _fail('programme_conflict', 'The saved learner programme differs from the confirmed selection.')
    cohort = CatalogCohort.objects.using('default').select_related('programme').filter(
        pk=cohort_id, programme=programme, archived_at__isnull=True,
    ).first()
    if cohort is None:
        _fail('cohort_incompatible', 'Choose a current cohort in the learner programme.')
    group = None
    if group_id:
        if awaiting_assessment and (existing is None or existing.status != 'assigned'):
            _fail('suitability_approval_required',
                  'Approve a suitable RPL report before assigning the final group seat.')
        group = CatalogGroup.objects.using('default').filter(
            pk=group_id, cohort=cohort, archived_at__isnull=True,
        ).first()
        if group is None:
            _fail('group_incompatible', 'Choose a current group in the selected cohort.')
    if existing and existing.status == 'assigned' and current and current.pk == cohort.pk:
        pool = _pool(cohort)
        if group and existing.pool_id == pool.pk and existing.group_id == _group_key(group, pool):
            return existing
    previous_group, _ = resolve_curriculum_group(current, learner_id) if current else (None, '')
    source.cohort = cohort.name
    source.group = ''
    source.save(using='default', update_fields=['cohort', 'group'])
    _profile(source, cohort)
    if group:
        allocation = _assign(row, source, cohort, actor=actor, reason=reason,
                             requested_group=group, auto=False)
        if allocation.status != 'assigned':
            _fail('manual_assignment_unavailable', 'The requested group could not be assigned.')
        if str(source.onboarding_status or '').casefold() in {'submitted', 'completed'}:
            from .wizard_finish import assign_home_modules
            assign_home_modules(learner_id, using='default', require_group=True, allow_reassignment=True)
        _flag_material_change(row, current, previous_group, cohort, group,
                              reason='manual_placement_change')
        return allocation
    if row and ((row.review or {}).get('wizardModulesAssignment') or {}).get('status') == 'CREATED':
        _fail('module_plan_review_required', 'Review the assigned module plan before removing the learner from a group.')
    pool = _pool(cohort)
    allocation = _write_state(row, source, pool, 'awaiting_group', actor=actor,
                              reason=reason)
    from learner_api.coach_assignment_state import sync_after_allocation
    sync_after_allocation(source, None, actor=actor, using='default')
    _review(row, 'awaiting_group', cohort, reason='manual_cohort_change')
    new_group, _ = resolve_curriculum_group(cohort, learner_id)
    _flag_material_change(row, current, previous_group, cohort, new_group,
                          reason='manual_cohort_change')
    return allocation


@transaction.atomic(using='default')
def release(learner_id, *, actor, reason):
    source = EnrolmentUser.all_learners.using('default').select_for_update().get(pk=learner_id)
    if str(source.programme_status or '').casefold() != 'withdrawn':
        _fail('withdrawal_required', 'Withdraw the learner before releasing their group seat.')
    allocation = CohortGroupAllocation.objects.using('default').select_for_update().filter(learner_id=learner_id).first()
    if allocation is None or not allocation.managed_by_auto_allocation:
        _fail('historical_assignment_protected', 'Only new-workflow assignments can be withdrawn here.')
    profiles = list(LearnerProfile.objects.using('default').select_for_update().filter(enrolment_id=learner_id)[:2])
    if len(profiles) > 1:
        _fail('profile_ambiguous', 'Multiple learner profiles need administrator review.')
    if allocation.status != 'withdrawn':
        row = Assessment.objects.using('default').filter(learner_id=learner_id).first()
        allocation = _write_state(row, source, allocation.pool, 'withdrawn',
                                  actor=actor, reason=reason)
        if row and (row.review or {}).get('trainingPlanApproval'):
            marker = row.review['trainingPlanApproval']
            row.review = {**row.review, 'trainingPlanApproval': {
                **marker, 'reservationsReleasedAt': timezone.now().isoformat()}}
            row.save(using='default', update_fields=['review'])
    if source.group:
        source.group = ''
        source.save(using='default', update_fields=['group'])
    if len(profiles) == 1:
        profile = profiles[0]
        profile.group_name, profile.group_id = '', None
        profile.save(using='default', update_fields=['group_name', 'group_id', 'updated_at'])
    return allocation


@transaction.atomic(using='default')
def withdraw(learner_id, *, actor, reason):
    if not reason or not reason.strip():
        _fail('reason_required', 'A withdrawal reason is required.')
    source = EnrolmentUser.all_learners.using('default').select_for_update().get(pk=learner_id)
    if str(source.programme_status or '').casefold() != 'withdrawn':
        source.programme_status = 'Withdrawn'
        source.save(using='default', update_fields=['programme_status'])
    return release(learner_id, actor=actor, reason=reason)


def allocation_payload(learner_id, *, using='default'):
    row = Assessment.objects.using(using).filter(learner_id=learner_id).only('review').first()
    review = row.review if row and isinstance(row.review, dict) else {}
    curriculum_review = review.get('curriculumChangeReview')
    plan_status = (review.get('trainingPlanApproval') or {}).get('status')
    allocation = CohortGroupAllocation.objects.using(using).select_related('pool').filter(learner_id=learner_id).first()
    if allocation is None:
        outcome = review.get('allocationStatus') or {}
        assignment = review.get('programmeAssignment') or {}
        return {'status': outcome.get('status') or 'not_allocated',
                'cohortId': assignment.get('cohortId'), 'groupId': None,
                'reason': outcome.get('reason'), 'curriculumChangeReview': curriculum_review,
                'planApprovalStatus': plan_status, 'history': []}
    events = list(allocation.events.using(using).order_by('-created_at', '-pk').values(
        'event_type', 'actor', 'reason', 'before', 'after', 'created_at')[:50])
    return {**_state(allocation), 'curriculumChangeReview': curriculum_review,
            'planApprovalStatus': plan_status, 'history': events}


def profile_placement(source, *, using='default'):
    """Current new-workflow placement for the learner board, without writes.

    Historical learners keep their existing Created_users/profile display path.
    A managed allocation ledger row takes precedence over those mirrors so a
    waiting, moved, or withdrawn learner cannot display a stale group name.
    """
    allocation = CohortGroupAllocation.objects.using(using).select_related('pool').filter(
        learner_id=source.pk, managed_by_auto_allocation=True,
    ).first()
    if allocation is not None:
        try:
            cohort_id = UUID(str(allocation.pool.cohort_id))
        except (TypeError, ValueError, AttributeError):
            cohort_id = None
        cohort = CatalogCohort.objects.using(using).filter(pk=cohort_id).first() if cohort_id else None
        if cohort is None:
            cohort = CatalogCohort.objects.using(using).filter(
                external_id=allocation.pool.cohort_id,
                programme__external_id=allocation.pool.programme_id,
            ).first()
        return {
            'status': allocation.status,
            'cohort': cohort.name if cohort else source.cohort or '',
            'group': allocation.group_name if allocation.status == 'assigned' else '',
        }
    if str(source.group or '').strip():
        return None
    row = Assessment.objects.using(using).filter(
        learner_id=source.pk, learner_kind='apprenticeship',
        confirmed_at__isnull=False, selection_confirmed_at__isnull=False,
    ).only('review').first()
    assignment = (row.review or {}).get('programmeAssignment') if row and isinstance(row.review, dict) else None
    if not isinstance(assignment, dict) or assignment.get('status') != 'APPLIED':
        return None
    try:
        cohort_id = UUID(str(assignment.get('cohortId')))
    except (TypeError, ValueError, AttributeError):
        return None
    cohort = CatalogCohort.objects.using(using).select_related('programme').filter(
        pk=cohort_id,
    ).first()
    if (cohort is None or str(source.programme or '').casefold() != cohort.programme.name.casefold()
            or str(source.cohort or '').casefold() != cohort.name.casefold()):
        return None
    status = ((row.review or {}).get('allocationStatus') or {}).get('status')
    if status not in {'provisional', 'review_required'}:
        return None
    if status == 'provisional' and str(source.onboarding_status or '').casefold() in {'submitted', 'completed'}:
        return None
    return {'status': status, 'cohort': cohort.name, 'group': ''}


def membership_report(cohort, *, using='default'):
    groups = _groups(cohort, using=using)
    pool = CohortGroupPool.objects.using(using).filter(
        programme_id=str(cohort.programme_id), cohort_id=str(cohort.pk),
    ).first()
    if pool is None and cohort.programme.external_id and cohort.external_id:
        pool = CohortGroupPool.objects.using(using).filter(
            programme_id=cohort.programme.external_id, cohort_id=cohort.external_id,
        ).first()
    roster = _roster(pool, groups, using=using)
    rows = []
    for group in groups:
        key = _group_key(group, pool) if pool else str(group.pk)
        visible = sorted(_membership_candidates(group, using=using))
        verified = (roster is not None and key in roster and group.occupancy_verified_at is not None
                    and bool(group.occupancy_verification_evidence.strip()))
        rows.append({'groupId': str(group.pk), 'rosterKey': key, 'groupName': group.name,
                     'namedMembershipCount': len(visible),
                     'unresolvedLearnerIds': [pk for pk in visible if not verified or pk not in roster[key]],
                     'verified': verified, 'allocationEnabled': group.allocation_enabled,
                     'verifiedMembers': roster[key] if verified else None,
                     'availability': group_availability(group, using=using)})
    return {'verified': any(row['verified'] for row in rows),
            'verifiedAt': max((group.occupancy_verified_at for group in groups
                               if group.occupancy_verified_at), default=None),
            'groups': rows}


def group_availability(group, *, using='default'):
    pool = CohortGroupPool.objects.using(using).filter(
        programme_id=str(group.cohort.programme_id), cohort_id=str(group.cohort_id),
    ).first()
    if pool is None and group.cohort.programme.external_id and group.cohort.external_id:
        pool = CohortGroupPool.objects.using(using).filter(
            programme_id=group.cohort.programme.external_id,
            cohort_id=group.cohort.external_id,
        ).first()
    groups = _groups(group.cohort, using=using)
    roster = _roster(pool, groups, using=using)
    if _group_key(group, pool) not in roster:
        return {'assigned': None, 'confirmedLearners': None, 'available': None,
                'status': _derived_roster_issue(pool, group, using=using) or 'Review existing group placements.',
                'maximumCapacity': group.maximum_capacity, 'acceptNewLearners': group.accept_new_learners,
                'allocationPriority': group.allocation_priority, 'allocationEnabled': group.allocation_enabled}
    try:
        if pool is None:
            if (group.occupancy_verified_members is not None or group.occupancy_verified_at is not None
                    or group.occupancy_verification_evidence.strip()
                    or _membership_candidates(group, using=using)):
                _fail('memberships_unverified', 'Existing placements need review.')
            members = set()
        else:
            members, _ = _occupied(pool, group, roster, using=using)
    except AllocationError:
        return {'assigned': None, 'confirmedLearners': None, 'available': None, 'status': 'Review existing group placements.',
                'maximumCapacity': group.maximum_capacity, 'acceptNewLearners': group.accept_new_learners,
                'allocationPriority': group.allocation_priority, 'allocationEnabled': group.allocation_enabled}
    from .approved_plan import capacity_load
    occupied = capacity_load(group, members, using)
    available = max(0, group.maximum_capacity - occupied)
    return {'assigned': occupied, 'confirmedLearners': len(members), 'available': available,
            'status': 'Inactive' if not group.allocation_enabled else
                      'Closed' if not group.accept_new_learners else 'Full' if available == 0 else 'Available',
            'maximumCapacity': group.maximum_capacity, 'acceptNewLearners': group.accept_new_learners,
            'allocationPriority': group.allocation_priority, 'allocationEnabled': group.allocation_enabled}


def has_active_assignments(group, *, using='default'):
    programme = group.cohort.programme
    if CohortGroupAllocation.objects.using(using).filter(
        pool__programme_id__in=[str(programme.pk), programme.external_id],
        pool__cohort_id__in=[str(group.cohort_id), group.cohort.external_id],
        group_id__in=[str(group.pk), group.external_id], status='assigned',
    ).exists():
        return True
    if _membership_candidates(group, using=using) or _profile_candidates(group, using=using).filter(
            enrolment_id__isnull=True).exists():
        return True
    return (group_availability(group, using=using)['assigned'] or 0) > 0


@transaction.atomic(using='default')
def configure_group(group_id, *, maximum_capacity, accept_new_learners):
    group = CatalogGroup.objects.using('default').select_related('cohort__programme').select_for_update().get(pk=group_id)
    if type(maximum_capacity) is not int or maximum_capacity < 1:
        _fail('invalid_capacity', 'Maximum capacity must be a positive whole number.')
    if type(accept_new_learners) is not bool:
        _fail('invalid_acceptance', 'Accept new learners must be true or false.')
    availability = group_availability(group)
    if accept_new_learners:
        if availability['available'] is None:
            _fail('memberships_unverified', 'Resolve this group’s placements before activating allocation.')
        if _offerings(group) is None:
            _fail('group_schedule_unavailable', 'Verify pinned module deliveries before activating allocation.')
    if availability['available'] is None:
        if maximum_capacity < group.maximum_capacity:
            _fail('memberships_unverified', 'Resolve this group’s placements before reducing capacity.')
    elif maximum_capacity < availability['assigned']:
        _fail('capacity_below_occupancy', 'Capacity cannot be below the occupied seat count.')
    group.maximum_capacity = maximum_capacity
    group.accept_new_learners = accept_new_learners
    group.allocation_enabled = accept_new_learners
    group.save(using='default', update_fields=[
        'maximum_capacity', 'accept_new_learners', 'allocation_enabled', 'updated_at',
    ])
    return group_availability(group)


@transaction.atomic(using='default')
def verify_memberships(cohort_id, members_by_group, *, actor, evidence):
    """Verify only selected groups; never backfill historical allocation rows."""
    cohort = CatalogCohort.objects.using('default').select_related('programme').select_for_update().get(pk=cohort_id)
    pool = _pool(cohort)
    groups = _groups(cohort)
    if not evidence or not evidence.strip():
        _fail('evidence_required', 'Record the authoritative roster evidence.')
    by_key = {_group_key(group, pool): group for group in groups}
    if not isinstance(members_by_group, dict) or not members_by_group or not set(members_by_group) <= set(by_key):
        _fail('roster_invalid', 'Choose at least one current group by its stable identity.')
    existing = _roster(pool, groups) or {}
    proposed = {**existing, **members_by_group}
    owners = {}
    unresolved = []
    for key, members in proposed.items():
        if not isinstance(members, list) or any(type(pk) is not int or pk <= 0 for pk in members):
            _fail('roster_invalid', 'Member identifiers must be positive Enrolment learner IDs.')
        for learner_id in members:
            if learner_id in owners:
                unresolved.append({'learnerId': learner_id, 'reason': 'duplicate_membership'})
                continue
            owners[learner_id] = key
    if unresolved:
        return {'verified': False, 'unresolved': unresolved}
    for key, members in members_by_group.items():
        group = by_key[key]
        for learner_id in members:
            if CohortGroupAllocation.objects.using('default').filter(
                    learner_id=learner_id, managed_by_auto_allocation=True).exists():
                unresolved.append({'learnerId': learner_id, 'reason': 'already_in_new_allocation_ledger'})
                continue
            account = EnrolmentUser.all_learners.using('default').filter(pk=learner_id).first()
            profiles = list(LearnerProfile.objects.using('default').filter(enrolment_id=learner_id)[:2])
            stable_group = str(profiles[0].group_id or '') if len(profiles) == 1 else ''
            stable_cohort = str(profiles[0].cohort_id or '') if len(profiles) == 1 else ''
            stable_programme = str(profiles[0].programme_id or '') if len(profiles) == 1 else ''
            if (account is None or not stable_group or stable_group not in {str(group.pk), str(group.external_id)}
                    or stable_cohort not in {str(cohort.pk), str(cohort.external_id)}
                    or stable_programme not in {str(cohort.programme_id), str(cohort.programme.external_id)}):
                unresolved.append({'learnerId': learner_id, 'reason': 'stable_group_identity_unresolved'})
    if unresolved:
        return {'verified': False, 'unresolved': unresolved}
    # Only the chosen group's existing occupancy is a prerequisite. A newly
    # created, genuinely empty group can verify [] without certifying siblings.
    for key in members_by_group:
        group = by_key[key]
        if _profile_candidates(group).filter(enrolment_id__isnull=True).exists():
            unresolved.append({'learnerId': None, 'reason': 'unlinked_profile_placement'})
        current = set(CohortGroupAllocation.objects.using('default').filter(
            pool=pool, group_id=key, status='assigned',
        ).values_list('learner_id', flat=True))
        for learner_id in _membership_candidates(group):
            if learner_id not in proposed[key] and learner_id not in current:
                unresolved.append({'learnerId': learner_id, 'reason': 'unreconciled_account_placement'})
    if unresolved:
        return {'verified': False, 'unresolved': unresolved}
    for key in members_by_group:
        group = by_key[key]
        CatalogGroup.objects.using('default').filter(pk=group.pk).update(
            occupancy_verified_members=members_by_group[key],
            occupancy_verified_at=timezone.now(),
            occupancy_verification_evidence=f'{actor}: {evidence.strip()}',
        )
    return {'verified': True, 'unresolved': [], 'groups': len(members_by_group)}
