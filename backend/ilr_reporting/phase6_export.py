"""Locked diagnostic XML generation; no reporting-state transition."""
from __future__ import annotations

import hashlib
import json

from django.db import transaction
from django.utils import timezone

from programme_suitability.phase4b_models import (
    IlrLearnerReportingProfile, IlrReportingAuditEvent, IlrReportingRevision,
)
from programme_suitability.phase7_models import IlrXmlArtifact
from .phase4b_service import _lock, _request_hash, _source_projection, fail
from .phase5_qa import diagnostic_eligibility, qa_state, _validation_digest
from .phase6_xml import SCHEMA_ZIP_SHA256, XmlMappingError, serialize_individual
from .phase7_artifacts import allocate_filename


def diagnostic_status(profile_id):
    state = qa_state(profile_id)
    event = IlrReportingAuditEvent.objects.filter(
        profile_id=profile_id, event_type='diagnostic_xml'
    ).order_by('-occurred_at', '-id').first()
    current = state.get('candidate') or {}
    artifact = IlrXmlArtifact.objects.filter(diagnostic_event=event).first() if event else None
    state['diagnostic_xml'] = ({'artifact_sha256': event.artifact_sha256,
        'event_id': str(event.id), 'filename': artifact.filename if artifact else None,
        'candidate_id': str(event.revision_id), 'generated_at': event.occurred_at.isoformat(),
        'current_candidate': str(event.revision_id) == current.get('id')}
        if event else None)
    return state


@transaction.atomic(using='default')
def generate_diagnostic_xml(profile_id, *, candidate_id, candidate_sha256,
                            actor, reason, request_key):
    profile = IlrLearnerReportingProfile.objects.select_related('provider').get(pk=profile_id)
    _lock(profile.learner_id, profile.provider_id)
    profile = IlrLearnerReportingProfile.objects.select_for_update().select_related(
        'provider', 'initial_reference').get(pk=profile_id)
    revision = IlrReportingRevision.objects.filter(profile=profile).order_by('-number').first()
    if revision is None or revision.id != candidate_id or revision.snapshot_sha256 != candidate_sha256:
        fail('stale_candidate', 'Reload and select the latest sealed reporting candidate')
    if not str(reason).strip():
        fail('reason_required', 'Record why diagnostic XML is being generated', 400)
    request_hash = _request_hash('diagnostic_xml', str(profile_id), {
        'candidate_id': str(candidate_id), 'candidate_sha256': candidate_sha256,
        'reason': reason})
    prior = IlrReportingAuditEvent.objects.filter(request_key=request_key).first()
    if prior and (prior.event_type != 'diagnostic_xml' or prior.revision_id != revision.id
                  or prior.request_sha256 != request_hash):
        fail('request_key_conflict', 'Request key belongs to a different diagnostic export')
    if prior:
        artifact = IlrXmlArtifact.objects.filter(diagnostic_event=prior).first()
        if artifact is None:
            fail('artifact_missing', 'Stored artifact for this export is unavailable')
        return {'xml': bytes(artifact.xml_bytes).decode('utf-8'),
                'artifact_sha256': artifact.artifact_sha256, 'xsd_sha256': artifact.xsd_sha256,
                'filename': artifact.filename, 'candidate_id': str(revision.id),
                'candidate_number': revision.number, 'snapshot_sha256': revision.snapshot_sha256,
                'collection_year': profile.collection_year, 'event_id': str(prior.id),
                'diagnostic_only': True, 'government_submission_ready': False}
    gate = diagnostic_eligibility(profile, revision)
    if not gate['eligible']:
        fail('diagnostic_blocked', ' '.join(gate['blockers']))
    generated_at = timezone.now()
    serial, filename = allocate_filename(profile.provider.ukprn, generated_at)
    try:
        xml_bytes, xsd_sha = serialize_individual(json.loads(revision.canonical_snapshot),
            ukprn=profile.provider.ukprn, prepared_at=generated_at, serial=serial)
    except XmlMappingError as exc:
        fail('xml_validation', f'{exc.path}: {exc}', 422)
    # Re-read unmanaged source evidence while the managed profile remains locked.
    if _source_projection(profile.learner_id)[1] != revision.source_digest:
        fail('source_changed', 'Learner evidence changed while generating XML')
    artifact_sha = hashlib.sha256(xml_bytes).hexdigest()
    validated = gate['validation_event']
    event = IlrReportingAuditEvent.objects.create(
            provider=profile.provider, profile=profile, revision=revision,
            event_type='diagnostic_xml', snapshot_sha256=revision.snapshot_sha256,
            artifact_sha256=artifact_sha, actor=actor, reason=reason,
            request_key=request_key, request_sha256=request_hash,
            metadata={'candidate_id': str(revision.id), 'candidate_number': revision.number,
                'collection_year': profile.collection_year, 'xsd_sha256': xsd_sha,
                'xsd_zip_sha256': SCHEMA_ZIP_SHA256,
                'rule_sha256': gate['validation']['rule_sha256'],
                'validation_sha256': revision.validation_sha256,
                'validation_digest': _validation_digest(gate['validation']),
                'validation_event_id': str(validated.id),
                'source_digest': revision.source_digest,
                'provider_config_id': str(revision.provider_config_id),
                'human_qa_required': gate['human_qa_required'],
                'qa_event_id': str(gate['qa_event'].id) if gate['qa_event'] else None,
                'diagnostic_only': True},
        )
    artifact = IlrXmlArtifact.objects.create(
        diagnostic_event=event, xml_bytes=xml_bytes, artifact_sha256=artifact_sha,
        filename=filename,
        xsd_sha256=xsd_sha, rule_sha256=gate['validation']['rule_sha256'],
        validation_summary={'error': 0, 'review_required': 0}, generated_at=generated_at)
    return {'xml': xml_bytes.decode('utf-8'), 'artifact_sha256': artifact_sha,
            'xsd_sha256': xsd_sha, 'filename': artifact.filename, 'candidate_id': str(revision.id),
            'candidate_number': revision.number, 'snapshot_sha256': revision.snapshot_sha256,
            'collection_year': profile.collection_year, 'event_id': str(event.id),
            'diagnostic_only': True, 'government_submission_ready': False}
