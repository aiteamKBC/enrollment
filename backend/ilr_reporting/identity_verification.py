"""Learner-wide ID decisions sourced from the existing append-only ILR audit log.

ID verification is administrative evidence, not an ILR XML field. No document
presence or sealed reporting snapshot implies a verified decision.
"""
from datetime import date

from django.db import transaction
from django.utils import timezone

from programme_suitability.learner_ilr_models import IlrLearnerEpisode, IlrLearnerEvent
from programme_suitability.phase4b_models import IlrReportingAuditEvent
from .phase4b_service import Phase4bError, _lock


EVENT_TYPE = 'identity_verification_decision'


def episode_identity(learner_id):
    event = IlrLearnerEvent.objects.filter(episode__learner_id=learner_id, event_type=EVENT_TYPE).order_by('-occurred_at', '-id').first()
    if not event:
        return {'verified': False, 'verification_date': None, 'details': '', 'changed_by': None, 'changed_at': None}
    return {**event.after, 'changed_by': event.actor, 'changed_at': event.occurred_at.isoformat()}


def current_identity_verification(profile):
    event = (IlrReportingAuditEvent.objects.filter(
        provider_id=profile.provider_id, profile__learner_id=profile.learner_id,
        event_type=EVENT_TYPE,
    ).order_by('-occurred_at', '-id').first())
    if event is None:
        return episode_identity(profile.learner_id)
    values = event.metadata
    return {'verified': values['verified'],
            'verification_date': values['verification_date'],
            'details': values['details'], 'changed_by': event.actor,
            'changed_at': event.occurred_at.isoformat()}


@transaction.atomic(using='default')
def save_identity_verification(profile, *, values, actor, reason, learner_id=None, year=None):
    if set(values) != {'verified', 'verification_date', 'details'}:
        raise Phase4bError('fields', 'Provide ID verified, verification date and details', 400)
    verified, date_text, details = (values['verified'], values['verification_date'], values['details'])
    if type(verified) is not bool or not isinstance(details, str) or len(details) > 4000:
        raise Phase4bError('verification', 'Invalid ID verification values', 400)
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
        raise Phase4bError('reason', 'A concise decision reason is required', 400)
    if verified:
        if not isinstance(date_text, str):
            raise Phase4bError('verification_date', 'A verification date is required', 400)
        try:
            checked_date = date.fromisoformat(date_text)
        except ValueError as exc:
            raise Phase4bError('verification_date', 'Use a valid verification date', 400) from exc
        if checked_date.isoformat() != date_text or checked_date > timezone.localdate():
            raise Phase4bError('verification_date', 'Verification date must be today or earlier', 400)
        if not details.strip():
            raise Phase4bError('details', 'Describe the identity check before marking it verified', 400)
    elif date_text is not None:
        raise Phase4bError('verification_date', 'Clear the verification date when unchecking ID verified', 400)
    if not actor:
        raise Phase4bError('actor', 'An authenticated administrator is required', 403)

    if profile is None:
        episode = IlrLearnerEpisode.objects.select_for_update().get(
            learner_id=learner_id, collection_year=year, status='draft')
        before = episode_identity(learner_id)
        after = {'verified': verified, 'verification_date': date_text, 'details': details.strip()}
        if any(before[key] != after[key] for key in after):
            IlrLearnerEvent.objects.create(episode=episode, event_type=EVENT_TYPE, actor=actor,
                reason=reason.strip(), episode_revision=episode.revision, before=before, after=after)
        return episode_identity(learner_id)

    # The existing provider/learner advisory lock serializes decisions across years.
    _lock(profile.learner_id, profile.provider_id)
    before = current_identity_verification(profile)
    after = {'verified': verified, 'verification_date': date_text, 'details': details.strip()}
    if all(before[key] == after[key] for key in after):
        return before
    IlrReportingAuditEvent.objects.create(
        provider_id=profile.provider_id, profile=profile, event_type=EVENT_TYPE,
        actor=actor, reason=reason.strip(), metadata=after,
    )
    return current_identity_verification(profile)
