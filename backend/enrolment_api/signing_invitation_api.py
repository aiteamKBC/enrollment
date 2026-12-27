"""Explicit staff actions for the two signing invitation channels."""
import json
import logging
import os
from datetime import timedelta
from urllib.parse import urlsplit
from uuid import UUID

from django.db import DatabaseError, transaction
from django.http import JsonResponse
from django.utils import timezone

from login import email_azure
from programme_suitability.models import SigningInvitation, SigningInvitationAttempt

from .document_templates.views import gate
from .signing_invitations import readiness
from .signing_invitation_email import render

logger = logging.getLogger(__name__)


def _response(data, status=200):
    result = JsonResponse(data, status=status)
    result['Cache-Control'] = 'private, no-store'
    return result


def _public_state(row):
    unknown = bool(row and row.status == 'sending' and row.updated_at < timezone.now() - timedelta(minutes=10))
    return {'status': 'unknown' if unknown else row.status if row else 'ready',
            'sentAt': row.sent_at.isoformat() if row and row.sent_at else None,
            'attempts': row.attempts.count() if row else 0,
            'recipientEmail': row.recipient_email if row else None}


def _current_row(learner_id, role, fingerprint, recipient, cc):
    if not fingerprint:
        return None
    return SigningInvitation.objects.filter(
        learner_id=learner_id, role=role, package_fingerprint=fingerprint,
        recipient_email=recipient, cc_email=cc,
    ).first()


def _front_end_url():
    base = (os.environ.get('FRONTEND_URL') or '').strip().rstrip('/')
    parts = urlsplit(base)
    if not parts.netloc or (parts.scheme != 'https' and not (
            os.environ.get('DEBUG') == '1' and parts.scheme == 'http')):
        return ''
    return base


def _state(value):
    learner = value['learner']
    manager = value['manager']
    fingerprint = value['fingerprint']
    learner_email = (learner.email or '').strip()
    manager_email = (manager.contact_email or '').strip() if manager else ''
    rows = {
        'learner': _current_row(learner.pk, 'learner', fingerprint, learner_email, ''),
        'manager': _current_row(learner.pk, 'manager', fingerprint, manager_email, learner_email),
    }
    old = SigningInvitation.objects.filter(learner_id=learner.pk, status='sent').exclude(
        package_fingerprint=fingerprint or '',
    ).order_by('-sent_at').first()
    return {'reportReady': value['reportReady'],
            'documentsIssued': value['documentsIssued'], 'reviewsIssued': value['reviewsIssued'],
            'missing': value['missing'], 'packageFingerprint': fingerprint,
            'previousPackageSentAt': old.sent_at.isoformat() if old and old.sent_at else None,
            'learner': {**_public_state(rows['learner']), 'ready': value['learnerReady'],
                        'reason': value['learnerReason']},
            'manager': {**_public_state(rows['manager']), 'ready': value['managerReady'],
                        'reason': value['managerReason']}}


@gate
def invitation_state(request, pk):
    if request.method != 'GET':
        return _response({'error': 'Method not allowed.'}, 405)
    value = readiness(pk)
    return _response(_state(value)) if value else _response({'error': 'Learner not found.'}, 404)


@gate
def send_invitation(request, pk, role):
    if request.method != 'POST':
        return _response({'error': 'Method not allowed.'}, 405)
    if role not in ('learner', 'manager'):
        return _response({'error': 'Unknown recipient.'}, 404)
    try:
        body = json.loads(request.body or b'{}')
        key = UUID(body['requestKey'])
        resend = body.get('resend') is True
    except (ValueError, TypeError, KeyError, AttributeError):
        return _response({'error': 'Provide a requestKey UUID and optional resend flag.'}, 400)
    value = readiness(pk)
    if value is None:
        return _response({'error': 'Learner not found.'}, 404)
    if not value[f'{role}Ready']:
        return _response({'error': value[f'{role}Reason'], 'state': _state(value)}, 409)
    base = _front_end_url()
    if not base:
        return _response({'error': 'Configure an HTTPS FRONTEND_URL before sending invitations.'}, 503)
    if not email_azure.is_configured():
        return _response({'error': 'The configured email sender is unavailable.'}, 503)
    learner = value['learner']
    manager = value['manager']
    recipient = (learner.email if role == 'learner' else manager.contact_email).strip()
    cc = learner.email.strip() if role == 'manager' else ''
    account = getattr(request, 'login_account', None)
    actor_id = account.pk if account else getattr(getattr(request, 'user', None), 'pk', None)
    # Commit the 'sending' attempt before calling Graph. A process crash leaves
    # a visible unknown attempt rather than silently opening a duplicate retry.
    with transaction.atomic():
        prior = SigningInvitationAttempt.objects.filter(request_key=key).select_related('invitation').first()
        if prior:
            if (prior.invitation.learner_id != pk or prior.invitation.role != role
                    or prior.invitation.package_fingerprint != value['fingerprint']
                    or prior.invitation.recipient_email != recipient or prior.invitation.cc_email != cc):
                return _response({'error': 'This request key was used for another invitation.'}, 409)
            return _response({'state': _state(value), 'duplicate': True})
        row, created = SigningInvitation.objects.get_or_create(
            learner_id=pk, role=role, package_fingerprint=value['fingerprint'],
            recipient_email=recipient, cc_email=cc,
        )
        row = SigningInvitation.objects.select_for_update().get(pk=row.pk)
        if not created:
            if row.status == 'sending':
                if row.updated_at >= timezone.now() - timedelta(minutes=10) or not resend:
                    return _response({'error': 'An invitation is already being sent. If its status remains unknown, check Sent Items before an explicit resend.', 'state': _state(value)}, 409)
            if row.status == 'sent' and not resend:
                return _response({'error': 'Already sent. Use Resend explicitly.', 'state': _state(value)}, 409)
            if row.status == 'failed' and not resend:
                return _response({'error': 'The previous attempt failed. Use Retry explicitly.', 'state': _state(value)}, 409)
            row.status = 'sending'
            row.save(update_fields=['status', 'updated_at'])
        attempt = SigningInvitationAttempt.objects.create(
            invitation=row, request_key=key, sender_account_id=actor_id, resend=resend and not created,
        )
    # The URL contains no bearer capability. Auth and employer ownership remain
    # enforced by the existing portal and document sign endpoints.
    path = ('/learner' if role == 'learner'
            else f'/employers/{manager.pk}/documents')
    subject, html, plain = render(
        role=role, learner_name=(learner.username or '').strip() or learner.email,
        manager_name=(manager.contact_name or '').strip() if manager else '',
        items=value['items'], action_url=base + path,
    )
    try:
        # Re-check the exact package immediately before the external call.
        latest = readiness(pk)
        current_recipient = ((latest['learner'].email if role == 'learner' else latest['manager'].contact_email).strip()
                             if latest and (role == 'learner' or latest['manager']) else '')
        if (not latest or latest['fingerprint'] != value['fingerprint']
                or not latest[f'{role}Ready'] or current_recipient != recipient
                or (role == 'manager' and latest['learner'].email.strip() != cc)):
            sent, detail = False, 'The issued package or recipient changed. Reload and try again.'
        else:
            sent, detail = email_azure.send_mail(
                to=recipient, cc=cc or None, subject=subject, html_body=html,
                text_body=plain, save_to_sent=True, multipart_alternative=True,
            )
    except Exception:
        logger.exception('Signing invitation transport failed for learner %s and role %s', pk, role)
        sent, detail = False, 'Email provider error.'
    with transaction.atomic():
        row = SigningInvitation.objects.select_for_update().get(pk=row.pk)
        attempt = SigningInvitationAttempt.objects.select_for_update().get(pk=attempt.pk)
        now = timezone.now()
        attempt.provider_status = 'accepted' if sent else 'failed'
        attempt.provider_error = '' if sent else str(detail or 'Email provider error.')[:500]
        attempt.accepted_at = now if sent else None
        attempt.save(update_fields=['provider_status', 'provider_error', 'accepted_at'])
        row.status = 'sent' if sent else 'failed'
        if sent:
            row.sent_at = now
        row.save(update_fields=['status', 'sent_at', 'updated_at'])
    current = readiness(pk)
    return _response({'state': _state(current), 'sent': sent}, 200 if sent else 502)
