"""Learner contract initiation and status for the marked isolated onboarding demo."""
import os
from functools import wraps

from django.db import transaction

from enrolment_api.document_templates.models import TemplateVersion
from enrolment_api.document_templates.registry import PROGRAMMES
from learner_api.models import EnrolmentUser, Organisation

from . import assessment_override, http_api as base, invitation_workflow, phase8, phase8_api, prerequisite, services
from .domain import ContractConflict
from .models import Contract, ContractCorrection, ContractEvent, ContractInvitation, ContractScope
from .template import approved_terms

DB = 'enrolment'


def phase9_only(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not prerequisite.enabled():
            return base.error('Contract onboarding is unavailable.', 503)
        return view(request, *args, **kwargs)
    return wrapped


def _actor(request, learner_id):
    account = getattr(request, 'login_account', None)
    if not account or not account.is_active:
        return None
    if account.role == 'learner' and account.subject_type == 'learner' and account.subject_id == learner_id:
        return account
    return base.admin_account(request)


def _version():
    test_id = os.environ.get('CONTRACT_PHASE9_TEST_TEMPLATE_ID') if base.isolated_database() else None
    query = TemplateVersion.objects.using(DB).filter(
        document_key='contract-of-services', template_id=test_id or 'contract-of-services')
    for row in query.order_by('-published_at'):
        try:
            approved_terms(row)
            return row
        except ContractConflict:
            continue
    return None


def _current_contract(learner_id):
    learner = EnrolmentUser.all_learners.using(DB).get(pk=learner_id)
    if learner.learner_type in {'commercial', 'Commercial'}:
        raise ContractConflict('This learner does not use an apprenticeship contract.')
    version = _version()
    if version is None:
        # Existing journeys retain their pinned template. A new journey cannot
        # begin until complete legal terms have been approved and published.
        scope = ContractScope.objects.using(DB).filter(
            learner_id=learner_id, status='active',
            contract__organisation_id=learner.organisation_id).select_related('contract').order_by('-created_at').first()
        return (scope.contract, scope) if scope else (None, None)
    from .prefill import prepare_prefill
    prepared = prepare_prefill(learner_id)
    programme = prepared['answers'].get('programme', {}).get('programme_ref')
    if not programme:
        raise ContractConflict('A verified programme is required before the contract can start.')
    scopes = ContractScope.objects.using(DB).filter(
        learner_id=learner_id, status='active', programme_ref=programme,
        contract__organisation_id=learner.organisation_id,
        contract__status__in=['draft', 'invited', 'correction_pending', 'ready_to_issue',
            'awaiting_employer_signature', 'awaiting_provider_signature', 'completed'],
    ).select_related('contract').order_by('-created_at')
    scope = scopes.first()
    if scope:
        return scope.contract, scope
    return services.create_prefilled_draft(
        learner_id=learner_id, template_version_id=version.pk,
        provider_signature_required=version.content['signatureRequirements']['provider'])


def _state(contract, invitation, pending):
    if not contract:
        return 'not_sent'
    if pending or contract.status == 'correction_pending':
        return 'correction_pending'
    mapping = {
        'draft': 'not_sent',
        'invited': 'awaiting_employer',
        'ready_to_issue': 'employer_completing',
        'awaiting_employer_signature': 'awaiting_employer_signature',
        'awaiting_provider_signature': 'awaiting_provider_signature',
        'completed': 'completed',
    }
    if invitation and invitation_workflow.invitation_status(invitation) in {'expired', 'revoked'} and contract.status in {'draft', 'invited'}:
        return 'invitation_expired'
    return mapping.get(contract.status, 'employer_completing')


def _status(learner_id, *, share_link=None):
    requirement = prerequisite.requirement_for(learner_id)
    if requirement is None or not requirement.required:
        return {'required': False, 'state': 'not_required', 'complete': True}
    allowed, reason, completed_scope = prerequisite.check(learner_id)
    assessment_access = allowed or prerequisite.assessment_started(learner_id)
    contract, scope = _current_contract(learner_id)
    if contract is None:
        return {'required': True, 'state': 'legal_unavailable', 'complete': False,
                'assessmentAccess': assessment_access, 'assessmentLaunchAllowed': allowed,
                'prerequisiteReason': reason,
                'legalAvailable': False, 'message': 'Approved complete contract terms are not available.'}
    answers = contract.draft_answers or {}
    org = Organisation.objects.using(DB).get(pk=contract.organisation_id)
    invitation = ContractInvitation.objects.using(DB).filter(contract=contract).order_by('-created_at').first()
    pending = ContractCorrection.objects.using(DB).filter(
        contract=contract, status__in=['pending', 'approved', 'stale']).exists()
    delivery = ContractEvent.objects.using(DB).filter(
        contract=contract, event_type='invitation_delivery').order_by('-occurred_at').first()
    # A later amendment draft does not revoke evidence already satisfied by a
    # completed employer-signed scope for this learner and programme.
    complete = bool(allowed and completed_scope)
    fully_executed = contract.status == 'completed'
    employer_pdf_available = False
    final_pdf_available = False
    if contract.current_issue_id and contract.status in {'awaiting_provider_signature', 'completed'}:
        try:
            phase8.employer_signed_artifact(contract)
            employer_pdf_available = True
        except ContractConflict:
            pass
        if fully_executed:
            try:
                phase8.signed_artifact(contract)
                final_pdf_available = True
            except ContractConflict:
                pass
    result = {
        'required': True, 'contractId': str(contract.pk), 'state': _state(contract, invitation, pending),
        'complete': complete, 'onboardingRequirementSatisfied': complete,
        'fullyExecuted': fully_executed and final_pdf_available,
        'prerequisiteSatisfied': allowed, 'prerequisiteReason': reason,
        'assessmentAccess': assessment_access, 'assessmentLaunchAllowed': allowed,
        'organisationName': org.name,
        'representativeName': answers.get('representative', {}).get('name'),
        'representativeEmail': answers.get('representative', {}).get('email'),
        'programmeName': answers.get('programme', {}).get('title') or PROGRAMMES.get(scope.programme_ref),
        'programmeRef': scope.programme_ref,
        'invitationStatus': invitation_workflow.invitation_status(invitation) if invitation else 'none',
        'invitationExpiresAt': invitation.expires_at.isoformat() if invitation else None,
        'deliveryStatus': 'suppressed_in_isolated_development' if invitation and not delivery else
                          ('sent' if delivery and delivery.details.get('sent') else 'retry_available' if delivery else None),
        'correctionPending': pending,
        'providerApprovalPending': contract.status == 'awaiting_provider_signature',
        'employerSignedPdfAvailable': employer_pdf_available,
        'completedPdfAvailable': final_pdf_available,
        'updatedAt': contract.updated_at.isoformat(),
    }
    if share_link:
        result['shareLink'] = share_link
    return result


@base.guarded(admin=True)
@phase9_only
def admin_assessment_override(request, learner_id):
    if problem := base.method(request, 'GET', 'PUT'):
        return problem
    if not assessment_override.schema_ready():
        return base.error('Assessment exception storage is unavailable.', 503)
    requirement = prerequisite.requirement_for(learner_id)
    if requirement is None or not requirement.required:
        return base.response({'applicable': False, 'enabled': False, 'revision': 0, 'history': []})
    if request.method == 'GET':
        return base.response({'applicable': True, **assessment_override.state(learner_id, history=True)})
    data = base.body(request)
    if set(data) != {'enabled', 'reason', 'expectedRevision'}:
        raise ValueError('State, reason and expected revision are required.')
    result = assessment_override.change(
        learner_id, enabled=data['enabled'], reason=data['reason'],
        expected_revision=data['expectedRevision'], actor=base.admin_account(request))
    return base.response({'applicable': True, **result})


@base.guarded()
@phase9_only
def learner_contract(request, kind, learner_id):
    if problem := base.method(request, 'GET'):
        return problem
    if kind != 'apprenticeship' or _actor(request, learner_id) is None:
        return base.error('Not found.', 404)
    return base.response(_status(learner_id))


@base.guarded()
@phase9_only
def learner_invitation(request, kind, learner_id):
    if problem := base.method(request, 'POST'):
        return problem
    actor = _actor(request, learner_id)
    if kind != 'apprenticeship' or actor is None:
        return base.error('Not found.', 404)
    data = base.body(request)
    action = data.get('action')
    if action not in {'send', 'resend', 'copy'}:
        raise ValueError('Unknown invitation action.')
    requirement = prerequisite.requirement_for(learner_id)
    if requirement is None or not requirement.required:
        raise ContractConflict('A contract is not required for this learner.')
    with transaction.atomic(using=DB):
        contract, scope = _current_contract(learner_id)
        if not contract or not scope:
            raise ContractConflict('Approved complete terms are required before invitation.')
        if action == 'send':
            issued = invitation_workflow.create_or_retrieve(
                contract.pk, learner_id=learner_id, actor_account_id=actor.pk)
        elif action == 'resend':
            issued = invitation_workflow.regenerate(
                contract.pk, learner_id=learner_id, actor_account_id=actor.pk)
        else:
            issued = invitation_workflow.create_or_retrieve(
                contract.pk, learner_id=learner_id, actor_account_id=actor.pk)
            if not issued['share_link']:
                raise ContractConflict('The existing link cannot be retrieved. Use Resend Invitation to create a new link.')
        if action != 'copy':
            ContractEvent.objects.using(DB).create(contract=contract, scope=scope,
                event_type='invitation_delivery', actor_account_id=actor.pk,
                details={'invitation_id': issued['invitation_id'], 'sent': False,
                         'reason': 'suppressed_in_isolated_development'})
    return base.response(_status(learner_id, share_link=issued['share_link']))


@base.guarded()
@phase9_only
def learner_completed_pdf(request, kind, learner_id):
    if problem := base.method(request, 'GET'):
        return problem
    if kind != 'apprenticeship' or _actor(request, learner_id) is None:
        return base.error('Not found.', 404)
    scope = ContractScope.objects.using(DB).filter(
        learner_id=learner_id,
        contract__status__in=['awaiting_provider_signature', 'completed']
    ).select_related('contract').order_by('-created_at').first()
    if scope is None:
        return base.error('Completed contract is unavailable.', 409)
    contract = scope.contract
    if contract.status == 'completed':
        raw, digest = phase8.signed_artifact(contract)
        filename = f'contract-{contract.pk}-fully-signed.pdf'
    else:
        raw, digest = phase8.employer_signed_artifact(contract)
        filename = f'contract-{contract.pk}-employer-signed.pdf'
    return phase8_api._pdf_response(raw, filename=filename,
                                     sha256=digest, issue_id=contract.current_issue_id)
