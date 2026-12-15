"""Permission-independent QA core; HTTP layer supplies authorised reviewer."""
from __future__ import annotations

import hashlib
import json
import uuid

from django.db import transaction
from django.utils import timezone

from programme_suitability.phase4b_models import (
    IlrCorrectionDraft, IlrLearnerReportingProfile, IlrReportingAuditEvent,
    IlrReportingRevision,
)
from .phase4b_service import (
    _approved_config, _lock, _release_pins, _request_hash, _source_projection,
    batch_preview, fail,
)
from .phase5_validation import validate_reporting_snapshot


def _latest(profile):
    revision = IlrReportingRevision.objects.filter(profile=profile).order_by('-number').first()
    if revision is None:
        fail('candidate_missing', 'Seal a whole-learner candidate before QA')
    return revision


_UNSET = object()


def _evaluate(profile, revision, *, source_pair=None, config_current=None,
              release_fields=None, open_draft=None, batch_intent=None, snapshot=None,
              rpl_hours_proposals=None):
    source, source_digest = source_pair if source_pair is not None else _source_projection(profile.learner_id)
    snapshot = snapshot if snapshot is not None else json.loads(revision.canonical_snapshot)
    if config_current is None:
        try:
            config = _approved_config(profile.provider, profile.collection_year, timezone.now().date())
            config_current = config.id == revision.provider_config_id
        except ValueError:
            config_current = False
    if release_fields is None:
        release_fields = _release_pins(profile.collection_year)
    releases_current = all(getattr(revision, name) == value for name, value in release_fields.items())
    if open_draft is None:
        open_draft = IlrCorrectionDraft.objects.filter(profile=profile, status='open').exists()
    result = validate_reporting_snapshot(snapshot,
        ukprn=profile.provider.ukprn, reference=profile.initial_reference.value,
        source_current=source_digest == revision.source_digest,
        config_current=config_current, releases_current=releases_current,
        open_draft=open_draft)
    # Reuse the approved RPL reconciliation projection for HRS4. It owns the
    # reduction/rounding rule; QA only compares the sealed reporting value.
    from .learner_repository import LearnerIlrError
    from .reconciliation import preview as rpl_preview
    for episode in snapshot.get('episodes', []):
        for aim in episode.get('aims', []):
            if str(aim.get('aim_type')) != '1':
                continue
            rpl_hours = [row for row in aim.get('hours_records', [])
                         if row.get('type') == 'HRS' and str(row.get('code')) == '4']
            if not rpl_hours:
                continue
            key = (str(episode['episode_id']), str(aim['logical_aim_id']))
            if rpl_hours_proposals is not None and key in rpl_hours_proposals:
                amount = rpl_hours_proposals[key]
                approved = {'proposed': amount} if amount is not None else None
            else:
                try:
                    proposals = rpl_preview(profile.learner_id, episode['episode_id'], aim['logical_aim_id'])
                    approved = next((row for row in proposals['candidates']
                                     if row['code'] == '4' and row['source'] == 'approved_rpl_report'), None)
                except (LearnerIlrError, ValueError):
                    approved = None
            if approved is None or any(str(row.get('amount')) != str(approved['proposed'])
                                       for row in rpl_hours):
                result['issues'].append({'severity': 'review_required', 'code': 'rpl_hours_evidence',
                    'message': 'HRS4 must match the currently approved RPL hours proposal; reconcile the existing RPL evidence.',
                    'path': 'hours_records', 'episode_id': episode.get('episode_id'),
                    'aim_id': aim.get('logical_aim_id'), 'record_id': rpl_hours[0].get('id'),
                    'official_rule': None})
                result['counts']['review_required'] += 1
    if snapshot.get('learner', {}).get('uln') != source['uln']:
        result['issues'].append({'severity': 'review_required', 'code': 'uln_source',
            'message': 'Candidate ULN differs from the existing PLR source.',
            'path': 'learner.uln', 'episode_id': None, 'aim_id': None,
            'record_id': None, 'official_rule': None})
        result['counts']['review_required'] += 1
        result['ready_for_qa'] = False
    result['candidate_id'] = str(revision.id)
    result['candidate_number'] = revision.number
    result['candidate_sha256'] = revision.snapshot_sha256
    preview = batch_intent if batch_intent is not None else batch_preview(profile.id)
    if preview['blocked']:
        result['issues'].append({'severity': 'review_required', 'code': 'batch_obligation',
            'message': 'Historical or previously reported aim obligations need controlled reconciliation.',
            'path': 'batch_decisions', 'episode_id': None, 'aim_id': None,
            'record_id': None, 'official_rule': None})
        result['counts']['review_required'] += 1
    for item in preview['items']:
        if item['decision'] == 'exclude':
            result['issues'].append({'severity': 'review_required', 'code': 'batch_exclusion',
                'message': 'Review official return obligations before excluding this aim.',
                'path': 'batch_decisions', 'episode_id': item['episode_id'],
                'aim_id': item['aim_id'], 'record_id': item['decision_id'], 'official_rule': None})
            result['counts']['review_required'] += 1
    labels = {str(aim.get('logical_aim_id')): (
        f"{'Programme' if str(aim.get('aim_type')) == '1' else 'Component'} "
        f"aim {aim.get('aim_seq_number')}: {aim.get('learn_aim_ref') or 'reference missing'}")
        for episode in snapshot.get('episodes', []) for aim in episode.get('aims', [])}
    for issue in result['issues']:
        issue['aim_label'] = labels.get(str(issue.get('aim_id'))) if issue.get('aim_id') else None
    result['ready_for_qa'] = not result['counts']['error'] and not result['counts']['review_required']
    return result


def _validation_digest(result):
    return hashlib.sha256(json.dumps(result, sort_keys=True, separators=(',', ':'),
        ensure_ascii=False).encode()).hexdigest()


def diagnostic_eligibility(profile, revision, *, evaluated_result=None,
                           validated=_UNSET, qa=_UNSET):
    """Mandatory local validation plus optional provider-specific human QA."""
    result = evaluated_result if evaluated_result is not None else _evaluate(profile, revision)
    digest = _validation_digest(result)
    if validated is _UNSET:
        validated = IlrReportingAuditEvent.objects.filter(
            profile=profile, event_type='validation_run', metadata__candidate_id=str(revision.id)
        ).order_by('-occurred_at', '-id').first()
    if qa is _UNSET:
        qa = IlrReportingAuditEvent.objects.filter(revision=revision, event_seq=2).first()
    required = revision.provider_config.reporting_scope.get('human_qa_required', False) is True
    blockers = []
    if not result['ready_for_qa']:
        blockers.append('Resolve blocking errors and required evidence or source reviews.')
    if not validated or validated.metadata.get('validation_digest') != digest:
        blockers.append('Run current compliance validation for this exact candidate.')
    if qa and qa.event_type == 'qa_rejected':
        blockers.append('This candidate was explicitly rejected by QA.')
    if qa and qa.event_type == 'qa_verified' and qa.metadata.get('validation_digest') != digest:
        blockers.append('The previous QA verification is stale.')
    if required and (not qa or qa.event_type != 'qa_verified'):
        blockers.append('Provider policy requires human QA verification.')
    return {'eligible': not blockers, 'blockers': blockers, 'human_qa_required': required,
            'validation': result, 'validation_event': validated, 'qa_event': qa}


@transaction.atomic(using='default')
def run_validation(profile_id, *, actor):
    profile = IlrLearnerReportingProfile.objects.select_related('provider', 'initial_reference').get(pk=profile_id)
    _lock(profile.learner_id, profile.provider_id)
    profile = IlrLearnerReportingProfile.objects.select_for_update().select_related(
        'provider', 'initial_reference').get(pk=profile_id)
    revision = _latest(profile)
    result = _evaluate(profile, revision)
    IlrReportingAuditEvent.objects.create(
        provider=profile.provider, profile=profile, event_type='validation_run',
        actor=actor, reason='Run candidate compliance validation',
        metadata={'candidate_id': str(revision.id), 'snapshot_sha256': revision.snapshot_sha256,
                  'validation_digest': _validation_digest(result), 'result': result},
    )
    return result


def qa_state(profile_id, *, reads=None, summary_only=False):
    """Live QA state; optional batch reads avoid repeating list-level lookups."""
    profile = reads['profile'] if reads is not None else IlrLearnerReportingProfile.objects.select_related(
        'provider', 'initial_reference').get(pk=profile_id)
    revision = reads['revision'] if reads is not None else IlrReportingRevision.objects.filter(
        profile=profile).select_related('provider_config').order_by('-number').first()
    if revision is None:
        return {'status': 'draft', 'candidate': None, 'validation': None, 'qa': None}
    validated = reads['validated'] if reads is not None else IlrReportingAuditEvent.objects.filter(
        profile=profile, event_type='validation_run', metadata__candidate_id=str(revision.id)
    ).order_by('-occurred_at', '-id').first()
    qa = reads['qa'] if reads is not None else IlrReportingAuditEvent.objects.filter(
        revision=revision, event_seq=2).first()
    result = validated.metadata.get('result') if validated else None
    source_pair = reads['source_pair'] if reads is not None and 'source_pair' in reads else _source_projection(profile.learner_id)
    source_current = source_pair[1] == revision.source_digest
    if reads is not None and 'config_current' in reads:
        config_current = reads['config_current']
    else:
        try:
            config_current = _approved_config(profile.provider, profile.collection_year,
                timezone.now().date()).id == revision.provider_config_id
        except ValueError:
            config_current = False
    release_fields = reads['release_fields'] if reads is not None and 'release_fields' in reads else _release_pins(profile.collection_year)
    release_current = all(getattr(revision, name) == value for name, value in release_fields.items())
    open_draft = reads['open_draft'] if reads is not None and 'open_draft' in reads else IlrCorrectionDraft.objects.filter(
        profile=profile, status='open').exists()
    if reads is not None and 'current_result' in reads:
        current_result = reads['current_result']
    else:
        current_result = _evaluate(profile, revision, source_pair=source_pair,
            config_current=config_current, release_fields=release_fields, open_draft=open_draft,
            batch_intent=reads.get('batch_intent') if reads is not None else None,
            snapshot=reads.get('snapshot') if reads is not None else None,
            rpl_hours_proposals=reads.get('rpl_hours_proposals') if reads is not None else None)
        if reads is not None:
            reads['current_result'] = current_result
    current_digest = _validation_digest(current_result) if result or qa else None
    stale = (not (source_current and config_current and release_current) or open_draft
             or bool(result and _validation_digest(result) != current_digest)
             or bool(qa and qa.metadata.get('validation_digest') != current_digest))
    if qa:
        status = 'qa_stale' if stale else qa.event_type
    elif stale:
        status = 'qa_stale'
    elif result is None:
        status = 'validation_incomplete'
    elif result['counts']['error']:
        status = 'validation_failed'
    elif result['counts']['review_required']:
        status = 'review_required'
    else:
        status = 'ready_for_qa'
    candidate = {'id': str(revision.id), 'number': revision.number,
                 'sha256': revision.snapshot_sha256}
    export_gate = reads.get('export_gate') if reads is not None else None
    if export_gate is None:
        export_gate = diagnostic_eligibility(profile, revision, evaluated_result=current_result,
            validated=validated, qa=qa)
        if reads is not None:
            reads['export_gate'] = export_gate
    if summary_only:
        return {'status': status, 'candidate': candidate,
                'diagnostic_export_eligible': export_gate['eligible'],
                'validation': {'counts': result['counts']} if result else None}
    return {'status': status, 'candidate': candidate, 'validation': result,
            'human_qa_required': export_gate['human_qa_required'],
            'diagnostic_export_eligible': export_gate['eligible'],
            'diagnostic_export_blockers': export_gate['blockers'],
            'qa': {'decision': qa.event_type, 'reviewer': qa.actor, 'at': qa.occurred_at.isoformat(),
                   'reason': qa.reason} if qa else None,
            'government_submission_ready': False}


@transaction.atomic(using='default')
def decide_qa(profile_id, *, candidate_id, candidate_sha256, decision, reason,
              request_key, actor):
    profile = IlrLearnerReportingProfile.objects.select_related('provider', 'initial_reference').get(pk=profile_id)
    _lock(profile.learner_id, profile.provider_id)
    profile = IlrLearnerReportingProfile.objects.select_for_update().select_related(
        'provider', 'initial_reference').get(pk=profile_id)
    revision = _latest(profile)
    request_hash = _request_hash('phase5_qa', str(profile_id), {
        'candidate': str(candidate_id), 'sha256': candidate_sha256,
        'decision': decision, 'reason': reason})
    replay = IlrReportingAuditEvent.objects.filter(request_key=request_key).first()
    if replay:
        if (replay.revision_id == candidate_id and replay.request_sha256 == request_hash
                and replay.event_type == f'qa_{decision}'):
            return replay
        fail('request_key_conflict', 'Request key belongs to a different QA decision')
    if revision.id != candidate_id or revision.snapshot_sha256 != candidate_sha256:
        fail('stale_candidate', 'QA candidate changed; validate and review the latest revision')
    if decision not in {'verified', 'rejected'} or not str(reason).strip():
        fail('qa_reason', 'Choose a QA decision and record a reason', 400)
    if IlrReportingAuditEvent.objects.filter(revision=revision, event_seq=2).exists():
        fail('qa_decided', 'This candidate already has an immutable QA decision')
    result = _evaluate(profile, revision)
    validation_event = IlrReportingAuditEvent.objects.filter(
        profile=profile, event_type='validation_run', metadata__candidate_id=str(revision.id)
    ).order_by('-occurred_at', '-id').first()
    if decision == 'verified' and not result['ready_for_qa']:
        fail('qa_blocked', 'Resolve blocking and review-required validation issues before verification')
    if decision == 'verified' and (validation_event is None or
            validation_event.metadata.get('validation_digest') != _validation_digest(result)):
        fail('validation_stale', 'Run validation on this exact candidate and source state before QA verification')
    # A rejected candidate is retained; its later correction becomes a new revision.
    event_type = f'qa_{decision}'
    event = IlrReportingAuditEvent.objects.create(
        provider=profile.provider, profile=profile, revision=revision, event_seq=2,
        event_type=event_type, revision_state=event_type,
        snapshot_sha256=revision.snapshot_sha256, actor=actor, reason=reason,
        request_key=request_key, request_sha256=request_hash,
        metadata={'decision': event_type, 'reviewed_at': timezone.now().isoformat(),
                  'rule_sha256': result['rule_sha256'],
                  'engine_sha256': result['engine_sha256'],
                  'validation_sha256': revision.validation_sha256,
                  'provider_config_id': str(revision.provider_config_id),
                  'source_digest': revision.source_digest,
                  'validation_digest': _validation_digest(result),
                  'validation_event_id': str(validation_event.id) if validation_event else None,
                  'counts': result['counts']},
    )
    return event
