"""Default-off signing HTTP endpoints for the marked isolated PostgreSQL sandbox."""
import hashlib
import json
import os

from django.db import transaction
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_protect
from functools import wraps

from learner_api.constants import ACCESS_ENROLMENT, ACCESS_SUPER_ADMIN
from enrolment_api.auth import _accesses_of
from enrolment_api.document_templates.models import IssuedTemplate, RenderHistory, TemplateVersion
from . import http_api as base, invitation_workflow as invitations, phase8, services
from .domain import ContractConflict
from .models import Contract, ContractEvent, ContractSignature

DB = 'enrolment'


def enabled():
    return base.runtime_database() and (
        os.environ.get('CONTRACT_PHASE8_SIGNING_ENABLED') == '1' if base.isolated_database()
        else os.environ.get('CONTRACT_STANDARD_SIGNING_ENABLED') == '1')


def phase8_only(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not enabled():
            return base.error('Contract signing is unavailable.', 503)
        return view(request, *args, **kwargs)
    return wrapped


def provider_account(request):
    account = getattr(request, 'login_account', None)
    if (not account or not account.is_active or account.subject_type != 'staff'
            or account.role not in {'admin', 'staff'}):
        return None
    return account if _accesses_of(account) & {ACCESS_ENROLMENT, ACCESS_SUPER_ADMIN} else None


def _sign_body(request):
    if len(request.body) > 500000:
        raise ValueError('Signature request is too large.')
    try:
        data = json.loads(request.body)
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError('Provide valid JSON.') from exc
    if not isinstance(data, dict):
        raise ValueError('Provide a JSON object.')
    return data


def _pdf_response(raw, *, filename, sha256, issue_id=None, terms_version=None,
                  binary_transport=False):
    # Browser fetches need the bytes rather than the built-in PDF viewer. The
    # caller constructs an application/pdf Blob after checking the PDF header.
    response = HttpResponse(raw, content_type='application/octet-stream' if binary_transport else 'application/pdf')
    if not binary_transport:
        response['Content-Disposition'] = f'inline; filename="{filename}"'
    response['Cache-Control'] = 'private, no-store'
    response['Referrer-Policy'] = 'no-referrer'
    response['X-Content-Type-Options'] = 'nosniff'
    response['X-Contract-PDF-SHA256'] = sha256
    if issue_id:
        response['X-Contract-Issue-ID'] = str(issue_id)
    if terms_version:
        response['X-Contract-Terms-Version'] = terms_version
    response['X-Frame-Options'] = 'SAMEORIGIN'
    return response


@base.guarded(admin=True)
@phase8_only
def admin_issue(request, contract_id):
    if problem := base.method(request, 'POST'):
        return problem
    data = base.body(request)
    contract = base._contract(contract_id)
    issue = phase8.issue_contract(contract.pk, expected_revision=data.get('revision'),
        invitation_id=data.get('invitationId'), actor_account_id=base.admin_account(request).pk)
    return base.response({'issueId': str(issue.pk), 'sha256': issue.template_snapshot['pdfSha256'],
        'issuedAt': issue.issued_at.isoformat(), 'status': 'awaiting_employer_signature'}, 201)


@base.guarded(renew_session=True)
@phase8_only
def external_issue(request):
    """Prepare one immutable PDF for the verified representative, without signing."""
    if problem := base.method(request, 'POST'):
        return problem
    data = base.body(request)
    if set(data) != {'revision'} or type(data['revision']) is not int or data['revision'] < 1:
        raise ValueError('Provide the current contract revision.')
    try:
        with transaction.atomic(using=DB):
            contract, invitation = invitations._verified_context(base._external_token(request), lock=True)
            if contract.current_issue_id:
                # A lost response/repeated request must return the same verified
                # artifact; never create another issue or record a PDF review.
                if contract.status != 'awaiting_employer_signature':
                    raise ContractConflict('This agreement is not awaiting employer signature.')
                phase8.issued_artifact(contract)
                return base.response(base._draft(contract))
            phase8.issue_contract(contract.pk, expected_revision=data['revision'],
                invitation_id=invitation.pk, actor_account_id=None, actor_email=invitation.recipient_email)
            contract.refresh_from_db(using=DB)
            return base.response(base._draft(contract),201)
    except ContractConflict as exc:
        prefix='Contract is not ready: '
        if str(exc).startswith(prefix):
            return base.response({'error':'Complete the outstanding requirements before the agreement can be issued.',
                'blockers':list(dict.fromkeys(str(exc)[len(prefix):].split(', ')))},409)
        raise


@base.guarded(renew_session=True)
@phase8_only
def external_pdf(request):
    if problem := base.method(request, 'GET'):
        return problem
    contract, invitation = invitations._verified_context(base._external_token(request))
    if contract.status != 'awaiting_employer_signature':
        raise ContractConflict('The contract is not awaiting employer signature.')
    issue, raw, digest = phase8.issued_artifact(contract)
    phase8.record_document_open(contract, party='employer_representative', invitation_id=invitation.pk)
    return _pdf_response(raw, filename=f'contract-{issue.pk}.pdf', sha256=digest,
                         issue_id=issue.pk, terms_version=issue.template_snapshot['termsVersion'],
                         binary_transport=request.headers.get('Accept') == 'application/octet-stream')


@base.guarded(renew_session=True)
@phase8_only
def external_signed_pdf(request):
    if problem := base.method(request, 'GET'):
        return problem
    contract, _invitation = invitations._verified_context(base._external_token(request), read_signed=True)
    raw, digest = (phase8.signed_artifact(contract) if contract.status == 'completed'
                   else phase8.employer_signed_artifact(contract))
    issue = IssuedTemplate.objects.using(DB).get(pk=contract.current_issue_id)
    return _pdf_response(raw, filename=f'contract-{issue.pk}-signed.pdf', sha256=digest,
        issue_id=issue.pk, terms_version=issue.template_snapshot['termsVersion'],
        binary_transport=request.headers.get('Accept') == 'application/octet-stream')


@base.guarded(renew_session=True)
@phase8_only
def external_review(request):
    if problem := base.method(request, 'POST'):
        return problem
    data = base.body(request)
    contract, invitation = invitations._verified_context(base._external_token(request))
    issue = phase8.record_document_review(contract.pk, issue_id=data.get('issueId'),
        sha256=data.get('sha256'), party='employer_representative', invitation_id=invitation.pk)
    return base.response({'reviewed': True, 'issueId': str(issue.pk)})


@base.guarded(renew_session=True)
@phase8_only
def external_sign(request):
    if problem := base.method(request, 'POST'):
        return problem
    data = _sign_body(request)
    contract, invitation = invitations._verified_context(base._external_token(request))
    with transaction.atomic(using=DB):
        signature = services.submit_employer_signature(contract.pk, issue_id=data.get('issueId'),
            artifact_sha256=data.get('sha256'), signer_email=invitation.recipient_email,
            invitation_id=invitation.pk, signature_data=data.get('signature'),
            consent_version=data.get('termsVersion'), signer_name=data.get('signerName') or '',
            accepted_terms=data.get('acceptedTerms') is True,
            authority_declared=data.get('authorityDeclared') is True,
            ip_address=request.META.get('REMOTE_ADDR'), user_agent=request.META.get('HTTP_USER_AGENT'),
            signature_method=data.get('signatureMethod', 'drawn'))
        employer_pdf_hash = phase8.employer_signed_artifact(contract)[1]
        result = {'signed': True, 'signatureId': str(signature.pk), 'issueId': str(signature.issue_id),
                  'employerSignedPdfSha256': employer_pdf_hash}
        if not contract.provider_signature_required:
            result['finalSha256'] = phase8.finalize_signed_pdf(contract.pk)
            result['status'] = 'completed'
        else:
            result['status'] = 'awaiting_provider_signature'
    contract.refresh_from_db(using=DB)
    result['draft'] = base._draft(contract)
    return base.response(result, 201)


@base.guarded()
@phase8_only
def provider_pdf(request, contract_id):
    if problem := base.method(request, 'GET'):
        return problem
    actor = provider_account(request)
    if actor is None:
        return base.error('Not found.', 404)
    contract = base._contract(contract_id)
    if contract.status != 'awaiting_provider_signature':
        raise ContractConflict('Contract is not awaiting provider signature.')
    issue, raw, digest = phase8.issued_artifact(contract)
    phase8.record_document_open(contract, party='provider', actor_account_id=actor.pk)
    return _pdf_response(raw, filename=f'contract-{issue.pk}.pdf', sha256=digest,
                         issue_id=issue.pk, terms_version=issue.template_snapshot['termsVersion'],
                         binary_transport=request.headers.get('Accept') == 'application/octet-stream')


@base.guarded()
@phase8_only
def provider_review(request, contract_id):
    if problem := base.method(request, 'POST'):
        return problem
    actor = provider_account(request)
    if actor is None:
        return base.error('Not found.', 404)
    data = base.body(request)
    contract = base._contract(contract_id)
    issue = phase8.record_document_review(contract.pk, issue_id=data.get('issueId'),
        sha256=data.get('sha256'), party='provider', actor_account_id=actor.pk)
    return base.response({'reviewed': True, 'issueId': str(issue.pk)})


@base.guarded()
@phase8_only
def provider_sign(request, contract_id):
    if problem := base.method(request, 'POST'):
        return problem
    actor = provider_account(request)
    if actor is None:
        return base.error('Not found.', 404)
    data = _sign_body(request)
    contract = base._contract(contract_id)
    if (data.get('reviewedHash') != data.get('sha256') or data.get('acceptedTerms') is not True
            or data.get('authorityDeclared') is not True):
        raise ContractConflict('Review and acceptance of the exact issued PDF are required.')
    with transaction.atomic(using=DB):
        signature = services.record_provider_signature(contract.pk, account_id=actor.pk,
            issue_id=data.get('issueId'), signer_name=actor.display_name,
            signature_data=data.get('signature'), consent_version=data.get('termsVersion'),
            authority_declared=True)
        digest = phase8.finalize_signed_pdf(contract.pk)
    return base.response({'signed': True, 'signatureId': str(signature.pk),
        'status': 'completed', 'finalSha256': digest}, 201)


@base.guarded(admin=True)
@phase8_only
def admin_pdf(request, contract_id):
    if problem := base.method(request, 'GET'):
        return problem
    contract = base._contract(contract_id)
    binary_transport = request.headers.get('Accept') == 'application/octet-stream'
    issue_id = request.GET.get('issueId')
    kind = request.GET.get('kind', 'issued')
    if kind not in {'issued', 'employer', 'signed', 'draft'}:
        raise ValueError('Unknown document type.')
    if kind == 'draft':
        if issue_id or contract.current_issue_id:
            raise ContractConflict('An issued contract cannot be previewed as a draft.')
        from .pdf import render_draft_preview
        version = TemplateVersion.objects.using(DB).get(pk=contract.template_version_id,
            document_key='contract-of-services')
        raw = render_draft_preview(contract, version)
        return _pdf_response(raw, filename=f'contract-{contract.pk}-draft-preview.pdf',
                             sha256=hashlib.sha256(raw).hexdigest(), binary_transport=binary_transport)
    if issue_id:
        issue = IssuedTemplate.objects.using(DB).get(pk=issue_id, document_key='contract-of-services')
        if (issue.review_snapshot or {}).get('contractId') != str(contract.pk):
            raise ContractConflict('This document does not belong to the selected contract.')
        artifact_kind = {'issued': 'issued_unsigned_pdf', 'employer': 'employer_signed_pdf',
                         'signed': 'completed_signed_pdf'}[kind]
        raw, digest = phase8._artifact(issue, artifact_kind)
        if kind == 'issued' and digest != issue.template_snapshot.get('pdfSha256'):
            raise ContractConflict('The issued PDF has changed.')
        return _pdf_response(raw, filename=f'contract-{issue.pk}-{kind}.pdf', sha256=digest,
                             issue_id=issue.pk, terms_version=issue.template_snapshot.get('termsVersion'),
                             binary_transport=binary_transport)
    if kind == 'signed':
        raw, digest = phase8.signed_artifact(contract)
        filename = f'contract-{contract.pk}-signed.pdf'
    elif kind == 'employer':
        raw, digest = phase8.employer_signed_artifact(contract)
        filename = f'contract-{contract.pk}-employer-signed.pdf'
    else:
        issue, raw, digest = phase8.issued_artifact(contract)
        filename = f'contract-{issue.pk}.pdf'
    return _pdf_response(raw, filename=filename, sha256=digest, binary_transport=binary_transport)


@base.guarded(admin=True)
@phase8_only
def admin_documents(request, contract_id):
    if problem := base.method(request, 'GET'):
        return problem
    contract = base._contract(contract_id)
    issues = IssuedTemplate.objects.using(DB).filter(document_key='contract-of-services',
        review_snapshot__contractId=str(contract.pk)).order_by('-issued_at')
    documents = []
    for issue in issues:
        available = set(RenderHistory.objects.using(DB).filter(issue=issue).values_list('payload__kind', flat=True))
        for kind, artifact_kind in (('issued', 'issued_unsigned_pdf'), ('employer', 'employer_signed_pdf'),
                                    ('signed', 'completed_signed_pdf')):
            if artifact_kind in available:
                documents.append({'kind': kind, 'issueId': str(issue.pk),
                    'version': issue.version.number if issue.version_id else None,
                    'termsVersion': issue.template_snapshot.get('termsVersion'),
                    'issuedAt': issue.issued_at.isoformat(),
                    'current': str(issue.pk) == str(contract.current_issue_id)})
    if not contract.current_issue_id and contract.template_version_id and contract.status in {'draft', 'invited', 'ready_to_issue'}:
        documents.append({'kind': 'draft', 'issueId': None, 'version': None,
                          'termsVersion': None, 'issuedAt': None, 'current': True})
    return base.response({'documents': documents})


@base.guarded(admin=True)
@phase8_only
def admin_signatures(request, contract_id):
    if problem := base.method(request, 'GET'):
        return problem
    contract = base._contract(contract_id)
    issue = IssuedTemplate.objects.using(DB).filter(pk=contract.current_issue_id).first()
    rows = [] if issue is None else ContractSignature.objects.using(DB).filter(issue_id=issue.pk)
    return base.response({'status': contract.status, 'issueId': str(issue.pk) if issue else None,
        'issuedAt': issue.issued_at.isoformat() if issue else None,
        'unsignedSha256': issue.template_snapshot.get('pdfSha256') if issue else None,
        'signatures': [{'party': row.signer_party, 'name': row.signer_name,
            'verifiedEmail': row.verified_email, 'accountId': row.account_id,
            'termsVersion': row.consent_version, 'signedAt': row.signed_at.isoformat(),
            'pdfSha256': row.pdf_sha256, 'authorityDeclared': row.authority_declared}
            for row in rows]})


@base.guarded()
@phase8_only
def learner_status(request):
    if problem := base.method(request, 'GET'):
        return problem
    account = getattr(request, 'login_account', None)
    if not account or not account.is_active or account.subject_type != 'learner':
        return base.error('Not found.', 404)
    ids = Contract.objects.using(DB).filter(scopes__learner_id=account.subject_id).distinct().order_by('-created_at')
    return base.response({'results': [{'id': str(row.pk), 'status': row.status,
        'issuedAt': IssuedTemplate.objects.using(DB).get(pk=row.current_issue_id).issued_at.isoformat()
        if row.current_issue_id else None} for row in ids]})
