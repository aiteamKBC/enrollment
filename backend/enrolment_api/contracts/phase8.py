"""Isolated, default-off issuance and signed-artifact orchestration."""
import base64
import hashlib
import json
import os
import uuid
from datetime import timedelta

from django.db import connections, transaction
from django.utils import timezone

from enrolment_api.document_templates.models import IssuedTemplate, RenderHistory, TemplateVersion

from .domain import ContractConflict, issuance_missing
from .models import Contract, ContractCorrection, ContractEvent, ContractInvitation, ContractScope, ContractSignature
from .pdf import render_issued, render_signed
from .template import approved_terms, build_issue_snapshot
from . import services

DB = 'enrolment'


def _artifact(issue, kind):
    row = RenderHistory.objects.using(DB).filter(issue=issue, payload__kind=kind).order_by('recorded_at').first()
    if row is None:
        raise ContractConflict('The requested PDF artifact is unavailable.')
    payload = row.payload
    try:
        raw = base64.b64decode(payload['pdf'], validate=True)
    except (KeyError, ValueError) as exc:
        raise ContractConflict('The PDF artifact is corrupted.') from exc
    if not raw.startswith(b'%PDF-') or hashlib.sha256(raw).hexdigest() != payload.get('sha256'):
        raise ContractConflict('The PDF artifact checksum failed.')
    return raw, payload['sha256']


def issue_contract(contract_id, *, expected_revision, invitation_id, actor_account_id, actor_email=None):
    """Validate, freeze, render and bind one issue in a single database transaction."""
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        if contract.current_issue_id:
            raise ContractConflict('An immutable document has already been issued.')
        if contract.status in {'draft', 'invited'}:
            contract = services.mark_ready_to_issue(contract_id, expected_revision=expected_revision,
                                                     invitation_id=invitation_id)
        elif contract.status != 'ready_to_issue' or contract.revision != expected_revision:
            raise ContractConflict('Contract is not ready for issuance at this revision.')
        from .input_rules import validate_patch
        validate_patch(contract.draft_answers)
        scope = ContractScope.objects.using(DB).get(contract=contract, status='active')
        version = TemplateVersion.objects.using(DB).get(pk=contract.template_version_id,
                                                         document_key='contract-of-services')
        approved = approved_terms(version)
        invitation = ContractInvitation.objects.using(DB).get(pk=invitation_id, contract=contract)
        from login.identity import normalize_email
        if actor_email is not None and normalize_email(actor_email) != normalize_email(invitation.recipient_email):
            raise ContractConflict('The issuing representative does not match this invitation.')
        from .invitation_workflow import has_direct_link_access
        verified = bool((invitation.email_verified_at or has_direct_link_access(invitation)) and not invitation.revoked_at and
            not invitation.used_at and invitation.expires_at > timezone.now() and
            normalize_email(invitation.recipient_email) == normalize_email(
                contract.draft_answers.get('representative', {}).get('email')))
        from .form_layout import validate_layout
        missing = issuance_missing(contract.draft_answers, False, verified_email=verified,
                                   form_layout=validate_layout(version.content.get('formLayout')))
        missing += services._missing_section_confirmations(contract)
        if ContractCorrection.objects.using(DB).filter(contract=contract,
                status__in=['pending', 'approved', 'stale']).exists():
            missing.append('pending_corrections')
        if services._manager_change_required(contract) and not services._manager_change_reviewed(contract):
            missing.append('existing_line_manager_change_requires_review')
        if services._source_identity_review_required(contract) and not services._source_identity_reviewed(contract):
            missing.append('source_identity_conflict_requires_review')
        if contract.draft_answers.get('declarations', {}).get('terms_version') != approved['terms_version']:
            missing.append('accepted_terms_version_mismatch')
        if not ContractEvent.objects.using(DB).filter(contract=contract, event_type='terms_accepted',
                actor_email=normalize_email(invitation.recipient_email),
                details__terms_version=approved['terms_version'],
                details__terms_hash=approved['terms_hash']).exists():
            missing.append('verified_terms_acceptance_missing')
        if version.content.get('signatureRequirements', {}).get('provider') is not contract.provider_signature_required:
            missing.append('provider_signature_rule_mismatch')
        if missing:
            raise ContractConflict('Contract is not ready: ' + ', '.join(missing))
        services.ensure_current_provider(contract)
        snapshot = build_issue_snapshot(contract, version)
        issue_id = uuid.uuid4()
        issued_at = timezone.now()
        pdf = render_issued(snapshot, issue_id=issue_id, issued_at=issued_at)
        digest = hashlib.sha256(pdf).hexdigest()
        snapshot['pdfSha256'] = digest
        snapshot['issuedAt'] = issued_at.isoformat()
        # The existing issue trigger forbids even a one-time snapshot update.
        # Insert the pre-rendered hash and exact timestamp in the first write.
        with connections[DB].cursor() as cursor:
            cursor.execute('''INSERT INTO enrolment."Document_Template_Issues"
                (id, document_key, source_id, learner_kind, learner_id, version_id,
                 template_snapshot, field_values, review_snapshot, issued_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s)''',
                [issue_id, 'contract-of-services',
                 f'contract:{contract.pk}:revision:{contract.revision}', 'apprenticeship',
                 scope.learner_id, version.pk, json.dumps(snapshot),
                 json.dumps(contract.draft_answers), json.dumps({'contractId': str(contract.pk)}),
                 issued_at])
        issue = IssuedTemplate.objects.using(DB).get(pk=issue_id)
        RenderHistory.objects.using(DB).create(issue=issue, payload={
            'kind': 'issued_unsigned_pdf', 'pdf': base64.b64encode(pdf).decode('ascii'),
            'sha256': digest, 'termsVersion': snapshot['termsVersion']},
            fingerprint=digest, recorded_by='contract-issuance')
        contract = services.bind_issued_document(contract.pk, issue_id=issue.pk,
                                                  expected_revision=expected_revision)
        ContractEvent.objects.using(DB).create(contract=contract, scope=scope,
            event_type='document_issued', actor_account_id=actor_account_id,
            actor_email=normalize_email(actor_email) if actor_email is not None else None,
            details={'issue_id': str(issue.pk), 'sha256': digest,
                     'issued_at': issue.issued_at.isoformat(), 'terms_version': snapshot['termsVersion']})
        return issue


def issued_artifact(contract):
    if not contract.current_issue_id:
        raise ContractConflict('The contract has not been issued.')
    issue = IssuedTemplate.objects.using(DB).get(pk=contract.current_issue_id,
        document_key='contract-of-services')
    raw, digest = _artifact(issue, 'issued_unsigned_pdf')
    if digest != issue.template_snapshot.get('pdfSha256'):
        raise ContractConflict('The issued PDF has changed.')
    return issue, raw, digest


def signed_artifact(contract):
    if contract.status != 'completed':
        raise ContractConflict('The final signed PDF is not available yet.')
    issue, _raw, _digest = issued_artifact(contract)
    return _artifact(issue, 'completed_signed_pdf')


def employer_signed_artifact(contract):
    """Read the separately persisted employer-signed PDF and its issue binding."""
    issue, _original, unsigned_hash = issued_artifact(contract)
    row = RenderHistory.objects.using(DB).filter(
        issue=issue, payload__kind='employer_signed_pdf').order_by('recorded_at').first()
    if row is None or row.payload.get('unsignedSha256') != unsigned_hash:
        raise ContractConflict('The employer-signed PDF is unavailable or bound to another issue.')
    signature = ContractSignature.objects.using(DB).filter(
        issue_id=issue.pk, signer_party='employer_representative', pdf_sha256=unsigned_hash).first()
    if signature is None or row.payload.get('signatureId') != str(signature.pk):
        raise ContractConflict('Employer signature evidence does not match this PDF.')
    return _artifact(issue, 'employer_signed_pdf')


def persist_employer_signed_pdf(contract_id):
    """Freeze the employer signature certificate before onboarding can proceed."""
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        issue, original, unsigned_hash = issued_artifact(contract)
        signature = ContractSignature.objects.using(DB).filter(
            issue_id=issue.pk, signer_party='employer_representative').first()
        if (contract.status not in {'awaiting_provider_signature', 'completed'} or signature is None
                or signature.pdf_sha256 != unsigned_hash):
            raise ContractConflict('Employer signature is not complete for this issue.')
        existing = RenderHistory.objects.using(DB).filter(
            issue=issue, payload__kind='employer_signed_pdf').first()
        if existing:
            return employer_signed_artifact(contract)[1]
        raw = render_signed(original, issue_id=issue.pk, unsigned_hash=unsigned_hash,
                            signatures=[signature], fully_executed=False,
                            provider=issue.template_snapshot.get('learningProvider'))
        signed_hash = hashlib.sha256(raw).hexdigest()
        RenderHistory.objects.using(DB).create(issue=issue, payload={
            'kind': 'employer_signed_pdf', 'pdf': base64.b64encode(raw).decode('ascii'),
            'sha256': signed_hash, 'unsignedSha256': unsigned_hash,
            'signatureId': str(signature.pk)},
            fingerprint=signed_hash, recorded_by='employer-signature')
        ContractEvent.objects.using(DB).create(contract=contract, event_type='employer_signed_pdf_persisted',
            details={'issue_id': str(issue.pk), 'unsigned_sha256': unsigned_hash,
                     'employer_signed_sha256': signed_hash, 'signature_id': str(signature.pk)})
        return signed_hash


def record_document_open(contract, *, party, actor_account_id=None, invitation_id=None):
    issue, _raw, digest = issued_artifact(contract)
    if party not in {'employer_representative', 'provider'}:
        raise ValueError('Unknown signing party.')
    details = {'issue_id': str(issue.pk), 'sha256': digest, 'party': party}
    if invitation_id:
        details['invitation_id'] = str(invitation_id)
    ContractEvent.objects.using(DB).create(contract=contract, event_type='document_opened',
        actor_account_id=actor_account_id, details=details)
    return issue, digest


def record_document_review(contract_id, *, issue_id, sha256, party,
                           actor_account_id=None, invitation_id=None):
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        issue, _raw, digest = issued_artifact(contract)
        if str(issue.pk) != str(issue_id) or sha256 != digest:
            raise ContractConflict('The PDF issue or hash changed; review the current document again.')
        if party == 'employer_representative' and contract.status != 'awaiting_employer_signature':
            raise ContractConflict('Employer review is unavailable in this state.')
        if party == 'provider' and contract.status != 'awaiting_provider_signature':
            raise ContractConflict('Provider review is unavailable in this state.')
        details = {'issue_id': str(issue.pk), 'sha256': digest, 'party': party}
        if invitation_id:
            details['invitation_id'] = str(invitation_id)
        opened = ContractEvent.objects.using(DB).filter(contract=contract,
            event_type='document_opened', details__contains=details).exists()
        if not opened:
            raise ContractConflict('Open the exact issued PDF before confirming review.')
        ContractEvent.objects.using(DB).create(contract=contract, event_type='document_reviewed',
            actor_account_id=actor_account_id, details=details)
        return issue


def review_exists(contract, *, party, issue_id, sha256, actor_account_id=None, invitation_id=None):
    details = {'issue_id': str(issue_id), 'sha256': sha256, 'party': party}
    if invitation_id:
        details['invitation_id'] = str(invitation_id)
    query = ContractEvent.objects.using(DB).filter(contract=contract, event_type='document_reviewed',
                                                    details__contains=details)
    if actor_account_id:
        query = query.filter(actor_account_id=actor_account_id)
    return query.exists()


def finalize_signed_pdf(contract_id):
    """Create a separate final artifact, then let backend completion validation decide."""
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        issue, original, digest = issued_artifact(contract)
        if contract.status == 'completed':
            return _artifact(issue, 'completed_signed_pdf')[1]
        if contract.status != 'awaiting_provider_signature':
            raise ContractConflict('The contract is not ready to complete.')
        signatures = list(ContractSignature.objects.using(DB).filter(issue_id=issue.pk).order_by('signed_at'))
        parties = {row.signer_party for row in signatures}
        if 'employer_representative' not in parties or (contract.provider_signature_required and 'provider' not in parties):
            raise ContractConflict('Required signatures are missing.')
        if any(row.pdf_sha256 != digest for row in signatures):
            raise ContractConflict('A signature belongs to a different issued PDF.')
        final = render_signed(original, issue_id=issue.pk, unsigned_hash=digest, signatures=signatures,
                              provider=issue.template_snapshot.get('learningProvider'))
        final_hash = hashlib.sha256(final).hexdigest()
        RenderHistory.objects.using(DB).create(issue=issue, payload={
            'kind': 'completed_signed_pdf', 'pdf': base64.b64encode(final).decode('ascii'),
            'sha256': final_hash, 'unsignedSha256': digest},
            fingerprint=final_hash, recorded_by='contract-completion')
        services.complete_contract(contract.pk)
        ContractEvent.objects.using(DB).create(contract=contract, event_type='signed_pdf_completed',
            details={'issue_id': str(issue.pk), 'unsigned_sha256': digest,
                     'signed_sha256': final_hash})
        return final_hash


def activation_pending(contract):
    queued = ContractEvent.objects.using(DB).filter(contract=contract, event_type='manager_activation_queued').exists()
    delivered = ContractEvent.objects.using(DB).filter(contract=contract, event_type='manager_activation_delivery',
                                                       details__sent=True).exists()
    return queued and not delivered


def retry_manager_activation(contract_id, *, sender=None, cooldown=timedelta(minutes=5)):
    """After commit only. Failed delivery remains retryable; isolated mode never mails."""
    from django.conf import settings
    from login.invitations import send_invitation
    from login.models import LoginAccount

    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        event = ContractEvent.objects.using(DB).filter(contract=contract,
            event_type='manager_activation_queued').order_by('-occurred_at').first()
        if not event or not activation_pending(contract):
            return 'not_pending'
        account = LoginAccount.objects.using(DB).get(pk=event.details['account_id'])
        if account.has_password:
            return 'already_active'
        if sender is None and (getattr(settings, 'CONTRACT_PHASE7_ISOLATED', False)
                               or os.environ.get('CONTRACT_PHASE8_ACTIVATION_DELIVERY_ENABLED') != '1'):
            return 'suppressed_in_isolated_development'
        recent = ContractEvent.objects.using(DB).filter(contract=contract,
            event_type='manager_activation_attempt_started',
            occurred_at__gte=timezone.now() - cooldown).exists()
        if recent:
            return 'retry_after_cooldown'
        ContractEvent.objects.using(DB).create(contract=contract,
            event_type='manager_activation_attempt_started',
            details={'account_id': account.pk})
        send = sender or send_invitation
        # Release the contract lock before the existing transport runs. The
        # invitation service records mail failure and permits a later retry.
    try:
        _invitation, sent, detail = send(account, invited_by='contract of services')
    except Exception as exc:  # transport failure must not reverse signed submission
        sent, detail = False, type(exc).__name__
    ContractEvent.objects.using(DB).create(contract_id=contract_id,
        event_type='manager_activation_delivery', details={'account_id': account.pk,
            'sent': bool(sent), 'detail': str(detail or '')[:200]})
    return 'sent' if sent else 'retry_available'
