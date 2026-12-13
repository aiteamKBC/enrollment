"""Deployment-gated individual diagnostic XML status and generation."""
import json
import uuid

from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.db import DatabaseError
from django.http import HttpResponse, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from enrolment_api.auth import enrolment_login_required
from .provider_access import provider_scope
from programme_suitability.phase4b_models import IlrLearnerReportingProfile
from programme_suitability.phase7_models import IlrXmlArtifact
from .learner_views import _capability
from .phase4b_service import Phase4bError
from .phase5_views import _gate as qa_gate
from .phase6_export import diagnostic_status, generate_diagnostic_xml
from .template_views import _actor


def _gate(request, *, generate=False):
    if not getattr(settings, 'ILR_PHASE6_DIAGNOSTIC_XML_ENABLED', False):
        return JsonResponse({'error': 'Diagnostic XML is not enabled'}, status=503)
    account = getattr(request, 'login_account', None)
    user = getattr(request, 'user', None)
    allowed = ((getattr(account, 'role', None) == 'admin' or
                getattr(user, 'is_superuser', False) or
                bool(user and user.is_authenticated and
                     user.has_perm('programme_suitability.export_learner_ilr')))
               if generate else _capability(request, 'view'))
    if not allowed:
        return JsonResponse({'error': 'Diagnostic XML permission required' if generate
                             else 'Learner reporting permission required'}, status=403)
    return None


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
@provider_scope('learner')
def diagnostic_xml(request, learner_id, year):
    if denied := _gate(request, generate=request.method == 'POST'):
        return denied
    try:
        profile = IlrLearnerReportingProfile.objects.get(learner_id=learner_id, collection_year=year)
        if request.method == 'GET':
            return JsonResponse({**diagnostic_status(profile.id),
                'can_review': qa_gate(request, reviewer=True) is None,
                'can_generate': _gate(request, generate=True) is None})
        if len(request.body) > 10_000:
            raise Phase4bError('request_size', 'Diagnostic request is too large', 413)
        body = json.loads(request.body)
        if not isinstance(body, dict) or set(body) != {
                'candidate_id', 'candidate_sha256', 'reason', 'request_key'}:
            raise Phase4bError('fields', 'Provide candidate identity, reason and request key', 400)
        return JsonResponse(generate_diagnostic_xml(profile.id,
            candidate_id=uuid.UUID(body['candidate_id']),
            candidate_sha256=str(body['candidate_sha256']),
            reason=str(body['reason']), request_key=uuid.UUID(body['request_key']),
            actor=_actor(request)))
    except Phase4bError as exc:
        return JsonResponse({'error': str(exc), 'code': exc.code}, status=exc.status)
    except ObjectDoesNotExist:
        return JsonResponse({'error': 'Reporting profile was not found'}, status=404)
    except (ValueError, KeyError, TypeError, DatabaseError):
        return JsonResponse({'error': 'Diagnostic XML request failed'}, status=400)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['GET'])
@provider_scope('learner')
def diagnostic_download(request, learner_id, year, event_id):
    if denied := _gate(request, generate=True):
        return denied
    try:
        profile = IlrLearnerReportingProfile.objects.get(learner_id=learner_id, collection_year=year)
        artifact = IlrXmlArtifact.objects.get(diagnostic_event_id=event_id,
            diagnostic_event__profile=profile, diagnostic_event__event_type='diagnostic_xml')
        response = HttpResponse(bytes(artifact.xml_bytes), content_type='application/xml; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="{artifact.filename}"'
        response['X-Content-Type-Options'] = 'nosniff'
        response['Cache-Control'] = 'no-store, private'
        return response
    except ObjectDoesNotExist:
        return JsonResponse({'error': 'Diagnostic artifact was not found'}, status=404)
    except DatabaseError:
        return JsonResponse({'error': 'Diagnostic artifact unavailable'}, status=409)
