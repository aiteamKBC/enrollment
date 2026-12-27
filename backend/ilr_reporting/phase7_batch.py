"""Isolated, diagnostic-only ILR management and immutable batch exports."""
from __future__ import annotations

import hashlib
import json
import uuid
from calendar import monthrange
from datetime import date

from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, OuterRef, Subquery
from django.utils import timezone

from learner_api.aptem_status import with_aptem_status
from learner_api.constants import DEFAULT_PROGRAMME_STATUS, PROGRAMME_STATUS_LABEL
from learner_api.models import EnrolmentUser
from programme_suitability.learner_ilr_models import IlrLearnerEpisode, IlrLearningDelivery
from programme_suitability.models import Assessment
from programme_suitability.phase4b_identity_models import IlrLearnerReference, IlrProviderIdentity
from programme_suitability.phase4b_models import (
    IlrBatchDecision, IlrCorrectionDraft, IlrLearnerReportingProfile,
    IlrLogicalAim, IlrReportingAuditEvent, IlrReportingRevision,
)
from programme_suitability.phase7_models import IlrBatch, IlrBatchMembership, IlrXmlArtifact

from .phase4b_service import (
    _aliases, _approved_config, _batch_preview_from_rows, _digest, _lock_learners,
    _release_pins, _source_projection, _source_projection_inputs, fail,
)
from .phase5_qa import _validation_digest, qa_state
from .phase6_xml import XmlMappingError, batch_identity_issues, serialize_batch
from .phase7_artifacts import allocate_filename
from .reconciliation import _approved_rpl_hours


def _profile_state(profile, *, reads=None, summary_only=False):
    state = qa_state(profile.id, reads=reads, summary_only=summary_only)
    candidate = state.get('candidate')
    if not candidate:
        return 'incomplete_records', state, [] if summary_only else ['Seal a whole-learner candidate.']
    if state['status'] == 'qa_stale':
        return 'stale_revision', state, [] if summary_only else state.get('diagnostic_export_blockers') or []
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
    issues = [] if summary_only else [row['message'] for row in (state.get('validation') or {}).get('issues', [])
                                      if row['severity'] in {'error', 'review_required'}][:3]
    included = reads['included'] if reads is not None else IlrBatchMembership.objects.filter(
        profile=profile, revision_id=candidate['id']).exists()
    if included:
        status = 'included_in_diagnostic_batch'
    latest_decision = reads['latest_decision'] if reads is not None else IlrBatchDecision.objects.filter(
        profile=profile, episode__isnull=True, aim__isnull=True).order_by('-recorded_at', '-id').first()
    if latest_decision and latest_decision.decision == 'exclude':
        status = 'exclusion_requested'
    return status, state, issues


def _management_profile_reads(year, profiles):
    """Collect live QA inputs with one read per related table, not per learner."""
    if not profiles:
        return {}
    profile_ids = [profile.id for profile in profiles.values()]
    global_decisions = _global_batch_decisions([profile.learner_id for profile in profiles.values()])
    revisions = {}
    latest_id = IlrReportingRevision.objects.filter(profile_id=OuterRef('profile_id')).order_by(
        '-number').values('id')[:1]
    for revision in IlrReportingRevision.objects.filter(
            profile_id__in=profile_ids, id=Subquery(latest_id)).select_related('provider_config'):
        revisions.setdefault(revision.profile_id, revision)
    candidate_ids = {str(row.id): row.profile_id for row in revisions.values()}
    validations = {}
    for event in IlrReportingAuditEvent.objects.filter(
            profile_id__in=list(revisions), event_type='validation_run',
            metadata__candidate_id__in=list(candidate_ids)).order_by(
            'profile_id', '-occurred_at', '-id'):
        if candidate_ids.get(str(event.metadata.get('candidate_id'))) == event.profile_id:
            validations.setdefault(event.profile_id, event)
    qa_events = {event.revision_id: event for event in IlrReportingAuditEvent.objects.filter(
        revision_id__in=[row.id for row in revisions.values()], event_seq=2)}
    open_drafts = set(IlrCorrectionDraft.objects.filter(
        profile_id__in=list(revisions), status='open').values_list('profile_id', flat=True))
    included = set(IlrBatchMembership.objects.filter(
        revision_id__in=[row.id for row in revisions.values()]
    ).values_list('profile_id', 'revision_id'))
    decisions = {}
    for decision in IlrBatchDecision.objects.filter(profile_id__in=profile_ids).order_by(
            'profile_id', 'recorded_at', 'id'):
        decisions.setdefault(decision.profile_id, []).append(decision)
    snapshots = {row.profile_id: json.loads(row.canonical_snapshot) for row in revisions.values()}
    aim_ids = {uuid.UUID(aim['logical_aim_id']) for snapshot in snapshots.values()
               for episode in snapshot['episodes'] for aim in episode['aims']}
    aims = {aim.id: aim for aim in IlrLogicalAim.objects.filter(pk__in=aim_ids).select_related('base_aim')}
    source_inputs = _source_projection_inputs(
        [profile.learner_id for profile in profiles.values() if profile.id in revisions])
    rpl_hours = _management_rpl_hours(profiles, snapshots, source_inputs)
    current_config_ids = {}
    if revisions:
        for reporting_provider in {profile.provider_id: profile.provider for profile in profiles.values()}.values():
            try:
                current_config_ids[reporting_provider.id] = _approved_config(
                    reporting_provider, year, timezone.now().date()).id
            except ValueError:
                pass
    release_fields = _release_pins(year) if revisions else {}
    reads = {}
    for profile in profiles.values():
        revision = revisions.get(profile.id)
        profile_decisions = decisions.get(profile.id, [])
        latest_learner_decision = global_decisions.get(profile.learner_id)
        reads[profile.id] = {'profile': profile, 'revision': revision,
            'validated': validations.get(profile.id),
            'qa': qa_events.get(revision.id) if revision else None,
            'open_draft': profile.id in open_drafts,
            'included': bool(revision and (profile.id, revision.id) in included),
            'latest_decision': latest_learner_decision}
        if revision:
            snapshot = snapshots[profile.id]
            reads[profile.id].update({
                'snapshot': snapshot,
                'source_pair': _source_projection(profile.learner_id,
                    prepared=source_inputs[profile.learner_id]),
                'config_current': revision.provider_config_id == current_config_ids.get(profile.provider_id),
                'release_fields': release_fields,
                'batch_intent': _batch_preview_from_rows(profile, revision,
                    profile_decisions, aims, snapshot=snapshot,
                    global_decision=latest_learner_decision),
                'rpl_hours_proposals': rpl_hours.get(profile.learner_id, {}),
            })
    return reads


def _global_batch_decisions(learner_ids):
    """Resolve the latest learner-wide mode across all reporting years in one read."""
    latest = {}
    for decision in IlrBatchDecision.objects.filter(
            profile__learner_id__in=learner_ids, episode__isnull=True,
            aim__isnull=True).select_related('profile').order_by('recorded_at', 'id'):
        latest[decision.profile.learner_id] = decision
    return latest


def _management_rpl_hours(profiles, snapshots, source_inputs):
    """Batch HRS4 source evidence; use the reconciliation rule for its amount."""
    targets = []
    for profile in profiles.values():
        snapshot = snapshots.get(profile.id)
        if not snapshot:
            continue
        for episode in snapshot['episodes']:
            for aim in episode.get('aims', []):
                if str(aim.get('aim_type')) == '1' and any(
                        row.get('type') == 'HRS' and str(row.get('code')) == '4'
                        for row in aim.get('hours_records', [])):
                    targets.append((profile.learner_id, str(episode['episode_id']),
                                    str(aim['logical_aim_id'])))
    if not targets:
        return {}
    episode_ids = {uuid.UUID(row[1]) for row in targets}
    aim_ids = {uuid.UUID(row[2]) for row in targets}
    episodes = {str(row['id']): row for row in IlrLearnerEpisode.objects.filter(
        pk__in=episode_ids).values('id', 'learner_id', 'source_assessment_id')}
    assessments = {row['id']: row for row in Assessment.objects.filter(
        pk__in=[row['source_assessment_id'] for row in episodes.values()]
    ).values('id', 'learner_id', 'review')}
    aims = {str(row['id']): row for row in IlrLearningDelivery.objects.filter(
        pk__in=aim_ids).values('id', 'episode_id', 'aim_type', 'funding_model', 'programme_type')}
    proposals = {}
    for learner_id, episode_id, aim_id in targets:
        result = proposals.setdefault(learner_id, {})
        key = (episode_id, aim_id)
        result[key] = None
        episode, aim = episodes.get(episode_id), aims.get(aim_id)
        if (not episode or episode['learner_id'] != learner_id or not aim or
                str(aim['episode_id']) != episode_id or aim['aim_type'] != '1' or
                (aim['funding_model'], aim['programme_type']) != ('36', '25')):
            continue
        source = source_inputs[learner_id]
        assessment = assessments.get(episode['source_assessment_id'])
        if not assessment or assessment['learner_id'] != learner_id:
            continue
        approval = (assessment.get('review') or {}).get('trainingPlanApproval') or {}
        if approval.get('status') != 'approved' or not approval.get('reportId'):
            continue
        report = next((row for row in source['reports'] if
                       str(row['id']) == str(approval['reportId']) and
                       row['status'] == 'finalised'), None)
        if report:
            reductions = [row['reduced_hours'] for row in source['reductions']
                          if row['report_id'] == report['id']]
            result[key] = _approved_rpl_hours(approval, report, reductions)
    return proposals


def management_list(*, year, search='', programme='', cohort='',
                    programme_status='', reporting_status='', page=1, page_size=20, batch_filters=None, period=None):
    _aliases()
    if year != '2026-27':
        fail('year', 'Only the pinned 2026/27 collection is available', 400)
    if batch_filters is not None:
        _check_filters(batch_filters, period)
    approved_providers = list(IlrProviderIdentity.objects.filter(status='approved')
                              .order_by('created_at', 'id')[:2])
    provider = approved_providers[0] if len(approved_providers) == 1 else None
    setup = ('provider_missing' if not approved_providers else
             'provider_ambiguous' if provider is None else None)
    if provider is not None:
        try:
            _approved_config(provider, year, timezone.now().date())
        except ValueError:
            setup = 'config_missing'
    learners = with_aptem_status(EnrolmentUser.all_learners.using('enrolment').filter(
        learner_type='apprenticeship'))
    rows = list(learners.order_by('id').values('id', 'username', 'reference_number',
        'programme', 'cohort', 'programme_status', '_aptem_programme_status'))
    ids = [row['id'] for row in rows]
    profiles = {}
    for profile in IlrLearnerReportingProfile.objects.filter(
            collection_year=year, learner_id__in=ids).select_related('provider', 'initial_reference'):
        if profile.learner_id in profiles:
            fail('provider_ambiguous', 'Learner reporting history has conflicting provider identities')
        profiles[profile.learner_id] = profile
    episodes = {}
    for episode in IlrLearnerEpisode.objects.filter(
            learner_id__in=ids, collection_year=year).select_related(
            'catalogue_programme', 'confirmed_cohort').order_by('-learning_start_date', '-created_at'):
        episodes.setdefault(episode.learner_id, episode)
    programme_statuses = set()
    for row in rows:
        aptem_status = str(row.pop('_aptem_programme_status') or '').strip()
        local_status = str(row['programme_status'] or '').strip()
        row['programme_status'] = ('Withdrawn' if aptem_status.casefold() == 'withdrawn'
                                   else local_status or DEFAULT_PROGRAMME_STATUS)
        episode = episodes.get(row['id'])
        programme_statuses.add(row['programme_status'])
        if episode and episode.catalogue_programme_id:
            row['programme'] = episode.catalogue_programme.name or row['programme']
        if episode and episode.confirmed_cohort_id:
            row['cohort'] = episode.confirmed_cohort.name or row['cohort']
        if row['programme']:
            row['programme'] = row['programme'].strip()
    if batch_filters is not None:
        rows = [row for row in rows if _matches_placement(row, batch_filters)]
        profiles = {r['id']: profiles[r['id']] for r in rows if r['id'] in profiles}
        registry = set()
    else:
        registry = set(IlrLearnerReference.objects.filter(learner_id__in=ids).values_list('learner_id', flat=True))
    reads = _management_profile_reads(year, profiles)
    counts = {}
    provider_summary = {'total': len(rows), 'locally_eligible': 0,
                        'validation_errors': 0, 'incomplete': 0, 'status_counts': counts}
    filtered = []
    filtered_summary = {'total': 0, 'locally_eligible': 0,
                        'validation_errors': 0, 'incomplete': 0, 'status_counts': {}}
    programmes, cohorts = set(), set()
    matches = []
    term = search.casefold() if search else ''
    programme_term = programme.casefold() if programme else ''
    programme_status_term = programme_status.strip().casefold() if programme_status else ''
    cohort_term = cohort.casefold() if cohort else ''

    def add_summary(summary, status, validation, ready):
        summary['total'] += 1
        summary['status_counts'][status] = summary['status_counts'].get(status, 0) + 1
        summary['locally_eligible'] += ready
        summary['validation_errors'] += (validation or {}).get('error', 0)
        summary['incomplete'] += status in {'reporting_not_started', 'incomplete_records'}

    for row in rows:
        profile = profiles.get(row['id'])
        state = {}
        if profile:
            status, state, _ = _profile_state(profile, reads=reads[profile.id], summary_only=True)
            validation = (state.get('validation') or {}).get('counts')
        else:
            status = 'reporting_not_started' if row['id'] in registry else 'historical_reconciliation_required'
            validation = None
        row['ready'] = state.get('diagnostic_export_eligible') is True
        if batch_filters is not None:
            readiness = batch_filters['readiness']
            if readiness == 'all' or row['ready'] == (readiness == 'ready'):
                matches.append(_preview_row(row, reads.get(profile.id) if profile else None, period))
            continue
        counts[status] = counts.get(status, 0) + 1
        provider_summary['locally_eligible'] += row['ready']
        provider_summary['validation_errors'] += (validation or {}).get('error', 0)
        provider_summary['incomplete'] += status in {'reporting_not_started', 'incomplete_records'}
        if row['programme']:
            programmes.add(str(row['programme']).strip())
        if row['cohort']:
            cohorts.add(str(row['cohort']).strip())
        if (term and term not in str(row['username'] or '').casefold()
                and term not in str(row['reference_number'] or '').casefold()):
            continue
        if programme_term and programme_term not in str(row['programme'] or '').casefold():
            continue
        if cohort_term and cohort_term not in str(row['cohort'] or '').casefold():
            continue
        if programme_status_term and row['programme_status'].casefold() != programme_status_term:
            continue
        if reporting_status and status != reporting_status:
            continue
        add_summary(filtered_summary, status, validation, row['ready'])
        filtered.append((row, profile, status, validation))
    if batch_filters is not None:
        return _filter_result(matches, reads, provider, setup, year, period, batch_filters)
    paginator = Paginator(filtered, min(max(int(page_size), 1), 100))
    selected = paginator.get_page(page)
    page_rows = []
    for row, profile, status, validation in selected.object_list:
        if profile:
            _, state, issues = _profile_state(profile, reads=reads[profile.id])
            candidate = state.get('candidate')
        else:
            candidate = None
            issues = (['Create a reporting profile.'] if row['id'] in registry
                      else ['Historical Aptem identity requires reconciliation.'])
        page_rows.append({**row, 'profile_id': str(profile.id) if profile else None,
                          'status': status, 'validation': validation,
                          'candidate': candidate, 'issues': issues})
    history = list(IlrBatch.objects.filter(collection_year=year)
                   .order_by('-created_at')[:20])
    history_ids = [batch.id for batch in history]
    artifacts = {row.batch_id: row for row in IlrXmlArtifact.objects.filter(batch_id__in=history_ids)}
    member_counts = {row['batch_id']: row['total'] for row in IlrBatchMembership.objects.filter(
        batch_id__in=history_ids).values('batch_id').annotate(total=Count('id'))}
    return {'learners': page_rows, 'page': selected.number,
            'pages': paginator.num_pages, 'total': paginator.count,
            'counts': provider_summary['status_counts'],
            'summary': {'provider': provider_summary, 'filtered': filtered_summary},
            'options': {'programmes': sorted(programmes), 'cohorts': sorted(cohorts),
                        'programme_statuses': sorted(programme_statuses)},
            'providers': ({'id': str(provider.id), 'ukprn': provider.ukprn,
                           'name': provider.legal_name} if provider else None),
            'reporting_setup': setup,
            'history': [batch_row(row, preloaded={'artifact': artifacts.get(row.id),
                        'learner_count': member_counts.get(row.id, 0)}) for row in history],
            'full_return': {'eligible': False, 'blockers': [
                'Historical Aptem reporting and accepted year-to-date history are not reconciled.',
                'Other funding scopes and complete provider obligations are not verified.',
            ]}}


def batch_row(batch, *, preloaded=None):
    artifact = preloaded['artifact'] if preloaded is not None else IlrXmlArtifact.objects.filter(batch=batch).first()
    return {'id': str(batch.id), 'collection_year': batch.collection_year,
            'return_period': batch.return_period, 'export_type': batch.export_type,
            'created_at': batch.created_at.isoformat(), 'created_by': batch.created_by,
            'reason': batch.reason, 'scope_sha256': batch.scope_sha256,
            'learner_count': (preloaded['learner_count'] if preloaded is not None else
                              IlrBatchMembership.objects.filter(batch=batch).count()),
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


def _check_filters(filters, period):
    if period not in {f'R{i:02d}' for i in range(1, 15)}:
        fail('period', 'Choose a valid return period', 400)
    if not isinstance(filters, dict) or set(filters) != {'programmes', 'programme_statuses', 'readiness'}:
        fail('filters', f'Provide the Programme, {PROGRAMME_STATUS_LABEL} and Reporting Readiness filters.', 400)
    if filters['readiness'] not in ('all', 'ready', 'not_ready'):
        fail('filters', 'Choose a valid reporting readiness', 400)
    for key in ('programmes', 'programme_statuses'):
        values = filters[key]
        if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
            fail('filters', f'Choose valid programmes and values for {PROGRAMME_STATUS_LABEL}.', 400)


def _matches_placement(row, filters):
    return ((not filters['programmes'] or row['programme'] in filters['programmes'])
            and (not filters['programme_statuses'] or row['programme_status'] in filters['programme_statuses']))


def _preview_row(row, reads, period):
    intent = (reads or {}).get('batch_intent', {})
    latest = (reads or {}).get('latest_decision')
    # Learner-wide Exclude applies to every new batch; scoped exclusions also apply.
    excluded = bool(latest and latest.decision == 'exclude') or any(
        item['decision'] == 'exclude' for item in intent.get('items', []))
    blockers = list(_period_issues(reads['snapshot'], period)) if row['ready'] else []
    if (latest and latest.decision == 'force'
            and latest.collection_year != reads['profile'].collection_year):
        blockers.append('Force Include is set for another Schema Year.')
    return {**row, 'profile_id': str(reads['profile'].pk) if reads else None,
            'excluded': excluded, 'forced': bool(latest and latest.decision == 'force'
                                                and latest.collection_year == reads['profile'].collection_year),
            'blockers': blockers}


def _filter_result(matches, reads, provider, setup, year, period, filters):
    selected = [row for row in matches if row['ready'] and not row['excluded'] and not row['blockers']]
    by_id = {str(pk): data for pk, data in reads.items()}
    for issue in batch_identity_issues([by_id[row['profile_id']]['snapshot'] for row in selected]):
        row = selected[issue['index']]
        if issue['message'] not in row['blockers']:
            row['blockers'].append(issue['message'])
    entries = []
    for row in matches:
        data = by_id.get(row['profile_id'])
        if row['ready'] and (setup or data['profile'].provider_id != provider.pk):
            row['blockers'].append('Confirm the current approved provider and reporting configuration.')
        row['included'] = row['ready'] and not row['excluded'] and not row['blockers']
        if row['included']:
            revision = data['revision']
            entries.append({'profile_id': row['profile_id'], 'candidate_id': str(revision.id),
                            'candidate_sha256': revision.snapshot_sha256})
    return {'learners': matches, 'entries': entries, 'provider_id': str(provider.pk) if provider else None,
            'preview_digest': _digest([year, period, filters, entries]),
            'counts': {'matching': len(matches), 'eligible': sum(row['ready'] and not row['excluded']
                                                                and not row['blockers'] for row in matches),
                       'not_ready': sum(not row['ready'] for row in matches),
                       'excluded': sum(row['excluded'] for row in matches), 'included': len(entries)},
            'reporting_setup': setup}


def _selection(provider, year, entries, period, *, lock=False):
    if not isinstance(entries, list) or not entries or len(entries) > 500:
        fail('selection', 'Select 1 to 500 learner candidates', 400)
    parsed = []
    expected = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {'profile_id', 'candidate_id', 'candidate_sha256'}:
            fail('selection', 'Each learner needs an exact candidate ID and SHA-256', 400)
        try:
            profile_id = uuid.UUID(str(entry['profile_id']))
            candidate_id = uuid.UUID(str(entry['candidate_id']))
        except (ValueError, TypeError):
            fail('selection', 'Candidate and profile IDs must be UUIDs', 400)
        if profile_id in expected:
            fail('duplicate_profile', 'A learner can appear only once in a batch', 400)
        expected[profile_id] = (candidate_id, entry['candidate_sha256'])
    query = IlrLearnerReportingProfile.objects.filter(
        pk__in=expected.keys(), provider_id=provider.pk, collection_year=year)
    if lock:
        _lock_learners(query.values_list('learner_id', flat=True), provider.pk)
        query = query.select_for_update(of=('self',)).order_by('learner_id')
    profiles = {profile.learner_id: profile for profile in query.select_related('provider', 'initial_reference')}
    if len(profiles) != len(expected):
        fail('provider_scope', 'Candidate belongs to another provider or year')
    reads = _management_profile_reads(year, profiles)
    for profile in profiles.values():
        data = reads[profile.id]
        revision = data['revision']
        if not revision or (revision.id, revision.snapshot_sha256) != expected[profile.id]:
            fail('stale_candidate', 'Reload the latest sealed candidate before previewing')
        qa_state(profile.id, reads=data, summary_only=True)
        gate = data['export_gate']
        if data.get('latest_decision') and data['latest_decision'].decision == 'exclude':
            gate = {**gate, 'eligible': False,
                    'blockers': [*gate['blockers'], 'Learner is excluded from all new batches.']}
        if (data.get('latest_decision') and data['latest_decision'].decision == 'force'
                and data['latest_decision'].collection_year != year):
            gate = {**gate, 'eligible': False,
                    'blockers': [*gate['blockers'], 'Force Include is set for another Schema Year.']}
        snapshot = data['snapshot']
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
        internal = management_list(year=year, page_size=100)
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
    # Check the exact reviewed revisions under the same learner and profile locks as corrections.
    parsed = _selection(provider, year, entries, period, lock=True)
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
    sources = _source_projection_inputs([row['profile'].learner_id for row in parsed])
    for row in parsed:
        learner_id = row['profile'].learner_id
        if _source_projection(learner_id, prepared=sources[learner_id])[1] != row['revision'].source_digest:
            fail('source_changed', 'Learner evidence changed during batch generation')
    scope_sha = _digest([{'profile': str(row['profile'].id), 'revision': str(row['revision'].id),
                          'sha256': row['revision'].snapshot_sha256} for row in parsed])
    batch = IlrBatch.objects.create(provider=provider, collection_year=year, return_period=period,
        export_type=export_type, request_key=request_key, request_sha256=request_sha,
        scope_sha256=scope_sha, created_by=actor, reason=reason)
    memberships = []
    for row in parsed:
        gate, revision, profile = row['gate'], row['revision'], row['profile']
        memberships.append(IlrBatchMembership(batch=batch, profile=profile, revision=revision,
            reference=profile.initial_reference, validation_event=gate['validation_event'],
            qa_event=gate['qa_event'] if gate['qa_event'] and gate['qa_event'].event_type == 'qa_verified' else None,
            snapshot_sha256=revision.snapshot_sha256, source_digest=revision.source_digest,
            validation_digest=_validation_digest(gate['validation']), aim_count=row['aim_count']))
    IlrBatchMembership.objects.bulk_create(memberships)
    IlrXmlArtifact.objects.create(batch=batch, xml_bytes=xml_bytes,
        artifact_sha256=hashlib.sha256(xml_bytes).hexdigest(),
        filename=filename, xsd_sha256=xsd_sha,
        rule_sha256=parsed[0]['gate']['validation']['rule_sha256'],
        validation_summary={'learners': len(parsed), 'aims': sum(row['aim_count'] for row in parsed),
                            'errors': 0, 'review_required': 0}, generated_at=generated_at)
    return batch
