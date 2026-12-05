"""Issue immutable PDFs, and bind recorded sign-offs to the exact source bytes."""
from dataclasses import dataclass
import hashlib
from io import BytesIO
import json
import logging
import uuid

from django.conf import settings
from django.db import DatabaseError, connections, transaction
from django.http import FileResponse, JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect

from learner_api.constants import ACCESS_ENROLMENT, ACCESS_SUPER_ADMIN
from learner_api.evidence_storage import azure_configured, delete_blob, download_blob_bytes, upload_blob
from learner_api.models import EnrolmentUser

from .auth import STAFF_ROLES, _accesses_of, enrolment_login_required
from .contracts.pdf import validate_signature
from .documents import DOC_TYPES, MAX_BYTES, SIGNING_PARTIES, VALID_KINDS

logger = logging.getLogger(__name__)
ALIAS = 'enrolment'
PDF_TYPE = 'application/pdf'
# A signed derivative includes the source pages and a bounded evidence page.
MAX_DERIVATIVE_BYTES = MAX_BYTES + 2 * 1024 * 1024
MAX_SIGNING_BODY = 400_000


class IssueConflict(ValueError):
    pass


class ArtifactUnavailable(Exception):
    pass


@dataclass(frozen=True)
class Issue:
    pk: uuid.UUID
    doc_type: str
    filename: str
    container: str
    blob: str
    sha256: str
    revision: int
    signatures: dict
    completed: bool
    derivative: str | None
    derivative_sha256: str | None


def _actor(request, party=None):
    account = getattr(request, 'login_account', None)
    if account is not None and account.is_active:
        if account.role == 'learner' and party == 'learner':
            return f'account:{account.pk}'
        if account.role in STAFF_ROLES and _accesses_of(account) & {ACCESS_ENROLMENT, ACCESS_SUPER_ADMIN}:
            return f'account:{account.pk}'
    if account is None:
        user = getattr(request, 'user', None)
        if getattr(user, 'is_authenticated', False) and getattr(user, 'is_superuser', False):
            return f'django:{user.pk}'
    return None


def _read(kind, learner_id, doc_id, *, lock=False):
    if kind not in VALID_KINDS:
        return None
    with connections[ALIAS].cursor() as cursor:
        # Acquire the issue lock in a separate statement. At READ COMMITTED a
        # writer that waited then sees the latest committed event in its next SELECT.
        cursor.execute('''SELECT id, doc_type, filename, container, unsigned_blob, unsigned_sha256
            FROM enrolment."Document_Issues" WHERE id=%s AND learner_kind=%s AND learner_id=%s'''
                       + (' FOR UPDATE' if lock else ''), [doc_id, kind, learner_id])
        row = cursor.fetchone()
        if row is None:
            return None
        cursor.execute('''SELECT revision, signatures, completed, derivative_blob, derivative_sha256
            FROM enrolment."Document_Issue_Events" WHERE issue_id=%s ORDER BY revision DESC LIMIT 1''', [doc_id])
        event = cursor.fetchone()
    if event is None:
        event = (0, {}, False, None, None)
    elif isinstance(event[1], str):
        event = (event[0], json.loads(event[1]), *event[2:])
    return Issue(*row, *event)


def _summary(issue, kind, learner_id):
    args = {'kind': kind, 'learner_id': learner_id, 'doc_id': issue.pk}
    return {
        'id': str(issue.pk), 'docType': issue.doc_type, 'filename': issue.filename,
        'source': 'issued-for-system-signing', 'contentSha256': issue.sha256,
        'revision': issue.revision, 'signed': issue.completed,
        'parties': {role: {key: value for key, value in sig.items() if key in {'name', 'at'}}
                    for role, sig in issue.signatures.items()},
        'unsignedUrl': reverse('enrolment-issue-artifact', kwargs=args),
        'signedUrl': (reverse('enrolment-issue-artifact', kwargs=args) + f'?revision={issue.revision}'
                      if issue.derivative else None),
        'signedSha256': issue.derivative_sha256,
    }


def _may_read(request):
    account = getattr(request, 'login_account', None)
    if account is not None:
        # The forced enrolment gate already checked active accounts and scope.
        return account.is_active
    return _actor(request) is not None


def _list(kind, learner_id, before):
    scope = [kind, learner_id]
    anchor = ''
    if before:
        anchor = '''AND (i.issued_at, i.id) < (SELECT issued_at, id FROM enrolment."Document_Issues"
                    WHERE id=%s AND learner_kind=%s AND learner_id=%s)'''
        scope.extend([before, kind, learner_id])
    with connections[ALIAS].cursor() as cursor:
        cursor.execute(f'''SELECT i.id, i.doc_type, i.filename, i.container, i.unsigned_blob, i.unsigned_sha256,
            coalesce(e.revision, 0), coalesce(e.completed, false), e.derivative_blob, e.derivative_sha256
            FROM enrolment."Document_Issues" i
            LEFT JOIN LATERAL (
                SELECT revision, completed, derivative_blob, derivative_sha256
                FROM enrolment."Document_Issue_Events" WHERE issue_id=i.id ORDER BY revision DESC LIMIT 1
            ) e ON true
            WHERE i.learner_kind=%s AND i.learner_id=%s {anchor} ORDER BY i.issued_at DESC, i.id DESC LIMIT 51''', scope)
        rows = cursor.fetchall()
    results = []
    for row in rows[:50]:
        item = _summary(Issue(*row[:7], {}, *row[7:]), kind, learner_id)
        del item['parties']
        item['detailUrl'] = reverse('enrolment-issued-document', kwargs={
            'kind': kind, 'learner_id': learner_id, 'doc_id': row[0],
        })
        results.append(item)
    return JsonResponse({'results': results, 'nextBefore': results[-1]['id'] if len(rows) > 50 else None})


def _read_pdf(upload):
    import fitz

    raw = upload.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or not raw.startswith(b'%PDF-'):
        raise IssueConflict('Provide an unencrypted PDF of at most 25 MB.')
    try:
        with fitz.open(stream=raw, filetype='pdf') as pdf:
            if pdf.needs_pass or pdf.page_count < 1:
                raise IssueConflict('Provide a readable, unencrypted PDF.')
    except fitz.FileDataError as exc:
        raise IssueConflict('Provide a readable PDF.') from exc
    return raw


def _checked_blob(container, blob, digest, limit):
    try:
        raw = download_blob_bytes(container, blob, max_bytes=limit)
    except Exception as exc:
        logger.warning('Issued PDF storage read failed (%s).', type(exc).__name__)
        raise ArtifactUnavailable from exc
    if hashlib.sha256(raw).hexdigest() != digest:
        logger.warning('Issued PDF content hash mismatch.')
        raise ArtifactUnavailable
    return raw


def _render(raw, issue, signatures):
    """Append a certificate to the source pages. The source bytes stay separate."""
    import fitz
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    stream = BytesIO()
    certificate = Canvas(stream, pagesize=A4, pageCompression=1)
    certificate.setFont('Helvetica-Bold', 16)
    certificate.drawString(42, 790, 'Enrolment document signature record')
    certificate.setFont('Helvetica', 10)
    certificate.drawString(42, 765, f'Issued document: {issue.pk}')
    certificate.drawString(42, 746, f'SHA-256: {issue.sha256}')
    for index, (party, sig) in enumerate(sorted(signatures.items())):
        top = 700 - 210 * index
        certificate.drawString(42, top, f'{party.capitalize()}: {sig["name"]}')
        certificate.drawString(42, top - 19, sig['at'])
        certificate.drawImage(ImageReader(BytesIO(validate_signature(sig['image']))),
                              42, top - 139, 225, 105, preserveAspectRatio=True, mask='auto')
    certificate.save()
    with fitz.open(stream=raw, filetype='pdf') as source, fitz.open(stream=stream.getvalue(), filetype='pdf') as appendix:
        source.insert_pdf(appendix)
        derivative = source.tobytes(garbage=3, deflate=True)
    if len(derivative) > MAX_DERIVATIVE_BYTES:
        raise IssueConflict('The signed PDF exceeds the archive size limit.')
    return derivative


def _error(message, status):
    return JsonResponse({'error': message}, status=status)


@enrolment_login_required(force=True)
@csrf_protect
@never_cache
def issue_collection(request, kind, learner_id):
    if kind not in VALID_KINDS:
        return _error('Unknown learner kind.', 400)
    if not _may_read(request):
        return _error('Document issue not found.', 404)
    if request.method == 'GET':
        try:
            before = request.GET.get('before')
            return _list(kind, learner_id, uuid.UUID(before) if before else None)
        except ValueError:
            return _error('Invalid pagination cursor.', 400)
        except DatabaseError:
            return _error('Document issues could not be accessed.', 503)
    if request.method != 'POST':
        return _error('Method not allowed.', 405)
    actor = _actor(request)
    if not actor:
        return _error('An authorised enrolment staff member must issue this document.', 403)
    if not getattr(settings, 'ENROLMENT_IMMUTABLE_DOCUMENT_ISSUANCE', False) or not azure_configured():
        return _error('Immutable document issuance is unavailable.', 503)
    try:
        learner = (EnrolmentUser.all_learners.using(ALIAS).filter(pk=learner_id)
                   .values('learner_type').first())
        if learner is None or (learner['learner_type'] or 'apprenticeship').strip().casefold() != kind:
            return _error('Learner not found.', 404)
        with connections[ALIAS].cursor() as cursor:
            cursor.execute('SELECT 1 FROM enrolment."Document_Issue_Events" LIMIT 0')
    except DatabaseError:
        return _error('Immutable document issuance is unavailable.', 503)
    upload = request.FILES.get('file')
    doc_type = request.POST.get('doc_type')
    if not upload or upload.content_type != PDF_TYPE or doc_type not in DOC_TYPES:
        return _error('Provide a PDF and a valid document type.', 400)
    try:
        raw = _read_pdf(upload)
    except IssueConflict as exc:
        return _error(str(exc), 400)
    identifier, issued_at = uuid.uuid4(), timezone.now()
    container = settings.AZURE_ENROLMENT_DOCS_CONTAINER
    blob = f'issued-v1/{identifier}/unsigned.pdf'
    digest = hashlib.sha256(raw).hexdigest()
    try:
        # No SQL locks while storage is in flight. An ambiguous SQL failure can
        # leave an unreferenced candidate for a later reference-checked cleanup.
        upload_blob(BytesIO(raw), container, blob, PDF_TYPE, overwrite=False)
        with connections[ALIAS].cursor() as cursor:
            cursor.execute('''INSERT INTO enrolment."Document_Issues"
                (id,learner_kind,learner_id,doc_type,filename,container,unsigned_blob,unsigned_sha256,
                 size_bytes,issued_by,issued_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                           [identifier, kind, learner_id, doc_type, upload.name, container, blob,
                            digest, len(raw), actor, issued_at])
    except Exception as exc:
        logger.warning('Issued PDF could not be persisted (%s).', type(exc).__name__)
        return _error('The document could not be issued.', 502)
    issue = Issue(identifier, doc_type, upload.name, container, blob, digest, 0, {}, False, None, None)
    return JsonResponse(_summary(issue, kind, learner_id), status=201)


@enrolment_login_required(force=True)
@csrf_protect
@never_cache
def issued_document(request, kind, learner_id, doc_id):
    if request.method not in {'GET', 'POST'}:
        return _error('Method not allowed.', 405)
    if not _may_read(request):
        return _error('Document issue not found.', 404)
    try:
        issue = _read(kind, learner_id, doc_id)
        if issue is None:
            return _error('Document issue not found.', 404)
        if request.method == 'GET':
            return JsonResponse(_summary(issue, kind, learner_id))
        return _record(request, kind, learner_id, issue)
    except DatabaseError:
        return _error('The document issue could not be accessed.', 503)
    except IssueConflict as exc:
        return _error(str(exc), 409)
    except ArtifactUnavailable:
        return _error('The verified PDF could not be accessed.', 502)


def _record(request, kind, learner_id, issue):
    if len(request.body) > MAX_SIGNING_BODY:
        return _error('The signature request is too large.', 413)
    try:
        payload = json.loads(request.body)
    except ValueError:
        return _error('Provide valid JSON.', 400)
    if not isinstance(payload, dict):
        return _error('Provide a JSON object.', 400)
    party, action = payload.get('party'), payload.get('action')
    required = SIGNING_PARTIES.get(issue.doc_type, ('employer',))
    if party not in required or action not in ('sign', 'withdraw'):
        return _error('Provide a valid party and signing action.', 400)
    actor = _actor(request, party)
    if not actor:
        return _error('You do not have permission to sign for this party.', 403)
    if payload.get('contentSha256') != issue.sha256 or type(payload.get('expectedRevision')) is not int:
        raise IssueConflict('Review the exact issued PDF before signing.')
    if payload['expectedRevision'] != issue.revision:
        raise IssueConflict('Signatures changed. Reload the issue and try again.')

    signatures = dict(issue.signatures)
    now = timezone.now()
    if action == 'sign':
        name, image = payload.get('name'), payload.get('signature')
        if not isinstance(name, str) or not name.strip() or len(name) > 100 or not isinstance(image, str):
            return _error('Provide a signer name and signature.', 400)
        if party in signatures:
            raise IssueConflict('Withdraw the existing signature before signing again.')
        try:
            validate_signature(image)
        except ValueError:
            return _error('Provide a valid PNG signature.', 400)
        signatures[party] = {'name': name.strip(), 'image': image, 'at': now.isoformat(), 'sha256': issue.sha256}
    elif party not in signatures:
        raise IssueConflict('This party has no signature to withdraw.')
    else:
        del signatures[party]

    raw = _checked_blob(issue.container, issue.blob, issue.sha256, MAX_BYTES)
    blob = digest = None
    if signatures:
        try:
            derivative = _render(raw, issue, signatures)
            blob = f'issued-v1/{issue.pk}/{uuid.uuid4()}.pdf'
            digest = hashlib.sha256(derivative).hexdigest()
            upload_blob(BytesIO(derivative), issue.container, blob, PDF_TYPE, overwrite=False)
        except Exception as exc:
            logger.warning('Issued PDF derivative could not be prepared (%s).', type(exc).__name__)
            raise ArtifactUnavailable from exc

    complete = all(key in signatures for key in required)
    revision = issue.revision + 1
    try:
        with transaction.atomic(using=ALIAS):
            current = _read(kind, learner_id, issue.pk, lock=True)
            if current is None or current.revision != issue.revision:
                raise IssueConflict('Signatures changed. Reload the issue and try again.')
            with connections[ALIAS].cursor() as cursor:
                cursor.execute('''INSERT INTO enrolment."Document_Issue_Events"
                    (issue_id,revision,party,action,actor,recorded_at,signatures,completed,derivative_blob,derivative_sha256)
                    VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s)''',
                               [issue.pk, revision, party, action, actor, now, json.dumps(signatures),
                                complete, blob, digest])
    except IssueConflict:
        if blob:
            try:
                delete_blob(issue.container, blob)
            except Exception:
                logger.warning('Unused issue derivative could not be removed.')
        raise
    updated = Issue(issue.pk, issue.doc_type, issue.filename, issue.container, issue.blob,
                    issue.sha256, revision, signatures, complete, blob, digest)
    return JsonResponse(_summary(updated, kind, learner_id))


@enrolment_login_required(force=True)
@never_cache
def issued_artifact(request, kind, learner_id, doc_id):
    if request.method != 'GET':
        return _error('Method not allowed.', 405)
    if not _may_read(request):
        return _error('Document issue not found.', 404)
    try:
        issue = _read(kind, learner_id, doc_id)
        if issue is None:
            return _error('Document issue not found.', 404)
        revision = request.GET.get('revision')
        signed = revision is not None
        if signed:
            if not revision.isascii() or not revision.isdecimal() or len(revision) > 9 or int(revision) < 1:
                return _error('Invalid signing revision.', 400)
            if int(revision) == issue.revision and issue.derivative:
                blob, digest = issue.derivative, issue.derivative_sha256
            elif int(revision) < issue.revision and _actor(request):
                with connections[ALIAS].cursor() as cursor:
                    cursor.execute('''SELECT derivative_blob, derivative_sha256 FROM enrolment."Document_Issue_Events"
                        WHERE issue_id=%s AND revision=%s AND derivative_blob IS NOT NULL''', [doc_id, int(revision)])
                    artifact = cursor.fetchone()
                if artifact is None:
                    return _error('A signed derivative is not available.', 404)
                blob, digest = artifact
            else:
                return _error('A signed derivative is not available.', 404)
        else:
            blob, digest = issue.blob, issue.sha256
        raw = _checked_blob(issue.container, blob, digest, MAX_DERIVATIVE_BYTES if signed else MAX_BYTES)
    except DatabaseError:
        return _error('The document issue could not be accessed.', 503)
    except ArtifactUnavailable:
        return _error('The verified PDF could not be accessed.', 502)
    response = FileResponse(BytesIO(raw), content_type=PDF_TYPE, as_attachment=True, filename=issue.filename)
    response['X-Content-SHA256'] = digest
    response['X-Content-Type-Options'] = 'nosniff'
    return response
