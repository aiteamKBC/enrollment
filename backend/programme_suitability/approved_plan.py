"""First assessor-approved plan application, using the existing canonical stores.

Assessment.review holds only lifecycle/audit references. The report freezes the
applied evidence; Created_users.Learning_plan remains the official plan. All
mutations run on the caller's default connection, never the LMS connection.
"""
from datetime import date, datetime
from decimal import Decimal
import logging
import time
from zoneinfo import ZoneInfo

from django.db import connections
from django.utils import timezone

from learner_api.mappers import stored_training_plan, training_plan_field
from learner_api.models import EnrolmentUser, LearnerProfile
from .models import Assessment, CohortGroupAllocation, SuitabilityRplReport
from .rpl_review import digest, number, text

SOURCE = 'assessor_finalised_report'
KEY = 'trainingPlanApproval'
logger = logging.getLogger(__name__)


class PlanApplicationError(ValueError):
    pass


def state(learner_id, using='default'):
    review = Assessment.objects.using(using).filter(
        learner_id=learner_id, learner_kind='apprenticeship').values_list('review', flat=True).first()
    return (review or {}).get(KEY) or {}


def plan_report_id(source):
    if str(getattr(source, 'learner_type', '') or 'apprenticeship').casefold() != 'apprenticeship':
        return None
    return Assessment.objects.using('default').filter(
        learner_id=source.pk, learner_kind='apprenticeship',
    ).values_list(f'review__{KEY}__reportId', flat=True).first()


def defer(row, source, using='default'):
    """Forward-only: never adopt, empty or overwrite an existing official plan."""
    from .learning_plan_storage import protected_plan
    profiles = list(LearnerProfile.objects.using(using).filter(enrolment_id=source.pk))
    if (not (row.review or {}).get(KEY) and not (row.review or {}).get('wizardModulesAssignment')
            and not protected_plan(source, profiles)):
        row.review = {**(row.review or {}), KEY: {
            'status': 'awaiting_assessment', 'requestedAt': timezone.now().isoformat()}}
        row.save(using=using, update_fields=['review'])


def guest_members(group_id, using='default'):
    """Read historical per-delivery reservations; they no longer consume group seats."""
    result = {}
    rows = Assessment.objects.using(using).filter(
        review__trainingPlanApproval__status='approved').values_list('learner_id', 'review')
    active, reconciled = {}, {}
    for learner_id, review in rows:
        marker = review[KEY]
        if not marker.get('reservationsReleasedAt'):
            active[marker['reportId']] = learner_id
            if marker.get('application'):
                reconciled[marker['reportId']] = marker['application']
    for report_id, versions in SuitabilityRplReport.objects.using(using).filter(
            pk__in=active).values_list('pk', 'source_versions'):
        application = reconciled.get(report_id) or (versions or {}).get('planApplication') or {}
        for reservation in application.get('reservations', []):
            if reservation['groupId'] == str(group_id):
                result.setdefault(reservation['deliveryId'], set()).add(active[report_id])
    return result


def capacity_load(group, members, using='default'):
    # Group capacity is admission capacity for confirmed home members only.
    # Cross-cohort module attendance has no second group allocation or seat.
    return len(members)


def profile_status(source):
    if str(getattr(source, 'learner_type', '') or 'apprenticeship').casefold() != 'apprenticeship':
        return None
    marker = state(source.pk)
    if not marker:
        # Suitability can be confirmed before Finish creates the durable marker.
        # Reuse the existing first-plan guard without writing or adopting history.
        if not edit_blocker(source):
            return None
        marker = {'status': 'awaiting_assessment'}
    return {**marker, 'modules': stored_training_plan(source) or []
            if marker.get('status') == 'approved' else []}


def edit_blocker(source):
    if str(getattr(source, 'learner_type', '') or 'apprenticeship').casefold() != 'apprenticeship':
        return None
    marker = state(source.pk)
    if marker.get('status') == 'awaiting_assessment':
        return 'Finalise the Suitability & RPL Report to assign the first official Training Plan.'
    if marker.get('status') == 'approved':
        return 'This plan is linked to an approved report. Controlled reconciliation is required before editing assignments.'
    from .enrolment_catalogue import enabled
    if enabled() and stored_training_plan(source) is None:
        row = Assessment.objects.filter(learner_id=source.pk, learner_kind='apprenticeship',
                                        selection_confirmed_at__isnull=False).first()
        from .learning_plan_storage import protected_plan
        if (row and not (row.review or {}).get('wizardModulesAssignment')
                and not protected_plan(source, list(LearnerProfile.objects.filter(enrolment_id=source.pk)))):
            return 'Complete onboarding and finalise the Suitability & RPL Report before assigning the first official Training Plan.'
    return None


def _fail(message):
    raise PlanApplicationError(message)


def _pinned_baseline(report, learner_id, using):
    """Compare the frozen curriculum as of capture, without reopening selection.

    The live catalogue still supplies exact IDs, revisions, dates and active
    records. The capture date only prevents elapsed time from removing a
    previously selected alternative from the comparison.
    """
    from .rpl_review import catalogue_baseline
    snapshot = report.source_snapshot or {}
    pinned = snapshot.get('trainingPlanAsOf')
    try:
        as_of = date.fromisoformat(pinned) if pinned else None
    except (TypeError, ValueError):
        as_of = None
    if as_of is None:
        captured = str(snapshot.get('capturedAt') or '')
        try:
            as_of = datetime.fromisoformat(captured).astimezone(ZoneInfo('Europe/London')).date()
        except ValueError:
            as_of = None
    return catalogue_baseline(report.learner_kind, learner_id, using=using, as_of=as_of)


def _verify_pinned_evidence(baseline, current, selections):
    """Protect required curriculum and approved deliveries, not unused options."""
    if not baseline.get('available') or not current.get('available'):
        _fail('Required Programme Structure modules or hours are unavailable. Correct them and refresh the report draft.')
    frozen = {key: value for key, value in baseline.items() if key != 'deliveries'}
    live = {key: value for key, value in current.items() if key != 'deliveries'}
    if digest(frozen) != digest(live):
        _fail('Required module curriculum or programme pricing changed. Refresh the report draft and review the decision again.')
    pinned = {offer['id']: offer for offer in baseline.get('deliveries', [])}
    available = {offer['id']: offer for offer in current.get('deliveries', [])}
    ids = {module.get('deliveryId') for module in baseline.get('modules', [])}
    ids.update(item.get('deliveryId') for item in selections if isinstance(item, dict))
    for delivery_id in ids:
        if not delivery_id or delivery_id not in pinned:
            _fail('An approved delivery ID is missing from the frozen report. Review the delivery choices.')
        if delivery_id not in available:
            _fail('An approved delivery is unavailable or archived. Restore that delivery or refresh the report and review another choice.')
        if digest(pinned[delivery_id]) != digest(available[delivery_id]):
            _fail('An approved delivery or its pinned curriculum changed. Refresh the report and review that delivery again.')


def apply(report, reductions, *, actor, confirmed_plan=False, _reconciliation=None):
    """Called inside report finalisation, after normal assessor validation.

    A failure rolls back report status, plan mirrors and capacity together.
    Amendments and historical reports never silently reapply an official plan.
    """
    using = 'default'
    started = time.perf_counter()
    if not connections[using].in_atomic_block:
        raise RuntimeError('Report plan application requires the report transaction.')
    if report.suitability_outcome != SuitabilityRplReport.SUITABILITY_SUITABLE:
        _fail('Only an explicitly suitable decision can approve a Training Plan or allocate a group.')
    row = Assessment.objects.using(using).select_for_update().filter(
        learner_id=report.learner_id, learner_kind=report.learner_kind).first()
    marker = (row.review or {}).get(KEY) if row else None
    if _reconciliation:
        # Only reconcile_finalised_plan supplies this after locked validation.
        marker = {'status': 'awaiting_assessment'}
    if not marker:
        if row:
            source = EnrolmentUser.all_learners.using(using).select_for_update().get(pk=report.learner_id)
            if edit_blocker(source):
                _fail('Complete onboarding before approving the first official Training Plan.')
        return  # Historical learners retain their existing report-only workflow.
    if marker.get('status') == 'approved':
        _fail('This learner already has an approved operational plan. Reconcile it explicitly before applying an amendment.')
    from .programme_assignment import assignment_database
    assignment_database(row)
    source = EnrolmentUser.all_learners.using(using).select_for_update().get(pk=report.learner_id)
    if str(source.onboarding_status or '').casefold() not in {'submitted', 'completed'}:
        _fail('Complete onboarding before approving the official Training Plan.')
    if str(source.programme_status or '').casefold() == 'withdrawn':
        _fail('A withdrawn learner cannot receive a new Training Plan.')
    profiles = list(LearnerProfile.objects.using(using).select_for_update().filter(enrolment_id=source.pk)[:2])
    from .learning_plan_storage import protected_plan
    if protected_plan(source, profiles) and not _reconciliation:
        _fail('An existing official or manually edited plan requires controlled reconciliation; nothing was replaced.')
    if len(profiles) > 1:
        _fail('Multiple linked learner profiles require reconciliation before plan approval.')
    profile = profiles[0] if profiles else None
    if profile and profile.plan_modules.using(using).exists():
        _fail('Existing relational module assignments require reconciliation before plan approval.')
    from .allocation_service import _selected_cohort, _pool, _roster, _groups, _occupied, _group_key, _assign
    from .catalog_models import CatalogDelivery, CatalogGroup
    programme, cohort = _selected_cohort(row, source)
    if not programme or not cohort:
        _fail('The saved programme and home cohort cannot be verified.')
    allocation = CohortGroupAllocation.objects.using(using).select_for_update().filter(
        learner_id=source.pk, status='assigned').first()
    if allocation is None:
        allocation = _assign(row, source, cohort, actor=f'assessor:{actor}',
                             reason=f'Suitable report {report.report_reference} approved', using=using)
        if allocation.status != 'assigned':
            _fail('No verified group seat is available for this approved plan. Resolve placement and retry finalisation.')
        if profile is not None:
            profile.refresh_from_db(using=using)
    logger.info('Suitability/RPL plan timing phase=home_allocation elapsed_ms=%s',
                round((time.perf_counter() - started) * 1000))
    # Synchronisation locks the programme before changing its catalogue.
    type(programme).objects.using(using).select_for_update().get(pk=programme.pk)
    homes = list(CatalogGroup.objects.using(using).filter(cohort=cohort, archived_at__isnull=True))
    homes = [g for g in homes if allocation.group_id in {str(g.pk), g.external_id}]
    if len(homes) != 1 or source.group != homes[0].name:
        _fail('The allocation ledger and saved home group disagree. Review placement first.')
    home = homes[0]
    frozen_home_groups = {module.get('groupId') for module in
                          ((report.source_snapshot or {}).get('trainingPlan') or {}).get('modules', [])}
    if frozen_home_groups and frozen_home_groups != {str(home.pk)}:
        _fail('The selected home group differs from the report’s pinned home curriculum. Review home-group admission and capacity, then refresh the draft before finalising.')
    if profile is None:
        from django.db.models import Q
        from learner_api.learner_dates import learner_date_values
        email = str(source.email or '').strip()
        if not email or not source.uuid:
            _fail('A valid learner UUID and email are required before creating the official plan projection.')
        identity = Q(email__iexact=email)
        if source.uuid:
            identity |= Q(uuid=source.uuid)
        if LearnerProfile.objects.using(using).select_for_update().filter(identity).exists():
            _fail('An existing unlinked profile has this identity. Reconcile the learner link before approving the plan.')
        profile = LearnerProfile.objects.using(using).create(
            enrolment_id=source.pk, uuid=source.uuid, email=email,
            full_name=source.username or email, phone_number=source.phone_number or '',
            learner_type='apprenticeship', lifecycle_status='onboarding',
            programme_status=source.programme_status, programme=programme.name, programme_id=str(programme.pk),
            cohort=cohort.name, cohort_id=str(cohort.pk), group_name=home.name, group_id=str(home.pk),
            **learner_date_values(source))
    if (profile.group_id not in {str(home.pk), home.external_id}
            or profile.cohort_id not in {str(cohort.pk), cohort.external_id}):
        _fail('The learner profile and home placement disagree. Review placement first.')
    baseline = report.source_snapshot.get('trainingPlan') or {}
    current = _pinned_baseline(report, source.pk, using)
    review = report.source_versions.get('rplAssessment') or {}
    selections = review.get('deliverySelections') or []
    _verify_pinned_evidence(baseline, current, selections)
    modules = {m['moduleId']: m for m in baseline['modules']}
    reduced = {r['moduleId']: number(r['reducedHours']) for r in reductions}
    excluded = {mid for mid, value in reduced.items() if value == number(modules[mid]['plannedHours'])}
    proposal = report.source_snapshot.get('proposedPlan') or {}
    if digest(proposal) != digest((row.review or {}).get('yourModulesProposal') or {}):
        _fail('The submitted learner proposal changed after the evidence was captured. Refresh the draft and review it again.')
    proposed = (proposal.get('saved') or {}).get('selections', [])
    proposal_excluded = set((proposal.get('state') or {}).get('excludedModuleIds', []))
    if report.relevant_prior_learning and report.reduction_justified:
        if proposal and (excluded != proposal_excluded or selections != proposed):
            if not confirmed_plan:
                _fail('The assessor decision differs from the submitted proposal. Confirm the reviewed remaining home-group plan in Finalise report, or review the delivery choices first.')
    else:
        selections = []
    offers = {o['id']: o for o in baseline.get('deliveries', [])}
    choices = {item['moduleId']: item['deliveryId'] for item in selections}
    from .your_modules_proposal import required_module
    if len(choices) != len(selections) or set(choices) & excluded or not set(choices) <= set(modules):
        _fail('The approved delivery choices contain a duplicate or excluded module. Review the report choices before finalising.')
    selected = []
    for mid, module in modules.items():
        if mid in excluded:
            continue
        did = choices.get(mid) or module['deliveryId']
        offer = offers.get(did)
        # Your Modules already resolves an unambiguous requirement within this
        # programme. Cohort-specific content, IDs, KSBs and hours may differ;
        # Finalise approves this exact delivery, never a permanent equivalence.
        if (not offer or required_module(offer) != mid
                or offer.get('programmeId') != str(programme.pk)):
            _fail('A selected delivery does not match the required programme module in Your Modules. Review its catalogue match.')
        selected.append((mid, offer))
    selected.sort(key=lambda item: (item[1]['start'], item[1]['end'], item[0]))
    # Keep the home allocation and selected delivery records stable while the
    # approved plan is applied. Alternative attendance is not group admission.
    group_ids = {o['groupId'] for _, o in selected} | {str(home.pk)}
    groups = list(CatalogGroup.objects.using(using).filter(pk__in=group_ids).select_related('cohort__programme'))
    home_pool = _pool(cohort, using=using)
    locked = list(CatalogGroup.objects.using(using).select_for_update().filter(pk__in=group_ids).order_by('pk'))
    if len(locked) != len(group_ids):
        _fail('An approved delivery group is no longer available.')
    deliveries = {str(d.pk): d for d in CatalogDelivery.objects.using(using).select_for_update().filter(
        pk__in=[o['id'] for _, o in selected], archived_at__isnull=True,
        group__archived_at__isnull=True, group__cohort__archived_at__isnull=True,
        module__archived_at__isnull=True).select_related('module', 'module_revision', 'group__cohort').order_by('pk')}
    _verify_pinned_evidence(baseline, _pinned_baseline(report, source.pk, using), selections)
    logger.info('Suitability/RPL plan timing phase=pinned_catalogue elapsed_ms=%s',
                round((time.perf_counter() - started) * 1000))
    home_roster = _roster(home_pool, _groups(cohort, using=using))
    if _group_key(home, home_pool) not in home_roster:
        _fail('Home-group occupancy must be verified before approving the plan.')
    members, _ = _occupied(home_pool, home, home_roster, using=using)
    if source.pk not in members or capacity_load(home, members, using) > home.maximum_capacity:
        _fail('Home-group membership or capacity needs review before approving the plan.')
    plan, module_attendance = [], []
    from .your_modules_proposal import overlap_allowed
    for i, (_, first) in enumerate(selected):
        for _, second in selected[i + 1:]:
            if not overlap_allowed(first, second):
                _fail('The approved deliveries exceed two calendar months of overlap.')
    for mid, offer in selected:
        delivery = deliveries.get(offer['id'])
        if (delivery is None or str(delivery.module_revision_id) != offer['revisionId']
                or str(delivery.module_id) != offer['moduleId']
                or str(delivery.group_id) != offer['groupId']
                or delivery.module.programme_id != programme.pk
                or delivery.module_revision.module_id != delivery.module_id
                or delivery.start_date.isoformat() != offer['start'] or delivery.end_date.isoformat() != offer['end']):
            _fail('A selected delivery or pinned revision changed. Refresh the evidence and review the plan again.')
        group = next(g for g in groups if g.pk == delivery.group_id)
        locked_group = next(g for g in locked if g.pk == group.pk)
        if (locked_group.source_status.casefold() in {'cancelled', 'deleted', 'archived', 'inactive'}
                or group.cohort.source_status.casefold() in {'cancelled', 'deleted', 'archived', 'inactive'}):
            _fail('A selected delivery belongs to an inactive group or cohort.')
        if group.pk != home.pk:
            module_attendance.append({'cohortId': str(group.cohort_id),
                'groupId': str(group.pk), 'deliveryId': str(delivery.pk)})
        revision = delivery.module_revision
        original = number((revision.source_curriculum or {}).get('planned_otj_hours'))
        partial = reduced.get(mid, Decimal(0))
        if original is None or partial > original:
            _fail('Selected curriculum hours are missing or smaller than the approved partial reduction.')
        weeks = []
        source_weeks = (revision.source_curriculum or {}).get('weeks', [])
        if not isinstance(source_weeks, list):
            _fail('The pinned curriculum has invalid week data. Correct Programme Structure before finalising.')
        week_ids = set()
        for week in source_weeks:
            if (not isinstance(week, dict) or not week.get('id') or week['id'] in week_ids
                    or not isinstance(week.get('components', []), list)):
                _fail('The pinned curriculum has missing or duplicate week identities.')
            week_ids.add(week['id'])
            component_ids = set()
            for component in week.get('components', []):
                if not isinstance(component, dict):
                    _fail('The pinned curriculum has invalid component data.')
                if component.get('source_status') != 'active':
                    continue
                if not component.get('id') or component['id'] in component_ids or not component.get('type'):
                    _fail('The pinned curriculum has missing or duplicate active component identities.')
                component_ids.add(component['id'])
            weeks.append({'weekId': str(week.get('id') or ''), 'weekTitle': week.get('content') or '',
                'components': [{'componentId': str(c['id']), 'componentTitle': c.get('type') or ''}
                    for c in week.get('components', []) if c.get('id') and c.get('source_status') == 'active']})
        plan.append({'moduleId': delivery.module.external_id or str(delivery.module_id),
            'moduleTitle': revision.name, 'academicModuleId': mid,
            'programmeId': str(programme.pk), 'programmeName': programme.name,
            'cohortId': str(group.cohort_id), 'cohortName': group.cohort.name,
            'groupId': str(group.pk), 'groupName': group.name,
            'catalogueModuleId': str(delivery.module_id), 'catalogueRevisionId': str(revision.pk),
            'catalogueDeliveryId': str(delivery.pk), 'startDate': offer['start'], 'endDate': offer['end'],
            'hours': float(original - partial), 'originalDeliveryHours': text(original),
            'approvedRplHours': text(partial), 'hoursPending': False, 'durationWeeks': revision.weeks,
            'assignmentSource': SOURCE, 'assignmentMode': 'explicit', 'schedulingStatus': 'scheduled',
            'approvedReportId': report.pk, 'weeks': weeks})
    from .learning_plan_storage import write_plan
    from learner_api.learning_plan import _plan_titles
    from learner_api.active_users import replace_training_plan
    write_plan(source, plan, using)
    if _reconciliation:
        # Reconciliation explicitly resolves the two legacy JSON columns; the
        # full prior values are retained in its audit snapshot below.
        EnrolmentUser.all_learners.using(using).filter(pk=source.pk).update(learning_plan=plan, training_plan=plan)
    setattr(source, training_plan_field(source), plan)
    total = sum((Decimal(str(item['hours'])) for item in plan), Decimal(0))
    titles = _plan_titles(plan)
    EnrolmentUser.all_learners.using(using).filter(pk=source.pk).update(
        planned_hours=text(total), modules=titles[0], weeks=titles[1], components=titles[2])
    LearnerProfile.objects.using(using).filter(pk=profile.pk).update(learning_plan=plan, planned_hours=total)
    replace_training_plan(profile, plan, using=using)
    logger.info('Suitability/RPL plan timing phase=relational_projection elapsed_ms=%s',
                round((time.perf_counter() - started) * 1000))
    at = timezone.now().isoformat()
    application = {'reportId': report.pk, 'reportVersion': report.report_version, 'reportRevision': report.revision,
        'assessor': actor, 'at': at, 'decision': 'adjusted' if reduced else 'standard',
        'planHash': digest(plan), 'assignedHours': text(total),
        'moduleAttendance': module_attendance,
        'proposalDifferenceConfirmed': confirmed_plan, 'plan': plan}
    if not _reconciliation:
        report.source_versions = {**report.source_versions, 'planApplication': application,
            'rplAssessment': {**review, 'operationallyApplied': True}}
        report.save(using=using, update_fields=['source_versions'])
    row.review = {**row.review, KEY: {'status': 'approved', 'reportId': report.pk,
        'reportVersion': report.report_version, 'at': at, 'planHash': digest(plan)}}
    if _reconciliation:
        row.review[KEY].update(application=application, reconciliation=_reconciliation)
    if row.review.get('yourModulesProposal'):
        row.review['yourModulesProposal'] = {**row.review['yourModulesProposal'], 'status': 'assessed', 'reportId': report.pk}
    row.save(using=using, update_fields=['review'])
    logger.info('Suitability/RPL plan timing phase=plan_applied elapsed_ms=%s',
                round((time.perf_counter() - started) * 1000))
    from learner_api.read_model import enqueue_learner_home_refresh
    enqueue_learner_home_refresh('apprenticeship', source.pk, reason='assessor-plan-approved', using=using)


def _table_available(schema, table):
    connection = connections['default']
    with connection.cursor() as cursor:
        if connection.vendor == 'postgresql':
            cursor.execute('SELECT to_regclass(%s)', [f'"{schema}"."{table}"'])
        else:
            # Names below are fixed internal constants, never request values.
            cursor.execute(f'SELECT name FROM "{schema}".sqlite_master WHERE type=%s AND name=%s', ['table', table])
        return bool(cursor.fetchone()[0]) if connection.vendor == 'postgresql' else cursor.fetchone() is not None


def reconciliation_preview(report):
    """Read-only, fail-closed review of a previously finalised legacy assessment."""
    from .rpl_report import _json_hash
    from .learning_plan_storage import ACADEMIC_SOURCES
    from learner_api.models import TrainingPlanDocument
    from enrolment_api.document_templates.models import IssuedTemplate
    source = EnrolmentUser.all_learners.using('default').get(pk=report.learner_id)
    row = Assessment.objects.using('default').get(learner_id=source.pk, learner_kind=report.learner_kind)
    profiles = list(LearnerProfile.objects.using('default').filter(enrolment_id=source.pk))
    saved = stored_training_plan(source)
    blockers = []
    if report.learner_kind != 'apprenticeship' or report.status != 'finalised':
        blockers.append('A finalised apprenticeship report is required.')
    if not report.rpl_reviewed_at or not report.suitability_reviewed_at:
        blockers.append('The persisted human narrative approvals are incomplete.')
    if state(source.pk).get('status') == 'approved' or SuitabilityRplReport.objects.filter(
            learner_id=source.pk, source_versions__has_key='planApplication').exists():
        blockers.append('An assessor-approved operational plan already exists; it cannot be replaced here.')
    if SuitabilityRplReport.objects.filter(learner_id=source.pk, status='finalised', finalised_at__gt=report.finalised_at).exists():
        blockers.append('A later finalised assessment exists.')
    automatic = bool(saved) and all(m.get('assignmentSource') in ACADEMIC_SOURCES for m in saved)
    if not automatic or (row.review or {}).get('programmeAssignment', {}).get('status') != 'APPLIED':
        blockers.append('The existing plan is not demonstrably a legacy automatic assignment.')
    if (report.source_versions or {}).get('learningPlanHash') != _json_hash(source.learning_plan or source.training_plan or []):
        blockers.append('The legacy plan changed since the assessor captured the report evidence.')
    if source.training_plan is not None and source.learning_plan is not None and source.training_plan != source.learning_plan:
        blockers.append('The two canonical plan columns disagree.')
    if str(source.onboarding_status or '').casefold() not in {'submitted', 'completed'}:
        blockers.append('Successful onboarding submission is not recorded; do not infer it from report finalisation.')
    if str(source.programme_status or '').casefold() != 'onboarding':
        blockers.append('The learner is outside pre-delivery Onboarding; active or historical delivery needs controlled review.')
    if not CohortGroupAllocation.objects.filter(learner_id=source.pk, status='assigned').exists():
        blockers.append('No verified assigned allocation ledger entry exists. Reconcile placement without redistributing the learner.')
    if len(profiles) != 1:
        blockers.append('Exactly one linked learner profile is required.')
    for profile in profiles:
        if str(profile.lifecycle_status or '').casefold() != 'onboarding':
            blockers.append('The linked profile is active or historical, not pre-delivery.')
        if profile.learning_plan is not None and profile.learning_plan != saved:
            blockers.append('The profile plan conflicts with the canonical legacy plan.')
        if profile.plan_modules.exists():
            blockers.append('Existing relational assignments require separate progress-aware reconciliation; none will be deleted.')
    progress_known = _table_available('Learner', 'learner_progress_entries')
    if not progress_known:
        blockers.append('The learner progress store is unavailable; absence of progress cannot be verified.')
    elif profiles:
        with connections['default'].cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM "Learner".learner_progress_entries WHERE learner_id=%s', [profiles[0].pk])
            if cursor.fetchone()[0]:
                blockers.append('Learner progress exists, including retained history; no plan replacement is permitted here.')
    if not _table_available('enrolment', 'Document_Template_Issues'):
        blockers.append('The issued-document store is unavailable.')
    elif IssuedTemplate.objects.using('default').filter(learner_kind=report.learner_kind,
            learner_id=source.pk, document_key='training-plan').exists():
        blockers.append('An issued Training Plan exists; reconcile the signed/document agreement first.')
    # Also cover source documents not linked to a template issue.
    table = TrainingPlanDocument._meta.db_table.split('"."')[-1]
    if not _table_available('enrolment', table):
        blockers.append('The source Training Plan document store is unavailable.')
    elif TrainingPlanDocument.objects.using('default').filter(learner_kind=report.learner_kind, learner_id=source.pk).exists():
        blockers.append('A historical Training Plan document exists; no agreement will be overwritten.')
    baseline = report.source_snapshot.get('trainingPlan') or {}
    if not baseline.get('available') or digest(baseline) != digest(_pinned_baseline(report, source.pk, 'default')):
        blockers.append('The reviewed catalogue baseline is stale or unavailable; the finalised report will not be refreshed silently.')
    before = {'learningPlan': source.learning_plan, 'trainingPlan': source.training_plan,
              'plannedHours': source.planned_hours, 'profiles': [{'id': p.pk, 'plan': p.learning_plan,
              'plannedHours': text(number(p.planned_hours))} for p in profiles]}
    fingerprint = digest({'before': before, 'reportId': report.pk, 'revision': report.revision,
                          'snapshot': report.source_snapshot_hash, 'versions': report.source_versions})
    return {'reportId': report.pk, 'reportRevision': report.revision, 'learnerId': source.pk,
            'eligible': not blockers, 'blockers': blockers, 'expectedHash': fingerprint,
            'classification': 'legacy_automatic' if automatic else 'protected_or_unknown',
            'before': before, 'approvedRemainingHours': (report.source_versions.get('rplAssessment') or {}).get('projectedDeliveryHours')}


def reconcile_finalised_plan(report_id, *, actor, expected_hash, reason):
    """Explicit reviewed reconciliation; never re-finalises or mutates the report."""
    from django.db import transaction
    from login.models import LoginAccount
    if not reason.strip() or not LoginAccount.objects.filter(pk=actor, role='admin', is_active=True).exists():
        _fail('An authorised administrator and a recorded reconciliation reason are required.')
    with transaction.atomic(using='default'):
        report = SuitabilityRplReport.objects.get(pk=report_id)
        row = Assessment.objects.select_for_update().get(learner_id=report.learner_id, learner_kind=report.learner_kind)
        EnrolmentUser.all_learners.using('default').select_for_update().get(pk=report.learner_id)
        list(LearnerProfile.objects.using('default').select_for_update().filter(enrolment_id=report.learner_id))
        report = SuitabilityRplReport.objects.select_for_update().get(pk=report_id)
        previous = (row.review or {}).get(KEY) or {}
        if previous.get('reconciliation', {}).get('expectedHash') == expected_hash and previous.get('reportId') == report.pk:
            return previous  # Exact retry, no additional assignment or reservation.
        preview = reconciliation_preview(report)
        if not preview['eligible']:
            _fail(' '.join(preview['blockers']))
        if preview['expectedHash'] != expected_hash:
            _fail('The reviewed reconciliation changed. Generate a fresh preview.')
        reductions = [{'moduleId': r.module_id, 'reducedHours': str(r.reduced_hours)} for r in report.reductions.all()]
        audit = {'expectedHash': expected_hash, 'reason': reason, 'before': preview['before'],
                 'reportSnapshotHash': report.source_snapshot_hash}
        apply(report, reductions, actor=actor, confirmed_plan=True, _reconciliation=audit)
        return state(report.learner_id)
