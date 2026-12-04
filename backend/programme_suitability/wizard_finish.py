"""Preserve legacy plans; defer new Finish assignments to assessor approval."""
import math
import hashlib
import json

from django.db import connections
from django.db.models.fields.json import KeyTransform
from django.utils import timezone

from learner_api.mappers import get_training_plan, stored_training_plan, training_plan_field
from learner_api.models import EnrolmentUser, LearnerProfile
from .catalog_models import CatalogDelivery, CatalogGroup
from .enrolment_catalogue import enabled, programme_for, _saved_cohort
from .learning_plan_storage import write_plan, FINISH_SOURCE
from .lms_placement import group_key
from .models import Assessment, CohortGroupAllocation
from .programme_assignment import ProgrammeAssignmentError


class FinishModulesError(Exception):
    pass


def assign_home_modules(learner_id, using='enrolment', *, require_group=False, allow_reassignment=False):
    """Keep the existing Finish API, deferring first plans to report finalisation.

    Existing plans, including explicitly cleared plans, are preserved. A retry
    must not repopulate a later edited plan. All module reads are local catalogue
    reads; neither prior learning nor alternative-cohort schedules participate.
    """
    if not connections[using].in_atomic_block:
        raise RuntimeError('Finish module assignment requires a transaction.')
    row = Assessment.objects.using(using).select_for_update().filter(
        learner_id=learner_id, learner_kind='apprenticeship').annotate(
            programme_definitions=KeyTransform('programmes', 'configuration')).only(
                'selected_programme', 'confirmed_at', 'selection_confirmed_at', 'review').first()
    source = EnrolmentUser.all_learners.using(using).select_for_update().get(pk=learner_id)
    if not enabled() or (source.learner_type or 'apprenticeship') != 'apprenticeship':
        return source
    if not row or not row.confirmed_at or not row.selection_confirmed_at:
        raise FinishModulesError('Confirm your programme before finishing enrolment.')
    definition = next((p for p in (row.programme_definitions or []) if p.get('id') == row.selected_programme), None)
    programme = programme_for(definition, using) if definition else None
    if programme is None:
        raise FinishModulesError('Your confirmed programme is unavailable in Programme Structure. Please contact admissions.')
    profiles = list(LearnerProfile.objects.using(using).select_for_update().filter(enrolment_id=learner_id)[:2])
    if len(profiles) > 1:
        raise FinishModulesError('Your learner profile is ambiguous. Admissions must review it before module assignment.')
    profile = profiles[0] if profiles else None
    programme_ids = {str(programme.pk), programme.external_id, programme.code}
    if (profile and profile.programme_id and profile.programme_id not in programme_ids
            or str(source.programme or '').strip().casefold() != programme.name.strip().casefold()):
        raise FinishModulesError('Your saved programme differs from your confirmed programme. Please contact admissions.')
    try:
        cohort = _saved_cohort(programme, source, profile, using)
    except ProgrammeAssignmentError as error:
        raise FinishModulesError(str(error)) from error
    if cohort is None or (profile and profile.cohort_id and profile.cohort_id not in {str(cohort.pk), cohort.external_id}):
        raise FinishModulesError('Your saved home cohort cannot be verified in Programme Structure. Please contact admissions.')
    current_group_id = None
    if require_group:
        allocation = CohortGroupAllocation.objects.using(using).select_for_update().filter(
            learner_id=learner_id, status='assigned').first()
        groups = CatalogGroup.objects.using(using).filter(cohort=cohort, archived_at__isnull=True)
        matches = [group for group in groups if allocation and allocation.group_id in
                   {str(group.pk), group.external_id}]
        if len(matches) != 1 or group_key(source.group) != group_key(matches[0].name):
            raise FinishModulesError('Assign a verified group before creating its module plan.')
        current_group_id = str(matches[0].pk)
    from .approved_plan import defer, KEY
    from .learning_plan_storage import protected_plan
    if (row.review or {}).get(KEY) or not protected_plan(source, profiles):
        # Staff Finish and manual placement use the same forward-only gate,
        # after the existing programme/cohort/group validation above.
        defer(row, source, using)
        return source
    previous = (row.review or {}).get('wizardModulesAssignment')
    replacement = False
    if previous:
        same = (previous.get('programmeId') == str(programme.pk)
                and previous.get('cohortId') == str(cohort.pk)
                and (not require_group or previous.get('groupId') == current_group_id))
        if same:
            return source
        saved = stored_training_plan(source)
        digest = hashlib.sha256(json.dumps(saved, sort_keys=True, default=str).encode()).hexdigest()
        replacement = bool(allow_reassignment and previous.get('status') == 'CREATED'
            and previous.get('planHash') and previous['planHash'] == digest
            and (not profile or profile.learning_plan == saved))
        if not replacement:
            raise FinishModulesError('The saved module plan belongs to another placement or was edited. Admissions must review it.')
    # Preserve every pre-existing assignment, including a deliberate empty list.
    existing = stored_training_plan(source)
    if require_group and not previous and (existing is not None or get_training_plan(source)
                                           or (profile and profile.learning_plan)):
        raise FinishModulesError('An existing module plan needs admissions review before automatic group assignment.')
    if not replacement and (existing is not None or get_training_plan(source) or (profile and profile.learning_plan)):
        outcome = {'status': 'EXISTING_PLAN_PRESERVED'}
    else:
        groups = list(CatalogGroup.objects.using(using).filter(cohort=cohort, archived_at__isnull=True))
        gid = str(getattr(profile, 'group_id', '') or '')
        names = [value for value in (source.group, getattr(profile, 'group_name', '')) if value]
        if len({group_key(value) for value in names}) > 1:
            raise FinishModulesError('Your saved group details disagree. Admissions must review them; no group was changed.')
        assigned = [g for g in groups if (gid in {str(g.pk), g.external_id} if gid else
                    bool(names) and group_key(g.name) == group_key(names[0]))]
        if (gid or names) and (len(assigned) != 1 or names and group_key(assigned[0].name) != group_key(names[0])):
            raise FinishModulesError('Your saved group cannot be verified in your home cohort. No group was changed.')
        if require_group and len(assigned) != 1:
            raise FinishModulesError('Assign a verified group before creating its module plan.')
        deliveries = CatalogDelivery.objects.using(using).filter(
            group__in=assigned or groups, archived_at__isnull=True,
            module__programme=programme, module__archived_at__isnull=True,
        ).select_related('module', 'module_revision', 'group').only(
            'id', 'module_id', 'group_id', 'start_date', 'end_date_override',
            'module__name', 'module__external_id', 'module__weeks',
            'module_revision__module_id', 'module_revision__source_curriculum', 'module_revision__weeks',
            'group__name', 'group__external_id').order_by('start_date', 'id')
        by_module = {}
        for delivery in deliveries:
            if delivery.module_revision.module_id != delivery.module_id:
                raise FinishModulesError('A home-cohort module has an inconsistent curriculum. Please contact admissions.')
            by_module.setdefault(delivery.module_id, []).append(delivery)
        if not by_module:
            raise FinishModulesError('No home-cohort module schedules are available in Programme Structure. Please contact admissions.')
        if not assigned and len({items[0].module.name.strip().casefold() for items in by_module.values()}) != len(by_module):
            raise FinishModulesError('Home-cohort module instances need a verified group allocation first. No group was selected.')
        plan = []
        for module_id, offers in by_module.items():
            delivery = offers[0]
            if require_group and len({offer.module_revision_id for offer in offers}) != 1:
                raise FinishModulesError('One group has conflicting pinned revisions for a module. Correct Programme Structure.')
            scheduled = len(offers) == 1
            try:
                hours = float(delivery.module_revision.source_curriculum.get('planned_otj_hours'))
                if not math.isfinite(hours) or hours < 0:
                    raise ValueError()
            except (TypeError, ValueError):
                hours = None
            plan.append(dict(moduleId=delivery.module.external_id or str(module_id),
                moduleTitle=delivery.module.name, academicModuleId=str(module_id),
                programmeId=programme.external_id or str(programme.pk), programmeName=programme.name,
                cohortId=cohort.external_id or str(cohort.pk), cohortName=cohort.name,
                groupId=(assigned[0].external_id or str(assigned[0].pk)) if assigned else '',
                groupName=assigned[0].name if assigned else '',
                catalogueModuleId=str(module_id), catalogueRevisionId=str(delivery.module_revision_id),
                catalogueDeliveryId=str(delivery.pk) if scheduled else None,
                startDate=delivery.start_date.isoformat() if scheduled else '',
                endDate=delivery.end_date.isoformat() if scheduled else '',
                hours=hours if hours is not None else 0, hoursPending=hours is None,
                durationWeeks=delivery.module_revision.weeks,
                schedulingStatus='scheduled' if scheduled else 'pending',
                assignmentMode='explicit', assignmentSource=FINISH_SOURCE, weeks=[]))
        write_plan(source, plan, using)
        setattr(source, training_plan_field(source), plan)
        # Only the existing linked profile's plan mirror; no placement/status hooks.
        if profile:
            LearnerProfile.objects.using(using).filter(pk=profile.pk).update(learning_plan=plan)
        outcome = {'status': 'CREATED', 'moduleCount': len(plan),
                   'planHash': hashlib.sha256(json.dumps(plan, sort_keys=True, default=str).encode()).hexdigest()}
    row.review = {**(row.review or {}), 'wizardModulesAssignment': {**outcome,
        'programmeId': str(programme.pk), 'cohortId': str(cohort.pk),
        'groupId': current_group_id,
        'source': FINISH_SOURCE, 'at': timezone.now().isoformat()}}
    row.save(using=using, update_fields=['review'])
    return source
