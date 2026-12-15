"""Permissioned ILR management and diagnostic batch endpoints."""
import json
import uuid

from django.core.exceptions import ObjectDoesNotExist
from django.db import DatabaseError, IntegrityError
from django.http import HttpResponse, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from enrolment_api.auth import enrolment_login_required
from .provider_access import is_reporting_admin, ilr_administrator_required
from programme_suitability.phase7_models import IlrBatch, IlrXmlArtifact
from .phase4b_service import Phase4bError
from .phase7_batch import batch_detail, batch_row, generate_batch, management_list, preview_batch
from .template_views import _actor
from .readiness import readiness_details


def _gate(request, action='view'):
    if not is_reporting_admin(request):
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
@ilr_administrator_required
def readiness(request, learner_id):
    if denied := _gate(request):
        return denied
    try:
        return JsonResponse(readiness_details(learner_id, request.GET.get('year', '2026-27')))
    except (KeyError, ValueError, TypeError, ObjectDoesNotExist, DatabaseError, Phase4bError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['GET'])
@ilr_administrator_required
def management(request):
    if denied := _gate(request):
        return denied
    try:
        return JsonResponse(management_list(
            year=request.GET.get('year', '2026-27'), search=request.GET.get('search', ''),
            programme=request.GET.get('programme', ''), cohort=request.GET.get('cohort', ''),
            programme_status=request.GET.get('programme_status', ''),
            reporting_status=request.GET.get('status', ''), page=request.GET.get('page', 1)))
    except (KeyError, ValueError, TypeError, ObjectDoesNotExist, DatabaseError, Phase4bError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['POST'])
@ilr_administrator_required
def preview(request):
    if denied := _gate(request):
        return denied
    try:
        body = _body(request)
        if 'filters' in body:
            if set(body) != {'filters', 'year', 'period', 'export_type'} or body['export_type'] != 'diagnostic_filtered' or body['filters'] is None:
                raise Phase4bError('filters', 'Filters are available for diagnostic batches only.', 400)
            result = management_list(year=body['year'], period=body['period'], batch_filters=body['filters'])
            result.pop('entries')
            return JsonResponse(result)
        return JsonResponse(preview_batch(provider_id=uuid.UUID(body['provider_id']),
            year=body['year'], period=body['period'], export_type=body['export_type'],
            entries=body.get('entries', [])))
    except (KeyError, ValueError, TypeError, ObjectDoesNotExist, DatabaseError, Phase4bError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['POST'])
@ilr_administrator_required
def generate(request):
    if denied := _gate(request, 'generate'):
        return denied
    try:
        body = _body(request)
        if 'filters' in body:
            if (set(body) != {'filters', 'year', 'period', 'export_type', 'preview_digest', 'reason', 'request_key'}
                    or body['export_type'] != 'diagnostic_filtered' or body['filters'] is None):
                raise Phase4bError('filters', 'Generate a reviewed filtered diagnostic batch only.', 400)
            current = management_list(year=body['year'], period=body['period'], batch_filters=body['filters'])
            if not current['entries'] or current['preview_digest'] != body['preview_digest']:
                raise Phase4bError('stale_preview', 'Batch membership changed or is empty. Preview the batch again.')
            body = {**body, 'provider_id': current['provider_id'], 'entries': current['entries']}
        elif set(body) != {'provider_id', 'year', 'period', 'export_type', 'entries', 'reason', 'request_key'}:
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
@ilr_administrator_required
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
@ilr_administrator_required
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
