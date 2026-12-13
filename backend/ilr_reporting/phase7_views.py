"""Permissioned and opt-in ILR management endpoints."""
import json
import uuid

from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.db import DatabaseError, IntegrityError
from django.http import HttpResponse, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from enrolment_api.auth import enrolment_login_required
from .provider_access import provider_scope
from programme_suitability.phase7_models import IlrBatch, IlrXmlArtifact
from .learner_views import _capability
from .phase4b_service import Phase4bError
from .phase7_batch import batch_detail, batch_row, generate_batch, management_list, preview_batch
from .template_views import _actor


def _gate(request, action='view'):
    if not (getattr(settings, 'ILR_PHASE7_BATCH_ENABLED', False) and
            getattr(settings, 'ILR_PHASE4B_PERSISTENCE_ENABLED', False)):
        return JsonResponse({'error': 'ILR Management is not enabled'}, status=503)
    user = getattr(request, 'user', None)
    account = getattr(request, 'login_account', None)
    privileged = getattr(user, 'is_superuser', False) or getattr(account, 'role', None) == 'admin'
    permission = {'generate': 'generate_ilr_batch', 'download': 'download_ilr_batch',
                  'exclude': 'manage_ilr_exclusion'}.get(action)
    allowed = _capability(request, 'view') if action == 'view' else (
        privileged or bool(user and user.is_authenticated and
                           user.has_perm(f'programme_suitability.{permission}')))
    if not allowed:
        return JsonResponse({'error': 'ILR Management permission required'}, status=403)
    return None


def _body(request):
    if len(request.body) > 100_000:
        raise Phase4bError('request_size', 'Batch request is too large', 413)
    body = json.loads(request.body)
    if not isinstance(body, dict):
        raise Phase4bError('body', 'Expected a JSON object', 400)
    return body


def _error(exc):
    if isinstance(exc, Phase4bError):
        return JsonResponse({'error': str(exc), 'code': exc.code}, status=exc.status)
    if isinstance(exc, ObjectDoesNotExist):
        return JsonResponse({'error': 'ILR record was not found'}, status=404)
    if isinstance(exc, (DatabaseError, IntegrityError)):
        return JsonResponse({'error': 'Reporting database conflict'}, status=409)
    return JsonResponse({'error': 'Invalid batch request'}, status=400)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['GET'])
@provider_scope('query_provider')
def management(request):
    if denied := _gate(request):
        return denied
    try:
        return JsonResponse(management_list(provider_id=uuid.UUID(request.GET['provider_id']),
            year=request.GET.get('year', '2026-27'), search=request.GET.get('search', ''),
            programme=request.GET.get('programme', ''), cohort=request.GET.get('cohort', ''),
            reporting_status=request.GET.get('status', ''), page=request.GET.get('page', 1)))
    except (KeyError, ValueError, TypeError, ObjectDoesNotExist, DatabaseError, Phase4bError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['POST'])
@provider_scope('body_provider')
def preview(request):
    if denied := _gate(request):
        return denied
    try:
        body = _body(request)
        return JsonResponse(preview_batch(provider_id=uuid.UUID(body['provider_id']),
            year=body['year'], period=body['period'], export_type=body['export_type'],
            entries=body.get('entries', [])))
    except (KeyError, ValueError, TypeError, ObjectDoesNotExist, DatabaseError, Phase4bError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['POST'])
@provider_scope('body_provider')
def generate(request):
    if denied := _gate(request, 'generate'):
        return denied
    try:
        body = _body(request)
        if set(body) != {'provider_id', 'year', 'period', 'export_type', 'entries', 'reason', 'request_key'}:
            raise Phase4bError('fields', 'Provide exact batch scope, reason and request key', 400)
        batch = generate_batch(provider_id=uuid.UUID(body['provider_id']), year=body['year'],
            period=body['period'], export_type=body['export_type'], entries=body['entries'],
            reason=body['reason'], request_key=uuid.UUID(body['request_key']), actor=_actor(request))
        return JsonResponse(batch_row(batch), status=201)
    except (KeyError, ValueError, TypeError, ObjectDoesNotExist, DatabaseError, Phase4bError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['GET'])
@provider_scope('batch')
def detail(request, batch_id):
    if denied := _gate(request):
        return denied
    try:
        return JsonResponse(batch_detail(IlrBatch.objects.get(pk=batch_id)))
    except (ObjectDoesNotExist, DatabaseError, Phase4bError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['GET'])
@provider_scope('batch')
def download(request, batch_id):
    if denied := _gate(request, 'download'):
        return denied
    try:
        artifact = IlrXmlArtifact.objects.select_related('batch').get(batch_id=batch_id)
        if artifact.batch.export_type != 'diagnostic_filtered':
            raise Phase4bError('scope', 'Only diagnostic batch downloads are enabled', 403)
        response = HttpResponse(bytes(artifact.xml_bytes), content_type='application/xml; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="{artifact.filename}"'
        response['X-Content-Type-Options'] = 'nosniff'
        response['Cache-Control'] = 'no-store, private'
        return response
    except (ObjectDoesNotExist, DatabaseError, Phase4bError) as exc:
        return _error(exc)
