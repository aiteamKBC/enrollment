import json
import logging
import re
from decimal import Decimal
from functools import partial, wraps

from django.db import DatabaseError, IntegrityError, transaction
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Count, Prefetch, Q
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods
from django.views.decorators.cache import never_cache
from rest_framework.exceptions import ValidationError
from rest_framework.fields import UUIDField

from enrolment_api.auth import enrolment_login_required
from login.identity import accesses_for_staff
from programme_suitability.catalog_models import CatalogCohort, CatalogDelivery, CatalogGroup, CatalogModuleRevision, CatalogProgramme, CatalogSourceLink
from programme_suitability import allocation_service
from programme_suitability.catalog_lms import (
    CatalogLmsError, _actor, apply_updates, approve_import, check_updates, preview_import, repin_future_deliveries,
)
from programme_suitability.catalog_pricing import price_programme, written_agreement_costs
from programme_suitability.catalog_readiness import catalogue_lms_schema_ready, catalogue_schema_ready
from programme_suitability.catalog_serializers import (
    CohortSerializer, DeliverySerializer, GroupSerializer, KsbSerializer, ModuleSerializer,
    ModuleCommercialCountsSerializer, ProgrammeListSerializer, ProgrammeSerializer,
)
from programme_suitability.catalog_services import staff_members, write_module_content
from programme_suitability import catalog_sync
from programme_suitability.catalog_models import CatalogLmsSyncRun
from programme_suitability.permissions import is_staff
from programme_suitability import staff_assignments
from enrollment_service.lms_readonly import LmsReadUnavailable


RESOURCES = {
    'cohorts': CohortSerializer,
    'groups': GroupSerializer,
    'deliveries': DeliverySerializer,
    'modules': ModuleSerializer,
    'ksbs': KsbSerializer,
}


logger = logging.getLogger(__name__)


class CatalogError(Exception):
    def __init__(self, message, status, **details):
        super().__init__(message)
        self.status = status
        self.details = details


def catalog_access(view=None, *, requires_schema=True):
    if view is None:
        return partial(catalog_access, requires_schema=requires_schema)

    @never_cache
    @enrolment_login_required
    @csrf_protect
    @wraps(view)
    def guarded(request, *args, **kwargs):
        if not is_staff(request):
            return JsonResponse({'error': 'Admissions staff access required.'}, status=403)
        try:
            if requires_schema and not catalogue_schema_ready():
                raise CatalogError('The Programme Catalogue database setup is required.',
                                   503, code='catalog_schema_not_ready')
            return view(request, *args, **kwargs)
        except CatalogError as exc:
            return JsonResponse({'error': str(exc), **exc.details}, status=exc.status)
        except CatalogLmsError as exc:
            return JsonResponse({'error': str(exc), 'code': exc.code, **exc.details}, status=exc.status)
        except allocation_service.AllocationError as exc:
            return JsonResponse({'error': str(exc), 'code': exc.code}, status=409)
        except LmsReadUnavailable as exc:
            return JsonResponse({
                'error': 'The LMS source is temporarily unavailable. No catalogue data was changed.',
                'code': exc.code,
            }, status=503)
        except ValidationError as exc:
            return JsonResponse({'error': 'Check the submitted fields.', 'fields': exc.detail}, status=400)
        except IntegrityError:
            return JsonResponse({'error': 'The change conflicts with an existing record. Refresh and try again.'}, status=409)
        except DatabaseError:
            logger.exception('Programme catalogue database request failed.')
            return JsonResponse({'error': 'The catalogue database request failed. Try again.',
                                 'code': 'catalog_database_error'}, status=503)
    return guarded


@catalog_access(requires_schema=False)
@require_http_methods(['GET'])
def catalogue_readiness(request):
    return JsonResponse({'state': 'ready' if catalogue_schema_ready() else 'schema_not_ready'})


def body(request):
    def invalid_constant(_value):
        raise ValueError

    try:
        data = json.loads(request.body, parse_float=Decimal, parse_constant=invalid_constant)
    except (ValueError, RecursionError) as exc:
        raise CatalogError('Request body must be valid JSON.', 400) from exc
    if not isinstance(data, dict):
        raise CatalogError('Request body must be a JSON object.', 400)
    return data


def require_allocation_admin(request):
    account = getattr(request, 'login_account', None)
    user = getattr(request, 'user', None)
    if not (account and account.is_active and account.role == 'admin'
            or account is None and user and user.is_authenticated and user.is_superuser):
        raise CatalogError('Administrator access is required for learner allocation.', 403)


@catalog_access
@require_http_methods(['GET'])
def assignment_staff_options(request):
    kind=request.GET.get('kind','coach')
    if kind not in ('coach','tutor'):
        raise ValidationError({'kind':'Choose coach or tutor.'})
    return JsonResponse({'staff':staff_assignments.directory(kind)})


@catalog_access
@require_http_methods(['GET','PATCH'])
def staff_assignment(request, programme_id, resource, record_id):
    if resource not in ('groups','deliveries'):
        raise CatalogError('Assignment not found.',404)
    if not staff_assignments.ready():
        raise CatalogError('Local staff assignment setup is awaiting migration approval.',503,code='staff_assignment_setup_required')
    if resource=='groups':
        query=CatalogGroup.objects.filter(pk=record_id,cohort__programme_id=programme_id)
    else:
        query=CatalogDelivery.objects.filter(pk=record_id,group__cohort__programme_id=programme_id)
    record=query.first()
    if not record:
        raise CatalogError('Assignment not found.',404)
    programme=record.cohort.programme if resource=='groups' else record.group.cohort.programme
    if resource=='deliveries' and programme.code not in ('PROG-PCP-L6','PROG-APM-L4','PROG-20260907141619067932') and programme.external_id not in ('PROG-PCP-L6','PROG-APM-L4','PROG-20260907141619067932'):
        raise CatalogError('Local Tutor assignment is available for PCP and APM deliveries only.',400)
    if request.method=='GET':
        return JsonResponse(staff_assignments.describe(record))
    account=getattr(request,'login_account',None)
    user=getattr(request,'user',None)
    if not (account and account.is_active and account.role=='admin' or account is None and user and user.is_authenticated and user.is_superuser):
        raise CatalogError('Administrator access is required to change staff assignments.',403)
    data=body(request)
    if set(data)!={'staff_id','revision'}:
        raise ValidationError({'assignment':'Provide only staff_id and the saved assignment revision.'})
    actor=f'account:{account.pk}' if account else f'django-admin:{user.pk}'
    try:
        return JsonResponse(staff_assignments.assign(query,data['staff_id'],data['revision'],actor))
    except DjangoValidationError as exc:
        raise ValidationError(getattr(exc,'message_dict',None) or exc.messages) from exc


@catalog_access
@require_http_methods(['GET', 'PATCH'])
def cohort_intake(request, programme_id, cohort_id):
    cohort = find(CatalogCohort.objects.select_related('programme').filter(programme_id=programme_id), cohort_id)
    if request.method == 'GET':
        return JsonResponse({'referenceGroupId': cohort.reference_group_id,
                             **allocation_service.curriculum_reference_options(cohort)})
    require_allocation_admin(request)
    data = body(request)
    if set(data) != {'reference_group_id'}:
        raise ValidationError({'reference_group_id': 'Provide the reference curriculum group.'})
    if data['reference_group_id']:
        data['reference_group_id'] = str(UUIDField().run_validation(data['reference_group_id']))
    with transaction.atomic():
        cohort = CatalogCohort.objects.select_for_update().get(pk=cohort_id, programme_id=programme_id)
        options = allocation_service.curriculum_reference_options(cohort)
        reference = None
        if data['reference_group_id']:
            if not options['referenceRequired'] or data['reference_group_id'] not in options['eligibleGroupIds']:
                raise ValidationError({'reference_group_id': 'Choose a group with a pinned curriculum in this cohort.'})
            reference = CatalogGroup.objects.get(pk=data['reference_group_id'])
        cohort.reference_group = reference
        cohort.save(update_fields=['reference_group', 'updated_at'])
    return JsonResponse({'referenceGroupId': str(reference.pk) if reference else None, **options})


@catalog_access
@require_http_methods(['GET', 'PATCH'])
def group_allocation_settings(request, programme_id, group_id):
    group = find(CatalogGroup.objects.select_related('cohort__programme').filter(
        cohort__programme_id=programme_id), group_id)
    if request.method == 'PATCH':
        require_allocation_admin(request)
        data = body(request)
        if set(data) != {'maximum_capacity', 'accept_new_learners'}:
            raise ValidationError({'allocation': 'Provide maximum capacity and acceptance.'})
        return JsonResponse(allocation_service.configure_group(group_id, **data))
    return JsonResponse(allocation_service.group_availability(group))


@catalog_access
@require_http_methods(['GET', 'POST'])
def cohort_membership_verification(request, programme_id, cohort_id):
    require_allocation_admin(request)
    cohort = find(CatalogCohort.objects.select_related('programme').filter(programme_id=programme_id), cohort_id)
    if request.method == 'GET':
        return JsonResponse(allocation_service.membership_report(cohort))
    data = body(request)
    if set(data) != {'members_by_group', 'evidence'}:
        raise ValidationError({'roster': 'Provide the selected group roster and evidence.'})
    return JsonResponse(allocation_service.verify_memberships(
        cohort.pk, data['members_by_group'], actor=_actor(request), evidence=data['evidence'],
    ))


@catalog_access
@require_http_methods(['GET', 'POST'])
def learner_allocation(request, learner_id):
    if request.method == 'GET':
        return JsonResponse(allocation_service.allocation_payload(learner_id))
    require_allocation_admin(request)
    data = body(request)
    if set(data) != {'cohort_id', 'group_id', 'reason'}:
        raise ValidationError({'allocation': 'Provide cohort, group and reason.'})
    data['cohort_id'] = str(UUIDField().run_validation(data['cohort_id']))
    if data['group_id']:
        data['group_id'] = str(UUIDField().run_validation(data['group_id']))
    if not isinstance(data['reason'], str):
        raise ValidationError({'reason': 'Enter a reason.'})
    allocation_service.manual_change(
        learner_id, data['cohort_id'], data['group_id'], actor=_actor(request), reason=data['reason'],
    )
    return JsonResponse(allocation_service.allocation_payload(learner_id))


@catalog_access
@require_http_methods(['POST'])
def learner_allocation_withdraw(request, learner_id):
    require_allocation_admin(request)
    data = body(request)
    if set(data) != {'reason'}:
        raise ValidationError({'reason': 'Provide a withdrawal reason.'})
    if not isinstance(data['reason'], str):
        raise ValidationError({'reason': 'Enter a reason.'})
    allocation_service.withdraw(learner_id, actor=_actor(request), reason=data['reason'])
    return JsonResponse(allocation_service.allocation_payload(learner_id))


def lms_body(request):
    data = body(request)
    if not catalogue_lms_schema_ready():
        raise CatalogError(
            'LMS source linking requires the prepared Catalogue migration before it can store links.',
            503, code='catalog_lms_schema_not_ready',
        )
    return data


def lms_scope(data):
    allowed = {'programme_id', 'cohort_start_date', 'standard_ref', 'standard_version'}
    unknown = set(data) - allowed
    if unknown:
        raise ValidationError({key: 'This field is not accepted.' for key in sorted(unknown)})
    programme_id = (data.get('programme_id') or '').strip()
    standard_ref = (data.get('standard_ref') or '').strip() or None
    standard_version = (data.get('standard_version') or '').strip() or None
    if not programme_id:
        raise ValidationError({'programme_id': 'Programme ID is required.'})
    if (standard_ref is None) != (standard_version is None):
        raise ValidationError({'standard': 'Choose both the standard and version.'})
    # cohort_start_date is accepted only so an older client can transition; the
    # full-programme reader never applies it.
    return programme_id, None, standard_ref, standard_version


def find(queryset, pk):
    record = queryset.filter(pk=pk).first()
    if record is None:
        raise CatalogError('Record not found in this programme catalogue.', 404)
    return record


def check_revision(request, record):
    expected = request.headers.get('If-Match')
    if expected is None:
        raise CatalogError('Reload this record before changing it.', 428, code='catalog_revision_required')
    match = re.fullmatch(r'"([1-9][0-9]{0,18})"', expected)
    if match is None:
        raise CatalogError('If-Match must contain a quoted record revision.', 400)
    if int(match.group(1)) != record.revision:
        raise CatalogError('Another change was saved after you opened this record. Reload the latest version before trying again.',
                           409, code='catalog_revision_conflict', current_revision=record.revision)


def save(serializer_class, data, instance=None, *, programme=None, parent_fields=None):
    serializer = serializer_class(
        instance, data=data, partial=instance is not None, context={'programme': programme},
    )
    serializer.is_valid(raise_exception=True)
    fields = dict(parent_fields or {})
    if instance is not None:
        fields['revision'] = instance.revision + 1
    serializer.save(**fields)
    return JsonResponse(serializer.data, status=200 if instance is not None else 201)


def import_ksbs(data, programme):
    if data.keys() != {'ksbs'}:
        raise ValidationError({'ksbs': 'Submit only the KSB rows for a bulk import.'})
    serializer = KsbSerializer(data=data['ksbs'], many=True, allow_empty=False, context={'programme': programme})
    serializer.is_valid(raise_exception=True)
    codes = [row['code'] for row in serializer.validated_data]
    if len(codes) != len(set(codes)):
        raise ValidationError({'ksbs': 'Each imported KSB must have a distinct code.'})
    serializer.save(programme=programme)
    return JsonResponse({'ksbs': serializer.data}, status=201)


def archive(record, **changes):
    if isinstance(record, CatalogGroup) and allocation_service.has_active_assignments(record):
        raise CatalogError('Resolve active learner assignments before archiving this group.', 409,
                           code='group_has_assignments')
    if isinstance(record, CatalogCohort) and any(
            allocation_service.has_active_assignments(group)
            for group in record.groups.select_related('cohort__programme').all()):
        raise CatalogError('Resolve active learner assignments before archiving this cohort.', 409,
                           code='cohort_has_assignments')
    if not record.archived_at:
        record.archived_at = timezone.now()
        record.revision += 1
        for field, value in changes.items():
            setattr(record, field, value)
        record.save(update_fields=['archived_at', 'updated_at', 'revision', *changes])
    return HttpResponse(status=204)


def require_current(*records):
    if any(record.archived_at for record in records):
        raise CatalogError('Archived records and their descendants cannot be edited.', 409)


def require_manual(*records):
    if any(record.source_system != 'manual' for record in records):
        raise CatalogError('Source-owned records are read-only in the manual catalogue.', 409)


def save_lms_module_counts(request, module):
    """Revise Enrolment-owned counts without editing source curriculum or history."""
    if module.source_system != 'lms':
        raise CatalogError('Only linked LMS modules use this count editor.', 409)
    link = CatalogSourceLink.objects.select_for_update().filter(
        source_system='lms', local_entity_type='module_template', local_record_id=module.pk,
    ).first()
    if link is None or link.local_revision != module.revision:
        raise CatalogError('The module link changed. Reload before editing its counts.',
                           409, code='catalog_revision_conflict')
    serializer = ModuleCommercialCountsSerializer(data=body(request))
    serializer.is_valid(raise_exception=True)
    values = serializer.validated_data
    if module.reviews == values['reviews'] and module.books == values['books']:
        return JsonResponse(ModuleSerializer(module).data)

    module.reviews, module.books = values['reviews'], values['books']
    module.revision += 1
    module.save(update_fields=['reviews', 'books', 'revision', 'updated_at'])
    new_revision = write_module_content(module)
    module.latest_revisions = [new_revision]
    repin_future_deliveries(module, new_revision)
    link.local_revision = module.revision
    link.save(update_fields=['local_revision', 'updated_at'])
    return JsonResponse(ModuleSerializer(module).data)


def records(programme, resource):
    if resource == 'groups':
        # Catalogue serializers do not consume local staff administration data.
        # Keep their SELECT independent of assignment setup/service availability.
        return CatalogGroup.objects.filter(cohort__programme=programme).select_related('cohort').defer(
            'local_skills_coach','staff_assignment_revision','staff_assignment_history')
    if resource == 'deliveries':
        return CatalogDelivery.objects.filter(group__cohort__programme=programme).select_related('group__cohort', 'module_revision').defer(
            'local_tutor','staff_assignment_revision','staff_assignment_history',
            'group__local_skills_coach','group__staff_assignment_revision','group__staff_assignment_history')
    if resource == 'modules':
        return programme.curriculum_modules.prefetch_related(
            'ksbs', 'weekly_topics',
            Prefetch('revisions', CatalogModuleRevision.objects.only('id', 'module_id', 'number', 'ksbs')[:1], to_attr='latest_revisions'),
        )
    return getattr(programme, resource).all()


@catalog_access
@require_http_methods(['GET', 'POST'])
def programmes(request):
    if request.method == 'GET':
        active_cohorts = Q(archived_at__isnull=True, cohorts__archived_at__isnull=True)
        active_groups = active_cohorts & Q(cohorts__groups__archived_at__isnull=True)
        active_deliveries = active_groups & Q(cohorts__groups__deliveries__archived_at__isnull=True)
        records = CatalogProgramme.objects.annotate(
            cohort_count=Count('cohorts', distinct=True, filter=active_cohorts),
            group_count=Count('cohorts__groups', distinct=True, filter=active_groups),
            scheduled_module_count=Count('cohorts__groups__deliveries', distinct=True, filter=active_deliveries),
        )
        return JsonResponse({'programmes': ProgrammeListSerializer(records, many=True).data})
    with transaction.atomic():
        return save(ProgrammeSerializer, body(request))


@catalog_access
@require_http_methods(['GET', 'PATCH', 'DELETE'])
def programme_detail(request, programme_id):
    if request.method == 'GET':
        programme = find(CatalogProgramme.objects.all(), programme_id)
        data = {'programme': ProgrammeSerializer(programme).data}
        for resource, serializer in RESOURCES.items():
            data[resource] = serializer(records(programme, resource), many=True).data
        return JsonResponse(data)

    with transaction.atomic():
        programme = find(CatalogProgramme.objects.select_for_update(), programme_id)
        require_manual(programme)
        check_revision(request, programme)
        if request.method == 'DELETE':
            return archive(programme, status=CatalogProgramme.Status.ARCHIVED)
        require_current(programme)
        return save(ProgrammeSerializer, body(request), programme)


@catalog_access
@require_http_methods(['GET', 'POST'])
def programme_reviews(request, programme_id):
    from programme_suitability.catalog_reviews import (
        get_programme_reviews, programme_link, reviews_schema_ready, sync_programme_reviews,
    )
    from enrollment_service.lms_programme_reviews_source import ReviewsSourceError

    programme = find(CatalogProgramme.objects.all(), programme_id)
    try:
        programme_link(programme)
        if not reviews_schema_ready():
            return JsonResponse({
                'error': 'The Enrolment Corner Reviews storage migration is awaiting approval. LMS was not modified.',
                'code': 'reviews_schema_not_ready',
            }, status=503)
        if request.method == 'POST':
            return JsonResponse(sync_programme_reviews(programme))
        enabled = request.GET.get('enabled')
        if enabled not in (None, 'true', 'false'):
            raise CatalogError('Enabled must be true or false.', 400)
        return JsonResponse(get_programme_reviews(
            programme, template_id=request.GET.get('template_id'), review_type_id=request.GET.get('review_type_id'),
            enabled=None if enabled is None else enabled == 'true',
        ))
    except ReviewsSourceError as exc:
        return JsonResponse({'error': str(exc), 'code': exc.code, **exc.details},
                            status=409 if exc.code.startswith('reviews_mapping') else 503)


@catalog_access
@require_http_methods(['PATCH'])
def programme_details(request, programme_id):
    """Local card fields remain editable for both manual and LMS programmes."""
    from programme_suitability.catalog_serializers import ProgrammeDetailsSerializer
    with transaction.atomic():
        programme = find(CatalogProgramme.objects.select_for_update(), programme_id)
        require_current(programme)
        check_revision(request, programme)
        serializer = ProgrammeDetailsSerializer(programme, data=body(request), partial=True)
        serializer.is_valid(raise_exception=True)
        previous_revision = programme.revision
        local_description = programme.description_is_local or (
            programme.source_system == 'lms' and 'description' in serializer.validated_data
            and serializer.validated_data['description'] != programme.description
        )
        serializer.save(revision=previous_revision + 1, description_is_local=local_description)
        # These edits change only Enrolment-owned fields. Preserve any existing
        # source conflict, but don't create a new one for a local card edit.
        CatalogSourceLink.objects.filter(
            local_entity_type='programme', local_record_id=programme.pk,
            source_entity_type='programme', local_revision=previous_revision,
        ).update(local_revision=programme.revision)
        return JsonResponse(ProgrammeSerializer(programme).data)


@catalog_access
@require_http_methods(['GET', 'POST', 'PATCH', 'DELETE'])
def programme_records(request, programme_id, resource, record_id=None):
    serializer = RESOURCES.get(resource)
    if serializer is None:
        raise CatalogError('Unknown catalogue resource.', 404)
    allowed = ('GET', 'POST') if record_id is None else ('GET', 'PATCH', 'DELETE')
    if request.method not in allowed:
        return HttpResponse(status=405, headers={'Allow': ', '.join(allowed)})
    if request.method == 'GET':
        programme = find(CatalogProgramme.objects.all(), programme_id)
        queryset = records(programme, resource)
        if record_id is None:
            return JsonResponse({resource: serializer(queryset, many=True).data})
        return JsonResponse(serializer(find(queryset, record_id)).data)

    with transaction.atomic():
        programme = find(CatalogProgramme.objects.select_for_update(), programme_id)
        require_current(programme)
        counts_edit = (request.method == 'PATCH' and record_id is not None and
                       resource == 'modules' and programme.source_system == 'lms')
        if not counts_edit:
            require_manual(programme)
        if record_id is None:
            data = body(request)
            if resource == 'ksbs' and 'ksbs' in data:
                return import_ksbs(data, programme)
            parents = {'programme': programme} if resource in ('cohorts', 'modules', 'ksbs') else {}
            return save(serializer, data, programme=programme, parent_fields=parents)
        record = find(records(programme, resource), record_id)
        check_revision(request, record)
        require_current(record)
        if counts_edit:
            return save_lms_module_counts(request, record)
        require_manual(record)
        if resource == 'groups':
            require_current(record.cohort)
            require_manual(record.cohort)
        if resource == 'deliveries':
            require_current(record.group.cohort, record.group)
            require_manual(record.group.cohort, record.group)
        if request.method == 'DELETE':
            if resource == 'modules' and not record.archived_at and record.deliveries.filter(
                archived_at__isnull=True, group__archived_at__isnull=True, group__cohort__archived_at__isnull=True,
            ).exists():
                raise CatalogError('Archive the active deliveries before archiving this curriculum module.', 409)
            return archive(record)
        return save(serializer, body(request), record, programme=programme)


@catalog_access
@require_http_methods(['GET', 'PATCH'])
def programme_pricing(request, programme_id):
    with transaction.atomic():
        programme = find(CatalogProgramme.objects.select_for_update(), programme_id)
        if request.method == 'PATCH':
            from programme_suitability.catalog_serializers import ProgrammePricingSerializer
            require_current(programme)
            check_revision(request, programme)
            serializer = ProgrammePricingSerializer(programme, data=body(request), partial=True)
            serializer.is_valid(raise_exception=True)
            previous_revision = programme.revision
            serializer.save(revision=previous_revision + 1)
            CatalogSourceLink.objects.filter(
                local_entity_type='programme', local_record_id=programme.pk,
                source_entity_type='programme', local_revision=previous_revision,
            ).update(local_revision=programme.revision)
            return JsonResponse(ProgrammeSerializer(programme).data)
        group = None
        pinned_revisions = []
        if 'group_id' in request.GET:
            require_current(programme)
            try:
                group_id = UUIDField().run_validation(request.GET['group_id'])
            except ValidationError as exc:
                raise ValidationError({'group_id': exc.detail}) from exc
            group = find(records(programme, 'groups').filter(
                archived_at__isnull=True, cohort__archived_at__isnull=True,
            ), group_id)
            pinned_revisions = [
                delivery.module_revision for delivery in group.deliveries.select_related('module_revision').filter(
                    archived_at__isnull=True,
                )
            ]
        quote = price_programme(programme, group, pinned_revisions)
    return JsonResponse({'pricing': quote, 'written_agreement_costs': written_agreement_costs(quote)})


@catalog_access
@require_http_methods(['GET'])
def staff_options(request):
    result = {'coaches': [], 'tutors': []}
    for staff in staff_members():
        grants = accesses_for_staff(staff)
        for role, key in [('coach', 'coaches'), ('tutor', 'tutors')]:
            if role in grants:
                result[key].append({'id': str(staff.uuid), 'name': staff.username.strip(), 'email': (staff.email or '').strip()})
    return JsonResponse(result)


@catalog_access
@require_http_methods(['GET'])
def lms_readiness(request):
    return JsonResponse({
        'state': 'ready' if catalogue_lms_schema_ready() else 'link_schema_not_ready',
        'source': {
            'system': 'LMS', 'project_id': 'green-term-97168878',
            'branch_id': 'br-raspy-sky-abvs8lq9', 'read_only': True,
        },
    })


@catalog_access
@require_http_methods(['POST'])
def lms_preview(request):
    data = body(request)
    values = lms_scope(data)
    link_schema_ready = catalogue_lms_schema_ready()
    result = preview_import(*values, links_ready=link_schema_ready)
    result['link_schema_ready'] = link_schema_ready
    if not result['link_schema_ready']:
        result['can_import'] = False
        result['missing_fields'].append('Apply migration 0019 before approving persistent LMS imports.')
    return JsonResponse(result)


@catalog_access
@require_http_methods(['POST'])
def lms_import(request):
    data = lms_body(request)
    allowed = {
        'programme_id', 'cohort_start_date', 'standard_ref', 'standard_version',
        'preview_fingerprint', 'pricing', 'module_counts', 'acknowledge_performance_warnings',
    }
    if set(data) - allowed:
        raise ValidationError({key: 'This field is not accepted.' for key in sorted(set(data) - allowed)})
    scope = lms_scope({key: data.get(key) for key in (
        'programme_id', 'cohort_start_date', 'standard_ref', 'standard_version',
    )})
    fingerprint = data.get('preview_fingerprint', '')
    if not re.fullmatch(r'[0-9a-f]{64}', fingerprint):
        raise ValidationError({'preview_fingerprint': 'Preview the LMS import before approval.'})
    result = approve_import(
        fingerprint, *scope, data.get('pricing'), _actor(request),
        module_counts=data.get('module_counts'),
        acknowledge_performance_warnings=data.get('acknowledge_performance_warnings') is True,
    )
    return JsonResponse(result, status=201 if result['created'] else 200)


@catalog_access
@require_http_methods(['GET'])
def lms_link_status(request, programme_id):
    if not catalogue_lms_schema_ready():
        return JsonResponse({'linked': False, 'state': 'link_schema_not_ready'})
    programme = find(CatalogProgramme.objects.all(), programme_id)
    from programme_suitability.catalog_models import CatalogSourceLink
    link = CatalogSourceLink.objects.filter(local_entity_type='programme', local_record_id=programme.pk).first()
    return JsonResponse({'linked': bool(link), 'last_synced_at': link.last_synced_at if link else None})


@catalog_access
@require_http_methods(['POST'])
def lms_check_updates(request, programme_id):
    lms_body(request)
    programme = find(CatalogProgramme.objects.all(), programme_id)
    return JsonResponse(catalog_sync.check(programme))


@catalog_access
@require_http_methods(['GET', 'PATCH'])
def lms_sync_settings(request, programme_id):
    programme = find(CatalogProgramme.objects.all(), programme_id)
    setting = catalog_sync.get_setting(programme)
    if request.method == 'PATCH':
        data = body(request)
        if set(data) != {'enabled', 'interval_value', 'interval_unit', 'mode'}:
            raise ValidationError({'sync': 'Submit enabled, interval value, unit and mode.'})
        account = getattr(request, 'login_account', None)
        user = getattr(request, 'user', None)
        administrator = account.role == 'admin' if account else bool(user and user.is_superuser)
        if data['mode'] == 'safe_auto' and not administrator:
            raise CatalogError('Administrator access is required to enable automatic application.', 403)
        try:
            setting = catalog_sync.configure(programme, **data)
        except Exception as exc:
            from django.core.exceptions import ValidationError as DjangoValidationError
            if isinstance(exc, DjangoValidationError):
                raise ValidationError(exc.message_dict) from exc
            raise
    last_applied = (CatalogLmsSyncRun.objects.filter(programme=programme, status='success', applied__gt=0)
                    .order_by('-created_at').values_list('created_at', flat=True).first())
    runs = CatalogLmsSyncRun.objects.filter(programme=programme).order_by('-created_at')[:20]
    return JsonResponse({
        'enabled': setting.enabled, 'interval_value': setting.interval_value,
        'interval_unit': setting.interval_unit, 'mode': setting.mode,
        'last_success_at': setting.last_success_at, 'last_applied_at': last_applied,
        'next_sync_at': setting.next_sync_at,
        'status': setting.status, 'pending_changes': setting.pending_changes,
        'last_error': setting.last_error,
        'history': [{'id': str(run.pk), 'kind': run.kind, 'status': run.status,
                     'detected': run.detected, 'applied': run.applied,
                     'error_code': run.error_code, 'created_at': run.created_at} for run in runs],
    })


@catalog_access
@require_http_methods(['POST'])
def lms_apply_updates(request, programme_id):
    data = lms_body(request)
    if set(data) != {'preview_fingerprint', 'selected_keys', 'archive_keys', 'programme_revision'}:
        raise ValidationError({'request': 'Submit the update fingerprint, selected changes, explicit archives and programme revision only.'})
    fingerprint = data.get('preview_fingerprint')
    selected = data.get('selected_keys')
    archive_keys = data.get('archive_keys')
    revision = data.get('programme_revision')
    if not re.fullmatch(r'[0-9a-f]{64}', fingerprint or ''):
        raise ValidationError({'preview_fingerprint': 'Check for LMS updates again.'})
    if not isinstance(selected, list) or len(selected) > 500 or any(
        not isinstance(item, str) or len(item) > 500 for item in selected
    ):
        raise ValidationError({'selected_keys': 'Choose valid LMS changes.'})
    if not isinstance(archive_keys, list) or len(archive_keys) > 500 or any(
        not isinstance(item, str) or len(item) > 500 for item in archive_keys
    ):
        raise ValidationError({'archive_keys': 'Choose valid missing records to archive.'})
    if not selected and not archive_keys:
        raise ValidationError({'selected_keys': 'Choose at least one change or explicit archive.'})
    if type(revision) is not int or revision < 1:
        raise ValidationError({'programme_revision': 'Reload the programme before applying changes.'})
    programme = find(CatalogProgramme.objects.all(), programme_id)
    return JsonResponse(catalog_sync.approve(
        programme, fingerprint, selected, _actor(request), revision, archive_keys=archive_keys,
    ))
