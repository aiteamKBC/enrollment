"""Bounded extraction from approved learner CV blobs; never reads quarantine."""
import hashlib
import io
import os
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.utils import timezone

from learner_api import evidence_storage
from .models import SuitabilityCvExtraction

MAX_BYTES = 10 * 1024 * 1024
MAX_CHARS = 100_000
EXTRACTOR_VERSION = 'cv-text-v1'

class CvExtractionError(ValueError):
    pass

def _text_pdf(data):
    from pypdf import PdfReader
    return _bounded_text(page.extract_text() or '' for page in PdfReader(io.BytesIO(data), strict=False).pages)

def _text_docx(data):
    from docx import Document
    return _bounded_text(p.text for p in Document(io.BytesIO(data)).paragraphs)


def _bounded_text(parts):
    # Preserve the existing NUL removal and outer whitespace trimming. Stop
    # extracting once text already seen exceeds the limit, including internal
    # whitespace. Pending trailing whitespace need not be stored past the cap.
    output = io.StringIO()
    pending = ''
    for index, part in enumerate(parts):
        chunk = ('\n' if index else '') + part.replace('\x00', '')
        if output.tell() == 0:
            chunk = chunk.lstrip()
        content = chunk.rstrip()
        if content:
            if output.tell() + len(pending) + len(content) > MAX_CHARS:
                raise CvExtractionError('The CV exceeds the permitted extracted-text limit.')
            output.write(pending)
            output.write(content)
            pending = ''
        pending = (pending + chunk[len(content):])[:MAX_CHARS + 1]
    return output.getvalue()

def extract_approved_cv(kind, learner_id, item):
    """Extract one exact approved manifest item and persist a private version."""
    if not isinstance(item, dict) or item.get('docKind') != 'cv':
        raise CvExtractionError('The source document is not a CV.')
    container = str(item.get('container') or '')
    blob_name = str(item.get('blobName') or '')
    document_id = str(item.get('id') or '')
    approved = str(getattr(settings, 'AZURE_APPROVED_CONTAINER', 'evidence-approved'))
    if not document_id or not blob_name or container != approved:
        raise CvExtractionError('Only an approved CV document may be extracted.')
    filename = os.path.basename(str(item.get('filename') or blob_name)).lower()
    if not filename.endswith(('.pdf', '.docx')):
        return SuitabilityCvExtraction.objects.update_or_create(
            learner_kind=kind, learner_id=learner_id, source_document_id=document_id,
            source_blob_hash='unsupported', defaults={'source_container': container, 'source_blob_name': blob_name,
            'source_filename': filename, 'status': SuitabilityCvExtraction.STATUS_UNSUPPORTED, 'error_code': 'unsupported_type'})[0]
    try:
        data = evidence_storage.download_blob_bytes(container, blob_name, max_bytes=MAX_BYTES)
    except ImproperlyConfigured as exc:
        raise CvExtractionError(str(exc)) from exc
    digest = hashlib.sha256(data).hexdigest()
    identity = {'learner_kind': kind, 'learner_id': learner_id, 'source_document_id': document_id,
                'source_blob_hash': digest}
    ready = SuitabilityCvExtraction.objects.filter(**identity, status=SuitabilityCvExtraction.STATUS_READY).first()
    if ready is not None:
        return ready
    try:
        text = _text_pdf(data) if filename.endswith('.pdf') else _text_docx(data)
        status = SuitabilityCvExtraction.STATUS_READY
        error_code = ''
    except CvExtractionError:
        raise
    except Exception as exc:
        status = SuitabilityCvExtraction.STATUS_FAILED
        error_code = type(exc).__name__[:80]
        text = ''
    with transaction.atomic():
        row, _ = SuitabilityCvExtraction.objects.select_for_update().get_or_create(
            **identity,
            defaults={'source_container': container, 'source_blob_name': blob_name, 'source_filename': filename,
                      'source_content_type': str(item.get('contentType') or ''), 'extractor_version': EXTRACTOR_VERSION})
        if row.status == SuitabilityCvExtraction.STATUS_READY:
            return row
        row.status = status
        row.extracted_text = text
        row.error_code = error_code
        if status == SuitabilityCvExtraction.STATUS_READY:
            row.extracted_at = timezone.now()
        row.save()
        return row
