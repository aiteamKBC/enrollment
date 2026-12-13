"""Guarded programme ILR persistence contracts. Disabled until database approval."""
from __future__ import annotations

import json
import re
import uuid

from django.conf import settings
from django.db import IntegrityError
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from enrolment_api.auth import enrolment_login_required
from .provider_access import provider_scope

from .template_repository import TemplateNotFound, load_template, load_version, publish_template, save_draft
from .template_workflow import TemplateConflict, TemplateInvalid


class RevisionRequired(ValueError):
    pass


def capability(request, action: str) -> bool:
    account = getattr(request, 'login_account', None)
    if account is not None:
        if action == 'publish':
            return account.role == 'admin'
        return account.role in {'staff', 'admin'}
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    if action == 'publish':
        return user.has_perm('programme_suitability.publish_ilr_template')
    return user.is_staff


def _actor(request) -> str:
    account = getattr(request, 'login_account', None)
    if account is not None and getattr(account, 'pk', None) is not None:
        return f'platform:{account.pk}'
    user = getattr(request, 'user', None)
    if user and user.is_authenticated and user.pk is not None:
        return f'django:{user.pk}'
    raise ValueError('A durable authenticated actor is required')


def _gate(request, action: str):
    if not capability(request, action):
        return JsonResponse({'error': f'ILR template {action} permission required'}, status=403)
    if not getattr(settings, 'ILR_TEMPLATE_PERSISTENCE_ENABLED', False):
        return JsonResponse({'error': 'Programme ILR persistence is not enabled'}, status=503)
    return None


def _year(request) -> str:
    year = request.GET.get('year', '')
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}', year):
        raise ValueError('Specify collection year as YYYY-YY')
    return year


def _body(request) -> dict:
    if len(request.body) > 256_000:
        raise ValueError('Request is too large')
    body = json.loads(request.body)
    if not isinstance(body, dict):
        raise ValueError('Expected a JSON object')
    return body


def _revision(request) -> int:
    value = request.headers.get('If-Match', '')
    if not value:
        raise RevisionRequired('Supply the quoted draft revision in If-Match')
    if not re.fullmatch(r'"(0|[1-9][0-9]{0,18})"', value):
        raise ValueError('Supply the quoted draft revision in If-Match')
    return int(value[1:-1])


def _response_error(exc):
    if isinstance(exc, TemplateInvalid):
        return JsonResponse(exc.validation, status=422)
    status = (404 if isinstance(exc, TemplateNotFound) else 428 if isinstance(exc, RevisionRequired)
              else 409 if isinstance(exc, (TemplateConflict, IntegrityError)) else 400)
    return JsonResponse({'error': str(exc)}, status=status)


@never_cache
@enrolment_login_required
@require_http_methods(['GET'])
@provider_scope('programme')
def programme_template(request, programme_id):
    if denied := _gate(request, 'view'):
        return denied
    try:
        return JsonResponse(load_template(programme_id, _year(request)))
    except (ValueError, TemplateNotFound) as exc:
        return _response_error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['PUT'])
@provider_scope('programme')
def programme_template_draft(request, programme_id):
    if denied := _gate(request, 'edit'):
        return denied
    try:
        body = _body(request)
        if not isinstance(body.get('template'), dict):
            raise ValueError('Expected a template object')
        return JsonResponse(save_draft(programme_id, _year(request), expected_revision=_revision(request),
                                       template=body['template'], actor=_actor(request)))
    except (ValueError, TemplateInvalid, TemplateConflict, TemplateNotFound, IntegrityError) as exc:
        return _response_error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['POST'])
@provider_scope('programme')
def programme_template_publish(request, programme_id):
    if denied := _gate(request, 'publish'):
        return denied
    try:
        body = _body(request)
        if not re.fullmatch(r'[0-9a-f]{64}', str(body.get('snapshot_sha256', ''))):
            raise ValueError('A reviewed snapshot hash is required')
        key = uuid.UUID(str(body.get('publication_key', '')))
        result = publish_template(
            programme_id, _year(request), expected_revision=_revision(request),
            reviewed_hash=body['snapshot_sha256'], publication_key=key, actor=_actor(request),
        )
        return JsonResponse(result, status=200 if result['replayed'] else 201)
    except (ValueError, TemplateInvalid, TemplateConflict, TemplateNotFound, IntegrityError) as exc:
        return _response_error(exc)


@never_cache
@enrolment_login_required
@require_http_methods(['GET'])
@provider_scope('programme')
def programme_template_version(request, programme_id, version_id):
    if denied := _gate(request, 'view'):
        return denied
    try:
        return JsonResponse(load_version(programme_id, version_id))
    except (ValueError, TemplateNotFound) as exc:
        return _response_error(exc)
