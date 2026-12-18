"""Strictly read-only adapter over the existing authoritative academic workflow.

No calls to apply/reconcile/assign/hydrate/write-plan services are permitted here.
"""
from copy import deepcopy
from decimal import Decimal

from django.utils import timezone
from django.db.models.fields.json import KeyTransform

from enrolment_api.models import ExtendedIlr
from learner_api.mappers import stored_training_plan
from learner_api.models import EnrolmentUser
from programme_suitability.models import Assessment, SuitabilityRplReport
from programme_suitability.catalog_models import CatalogDelivery, CatalogProgrammeReviews
from programme_suitability.rpl_review import digest
from programme_suitability.your_modules import learner_data
from programme_suitability.your_modules_proposal import context, validate, ProposalError


def _templates(programme_id):
    mirror = CatalogProgrammeReviews.objects.filter(programme_id=programme_id).first()
    if not mirror:
        return {}
    types = {str(row['id']): row for row in mirror.snapshot.get('types', [])}
    buckets = {'coaching': [], 'progress': []}
    for template in mirror.snapshot.get('templates', []):
        if not template.get('enabled'):
            continue
        definition = types.get(str(template.get('review_type_id')), {})
        code = str(definition.get('code') or definition.get('name') or '').casefold().replace(' ', '_').replace('-', '_')
        kind = 'progress' if code in {'progress', 'progress_review', 'pr'} else 'coaching' if code in {'mcm', 'monthly_coaching', 'monthly_coaching_meeting', 'coaching'} else None
        if kind:
            buckets[kind].append({'id': template['id'], 'name': template.get('name'), 'reviewTypeId': template.get('review_type_id'),
                                  'recurrenceInterval': template.get('recurrence_interval'), 'recurrenceUnit': template.get('recurrence_unit')})
    return {kind: rows[0] for kind, rows in buckets.items() if len(rows) == 1}


def _delivery(item, academic_id=None):
    return {'id': str(item.pk), 'academicModuleId': academic_id or str(item.module_id), 'moduleId': str(item.module_id),
            'revisionId': str(item.module_revision_id), 'name': item.module_revision.name,
            'start': item.start_date.isoformat(), 'end': item.end_date.isoformat(),
            'cohortId': str(item.group.cohort_id), 'cohortName': item.group.cohort.name,
            'groupId': str(item.group_id), 'groupName': item.group.name,
            'tutorId': str(item.tutor_id) if item.tutor_id else None}


def resolve(kind, learner_id, today=None, *, request_reads=None):
    today = today or timezone.localdate()
    source = EnrolmentUser.all_learners.only('id', 'group', 'coach_name', 'coach_email', 'programme', 'cohort').filter(pk=learner_id).first()
    if source is None:
        raise LookupError('Learner not found.')
    row = Assessment.objects.filter(learner_id=learner_id, learner_kind=kind).annotate(
        programme_definitions=KeyTransform('programmes', 'configuration'),
    ).only('id', 'learner_id', 'learner_kind', 'selected_programme', 'selection_confirmed_at',
           'review', 'modules_configuration', 'modules_selection').first()
    if row is None or not row.selection_confirmed_at:
        return {'status': 'unavailable', 'issues': [{'code': 'programme_not_confirmed', 'message': 'Confirm Programme Suitability to view the learning calendar.'}], 'deliveries': [], 'originalDeliveries': []}
    review = row.review or {}
    frozen = review.get('yourModulesProposal') or {}
    frozen_data = bool(review.get('learnerFinishCompleted') and frozen.get('data'))
    reads = request_reads if request_reads is not None else {}
    reads['learner'] = {'programme':source.programme, 'cohort':source.cohort}
    data = deepcopy(frozen['data']) if frozen_data else learner_data(kind, learner_id, today=today, require_layout=False, assessment=row, request_reads=reads)
    if data.get('status') != 'ready':
        return {'status': 'unavailable', 'issues': [{'code': 'academic_schedule_unavailable', 'message': data.get('message') or 'Academic schedule unavailable.'}], 'deliveries': [], 'originalDeliveries': []}
    state = frozen.get('state') if frozen_data else context(kind, learner_id, data, assessment=row)
    state = state or {}
    module_ids = {m['id'] for m in data.get('modules', []) if not data.get('requiresModuleSelection') or m['id'] in state.get('screening', {})}
    offerings = {o['id']: o for o in data.get('offerings', [])}
    original = [o for o in offerings.values() if o.get('home') and o['moduleId'] in module_ids]
    excluded = set(state.get('excludedModuleIds', []))
    issues = []
    proposal_complete = not excluded
    selected = [o for o in original if o['moduleId'] in (set(state.get('fixedModuleIds', [])) if excluded else module_ids)]
    if excluded:
        proposal = frozen.get('saved') or ExtendedIlr.objects.filter(learner_kind=kind, learner_id=learner_id).values_list('wizard_draft__yourModulesProposal', flat=True).first()
        if proposal:
            try:
                proposal = validate(data, state, proposal)
                proposal_complete = proposal.get('complete') is True
                selected.extend({**offerings[c['deliveryId']], 'academicModuleId': c['moduleId']} for c in proposal['selections'])
            except (ProposalError, KeyError):
                issues.append({'code': 'proposal_pending', 'message': 'Review the existing Your Modules selections before completing this proposed calendar.'})
        if not proposal or not proposal.get('complete'):
            issues.append({'code': 'proposal_incomplete', 'message': 'Some module delivery choices are still pending in Your Modules.'})
    delivery_ids = {o['id'] for o in [*original, *selected]}
    matches = {str(d.pk): d for d in CatalogDelivery.objects.filter(pk__in=delivery_ids,
        module__programme_id=data['programmeId']).select_related('group__cohort', 'module_revision').only(
            'id','module_id','group_id','module_revision_id','tutor_id','start_date','end_date_override',
            'group__id','group__cohort_id','group__name','group__cohort__id','group__cohort__name',
            'module_revision__id','module_revision__name','module_revision__weeks')}
    def project(offerings_to_read):
        result = []
        for offering in offerings_to_read:
            delivery = matches.get(offering['id'])
            if not delivery or str(delivery.module_revision_id) != offering.get('revisionId') or str(delivery.group_id) != offering.get('groupId'):
                issues.append({'code': 'delivery_changed', 'message': 'A proposed delivery no longer matches its published curriculum. Review it in Your Modules.'})
                continue
            projected = _delivery(delivery, offering.get('requiredModuleId') or offering.get('academicModuleId') or offering['moduleId'])
            projected['equivalencePending'] = not offering.get('home') and offering.get('equivalence') == 'unverified'
            result.append(projected)
        return result
    home_deliveries = project(original)
    result = {'status': 'provisional', 'programmeId': data['programmeId'], 'programmeName': data.get('programmeName'),
              'confirmedProgrammeId': row.selected_programme,
              'period': {'start': data['homeCohort']['start'], 'end': data['homeCohort']['end']}, 'homeCohort': data['homeCohort'],
              'coach': {'name': source.coach_name or '', 'email': source.coach_email or ''},
              'learnerGroup': source.group or '',
              'deliveries': project(selected), 'originalDeliveries': home_deliveries,
              'contingentDeliveries': [d for d in home_deliveries if d['academicModuleId'] in excluded],
              'meetingBasis': {'screeningReady': state.get('screeningReady') is True,
                               'hasPotentialPriorLearning': bool(excluded), 'proposalComplete': proposal_complete},
              'issues': issues, 'templates': _templates(data['programmeId']), 'report': None, 'reductions': []}
    if len(result['deliveries']) != len(module_ids - excluded) or len({d['academicModuleId'] for d in result['deliveries']}) != len(result['deliveries']):
        result['meetingBasis']['proposalComplete'] = False
    marker = review.get('trainingPlanApproval') or {}
    if marker.get('status') == 'approved':
        # The authoritative plan adapter needs the complete learner snapshot;
        # load it once only on this branch, rather than deferred fields one by one.
        source = EnrolmentUser.all_learners.get(pk=learner_id)
        report = SuitabilityRplReport.objects.filter(pk=marker.get('reportId'), learner_id=learner_id, learner_kind=kind).prefetch_related('reductions').first()
        plan = stored_training_plan(source)
        application = marker.get('application') or (report.source_versions.get('planApplication') if report else {}) or {}
        verified = (report and report.status == 'finalised' and report.report_version == marker.get('reportVersion')
                    and isinstance(plan, list) and digest(plan) == marker.get('planHash') == application.get('planHash')
                    and application.get('reportId') == report.pk and application.get('reportVersion') == report.report_version)
        approved = []
        if verified:
            # Reuse the existing canonical, read-only assignment projection. It
            # already preserves report-pinned revisions and frozen assigned dates.
            from learner_api.catalogue_training_plan import read as read_assignments
            projection = read_assignments(source)
            # A missing narrative description affects document readiness, not
            # the identity of an already approved module delivery. Keep all
            # other catalogue and assignment blockers fail-closed here.
            identity_blockers = [blocker for blocker in projection.get('blockers', [])
                                 if blocker.get('code') != 'module_description_not_recorded']
            verified = not identity_blockers and len(projection['modules']) == len(plan)
            if verified:
                approved = [{'id': entry['catalogueDeliveryId'], 'academicModuleId': entry['academicModuleId'],
                    'moduleId': entry['catalogueModuleId'], 'revisionId': entry['catalogueRevisionId'],
                    'name': entry['title'], 'start': entry['startDate'], 'end': entry['endDate'],
                    'cohortId': entry['catalogueCohortId'], 'cohortName': entry['cohortName'],
                    'groupId': entry['catalogueGroupId'], 'groupName': entry['groupName']}
                    for entry in projection['modules']]
        if verified:
            result.update(status='approved', proposedDeliveries=deepcopy(result['deliveries']), deliveries=approved, contingentDeliveries=[],
                          report={'id': report.pk, 'version': report.report_version, 'revision': application.get('reportRevision'),
                                  'decision': application.get('decision'), 'planHash': marker['planHash']},
                          reductions=[{'moduleId': r.module_id, 'moduleTitle': r.module_title, 'plannedHours': str(r.planned_hours), 'reducedHours': str(r.reduced_hours)} for r in report.reductions.all()])
            result['issues'] = [issue for issue in issues if not issue['code'].startswith('proposal') and issue['code'] != 'delivery_changed']
            if report.relevant_prior_learning and report.reduction_justified and not result['reductions']:
                result['issues'].append({'code': 'approved_reduction_details_missing', 'message': 'The applied report indicates a training reduction, but module-level reduction details are unavailable. Final assignments are displayed unchanged; staff review is required.'})
            if any(Decimal(r['reducedHours']) > 0 and r['moduleId'] in {d['academicModuleId'] for d in approved} for r in result['reductions']):
                result['issues'].append({'code': 'partial_reduction_sessions_pending', 'message': 'Approved module hours are reduced. All sessions in the final assigned delivery remain visible because the academic decision does not identify individual sessions to omit. Staff review is required.'})
        else:
            result['pendingReason'] = 'Final authoritative module assignments are not yet available or verified. The provisional calendar is retained.'
    elif SuitabilityRplReport.objects.filter(learner_id=learner_id, learner_kind=kind, status='finalised').exists():
        result['pendingReason'] = 'The report is finalised; application of the academic decision and final module assignments is pending.'
    result['fingerprint'] = digest(result)
    return result
