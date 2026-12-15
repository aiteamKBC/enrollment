"""Learner contract initiation and status for the marked isolated onboarding demo."""
import os
from functools import wraps

from django.db import transaction
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from enrolment_api.document_templates.models import TemplateVersion
from enrolment_api.document_templates.registry import PROGRAMMES
from learner_api.models import EnrolmentUser, Organisation

from . import assessment_override, http_api as base, invitation_workflow, phase8, phase8_api, prerequisite, services
from .domain import ContractConflict
from .models import Contract, ContractCorrection, ContractEvent, ContractInvitation, ContractScope, ContractSignature
from .status_presentation import dimensions, readiness
from .template import approved_terms
from .prefill import prepare_prefill
from .request_reads import once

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


@once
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
        if not scope:
            return None, None
        return services.refresh_unissued_draft(scope.contract_id, prepare_prefill(learner_id)), scope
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
        return services.refresh_unissued_draft(scope.contract_id, prepared), scope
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


def _missing_information(answers, *, schedule_ready=None):
    """Report data needed to address and scope an invitation.

    Employee count and recorded levy status are employer-completable answers,
    still required by issuance_missing before a PDF can be issued for signing.
    """
    organisation = answers.get('organisation') or {}
    representative = answers.get('representative') or {}
    learner = answers.get('learner') or {}
    programme = answers.get('programme') or {}
    missing = []
    email = representative.get('email')
    try:
        if email:
            validate_email(email)
    except ValidationError:
        email = None
    if any(organisation.get(key) is None or organisation.get(key) == '' for key in
           ('name', 'address_1', 'city', 'postcode')):
        missing.append('organisation_incomplete')
    if not representative.get('name') or not email:
        missing.append('representative_missing')
    learner_email = learner.get('email')
    try:
        if learner_email:
            validate_email(learner_email)
    except ValidationError:
        learner_email = None
    if any(not learner.get(key) for key in ('name', 'phone')) or not learner_email:
        missing.append('learner_incomplete')
    if not programme.get('programme_ref'):
        missing.append('programme_missing')
    elif any(not programme.get(key) for key in
             ('title', 'level', 'planned_start_date', 'planned_end_date', 'duration_months', 'total_cost')) or not (
                 schedule_ready if schedule_ready is not None else
                 isinstance(programme.get('schedule'), dict) and programme['schedule'].get('modules')):
        missing.append('cohort_incomplete')
    return missing


MISSING_MESSAGES = {
    'organisation_missing': 'Assign an organisation in Learner Profile before preparing the contract.',
    'programme_missing': 'Confirm the learner programme in Programme Suitability or Learner Profile.',
    'cohort_incomplete': 'Complete and verify the assigned programme cohort and dates.',
    'legal_unavailable': 'Approved complete contract terms are not available. Ask an administrator to publish the approved legal template.',
    'learner_incomplete': 'Complete the learner name, email and phone in Learner Profile.',
}


def _missing_messages(missing, answers):
    messages = []
    organisation = answers.get('organisation') or {}
    representative = answers.get('representative') or {}
    for key in missing:
        if key == 'organisation_incomplete':
            labels = {'name': 'name', 'address_1': 'address line 1', 'city': 'city',
                      'postcode': 'postcode'}
            fields = [label for field, label in labels.items() if not organisation.get(field)]
            messages.append(f"Complete the organisation's {', '.join(fields)} in Organisations.")
        elif key == 'representative_missing':
            fields = [label for field, label in (('name', 'name'), ('email', 'work email'))
                      if not representative.get(field)]
            detail = ('a name and work email' if len(fields) == 2 else
                      f'a {fields[0]}' if fields else 'a valid work email')
            messages.append(f'Add a primary Employer Representative with {detail} in Organisations.')
        else:
            messages.append(MISSING_MESSAGES[key])
    return messages


def _present_status(result, *, answers=None, organisation_assigned=True, contract=None,
                    invitation=None, delivery=None, delivery_attempt=None, corrections_pending=False,
                    opened=False, employer_signed=False, provider_signed=False,
                    assessment_completed=False):
    missing = result.get('missingInformation') or []
    issued = bool(contract and contract.current_issue_id)
    result['readiness'] = readiness(
        answers or {}, missing, organisation_assigned=organisation_assigned,
        legal_available=result.get('legalAvailable', False),
        corrections_pending=corrections_pending, issued=issued)
    result.update(dimensions(
        required=result['required'], missing=missing, contract=contract,
        invitation=invitation, delivery=delivery, delivery_attempt=delivery_attempt, opened=opened,
        corrections_pending=corrections_pending,
        assessment_allowed=result.get('assessmentLaunchAllowed', False),
        assessment_reason=result.get('prerequisiteReason'),
        assessment_completed=assessment_completed,
        employer_signed=employer_signed, provider_signed=provider_signed))
    return result


def _status(learner_id, *, share_link=None):
    requirement = prerequisite.requirement_for(learner_id)
    if requirement is None or not requirement.required:
        return _present_status({'required': False, 'state': 'not_required', 'complete': True,
                                'legalAvailable': True, 'assessmentLaunchAllowed': True})
    allowed, reason, completed_scope = prerequisite.check(learner_id)
    assessment_access = allowed or prerequisite.assessment_started(learner_id)
    assessment_completed = prerequisite.assessment_completed(learner_id) if assessment_access else False
    learner = EnrolmentUser.all_learners.using(DB).get(pk=learner_id)
    common = {'required': True, 'complete': bool(allowed and completed_scope),
              'assessmentAccess': assessment_access, 'assessmentLaunchAllowed': allowed,
              'prerequisiteReason': reason, 'canInvite': False, 'canCopyInvitation': False}
    if not learner.organisation_id:
        return _present_status({**common, 'state': 'organisation_missing',
                'missingInformation': ['organisation_missing'],
                'message': MISSING_MESSAGES['organisation_missing']},
                answers={'learner': {'name': getattr(learner, 'username', None),
                                     'email': getattr(learner, 'email', None),
                                     'phone': getattr(learner, 'phone_number', None)}},
                organisation_assigned=False, assessment_completed=assessment_completed)
    prepared = prepare_prefill(learner_id)
    prefill_answers = prepared['answers']
    missing = _missing_information(prefill_answers)
    legal_available = _version() is not None
    if not legal_available:
        missing.append('legal_unavailable')
    if 'programme_missing' in missing:
        state = 'programme_missing'
    elif not legal_available:
        state = 'legal_unavailable'
    elif 'representative_missing' in missing:
        state = 'representative_missing'
    elif 'cohort_incomplete' in missing:
        state = 'cohort_incomplete'
    elif 'organisation_incomplete' in missing:
        state = 'organisation_incomplete'
    elif 'learner_incomplete' in missing:
        state = 'learner_incomplete'
    else:
        state = 'not_sent'
    messages = _missing_messages(missing, prefill_answers)
    programme_ref = prefill_answers.get('programme', {}).get('programme_ref')
    if missing:
        # Keep an existing journey visible while master data is incomplete.
        # Do not create or rewrite a draft until its current sources are ready.
        scope = (ContractScope.objects.using(DB).filter(
            learner_id=learner_id, status='active', programme_ref=programme_ref,
            contract__organisation_id=learner.organisation_id,
            contract__status__in=['draft', 'invited', 'correction_pending', 'ready_to_issue',
                'awaiting_employer_signature', 'awaiting_provider_signature', 'completed'])
            .select_related('contract').order_by('-created_at').first()) if programme_ref else None
        contract = scope.contract if scope else None
    else:
        contract, scope = _current_contract(learner_id)
    if contract is None:
        return _present_status({**common, 'state': state, 'legalAvailable': legal_available,
                'organisationName': prefill_answers.get('organisation', {}).get('name'),
                'representativeName': prefill_answers.get('representative', {}).get('name'),
                'representativeEmail': prefill_answers.get('representative', {}).get('email'),
                'programmeName': prefill_answers.get('programme', {}).get('title'),
                'programmeRef': prefill_answers.get('programme', {}).get('programme_ref'),
                'missingInformation': missing,
                'message': ' '.join(messages)}, answers=prefill_answers,
                assessment_completed=assessment_completed)
    answers = contract.draft_answers or {}
    org = Organisation.objects.using(DB).get(pk=contract.organisation_id)
    invitation = ContractInvitation.objects.using(DB).filter(contract=contract).order_by('-created_at').first()
    pending = ContractCorrection.objects.using(DB).filter(
        contract=contract, status__in=['pending', 'approved', 'stale']).exists()
    delivery = ContractEvent.objects.using(DB).filter(
        contract=contract, event_type='invitation_delivery',
        details__invitation_id=str(invitation.pk) if invitation else '').order_by('-occurred_at').first()
    delivery_attempt = ContractEvent.objects.using(DB).filter(
        contract=contract, event_type='invitation_delivery_attempted',
        details__invitation_id=str(invitation.pk) if invitation else '').order_by('-occurred_at').first()
    opened = bool(invitation and ContractEvent.objects.using(DB).filter(
        contract=contract, event_type__in=['otp_requested', 'document_opened'],
        details__invitation_id=str(invitation.pk)).exists())
    signatures = set(ContractSignature.objects.using(DB).filter(
        contract=contract, issue_id=contract.current_issue_id).values_list('signer_party', flat=True)) if contract.current_issue_id else set()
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
        'required': True, 'contractId': str(contract.pk),
        'state': state if missing and contract.current_issue_id is None else _state(contract, invitation, pending),
        'canInvite': not missing and contract.current_issue_id is None and not pending
                     and contract.status in {'draft', 'invited'},
        'missingInformation': missing, 'message': ' '.join(messages),
        'legalAvailable': legal_available,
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
        'invitationId': str(invitation.pk) if invitation else None,
        'invitationExpiresAt': invitation.expires_at.isoformat() if invitation else None,
        'deliveryStatus': invitation_workflow.delivery_state(delivery, delivery_attempt) if invitation else None,
        'correctionPending': pending,
        'providerApprovalPending': contract.status == 'awaiting_provider_signature',
        'employerSignedPdfAvailable': employer_pdf_available,
        'completedPdfAvailable': final_pdf_available,
        'updatedAt': contract.updated_at.isoformat(),
    }
    if share_link:
        result['shareLink'] = share_link
    # Copy is independent of transport; only an authorised POST returns a link.
    # A signed capability is bound to the existing invitation generation, not
    # recovered from its stored random-token hash.
    result['canCopyInvitation'] = bool(result['canInvite'] and (not invitation or
        invitation_workflow.invitation_status(invitation) not in {'verified', 'used'}))
    return _present_status(result, answers=answers if contract.current_issue_id else prefill_answers,
                           contract=contract, invitation=invitation, delivery=delivery,
                           delivery_attempt=delivery_attempt,
                           corrections_pending=pending, opened=opened,
                           employer_signed='employer_representative' in signatures,
                           provider_signed='provider' in signatures,
                           assessment_completed=assessment_completed)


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
    result = None
    if request.login_account.role == 'learner' and base.standard_database():
        from .overview import status as overview_status
        result = overview_status(learner_id)
    return base.response(_visible_status(request, result if result is not None else _status(learner_id)))


def _visible_status(request, status):
    # Staff retain the detailed readiness report; learner responses contain no
    # master-data diagnostics, legal configuration messages or admin actions.
    if request.login_account.role == 'learner':
        return {key: value for key, value in status.items()
                if key not in {'readiness', 'missingInformation', 'message', 'legalAvailable'}}
    return status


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
    from . import delivery_jobs, overview
    if base.standard_database() and (delivery_jobs.enabled() or action == 'copy'):
        data = overview.snapshot(learner_id)
        current = overview.render(data, allow_changed=action != 'copy')
        if current is not None:
            if not current.get('canInvite'):
                raise ContractConflict('The contract is not ready for an invitation.')
            if action != 'copy':
                job = delivery_jobs.enqueue({**data, 'deliveryStatus': current['deliveryStatus'],
                    'invitationStatus': current['invitationStatus']},
                    learner_id=learner_id, actor_account_id=actor.pk, resend=action == 'resend')
                if job:
                    current['deliveryJob'] = job
                    current['deliveryStatus'] = current['invitationDelivery']['delivery'] = 'queued'
                return base.response(_visible_status(request, current), 202 if job else 200)
            # Copy uses fresh source identity plus full legal checks, independently
            # of provider latency and without regenerating an active invitation.
            if _version() is None:
                raise ContractConflict('Approved complete terms are required before invitation.')
            issued = invitation_workflow.create_or_retrieve(data['contract_id'],
                learner_id=learner_id, actor_account_id=actor.pk)
            current = overview.status(learner_id)
            if current is None:
                current = _status(learner_id)
            current['shareLink'] = issued['share_link']
            return base.response(_visible_status(request, current))
    requirement = prerequisite.requirement_for(learner_id)
    if requirement is None or not requirement.required:
        raise ContractConflict('A contract is not required for this learner.')
    with transaction.atomic(using=DB):
        missing = _missing_information(prepare_prefill(learner_id)['answers'])
        if missing:
            raise ContractConflict('Complete the organisation, representative and programme information before inviting the employer.')
        if _version() is None:
            raise ContractConflict('Approved complete terms are required before invitation.')
        contract, scope = _current_contract(learner_id)
        if not contract or not scope:
            raise ContractConflict('Approved complete terms are required before invitation.')
        if (contract.current_issue_id is not None or contract.status not in {'draft', 'invited'} or
                ContractCorrection.objects.using(DB).filter(contract=contract, status__in=['pending', 'approved', 'stale']).exists()):
            raise ContractConflict('The contract is not ready for an invitation.')
        if action == 'copy':
            issued = invitation_workflow.create_or_retrieve(
                contract.pk, learner_id=learner_id, actor_account_id=actor.pk)
            if not issued['share_link']:
                raise ContractConflict('The invitation link is unavailable. Refresh status before trying again.')
    if action != 'copy':
        if delivery_jobs.enabled():
            data = {'contract_id': contract.pk, 'revision': contract.revision,
                    'updated_at': contract.updated_at, 'deliveryStatus': 'created'}
            job = delivery_jobs.enqueue(data, learner_id=learner_id, actor_account_id=actor.pk,
                resend=action == 'resend')
            result = _status(learner_id)
            if job:
                result['deliveryJob'] = job
                result['deliveryStatus'] = result['invitationDelivery']['delivery'] = 'queued'
            return base.response(_visible_status(request, result), 202 if job else 200)
        # Reuse the authorised, rate-limited and duplicate-safe delivery service.
        # It releases its transaction before contacting the email provider.
        issued = invitation_workflow.send(contract.pk, learner_id=learner_id,
            actor_account_id=actor.pk, resend=action == 'resend')
    return base.response(_visible_status(request, _status(learner_id, share_link=issued.get('share_link'))))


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
