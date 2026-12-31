"""Isolated, whole-learner Phase 4B reporting workflow.

All writes use the managed default connection. The unmanaged learner sources
must be colocated with it; the normal application does not enable this service.
"""
from __future__ import annotations

import copy
import hashlib
import json
import uuid
from datetime import date
from pathlib import Path

from django.db import connections, models, transaction
from django.utils import timezone

from enrolment_api.employment_status_history import HISTORY_KEY, ilr_records, onboarding_record
from enrolment_api.ilr_effective_dates import EMPLOYMENT_FIRST_SAVED_KEY, employment_first_saved_date
from enrolment_api.ilr_health import ADHD_HEALTH_OPTION
from enrolment_api.wizard_steps import ilr_details_draft
from enrolment_api.models import ExtendedIlr, WizardIlrLearnerDetails, WizardPersonalDetails, WizardPlr
from learner_api.models import ApprenticeshipAgreement, EnrolmentUser, IlrDocument, TrainingPlanDocument
from programme_suitability.learner_ilr_models import (
    IlrAimFam, IlrAimFinancialRecord, IlrAimHoursRecord,
    IlrAimProviderMonitoring, IlrLearnerEpisode, IlrLearningDelivery,
)
from programme_suitability.models import (
    Assessment, SuitabilityRplDocumentSignature, SuitabilityRplReduction,
    SuitabilityRplReport,
)
from programme_suitability.phase4b_identity_models import IlrLearnerReference, IlrProviderIdentity
from programme_suitability.phase4b_models import (
    IlrBatchDecision, IlrCorrectionDraft, IlrLearnerFam, IlrLearnerReportingProfile,
    IlrLogicalAim, IlrLogicalEpisode, IlrProviderReportingConfig,
    IlrProviderSpecLearnerMonitoring, IlrReportingAuditEvent, IlrReportingRevision,
)

from .catalogue import SUPPORTED_YEARS
from .learner_repository import aim_data
from .reporting_revisions import ReportingRevisionError, canonical_snapshot


class Phase4bError(ValueError):
    def __init__(self, code: str, message: str, status: int = 409):
        self.code, self.status = code, status
        super().__init__(message)


def fail(code, message, status=409):
    raise Phase4bError(code, message, status)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def _digest(value):
    return hashlib.sha256(_json(value).encode('utf-8')).hexdigest()


def _source_hash(value):
    # Source fields can contain dates, decimals and UUIDs. Only their digest
    # enters the manifest; no signature or personal value enters an audit row.
    payload = json.dumps(value, sort_keys=True, separators=(',', ':'),
                         ensure_ascii=False, allow_nan=False, default=str)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def _table_exists(model):
    # Unmanaged sources are not all installed in the synthetic rehearsal.
    # Missing/present is itself part of the source digest.
    table = '"' + model._meta.db_table + '"'
    with connections['default'].cursor() as cursor:
        cursor.execute('SELECT to_regclass(%s)', [table])
        return cursor.fetchone()[0] is not None


def _aliases():
    if 'enrolment' not in connections or connections['default'].vendor != 'postgresql':
        fail('database_boundary', 'Phase 4B requires one PostgreSQL database', 503)
    a, b = connections['default'].settings_dict, connections['enrolment'].settings_dict
    # Django's default alias stores the implicit PostgreSQL port as "5432";
    # database_from_url stores it as "" when the URL omits an explicit port.
    # Both connect to port 5432, so compare their effective values.
    if (any(str(a.get(key) or '') != str(b.get(key) or '')
            for key in ('ENGINE', 'NAME', 'HOST', 'USER'))
            or str(a.get('PORT') or '5432') != str(b.get('PORT') or '5432')):
        fail('database_boundary', 'Managed reporting and learner storage must be colocated', 503)


def _lock(learner_id, provider_id):
    _lock_learners([learner_id], provider_id)


def _lock_learners(learner_ids, provider_id):
    ids = sorted(set(learner_ids))
    keys = [f'ilr-report:{provider_id}:{learner_id}' for learner_id in ids]
    with connections['default'].cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(hashtextextended(k, 0)) '
                       'FROM unnest(%s::text[]) WITH ORDINALITY AS locks(k, n) ORDER BY n', [keys])
        cursor.execute('SELECT id FROM enrolment."Created_users" WHERE id = ANY(%s) ORDER BY id FOR SHARE', [ids])
        if len(cursor.fetchall()) != len(ids):
            fail('learner_identity', 'Learner source row is unavailable', 404)


def _learner(learner_id):
    row = EnrolmentUser.all_learners.using('default').filter(pk=learner_id).first()
    if row is None or not row.uuid or not row.reference_number:
        fail('learner_identity', 'Learner identity and reference are required', 404)
    if str(row.learner_type or '').casefold() != 'apprenticeship':
        fail('learner_scope', 'This reporting workflow requires an apprenticeship learner', 422)
    return row


def _request_hash(operation, scope, payload):
    return _digest({'operation': operation, 'scope': scope, 'payload': payload})


def _audit(provider, event_type, actor, reason, *, profile=None, config=None,
           revision=None, request_key=None, request_sha256=None, before=None, after=None,
           metadata=None):
    return IlrReportingAuditEvent.objects.create(
        provider=provider, profile=profile, config=config, revision=revision,
        event_seq=1 if revision else None, event_type=event_type,
        revision_state='sealed' if revision else None,
        snapshot_sha256=revision.snapshot_sha256 if revision else None,
        actor=actor, reason=reason, request_key=request_key,
        request_sha256=request_sha256, before_sha256=before, after_sha256=after,
        metadata=metadata or {},
    )


def _approved_config(provider, year, on_date):
    # The latest start wins. Its hard end is checked after selection; there is
    # no fallback to an earlier open-ended version.
    config = IlrProviderReportingConfig.objects.filter(
        provider=provider, collection_year=year, status='approved', effective_from__lte=on_date,
    ).order_by('-effective_from', '-version').first()
    if config is None or (config.effective_to and config.effective_to < on_date):
        fail('config_unavailable', 'No approved provider configuration covers this reporting date')
    return config


@transaction.atomic(using='default')
def create_provider_identity(*, ukprn, legal_name, actor, reason, request_key):
    _aliases()
    request_hash = _request_hash('provider_identity', 'global',
        {'ukprn': ukprn, 'legal_name': legal_name, 'reason': reason})
    replay = IlrReportingAuditEvent.objects.filter(request_key=request_key).first()
    if replay:
        if replay.event_type == 'provider_created' and replay.request_sha256 == request_hash:
            return replay.provider
        fail('request_key_conflict', 'Request key belongs to another provider operation')
    if not str(reason).strip() or not str(legal_name).strip():
        fail('provider_fields', 'Provider name and reason are required', 400)
    provider = IlrProviderIdentity.objects.create(
        ukprn=ukprn, legal_name=legal_name.strip(), status='draft', created_by=actor)
    _audit(provider, 'provider_created', actor, reason, request_key=request_key,
           request_sha256=request_hash)
    return provider


@transaction.atomic(using='default')
def approve_provider_identity(provider_id, *, actor, reason, request_key):
    _aliases()
    provider = IlrProviderIdentity.objects.select_for_update().get(pk=provider_id)
    request_hash = _request_hash('provider_approve', str(provider_id), {'reason': reason})
    replay = IlrReportingAuditEvent.objects.filter(request_key=request_key).first()
    if replay:
        if replay.provider_id == provider.id and replay.event_type == 'provider_approved' and replay.request_sha256 == request_hash:
            return provider
        fail('request_key_conflict', 'Request key belongs to another provider operation')
    if provider.status != 'draft' or provider.ukprn is None or not str(reason).strip():
        fail('provider_approval', 'Draft provider needs a UKPRN and approval reason')
    provider.status = 'approved'
    provider.approved_by = actor
    provider.approved_at = timezone.now()
    provider.save(update_fields=('status', 'approved_by', 'approved_at'))
    _audit(provider, 'provider_approved', actor, reason, request_key=request_key,
           request_sha256=request_hash)
    return provider


@transaction.atomic(using='default')
def create_provider_config(provider_id, *, year, effective_from, effective_to=None,
                           reporting_scope=None, he_applicability='unconfirmed', actor, reason,
                           request_key):
    _aliases()
    if not isinstance(reporting_scope or {}, dict) or type((reporting_scope or {}).get('human_qa_required', False)) is not bool:
        fail('qa_policy', 'Human QA policy must be a boolean in provider reporting scope', 400)
    provider = IlrProviderIdentity.objects.select_for_update().get(pk=provider_id, status='approved')
    payload = {'year': year, 'effective_from': effective_from, 'effective_to': effective_to,
               'reporting_scope': reporting_scope or {}, 'he_applicability': he_applicability,
               'reason': reason}
    request_hash = _request_hash('provider_config', str(provider_id), payload)
    replay = IlrReportingAuditEvent.objects.filter(request_key=request_key).first()
    if replay:
        if replay.provider_id == provider.id and replay.event_type == 'config_draft' and replay.request_sha256 == request_hash:
            return replay.config
        fail('request_key_conflict', 'Request key belongs to another provider operation')
    if IlrProviderReportingConfig.objects.filter(provider=provider, collection_year=year, status='draft').exists():
        fail('draft_exists', 'Complete the open provider configuration draft first')
    version = (IlrProviderReportingConfig.objects.filter(provider=provider, collection_year=year)
               .order_by('-version').values_list('version', flat=True).first() or 0) + 1
    config = IlrProviderReportingConfig.objects.create(
        provider=provider, collection_year=year, version=version,
        effective_from=date.fromisoformat(effective_from),
        effective_to=date.fromisoformat(effective_to) if effective_to else None,
        reporting_scope=reporting_scope or {}, he_applicability=he_applicability,
        created_by=actor,
    )
    _audit(provider, 'config_draft', actor, reason, config=config,
           request_key=request_key, request_sha256=request_hash)
    return config


@transaction.atomic(using='default')
def approve_provider_config(config_id, *, expected_revision, actor, reason, request_key):
    _aliases()
    provider_id = IlrProviderReportingConfig.objects.values_list('provider_id', flat=True).get(pk=config_id)
    IlrProviderIdentity.objects.select_for_update().get(pk=provider_id)
    config = IlrProviderReportingConfig.objects.select_for_update().select_related('provider').get(pk=config_id)
    request_hash = _request_hash('config_approve', str(config_id),
        {'revision': expected_revision, 'reason': reason})
    replay = IlrReportingAuditEvent.objects.filter(request_key=request_key).first()
    if replay:
        if replay.config_id == config.id and replay.event_type == 'config_approved' and replay.request_sha256 == request_hash:
            return config
        fail('request_key_conflict', 'Request key belongs to another provider operation')
    if config.status != 'draft' or config.revision != expected_revision:
        fail('stale_config', 'Provider configuration has changed')
    config.status = 'approved'
    config.approved_by = actor
    config.approved_at = timezone.now()
    config.revision += 1
    config.save(update_fields=('status', 'approved_by', 'approved_at', 'revision', 'updated_at'))
    _audit(config.provider, 'config_approved', actor, reason, config=config,
           request_key=request_key, request_sha256=request_hash)
    return config


@transaction.atomic(using='default')
def create_profile(learner_id, *, provider_id, year, reporting_date, actor, reason,
                   request_key=None):
    _aliases()
    approved_ids = list(IlrProviderIdentity.objects.filter(status='approved')
                        .values_list('id', flat=True)[:2])
    if not approved_ids:
        fail('provider_unavailable', 'An approved reporting identity is required')
    if len(approved_ids) != 1:
        fail('provider_ambiguous', 'More than one approved reporting identity needs review')
    if approved_ids[0] != provider_id:
        fail('provider_conflict', 'Reporting identity differs from the approved identity')
    _lock(learner_id, provider_id)
    provider = IlrProviderIdentity.objects.get(pk=provider_id, status='approved')
    learner = _learner(learner_id)
    request_hash = _request_hash('profile_create', f'{provider_id}:{learner_id}:{year}',
        {'reporting_date': reporting_date, 'reason': reason})
    if request_key:
        replay = IlrReportingAuditEvent.objects.filter(request_key=request_key).first()
        if replay:
            if replay.provider_id == provider.id and replay.event_type == 'profile_created' and replay.request_sha256 == request_hash:
                return replay.profile
            fail('request_key_conflict', 'Request key belongs to another learner profile')
    if IlrLearnerReportingProfile.objects.filter(learner_id=learner_id).exclude(provider=provider).exists():
        fail('provider_conflict', 'An existing learner reporting identity belongs to another provider')
    if IlrLearnerReportingProfile.objects.filter(provider=provider, learner_id=learner_id, collection_year=year).exists():
        fail('profile_exists', 'This learner already has a reporting profile for that year')
    reference = IlrLearnerReference.objects.get(
        learner_id=learner_id, learner_uuid=learner.uuid, value=learner.reference_number)
    if reference.source != 'generated':
        fail('historical_pending', 'Historical references need controlled Aptem reconciliation')
    config = _approved_config(provider, year, date.fromisoformat(reporting_date))
    profile = IlrLearnerReportingProfile.objects.create(
        provider=provider, initial_config=config, initial_reference=reference,
        learner_id=learner_id, learner_uuid=learner.uuid, collection_year=year,
        history_state='new_confirmed', created_by=actor, updated_by=actor,
    )
    _audit(provider, 'profile_created', actor, reason, profile=profile,
           request_key=request_key, request_sha256=request_hash if request_key else None)
    return profile


def _profile(profile_id, learner_id=None):
    rows = IlrLearnerReportingProfile.objects.select_related('provider', 'initial_reference').filter(pk=profile_id)
    if learner_id is not None:
        rows = rows.filter(learner_id=learner_id)
    profile = rows.first()
    if profile is None:
        fail('profile_not_found', 'Learner reporting profile was not found', 404)
    return profile


@transaction.atomic(using='default')
def save_admin_record(profile_id, *, kind, record_id, values, expected_revision, actor, reason):
    _aliases()
    profile = IlrLearnerReportingProfile.objects.select_for_update().get(pk=profile_id)
    if IlrReportingRevision.objects.filter(profile=profile).exists():
        fail('sealed', 'Use a correction draft after the first reporting revision')
    if profile.revision != expected_revision:
        fail('stale_profile', 'Learner Admin records changed; reload before saving')
    if not reason.strip():
        fail('reason_required', 'Record a reason for the Admin change', 400)
    model = {'fam': IlrLearnerFam, 'monitoring': IlrProviderSpecLearnerMonitoring}.get(kind)
    if model is None:
        fail('kind', 'Unknown learner Admin record type', 400)
    allowed = {'fam_type', 'fam_code', 'source', 'evidence'} if kind == 'fam' else {'occurrence', 'value', 'source', 'evidence'}
    if set(values) != allowed:
        fail('fields', 'Supply exactly the required learner Admin fields', 400)
    if kind == 'fam':
        # The present provider scope is FM36 apprenticeship only. EHC1 is the
        # one learner FAM supported without a separate merger/HE/16-19 review.
        # Delivery FAM catalogue entries must never validate LearnerFAM.
        if profile.collection_year != '2026-27' or (values['fam_type'], values['fam_code']) != ('EHC', '1'):
            fail('fam_code', 'This learner FAM needs a separately reviewed applicability decision', 422)
    elif values['occurrence'] not in {'A', 'B'} or not values['value'].strip():
        fail('monitoring', 'Provider learner monitoring needs A or B and a value', 422)
    row = model.objects.filter(pk=record_id, profile=profile).first() if record_id else None
    if row and row.state != 'draft':
        fail('confirmed', 'Confirmed learner Admin history requires a correction draft')
    if row is None:
        row = model(profile=profile, created_by=actor)
    for key, value in values.items():
        setattr(row, key, str(value).strip())
    row.updated_by = actor
    row.save()
    profile.revision += 1
    profile.updated_by = actor
    profile.save(update_fields=('revision', 'updated_by', 'updated_at'))
    _audit(profile.provider, f'{kind}_saved', actor, reason, profile=profile)
    return row, profile.revision


def _source_projection_inputs(learner_ids):
    """Read the current source rows once per table for a provider ledger."""
    _aliases()
    learner_ids = list(learner_ids)
    if not learner_ids:
        return {}

    def first_by(rows, key):
        result = {}
        for row in rows:
            result.setdefault(key(row), row)
        return result

    def grouped(rows, key):
        result = {}
        for row in rows:
            result.setdefault(key(row), []).append(row)
        return result

    learners = {row.id: row for row in EnrolmentUser.all_learners.using('default').filter(
        id__in=learner_ids).only('id', 'uuid', 'reference_number', 'learner_type',
        'legal_sex', 'date_of_birth', 'current_postcode', 'national_insurance_number',
        'address_line_1', 'address_line_2', 'address_line_3', 'address_line_4',
        'phone_number', 'email')}
    details = first_by(WizardIlrLearnerDetails.objects.using('default').filter(
        learner_id__in=learner_ids).order_by('pk'), lambda row: row.learner_id)
    personal = first_by(WizardPersonalDetails.objects.using('default').filter(
        learner_id__in=learner_ids, learner_kind='apprenticeship').order_by('-updated_at', '-id'),
        lambda row: row.learner_id) if _table_exists(WizardPersonalDetails) else {}
    extended = first_by(ExtendedIlr.objects.using('default').filter(
        learner_id__in=learner_ids, learner_kind='apprenticeship').order_by('pk'),
        lambda row: row.learner_id)
    plr = first_by(WizardPlr.objects.using('default').filter(
        learner_id__in=learner_ids, learner_kind='apprenticeship').order_by('pk'),
        lambda row: row.learner_id) if _table_exists(WizardPlr) else {}
    starts = first_by(IlrLearningDelivery.objects.filter(
        learner_id__in=learner_ids, aim_type='1').order_by('start_date').values_list(
        'learner_id', 'start_date'), lambda row: row[0])
    assessments = first_by(Assessment.objects.filter(
        learner_id__in=learner_ids, learner_kind='apprenticeship').order_by('pk').values(),
        lambda row: row['learner_id'])
    reports = grouped(SuitabilityRplReport.objects.filter(
        learner_id__in=learner_ids, learner_kind='apprenticeship').order_by('id').values(),
        lambda row: row['learner_id'])
    report_ids = [row['id'] for group in reports.values() for row in group]
    reductions = grouped(SuitabilityRplReduction.objects.filter(
        report_id__in=report_ids).order_by('report_id', 'id').values(),
        lambda row: row['report_id'])
    signatures = grouped(SuitabilityRplDocumentSignature.objects.filter(
        learner_id__in=learner_ids, learner_kind='apprenticeship').order_by('id').values(),
        lambda row: row['learner_id'])
    documents = {}
    for name, model in (('signed_ilr_document', IlrDocument),
                        ('signed_agreement', ApprenticeshipAgreement),
                        ('signed_training_plan', TrainingPlanDocument)):
        documents[name] = (grouped(model.objects.using('default').filter(
            learner_id__in=learner_ids, learner_kind='apprenticeship').order_by('id').values(),
            lambda row: row['learner_id']) if _table_exists(model) else None)

    return {learner_id: {
        'learner': learners.get(learner_id), 'details': details.get(learner_id),
        'personal': personal.get(learner_id), 'extended': extended.get(learner_id),
        'plr': plr.get(learner_id), 'programme_start': starts.get(learner_id, (None, None))[1],
        'assessment': assessments.get(learner_id), 'reports': reports.get(learner_id, []),
        'reductions': [item for report in reports.get(learner_id, []) for item in reductions.get(report['id'], [])],
        'signatures': signatures.get(learner_id, []),
        'documents': {name: None if group is None else group.get(learner_id, [])
                      for name, group in documents.items()},
    } for learner_id in learner_ids}


def _source_projection(learner_id, *, prepared=None):
    """Read existing sources without altering wizard, signed or RPL storage."""
    _aliases()
    learner_row = prepared['learner'] if prepared is not None else _learner(learner_id)
    if learner_row is None or not learner_row.uuid or not learner_row.reference_number:
        fail('learner_identity', 'Learner identity and reference are required', 404)
    if str(learner_row.learner_type or '').casefold() != 'apprenticeship':
        fail('learner_scope', 'This reporting workflow requires an apprenticeship learner', 422)
    fields = _learner_reporting_fields(learner_id, learner_row, prepared=prepared)
    manifest = fields['source_manifest']
    assessment = prepared['assessment'] if prepared is not None else Assessment.objects.filter(learner_id=learner_id,
        learner_kind='apprenticeship').values().first()
    reports = prepared['reports'] if prepared is not None else list(SuitabilityRplReport.objects.filter(learner_id=learner_id,
        learner_kind='apprenticeship').order_by('id').values())
    if prepared is not None:
        reductions = prepared['reductions']
    else:
        report_ids = [row['id'] for row in reports]
        reductions = list(SuitabilityRplReduction.objects.filter(report_id__in=report_ids)
                          .order_by('report_id', 'id').values())
    signatures = prepared['signatures'] if prepared is not None else list(SuitabilityRplDocumentSignature.objects.filter(
        learner_id=learner_id, learner_kind='apprenticeship').order_by('id').values())
    manifest['confirmed_assessment'] = _source_hash(assessment)
    manifest['suitability_rpl'] = _source_hash(reports)
    manifest['suitability_rpl_reductions'] = _source_hash(reductions)
    manifest['suitability_rpl_signatures'] = _source_hash(signatures)
    for name, model in (('signed_ilr_document', IlrDocument),
                        ('signed_agreement', ApprenticeshipAgreement),
                        ('signed_training_plan', TrainingPlanDocument)):
        rows = prepared['documents'][name] if prepared is not None else (list(model.objects.using('default').filter(
            learner_id=learner_id, learner_kind='apprenticeship').order_by('id').values())
            if _table_exists(model) else None)
        manifest[name] = _source_hash(rows)
    return fields, _digest(manifest)


def _learner_reporting_fields(learner_id, learner_row, *, prepared=None):
    """Project the same source fields for readiness and for immutable reporting."""
    details = prepared['details'] if prepared is not None else (WizardIlrLearnerDetails.objects.using('default')
               .filter(learner_id=learner_id).first())
    personal = prepared['personal'] if prepared is not None else (WizardPersonalDetails.objects.using('default')
                .filter(learner_id=learner_id, learner_kind='apprenticeship')
                .order_by('-updated_at', '-id').first()
                if _table_exists(WizardPersonalDetails) else None)
    extended = prepared['extended'] if prepared is not None else (ExtendedIlr.objects.using('default')
                .filter(learner_id=learner_id, learner_kind='apprenticeship').first())
    plr = prepared['plr'] if prepared is not None else (WizardPlr.objects.using('default').filter(learner_id=learner_id,
            learner_kind='apprenticeship').first() if _table_exists(WizardPlr) else None)
    stored_history = (extended.wizard_draft or {}).get(HISTORY_KEY, []) if extended else []
    history = stored_history
    initial = None
    if not stored_history and details and extended:
        initial = onboarding_record(ilr_details_draft(details), employment_first_saved_date(
            (extended.wizard_draft or {}).get(EMPLOYMENT_FIRST_SAVED_KEY)))
        if initial:
            history = [initial]
    programme_start = prepared['programme_start'] if prepared is not None else (IlrLearningDelivery.objects.filter(learner_id=learner_id, aim_type='1')
                       .order_by('start_date').values_list('start_date', flat=True).first())
    employment = ilr_records(history, programme_start=programme_start)
    for row in employment:
        row['id'] = f"employment:{row['dateStatusApplies']}"
    health_codes = details.health_condition_codes if details else None
    if health_codes:
        health_codes = [code for code in health_codes if code != ADHD_HEALTH_OPTION]
    health = [{'id': f'health:{code}', 'code': str(code)} for code in health_codes or []]
    prior = {'highest_qualification': details.highest_qualification or ''} if details else {}
    sex = str((details.legal_sex if details and details.legal_sex else learner_row.legal_sex) or '').strip()
    record_dob = str(learner_row.date_of_birth or '').strip()
    personal_dob = str(personal.date_of_birth or '').strip() if personal else ''
    identity_conflicts = []
    if record_dob and personal_dob and record_dob != personal_dob:
        identity_conflicts.append('Date of birth differs between the learner record and personal-details source.')
    learner_fields = {
        'given_names': str(personal.first_name or '').strip() if personal else '',
        'family_name': str(personal.last_name or '').strip() if personal else '',
        'ethnicity': str(details.ethnicity or '').strip() if details else '',
        'sex': {'female': 'F', 'male': 'M'}.get(sex.casefold(), sex),
        'lldd_health_prob': ('1' if details.long_term_disability else '2')
            if details and details.long_term_disability is not None else '',
        'postcode_prior': str(details.postcode_prior_to_enrolment or '').strip() if details else '',
        'postcode': str(learner_row.current_postcode or '').strip(),
        'date_of_birth': record_dob or personal_dob,
        'ni_number': str((details.national_insurance_number if details and details.national_insurance_number
                          else learner_row.national_insurance_number) or '').strip(),
        'address_line_1': str(learner_row.address_line_1 or '').strip(),
        'address_line_2': str(learner_row.address_line_2 or '').strip(),
        'address_line_3': str(learner_row.address_line_3 or '').strip(),
        'address_line_4': str(learner_row.address_line_4 or '').strip(),
        'phone_number': str(learner_row.phone_number or '').strip(),
        'email': str(learner_row.email or '').strip(),
    }
    source = {
        'personal_details': {'id': personal.pk, 'updated_at': personal.updated_at.isoformat(),
                             'first_name': personal.first_name, 'last_name': personal.last_name,
                             'date_of_birth': personal_dob} if personal else None,
        'wizard_details': {'id': details.pk, 'highest_qualification': prior.get('highest_qualification'),
                           'health_condition_codes': health_codes,
                           'employment_answer': initial} if details else None,
        'extended_ilr': {'id': extended.pk, 'updated_at': extended.updated_at.isoformat(),
                         'employment_history': stored_history,
                         'employment_first_saved_at': (extended.wizard_draft or {}).get(
                             EMPLOYMENT_FIRST_SAVED_KEY)} if extended else None,
    }
    manifest = {'wizard_details': _digest(source['wizard_details']),
                'personal_details': _source_hash(source['personal_details']),
                'extended_ilr': _digest(source['extended_ilr']),
                'plr_uln': _digest({'id': plr.pk, 'uln': plr.uln} if plr else None),
                'learner_identity_fields': _source_hash(learner_fields),
                'identity_conflicts': identity_conflicts}
    return {'employment_records': employment, 'health_records': health,
            'prior_attainment': prior, 'uln': plr.uln if plr else '',
            'learner_fields': learner_fields,
            'source_manifest': manifest}


def _base_projection(profile, source):
    episodes = []
    for episode in IlrLearnerEpisode.objects.filter(learner_id=profile.learner_id).order_by('episode_number'):
        if not episode.learning_start_date:
            fail('commencement_required', 'Confirm actual commencement before opening a reporting revision.', 422)
        if episode.learner_uuid != profile.learner_uuid or episode.status != 'draft':
            fail('base_history', 'Reported or mismatched base episode requires reconciliation')
        aims = []
        for aim in IlrLearningDelivery.objects.filter(episode=episode).order_by('aim_seq_number'):
            row = aim_data(aim)
            row.update(logical_aim_id=str(aim.id), parent_id=str(aim.parent_aim_id) if aim.parent_aim_id else None)
            aims.append(row)
        episodes.append({'episode_id': str(episode.id), 'episode_number': episode.episode_number,
                         'restart_of_id': None, 'transfer_of_id': None,
                         'continuing_component_ids': [], 'fields': {'learning_start_date': episode.learning_start_date.isoformat()},
                         'aims': aims})
        if episode.source_placement.get('administrative_entry'):
            from .administration import entry_issues
            blockers = entry_issues([{'learning_start_date': episode.learning_start_date, 'aims': aims}], profile.collection_year)
            if blockers:
                fail('incomplete', blockers[0], 422)
    if not episodes:
        fail('commencement_required', 'Confirm actual learning commencement before reporting.', 422)
    return _learner_snapshot(profile, source, episodes, provider_id=profile.provider_id,
                             year=profile.collection_year, learner_uuid=profile.learner_uuid,
                             reference=profile.initial_reference.value)


def _learner_snapshot(profile, source, episodes, *, provider_id, year, learner_uuid, reference):
    return {'provider': str(provider_id), 'collection_year': year,
            'learner': {'learner_uuid': str(learner_uuid),
                        'learn_ref_number': reference,
                        'uln': source['uln'], **source['learner_fields']},
            'learner_fam_records': [
                {'id': str(row.id), 'type': row.fam_type, 'code': row.fam_code,
                 'source': row.source, 'evidence': row.evidence}
                for row in IlrLearnerFam.objects.filter(profile=profile)] if profile else [],
            'provider_learner_monitoring_records': [
                {'id': str(row.id), 'occurrence': row.occurrence, 'value': row.value,
                 'source': row.source, 'evidence': row.evidence}
                for row in IlrProviderSpecLearnerMonitoring.objects.filter(profile=profile)] if profile else [],
            'prior_attainment_records': [],
            **{key: value for key, value in source.items() if key not in {'uln', 'learner_fields'}},
            'episodes': episodes}


def _register_base(profile):
    for episode in IlrLearnerEpisode.objects.select_for_update(nowait=True).filter(learner_id=profile.learner_id).order_by('id'):
        if not episode.learning_start_date or not episode.template_version_id or not episode.confirmed_cohort_id:
            fail('commencement_required', 'Confirm actual learning commencement before sealing.', 422)
        if episode.learner_uuid != profile.learner_uuid or episode.collection_year != profile.collection_year:
            fail('base_scope', 'Base episode is outside this learner collection year')
        IlrLogicalEpisode.objects.get_or_create(
            base_episode=episode,
            defaults={'id': episode.id, 'provider': profile.provider, 'learner_id': profile.learner_id,
                      'learner_uuid': profile.learner_uuid, 'episode_number': episode.episode_number,
                      'first_collection_year': episode.collection_year, 'origin': 'base',
                      'created_by': profile.updated_by},
        )
        aims = list(IlrLearningDelivery.objects.select_for_update(nowait=True).filter(episode=episode).order_by('id'))
        for aim in aims:
            for child_model in (IlrAimFam, IlrAimFinancialRecord, IlrAimHoursRecord, IlrAimProviderMonitoring):
                # A concurrent child writer locks its row before its old
                # trigger reads aim/episode. NOWAIT aborts this seal instead
                # of waiting in the opposite lock order.
                list(child_model.objects.select_for_update(nowait=True).filter(aim=aim).order_by('id'))
        for aim in sorted(aims, key=lambda row: (row.aim_seq_number, str(row.id))):
            IlrLogicalAim.objects.get_or_create(
                base_aim=aim,
                defaults={'id': aim.id, 'provider': profile.provider, 'learner_id': profile.learner_id,
                          'learner_uuid': profile.learner_uuid, 'origin_episode_id': episode.id,
                          'origin_parent_id': aim.parent_aim_id, 'aim_type': aim.aim_type,
                          'aim_seq_number': aim.aim_seq_number, 'swsup_aim_id': str(aim.id),
                          'first_collection_year': episode.collection_year, 'origin': 'base',
                          'created_by': profile.updated_by},
            )


def _release_pins(year):
    root = Path(__file__).parent
    files = {'schema': root / 'reporting_revisions.py',
             'validation': root / 'rules.py',
             'catalogue': root / 'data' / f'catalogue_{year.replace("-", "_")}.json',
             'lars': root / 'data' / 'lars_aims_v12.csv.gz'}
    return {f'{name}_{part}': (f'phase4b-{year}' if part == 'release' else
            hashlib.sha256(path.read_bytes()).hexdigest())
            for name, path in files.items() for part in ('release', 'sha256')}


def _assign_correction_identities(profile, snapshot, actor, reason):
    """Map provisional episode/aim keys only at seal, under the learner lock."""
    episode_map = {}
    next_episode = max([0, *IlrLogicalEpisode.objects.filter(
        provider=profile.provider, learner_uuid=profile.learner_uuid).values_list('episode_number', flat=True),
        *IlrLearnerEpisode.objects.filter(learner_id=profile.learner_id).values_list('episode_number', flat=True)])
    next_aim = max([0, *IlrLogicalAim.objects.filter(
        provider=profile.provider, learner_uuid=profile.learner_uuid).values_list('aim_seq_number', flat=True),
        *IlrLearningDelivery.objects.filter(learner_id=profile.learner_id).values_list('aim_seq_number', flat=True)])
    for ep in snapshot['episodes']:
        key = str(ep['episode_id'])
        if not key.startswith('temp:'):
            continue
        next_episode += 1
        new_id = uuid.uuid4()
        predecessor = ep.get('restart_of_id') or ep.get('transfer_of_id')
        if not predecessor or str(predecessor).startswith('temp:'):
            fail('episode_link', 'A new episode needs an existing restart or transfer predecessor')
        earlier = next((row for row in snapshot['episodes']
                        if str(row.get('episode_id')) == str(predecessor)), None)
        if earlier is None:
            fail('episode_link', 'Episode predecessor must appear in the whole learner candidate')
        if ep.get('restart_of_id'):
            if not earlier.get('aims') or any(
                aim.get('completion_status') != '6' or not aim.get('actual_end_date')
                for aim in earlier['aims']):
                fail('break_history', 'Close prior programme and component aims for the agreed break')
            programmes = [aim for aim in ep.get('aims', []) if aim.get('aim_type') == '1']
            if len(programmes) != 1 or not any(
                row.get('type') == 'RES' and row.get('code') == '1'
                for row in programmes[0].get('fam_records', [])):
                fail('restart_indicator', 'Restart programme aim needs evidenced RES 1')
        IlrLogicalEpisode.objects.create(
            id=new_id, provider=profile.provider, learner_id=profile.learner_id,
            learner_uuid=profile.learner_uuid, episode_number=next_episode,
            restart_of_id=predecessor if ep.get('restart_of_id') else None,
            transfer_of_id=predecessor if ep.get('transfer_of_id') else None,
            first_collection_year=profile.collection_year, origin='correction',
            source_evidence=reason, created_by=actor,
        )
        episode_map[key] = str(new_id)
        ep['episode_id'], ep['episode_number'] = str(new_id), next_episode
    for ep in snapshot['episodes']:
        for aim in ep['aims']:
            key = str(aim['logical_aim_id'])
            if key.startswith('temp:'):
                next_aim += 1
                if next_aim > 98:
                    fail('aim_sequence', 'No remaining learner-wide aim sequence numbers')
                new_id, software_id = uuid.uuid4(), uuid.uuid4()
                parent = aim.get('parent_id')
                if parent in episode_map:
                    parent = episode_map[parent]
                if isinstance(parent, str) and parent.startswith('temp:'):
                    fail('aim_parent', 'Create the programme aim before its components')
                IlrLogicalAim.objects.create(
                    id=new_id, provider=profile.provider, learner_id=profile.learner_id,
                    learner_uuid=profile.learner_uuid, origin_episode_id=ep['episode_id'],
                    origin_parent_id=parent, aim_type=aim['aim_type'],
                    aim_seq_number=next_aim, swsup_aim_id=str(software_id),
                    first_collection_year=profile.collection_year, origin='correction',
                    source_evidence=reason, created_by=actor,
                )
                aim['logical_aim_id'], aim['aim_seq_number'], aim['swsup_aim_id'] = str(new_id), next_aim, str(software_id)
                aim['parent_id'] = parent
                episode_map[key] = str(new_id)
            elif aim.get('parent_id') in episode_map:
                # A continuing component can move beneath a new transfer
                # programme while retaining its own stable logical aim ID.
                aim['parent_id'] = episode_map[aim['parent_id']]
    for ep in snapshot['episodes']:
        ep['continuing_component_ids'] = [episode_map.get(str(value), str(value)) for value in ep.get('continuing_component_ids', [])]


@transaction.atomic(using='default')
def open_correction(profile_id, *, request_key, expected_candidate, actor, reason):
    _aliases()
    profile = IlrLearnerReportingProfile.objects.get(pk=profile_id)
    _lock(profile.learner_id, profile.provider_id)
    profile = IlrLearnerReportingProfile.objects.select_for_update().get(pk=profile_id)
    latest = IlrReportingRevision.objects.filter(profile=profile).order_by('-number').first()
    if (latest.id if latest else None) != expected_candidate:
        fail('stale_candidate', 'Reporting candidate changed; reload before opening a correction')
    existing = IlrCorrectionDraft.objects.filter(open_request_key=request_key).first()
    request_hash = _request_hash('open_correction', str(profile_id), {'base': str(expected_candidate), 'reason': reason})
    if existing:
        if existing.profile_id == profile.id and existing.request_sha256 == request_hash:
            return existing
        fail('request_key_conflict', 'Request key belongs to another correction')
    if IlrCorrectionDraft.objects.filter(profile=profile, status='open').exists():
        fail('draft_exists', 'A correction is already open for this learner')
    source, source_digest = _source_projection(profile.learner_id)
    starting = json.loads(latest.canonical_snapshot) if latest else _base_projection(profile, source)
    starting.setdefault('prior_attainment_records', [])
    changes = {'snapshot': starting, 'before_snapshot': copy.deepcopy(starting)}
    draft = IlrCorrectionDraft.objects.create(
        profile=profile, base_revision=latest, changes=changes,
        open_request_key=request_key, request_sha256=request_hash,
        source_digest=source_digest, reason=reason, created_by=actor, updated_by=actor,
    )
    _audit(profile.provider, 'correction_opened', actor, reason, profile=profile)
    return draft


@transaction.atomic(using='default')
def patch_correction(draft_id, *, snapshot, expected_revision, actor, reason,
                     date_evidence=None, reference_evidence=None, removed_aim_id=None):
    _aliases()
    scope = IlrCorrectionDraft.objects.select_related('profile').get(pk=draft_id)
    _lock(scope.profile.learner_id, scope.profile.provider_id)
    IlrLearnerReportingProfile.objects.select_for_update().get(pk=scope.profile_id)
    draft = IlrCorrectionDraft.objects.select_for_update().select_related('profile').get(pk=draft_id)
    if draft.status != 'open' or draft.draft_revision != expected_revision:
        fail('stale_draft', 'Correction changed; reload before saving')
    if not isinstance(snapshot, dict) or not reason.strip():
        fail('correction_payload', 'Supply a whole-learner candidate and change reason', 400)
    # Identity and source manifest are server-owned even in an open workspace.
    current = draft.changes['snapshot']
    if (any(snapshot.get(key) != current.get(key) for key in ('provider', 'collection_year'))
            or snapshot.get('learner', {}).get('learner_uuid') != str(draft.profile.learner_uuid)):
        fail('identity', 'Correction cannot change provider, year or learner identity')
    snapshot['source_manifest'] = current['source_manifest']
    draft.changes = {**draft.changes, 'snapshot': snapshot,
        'date_correction_evidence': [*(draft.changes.get('date_correction_evidence') or []),
                                     *(date_evidence or [])],
        'reference_correction_evidence': [*(draft.changes.get('reference_correction_evidence') or []),
                                          *(reference_evidence or [])],
        'approved_removed_aim_ids': list(dict.fromkeys([
            *(draft.changes.get('approved_removed_aim_ids') or []),
            *([removed_aim_id] if removed_aim_id else []),
        ]))}
    draft.draft_revision += 1
    draft.updated_by = actor
    draft.reason = reason
    draft.save(update_fields=('changes', 'draft_revision', 'updated_by', 'reason', 'updated_at'))
    _audit(draft.profile.provider, 'correction_updated', actor, reason, profile=draft.profile)
    return draft


def _change_provisional_aim_type(aim, episode, new_type, new_reference):
    """A registered logical aim keeps its type; a draft-only aim can be reclassified."""
    if not str(aim.get('logical_aim_id') or '').startswith('temp:') or aim.get('previously_reported'):
        fail('aim_identity', 'A sealed or previously reported aim type is a permanent reporting identity', 422)
    if new_type not in {'1', '3'}:
        fail('aim_type', 'Only official FM36 programme and component aim types are supported', 422)
    others = [row for row in episode['aims'] if row is not aim]
    if new_type == '1':
        if any(row.get('aim_type') == '1' for row in others) or new_reference != 'ZPROG001':
            fail('aim_type', 'A programme aim needs the unique ZPROG001 reference in its episode', 422)
        aim['parent_id'] = None
    else:
        parent = next((row for row in others if row.get('aim_type') == '1'), None)
        if (parent is None or any(row.get('parent_id') == aim.get('logical_aim_id') for row in others)
                or not new_reference or new_reference == 'ZPROG001'):
            fail('aim_type', 'A component needs a programme parent and its own LARS aim reference', 422)
        aim['parent_id'] = parent['logical_aim_id']


def patch_correction_change(draft_id, *, change, expected_revision, actor, reason):
    """Staff-safe correction operation; the whole snapshot stays server owned."""
    if not isinstance(change, dict) or set(change) != {'kind', 'episode_id', 'aim_id', 'record_id', 'field', 'value'}:
        fail('change_fields', 'Supply one structured correction change', 400)
    draft = IlrCorrectionDraft.objects.get(pk=draft_id)
    snapshot = copy.deepcopy(draft.changes['snapshot'])
    kind, episode_id, aim_id = change['kind'], change['episode_id'], change['aim_id']
    field, value, record_id = change['field'], change['value'], change['record_id']
    episode = next((row for row in snapshot['episodes'] if row['episode_id'] == episode_id), None)
    aim = next((row for row in episode['aims'] if row['logical_aim_id'] == aim_id), None) if episode else None
    aim_fields = {'learn_aim_ref', 'funding_model', 'programme_type', 'standard_code',
                  'delivery_postcode', 'assessment_organisation', 'start_date', 'planned_end_date',
                  'original_start_date', 'actual_end_date', 'completion_status', 'outcome',
                  'outcome_grade', 'withdrawal_reason', 'achievement_date', 'english_maths_component'}
    aim_groups = {
        'learning_start': {'learn_aim_ref', 'start_date', 'original_start_date', 'planned_end_date', 'delivery_postcode'},
        'funding_monitoring': {'funding_model', 'programme_type', 'standard_code', 'assessment_organisation', 'english_maths_component'},
        'learning_end': {'actual_end_date', 'completion_status', 'outcome', 'outcome_grade', 'withdrawal_reason', 'achievement_date'},
    }
    # The contextual Admin dialog saves its three visible columns as one
    # reviewed correction, with the same field and date safeguards below.
    aim_groups['all_aim_fields'] = set().union(*aim_groups.values(), {'aim_type'})
    child_fields = {
        'fam_records': {'type', 'code', 'date_from', 'date_to', 'evidence', 'source'},
        'financial_records': {'type', 'code', 'date', 'amount', 'evidence', 'source'},
        'hours_records': {'type', 'code', 'amount', 'evidence', 'source'},
        'provider_monitoring_records': {'occurrence', 'value', 'evidence', 'source'},
    }
    learner_fields = {
        'learner_fam_records': {'type', 'code', 'evidence', 'source'},
        'provider_learner_monitoring_records': {'occurrence', 'value', 'evidence', 'source'},
        'employment_records': {'dateStatusApplies', 'employmentStatusCode', 'employerIdentifier', 'agreementIdentifier', 'evidence'},
        'prior_attainment_records': {'level', 'date_applies', 'evidence', 'source'},
        'health_records': {'code'},
    }
    date_evidence = []
    reference_evidence = []
    removed_aim_id = None
    if kind == 'aim_fields' and aim and field in aim_groups and record_id is None:
        if not isinstance(value, dict) or set(value) != {'fields', 'basis'} or not isinstance(value['fields'], dict) or (
                not value['fields'] or set(value['fields']) - aim_groups[field]):
            fail('change_value', 'Choose applicable aim fields in one section', 400)
        for key, new_value in sorted(value['fields'].items(), key=lambda pair: pair[0] != 'aim_type'):
            if not isinstance(new_value, (str, bool)) and new_value is not None:
                fail('change_value', 'Aim fields need text, boolean or empty values', 400)
            old_value = aim.get(key)
            if key == 'aim_type' and new_value != old_value:
                new_ref = value['fields'].get('learn_aim_ref', aim.get('learn_aim_ref'))
                _change_provisional_aim_type(aim, episode, new_value, new_ref)
            if key == 'learn_aim_ref' and new_value != old_value:
                if aim.get('aim_type') == '1' and not str(aim.get('logical_aim_id') or '').startswith('temp:'):
                    fail('aim_reference', 'The apprenticeship programme aim uses ZPROG001', 422)
                if aim.get('aim_type') == '1' and new_value != 'ZPROG001':
                    fail('aim_reference', 'The apprenticeship programme aim uses ZPROG001', 422)
                if aim.get('previously_reported') or aim.get('reported_at'):
                    if draft.profile.history_state != 'new_confirmed' or value['basis'] != 'administrative_error':
                        fail('aim_reference', 'A reported component reference needs a documented current-year administrative-error correction', 422)
                    reference_evidence.append({'aim_id': aim_id, 'from': old_value, 'to': new_value,
                                               'basis': 'administrative_error', 'reason': reason})
            if key in {'start_date', 'planned_end_date', 'original_start_date'} and old_value and new_value != old_value and draft.base_revision_id:
                if value['basis'] != 'administrative_error':
                    fail('original_date', 'Original learning dates remain fixed except a documented administrative error', 422)
                date_evidence.append({
                    'aim_id': aim_id, 'field': key, 'from': old_value, 'to': new_value,
                    'basis': 'administrative_error', 'reason': reason,
                })
            aim[key] = new_value
    elif kind == 'aim_field' and aim and field in aim_fields and record_id is None:
        if not isinstance(value, (str, bool)) and value is not None:
            fail('change_value', 'Aim field needs a text, boolean or empty value', 400)
        if field == 'learn_aim_ref' and value != aim.get(field) and (
                aim.get('previously_reported') or aim.get('reported_at') or aim.get('aim_type') == '1'):
            fail('aim_reference', 'Programme and previously reported aim references remain fixed', 422)
        if field in {'start_date', 'planned_end_date', 'original_start_date'} and aim.get(field) and value != aim[field] and draft.base_revision_id:
            fail('original_date', 'Use a documented administrative-error correction for an original learning date', 422)
        aim[field] = value
    elif kind == 'aim_remove' and aim and field == 'aims' and record_id is None and value is None:
        if draft.profile.history_state != 'new_confirmed' or aim.get('previously_reported') or aim.get('reported_at'):
            fail('aim_reported', 'A previously reported aim must remain in the year-to-date return. Correct its completion, withdrawal or transfer instead.', 422)
        if any(row.get('parent_id') == aim_id for ep in snapshot['episodes'] for row in ep['aims'] if row is not aim):
            fail('aim_dependents', 'Remove dependent component aims before removing this programme aim', 422)
        if any(aim_id in ep.get('continuing_component_ids', []) for ep in snapshot['episodes']):
            fail('aim_dependents', 'This aim is linked to a continuing transfer component', 422)
        if aim['aim_type'] == '1' and any(ep.get('restart_of_id') == episode_id or ep.get('transfer_of_id') == episode_id
                                        for ep in snapshot['episodes'] if ep is not episode):
            fail('aim_dependents', 'This programme episode has a restart or transfer successor', 422)
        if not str(aim_id).startswith('temp:') and IlrLogicalAim.objects.filter(pk=aim_id).filter(
                models.Q(base_aim__previously_reported=True) | models.Q(base_aim__reported_at__isnull=False)).exists():
            fail('aim_reported', 'A previously reported aim needs a reporting correction, not removal', 422)
        episode['aims'].remove(aim)
        if not episode['aims']:
            snapshot['episodes'].remove(episode)
            if not snapshot['episodes']:
                fail('aim_structure', 'A learner reporting revision needs at least one programme episode', 422)
        elif not any(row.get('aim_type') == '3' for row in episode['aims']) and not episode.get('continuing_component_ids'):
            programme = next((row for row in episode['aims'] if row.get('aim_type') == '1'), None)
            if programme and programme.get('completion_status') not in {'2', '3', '6'}:
                fail('aim_structure', 'A continuing programme needs at least one component aim', 422)
        removed_aim_id = aim_id if not str(aim_id).startswith('temp:') else None
    elif kind == 'episode_add' and field == 'episodes' and not episode_id and not aim_id and not record_id:
        if not isinstance(value, dict) or set(value) != {'mode', 'predecessor_id', 'learning_start_date'}:
            fail('change_value', 'Choose restart or transfer, predecessor and start date', 400)
        if value['mode'] not in {'restart', 'transfer'} or not any(
                row['episode_id'] == value['predecessor_id'] for row in snapshot['episodes']):
            fail('episode_link', 'Choose an existing predecessor episode', 400)
        try:
            date.fromisoformat(value['learning_start_date'])
        except (ValueError, TypeError):
            fail('episode_date', 'Enter a valid episode start date', 400)
        next_number = max(row['episode_number'] for row in snapshot['episodes']) + 1
        snapshot['episodes'].append({
            'episode_id': f'temp:{uuid.uuid4()}', 'episode_number': next_number,
            'restart_of_id': value['predecessor_id'] if value['mode'] == 'restart' else None,
            'transfer_of_id': value['predecessor_id'] if value['mode'] == 'transfer' else None,
            'continuing_component_ids': [],
            'fields': {'learning_start_date': value['learning_start_date']}, 'aims': [],
        })
    elif kind == 'aim_add' and field == 'aims' and episode and not aim_id and not record_id:
        required = {'aim_type', 'learn_aim_ref', 'parent_id', 'start_date',
                    'planned_end_date', 'funding_model', 'programme_type', 'standard_code'}
        optional = {'delivery_postcode', 'assessment_organisation', 'original_start_date',
                    'completion_status', 'actual_end_date', 'outcome', 'outcome_grade',
                    'withdrawal_reason', 'achievement_date'}
        if (not isinstance(value, dict) or not required <= set(value) or set(value) - required - optional
                or value['aim_type'] not in {'1', '3'}):
            fail('aim_fields', 'Provide the applicable programme or component aim facts', 400)
        if (any(not isinstance(value[key], str) for key in required - {'parent_id'})
                or value['parent_id'] is not None and not isinstance(value['parent_id'], str)
                or any(not isinstance(value[key], str) for key in set(value) & optional)):
            fail('aim_fields', 'Aim fields must contain official codes, dates or text values', 400)
        programme = next((row for row in episode['aims'] if row['aim_type'] == '1'), None)
        if (value['aim_type'] == '1' and (programme or value['parent_id'])) or (
                value['aim_type'] == '3' and (not programme or value['parent_id'] != programme['logical_aim_id'])):
            fail('aim_parent', 'Component must use its episode programme aim', 400)
        if (value['aim_type'] == '1' and value['learn_aim_ref'] != 'ZPROG001') or (
                value['aim_type'] == '3' and (not value['learn_aim_ref'] or value['learn_aim_ref'] == 'ZPROG001')):
            fail('aim_reference', 'Choose the applicable programme or LARS component reference', 400)
        if (value['funding_model'] != '36' or value['programme_type'] != '25'
                or value.get('completion_status', '1') not in {'1', '2', '3', '6'}):
            fail('aim_fields', 'Use the supported funded apprenticeship programme and completion codes', 400)
        try:
            for key in ('start_date', 'planned_end_date', 'original_start_date',
                        'actual_end_date', 'achievement_date'):
                if value.get(key):
                    date.fromisoformat(value[key])
        except (ValueError, TypeError):
            fail('aim_date', 'Enter valid learning dates', 400)
        if not value['start_date'] or not value['planned_end_date']:
            fail('aim_date', 'Enter learning start and planned end dates', 400)
        episode['aims'].append({
            **value, 'logical_aim_id': f'temp:{uuid.uuid4()}', 'aim_seq_number': 0,
            'swsup_aim_id': None, 'completion_status': value.get('completion_status', '1'),
            'actual_end_date': value.get('actual_end_date') or None,
            'outcome': value.get('outcome') or None, 'outcome_grade': value.get('outcome_grade') or None,
            'withdrawal_reason': value.get('withdrawal_reason') or None,
            'achievement_date': value.get('achievement_date') or None,
            'fam_records': [], 'financial_records': [], 'hours_records': [],
            'provider_monitoring_records': [], 'english_maths_component': False,
        })
    elif kind == 'episode_continuing' and field == 'continuing_component_ids' and episode and not aim_id and not record_id:
        if not episode.get('transfer_of_id') or not isinstance(value, list) or any(
                not isinstance(item, str) or not any(item == row.get('logical_aim_id') and row.get('aim_type') == '3'
                    for old in snapshot['episodes'] if old['episode_id'] == episode['transfer_of_id']
                    for row in old['aims']) for item in value):
            fail('continuing_components', 'Choose components from the predecessor episode', 400)
        episode['continuing_component_ids'] = list(dict.fromkeys(value))
    elif kind == 'prior_attainment' and field == 'highest_qualification' and record_id is None and not episode_id and not aim_id:
        if not isinstance(value, str):
            fail('change_value', 'Prior attainment needs a text value', 400)
        snapshot['prior_attainment']['highest_qualification'] = value.strip()
    elif kind in {'child_upsert', 'learner_upsert', 'child_remove', 'learner_remove'}:
        groups = child_fields if kind.startswith('child') else learner_fields
        target = aim if kind.startswith('child') else snapshot
        if target is None or field not in groups or not isinstance(target.get(field), list):
            fail('change_target', 'Record section is unavailable', 400)
        if kind.startswith('learner') and (episode_id or aim_id):
            fail('change_target', 'Learner record cannot target an aim', 400)
        rows = target[field]
        old = next((row for row in rows if row.get('id') == record_id), None) if record_id else None
        if kind.endswith('remove'):
            if old is None or value is not None:
                fail('change_target', 'Record to remove was not found', 404)
            rows.remove(old)
        else:
            if not isinstance(value, dict) or set(value) != groups[field] or any(
                    not isinstance(item, (str, int)) and item is not None for item in value.values()):
                fail('change_value', 'Record fields do not match this section', 400)
            if field == 'learner_fam_records' and (value['type'], str(value['code'])) != ('EHC', '1'):
                fail('fam_code', 'This learner FAM needs a separately reviewed applicability decision', 422)
            if field in {'provider_learner_monitoring_records', 'provider_monitoring_records'} and (
                    value['occurrence'] not in ({'A', 'B'} if field == 'provider_learner_monitoring_records' else {'A', 'B', 'C', 'D'})
                    or not str(value['value']).strip()):
                fail('monitoring', 'Provider monitoring occurrence or value is invalid', 422)
            if field == 'prior_attainment_records':
                if str(value['level']) not in {*(str(n) for n in range(1, 11)), '97', '98', '99'}:
                    fail('prior_level', 'Choose an official prior attainment level', 422)
                try:
                    date.fromisoformat(str(value['date_applies']))
                except (ValueError, TypeError):
                    fail('prior_date', 'Enter the evidenced date this level applies', 422)
            if field == 'employment_records':
                try:
                    date.fromisoformat(str(value['dateStatusApplies']))
                except (ValueError, TypeError):
                    fail('employment_date', 'Enter a valid employment status date', 422)
                if not str(value['employmentStatusCode']).strip():
                    fail('employment_status', 'Enter the evidenced employment status code', 422)
            if field in {'learner_fam_records', 'prior_attainment_records', 'employment_records'} and not str(value['evidence']).strip():
                fail('evidence', 'Record source evidence for this correction', 422)
            if record_id and old is None:
                fail('change_target', 'Record to edit was not found', 404)
            if field == 'financial_records' and (aim.get('previously_reported') or aim.get('reported_at')):
                material_change = old is None or any(str(value[key]) != str(old.get(key))
                    for key in ('type', 'code', 'date', 'amount'))
                if material_change and (not str(value['evidence']).strip()
                        or old and value['evidence'] == old.get('evidence')
                        or reason.startswith('Routine ILR record:')):
                    fail('evidence', 'Previously reported financial changes require new supporting evidence and a specific reason', 422)
            row = old or {'id': str(uuid.uuid4())}
            row.update({**value, 'source': 'staff_correction' if old else 'staff_confirmed'}
                       if 'source' in value else value)
            if not old:
                rows.append(row)
    else:
        fail('change_target', 'This correction field or record is not editable', 400)
    return patch_correction(draft_id, snapshot=snapshot,
        expected_revision=expected_revision, actor=actor, reason=reason,
        date_evidence=date_evidence, reference_evidence=reference_evidence,
        removed_aim_id=removed_aim_id)


def source_reconciliation_preview(draft_id):
    draft = IlrCorrectionDraft.objects.select_related('profile').get(pk=draft_id)
    current, digest = _source_projection(draft.profile.learner_id)
    previous = draft.changes['snapshot']
    fields = ('employment_records', 'health_records', 'prior_attainment')
    proposals = [{'field': field, 'current': previous.get(field), 'source': current[field],
                  'changed': previous.get(field) != current[field]} for field in fields]
    proposals.append({'field': 'learner.uln', 'current': previous.get('learner', {}).get('uln'),
                      'source': current['uln'],
                      'changed': previous.get('learner', {}).get('uln') != current['uln']})
    proposals.append({'field': 'learner.fields',
                      'current': {key: previous.get('learner', {}).get(key) for key in current['learner_fields']},
                      'source': current['learner_fields'],
                      'changed': any(previous.get('learner', {}).get(key) != value
                                     for key, value in current['learner_fields'].items())})
    return {'draft_id': str(draft.id), 'draft_revision': draft.draft_revision,
            'source_digest': digest, 'previous_source_digest': draft.source_digest,
            'proposals': proposals,
            'source_manifest': current['source_manifest']}


@transaction.atomic(using='default')
def reconcile_correction_sources(draft_id, *, expected_revision, reviewed_source_digest,
                                 decisions, actor, reason):
    _aliases()
    draft = IlrCorrectionDraft.objects.select_related('profile').get(pk=draft_id)
    _lock(draft.profile.learner_id, draft.profile.provider_id)
    IlrLearnerReportingProfile.objects.select_for_update().get(pk=draft.profile_id)
    draft = IlrCorrectionDraft.objects.select_for_update().get(pk=draft_id)
    if draft.status != 'open' or draft.draft_revision != expected_revision:
        fail('stale_draft', 'Correction changed; reload before reconciling sources')
    if not reason.strip():
        fail('reason_required', 'Record why these source decisions were made', 400)
    current, digest = _source_projection(draft.profile.learner_id)
    if digest != reviewed_source_digest:
        fail('source_changed', 'Source values changed since preview')
    fields = {'employment_records', 'health_records', 'prior_attainment', 'learner.uln', 'learner.fields'}
    if not isinstance(decisions, dict) or set(decisions) != fields or set(decisions.values()) - {'accept_source', 'keep_correction'}:
        fail('source_decisions', 'Choose a decision for every learner source section', 400)
    snapshot = copy.deepcopy(draft.changes['snapshot'])
    for field in fields:
        if decisions[field] == 'accept_source':
            if field == 'learner.uln':
                snapshot['learner']['uln'] = current['uln']
            elif field == 'learner.fields':
                snapshot['learner'].update(current['learner_fields'])
            else:
                snapshot[field] = current[field]
    snapshot['source_manifest'] = current['source_manifest']
    draft.changes = {**draft.changes, 'snapshot': snapshot}
    draft.source_digest = digest
    draft.draft_revision += 1
    draft.updated_by = actor
    draft.reason = reason
    draft.save(update_fields=('changes', 'source_digest', 'draft_revision', 'updated_by', 'reason', 'updated_at'))
    _audit(draft.profile.provider, 'sources_reconciled', actor, reason, profile=draft.profile)
    return draft


@transaction.atomic(using='default')
def seal_correction(draft_id, *, expected_revision, expected_candidate, reviewed_source_digest,
                    request_key, actor, reason):
    _aliases()
    draft = IlrCorrectionDraft.objects.select_related('profile').get(pk=draft_id)
    _lock(draft.profile.learner_id, draft.profile.provider_id)
    profile = IlrLearnerReportingProfile.objects.select_for_update().get(pk=draft.profile_id)
    draft = IlrCorrectionDraft.objects.select_for_update().get(pk=draft_id)
    request_hash = _request_hash('seal_correction', str(profile.id), {
        'draft': str(draft.id), 'revision': expected_revision, 'candidate': str(expected_candidate),
        'source': reviewed_source_digest, 'reason': reason})
    replay = IlrReportingRevision.objects.filter(request_key=request_key).first()
    if replay:
        if replay.profile_id == profile.id and replay.request_sha256 == request_hash:
            return replay
        fail('request_key_conflict', 'Request key belongs to another reporting revision')
    latest = IlrReportingRevision.objects.filter(profile=profile).order_by('-number').first()
    if (latest.id if latest else None) != expected_candidate or draft.base_revision_id != expected_candidate:
        fail('stale_candidate', 'Reporting candidate changed; review the whole learner again')
    if draft.status != 'open' or draft.draft_revision != expected_revision:
        fail('stale_draft', 'Correction changed; reload before sealing')
    source, source_digest = _source_projection(profile.learner_id)
    if source_digest != reviewed_source_digest or source_digest != draft.source_digest:
        fail('source_changed', 'Learner sources changed; reconcile and review them again')
    learner = _learner(profile.learner_id)
    if learner.uuid != profile.learner_uuid or learner.reference_number != profile.initial_reference.value:
        fail('identity_changed', 'Learner identity differs from the reporting reservation')
    _register_base(profile)
    snapshot = copy.deepcopy(draft.changes['snapshot'])
    snapshot['source_manifest'] = source['source_manifest']
    _assign_correction_identities(profile, snapshot, actor, reason)
    if IlrLearnerEpisode.objects.filter(learner_id=profile.learner_id, collection_year=profile.collection_year,
                                        source_placement__administrative_entry=True).exists():
        from .phase5_validation import validate_reporting_snapshot
        from .administration import entry_issues
        blockers = entry_issues([{**ep, 'learning_start_date': ep['fields'].get('learning_start_date')}
                                 for ep in snapshot['episodes']], profile.collection_year)
        if blockers:
            fail('incomplete', blockers[0], 422)
        checks = validate_reporting_snapshot(snapshot, ukprn=profile.provider.ukprn,
            reference=profile.initial_reference.value, source_current=True, config_current=True, releases_current=True)
        if not checks['ready_for_qa']:
            fail('incomplete', next(item['message'] for item in checks['issues'] if item['severity'] != 'warning'), 422)
    previous = json.loads(latest.canonical_snapshot) if latest else None
    if previous:
        old_aims = {row['logical_aim_id']: row for episode in previous['episodes'] for row in episode['aims']}
        date_evidence = draft.changes.get('date_correction_evidence') or []
        reference_evidence = draft.changes.get('reference_correction_evidence') or []
        for episode in snapshot['episodes']:
            for aim in episode['aims']:
                old = old_aims.get(aim['logical_aim_id'])
                if not old:
                    continue
                if (aim.get('learn_aim_ref') != old.get('learn_aim_ref') and
                        (old.get('previously_reported') or old.get('reported_at'))):
                    if (profile.history_state != 'new_confirmed' or not any(
                            row.get('aim_id') == aim['logical_aim_id']
                            and row.get('from') == old.get('learn_aim_ref')
                            and row.get('to') == aim.get('learn_aim_ref')
                            and row.get('basis') == 'administrative_error'
                            and str(row.get('reason') or '').strip() for row in reference_evidence)):
                        fail('aim_reference', 'A reported component reference needs reviewed administrative-error evidence', 422)
                for field in ('start_date', 'planned_end_date', 'original_start_date'):
                    if aim.get(field) == old.get(field):
                        continue
                    if (profile.history_state != 'new_confirmed' or
                            IlrLogicalAim.objects.filter(pk=aim['logical_aim_id'],
                                base_aim__previously_reported=True).exists()):
                        fail('original_date', 'Previously reported original learning dates cannot be changed', 422)
                    if not any(row.get('aim_id') == aim['logical_aim_id'] and row.get('field') == field
                            and row.get('from') == old.get(field) and row.get('to') == aim.get(field)
                            and row.get('basis') == 'administrative_error' and str(row.get('reason') or '').strip()
                            for row in date_evidence):
                        fail('original_date', 'Original learning date change needs administrative-error evidence', 422)
    approved_removed = set(draft.changes.get('approved_removed_aim_ids') or [])
    if previous:
        prior = {row['logical_aim_id']: row for ep in previous['episodes'] for row in ep['aims']}
        if approved_removed - set(prior):
            fail('aim_removal', 'Removal approval does not match the previous reporting revision', 422)
        for aim_id in approved_removed:
            row = prior[aim_id]
            if (profile.history_state != 'new_confirmed' or row.get('previously_reported') or row.get('reported_at')
                    or IlrLogicalAim.objects.filter(pk=aim_id).filter(
                        models.Q(base_aim__previously_reported=True) | models.Q(base_aim__reported_at__isnull=False)).exists()):
                fail('aim_reported', 'Previously reported aims cannot be omitted from a correction', 422)
    try:
        payload, digest = canonical_snapshot(snapshot, previous,
            approved_removed_aim_ids=approved_removed)
    except ReportingRevisionError as exc:
        fail('snapshot', str(exc), 422)
    # A second read detects writes to unmanaged sources during projection.
    if _source_projection(profile.learner_id)[1] != source_digest:
        fail('source_changed', 'Learner sources changed while sealing')
    config = _approved_config(profile.provider, profile.collection_year, timezone.now().date())
    draft.status = 'sealed'
    draft.sealed_at = timezone.now()
    draft.save(update_fields=('status', 'sealed_at', 'updated_at'))
    revision = IlrReportingRevision.objects.create(
        profile=profile, provider_config=config, reference=profile.initial_reference,
        number=(latest.number + 1 if latest else 1), base_revision=latest,
        request_key=request_key, request_sha256=request_hash, origin='internal',
        canonical_snapshot=payload, snapshot_sha256=digest, source_digest=source_digest,
        reason=reason, created_by=actor, **_release_pins(profile.collection_year),
    )
    _audit(profile.provider, 'sealed', actor, reason, profile=profile, revision=revision,
           metadata={'date_correction_evidence': draft.changes.get('date_correction_evidence') or [],
                     'reference_correction_evidence': draft.changes.get('reference_correction_evidence') or [],
                     'removed_aim_ids': sorted(approved_removed)})
    return revision


@transaction.atomic(using='default')
def decide_batch(profile_id, *, episode_id=None, aim_id=None, decision, reason,
                 request_key, actor):
    _aliases()
    scope = IlrLearnerReportingProfile.objects.only('learner_id', 'provider_id').get(pk=profile_id)
    _lock(scope.learner_id, scope.provider_id)
    profile = IlrLearnerReportingProfile.objects.select_for_update().get(pk=profile_id)
    request_hash = _request_hash('batch_decision', str(profile_id), {
        'episode': str(episode_id), 'aim': str(aim_id), 'decision': decision, 'reason': reason})
    existing = IlrBatchDecision.objects.filter(request_key=request_key).first()
    if existing:
        if existing.profile_id == profile.id and existing.request_sha256 == request_hash:
            return existing
        fail('request_key_conflict', 'Request key belongs to another batch decision')
    if decision not in {'include', 'exclude', 'force'} or not reason.strip():
        fail('decision', 'Choose Default, Force Include or Exclude and record a reason', 400)
    if decision == 'force' and (episode_id is not None or aim_id is not None):
        fail('force_scope', 'Force Include applies to the whole learner in this collection year', 400)
    if decision == 'force' and profile.collection_year not in SUPPORTED_YEARS:
        fail('year', 'Force Include requires a supported collection-year schema', 400)
    row = IlrBatchDecision.objects.create(
        profile=profile, episode_id=episode_id, aim_id=aim_id,
        collection_year=profile.collection_year, decision=decision,
        reason=reason, actor=actor, request_key=request_key, request_sha256=request_hash,
    )
    _audit(profile.provider, 'batch_decision', actor, reason, profile=profile)
    return row


def batch_preview(profile_id):
    """Apply intent precedence, keeping official obligation review separate."""
    profile = _profile(profile_id)
    latest = IlrReportingRevision.objects.filter(profile=profile).order_by('-number').first()
    decisions = list(IlrBatchDecision.objects.filter(profile=profile).order_by('recorded_at', 'id'))
    learner_decision = global_batch_decision(profile.learner_id) or _latest_learner_decision(decisions)
    if latest is None:
        return {'candidate_id': None, 'candidate_sha256': None, 'items': [],
                'blocked': profile.history_state == 'reconciliation_pending',
                'collection_year': profile.collection_year,
                'learner_intent': _learner_batch_intent(learner_decision),
                'force_collection_year': (learner_decision.collection_year
                                          if learner_decision and learner_decision.decision == 'force' else None),
                'official_obligations_verified': False}
    snapshot = json.loads(latest.canonical_snapshot)
    aim_ids = [uuid.UUID(aim['logical_aim_id']) for episode in snapshot['episodes'] for aim in episode['aims']]
    aims = {aim.id: aim for aim in IlrLogicalAim.objects.filter(pk__in=aim_ids).select_related('base_aim')}
    return _batch_preview_from_rows(profile, latest, decisions, aims,
                                    snapshot=snapshot, global_decision=learner_decision)


def global_batch_decision(learner_id):
    """The most recent learner-wide preference applies across collection years."""
    return IlrBatchDecision.objects.filter(profile__learner_id=learner_id,
        episode__isnull=True, aim__isnull=True).order_by('-recorded_at', '-id').first()


def _latest_learner_decision(decisions):
    return next((row for row in reversed(decisions)
                 if row.episode_id is None and row.aim_id is None), None)


def _learner_batch_intent(decision):
    return 'default' if decision is None or decision.decision == 'include' else decision.decision


def _batch_preview_from_rows(profile, latest, decisions, aims, *, snapshot=None, global_decision=None):
    """The same intent resolution for one profile, using already loaded rows."""
    snapshot = snapshot if snapshot is not None else json.loads(latest.canonical_snapshot)
    by_scope = {}
    for row in decisions:
        by_scope[(row.episode_id, row.aim_id)] = row
    learner_decision = global_decision or by_scope.get((None, None))
    effective_learner = learner_decision if learner_decision and (
        learner_decision.decision == 'exclude' or
        learner_decision.decision == 'force' and learner_decision.collection_year == profile.collection_year) else None
    items = []
    for episode in snapshot['episodes']:
        episode_id = uuid.UUID(episode['episode_id'])
        for aim in episode['aims']:
            aim_id = uuid.UUID(aim['logical_aim_id'])
            chosen = (learner_decision if learner_decision and learner_decision.decision == 'exclude' else
                      by_scope.get((episode_id, aim_id)) or
                      by_scope.get((episode_id, None)) or effective_learner)
            registry = aims.get(aim_id)
            if registry is None:
                raise IlrLogicalAim.DoesNotExist(f'IlrLogicalAim matching query does not exist: {aim_id}')
            historic = bool(registry.base_aim and registry.base_aim.previously_reported)
            excluded = bool(chosen and chosen.decision == 'exclude')
            items.append({'episode_id': str(episode_id), 'aim_id': str(aim_id),
                          'decision': 'exclude' if excluded else 'include',
                          'intent': ('default' if chosen.decision == 'include' else chosen.decision)
                          if chosen else 'default',
                          'decision_id': str(chosen.id) if chosen else None,
                          'decision_scope': ('aim' if chosen.aim_id else 'episode' if chosen.episode_id
                                             else 'learner') if chosen else None,
                          'blocked': excluded and historic,
                          'reason': ('Previously reported aim needs official obligation review'
                                     if excluded and historic else None)})
    return {'candidate_id': str(latest.id), 'candidate_sha256': latest.snapshot_sha256,
            'items': items, 'blocked': profile.history_state == 'reconciliation_pending'
            or any(row['blocked'] for row in items),
            'collection_year': profile.collection_year,
            'learner_intent': _learner_batch_intent(learner_decision),
            'force_collection_year': (learner_decision.collection_year
                                      if learner_decision and learner_decision.decision == 'force' else None),
            'official_obligations_verified': False}
