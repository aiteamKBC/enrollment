"""Fail-closed, server-side provider scope for every ILR object route."""
import functools
import json
import uuid

from django.conf import settings
from django.db import DatabaseError
from django.http import JsonResponse

from programme_suitability.phase4b_models import IlrLearnerReportingProfile
from programme_suitability.learner_ilr_models import IlrLearnerEpisode
from programme_suitability.phase7_models import IlrBatch
from programme_suitability.phase8b_access_models import (
    IlrLearnerProviderAssignment, IlrProgrammeProviderAssignment,
    IlrProviderStaffGrant,
)


def principal(request):
    account = getattr(request, 'login_account', None)
    if account is not None and getattr(account, 'is_active', False) and account.role in {'staff', 'admin'}:
        return f'platform:{account.pk}'
    user = getattr(request, 'user', None)
    if (user is not None and getattr(user, 'is_authenticated', False) and
            getattr(user, 'is_active', False) and getattr(user, 'is_staff', False)):
        return f'django:{user.pk}'
    return None


def is_bootstrap_admin(request):
    account = getattr(request, 'login_account', None)
    user = getattr(request, 'user', None)
    return (principal(request) is not None and
            (getattr(account, 'role', None) == 'admin' or getattr(user, 'is_superuser', False)))


def permitted_provider_ids(request):
    actor = principal(request)
    if not actor:
        return []
    return list(IlrProviderStaffGrant.objects.filter(principal=actor, active=True)
                .values_list('provider_id', flat=True))


def provider_allowed(request, provider_id):
    actor = principal(request)
    return bool(actor and IlrProviderStaffGrant.objects.filter(
        principal=actor, provider_id=provider_id, active=True).exists())


def learner_programmes_match_provider(learner_id, provider_id):
    allowed = IlrProgrammeProviderAssignment.objects.filter(
        provider_id=provider_id).values('programme_id')
    return not IlrLearnerEpisode.objects.filter(learner_id=learner_id).exclude(
        catalogue_programme_id__in=allowed).exists()


def _body_provider(request):
    if request.method not in {'POST', 'PUT', 'PATCH'} or len(request.body) > 500_000:
        return None
    try:
        body = json.loads(request.body or b'{}')
        return body.get('provider_id') if isinstance(body, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def provider_scope(kind):
    """Resolve scope before a view can read or mutate ILR data.

    Unassigned objects, contradictory profile ownership and unavailable scope
    tables all deny access. Global provider creation and grant administration
    are handled separately by the bootstrap-admin API.
    """
    def decorate(view):
        @functools.wraps(view)
        def wrapped(request, *args, **kwargs):
            module_flag = {
                'learner_views': 'ILR_LEARNER_PERSISTENCE_ENABLED',
                'template_views': 'ILR_TEMPLATE_PERSISTENCE_ENABLED',
                'phase4b_views': 'ILR_PHASE4B_PERSISTENCE_ENABLED',
                'phase5_views': 'ILR_PHASE5_QA_ENABLED',
                'phase6_views': 'ILR_PHASE6_DIAGNOSTIC_XML_ENABLED',
                'phase7_views': 'ILR_PHASE7_BATCH_ENABLED',
            }.get(view.__module__.rsplit('.', 1)[-1])
            if module_flag and not getattr(settings, module_flag, False):
                return view(request, *args, **kwargs)
            try:
                if kind == 'provider':
                    provider_id = kwargs['provider_id']
                elif kind == 'query_provider':
                    provider_id = uuid.UUID(request.GET['provider_id'])
                elif kind == 'body_provider':
                    provider_id = uuid.UUID(_body_provider(request))
                elif kind == 'batch':
                    provider_id = IlrBatch.objects.values_list('provider_id', flat=True).get(
                        pk=kwargs['batch_id'])
                elif kind == 'programme':
                    provider_id = IlrProgrammeProviderAssignment.objects.values_list(
                        'provider_id', flat=True).get(programme_id=kwargs['programme_id'])
                elif kind == 'learner':
                    learner_id = kwargs['learner_id']
                    provider_id = IlrLearnerProviderAssignment.objects.values_list(
                        'provider_id', flat=True).get(learner_id=learner_id)
                    if IlrLearnerReportingProfile.objects.filter(
                            learner_id=learner_id).exclude(provider_id=provider_id).exists():
                        return JsonResponse({'error': 'ILR provider scope denied'}, status=403)
                    if not learner_programmes_match_provider(learner_id, provider_id):
                        return JsonResponse({'error': 'ILR provider scope denied'}, status=403)
                    supplied = _body_provider(request)
                    if supplied is not None and str(provider_id) != str(supplied):
                        return JsonResponse({'error': 'ILR provider scope denied'}, status=403)
                else:
                    raise ValueError('Unknown ILR provider scope')
                if not provider_allowed(request, provider_id):
                    return JsonResponse({'error': 'ILR provider scope denied'}, status=403)
            except Exception:
                # Scope absence or storage failure must never become broad access.
                return JsonResponse({'error': 'ILR provider scope denied'}, status=403)
            return view(request, *args, **kwargs)
        return wrapped
    return decorate
