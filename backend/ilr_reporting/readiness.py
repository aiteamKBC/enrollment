"""Read-only explanations of the same validation and QA gates used by exports."""
from django.db.models import Exists, OuterRef
from django.utils import timezone

from learner_api.models import EnrolmentUser
from programme_suitability.phase4b_identity_models import IlrLearnerReference, IlrProviderIdentity
from programme_suitability.phase4b_models import IlrCorrectionDraft, IlrLearnerReportingProfile, IlrReportingRevision

from .administration import provisional_aim_issues
from .learner_repository import reporting_episodes
from .phase4b_service import (_aliases, _approved_config, _learner_reporting_fields,
                              _learner_snapshot, fail, Phase4bError)
from .phase5_qa import qa_state
from .phase5_validation import validate_reporting_snapshot

CHECKS = 'Reporting and validation checks'
IDENTITY = 'Learner reporting identity'
AIMS = 'Learning aims'
GROUPS = {
    'batch_decisions': CHECKS, 'learner': IDENTITY, 'employment_records': IDENTITY, 'health_records': IDENTITY,
    'prior_attainment_records': IDENTITY, 'episodes': AIMS,
    'financial_records': 'Financial records', 'hours_records': 'Hours records',
    'fam_records': 'Funding and monitoring', 'learner_fam_records': 'Funding and monitoring',
    'provider_monitoring_records': 'Funding and monitoring',
    'provider_learner_monitoring_records': 'Funding and monitoring',
}
LABELS = {
    'uln': 'ULN', 'learn_ref_number': 'Learner reference', 'ni_number': 'National Insurance number',
    'lldd_health_prob': 'Disability and health indicator', 'postcode_prior': 'Postcode before enrolment',
    'learn_aim_ref': 'Learning aim reference', 'start_date': 'Learning start date',
    'episodes': 'Learning aims', 'fam_records': 'Funding and monitoring', 'provider': 'Provider UKPRN',
    'ACT': 'Apprenticeship contract type (ACT)', 'SOF': 'Source of funding', 'batch_decisions': 'Batch decision',
    'source_manifest': 'Source evidence', 'corrections': 'Reporting correction',
}


def _issue(field, reason, status='Not passed', section=CHECKS, action=None):
    result = {'section': section, 'field': field, 'reason': reason, 'status': status}
    if action:
        result['action'] = action
    return result


def validation_issues(snapshot, issues):
    """Format blocking findings without running rules or exposing learner values."""
    aims = {str(a.get('logical_aim_id') or a.get('id')): a
            for ep in snapshot['episodes'] for a in ep['aims']}
    for item in issues:
        if item['severity'] not in ('error', 'review_required'):
            continue
        # The continuation validator uses "episodes" even when it stops first
        # at an invalid learner or provider identity.
        if item['code'] == 'whole_learner':
            message = item['message']
            if message == 'Invalid learner reference number':
                # The field-level reference rule already reports this failure.
                if any(row['code'] == 'reference' for row in issues):
                    continue
                yield _issue('Learner reference', message, 'Invalid', IDENTITY)
                continue
            if message in ('Invalid reporting learner identity', 'Invalid reporting provider identity'):
                yield _issue('Reporting identity', message, 'Invalid',
                             IDENTITY if 'learner' in message else CHECKS)
                continue
        aim = aims.get(str(item.get('aim_id')))
        path = item['path'].split('.')
        root = path[0]
        section = GROUPS.get(root, AIMS if aim else CHECKS)
        owner = aim if aim and root in aim else snapshot
        records = owner.get(root)
        value = owner
        for key in path:
            if isinstance(value, dict):
                value = value.get(key)
            elif isinstance(value, list) and key.isdigit() and int(key) < len(value):
                value = value[int(key)]
            else:
                value = None
        field = path[-1] if not path[-1].isdigit() else root
        label = LABELS.get(field, field.replace('_', ' ').capitalize())
        index = int(path[1]) if len(path) > 1 and path[1].isdigit() else None
        if index is None and item.get('record_id') and isinstance(records, list):
            index = next((i for i, row in enumerate(records)
                          if str(row.get('id')) == str(item['record_id'])), None)
        if item['code'] == 'incomplete' and isinstance(value, dict):
            # Describe only the blanks in a record already flagged by the validator.
            blanks = [key for key in ('type', 'code', 'date', 'amount') if key in value and value[key] in (None, '')]
            if blanks:
                label = ', '.join(blanks).capitalize()
        if index is not None:
            label = f'Record {index + 1} · {label}'
        if root == 'fam_records' and field in ('ACT', 'SOF'):
            value = [row for row in records or [] if row.get('type') == field]
        if aim:
            label = f"Aim {aim.get('aim_seq_number')} ({aim.get('learn_aim_ref') or 'no reference'}) · {label}"
        if root == 'episodes' and not any(ep.get('aims') for ep in snapshot['episodes']):
            value = []
        if item['severity'] == 'review_required':
            status = 'Not confirmed'
        elif (item['code'] in {'required', 'incomplete', 'HRSType_01', 'HRSType_08', 'HRSType_09'}
              or item['code'].endswith('_missing')
              or value in (None, '', []) and item['code'] not in {'invalid_code', 'invalid_date'}):
            status = 'Missing'
        else:
            status = 'Invalid'
        yield _issue(label, item['message'], status, section,
                     action='employment_status' if item['code'] == 'agreement_evidence' else None)


def readiness_details(learner_id, year):
    from .phase7_batch import _management_profile_reads
    _aliases()
    if year != '2026-27':
        fail('year', 'Only the pinned 2026/27 collection is available', 400)
    learner = EnrolmentUser.all_learners.using('default').annotate(
        registered=Exists(IlrLearnerReference.objects.filter(learner_id=OuterRef('pk'))),
    ).get(pk=learner_id, learner_type='apprenticeship')
    profiles = list(IlrLearnerReportingProfile.objects.filter(
        learner_id=learner_id, collection_year=year).select_related('provider', 'initial_reference').annotate(
            has_revision=Exists(IlrReportingRevision.objects.filter(profile_id=OuterRef('pk'))),
            has_correction=Exists(IlrCorrectionDraft.objects.filter(profile_id=OuterRef('pk'), status='open')),
        )[:2])
    if len(profiles) > 1:
        fail('provider_ambiguous', 'Learner reporting history has conflicting provider identities')
    profile = profiles[0] if profiles else None
    checks = []
    if profile and profile.has_revision and not profile.has_correction:
        reads = _management_profile_reads(year, {learner_id: profile})[profile.id]
        state = qa_state(profile.pk, reads=reads)
        if state['diagnostic_export_eligible']:
            return {'ready': True, 'issues': []}
        snapshot = reads['snapshot']
        result = reads['current_result']
        checks.extend(_issue('Validation and QA', reason) for reason in state['diagnostic_export_blockers'])
    else:
        draft = (IlrCorrectionDraft.objects.get(profile=profile, status='open')
                 if profile and profile.has_correction else None)
        if profile:
            provider = profile.provider
            reference = profile.initial_reference.value
        else:
            providers = list(IlrProviderIdentity.objects.filter(status='approved')[:2])
            provider = providers[0] if len(providers) == 1 else None
            reference = learner.reference_number
            if not learner.registered:
                checks.append(_issue('Learner reference', 'Reconcile the historical learner identity with the permanent reference register.', 'Not confirmed', IDENTITY))
            checks.append(_issue('Reporting profile', 'No reporting profile exists for this collection year.', 'Missing'))
        if provider:
            try:
                _approved_config(provider, year, timezone.now().date())
            except Phase4bError as exc:
                checks.append(_issue('Provider configuration', str(exc), 'Not confirmed'))
        else:
            checks.append(_issue('Provider identity', 'A single approved reporting provider is required.', 'Not confirmed'))
        if draft:
            snapshot = draft.changes['snapshot']
            checks.append(_issue('Reporting correction', 'Review and seal the open correction before validation.', 'Not confirmed'))
        else:
            episodes = reporting_episodes(learner_id, year)
            if not episodes or any(not ep['learning_start_date'] for ep in episodes):
                checks.append(_issue('Actual learning commencement', 'Confirm actual commencement and prior reporting history.', 'Not confirmed'))
            snapshot = _learner_snapshot(profile, _learner_reporting_fields(learner_id, learner), episodes,
                provider_id=provider.pk if provider else None, year=year,
                learner_uuid=learner.uuid, reference=reference)
        result = validate_reporting_snapshot(snapshot, ukprn=provider.ukprn if provider else None,
            reference=reference, source_current=True, config_current=True, releases_current=True)
        for ep in snapshot['episodes']:
            for aim in ep['aims']:
                for issue in provisional_aim_issues(aim, year):
                    result['issues'].append({**issue, 'aim_id': aim['logical_aim_id']})
        if not draft:
            checks.append(_issue('Reporting revision', 'No whole-learner revision has been sealed.', 'Missing'))
        checks.append(_issue('Validation', 'Run reporting validation on the sealed revision.'))
    findings = list(validation_issues(snapshot, result['issues'])) + checks
    return {'ready': False, 'issues': findings}
