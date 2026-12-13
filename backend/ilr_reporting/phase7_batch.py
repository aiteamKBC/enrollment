"""Isolated, diagnostic-only ILR management and immutable batch exports."""
from __future__ import annotations

import hashlib
import json
import uuid
from calendar import monthrange
from datetime import date

from django.core.paginator import Paginator
from django.db import transaction
from django.utils import timezone

from learner_api.models import EnrolmentUser
from programme_suitability.learner_ilr_models import IlrLearnerEpisode
from programme_suitability.phase4b_identity_models import IlrLearnerReference, IlrProviderIdentity
from programme_suitability.phase4b_models import IlrBatchDecision, IlrLearnerReportingProfile, IlrReportingRevision
from programme_suitability.phase7_models import IlrBatch, IlrBatchMembership, IlrXmlArtifact
from programme_suitability.phase8b_access_models import (
    IlrLearnerProviderAssignment, IlrProgrammeProviderAssignment)

from .phase4b_service import _aliases, _digest, _lock, _source_projection, fail
from .phase5_qa import _validation_digest, diagnostic_eligibility, qa_state
from .phase6_xml import XmlMappingError, batch_identity_issues, serialize_batch
from .phase7_artifacts import allocate_filename
from .provider_access import learner_programmes_match_provider


def _profile_state(profile):
    state = qa_state(profile.id)
    candidate = state.get('candidate')
    if not candidate:
        return 'incomplete_records', state, ['Seal a whole-learner candidate.']
    if state['status'] == 'qa_stale':
        return 'stale_revision', state, state.get('diagnostic_export_blockers') or []
    if state['status'] == 'qa_verified':
        status = 'qa_verified'
    elif state.get('validation') and state['validation']['counts']['error']:
        status = 'blocking_validation_errors'
    elif state.get('validation') and state['validation']['counts']['review_required']:
        status = 'review_required'
    elif state['status'] == 'ready_for_qa':
        status = 'locally_validated'
    else:
        status = 'incomplete_records'
    issues = [row['message'] for row in (state.get('validation') or {}).get('issues', [])
              if row['severity'] in {'error', 'review_required'}][:3]
    if IlrBatchMembership.objects.filter(profile=profile, revision_id=candidate['id']).exists():
        status = 'included_in_diagnostic_batch'
    latest_decision = IlrBatchDecision.objects.filter(profile=profile, episode__isnull=True,
        aim__isnull=True).order_by('-recorded_at', '-id').first()
    if latest_decision and latest_decision.decision == 'exclude':
        status = 'exclusion_requested'
    return status, state, issues


def management_list(*, provider_id, year, search='', programme='', cohort='',
                    reporting_status='', page=1, page_size=20):
    _aliases()
    if year != '2026-27':
        fail('year', 'Only the pinned 2026/27 collection is available', 400)
    provider = IlrProviderIdentity.objects.get(pk=provider_id)
    assigned_ids = list(IlrLearnerProviderAssignment.objects.filter(provider=provider)
                        .values_list('learner_id', flat=True))
    allowed_programmes = IlrProgrammeProviderAssignment.objects.filter(
        provider=provider).values('programme_id')
    conflicting_ids = set(IlrLearnerEpisode.objects.filter(
        learner_id__in=assigned_ids).exclude(
        catalogue_programme_id__in=allowed_programmes).values_list('learner_id', flat=True))
    assigned_ids = [learner_id for learner_id in assigned_ids if learner_id not in conflicting_ids]
    learners = EnrolmentUser.all_learners.using('enrolment').filter(
        learner_type='apprenticeship', id__in=assigned_ids)
    rows = list(learners.order_by('id').values('id', 'username', 'reference_number', 'programme', 'cohort'))
    ids = [row['id'] for row in rows]
    profiles = {row.learner_id: row for row in IlrLearnerReportingProfile.objects.filter(
        provider=provider, collection_year=year, learner_id__in=ids).select_related('initial_reference')}
    episodes = {}
    for episode in IlrLearnerEpisode.objects.filter(
            learner_id__in=list(profiles), collection_year=year).select_related(
            'catalogue_programme', 'confirmed_cohort').order_by('-learning_start_date', '-created_at'):
        episodes.setdefault(episode.learner_id, episode)
    registry = set(IlrLearnerReference.objects.filter(learner_id__in=ids).values_list('learner_id', flat=True))
    enriched = []
    for row in rows:
        profile = profiles.get(row['id'])
        episode = episodes.get(row['id'])
        if episode:
            row['programme'] = episode.catalogue_programme.name or row['programme']
            row['cohort'] = episode.confirmed_cohort.name or row['cohort']
        if profile:
            status, state, issues = _profile_state(profile)
            validation = (state.get('validation') or {}).get('counts')
            candidate = state.get('candidate')
        else:
            status = 'reporting_not_started' if row['id'] in registry else 'historical_reconciliation_required'
            validation, candidate, issues = None, None, ['Create a reporting profile.'] if row['id'] in registry else ['Historical Aptem identity requires reconciliation.']
        enriched.append({**row, 'profile_id': str(profile.id) if profile else None,
                         'status': status, 'validation': validation,
                         'candidate': candidate, 'issues': issues})
    def summary(items):
        counts = {}
        for item in items:
            counts[item['status']] = counts.get(item['status'], 0) + 1
        return {'total': len(items), 'locally_eligible': sum(item['status'] in {
                    'locally_validated', 'qa_verified', 'included_in_diagnostic_batch'} for item in items),
                'validation_errors': sum((item['validation'] or {}).get('error', 0) for item in items),
                'incomplete': sum(item['status'] in {'reporting_not_started', 'incomplete_records'}
                                  for item in items), 'status_counts': counts}
    provider_summary = summary(enriched)
    programmes = sorted({str(row['programme']).strip() for row in enriched if row['programme']})
    cohorts = sorted({str(row['cohort']).strip() for row in enriched if row['cohort']})
    if search:
        term = search.casefold()
        enriched = [row for row in enriched if term in str(row['username'] or '').casefold()
                    or term in str(row['reference_number'] or '').casefold()]
    if programme:
        enriched = [row for row in enriched if programme.casefold() in str(row['programme'] or '').casefold()]
    if cohort:
        enriched = [row for row in enriched if cohort.casefold() in str(row['cohort'] or '').casefold()]
    if reporting_status:
        enriched = [row for row in enriched if row['status'] == reporting_status]
    filtered_summary = summary(enriched)
    paginator = Paginator(enriched, min(max(int(page_size), 1), 100))
    selected = paginator.get_page(page)
    history = list(IlrBatch.objects.filter(provider=provider, collection_year=year)
                   .order_by('-created_at')[:20])
    return {'learners': list(selected.object_list), 'page': selected.number,
            'pages': paginator.num_pages, 'total': paginator.count,
            'counts': provider_summary['status_counts'],
            'summary': {'provider': provider_summary, 'filtered': filtered_summary},
            'options': {'programmes': programmes, 'cohorts': cohorts},
            'providers': {'id': str(provider.id), 'ukprn': provider.ukprn, 'name': provider.legal_name},
            'history': [batch_row(row) for row in history],
            'full_return': {'eligible': False, 'blockers': [
                'Historical Aptem reporting and accepted year-to-date history are not reconciled.',
                'Other funding scopes and complete provider obligations are not verified.',
            ]}}


def batch_row(batch):
    artifact = IlrXmlArtifact.objects.filter(batch=batch).first()
    return {'id': str(batch.id), 'collection_year': batch.collection_year,
            'return_period': batch.return_period, 'export_type': batch.export_type,
            'created_at': batch.created_at.isoformat(), 'created_by': batch.created_by,
            'reason': batch.reason, 'scope_sha256': batch.scope_sha256,
            'learner_count': IlrBatchMembership.objects.filter(batch=batch).count(),
            'artifact_sha256': artifact.artifact_sha256 if artifact else None,
            'filename': artifact.filename if artifact else None,
            'diagnostic_only': True, 'government_submission_ready': False}


def batch_detail(batch):
    return {**batch_row(batch), 'members': [
        {'learner_id': member.profile.learner_id,
         'reference': member.reference.value,
         'revision_id': str(member.revision_id),
         'revision_number': member.revision.number,
         'snapshot_sha256': member.snapshot_sha256,
         'source_digest': member.source_digest,
         'validation_digest': member.validation_digest,
         'aim_count': member.aim_count,
         'qa_verified': member.qa_event_id is not None}
        for member in IlrBatchMembership.objects.filter(batch=batch)
            .select_related('profile', 'reference', 'revision').order_by('profile__learner_id')
    ]}


def _period_cutoff(period):
    number = int(period[1:])
    if number >= 12:
        return date(2027, 7, 31)
    month = number + 7
    year = 2026 if month <= 12 else 2027
    month = month if month <= 12 else month - 12
    return date(year, month, monthrange(year, month)[1])


def _period_issues(snapshot, period):
    cutoff = _period_cutoff(period).isoformat()
    issues = []
    for episode in snapshot['episodes']:
        for aim in episode.get('aims', []):
            label = f"aim {aim.get('aim_seq_number')}"
            for field in ('start_date', 'actual_end_date', 'achievement_date'):
                if aim.get(field) and str(aim[field]) > cutoff:
                    issues.append(f'{label} {field} is after {period} data cutoff {cutoff}.')
            for record in aim.get('financial_records', []):
                if record.get('date') and str(record['date']) > cutoff:
                    issues.append(f'{label} financial record is after {period} data cutoff {cutoff}.')
    return issues


def _selection(provider, year, entries, period):
    if not isinstance(entries, list) or not entries or len(entries) > 500:
        fail('selection', 'Select 1 to 500 learner candidates', 400)
    parsed = []
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {'profile_id', 'candidate_id', 'candidate_sha256'}:
            fail('selection', 'Each learner needs an exact candidate ID and SHA-256', 400)
        try:
            profile_id = uuid.UUID(str(entry['profile_id']))
            candidate_id = uuid.UUID(str(entry['candidate_id']))
        except (ValueError, TypeError):
            fail('selection', 'Candidate and profile IDs must be UUIDs', 400)
        if profile_id in seen:
            fail('duplicate_profile', 'A learner can appear only once in a batch', 400)
        seen.add(profile_id)
        profile = IlrLearnerReportingProfile.objects.select_related('provider', 'initial_reference').get(pk=profile_id)
        if profile.provider_id != provider.id or profile.collection_year != year:
            fail('provider_scope', 'Candidate belongs to another provider or year')
        if not IlrLearnerProviderAssignment.objects.filter(
                learner_id=profile.learner_id, provider=provider).exists():
            fail('provider_scope', 'Learner has no matching provider assignment')
        if not learner_programmes_match_provider(profile.learner_id, provider.id):
            fail('provider_scope', 'Learner episode programme belongs to another provider')
        revision = IlrReportingRevision.objects.filter(profile=profile).order_by('-number').first()
        if not revision or revision.id != candidate_id or revision.snapshot_sha256 != entry['candidate_sha256']:
            fail('stale_candidate', 'Reload the latest sealed candidate before previewing')
        gate = diagnostic_eligibility(profile, revision)
        snapshot = json.loads(revision.canonical_snapshot)
        period_issues = _period_issues(snapshot, period)
        if period_issues:
            gate = {**gate, 'eligible': False, 'blockers': [*gate['blockers'], *period_issues]}
        aim_count = sum(len(ep.get('aims') or []) for ep in snapshot['episodes'])
        parsed.append({'profile': profile, 'revision': revision, 'gate': gate, 'aim_count': aim_count})
    return sorted(parsed, key=lambda row: (row['profile'].learner_id, str(row['profile'].id)))


def preview_batch(*, provider_id, year, period, export_type, entries):
    _aliases()
    if year != '2026-27' or period not in {f'R{i:02d}' for i in range(1, 15)}:
        fail('period', 'Choose the pinned collection year and a valid return period', 400)
    if export_type == 'full_provider':
        # Internal visibility is independent of the table's filters and page.
        internal = management_list(provider_id=provider_id, year=year, page_size=100)
        known_count = sum(internal['counts'].values())
        return {'eligible': False, 'export_type': export_type,
                'blockers': [f'{known_count} internally visible learner(s) need whole-provider obligation review.',
                             'Aptem learner population and accepted year-to-date history are not reconciled.',
                             'Other funding scopes and all mandatory records are not verified.'],
                'learners': [], 'aim_count': 0, 'known_internal_count': known_count,
                'status_counts': internal['counts'], 'historical_population_known': False,
                'diagnostic_only': False}
    if export_type != 'diagnostic_filtered':
        fail('export_type', 'Choose diagnostic filtered or full provider return', 400)
    provider = IlrProviderIdentity.objects.get(pk=provider_id)
    parsed = _selection(provider, year, entries, period)
    learners = []
    for row in parsed:
        profile, revision, gate = row['profile'], row['revision'], row['gate']
        learners.append({'learner_id': profile.learner_id, 'profile_id': str(profile.id),
                         'candidate_id': str(revision.id), 'candidate_sha256': revision.snapshot_sha256,
                         'reference': profile.initial_reference.value, 'aim_count': row['aim_count'],
                         'eligible': gate['eligible'], 'blockers': gate['blockers'],
                         'human_qa_required': gate['human_qa_required'],
                         'validation': gate['validation']['counts']})
    for issue in batch_identity_issues([json.loads(row['revision'].canonical_snapshot) for row in parsed]):
        learner = learners[issue['index']]
        learner['eligible'] = False
        learner['blockers'].append(f"{issue['official_rule'] or 'Identity review'}: {issue['message']}")
    return {'eligible': all(row['eligible'] for row in learners),
            'export_type': export_type, 'learners': learners,
            'aim_count': sum(row['aim_count'] for row in learners),
            'blockers': [message for row in learners for message in row['blockers']],
            'diagnostic_only': True, 'government_submission_ready': False}


@transaction.atomic(using='default')
def generate_batch(*, provider_id, year, period, export_type, entries, reason, request_key, actor):
    _aliases()
    if not str(reason).strip():
        fail('reason', 'Record why this diagnostic batch is generated', 400)
    if export_type != 'diagnostic_filtered':
        fail('full_return_blocked', 'Full provider return is blocked pending Aptem reconciliation and complete provider obligations')
    if year != '2026-27' or period not in {f'R{i:02d}' for i in range(1, 15)}:
        fail('period', 'Choose a valid collection year and return period', 400)
    provider = IlrProviderIdentity.objects.select_for_update().get(pk=provider_id)
    request_sha = _digest({'provider': str(provider_id), 'year': year, 'period': period,
                           'type': export_type, 'entries': entries, 'reason': reason})
    prior = IlrBatch.objects.filter(request_key=request_key).first()
    if prior:
        if prior.request_sha256 != request_sha:
            fail('request_key_conflict', 'Request key belongs to another batch')
        return prior
    parsed = _selection(provider, year, entries, period)
    for row in parsed:
        _lock(row['profile'].learner_id, provider.id)
        IlrLearnerReportingProfile.objects.select_for_update().get(pk=row['profile'].id)
    # Re-evaluate under every learner lock; a correction or source edit must not
    # silently substitute another candidate after the review screen.
    parsed = _selection(provider, year, entries, period)
    if any(not row['gate']['eligible'] for row in parsed):
        fail('batch_blocked', 'Resolve candidate validation, source or QA blockers before generating')
    snapshots = [json.loads(row['revision'].canonical_snapshot) for row in parsed]
    identity_issues = batch_identity_issues(snapshots)
    if identity_issues:
        issue = identity_issues[0]
        fail('batch_identity', f"{issue['official_rule'] or 'Identity review'}: {issue['message']}")
    references = [row['profile'].initial_reference.value for row in parsed]
    if len(set(references)) != len(references):
        fail('duplicate_reference', 'The batch contains duplicate learner references')
    generated_at = timezone.now()
    serial, filename = allocate_filename(provider.ukprn, generated_at)
    try:
        xml_bytes, xsd_sha = serialize_batch(snapshots, ukprn=provider.ukprn,
                                             prepared_at=generated_at, serial=serial)
    except XmlMappingError as exc:
        fail('xml_validation', f'{exc.path}: {exc}', 422)
    for row in parsed:
        if _source_projection(row['profile'].learner_id)[1] != row['revision'].source_digest:
            fail('source_changed', 'Learner evidence changed during batch generation')
    scope_sha = _digest([{'profile': str(row['profile'].id), 'revision': str(row['revision'].id),
                          'sha256': row['revision'].snapshot_sha256} for row in parsed])
    batch = IlrBatch.objects.create(provider=provider, collection_year=year, return_period=period,
        export_type=export_type, request_key=request_key, request_sha256=request_sha,
        scope_sha256=scope_sha, created_by=actor, reason=reason)
    for row in parsed:
        gate, revision, profile = row['gate'], row['revision'], row['profile']
        IlrBatchMembership.objects.create(batch=batch, profile=profile, revision=revision,
            reference=profile.initial_reference, validation_event=gate['validation_event'],
            qa_event=gate['qa_event'] if gate['qa_event'] and gate['qa_event'].event_type == 'qa_verified' else None,
            snapshot_sha256=revision.snapshot_sha256, source_digest=revision.source_digest,
            validation_digest=_validation_digest(gate['validation']), aim_count=row['aim_count'])
    IlrXmlArtifact.objects.create(batch=batch, xml_bytes=xml_bytes,
        artifact_sha256=hashlib.sha256(xml_bytes).hexdigest(),
        filename=filename, xsd_sha256=xsd_sha,
        rule_sha256=parsed[0]['gate']['validation']['rule_sha256'],
        validation_summary={'learners': len(parsed), 'aims': sum(row['aim_count'] for row in parsed),
                            'errors': 0, 'review_required': 0}, generated_at=generated_at)
    return batch
