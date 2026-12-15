"""Deployment-gated validation and separately authorised QA endpoints."""
import json
import uuid

from django.core.exceptions import ObjectDoesNotExist
from django.db import DatabaseError, IntegrityError
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from enrolment_api.auth import enrolment_login_required
from .provider_access import is_reporting_admin, ilr_administrator_required
from programme_suitability.phase4b_models import IlrLearnerReportingProfile
from .phase4b_service import Phase4bError
from .phase5_qa import decide_qa, qa_state, run_validation
from .template_views import _actor


def _gate(request, *, reviewer=False):
    allowed = is_reporting_admin(request)
    if not allowed:
        return JsonResponse({'error': 'QA review permission required' if reviewer else
                             'Learner reporting permission required'}, status=403)
    return None


def _error(exc):
    if isinstance(exc, Phase4bError):
        return JsonResponse({'error': str(exc), 'code': exc.code}, status=exc.status)
    if isinstance(exc, ObjectDoesNotExist):
        return JsonResponse({'error': 'Reporting profile was not found'}, status=404)
    if isinstance(exc, (DatabaseError, IntegrityError)):
        return JsonResponse({'error': 'Reporting database conflict'}, status=409)
    return JsonResponse({'error': 'Invalid QA request'}, status=400)


def _profile(learner_id, year):
    return IlrLearnerReportingProfile.objects.get(learner_id=learner_id, collection_year=year)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
@ilr_administrator_required
def validation(request, learner_id, year):
    if denied := _gate(request):
        return denied
    try:
        profile = _profile(learner_id, year)
        if request.method == 'GET':
            return JsonResponse({**qa_state(profile.id), 'can_review': _gate(request, reviewer=True) is None})
        if request.body not in (b'', b'{}'):
            raise Phase4bError('fields', 'Validation uses the current server-side candidate', 400)
        return JsonResponse({**run_validation(profile.id, actor=_actor(request)),
                             'can_review': _gate(request, reviewer=True) is None})
    except (Phase4bError, ObjectDoesNotExist, ValueError, DatabaseError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['POST'])
@ilr_administrator_required
def qa_decision(request, learner_id, year):
    if denied := _gate(request, reviewer=True):
        return denied
    try:
        if len(request.body) > 10_000:
            raise Phase4bError('request_size', 'QA request is too large', 413)
        body = json.loads(request.body)
        if not isinstance(body, dict) or set(body) != {
                'candidate_id', 'candidate_sha256', 'decision', 'reason', 'request_key'}:
            raise Phase4bError('fields', 'Provide candidate, decision, reason and request key', 400)
        profile = _profile(learner_id, year)
        event = decide_qa(profile.id, candidate_id=uuid.UUID(body['candidate_id']),
            candidate_sha256=str(body['candidate_sha256']), decision=str(body['decision']),
            reason=str(body['reason']), request_key=uuid.UUID(body['request_key']),
            actor=_actor(request))
        return JsonResponse({'status': event.event_type, 'candidate_id': str(event.revision_id),
                             'snapshot_sha256': event.snapshot_sha256,
                             'reviewer': event.actor, 'reviewed_at': event.occurred_at.isoformat()}, status=201)
    except (Phase4bError, ObjectDoesNotExist, ValueError, TypeError, KeyError, DatabaseError) as exc:
        return _error(exc)
