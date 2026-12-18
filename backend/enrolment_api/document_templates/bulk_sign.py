"""Learner consent for exact current issued compliance and onboarding reviews."""
import json
from hashlib import sha256

from django.core import signing
from django.db import DatabaseError, transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect

from enrolment_api.ilr_finalisation import PAPERWORK_DECLARATION, finalisation, signed_snapshot
from learner_api.models import EnrolmentUser
from . import revisions, service
from .models import IssuedTemplate, LearnerDocumentRevision, RenderHistory


KEYS = ('apprenticeship-agreement', 'training-plan', 'written-agreement',
        'review-eligibility', 'review-rpl', 'review-health-safety', 'review-uln')
DECLARATION = ('I confirm that I have read and understood all the documents listed above '
               'and agree to sign these exact issued versions electronically.')
SALT = 'learner-document-bulk-sign-v1'


class BatchConflict(Exception):
    pass


def _response(value, status=200):
    result = JsonResponse(value, status=status)
    result['Cache-Control'] = 'private, no-store'
    return result


def _signature(learner_id):
    row = finalisation(learner_id)
    if row is None or row.ilr_finalised_at is None:
        return ''
    snapshot = signed_snapshot(learner_id)
    personal = (snapshot or {}).get('personalDetails') or {}
    declaration = personal.get('signatureDeclaration') or {}
    mark = personal.get('signature')
    if (not isinstance(mark, str) or not mark.startswith('data:image/png;base64,')
            or len(mark) > 400000 or len(mark) < 50
            or not isinstance(declaration, dict)
            or PAPERWORK_DECLARATION not in str(declaration.get('text') or '')
            or not declaration.get('confirmedAt')):
        return ''
    return mark


def _current(learner_id, *, lock=False):
    """Read eligible latest issues; never create a revision as a side effect."""
    items = []
    issues = IssuedTemplate.objects.filter(learner_id=learner_id, document_key__in=KEYS).order_by('document_key', '-issued_at', '-id')
    for key in KEYS:
        issue = issues.filter(document_key=key).first()
        if issue is None:
            continue
        latest = LearnerDocumentRevision.objects.filter(issue=issue).exclude(state='discarded').order_by('-number').first()
        if latest and latest.state not in ('original', 'finalized'):
            continue
        if latest and latest.number > 1 and latest.signature_method != 'sign-again':
            continue
        party = 'apprentice' if key in ('apprenticeship-agreement', 'training-plan') else 'learner'
        source_id = latest.signing_source_id if latest and latest.number > 1 else issue.source_id
        if not source_id:
            continue
        source = revisions.source_record(key, learner_id, source_id, lock=lock)
        is_review = key.startswith('review-')
        if source is None or (is_review and (source.status == source.STATUS_CANCELLED or not source.form_completed)) or (
                not is_review and source.status != source.STATUS_ACTIVE):
            continue
        if lock:
            # Finalising a revision locks the original source before issuing a
            # successor. Use the same lock order, then re-read the current
            # issue/revision after any wait for that source lock.
            current_issue = issues.filter(document_key=key).first()
            if current_issue is None or current_issue.pk != issue.pk:
                continue
            current_latest = LearnerDocumentRevision.objects.filter(issue=issue).exclude(
                state='discarded').order_by('-number').first()
            if (current_latest.pk if current_latest else None) != (latest.pk if latest else None) or (
                    current_latest and current_latest.state != latest.state):
                continue
        if latest and latest.number > 1:
            state = revisions.payload(latest)
        else:
            # R1's immutable snapshot must stay unchanged after signing. The
            # live source row carries its independent signature state.
            learner = EnrolmentUser.all_learners.get(pk=learner_id)
            state = revisions.serialize_source(key, source, learner)
        if (state.get('signatures') or {}).get(party, {}).get('signed'):
            continue
        if latest and latest.number > 1 and not latest.signing_source_id:
            continue
        items.append({'key': key, 'title': (latest.content.get('title') if latest else issue.template_snapshot.get('content', {}).get('title')) or key,
                      'issueId': str(issue.pk), 'revisionId': str(latest.pk) if latest else None,
                      'version': latest.number if latest else 1,
                      'checksum': latest.checksum if latest else issue.template_snapshot.get('contentHash', ''),
                      'sourceId': str(source.pk), 'party': party,
                      'sourceUpdatedAt': source.updated_at.isoformat() if source.updated_at else '',
                      **({'eventKey': source.event_key} if is_review else {})})
    return items


@csrf_protect
def bulk_sign(request, pk):
    account = getattr(request, 'login_account', None)
    if not account or not account.is_active or account.role != 'learner' or account.subject_id != pk:
        return _response({'error': 'Your learner account is required.'}, 403)
    if request.method not in ('GET', 'POST'):
        return _response({'error': 'Method not allowed.'}, 405)
    try:
        learner = EnrolmentUser.all_learners.get(pk=pk)
        if request.method == 'GET':
            items = _current(pk)
            mark_ready = bool(_signature(pk))
            token = signing.dumps({'learnerId': pk, 'accountId': account.pk, 'documents': items,
                                   'declaration': DECLARATION}, salt=SALT, compress=True) if items and mark_ready else None
            return _response({'documents': [{field: item[field] for field in ('key', 'title', 'issueId', 'revisionId', 'version', 'eventKey') if field in item} for item in items],
                              'declaration': DECLARATION, 'manifest': token,
                              'signatureReady': mark_ready})
        try:
            data = json.loads(request.body or b'{}')
        except ValueError:
            return _response({'error': 'Provide valid JSON.'}, 400)
        if not isinstance(data, dict) or data.get('consent') is not True:
            return _response({'error': 'Confirm the listed document versions before signing.'}, 400)
        try:
            manifest = signing.loads(data.get('manifest', ''), salt=SALT, max_age=300)
        except (signing.BadSignature, TypeError):
            return _response({'error': 'This signing list has expired. Refresh the documents.'}, 409)
        if (manifest.get('learnerId') != pk or manifest.get('accountId') != account.pk
                or manifest.get('declaration') != DECLARATION or not manifest.get('documents')):
            return _response({'error': 'This signing list does not belong to this learner.'}, 403)
        with transaction.atomic(using=service.database()):
            items = _current(pk, lock=True)
            if items != manifest['documents']:
                raise BatchConflict('The issued documents or signatures changed. Refresh before signing.')
            mark = _signature(pk)
            if not mark:
                raise BatchConflict('A valid finalised ILR signature is unavailable. Sign the ILR step before continuing.')
            original_body = getattr(request, '_body', None)
            signed = []
            try:
                for item in items:
                    request._body = json.dumps({'party': item['party'], 'name': learner.username or learner.email,
                                                'signature': mark}).encode()
                    _, _, signer = revisions.source_api(item['key'])
                    if item['revisionId'] and item['version'] > 1:
                        from .revision_views import sign_revision
                        result = sign_revision(request, pk, item['revisionId'])
                    elif item['key'].startswith('review-'):
                        from learner_api.review_form import record_signature
                        source = revisions.source_record(item['key'], pk, item['sourceId'], lock=True)
                        if source is None or source.status == source.STATUS_CANCELLED or not source.form_completed:
                            raise BatchConflict('One review is no longer ready to sign. Refresh the signing list.')
                        record_signature(source, 'learner', mark, learner.username or learner.email)
                        result = _response({'signed': True})
                    else:
                        source = revisions.source_record(item['key'], pk, item['sourceId'], lock=True)
                        result = signer(request, pk=pk, _revision_source=source)
                    if result.status_code != 200:
                        raise BatchConflict('One document could not be signed. No batch signatures were saved; refresh and review its readiness.')
                    fingerprint = sha256(json.dumps({'kind': 'bulk-consent-v1', 'issueId': item['issueId'],
                        'revisionId': item['revisionId'], 'accountId': account.pk, 'declaration': DECLARATION,
                        'manifest': data['manifest']}, sort_keys=True).encode()).hexdigest()
                    RenderHistory.objects.create(issue_id=item['issueId'], fingerprint=fingerprint,
                        payload={'kind': 'bulk-consent-v1', 'revisionId': item['revisionId'],
                                 'version': item['version'], 'party': item['party'],
                                 'declaration': DECLARATION, 'accountId': account.pk,
                                 'consentedAt': timezone.now().isoformat()},
                        recorded_by=learner.username or learner.email)
                    signed.append({'key': item['key'], 'version': item['version']})
            finally:
                request._body = original_body
        return _response({'signed': signed, 'count': len(signed)})
    except BatchConflict as exc:
        return _response({'error': str(exc)}, 409)
    except DatabaseError:
        return _response({'error': 'The documents could not be signed. Refresh and try again.'}, 503)
