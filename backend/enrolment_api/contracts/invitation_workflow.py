"""Contract-only invitations with scoped, expiring employer access links."""
import hashlib
import hmac
import logging
import os
import re
import secrets
import time
from copy import deepcopy
from datetime import timedelta
from html import escape
from urllib.parse import quote, urlsplit

from django.conf import settings
from django.core import signing
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import transaction
from django.utils import timezone

from learner_api.constants import ACCESS_ENROLMENT, ACCESS_SUPER_ADMIN
from login.identity import normalize_email
from login.models import LoginAccount
from learner_api.models import EnrolmentUser
from .domain import ContractConflict
from .models import Contract, ContractEvent, ContractInvitation, ContractScope
from .contact_edits import PENDING_EMAIL

DB = 'enrolment'
INVITATION_TTL = timedelta(days=7)
OTP_TTL = timedelta(minutes=10)
SESSION_SECONDS = 60 * 60
DIRECT_SESSION_MAX_SECONDS = 8 * 60 * 60
INVITATION_COOLDOWN = timedelta(minutes=1)
OTP_COOLDOWN = timedelta(minutes=1)
MAX_INVITATIONS_PER_DAY = 5
MAX_OTPS_PER_HOUR = 5
MAX_OTP_ATTEMPTS = 5
SESSION_SALT = 'contract-representative-v1'
SHARE_SALT = 'contract-invitation-share-v1'
logger = logging.getLogger(__name__)


def _token_hash(token):
    if not isinstance(token, str) or not token or not token.isascii() or len(token) > 200:
        raise ContractConflict('Contract invitation is invalid.')
    return hashlib.sha256(token.encode('ascii')).hexdigest()


def _otp_hash(invitation_id, code):
    return hmac.new(settings.SECRET_KEY.encode(),
        f'contract-otp:{invitation_id}:{code}'.encode(), hashlib.sha256).hexdigest()


def _frontend_url(frontend_url=None):
    from login.invitations import frontend_base_url
    base = (frontend_url or os.environ.get('CONTRACT_FRONTEND_URL') or frontend_base_url()).rstrip('/')
    try:
        parsed = urlsplit(base)
        _ = parsed.port  # Reject malformed port values before issuing a link.
        valid = (bool(parsed.hostname) and parsed.scheme == 'https'
                 and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment
                 and not any(ord(char) < 33 for char in base))
    except ValueError:
        valid = False
    if not valid:
        raise ContractConflict('A secure frontend URL is required for invitations.')
    return base


def share_link(invitation_id, token, *, frontend_url=None):
    """The secret stays in a fragment, outside HTTP request lines and referrers."""
    base = _frontend_url(frontend_url)
    return f'{base}/contract-invitation/{invitation_id}#t={quote(token, safe="")}'


def _share_token(invitation, *, key=None):
    """Recoverable signed capability bound to the existing, revocable token generation.

    No plaintext token is stored or recovered. Legacy random links remain valid;
    successful OTP rotates token_hash and invalidates both forms of the old link.
    """
    identity = ':'.join(str(value) for value in (invitation.pk, invitation.contract_id,
        invitation.scope_id, normalize_email(invitation.recipient_email), invitation.token_hash,
        invitation.expires_at.timestamp()))
    return signing.Signer(key=key, salt=SHARE_SALT).signature(identity)


def _valid_link_token(invitation, token):
    if hmac.compare_digest(invitation.token_hash, _token_hash(token)):
        return True
    return any(hmac.compare_digest(_share_token(invitation, key=key), token)
               for key in [settings.SECRET_KEY, *getattr(settings, 'SECRET_KEY_FALLBACKS', [])])


def _actor(actor_account_id, learner_id):
    """Live account and learner ownership check; staff need enrolment access."""
    try:
        account = LoginAccount.objects.using(DB).get(pk=actor_account_id, is_active=True)
    except LoginAccount.DoesNotExist as exc:
        raise ContractConflict('Invitation creator is not authorised.') from exc
    if account.role == 'learner' and account.subject_type == 'learner' and account.subject_id == learner_id:
        return account
    if account.role == 'admin' and account.subject_type == 'staff':
        from enrolment_api.auth import _accesses_of
        if _accesses_of(account) & {ACCESS_ENROLMENT, ACCESS_SUPER_ADMIN}:
            return account
    raise ContractConflict('Invitation creator is not authorised for this learner.')


def _locked_contract(contract_id, learner_id, actor_account_id, *, require_invitable=True):
    try:
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        scope = ContractScope.objects.using(DB).get(contract=contract, learner_id=learner_id, status='active')
        learner = EnrolmentUser.all_learners.using(DB).only('id','organisation_id').get(pk=scope.learner_id)
    except (ObjectDoesNotExist, ValidationError, ValueError) as exc:
        raise ContractConflict('Contract invitation is unavailable.') from exc
    if require_invitable and contract.status not in {'draft', 'invited', 'ready_to_issue', 'awaiting_employer_signature'}:
        raise ContractConflict('Contract cannot be invited in this state.')
    _actor(actor_account_id, learner_id)
    if learner.organisation_id != contract.organisation_id:
        raise ContractConflict('Learner organisation changed.')
    source_org = (contract.draft_source or {}).get('representative', {}).get('organisation_id')
    if str(source_org) != str(contract.organisation_id):
        raise ContractConflict('Representative organisation relationship is unverified.')
    email = normalize_email(contract.draft_answers.get('representative', {}).get('email'))
    if not email:
        raise ContractConflict('Representative work email is missing.')
    source = ((contract.draft_source or {}).get('fields') or {}).get('representative.email') or {}
    if (normalize_email(source.get('value')) != email
            or source.get('source_entity') not in {'organisation_contact', 'eligibility_application', 'approved_correction'}
            or (source.get('source_entity') == 'approved_correction' and source.get('correction_status') != 'applied')):
        raise ContractConflict('Representative email must match the linked employer contact.')
    return contract, scope, email


def _active(contract, now):
    return current_invitations(contract).filter(
        revoked_at__isnull=True, used_at__isnull=True, expires_at__gt=now).order_by('-created_at').first()


def current_invitations(contract):
    return ContractInvitation.objects.using(DB).filter(contract=contract,
        recipient_email__iexact=normalize_email(contract.draft_answers.get('representative', {}).get('email')))


def _event(contract, event_type, *, actor_account_id=None, actor_email=None, details=None):
    return ContractEvent.objects.using(DB).create(contract=contract, event_type=event_type,
        actor_account_id=actor_account_id, actor_email=actor_email, details=details or {})


def _issue(contract_id, learner_id, actor_account_id, *, force):
    now = timezone.now()
    with transaction.atomic(using=DB):
        contract, scope, email = _locked_contract(contract_id, learner_id, actor_account_id)
        active = _active(contract, now)
        if active and not force and normalize_email(active.recipient_email) == email:
            return active, None
        recent = ContractEvent.objects.using(DB).filter(contract=contract, event_type='invitation_issued',
            occurred_at__gte=now - timedelta(days=1))
        if recent.count() >= MAX_INVITATIONS_PER_DAY:
            raise ContractConflict('Invitation rate limit reached.')
        prior_sent = active and ContractEvent.objects.using(DB).filter(contract=contract,
            event_type='invitation_delivery', details__invitation_id=str(active.pk),
            details__sent=True).exists()
        if recent.filter(occurred_at__gte=now - INVITATION_COOLDOWN).exists() and (not active or prior_sent):
            raise ContractConflict('Please wait before regenerating the invitation.')
        pending = (contract.draft_source or {}).get(PENDING_EMAIL) or {}
        prior = ContractInvitation.objects.using(DB).filter(contract=contract, revoked_at__isnull=True,
            used_at__isnull=True)
        if pending:
            prior = prior.exclude(pk=pending['invitationId'])
        prior.update(revoked_at=now, otp_hash=None, otp_expires_at=None)
        token = secrets.token_urlsafe(32)
        invitation = ContractInvitation.objects.using(DB).create(contract=contract, scope=scope,
            recipient_email=email, token_hash=_token_hash(token), expires_at=now + INVITATION_TTL,
            created_by_account_id=actor_account_id)
        if contract.status == 'draft':
            contract.status = 'invited'
            contract.save(using=DB, update_fields=['status', 'updated_at'])
        _event(contract, 'invitation_issued', actor_account_id=actor_account_id,
            details={'invitation_id': str(invitation.pk), 'regenerated': bool(active)})
        return invitation, token


def create_or_retrieve(contract_id, *, learner_id, actor_account_id):
    """Retrieve the same active link without email, token rotation or deadline changes."""
    _frontend_url()  # Reject bad configuration before persisting an invitation.
    invitation, _token = _issue(contract_id, learner_id, actor_account_id, force=False)
    if invitation.email_verified_at:
        raise ContractConflict('This invitation has already been verified. Use the existing employer access workflow.')
    return {'invitation_id': str(invitation.pk), 'status': invitation_status(invitation),
            'share_link': share_link(invitation.pk, _share_token(invitation))}


def regenerate(contract_id, *, learner_id, actor_account_id):
    """Revoke all older tokens and sessions, then return a new link once."""
    _frontend_url()
    invitation, _token = _issue(contract_id, learner_id, actor_account_id, force=True)
    return {'invitation_id': str(invitation.pk), 'status': 'pending',
            'share_link': share_link(invitation.pk, _share_token(invitation))}


def invitation_status(invitation):
    now = timezone.now()
    if invitation.revoked_at:
        return 'revoked'
    if invitation.used_at:
        return 'used'
    if invitation.expires_at <= now:
        return 'expired'
    if invitation.email_verified_at:
        return 'verified'
    return 'pending'


def status(contract_id, *, learner_id, actor_account_id):
    """Authorised status has no token, OTP, learner or organisation payload."""
    with transaction.atomic(using=DB):
        contract, _scope, _email = _locked_contract(contract_id, learner_id, actor_account_id,
            require_invitable=False)
        invitation = current_invitations(contract).order_by('-created_at').first()
        return {'contract_id': str(contract.pk), 'contract_status': contract.status,
                'invitation_id': str(invitation.pk) if invitation else None,
                'invitation_status': invitation_status(invitation) if invitation else 'none'}


def revoke(contract_id, invitation_id, *, learner_id, actor_account_id):
    with transaction.atomic(using=DB):
        contract, _scope, _email = _locked_contract(contract_id, learner_id, actor_account_id,
            require_invitable=False)
        invitation = ContractInvitation.objects.using(DB).select_for_update().get(pk=invitation_id, contract=contract)
        if invitation.revoked_at or invitation.used_at:
            return invitation
        invitation.revoked_at = timezone.now()
        invitation.otp_hash = None
        invitation.otp_expires_at = None
        invitation.save(using=DB, update_fields=['revoked_at', 'otp_hash', 'otp_expires_at'])
        _event(contract, 'invitation_revoked', actor_account_id=actor_account_id,
            details={'invitation_id': str(invitation.pk)})
        return invitation


def _mail(to, message, *, diagnostics=None):
    """Never invoke the existing DEBUG transport fallback that logs token bodies."""
    from django.conf import settings
    details = diagnostics if diagnostics is not None else {}
    def failure(reason, **safe_details):
        details.update(reason=reason, **safe_details)
        logger.warning('Contract email not submitted: reason=%s http_status=%s error_type=%s',
            reason, safe_details.get('http_status'), safe_details.get('error_type'))
        return False
    if getattr(settings, 'CONTRACT_PHASE7_ISOLATED', False):
        return failure('suppressed_in_isolated_development')
    if os.environ.get('CONTRACT_EMAIL_DELIVERY_ENABLED') != '1':
        return failure('delivery_disabled')
    from login import email_azure
    if not email_azure.is_configured():
        return failure('mail_not_configured')
    try:
        sent, detail = email_azure.send_mail(to=to, subject=message[0],
            html_body=message[1], text_body=message[2], save_to_sent=False)
        if sent:
            return True
        status = re.search(r'(?:graph |token request failed \()(\d{3})', str(detail))
        code = re.search(r'"code"\s*:\s*"([A-Za-z0-9_.-]{1,80})"', str(detail))
        return failure('provider_rejected' if status else 'delivery_unconfirmed',
            **({'http_status': int(status.group(1))} if status else {}),
            **({'provider_error_code': code.group(1)} if code else {}))
    except Exception as exc:
        # Do not persist exception strings, token-bearing messages or provider bodies.
        import traceback
        frames = [{'file': os.path.basename(frame.filename), 'line': frame.lineno, 'function': frame.name}
                  for frame in traceback.extract_tb(exc.__traceback__)[-6:]]
        return failure('delivery_unconfirmed', error_type=type(exc).__name__, traceback=frames)


def delivery_state(delivery, attempt, *, now=None):
    """The latest attempt wins; an interrupted send is never reported as delivered."""
    attempted_at = getattr(attempt, 'occurred_at', None)
    delivered_at = getattr(delivery, 'occurred_at', None)
    pending = attempt and (not delivery or attempted_at and delivered_at and attempted_at > delivered_at)
    if pending:
        return 'unconfirmed' if attempted_at and (now or timezone.now()) - attempted_at >= timedelta(minutes=5) else 'queued'
    if delivery:
        return 'sent' if delivery.details.get('sent') else 'unconfirmed' if delivery.details.get('reason') == 'delivery_unconfirmed' else 'retry_available'
    return 'created'


def invitation_message(link, *, resend=False):
    subject = 'Your Contract of Services invitation' if not resend else 'Your renewed Contract of Services invitation'
    text = ('A new secure link has been issued for you to review your Contract of Services.' if resend else
            'You have been invited to review your Contract of Services.')
    text += f'\nOpen your agreement directly using this private link: {link}\nThis link expires in 7 days. Do not forward it.'
    html = ('<p>A secure Contract of Services invitation is ready.</p>'
            f'<p><a href="{escape(link, quote=True)}" rel="noreferrer noopener">Open invitation</a></p>'
            '<p>This private link opens your agreement directly. Do not forward it. The link expires in 7 days.</p>')
    return subject, html, text


def otp_message(code):
    subject = 'Contract of Services verification code'
    text = f'Your Contract of Services verification code is {code}. It expires in 10 minutes.'
    html = f'<p>Your Contract of Services verification code is <strong>{escape(code)}</strong>.</p><p>It expires in 10 minutes.</p>'
    return subject, html, text


def send(contract_id, *, learner_id, actor_account_id, resend=False, request_id=None):
    """Deliver a single invitation; resends rotate the link without revising the contract."""
    started = time.perf_counter()
    _frontend_url()
    with transaction.atomic(using=DB):
        contract, _scope, _email = _locked_contract(contract_id, learner_id, actor_account_id)
        if request_id is not None:
            # A worker lease may expire while an older worker is still alive.
            # The provider-attempt claim, under this lock, remains the final
            # duplicate barrier even for explicit link-regenerating resends.
            prior = ContractEvent.objects.using(DB).filter(contract=contract,
                event_type='invitation_delivery', details__request_id=str(request_id)).order_by('-occurred_at').first()
            claim = ContractEvent.objects.using(DB).filter(contract=contract,
                event_type='invitation_delivery_attempted', details__request_id=str(request_id)).exists()
            if prior or claim:
                return {'delivery': 'sent' if prior and prior.details.get('sent') else 'unconfirmed'}
        active = _active(contract, timezone.now())
        if active:
            delivery = ContractEvent.objects.using(DB).filter(contract=contract,
                event_type='invitation_delivery', details__invitation_id=str(active.pk)).order_by('-occurred_at').first()
            claim = ContractEvent.objects.using(DB).filter(contract=contract,
                event_type='invitation_delivery_attempted', details__invitation_id=str(active.pk)).order_by('-occurred_at').first()
            state = delivery_state(delivery, claim)
            if state in {'queued', 'unconfirmed'}:
                return {'invitation_id': str(active.pk), 'delivery': 'in_progress' if state == 'queued' else state}
            if not resend and delivery and delivery.details.get('sent'):
                return {'invitation_id': str(active.pk), 'delivery': 'sent', 'already_sent': True}
            if delivery and ContractEvent.objects.using(DB).filter(contract=contract,
                    event_type='invitation_delivery_attempted',
                    occurred_at__gte=timezone.now() - timedelta(days=1)).count() >= MAX_INVITATIONS_PER_DAY:
                raise ContractConflict('Invitation rate limit reached.')
        invitation, _token = _issue(contract_id, learner_id, actor_account_id, force=resend)
        link = share_link(invitation.pk, _share_token(invitation))
        _event(contract, 'invitation_delivery_attempted', actor_account_id=actor_account_id,
            details={'invitation_id': str(invitation.pk), 'resend': resend,
                     'recipient': invitation.recipient_email,
                     **({'request_id': str(request_id)} if request_id is not None else {})})
    diagnostics = {}
    prepared_ms = round((time.perf_counter()-started)*1000, 3)
    provider_started = time.perf_counter()
    sent = _mail(invitation.recipient_email, invitation_message(link, resend=resend), diagnostics=diagnostics)
    _event(invitation.contract, 'invitation_delivery', actor_account_id=actor_account_id,
        details={'invitation_id': str(invitation.pk), 'sent': sent, 'resend': resend,
                 'recipient': invitation.recipient_email,
                 **({'request_id': str(request_id)} if request_id is not None else {}),
                 'provider_confirmed_submission': sent,
                 'invitation_preparation_ms': prepared_ms,
                 'provider_submission_ms': round((time.perf_counter()-provider_started)*1000, 3), **diagnostics})
    return {'invitation_id': str(invitation.pk),
            'delivery': 'sent' if sent else 'unconfirmed' if diagnostics.get('reason') == 'delivery_unconfirmed' else 'not_sent',
            'share_link': link if getattr(settings, 'CONTRACT_PHASE7_ISOLATED', False) else None}


def stage_handover(contract, invitation, email, contact_id):
    from learner_api.models import OrganisationContact

    active_email = normalize_email(invitation.recipient_email)
    pending = contract.draft_source.get(PENDING_EMAIL)
    now = timezone.now()
    if email != active_email:
        _frontend_url()
        if OrganisationContact.objects.using(DB).filter(organisation_id=contract.organisation_id,
                contact_email__iexact=email).exclude(pk=contact_id).exists():
            raise ContractConflict('This email address is already assigned to another contact.')
        recent = ContractEvent.objects.using(DB).filter(contract=contract, event_type='representative_handover_started',
            occurred_at__gte=now-timedelta(days=1))
        if recent.count() >= MAX_INVITATIONS_PER_DAY or recent.filter(occurred_at__gte=now-INVITATION_COOLDOWN).exists():
            raise ContractConflict('Please wait before sending another representative invitation.')
    if pending:
        ContractInvitation.objects.using(DB).filter(contract=contract, pk=pending['invitationId'],
            revoked_at__isnull=True).update(revoked_at=now)
        contract.draft_source.pop(PENDING_EMAIL, None)
    if email == active_email:
        return
    target = ContractInvitation.objects.using(DB).create(contract=contract, scope_id=invitation.scope_id,
        recipient_email=email, token_hash=_token_hash(secrets.token_urlsafe(32)), expires_at=now+INVITATION_TTL,
        created_by_account_id=invitation.created_by_account_id)
    contract.draft_source[PENDING_EMAIL] = {'invitationId': str(target.pk), 'contactId': str(contact_id),
                                           'previousEmail': active_email, 'email': email}
    _event(contract, 'representative_handover_started', actor_email=active_email,
           details={'invitation_id': str(target.pk), 'recipient': email})

    def deliver():
        link = share_link(target.pk, _share_token(target))
        diagnostics = {}
        sent = _mail(email, invitation_message(link), diagnostics=diagnostics)
        _event(contract, 'invitation_delivery', details={'invitation_id': str(target.pk),
            'sent': sent, 'recipient': email, **diagnostics})

    transaction.on_commit(deliver, using=DB, robust=True)


def _load_invitation_for_token(invitation_id, token, *, lock=False, read_signed=False, open_handover=False):
    query = ContractInvitation.objects.using(DB)
    try:
        initial = query.get(pk=invitation_id)
    except (ObjectDoesNotExist, ValidationError, ValueError) as exc:
        raise ContractConflict('Contract invitation is invalid.') from exc
    try:
        contract = Contract.objects.using(DB).select_for_update().get(pk=initial.contract_id) if lock else initial.contract
        invitation = query.select_for_update().get(pk=invitation_id, contract=contract) if lock else initial
    except (ObjectDoesNotExist, ValidationError, ValueError) as exc:
        raise ContractConflict('Contract invitation is invalid.') from exc
    signed_read = read_signed and _signed_read_allowed(contract, invitation)
    pending = (contract.draft_source or {}).get(PENDING_EMAIL) or {}
    is_handover = open_handover and pending.get('invitationId') == str(invitation.pk)
    if (invitation.revoked_at or (invitation.used_at and not signed_read) or invitation.email_verified_at or invitation.expires_at <= timezone.now()
            or (not signed_read and contract.status not in {'draft', 'invited', 'ready_to_issue', 'awaiting_employer_signature'})
            or not token or not _valid_link_token(invitation, token)
            or not is_handover and normalize_email(invitation.recipient_email) != normalize_email(
                contract.draft_answers.get('representative', {}).get('email'))):
        raise ContractConflict('Contract invitation is invalid.')
    try:
        scope = ContractScope.objects.using(DB).get(pk=invitation.scope_id, contract=contract, status='active')
        learner = EnrolmentUser.all_learners.using(DB).get(pk=scope.learner_id)
    except (ObjectDoesNotExist, ValidationError, ValueError) as exc:
        raise ContractConflict('Contract invitation is invalid.') from exc
    if learner.organisation_id != contract.organisation_id:
        raise ContractConflict('Contract invitation is invalid.')
    if is_handover:
        from .contact_edits import accept_handover

        accept_handover(contract, invitation, pending)
        ContractInvitation.objects.using(DB).filter(contract=contract, revoked_at__isnull=True,
            used_at__isnull=True).exclude(pk=invitation.pk).update(revoked_at=timezone.now(), otp_hash=None,
                                                                  otp_expires_at=None)
        _event(contract, 'representative_handover_completed', actor_email=invitation.recipient_email,
               details={'invitation_id': str(invitation.pk), 'previous_email': pending['previousEmail']})
    return contract, invitation


def has_direct_link_access(invitation):
    """A link session is recorded against the current token generation only."""
    return ContractEvent.objects.using(DB).filter(
        contract_id=invitation.contract_id, event_type='direct_link_access',
        details__invitation_id=str(invitation.pk),
        details__generation=invitation.token_hash).exists()


def open_direct_link(invitation_id, *, token):
    """Exchange a fragment-only bearer link for a short, scoped HttpOnly session."""
    with transaction.atomic(using=DB):
        contract, invitation = _load_invitation_for_token(invitation_id, token, lock=True, read_signed=True,
                                                         open_handover=True)
        recent = ContractEvent.objects.using(DB).filter(
            contract=contract, event_type='direct_link_access',
            details__invitation_id=str(invitation.pk),
            occurred_at__gte=timezone.now() - timedelta(minutes=1))
        if recent.count() >= 20:
            raise ContractConflict('Please wait before reopening this invitation.')
        session_id = secrets.token_urlsafe(24)
        _event(contract, 'direct_link_access', actor_email=invitation.recipient_email,
            details={'invitation_id': str(invitation.pk), 'generation': invitation.token_hash,
                     'issue_id': str(contract.current_issue_id) if contract.current_issue_id else None,
                     'contract_revision': contract.revision})
        payload = {'invitation': str(invitation.pk), 'contract': str(contract.pk),
                   'generation': invitation.token_hash, 'access': 'link', 'session_id': session_id,
                   'started_at': int(time.time())}
    return signing.dumps(payload, salt=SESSION_SALT, compress=True)


def request_otp(invitation_id, *, token):
    """Always deliver to the stored recipient; caller cannot choose an address."""
    with transaction.atomic(using=DB):
        contract, invitation = _load_invitation_for_token(invitation_id, token, lock=True)
        now = timezone.now()
        recent = ContractEvent.objects.using(DB).filter(contract=contract, event_type='otp_requested',
            details__invitation_id=str(invitation.pk), occurred_at__gte=now - timedelta(hours=1))
        if recent.count() >= MAX_OTPS_PER_HOUR or recent.filter(occurred_at__gte=now - OTP_COOLDOWN).exists():
            raise ContractConflict('Please wait before requesting another verification code.')
        code = (settings.CONTRACT_PHASE7_TEST_OTP if getattr(settings, 'CONTRACT_PHASE7_ISOLATED', False)
                else f'{secrets.randbelow(1000000):06d}')
        invitation.otp_hash = _otp_hash(invitation.pk, code)
        invitation.otp_expires_at = now + OTP_TTL
        invitation.otp_attempts = 0
        invitation.email_verified_at = None
        invitation.save(using=DB, update_fields=['otp_hash', 'otp_expires_at', 'otp_attempts', 'email_verified_at'])
        _event(contract, 'otp_requested', actor_email=invitation.recipient_email,
            details={'invitation_id': str(invitation.pk)})
        email = invitation.recipient_email
    sent = _mail(email, otp_message(code))
    _event(contract, 'otp_delivery', actor_email=email,
        details={'invitation_id': str(invitation_id), 'sent': sent})
    return {'delivery': 'sent' if sent else 'retry_available'}


def request_resume_otp(invitation_id):
    """Reverify an already opened invitation by its stored email, never by a new address.

    The spent link token stays unusable. An invitation ID alone grants no draft
    access; the fresh email challenge and normal attempt limits still apply.
    """
    with transaction.atomic(using=DB):
        try:
            initial = ContractInvitation.objects.using(DB).get(pk=invitation_id)
            contract = Contract.objects.using(DB).select_for_update().get(pk=initial.contract_id)
            invitation = ContractInvitation.objects.using(DB).select_for_update().get(pk=invitation_id, contract=contract)
        except (ObjectDoesNotExist, ValidationError, ValueError) as exc:
            raise ContractConflict('Contract invitation is invalid.') from exc
        now = timezone.now()
        previously_verified = ContractEvent.objects.using(DB).filter(contract=contract,
            event_type='otp_verified', details__invitation_id=str(invitation.pk)).exists()
        if (not previously_verified or invitation.revoked_at
                or (not _signed_read_allowed(contract, invitation) and (invitation.used_at or contract.status not in {'draft', 'invited', 'ready_to_issue', 'awaiting_employer_signature'}))
                or invitation.expires_at <= now
                or normalize_email(invitation.recipient_email) != normalize_email(contract.draft_answers.get('representative', {}).get('email'))):
            raise ContractConflict('Contract invitation is invalid.')
        try:
            scope = ContractScope.objects.using(DB).get(pk=invitation.scope_id, contract=contract, status='active')
            learner = EnrolmentUser.all_learners.using(DB).get(pk=scope.learner_id)
        except (ObjectDoesNotExist, ValidationError, ValueError) as exc:
            raise ContractConflict('Contract invitation is invalid.') from exc
        if learner.organisation_id != contract.organisation_id:
            raise ContractConflict('Contract invitation is invalid.')
        recent = ContractEvent.objects.using(DB).filter(contract=contract, event_type='otp_requested',
            details__invitation_id=str(invitation.pk), occurred_at__gte=now - timedelta(hours=1))
        if recent.count() >= MAX_OTPS_PER_HOUR or recent.filter(occurred_at__gte=now - OTP_COOLDOWN).exists():
            raise ContractConflict('Please wait before requesting another verification code.')
        code = (settings.CONTRACT_PHASE7_TEST_OTP if getattr(settings, 'CONTRACT_PHASE7_ISOLATED', False)
                else f'{secrets.randbelow(1000000):06d}')
        invitation.otp_hash = _otp_hash(invitation.pk, code)
        invitation.otp_expires_at = now + OTP_TTL
        invitation.otp_attempts = 0
        invitation.email_verified_at = None
        invitation.save(using=DB, update_fields=['otp_hash', 'otp_expires_at', 'otp_attempts', 'email_verified_at'])
        _event(contract, 'otp_requested', actor_email=invitation.recipient_email,
            details={'invitation_id': str(invitation.pk), 'resume': True})
        email = invitation.recipient_email
    sent = _mail(email, otp_message(code))
    _event(contract, 'otp_delivery', actor_email=email,
        details={'invitation_id': str(invitation_id), 'sent': sent, 'resume': True})
    return {'delivery': 'sent' if sent else 'retry_available'}


def verify_otp(invitation_id, *, token, code):
    """Consume the OTP and link token atomically; return a short-lived session."""
    with transaction.atomic(using=DB):
        contract, invitation = _load_invitation_for_token(invitation_id, token, lock=True)
        now = timezone.now()
        if (not isinstance(code, str) or len(code) != 6 or not code.isascii() or not code.isdigit()
                or invitation.otp_attempts >= MAX_OTP_ATTEMPTS or not invitation.otp_hash
                or not invitation.otp_expires_at or invitation.otp_expires_at <= now):
            raise ContractConflict('Verification code is invalid or expired.')
        invitation.otp_attempts += 1
        valid = hmac.compare_digest(invitation.otp_hash, _otp_hash(invitation.pk, code))
        if valid:
            invitation.email_verified_at = now
            invitation.otp_hash = None
            invitation.otp_expires_at = None
            invitation.token_hash = _token_hash(secrets.token_urlsafe(32))
        invitation.save(using=DB, update_fields=['otp_attempts', 'email_verified_at', 'otp_hash',
            'otp_expires_at', 'token_hash'] if valid else ['otp_attempts'])
        _event(contract, 'otp_verified' if valid else 'otp_rejected', actor_email=invitation.recipient_email,
            details={'invitation_id': str(invitation.pk)})
        payload = {'invitation': str(invitation.pk), 'contract': str(contract.pk),
            'verified_at': now.isoformat(), 'generation': invitation.token_hash} if valid else None
    if not valid:
        raise ContractConflict('Verification code is invalid or expired.')
    return signing.dumps(payload, salt=SESSION_SALT, compress=True)


def verify_resume_otp(invitation_id, *, code):
    """A second email challenge restores access without reviving the old link."""
    with transaction.atomic(using=DB):
        try:
            initial = ContractInvitation.objects.using(DB).get(pk=invitation_id)
            contract = Contract.objects.using(DB).select_for_update().get(pk=initial.contract_id)
            invitation = ContractInvitation.objects.using(DB).select_for_update().get(pk=invitation_id, contract=contract)
        except (ObjectDoesNotExist, ValidationError, ValueError) as exc:
            raise ContractConflict('Contract invitation is invalid.') from exc
        now = timezone.now()
        if (not ContractEvent.objects.using(DB).filter(contract=contract, event_type='otp_verified',
                    details__invitation_id=str(invitation.pk)).exists()
                or invitation.revoked_at or invitation.expires_at <= now
                or (not _signed_read_allowed(contract, invitation) and (invitation.used_at or contract.status not in {'draft', 'invited', 'ready_to_issue', 'awaiting_employer_signature'}))
                or normalize_email(invitation.recipient_email) != normalize_email(contract.draft_answers.get('representative', {}).get('email'))):
            raise ContractConflict('Contract invitation is invalid.')
        try:
            scope = ContractScope.objects.using(DB).get(pk=invitation.scope_id, contract=contract, status='active')
            learner = EnrolmentUser.all_learners.using(DB).get(pk=scope.learner_id)
        except (ObjectDoesNotExist, ValidationError, ValueError) as exc:
            raise ContractConflict('Contract invitation is invalid.') from exc
        if learner.organisation_id != contract.organisation_id:
            raise ContractConflict('Contract invitation is invalid.')
        if (not isinstance(code, str) or len(code) != 6 or not code.isascii() or not code.isdigit()
                or invitation.otp_attempts >= MAX_OTP_ATTEMPTS or not invitation.otp_hash
                or not invitation.otp_expires_at or invitation.otp_expires_at <= now):
            raise ContractConflict('Verification code is invalid or expired.')
        invitation.otp_attempts += 1
        valid = hmac.compare_digest(invitation.otp_hash, _otp_hash(invitation.pk, code))
        if valid:
            invitation.email_verified_at = now
            invitation.otp_hash = None
            invitation.otp_expires_at = None
            invitation.token_hash = _token_hash(secrets.token_urlsafe(32))
        invitation.save(using=DB, update_fields=['otp_attempts', 'email_verified_at', 'otp_hash',
            'otp_expires_at', 'token_hash'] if valid else ['otp_attempts'])
        _event(contract, 'otp_verified' if valid else 'otp_rejected', actor_email=invitation.recipient_email,
            details={'invitation_id': str(invitation.pk), 'resume': True})
        payload = {'invitation': str(invitation.pk), 'contract': str(contract.pk),
            'verified_at': now.isoformat(), 'generation': invitation.token_hash} if valid else None
    if not valid:
        raise ContractConflict('Verification code is invalid or expired.')
    return signing.dumps(payload, salt=SESSION_SALT, compress=True)


def _signed_read_allowed(contract, invitation):
    """A consumed invitation grants document reading only, never another write."""
    from .models import ContractSignature
    return (contract.status in {'awaiting_provider_signature', 'completed'}
        and bool(invitation.used_at) and bool(contract.current_issue_id)
        and ContractSignature.objects.using(DB).filter(contract=contract,
            issue_id=contract.current_issue_id, signer_party='employer_representative',
            verified_email=normalize_email(invitation.recipient_email)).exists())


def session_payload(session_token):
    try:
        payload = signing.loads(session_token, salt=SESSION_SALT, max_age=SESSION_SECONDS)
    except (signing.BadSignature, TypeError) as exc:
        raise ContractConflict('Verified contract session is invalid or expired.') from exc
    if payload.get('access') == 'link' and 'started_at' in payload:
        started_at = payload['started_at']
        if type(started_at) is not int or time.time() >= started_at + DIRECT_SESSION_MAX_SECONDS:
            raise ContractConflict('Verified contract session is invalid or expired.')
    return payload


def renew_direct_session(session_token):
    """Refresh an authorised request's idle window while keeping its original session ID and deadline."""
    try:
        payload = session_payload(session_token)
    except ContractConflict:
        return None
    if payload.get('access') != 'link' or 'started_at' not in payload:
        return None
    remaining = payload['started_at'] + DIRECT_SESSION_MAX_SECONDS - int(time.time())
    if remaining > 0:
        return signing.dumps(payload, salt=SESSION_SALT, compress=True), min(SESSION_SECONDS, remaining)
    return None


def _verified_context(session_token, *, contract_id=None, lock=False, read_signed=False):
    payload = session_payload(session_token)
    if contract_id is not None and str(contract_id) != payload.get('contract'):
        raise ContractConflict('Verified contract session does not cover this contract.')
    query = Contract.objects.using(DB)
    try:
        contract = query.select_for_update().get(pk=payload.get('contract')) if lock else query.get(pk=payload.get('contract'))
        query = ContractInvitation.objects.using(DB)
        invitation = (query.select_for_update() if lock else query).get(pk=payload.get('invitation'), contract=contract)
    except (ObjectDoesNotExist, ValidationError, ValueError) as exc:
        raise ContractConflict('Verified contract session is no longer valid.') from exc
    signed_read = read_signed and not lock and _signed_read_allowed(contract, invitation)
    direct = payload.get('access') == 'link' and isinstance(payload.get('session_id'), str)
    if direct:
        direct = (has_direct_link_access(invitation) and not ContractEvent.objects.using(DB).filter(
            contract=contract, event_type='direct_link_session_ended',
            details__session_id=payload['session_id']).exists())
    else:
        direct = bool(invitation.email_verified_at and invitation.email_verified_at.isoformat() == payload.get('verified_at'))
    if ((not signed_read and (contract.status not in {'draft', 'invited', 'ready_to_issue', 'awaiting_employer_signature'} or invitation.used_at))
            or invitation.revoked_at or invitation.expires_at <= timezone.now()
            or not direct
            or invitation.token_hash != payload.get('generation')
            or normalize_email(invitation.recipient_email) != normalize_email(contract.draft_answers.get('representative', {}).get('email'))):
        raise ContractConflict('Verified contract session is no longer valid.')
    try:
        scope = ContractScope.objects.using(DB).get(pk=invitation.scope_id, contract=contract, status='active')
        learner = EnrolmentUser.all_learners.using(DB).only('id', 'organisation_id').get(pk=scope.learner_id)
    except (ObjectDoesNotExist, ValidationError, ValueError) as exc:
        raise ContractConflict('Verified contract session is no longer valid.') from exc
    if learner.organisation_id != contract.organisation_id:
        raise ContractConflict('Verified contract session is no longer valid.')
    return contract, invitation


def verified_draft(session_token):
    """Only the contract covered by the verified invitation is returned."""
    contract, _invitation = _verified_context(session_token)
    return {'contract_id': str(contract.pk), 'revision': contract.revision,
            'answers': contract.draft_answers, 'source': contract.draft_source}


def save_verified_draft(session_token, contract_id, patch, *, expected_revision, progress=None,
                        advance_from=None, commit_contacts=False, confirm_current_section=False,
                        return_contract=False):
    """Lock and recheck session before any draft write, including revocation."""
    with transaction.atomic(using=DB):
        contract, invitation = _verified_context(session_token, contract_id=contract_id, lock=True)
        from .services import record_terms_acceptance, save_draft, save_representative_progress
        if contract.status not in {'draft', 'invited', 'ready_to_issue', 'awaiting_employer_signature'}:
            raise ContractConflict('Signed contracts cannot be edited.')
        if contract.revision != expected_revision:
            raise ContractConflict('Contract draft has changed; reload before saving.')
        if not isinstance(patch, dict):
            raise ValueError('Provide contract answers.')
        if confirm_current_section and advance_from is None:
            raise ValueError('A section can only be confirmed while continuing.')
        patch = deepcopy(patch)
        declarations = patch.get('declarations')
        acceptance = declarations.pop('terms_accepted', None) if isinstance(declarations, dict) else None
        if acceptance is not None and type(acceptance) is not bool:
            raise ValueError('Terms acceptance must be a boolean.')
        if declarations == {}:
            patch.pop('declarations')
        result = save_draft(contract.pk, patch, expected_revision=expected_revision,
                            stage_contacts=True) if patch else contract
        if acceptance is True:
            result = record_terms_acceptance(contract.pk, invitation_id=invitation.pk,
                                             expected_revision=result.revision)
        elif acceptance is False:
            result = save_draft(contract.pk, {'declarations': {'terms_accepted': False}},
                                expected_revision=result.revision)
        if commit_contacts or advance_from is not None:
            from .contact_edits import commit

            result = commit(result, invitation)
        if advance_from is not None:
            from .services import _contract_layout, _missing_section_confirmations, confirm_section
            from .domain import issuance_missing
            layout = [row for row in _contract_layout(result) if row.get('visible', True)]
            if (type(advance_from) is not int or not 0 <= advance_from < len(layout)
                    or not isinstance(progress, dict) or progress.get('lastSection') != advance_from + 1):
                raise ValueError('Provide the current section and next section progress.')
            section = layout[advance_from]
            paths = {item['path'] for item in section['fields']}
            if 'organisation.postcode' in paths:
                from .input_rules import validate_input

                postcode = result.draft_answers.get('organisation', {}).get('postcode')
                if postcode in (None, ''):
                    raise ValueError('organisation.postcode: Please complete this field.')
                validate_input('organisation.postcode', postcode)
            missing = issuance_missing(result.draft_answers, verified_email=True, form_layout=layout)
            if any(item == f'{path}_missing' for item in missing for path in paths):
                raise ValueError('Complete and confirm this section before continuing.')
            if confirm_current_section and not (result.draft_source.get('section_confirmations') or {}).get(section['key']):
                result = confirm_section(result.pk, section['key'], expected_revision=result.revision)
            if f'{section["key"]}_section_confirmation' in _missing_section_confirmations(result):
                raise ValueError('Complete and confirm this section before continuing.')
        if progress is not None and not result.current_issue_id:
            result = save_representative_progress(contract.pk, progress,
                                                  expected_revision=result.revision)
        _event(contract, 'verified_draft_saved', actor_email=invitation.recipient_email,
            details={'invitation_id': str(invitation.pk), 'revision': result.revision})
        return result if return_contract else {'contract_id': str(contract.pk), 'revision': result.revision}
