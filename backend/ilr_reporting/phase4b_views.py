"""Permissioned learner reporting administration API."""
import json
import uuid

from django.core.exceptions import ObjectDoesNotExist
from django.db import DatabaseError, IntegrityError, transaction
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from enrolment_api.auth import enrolment_login_required
from learner_api.models import EnrolmentUser
from programme_suitability.learner_ilr_models import IlrLearnerEpisode
from .approved_sync import _approved_sources, _collection_year
from .provider_access import is_bootstrap_admin, ilr_administrator_required
from programme_suitability.phase4b_models import (
    IlrBatchDecision, IlrCorrectionDraft, IlrLearnerFam,
    IlrLearnerReportingProfile, IlrProviderSpecLearnerMonitoring,
    IlrProviderReportingConfig, IlrReportingAuditEvent, IlrReportingRevision,
)
from programme_suitability.phase4b_identity_models import IlrProviderIdentity

from .learner_views import _capability
from .identity_verification import current_identity_verification, save_identity_verification
from .phase4b_service import (
    Phase4bError, _source_projection, approve_provider_config,
    approve_provider_identity, create_profile, create_provider_config,
    create_provider_identity, decide_batch, batch_preview, global_batch_decision,
    open_correction, patch_correction_change, reconcile_correction_sources,
    save_admin_record, seal_correction, source_reconciliation_preview,
)
from .template_views import _actor


def _gate(request, edit=False):
    if not _capability(request, 'edit' if edit else 'view'):
        return JsonResponse({'error': 'Learner reporting permission required'}, status=403)
    return None


def _provider_gate(request, *, edit=True, approve=False):
    if denied := _gate(request, edit):
        return denied
    account = getattr(request, 'login_account', None)
    user = getattr(request, 'user', None)
    if approve and not (getattr(account, 'role', None) == 'admin' or
                        getattr(user, 'is_superuser', False)):
        return JsonResponse({'error': 'Provider approval permission required'}, status=403)
    return None


def _body(request):
    if len(request.body) > 500_000:
        raise Phase4bError('request_size', 'Request is too large', 413)
    try:
        value = json.loads(request.body)
    except (ValueError, UnicodeDecodeError) as exc:
        raise Phase4bError('json', 'Expected a JSON object', 400) from exc
    if not isinstance(value, dict):
        raise Phase4bError('json', 'Expected a JSON object', 400)
    return value


def _uuid(value, label):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise Phase4bError('uuid', f'{label} must be a UUID', 400) from exc


def _etag(request):
    value = request.headers.get('If-Match', '')
    if not (value.startswith('"') and value.endswith('"') and value[1:-1].isdigit()):
        raise Phase4bError('etag', 'Supply the quoted revision in If-Match', 428)
    return int(value[1:-1])


def _error(exc):
    if isinstance(exc, Phase4bError):
        return JsonResponse({'error': str(exc), 'code': exc.code}, status=exc.status)
    if isinstance(exc, ObjectDoesNotExist):
        return JsonResponse({'error': 'Reporting record was not found', 'code': 'not_found'}, status=404)
    if isinstance(exc, (IntegrityError, DatabaseError)):
        return JsonResponse({'error': 'Reporting database conflict', 'code': 'database_conflict'}, status=409)
    return JsonResponse({'error': 'Invalid reporting request', 'code': 'invalid_request'}, status=400)


def _candidate(revision):
    return ({'id': str(revision.id), 'number': revision.number,
             'sha256': revision.snapshot_sha256, 'created_at': revision.created_at.isoformat()}
            if revision else None)


def _provider_row(row):
    return {'id': str(row.id), 'ukprn': row.ukprn,
            'legal_name': row.legal_name, 'status': row.status}


def _config_row(row):
    return {'id': str(row.id), 'provider_id': str(row.provider_id),
            'collection_year': row.collection_year, 'version': row.version,
            'effective_from': row.effective_from.isoformat(),
            'effective_to': row.effective_to.isoformat() if row.effective_to else None,
            'he_applicability': row.he_applicability, 'reporting_scope': row.reporting_scope,
            'status': row.status, 'revision': row.revision}


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
def reporting_providers(request):
    if denied := _provider_gate(request, edit=request.method == 'POST',
                               approve=request.method == 'POST'):
        return denied
    if request.method == 'POST' and not is_bootstrap_admin(request):
        return JsonResponse({'error': 'Provider creation permission required'}, status=403)
    try:
        if request.method == 'GET':
            return JsonResponse({'providers': [_provider_row(row) for row in
                IlrProviderIdentity.objects.all()
                .order_by('created_at', 'id')]})
        body = _body(request)
        if set(body) != {'ukprn', 'legal_name', 'reason', 'request_key'}:
            raise Phase4bError('fields', 'Provide UKPRN, legal name, reason and request key', 400)
        provider = create_provider_identity(ukprn=int(body['ukprn']), legal_name=body['legal_name'],
            actor=_actor(request), reason=body['reason'],
            request_key=_uuid(body['request_key'], 'request_key'))
        return JsonResponse(_provider_row(provider), status=201)
    except (Phase4bError, ValueError, ObjectDoesNotExist, IntegrityError, DatabaseError) as exc:
        return _error(exc)




@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['POST'])
@ilr_administrator_required
def reporting_provider_approve(request, provider_id):
    if denied := _provider_gate(request, approve=True):
        return denied
    try:
        body = _body(request)
        if set(body) != {'reason', 'request_key'}:
            raise Phase4bError('fields', 'Provide approval reason and request key', 400)
        provider = approve_provider_identity(provider_id, actor=_actor(request),
            reason=body['reason'], request_key=_uuid(body['request_key'], 'request_key'))
        return JsonResponse(_provider_row(provider))
    except (Phase4bError, ValueError, ObjectDoesNotExist, IntegrityError, DatabaseError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
@ilr_administrator_required
def reporting_provider_configs(request, provider_id):
    if denied := _provider_gate(request, edit=request.method == 'POST'):
        return denied
    try:
        if request.method == 'GET':
            year = request.GET.get('year', '')
            rows = IlrProviderReportingConfig.objects.filter(provider_id=provider_id, collection_year=year).order_by('version')
            return JsonResponse({'configs': [_config_row(row) for row in rows]})
        body = _body(request)
        if set(body) != {'year', 'effective_from', 'effective_to', 'reporting_scope',
                         'he_applicability', 'reason', 'request_key'}:
            raise Phase4bError('fields', 'Provide complete provider configuration', 400)
        config = create_provider_config(provider_id, year=body['year'],
            effective_from=body['effective_from'], effective_to=body['effective_to'],
            reporting_scope=body['reporting_scope'], he_applicability=body['he_applicability'],
            actor=_actor(request), reason=body['reason'],
            request_key=_uuid(body['request_key'], 'request_key'))
        return JsonResponse(_config_row(config), status=201)
    except (Phase4bError, ValueError, ObjectDoesNotExist, IntegrityError, DatabaseError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['POST'])
@ilr_administrator_required
def reporting_config_approve(request, provider_id, config_id):
    if denied := _provider_gate(request, approve=True):
        return denied
    try:
        body = _body(request)
        if set(body) != {'reason', 'request_key'} or not IlrProviderReportingConfig.objects.filter(
                pk=config_id, provider_id=provider_id).exists():
            raise Phase4bError('fields', 'Provide this provider configuration and approval reason', 400)
        config = approve_provider_config(config_id, expected_revision=_etag(request),
            actor=_actor(request), reason=body['reason'],
            request_key=_uuid(body['request_key'], 'request_key'))
        return JsonResponse(_config_row(config))
    except (Phase4bError, ValueError, ObjectDoesNotExist, IntegrityError, DatabaseError) as exc:
        return _error(exc)


def _profile(profile, can_edit_identity_verification=False):
    candidate = IlrReportingRevision.objects.filter(profile=profile).order_by('-number').first()
    draft = IlrCorrectionDraft.objects.filter(profile=profile, status='open').first()
    _, source_digest = _source_projection(profile.learner_id)
    return {'id': str(profile.id), 'provider_id': str(profile.provider_id),
            'provider_ukprn': profile.provider.ukprn, 'provider_name': profile.provider.legal_name,
            'learner_id': profile.learner_id, 'collection_year': profile.collection_year,
            'reference': profile.initial_reference.value, 'revision': profile.revision,
            'identity_verification': current_identity_verification(profile),
            'can_edit_identity_verification': can_edit_identity_verification,
            'history_state': profile.history_state,
            'prev_ukprn': profile.prev_ukprn, 'pm_ukprn': profile.pm_ukprn,
            'previous_year_reference': profile.prior_profile.initial_reference.value if profile.prior_profile_id else None,
            'fam_records': [{'id': str(row.id), 'type': row.fam_type, 'code': row.fam_code,
                             'state': row.state, 'source': row.source, 'evidence': row.evidence}
                            for row in IlrLearnerFam.objects.filter(profile=profile).order_by('fam_type', 'fam_code')],
            'provider_monitoring': [{'id': str(row.id), 'occurrence': row.occurrence,
                                     'value': row.value, 'state': row.state, 'source': row.source,
                                     'evidence': row.evidence}
                                    for row in IlrProviderSpecLearnerMonitoring.objects.filter(profile=profile).order_by('occurrence')],
            'candidate': _candidate(candidate),
            'revisions': [{'id': str(row.id), 'number': row.number, 'sha256': row.snapshot_sha256,
                           'origin': row.origin, 'reason': row.reason, 'created_by': row.created_by,
                           'created_at': row.created_at.isoformat()}
                          for row in IlrReportingRevision.objects.filter(profile=profile).order_by('-number')],
            'audit_events': [{'id': str(row.id), 'event_type': row.event_type,
                              'actor': row.actor, 'reason': row.reason,
                              'occurred_at': row.occurred_at.isoformat()}
                             for row in IlrReportingAuditEvent.objects.filter(profile=profile).order_by('-occurred_at')],
            'effective_snapshot': json.loads(candidate.canonical_snapshot) if candidate else None,
            'source_digest': source_digest,
            'open_draft': {'id': str(draft.id), 'revision': draft.draft_revision,
                           'reason': draft.reason,
                           'snapshot': draft.changes['snapshot'],
                           'before_snapshot': draft.changes.get('before_snapshot',
                                json.loads(draft.base_revision.canonical_snapshot) if draft.base_revision_id
                                else draft.changes['snapshot'])} if draft else None}


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
@ilr_administrator_required
def learner_reporting_profile(request, learner_id, year):
    if denied := _gate(request, request.method == 'POST'):
        return denied
    try:
        if request.method == 'POST':
            body = _body(request)
            if set(body) != {'provider_id', 'reporting_date', 'reason', 'request_key'}:
                raise Phase4bError('fields', 'Provide provider, reporting date, reason and request key', 400)
            profile = create_profile(learner_id, provider_id=_uuid(body['provider_id'], 'provider_id'),
                                     year=year, reporting_date=body['reporting_date'],
                                     actor=_actor(request), reason=str(body['reason']),
                                     request_key=_uuid(body['request_key'], 'request_key'))
            return JsonResponse(_profile(profile, is_bootstrap_admin(request)), status=201)
        profile = IlrLearnerReportingProfile.objects.select_related('initial_reference').filter(
            learner_id=learner_id, collection_year=year).first()
        if profile is None:
            return JsonResponse({'profile': None})
        return JsonResponse({'profile': _profile(profile, is_bootstrap_admin(request))})
    except (Phase4bError, ValueError, ObjectDoesNotExist, IntegrityError, DatabaseError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['PUT'])
@ilr_administrator_required
def learner_identity_verification(request, learner_id, year):
    if denied := _gate(request, True):
        return denied
    if not is_bootstrap_admin(request):
        return JsonResponse({'error': 'Enrolment administrator permission required'}, status=403)
    try:
        body = _body(request)
        if set(body) != {'values', 'reason'} or not isinstance(body['values'], dict):
            raise Phase4bError('fields', 'Provide ID verification values and a reason', 400)
        profile = IlrLearnerReportingProfile.objects.filter(learner_id=learner_id, collection_year=year).first()
        return JsonResponse({'identity_verification': save_identity_verification(
            profile, learner_id=learner_id, year=year, values=body['values'], actor=_actor(request), reason=body['reason'])})
    except (Phase4bError, ValueError, ObjectDoesNotExist, IntegrityError, DatabaseError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['PUT'])
@ilr_administrator_required
def learner_admin_record(request, learner_id, year, kind, record_id):
    if denied := _gate(request, True):
        return denied
    try:
        body = _body(request)
        if set(body) != {'values', 'reason'} or not isinstance(body['values'], dict):
            raise Phase4bError('fields', 'Provide learner Admin values and a reason', 400)
        profile = IlrLearnerReportingProfile.objects.get(learner_id=learner_id, collection_year=year)
        row, revision = save_admin_record(
            profile.id, kind=kind, record_id=None if record_id == 'new' else _uuid(record_id, 'record_id'),
            values=body['values'], expected_revision=_etag(request),
            actor=_actor(request), reason=str(body['reason']))
        return JsonResponse({'id': str(row.id), 'revision': revision})
    except (Phase4bError, ValueError, ObjectDoesNotExist, IntegrityError, DatabaseError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['POST', 'PATCH'])
@ilr_administrator_required
def learner_corrections(request, learner_id, year, draft_id=None):
    if denied := _gate(request, True):
        return denied
    try:
        profile = IlrLearnerReportingProfile.objects.get(learner_id=learner_id, collection_year=year)
        body = _body(request)
        if request.method == 'POST' and draft_id is None:
            if set(body) != {'request_key', 'candidate_id', 'reason'}:
                raise Phase4bError('fields', 'Provide correction request key, candidate and reason', 400)
            draft = open_correction(profile.id, request_key=_uuid(body['request_key'], 'request_key'),
                expected_candidate=_uuid(body['candidate_id'], 'candidate_id') if body['candidate_id'] else None,
                actor=_actor(request), reason=str(body['reason']))
        elif request.method == 'PATCH' and draft_id is not None:
            if set(body) != {'change', 'reason'}:
                raise Phase4bError('fields', 'Provide one structured change and reason', 400)
            if isinstance(body['change'], dict) and body['change'].get('kind') == 'aim_remove' and not is_bootstrap_admin(request):
                return JsonResponse({'error': 'Administrator permission required to remove a learning aim'}, status=403)
            IlrCorrectionDraft.objects.get(pk=draft_id, profile=profile)
            draft = patch_correction_change(draft_id, change=body['change'], expected_revision=_etag(request),
                                     actor=_actor(request), reason=str(body['reason']))
        else:
            raise Phase4bError('route', 'Invalid correction action', 400)
        return JsonResponse({'draft_id': str(draft.id), 'revision': draft.draft_revision,
                             'source_digest': draft.source_digest, 'snapshot': draft.changes['snapshot']})
    except (Phase4bError, ValueError, ObjectDoesNotExist, IntegrityError, DatabaseError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['POST'])
@ilr_administrator_required
def learner_correction_seal(request, learner_id, year, draft_id):
    if denied := _gate(request, True):
        return denied
    try:
        profile = IlrLearnerReportingProfile.objects.get(learner_id=learner_id, collection_year=year)
        draft = IlrCorrectionDraft.objects.get(pk=draft_id, profile=profile)
        body = _body(request)
        if set(body) != {'request_key', 'candidate_id', 'source_digest', 'reason'}:
            raise Phase4bError('fields', 'Provide reviewed source and candidate details', 400)
        revision = seal_correction(draft.id, expected_revision=_etag(request),
            expected_candidate=_uuid(body['candidate_id'], 'candidate_id') if body['candidate_id'] else None,
            reviewed_source_digest=str(body['source_digest']),
            request_key=_uuid(body['request_key'], 'request_key'), actor=_actor(request), reason=str(body['reason']))
        return JsonResponse({'candidate': _candidate(revision)}, status=201)
    except (Phase4bError, ValueError, ObjectDoesNotExist, IntegrityError, DatabaseError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
@ilr_administrator_required
def learner_correction_sources(request, learner_id, year, draft_id):
    if denied := _gate(request, request.method == 'POST'):
        return denied
    try:
        profile = IlrLearnerReportingProfile.objects.get(learner_id=learner_id, collection_year=year)
        IlrCorrectionDraft.objects.get(pk=draft_id, profile=profile)
        if request.method == 'GET':
            return JsonResponse(source_reconciliation_preview(draft_id))
        body = _body(request)
        if set(body) != {'source_digest', 'decisions', 'reason'}:
            raise Phase4bError('fields', 'Provide reviewed source decisions and reason', 400)
        draft = reconcile_correction_sources(draft_id, expected_revision=_etag(request),
            reviewed_source_digest=body['source_digest'], decisions=body['decisions'],
            actor=_actor(request), reason=body['reason'])
        return JsonResponse({'draft_id': str(draft.id), 'revision': draft.draft_revision,
                             'source_digest': draft.source_digest, 'snapshot': draft.changes['snapshot']})
    except (Phase4bError, ValueError, ObjectDoesNotExist, IntegrityError, DatabaseError) as exc:
        return _error(exc)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
@ilr_administrator_required
def learner_batch_decision(request, learner_id, year):
    if denied := _gate(request, request.method == 'POST'):
        return denied
    if request.method == 'POST':
        account, user = getattr(request, 'login_account', None), getattr(request, 'user', None)
        if not (getattr(account, 'role', None) == 'admin' or getattr(user, 'is_superuser', False)
                or (user and user.is_authenticated and
                    user.has_perm('programme_suitability.manage_ilr_exclusion'))):
            return JsonResponse({'error': 'Batch exclusion permission required'}, status=403)
    try:
        if not EnrolmentUser.all_learners.using('default').filter(pk=learner_id).exists():
            raise Phase4bError('learner_not_found', 'Learner was not found', 404)
        profile = IlrLearnerReportingProfile.objects.filter(learner_id=learner_id, collection_year=year).first()
        if request.method == 'GET':
            global_decision = global_batch_decision(learner_id) if profile is None else None
            return JsonResponse(batch_preview(profile.id) if profile else {
                'candidate_id': None, 'candidate_sha256': None, 'items': [], 'blocked': False,
                'collection_year': year,
                'learner_intent': ('default' if global_decision is None or global_decision.decision == 'include'
                                   else global_decision.decision),
                'force_collection_year': (global_decision.collection_year if global_decision
                                          and global_decision.decision == 'force' else None),
                'official_obligations_verified': False,
            })
        body = _body(request)
        if set(body) != {'request_key', 'episode_id', 'aim_id', 'decision', 'reason'}:
            raise Phase4bError('fields', 'Provide batch scope, decision and reason', 400)
        request_key = _uuid(body['request_key'], 'request_key')
        episode_id = _uuid(body['episode_id'], 'episode_id') if body['episode_id'] else None
        aim_id = _uuid(body['aim_id'], 'aim_id') if body['aim_id'] else None
        with transaction.atomic(using='default'):
            if profile is None:
                sources = _approved_sources(learner_id)
                if sources is None or _collection_year(sources['start']) != year:
                    raise Phase4bError('approved_sources', 'Finalised RPL and approved programme dates are required for this collection year', 409)
                if not IlrLearnerEpisode.objects.filter(learner_id=learner_id, collection_year=year, status='draft').exists():
                    raise Phase4bError('episode_missing', 'Open the editable ILR draft before setting batch inclusion', 409)
                provider_id = IlrProviderIdentity.objects.filter(status='approved').values_list('id', flat=True).first()
                if provider_id is None:
                    raise Phase4bError('provider_unavailable', 'An approved reporting identity is required', 409)
                profile = create_profile(learner_id, provider_id=provider_id, year=year,
                    reporting_date=sources['start'].isoformat(), actor=_actor(request),
                    reason=str(body['reason']), request_key=request_key)
            row = decide_batch(profile.id, episode_id=episode_id, aim_id=aim_id,
                decision=str(body['decision']), reason=str(body['reason']),
                request_key=request_key, actor=_actor(request))
        return JsonResponse({'id': str(row.id), 'decision': row.decision}, status=201)
    except (Phase4bError, ValueError, ObjectDoesNotExist, IntegrityError, DatabaseError) as exc:
        return _error(exc)
