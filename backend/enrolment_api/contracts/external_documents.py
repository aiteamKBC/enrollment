"""Admin-only, immutable evidence for externally signed contract PDFs.

Approval here confirms review of an uploaded file. It deliberately does not
satisfy the employer-signature/Line Manager onboarding prerequisite.
"""
import hashlib
import io
from pathlib import Path

from django.db import connections, transaction
from django.http import HttpResponse
from pypdf import PdfReader

from learner_api.models import EnrolmentUser
from . import http_api as base
from .domain import ContractConflict
from .models import ExternalContractDocument, ExternalContractDocumentEvent

DB = 'enrolment'
MAX_BYTES = 25 * 1024 * 1024


def _ready():
    with connections[DB].cursor() as cursor:
        cursor.execute('SELECT to_regclass(%s), to_regclass(%s)', [
            'enrolment."Contract_external_documents"',
            'enrolment."Contract_external_document_events"',
        ])
        return all(cursor.fetchone())


def _learner(learner_id):
    return EnrolmentUser.all_learners.using(DB).get(pk=learner_id)


def _document(learner_id, document_id):
    return ExternalContractDocument.objects.using(DB).get(pk=document_id, learner_id=learner_id)


def _serialize(row):
    events = list(ExternalContractDocumentEvent.objects.using(DB).filter(document=row).order_by('id'))
    status = next((event.action for event in reversed(events) if event.action in {'approved', 'rejected'}),
                  'reviewed' if events else 'pending_review')
    audit = [{'action': 'uploaded', 'reason': '', 'actor': row.uploaded_by_email,
              'at': row.uploaded_at.isoformat()}]
    audit += [{'action': event.action, 'reason': event.reason,
               'actor': event.actor_email, 'at': event.occurred_at.isoformat()}
              for event in events]
    return {'id': str(row.pk), 'source': 'external_upload', 'filename': row.filename,
            'sizeBytes': row.size_bytes, 'sha256': row.sha256, 'uploadedAt': row.uploaded_at.isoformat(),
            'uploadedBy': row.uploaded_by_email, 'status': status,
            'events': audit}


def _validate_pdf(upload):
    if not upload or not Path(upload.name).suffix.lower() == '.pdf':
        raise ValueError('Choose a PDF file.')
    if upload.content_type not in {'application/pdf', 'application/x-pdf', 'application/octet-stream'}:
        raise ValueError('The uploaded file must be a PDF.')
    if upload.size < 1 or upload.size > MAX_BYTES:
        raise ValueError('The PDF must be no larger than 25 MB.')
    raw = upload.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or not raw.startswith(b'%PDF-'):
        raise ValueError('The uploaded file is not a valid PDF within the 25 MB limit.')
    try:
        reader = PdfReader(io.BytesIO(raw), strict=True)
        if reader.is_encrypted or not reader.pages:
            raise ValueError('The PDF must contain readable, unencrypted pages.')
        root = reader.trailer['/Root']
        if any(key in root for key in ('/OpenAction', '/AA', '/Names')):
            raise ValueError('PDFs containing actions or attachments are not accepted.')
        for page in reader.pages:
            if '/AA' in page or '/Annots' in page and any(
                '/A' in annotation.get_object() or '/AA' in annotation.get_object()
                for annotation in page['/Annots']
            ):
                raise ValueError('PDFs containing actions are not accepted.')
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError('The uploaded file is not a readable PDF.') from exc
    return raw


@base.guarded(admin=True)
def collection(request, learner_id):
    if problem := base.method(request, 'GET', 'POST'):
        return problem
    if not _ready():
        return base.error('External contract document storage has not been installed.', 503)
    _learner(learner_id)
    if request.method == 'GET':
        rows = ExternalContractDocument.objects.using(DB).filter(learner_id=learner_id).order_by('-uploaded_at')
        return base.response({'documents': [_serialize(row) for row in rows]})
    upload = request.FILES.get('file')
    raw = _validate_pdf(upload)
    account = base.admin_account(request)
    filename = Path(upload.name).name[:255]
    row = ExternalContractDocument.objects.using(DB).create(
        learner_id=learner_id, filename=filename, content=raw, size_bytes=len(raw),
        sha256=hashlib.sha256(raw).hexdigest(), uploaded_by_account_id=account.pk,
        uploaded_by_email=account.email)
    return base.response({'document': _serialize(row)}, 201)


@base.guarded(admin=True)
def pdf(request, learner_id, document_id):
    if problem := base.method(request, 'GET'):
        return problem
    if not _ready():
        return base.error('External contract document storage has not been installed.', 503)
    _learner(learner_id)
    row = _document(learner_id, document_id)
    raw = bytes(row.content)
    if hashlib.sha256(raw).hexdigest() != row.sha256:
        raise ContractConflict('Stored PDF hash does not match the upload evidence.')
    binary_transport = request.headers.get('Accept') == 'application/octet-stream'
    response = HttpResponse(raw, content_type='application/octet-stream' if binary_transport else 'application/pdf')
    if not binary_transport:
        disposition = 'attachment' if request.GET.get('download') == '1' else 'inline'
        response['Content-Disposition'] = f'{disposition}; filename="contract-external-{row.pk}.pdf"'
    response['X-Contract-PDF-SHA256'] = row.sha256
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@base.guarded(admin=True)
def review(request, learner_id, document_id):
    if problem := base.method(request, 'POST'):
        return problem
    if not _ready():
        return base.error('External contract document storage has not been installed.', 503)
    _learner(learner_id)
    data = base.body(request)
    action = data.get('action')
    reason = str(data.get('reason') or '').strip()
    if action not in {'reviewed', 'approved', 'rejected'}:
        raise ValueError('Choose reviewed, approved or rejected.')
    if action in {'approved', 'rejected'} and not reason:
        raise ValueError('Record a reason for the review decision.')
    if len(reason) > 1000:
        raise ValueError('Reason must be no longer than 1000 characters.')
    account = base.admin_account(request)
    with transaction.atomic(using=DB):
        row = ExternalContractDocument.objects.using(DB).select_for_update().get(pk=document_id, learner_id=learner_id)
        existing = ExternalContractDocumentEvent.objects.using(DB).filter(document=row)
        if existing.filter(action__in={'approved', 'rejected'}).exists():
            raise ContractConflict('This external contract has already received a final decision.')
        if action == 'reviewed' and existing.filter(action='reviewed').exists():
            raise ContractConflict('This external contract has already been reviewed.')
        if action in {'approved', 'rejected'} and not existing.filter(action='reviewed').exists():
            raise ContractConflict('Preview and mark the PDF reviewed before a final decision.')
        ExternalContractDocumentEvent.objects.using(DB).create(
            document=row, action=action, reason=reason,
            actor_account_id=account.pk, actor_email=account.email)
    return base.response({'document': _serialize(row)})
