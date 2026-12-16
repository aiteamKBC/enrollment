"""Read-only learner schedules from current local Programme Structure.

No LMS adapters, placement, allocation or learning-plan services are used here.
The saved wizard controls step availability, not the catalogue's live dates.
"""
import logging
import json
import re
import unicodedata
from datetime import date
from zoneinfo import ZoneInfo

from django.db import DatabaseError, connections
from django.db.models import Q
from django.db.models.fields.json import KeyTransform
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.utils import timezone

from enrolment_api.auth import enrolment_login_required
from learner_api.models import EnrolmentUser, LearnerProfile
from .catalog_models import CatalogProgramme, CatalogCohort, CatalogModule, CatalogDelivery
from .enrolment_catalogue import programme_for
from .models import Assessment

KEY = 'yourModulesCatalogue'
logger = logging.getLogger(__name__)


def provisional_title_keys(name):
    """Discovery labels only, never evidence of academic equivalence.

    Accept a complete normalized label or an explicitly written parenthetical
    acronym. Never fuzzy-match partial words or guess among multiple home modules.
    """
    normalize = lambda text: ''.join(c for c in unicodedata.normalize('NFKC', text).casefold() if c.isalnum())
    keys = {normalize(name), normalize(re.sub(r'\([^)]*\)', '', name))}
    keys.update(normalize(value) for value in re.findall(r'\(([^)]+)\)', name)
                if re.fullmatch(r'[A-Za-z][A-Za-z0-9]{1,11}', value.strip()))
    return keys - {''}


def enabled(layout):
    return any(not step.get('hidden') and any(
        item.get('key') == 'block.yourModules' and not item.get('hidden')
        for item in step.get('items', [])) for step in (layout or {}).get('steps', []))


def capture_catalogue():
    """Server-owned publication data; never accept a client-provided snapshot."""
    programmes = list(CatalogProgramme.objects.filter(
        archived_at__isnull=True, status__in=('draft', 'active')).order_by('id'))
    ids = [p.pk for p in programmes]
    modules = list(CatalogModule.objects.filter(programme_id__in=ids, archived_at__isnull=True)
                   .prefetch_related('revisions').order_by('name', 'id'))
    cohorts = list(CatalogCohort.objects.filter(programme_id__in=ids, archived_at__isnull=True).order_by('id'))
    deliveries = CatalogDelivery.objects.filter(
        archived_at__isnull=True, module_id__in=[m.pk for m in modules],
        group__archived_at__isnull=True, group__cohort_id__in=[c.pk for c in cohorts],
    ).select_related('module', 'module_revision', 'group__cohort').order_by('start_date', 'id')
    offerings = []
    for d in deliveries:
        if d.module.programme_id != d.group.cohort.programme_id or d.module_revision.module_id != d.module_id:
            raise ValueError('Programme Structure contains an inconsistent module delivery. Correct it before publishing Your Modules.')
        offerings.append(dict(id=str(d.pk), programmeId=str(d.module.programme_id),
            moduleId=str(d.module_id), revisionId=str(d.module_revision_id),
            cohortId=str(d.group.cohort_id), groupId=str(d.group_id), groupName=d.group.name,
            start=d.start_date.isoformat(), end=d.end_date.isoformat()))
    return dict(format=1, publishedAt=timezone.now().isoformat(), programmes=[dict(
        id=str(p.pk), code=p.code, name=p.name, externalId=p.external_id,
        modules=[dict(id=str(m.pk), name=m.name, weeks=m.weeks,
                      revisionIds=[str(r.pk) for r in m.revisions.all()])
                 for m in modules if m.programme_id == p.pk],
        cohorts=[dict(id=str(c.pk), name=c.name, externalId=c.external_id,
                      start=c.start_date.isoformat(), end=c.effective_training_end_date.isoformat())
                 for c in cohorts if c.programme_id == p.pk],
        offerings=[o for o in offerings if o['programmeId'] == str(p.pk)],
    ) for p in programmes])


def unavailable(message, version=None):
    return dict(status='unavailable', message=message, version=version, modules=[])


def published_layout(kind, learner_id):
    from enrolment_api.wizard_layout import CONN, effective_layout
    with connections[CONN].cursor() as cursor:
        current = effective_layout(cursor, kind, learner_id, layout_keys=('steps', KEY, 'contractRollout'))
    return (current[0], current[1]) if current else (None, None)


def learner_data(kind, learner_id, today=None, *, require_layout=True, placement_using=None, scope_pathway=True, assessment=None,
                 placement_only=False, request_reads=None):
    row = assessment if assessment is not None else Assessment.objects.filter(learner_kind=kind, learner_id=learner_id).annotate(
        programme_definitions=KeyTransform('programmes', 'configuration'),
    ).only('selected_programme', 'selection_confirmed_at', 'review').first()
    if assessment is not None and (assessment.learner_kind != kind or assessment.learner_id != learner_id):
        raise ValueError('Assessment does not belong to the requested learner.')
    if not row or not row.selection_confirmed_at or not row.selected_programme:
        return unavailable('Confirm your programme in Programme Suitability before viewing Your Modules.')
    version, layout = published_layout(kind, learner_id) if require_layout else (None, {})
    if require_layout and not enabled(layout):
        return unavailable('Your Modules is not available in this saved wizard version. Admissions must publish and assign a compatible version.', version)
    # Resolve only the confirmed programme's persisted identifier/code. A change
    # in recommendation or a similar catalogue name cannot change programme.
    definitions = (row.programme_definitions if hasattr(row, 'programme_definitions')
                   else (row.configuration or {}).get('programmes', []))
    definition = next((p for p in (definitions or []) if p['id'] == row.selected_programme), {})
    selected = programme_for({'id': row.selected_programme, **definition})
    if selected is None:
        return unavailable('Your confirmed programme is unavailable in Programme Structure. Please contact admissions.', version)
    cohort_rows = list(CatalogCohort.objects.filter(programme=selected, archived_at__isnull=True).only(
        'id','programme_id','name','external_id','start_date','training_end_date','training_end_override','reference_group_id','source_status','archived_at'))
    programme = dict(id=str(selected.pk), name=selected.name, externalId=selected.external_id,
        cohorts=[dict(id=str(c.pk), name=c.name, externalId=c.external_id,
                      start=c.start_date.isoformat(), end=c.effective_training_end_date.isoformat())
                 for c in cohort_rows])
    learner = request_reads.get('learner') if request_reads is not None else None
    if learner is None:
        learner = EnrolmentUser.all_learners.using(placement_using).filter(pk=learner_id).values('programme', 'cohort').first()
    if not learner or not str(learner['cohort'] or '').strip():
        return unavailable('Your permanent home cohort has not been saved. Please contact admissions.', version)
    # Current saved placement wins over any older assignment audit. Exact scoped
    # labels are supported for legacy records, never interpreted as dates.
    profiles = list(LearnerProfile.objects.using(placement_using).filter(enrolment_id=learner_id).only('programme_id', 'cohort_id', 'group_id'))
    if request_reads is not None:
        request_reads['profiles']=[{k:getattr(p,k) for k in ('programme_id','cohort_id','group_id')} for p in profiles]
    if placement_only and len(profiles) > 1:
        return unavailable('Your saved programme and cohort placement is ambiguous. Please contact admissions.', version)
    profile = profiles[0] if len(profiles) == 1 else None
    if (profile and profile.programme_id and str(profile.programme_id) not in
            (programme['id'], programme.get('externalId'))):
        return unavailable('Your saved placement differs from your confirmed programme. Please contact admissions.', version)
    if (not profile or not profile.programme_id) and str(learner['programme'] or '').strip() != programme['name']:
        return unavailable('Your saved placement differs from your confirmed programme. Please contact admissions.', version)
    cohort_name = str(learner['cohort']).strip()
    candidates = [c for c in programme['cohorts'] if c['name'] == cohort_name]
    if profile and str(profile.programme_id) in (programme['id'], programme.get('externalId')):
        by_id = [c for c in candidates if str(profile.cohort_id) in (c['id'], c.get('externalId'))]
        if profile.cohort_id:
            candidates = by_id
    if len(candidates) != 1:
        return unavailable('Your saved home cohort cannot be verified in Programme Structure. Please contact admissions.', version)
    home = candidates[0]
    if placement_only:
        # Skills Radar shares Suitability's confirmed placement, but academic
        # coverage must not select a scheduling group or load its dates/content.
        return dict(status='ready', selectedProgramme=row.selected_programme,
                    programmeId=programme['id'], programmeName=programme['name'], homeCohort=home)
    from .allocation_service import AllocationError, _cohort_academic_signature, resolve_curriculum_group
    catalogue_cohort = next((c for c in cohort_rows if str(c.pk)==home['id']),None)
    if catalogue_cohort is None:
        return unavailable('Your saved cohort is unavailable in the current Programme Structure. Please contact admissions.', version)
    if (row.review or {}).get('allocationStatus'):
        try:
            _cohort_academic_signature(catalogue_cohort)
        except AllocationError:
            return unavailable('This cohort has inconsistent academic curricula across groups. Admissions must correct Programme Structure.', version)
    curriculum_group, curriculum_context = resolve_curriculum_group(catalogue_cohort, learner_id,
        profile_group_id=(profile.group_id if profile else '') if len(profiles)<=1 else None)
    if curriculum_group is None:
        return unavailable('This cohort has different group curricula. Admissions must select a reference curriculum before Your Modules can be shown.', version)
    try:
        start, end = date.fromisoformat(home['start']), date.fromisoformat(home['end'])
        if end < start:
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        return unavailable('Your home cohort has incomplete training dates. Please contact admissions.', version)
    today = today or timezone.localdate(timezone.now(), ZoneInfo('Europe/London'))
    cohort_by_id = {c['id']: c for c in programme['cohorts']}
    current_modules = list(CatalogModule.objects.filter(programme=selected, archived_at__isnull=True).only(
        'id', 'name', 'weeks', 'source_system', 'source_cohort_external_id', 'source_group_external_id',
        'lms_source_type', 'lms_source_id'))
    module_by_id = {str(m.pk): m for m in current_modules}
    # Local catalogue only. Reading the learner page never calls or syncs LMS.
    deliveries = CatalogDelivery.objects.filter(
        archived_at__isnull=True, module_id__in=module_by_id,
        group__cohort__programme=selected, group__cohort__archived_at__isnull=True,
        group__archived_at__isnull=True,
    ).filter(Q(group__cohort_id=home['id'])|Q(start_date__gte=max(start,today),start_date__lte=end)
    ).select_related('group', 'module_revision').only(
        'id', 'module_id', 'group_id', 'start_date', 'end_date_override',
        'group__cohort_id', 'group__name', 'module_revision__module_id', 'module_revision__weeks',
        'module_revision__ksbs', 'module_revision__weekly_topics', 'module_revision__source_curriculum',
    ).order_by('start_date', 'id')
    offerings = []
    home_module_ids = set()
    for delivery in deliveries:
        if delivery.module_revision.module_id != delivery.module_id:
            continue
        cohort = cohort_by_id.get(str(delivery.group.cohort_id))
        if not cohort:
            continue
        begins, finishes = delivery.start_date, delivery.end_date
        if finishes < begins:
            continue
        is_home = cohort['id'] == home['id']
        if is_home:
            home_module_ids.add(str(delivery.module_id))
            if delivery.group_id != curriculum_group.pk:
                continue
        # Date-only schedules have no exact teaching start time: today is the
        # earliest eligible date. Never infer a time from a group weekday.
        if not is_home and not (start <= begins <= finishes <= end and begins >= today):
            continue
        offerings.append(dict(id=str(delivery.pk), programmeId=programme['id'], moduleId=str(delivery.module_id),
            revisionId=str(delivery.module_revision_id),
            cohortId=cohort['id'], cohortName=cohort['name'], cohortStart=cohort['start'],
            groupId=str(delivery.group_id), groupName=delivery.group.name,
            start=begins.isoformat(), end=finishes.isoformat(), home=is_home, extendsWindow=finishes > end))
    # A different cohort can have a separate catalogue instance of the same
    # academic module. Link it only through a unique persisted LMS source identity;
    # titles and similar dates are not evidence of equivalence.
    lineage = {}
    delivery_by_id = {str(delivery.pk): delivery for delivery in deliveries}
    home_signatures = {}
    def academic_signature(delivery):
        revision = delivery.module_revision
        return json.dumps({'weeks': revision.weeks, 'ksbs': revision.ksbs,
                           'weeklyTopics': revision.weekly_topics,
                           'sourceCurriculum': revision.source_curriculum}, sort_keys=True)
    for offering in offerings:
        if offering['home']:
            home_signatures[offering['moduleId']] = academic_signature(delivery_by_id[offering['id']])
    for module_id in home_module_ids:
        module = module_by_id[module_id]
        key = (module.lms_source_type, module.lms_source_id)
        if all(key):
            lineage.setdefault(key, set()).add(module_id)
    for offering in offerings:
        module = module_by_id[offering['moduleId']]
        key = (module.lms_source_type, module.lms_source_id)
        candidates = lineage.get(key, set()) if all(key) else set()
        offering['academicModuleId'] = (offering['moduleId'] if offering['moduleId'] in home_module_ids else
                                        next(iter(candidates)) if len(candidates) == 1 else None)
        academic_id = offering['academicModuleId']
        if (academic_id and not offering['home'] and
                home_signatures.get(academic_id) != academic_signature(delivery_by_id[offering['id']])):
            offering['academicModuleId'] = None
        # A proposal's requirement binding is deliberately separate from academic
        # equivalence. It neither aliases records nor changes the official plan.
        relevant = {mid for mid in home_module_ids
                    if provisional_title_keys(module.name) & provisional_title_keys(module_by_id[mid].name)}
        required = academic_id or (next(iter(candidates)) if len(candidates) == 1 else None)
        if not required and len(relevant) == 1:
            required = next(iter(relevant))
        offering['requiredModuleId'] = required
        offering['equivalence'] = 'verified' if offering['academicModuleId'] else 'unverified'
        offering['relevanceBasis'] = ('catalogue_identity' if required and required == offering['moduleId'] else
                                      'source_identity' if len(candidates) == 1 else
                                      'title_candidate' if required else 'unresolved')
    # Identical dates in two delivery groups are one learner-facing date option.
    # Retain a deterministic catalogue row without exposing or reserving a group.
    seen_dates = set()
    distinct_offerings = []
    for offering in offerings:
        academic_id = offering['academicModuleId']
        key = (academic_id, offering['cohortId'], offering['start'], offering['end']) if academic_id else None
        if key is not None and key in seen_dates:
            continue
        if key is not None:
            seen_dates.add(key)
        distinct_offerings.append(offering)
    offerings = distinct_offerings
    def academic(module):
        return dict(id=str(module.pk), name=module.name, weeks=module.weeks)
    # Keep the academic table scoped to the home cohort (including unscheduled
    # home modules). Other-cohort LMS instances keep their own IDs and names;
    # they are display alternatives, never aliases inferred from similar titles.
    modules = [academic(m) for m in current_modules if str(m.pk) in home_module_ids
        or m.source_cohort_external_id in {home['id'], home.get('externalId') or home['id']}
        or (m.source_system == 'manual' and not m.source_cohort_external_id and not m.source_group_external_id)]
    primary_ids = {m['id'] for m in modules}
    alternative_ids = {o['moduleId'] for o in offerings if not o['home']} - primary_ids
    from .pathway_catalogue import scope_proposal
    result = dict(status='ready', version=version, source='programme-structure',
        selectedProgramme=row.selected_programme, programmeId=programme['id'], programmeName=programme['name'],
        homeCohort=home, evaluatedOn=today.isoformat(), modules=modules, offerings=offerings,
        alternativeModules=[academic(module_by_id[mid]) for mid in sorted(alternative_ids)],
        curriculumContext=curriculum_context,
        # A saved PCP selection must be scoped using the existing academic IDs
        # and verified module identity on the client. Missing data is not all electives.
        requiresModuleSelection=row.selected_programme == 'PCP_L6')
    return scope_proposal(row, result) if scope_pathway else result


@enrolment_login_required
def your_modules(request, kind, learner_id):
    from .views import learner_record
    if request.method != 'GET':
        return JsonResponse({'error': 'Method not allowed.'}, status=405)
    try:
        if learner_record(kind, learner_id) is None:
            return JsonResponse({'error': 'Not found.'}, status=404)
        row = Assessment.objects.filter(learner_kind=kind, learner_id=learner_id).annotate(
            programme_definitions=KeyTransform('programmes', 'configuration')).only(
                'learner_kind', 'learner_id', 'selected_programme', 'selection_confirmed_at', 'review',
                'modules_configuration', 'modules_configuration_version', 'modules_selection').first()
        review = row.review if row and isinstance(row.review, dict) else {}
        submitted = review.get('yourModulesProposal')
        if review.get('learnerFinishCompleted') and isinstance(submitted, dict) and submitted.get('data') and submitted.get('saved'):
            data = {**submitted['data'], 'proposalContext': submitted['state'],
                    'submittedProposal': submitted['saved'], 'proposalStatus': 'approved' if submitted.get('status') == 'assessed' else 'under_review'}
        else:
            data = learner_data(kind, learner_id, assessment=row)
        data['trainingPlanStatus'] = (review.get('trainingPlanApproval') or {}).get('status')
        if data['status'] == 'ready' and not data.get('submittedProposal'):
            from .your_modules_proposal import context
            data['proposalContext'] = context(kind, learner_id, data, assessment=row)
    except LookupError:
        data = unavailable('Your saved wizard publication is unavailable. Please contact admissions.')
    except (DatabaseError, ValueError, KeyError, TypeError):
        logger.exception('Your Modules read failed learner_id=%s kind=%s', learner_id, kind)
        return JsonResponse({'error': 'Could not load Your Modules. Please retry.'}, status=503)
    response = JsonResponse(data)
    response['Cache-Control'] = 'private, no-store'
    return response


@enrolment_login_required
@csrf_protect
def cohort_curriculum_review(request, kind, learner_id):
    if request.method not in {'GET', 'PUT'} or kind != 'apprenticeship':
        return JsonResponse({'error': 'Method not allowed.'}, status=405)
    account = getattr(request, 'login_account', None)
    if not account or account.role != 'learner' or account.subject_type != 'learner' or account.subject_id != learner_id:
        return JsonResponse({'error': 'Learner access required.'}, status=403)
    if request.method == 'GET':
        row = Assessment.objects.filter(learner_id=learner_id, learner_kind=kind).only('review').first()
        marker = (row.review or {}).get('cohortReview') if row else None
        return JsonResponse(marker if isinstance(marker, dict) else {'status': 'none'})
    try:
        body = json.loads(request.body or b'{}')
        if not isinstance(body, dict) or set(body) != {'step', 'cohortId'}:
            raise ValueError()
        from .allocation_service import acknowledge_cohort_review, AllocationError
        return JsonResponse(acknowledge_cohort_review(learner_id, body['step'], body['cohortId']))
    except (ValueError, TypeError, KeyError):
        return JsonResponse({'error': 'Provide the review step and current cohort.'}, status=400)
    except AllocationError as exc:
        return JsonResponse({'error': str(exc), 'code': exc.code}, status=409)
