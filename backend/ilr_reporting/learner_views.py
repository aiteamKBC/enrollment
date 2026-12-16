"""Permissioned learner ILR draft API."""
from __future__ import annotations

import json
import re
import uuid

from django.db import DatabaseError, IntegrityError
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from enrolment_api.auth import enrolment_login_required
from .provider_access import is_bootstrap_admin, is_reporting_admin, ilr_administrator_required

from .learner_repository import (
    LearnerIlrError, add_draft_component, edit_draft_aim, instantiate_episode,
    list_episodes, load_episode, remove_draft_component,
)
from .learner_child_repository import mutate_child
from .reconciliation import preview as reconciliation_preview, apply_selected as apply_reconciliation
from .template_views import _actor


def _capability(request, action: str) -> bool:
    return is_reporting_admin(request)


def _gate(request, action: str):
    if not _capability(request, action):
        return JsonResponse({'error': f'Learner ILR {action} permission required'}, status=403)
    return None


def _body(request) -> dict:
    if len(request.body) > 256_000:
        raise LearnerIlrError('request_size', 'Request is too large', 413)
    try:
        body = json.loads(request.body)
    except (ValueError, UnicodeDecodeError) as exc:
        raise LearnerIlrError('invalid_json', 'Expected a JSON object', 400) from exc
    if not isinstance(body, dict):
        raise LearnerIlrError('invalid_json', 'Expected a JSON object', 400)
    return body


def _revision(request) -> int:
    value = request.headers.get('If-Match', '')
    if not re.fullmatch(r'"(0|[1-9][0-9]{0,18})"', value):
        raise LearnerIlrError('revision_required', 'Supply the quoted aim revision in If-Match', 428)
    return int(value[1:-1])


def _uuid(value, field: str):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise LearnerIlrError('invalid_uuid', f'{field} must be a UUID', 400) from exc


def _error(exc):
    if isinstance(exc, LearnerIlrError):
        return JsonResponse({'error': str(exc), 'code': exc.code}, status=exc.status)
    if isinstance(exc, IntegrityError):
        return JsonResponse({'error': 'Learner ILR integrity conflict', 'code': 'integrity_conflict'}, status=409)
    if isinstance(exc, DatabaseError):
        return JsonResponse({'error': 'Learner ILR database unavailable', 'code': 'database_unavailable'}, status=503)
    return JsonResponse({'error': str(exc), 'code': 'invalid_request'}, status=400)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
@ilr_administrator_required
def learner_episodes(request, learner_id):
    if denied := _gate(request, 'view' if request.method == 'GET' else 'edit'):
        return denied
    try:
        if request.method == 'GET':
            from .admin_preview import learner_admin_preview
            year = request.GET.get('year', '2026-27')
            episodes = list_episodes(learner_id)
            current = [row for row in episodes if row['collection_year'] == year]
            return JsonResponse({'episodes': episodes,
                                 'preview': learner_admin_preview(learner_id, year,
                                     recorded_start=current[0]['learning_start_date'] if len(current) == 1 else None)})
        body = _body(request)
        from enrolment_api.plr_uln import can_edit_uln
        if set(body) == {'identity', 'episode_id'}:
            from .administration import save_identity
            if isinstance(body['identity'], dict) and 'verification' in body['identity'] and not is_bootstrap_admin(request):
                return JsonResponse({'error': 'Enrolment administrator permission required'}, status=403)
            return JsonResponse(save_identity(learner_id, _uuid(body['episode_id'], 'episode_id'),
                _revision(request), body['identity'], _actor(request), can_edit_uln(request)))
        if set(body) == {'admin_year'}:
            from .administration import admin_records
            result = admin_records(learner_id, str(body['admin_year']), _actor(request))
            result['preview']['can_edit_uln'] = can_edit_uln(request)
            result['preview']['can_edit_identity_verification'] = is_bootstrap_admin(request)
            return JsonResponse(result)
        if set(body) - {'collection_year', 'learning_start_date', 'idempotency_key',
                        'history_basis', 'history_note', 'template_version_id',
                        'actual_commencement_confirmed'}:
            raise LearnerIlrError('protected_field', 'Only confirmed episode inputs may be submitted', 400)
        result = instantiate_episode(
            learner_id, collection_year=str(body.get('collection_year') or ''),
            learning_start_date=body.get('learning_start_date'),
            idempotency_key=_uuid(body.get('idempotency_key'), 'idempotency_key'),
            history_basis=str(body.get('history_basis') or ''),
            history_note=str(body.get('history_note') or ''),
            actual_commencement_confirmed=body.get('actual_commencement_confirmed'),
            actor=_actor(request),
            template_version_id=_uuid(body['template_version_id'], 'template_version_id')
            if body.get('template_version_id') else None,
        )
        return JsonResponse(result, status=201)
    except (LearnerIlrError, ValueError, IntegrityError, DatabaseError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@require_http_methods(['GET'])
@ilr_administrator_required
def learner_episode(request, learner_id, episode_id):
    if denied := _gate(request, 'view'):
        return denied
    try:
        return JsonResponse(load_episode(learner_id, episode_id))
    except (LearnerIlrError, DatabaseError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['POST'])
@ilr_administrator_required
def learner_aims(request, learner_id, episode_id):
    if denied := _gate(request, 'edit'):
        return denied
    try:
        body = _body(request)
        if set(body) != {'fields', 'reason'}:
            raise LearnerIlrError('invalid_payload', 'Provide component fields and a reason', 400)
        return JsonResponse(add_draft_component(
            learner_id, episode_id, fields=body['fields'], actor=_actor(request),
            reason=str(body['reason'] or ''),
        ), status=201)
    except (LearnerIlrError, ValueError, IntegrityError, DatabaseError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['PATCH', 'DELETE'])
@ilr_administrator_required
def learner_aim(request, learner_id, episode_id, aim_id):
    if denied := _gate(request, 'edit'):
        return denied
    try:
        body = _body(request)
        if request.method == 'PATCH':
            if set(body) != {'changes', 'reason'}:
                raise LearnerIlrError('invalid_payload', 'Provide aim changes and a reason', 400)
            return JsonResponse(edit_draft_aim(
                learner_id, episode_id, aim_id, expected_revision=_revision(request),
                changes=body['changes'], actor=_actor(request), reason=str(body['reason'] or ''),
            ))
        if set(body) != {'reason'}:
            raise LearnerIlrError('invalid_payload', 'Provide a removal reason', 400)
        return JsonResponse(remove_draft_component(
            learner_id, episode_id, aim_id, expected_revision=_revision(request),
            actor=_actor(request), reason=str(body['reason'] or ''),
        ))
    except (LearnerIlrError, ValueError, IntegrityError, DatabaseError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['POST', 'PATCH', 'DELETE'])
@ilr_administrator_required
def learner_aim_children(request, learner_id, episode_id, aim_id, kind, record_id=None):
    if denied := _gate(request, 'edit'):
        return denied
    try:
        body = _body(request)
        operation = {'POST': 'add', 'PATCH': 'edit', 'DELETE': 'delete'}[request.method]
        required = {'reason'} if operation == 'delete' else {'fields', 'reason'}
        if set(body) != required or (record_id is None) != (operation == 'add'):
            raise LearnerIlrError('invalid_payload', 'Provide child fields, a reason and the appropriate record URL', 400)
        result = mutate_child(
            learner_id, episode_id, aim_id, kind, operation=operation,
            fields=body.get('fields'), record_id=record_id,
            expected_revision=_revision(request), actor=_actor(request),
            reason=str(body.get('reason') or ''),
        )
        return JsonResponse(result, status=201 if operation == 'add' else 200)
    except (LearnerIlrError, ValueError, IntegrityError, DatabaseError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
@ilr_administrator_required
def learner_aim_reconciliation(request, learner_id, episode_id, aim_id):
    if denied := _gate(request, 'view' if request.method == 'GET' else 'edit'):
        return denied
    try:
        if request.method == 'GET':
            return JsonResponse(reconciliation_preview(learner_id, episode_id, aim_id))
        body = _body(request)
        if set(body) != {'review_hash', 'codes', 'request_key', 'reason'}:
            raise LearnerIlrError('invalid_payload', 'Provide reviewed selection, request key and reason', 400)
        if not isinstance(body['codes'], list) or any(not isinstance(code, str) for code in body['codes']):
            raise LearnerIlrError('invalid_selection', 'Codes must be a list of strings', 400)
        return JsonResponse(apply_reconciliation(
            learner_id, episode_id, aim_id, expected_revision=_revision(request),
            review_hash=str(body['review_hash']), codes=body['codes'],
            request_key=_uuid(body['request_key'], 'request_key'),
            actor=_actor(request), reason=str(body['reason'] or ''),
        ))
    except (LearnerIlrError, ValueError, IntegrityError, DatabaseError) as exc:
        return _error(exc)
