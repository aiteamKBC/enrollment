"""Read assigned home-cohort curriculum for new Training Plan snapshots only."""
from decimal import Decimal, InvalidOperation
import logging
from uuid import UUID

from django.db.models import Q

from programme_suitability.catalog_models import CatalogProgramme, CatalogCohort, CatalogGroup, CatalogDelivery
from programme_suitability.lms_placement import group_key
from .mappers import stored_training_plan
from .models import LearnerProfile
from enrollment_service.lms_catalogue_source import read_module_descriptions
from enrollment_service.lms_readonly import LmsReadUnavailable

logger = logging.getLogger(__name__)


def number(value):
    try:
        if value is None or isinstance(value, bool):
            return None
        amount = Decimal(str(value))
        return float(amount) if amount.is_finite() and amount >= 0 else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def identity(value, external='external_id'):
    query = Q(**{external: str(value)})
    try:
        query |= Q(pk=UUID(str(value)))
    except ValueError:
        pass
    return query


def read(learner):
    """Never discovers/assigns modules or chooses a group for the learner.

    Local IDs win. Older saved plans can resolve their exact LMS offering ID
    inside the official programme/home cohort. Names never identify modules.
    Each delivery supplies its pinned curriculum, not the latest template.
    """
    using = learner._state.db or 'default'
    result = {'source': 'programme_structure', 'modules': [], 'blockers': []}
    from programme_suitability.approved_plan import profile_status, SOURCE
    approval = profile_status(learner) or {}
    if approval.get('status') == 'awaiting_assessment':
        result['blockers'].append({'code': 'training_plan_under_review',
            'message': 'Your modules will be assigned once your assessor has reviewed and approved your training plan.'})
        return result
    if approval.get('status') == 'approved':
        from programme_suitability.rpl_review import digest
        if digest(stored_training_plan(learner) or []) != approval.get('planHash'):
            result['blockers'].append({'code': 'approved_plan_changed',
                'message': 'The official plan differs from its approved report. Reconcile it before creating a Training Plan document.'})
            return result

    def fail(code, message):
        result['blockers'].append({'code': code, 'message': message})

    profiles = list(LearnerProfile.objects.using(using).filter(enrolment_id=learner.pk)[:2])
    if len(profiles) > 1:
        fail('catalogue_placement_ambiguous', 'The saved learner placement needs admissions review.')
        return result
    profile = profiles[0] if profiles else None
    pid = getattr(profile, 'programme_id', '')
    programmes = CatalogProgramme.objects.using(using).filter(archived_at__isnull=True)
    programmes = programmes.filter(identity(pid) | Q(code=pid)) if pid else programmes.filter(name__iexact=learner.programme)
    matches = list(programmes[:2])
    if len(matches) != 1 or matches[0].name.strip().casefold() != str(learner.programme or '').strip().casefold():
        fail('catalogue_programme_unverified', 'The saved programme cannot be verified in Programme Structure.')
        return result
    programme = matches[0]
    cohorts = CatalogCohort.objects.using(using).filter(programme=programme, archived_at__isnull=True)
    cid = getattr(profile, 'cohort_id', '')
    cohorts = cohorts.filter(identity(cid)) if cid else cohorts.filter(name__iexact=learner.cohort)
    matches = list(cohorts[:2])
    if len(matches) != 1 or matches[0].name.strip().casefold() != str(learner.cohort or '').strip().casefold():
        fail('catalogue_cohort_unverified', 'The saved home cohort cannot be verified in Programme Structure.')
        return result
    cohort = matches[0]
    result['endDate'] = cohort.effective_training_end_date.isoformat()
    group = None
    gid = getattr(profile, 'group_id', '')
    names = [str(v).strip() for v in (learner.group, getattr(profile, 'group_name', '')) if v]
    if gid or names:
        groups = CatalogGroup.objects.using(using).filter(cohort=cohort, archived_at__isnull=True)
        matches = list(groups.filter(identity(gid))) if gid else [g for g in groups if group_key(g.name) == group_key(names[0])]
        if len(matches) != 1 or any(group_key(v) != group_key(matches[0].name) for v in names):
            fail('catalogue_group_unverified', 'The existing group allocation needs review. No group was selected or changed.')
            return result
        group = matches[0]
    seen = set()
    # The saved assignment is the membership authority. Deleted offerings need
    # explicit reconciliation; a document read must never substitute a module.
    plan = stored_training_plan(learner) or []
    if len(plan) > 500:
        fail('catalogue_plan_incomplete', 'The saved Learning Plan exceeds the supported capture size and needs review.')
        return result
    for entry in plan:
        approved = (approval.get('status') == 'approved' and entry.get('assignmentSource') == SOURCE
                    and entry.get('approvedReportId') == approval.get('reportId'))
        if entry.get('programmeId') and entry['programmeId'] not in (str(programme.pk), programme.external_id, programme.code):
            fail('catalogue_module_programme_conflict', 'A saved module belongs to a different programme.')
            continue
        offers = CatalogDelivery.objects.using(using).filter(
            module__programme=programme, archived_at__isnull=True,
            module__archived_at__isnull=True, group__archived_at__isnull=True,
        ).select_related('module', 'module_revision', 'group')
        if not approved:
            offers = offers.filter(group__cohort=cohort)
        if group and not approved:
            offers = offers.filter(group=group)
        mid = entry.get('catalogueModuleId') or entry.get('lmsOfferingId') or entry.get('moduleId')
        if not mid:
            fail('catalogue_module_unverified', 'A saved module has no verifiable Programme Structure identifier.')
            continue
        offers = offers.filter(module__in=programme.curriculum_modules.using(using).filter(identity(mid)))
        did = entry.get('catalogueDeliveryId')
        if did:
            offers = offers.filter(identity(did))
        matches = list(offers[:2])
        if len(matches) != 1 or matches[0].module_revision.module_id != matches[0].module_id:
            fail('catalogue_delivery_unverified', 'A saved module has no unique home-cohort delivery. Complete its allocation before issuing the Training Plan.')
            continue
        delivery = matches[0]
        actual_cohort = delivery.group.cohort if approved else cohort
        if entry.get('cohortId') and entry['cohortId'] not in (str(actual_cohort.pk), actual_cohort.external_id):
            fail('catalogue_module_cohort_conflict', 'A saved module belongs to a different cohort. No alternative was substituted.')
            continue
        if entry.get('groupId') and entry['groupId'] not in (str(delivery.group_id), delivery.group.external_id):
            fail('catalogue_module_group_conflict', 'A saved module differs from its existing group allocation.')
            continue
        if delivery.module_id in seen:
            fail('catalogue_module_duplicate', 'A module is repeated in the saved Learning Plan.')
            continue
        seen.add(delivery.module_id)
        revision = delivery.module_revision
        if approved:
            from programme_suitability.catalog_models import CatalogModuleRevision
            revision = CatalogModuleRevision.objects.using(using).filter(
                pk=entry.get('catalogueRevisionId'), module=delivery.module).first()
            if revision is None:
                fail('approved_revision_unavailable', 'The exact approved curriculum revision is unavailable.')
                continue
        curriculum = revision.source_curriculum or {}
        if not isinstance(curriculum, dict) or not isinstance(curriculum.get('weeks', []), list):
            fail('catalogue_curriculum_invalid', 'The pinned module curriculum needs review before document creation.')
            continue
        weeks = []
        source_weeks = curriculum.get('weeks') or []
        week_ids = set()
        for index, week in enumerate(source_weeks):
            if not isinstance(week, dict) or not isinstance(week.get('components', []), list):
                fail('catalogue_week_invalid', 'A pinned Week has invalid activity data and needs review.')
                continue
            wid = str(week.get('id') or '')
            if not wid or wid in week_ids:
                fail('catalogue_week_identity_unverified', 'A pinned curriculum contains missing or repeated Week identifiers.')
                continue
            week_ids.add(wid)
            weeks.append(dict(sourceId=wid, weekNumber=week.get('week'), order=index,
                title=week.get('content') or '', plannedOtjHours=number(week.get('planned_otj_hours')),
                hoursSource='Programme Structure pinned curriculum',
                components=[dict(sourceId=str(c['id']), type=c['type'], title=week.get('content') or '',
                                 activityOtjHours=number(c.get('planned_otj_hours')), topics=[])
                            for c in week.get('components', []) if isinstance(c, dict) and c.get('id') and c.get('type')
                            and c.get('source_status') == 'active']))
        if not source_weeks:
            fail('catalogue_weeks_unavailable', 'The assigned pinned module has no recorded Week hours in Programme Structure.')
        if any(w['plannedOtjHours'] is None for w in weeks):
            fail('catalogue_week_hours_unavailable', 'Some pinned Week hours are unavailable; they have not been assumed to be zero.')
        module = dict(academicModuleId=str(delivery.module_id), lmsModuleId=delivery.module.external_id,
            programmeId=programme.external_id, cohortId=actual_cohort.external_id, groupId=delivery.group.external_id,
            title=revision.name, description=curriculum.get('description') or None,
            coveredKsbs=[{'code': k['code'], 'description': k.get('description')} for k in revision.ksbs if k.get('code')],
            moduleTotalOtjHours=number(curriculum.get('planned_otj_hours')),
            startDate=delivery.start_date.isoformat(), endDate=delivery.end_date.isoformat(), weeks=weeks,
            catalogueDeliveryId=str(delivery.pk), catalogueRevisionId=str(revision.pk), sourceSystem=delivery.module.source_system)
        module.update(assignedModuleId=entry.get('moduleId'), cohortName=actual_cohort.name, groupName=delivery.group.name,
                      catalogueModuleId=str(delivery.module_id),
                      catalogueCohortId=str(actual_cohort.pk), catalogueGroupId=str(delivery.group_id))
        if approved:
            module.update(moduleTotalOtjHours=number(entry.get('hours')),
                originalDeliveryHours=number(entry.get('originalDeliveryHours')),
                approvedRplHours=number(entry.get('approvedRplHours')),
                startDate=entry['startDate'], endDate=entry['endDate'],
                academicModuleId=entry['academicModuleId'],
                catalogueCohortId=entry['cohortId'], cohortName=entry.get('cohortName', actual_cohort.name),
                catalogueGroupId=entry['groupId'], groupName=entry.get('groupName', delivery.group.name))
        if entry.get('replacementStatus') == 'resolved':
            module['replacesLmsOfferingId'] = entry.get('replacesLmsOfferingId')
        result['modules'].append(module)
    pending = [m for m in result['modules'] if not m['description'] and m['sourceSystem'] == 'lms'
               and all(m.get(k) for k in ('lmsModuleId', 'programmeId', 'cohortId', 'groupId'))]
    try:
        descriptions = read_module_descriptions([dict(module_id=m['lmsModuleId'], programme_id=m['programmeId'],
            cohort_id=m['cohortId'], group_id=m['groupId']) for m in pending]) if pending else {}
    except LmsReadUnavailable as error:
        # Log only the adapter's safe category, never DSNs or learner content.
        logger.warning('Training Plan description read unavailable: %s', error.code)
        descriptions = {}
    for module in result['modules']:
        if not module['description']:
            module['description'] = descriptions.get(module['lmsModuleId'])
        if not module['description']:
            fail('module_description_not_recorded', 'A module description is unavailable.')
    return result
