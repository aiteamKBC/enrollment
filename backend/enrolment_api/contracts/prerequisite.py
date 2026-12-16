"""Central, default-off Contract of Services prerequisite for Initial Assessment."""
import os

from django.db import connections, transaction
from django.db.models import Q
from django.utils import timezone

from enrolment_api.document_templates.models import IssuedTemplate
from enrolment_api.models import BksbInitialAssessment
from learner_api.models import EnrolmentUser
from login.models import LoginAccount

from . import assessment_override, phase8, services
from .domain import ContractConflict, completion_valid, issuance_missing
from .models import (ContractCorrection, ContractRequirement, ContractScope,
                     ContractSignature, ManagerAssignment)
from .prefill import prepare_prefill
from .template import approved_terms, issued_binding_matches

DB = 'enrolment'
POLICY_VERSION = 'contract-new-apprentices-v1'


def enabled():
    """Never enforce unless the database and signing gates are explicitly ready."""
    from .http_api import isolated_database, runtime_database
    if not runtime_database():
        return False
    if isolated_database():
        return (os.environ.get('CONTRACT_PHASE9_ENABLED') == '1'
                and os.environ.get('CONTRACT_PHASE8_SIGNING_ENABLED') == '1')
    return (os.environ.get('CONTRACT_STANDARD_ONBOARDING_ENABLED') == '1'
            and os.environ.get('CONTRACT_STANDARD_SIGNING_ENABLED') == '1')


def rollout_floor():
    """Explicit integer learner-id floor; unset means no new rollout decisions."""
    value = os.environ.get('CONTRACT_PHASE9_ROLLOUT_MIN_LEARNER_ID', '')
    return int(value) if value.isdecimal() and int(value) > 0 else None


def selected_for_rollout(learner_id):
    """Cover new apprentices from the published layout's immutable cutoff."""
    from .http_api import isolated_database
    if isolated_database():
        floor = rollout_floor()
        return floor is not None and learner_id >= floor
    from enrolment_api.wizard_layout import read_current
    with connections[DB].cursor() as cursor:
        current = read_current(cursor, 'apprenticeship')
    if current is None:
        return False
    layout = current[1]
    floor = (layout.get('contractRollout') or {}).get('minLearnerId')
    return (isinstance(floor, int) and int(learner_id) >= floor
            and any(step.get('slug') == 'contract-of-services' and not step.get('hidden')
                    for step in layout.get('steps', [])))


def assessment_started(learner_id, learner=None):
    """Protect journeys already started in BKSB or the legacy assessment record."""
    rows = BksbInitialAssessment.objects.using(DB).filter(
        learner_kind='apprenticeship', learner_id=learner_id)
    if rows.exclude(status='not_started').exclude(status='error').exists():
        return True
    if rows.exclude(provider_session_id__isnull=True).exists():
        return True
    if any(row.attempts for row in rows.only('attempts')):
        return True
    learner = learner or EnrolmentUser.all_learners.using(DB).get(pk=learner_id)
    if learner.english_assessments or learner.maths_assessments or learner.ict_assessments:
        return True
    # LearnerProfile has no Initial Assessments field. The legacy saved answers
    # on Created_users and the BKSB attempt rows above are the actual evidence.
    return False


def assessment_completed(learner_id):
    """Both required BKSB subjects must have completed evidence."""
    completed = set(BksbInitialAssessment.objects.using(DB).filter(
        learner_kind='apprenticeship', learner_id=learner_id,
        subject__in=('english', 'maths'), status='completed').values_list('subject', flat=True))
    return completed == {'english', 'maths'}


def requirement_for(learner_id):
    """Persist a once-only rollout decision; missing covered records fail closed."""
    if not enabled():
        return None
    row = ContractRequirement.objects.using(DB).filter(pk=learner_id).first()
    if row is not None:
        return row
    with transaction.atomic(using=DB):
        with connections[DB].cursor() as cursor:
            cursor.execute('SELECT pg_advisory_xact_lock(%s)', [int(learner_id)])
        row = ContractRequirement.objects.using(DB).filter(pk=learner_id).first()
        if row is not None:
            return row
        if not selected_for_rollout(learner_id):
            return None
        learner = EnrolmentUser.all_learners.using(DB).get(pk=learner_id)
        if learner.learner_type in {'commercial', 'Commercial'}:
            return None
        started = assessment_started(learner_id, learner)
        return ContractRequirement.objects.using(DB).create(
            learner_id=learner_id, required=not started,
            policy_version=POLICY_VERSION, effective_at=timezone.now(),
            reason='initial_assessment_started_before_rollout' if started else 'new_learner_rollout')


def _onboarding_scope(learner, programme_ref):
    scopes = ContractScope.objects.using(DB).filter(
        learner_id=learner.pk, status='active', programme_ref=programme_ref,
        contract__organisation_id=learner.organisation_id,
        contract__status__in=['awaiting_provider_signature', 'completed']
    ).select_related('contract').order_by('-created_at')
    for scope in scopes:
        contract = scope.contract
        if ContractCorrection.objects.using(DB).filter(
                contract=contract, status__in=['pending', 'approved', 'stale']).exists():
            continue
        if issuance_missing(contract.draft_answers, False, verified_email=True, form_layout=services._contract_layout(contract)):
            continue
        if services._missing_section_confirmations(contract):
            continue
        try:
            issue = IssuedTemplate.objects.using(DB).get(
                pk=contract.current_issue_id, document_key='contract-of-services')
            approved = approved_terms(issue.version)
            if not issued_binding_matches(contract, issue, approved):
                continue
            _, _original, digest = phase8.issued_artifact(contract)
            try:
                phase8.employer_signed_artifact(contract)
            except ContractConflict:
                # Contracts fully executed before this evidence stage already
                # retain the immutable final PDF and employer signature.
                if contract.status != 'completed':
                    continue
                phase8.signed_artifact(contract)
        except (ContractConflict, IssuedTemplate.DoesNotExist):
            continue
        signatures = {row.signer_party: row for row in ContractSignature.objects.using(DB).filter(
            issue_id=issue.pk)}
        assignment = ManagerAssignment.objects.using(DB).filter(
            learner_id=learner.pk, organisation_id=learner.organisation_id,
            contract_scope=scope, ended_at__isnull=True,
            membership__verification_status='verified',
            membership__ended_at__isnull=True).select_related('membership').first()
        account_ready = bool(assignment and learner.line_manager_contact_id == assignment.membership.contact_id
            and LoginAccount.objects.using(DB).filter(
                subject_type='employer', subject_id=assignment.membership.contact_id,
                is_active=True).exists())
        if completion_valid(
                issue_id=issue.pk, artifact_hash=digest,
                employer_signature=signatures.get('employer_representative'),
                provider_signature=None, provider_required=False,
                pending_sensitive=False, manager_assigned=account_ready,
                representative_email=contract.draft_answers.get('representative', {}).get('email'),
                terms_version=approved['terms_version']):
            return scope
    return None


def check(learner_id):
    """Return (allowed, reason, scope) from evidence, never a status string alone."""
    if not enabled():
        return True, 'disabled', None
    requirement = requirement_for(learner_id)
    if requirement is None or not requirement.required:
        return True, 'not_required', None
    # Historical pre-rollout learners have required=False. For a covered
    # learner, only the subject's active attempt may continue after revocation;
    # a prior assessment must not unlock all future subjects or new launches.
    if assessment_override.enabled_for(learner_id):
        return True, 'admin_assessment_exception', None
    learner = EnrolmentUser.all_learners.using(DB).get(pk=learner_id)
    if not learner.organisation_id:
        return False, 'organisation_missing', None
    try:
        current = prepare_prefill(learner_id)['answers'].get('programme', {}).get('programme_ref')
    except (ContractConflict, ValueError):
        current = None
    if not current:
        return False, 'programme_unverified', None
    scope = _onboarding_scope(learner, current)
    if scope and requirement.satisfied_by_scope_id != scope.pk:
        ContractRequirement.objects.using(DB).filter(pk=learner_id).update(satisfied_by_scope=scope)
    return (True, 'onboarding_contract_satisfied', scope) if scope else (False, 'contract_incomplete', None)


def active_attempt(learner_id, subject):
    """An already opened session can continue; completed work is read-only."""
    return BksbInitialAssessment.objects.using(DB).filter(
        learner_kind='apprenticeship', learner_id=learner_id,
        subject=subject).filter(
            Q(status='in_progress') |
            Q(status='error', provider_session_id__isnull=False, result__isnull=True)).exists()


def bksb_denial(kind, learner_id, *, operation='status', subject=None):
    """Shared guard for status, direct launch and auto-login entry points."""
    if kind != 'apprenticeship':
        return None
    from django.http import JsonResponse
    if not enabled():
        # An explicitly active rollout cannot turn a schema failure into an
        # assessment bypass. Default-off installations retain legacy access.
        standard_rollout = (os.environ.get('CONTRACT_STANDARD_RUNTIME_ENABLED') == '1'
                            and os.environ.get('CONTRACT_STANDARD_SCHEMA_APPROVED') == '1'
                            and os.environ.get('CONTRACT_STANDARD_ONBOARDING_ENABLED') == '1'
                            and os.environ.get('CONTRACT_STANDARD_SIGNING_ENABLED') == '1')
        isolated_rollout = (os.environ.get('CONTRACT_PHASE7_API_ENABLED') == '1'
                            and os.environ.get('CONTRACT_PHASE9_ENABLED') == '1'
                            and os.environ.get('CONTRACT_PHASE8_SIGNING_ENABLED') == '1')
        if standard_rollout or isolated_rollout:
            return JsonResponse({'error': 'Contract prerequisite is temporarily unavailable.'}, status=503)
        return None
    try:
        allowed, _reason, _scope = check(learner_id)
    except Exception:
        # A missing requirement table/record or unavailable evidence is never
        # permission to open an external assessment during an active rollout.
        return JsonResponse({'error': 'Contract prerequisite is temporarily unavailable.'}, status=503)
    if allowed:
        return None
    if operation == 'status' and assessment_started(learner_id):
        # Read access to active and completed evidence remains available.
        return None
    if operation in {'launch', 'account'} and subject and active_attempt(learner_id, subject):
        return None
    return JsonResponse({'error': 'Complete the Contract of Services before Initial Assessment.'}, status=409)
