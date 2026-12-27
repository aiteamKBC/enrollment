"""Skills Coach provenance over the existing learner contact projections.

Only a verified allocation ledger row supplies a group default. A missing
assignment row protects historical name/email data from automatic adoption.
"""
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import DatabaseError, connections, transaction
from django.db.models import Q
from django.utils import timezone

from coach_api.models import CoachCalendarEvent
from programme_suitability.catalog_models import CatalogGroup
from programme_suitability.models import (Assessment, CoachDirectoryConfiguration,
                                          CohortGroupAllocation, ExternalFirstSessionBooking,
                                          LearnerCoachAssignment)

from .models import EnrolmentUser, LearnerProfile, StaffUser
from .skills_coach_eligibility import issue as coach_issue


def _group(learner_id, *, using='default'):
    allocation = CohortGroupAllocation.objects.using(using).select_related('pool').filter(
        learner_id=learner_id, status='assigned').first()
    if not allocation or not allocation.group_id:
        return None
    try:
        identity = UUID(allocation.group_id)
    except (ValueError, TypeError):
        identity = None
    candidates = CatalogGroup.objects.using(using).select_related('cohort', 'local_skills_coach')
    group = (candidates.filter(pk=identity).first() if identity else None)
    if group is None:
        group = candidates.filter(external_id=allocation.group_id).first()
    if (group is None or allocation.pool.cohort_id not in
            {str(group.cohort_id), group.cohort.external_id}):
        return None
    return group


def _staff_details(staff):
    if staff is None:
        return None
    return {'staffUuid': str(staff.uuid), 'name': str(staff.username or '').strip(),
            'email': str(staff.email or '').strip()}


def booking_configuration(staff, *, using='default'):
    """Configuration readiness only; a configured mailbox is not Graph proof."""
    result = {'status': 'incomplete', 'internalEnabled': False,
              'mailbox': '', 'connectivity': 'not_verified', 'externalUrl': ''}
    if staff is None:
        return result
    result['mailbox'] = str(staff.email or '').strip()
    config = CoachDirectoryConfiguration.objects.using(using).filter(staff_id=staff.uuid).first()
    if config is None:
        return result
    result['externalUrl'] = _directory_first_session_link(config, using=using)
    result['internalEnabled'] = config.internal_first_session_enabled
    if not config.internal_first_session_enabled:
        result['status'] = 'disabled'
    elif not coach_issue(staff, using=using):
        result['status'] = 'ready'
    return result


def _directory_first_session_link(config, *, using='default'):
    from urllib.parse import urlsplit
    try:
        with connections[using].cursor() as cursor:
            cursor.execute('SELECT links FROM login.coach_directory WHERE id=%s', [config.directory_id])
            found = cursor.fetchone()
    except DatabaseError:
        return ''
    if not found:
        return ''
    import json
    try:
        links = found[0] if isinstance(found[0], dict) else json.loads(found[0] or '{}')
    except (TypeError, ValueError):
        return ''
    if not isinstance(links, dict):
        return ''
    url = str(links.get('first_session') or '').strip()
    try:
        parsed = urlsplit(url)
    except ValueError:
        return ''
    return url if parsed.scheme == 'https' and parsed.hostname and not parsed.username and not parsed.password else ''


def effective(source, *, using='default'):
    """Read current assignment without changing historical records or bookings."""
    group = _group(source.pk, using=using) if getattr(source, 'pk', None) else None
    default = group.local_skills_coach if group else None
    state = LearnerCoachAssignment.objects.using(using).select_related('staff', 'group').filter(
        learner_id=source.pk).first() if getattr(source, 'pk', None) else None
    if state:
        staff = state.staff if state.mode != LearnerCoachAssignment.MODE_UNASSIGNED else None
        coach = _staff_details(staff)
        mode = state.mode
        name, email = ((coach['name'], coach['email']) if coach else ('', ''))
        mapping = 'verified'
    else:
        from .coach_assignment import source_coach
        contact = source_coach(source) or {'coach_name': '', 'coach_email': ''}
        name, email = contact['coach_name'], contact['coach_email']
        staff = None
        matches = list(StaffUser.objects.using(using).filter(email__iexact=email)[:2]) if email else []
        if len(matches) == 1 and (not name or matches[0].username.casefold() == name.casefold()):
            staff = matches[0]
            mapping = 'unambiguous'
        else:
            mapping = 'ambiguous' if len(matches) > 1 else 'unresolved' if name or email else 'none'
        mode = 'legacy' if name or email else 'unassigned'
    selection_group = state.group if state and state.mode == LearnerCoachAssignment.MODE_PROVISIONAL else None
    issue = ''
    if not state and not staff and getattr(source, 'pk', None):
        review = Assessment.objects.using(using).filter(learner_id=source.pk).values_list('review', flat=True).first() or {}
        issue = (review.get('provisionalCoachSelection') or {}).get('issue') or ''
    mismatch = bool(group and default and staff and default.uuid != staff.uuid)
    return {'source': mode, 'staffUuid': str(staff.uuid) if staff else None,
            'coachName': name, 'coachEmail': email,
            'groupDefault': _staff_details(default),
            'groupName': group.name if group else '',
            'selectionGroupName': selection_group.name if selection_group else '',
            'assignmentIssue': issue,
            'groupCoachMismatch': mismatch,
            'mappingStatus': mapping,
            'bookingReviewRequired': bool(state and state.booking_review_required),
            'booking': booking_configuration(staff, using=using)}


def first_session_coach(source, *, using='default'):
    """Resolve a booking owner only from an explicit or verified assignment.

    A cohort or proposed group is not a confirmed placement. In particular,
    G1's default coach cannot silently become an unallocated learner's coach.
    """
    assignment = effective(source, using=using)
    if assignment['source'] not in {'individual', 'inherit', 'provisional'} or not assignment['staffUuid']:
        return None, 'Assign an eligible Skills Coach before booking the First Learning Session.'
    if assignment['bookingReviewRequired']:
        return None, 'The Skills Coach for an existing booking needs staff review.'
    staff = StaffUser.objects.using(using).filter(uuid=assignment['staffUuid']).first()
    problem = coach_issue(staff, using=using)
    if problem:
        return None, f'The assigned Skills Coach is unavailable: {problem}.'
    # A public Bookings service owns its own reservation and invitation. Do not
    # offer the internal Graph writer for the same First Learning Session.
    _external_staff, external_url = external_first_session(source, using=using)
    if external_url:
        return None, 'Use the assigned Skills Coach’s Microsoft Bookings page.'
    if assignment['booking']['status'] != 'ready':
        return None, 'Enable internal First Learning Session booking in Coach Directory.'
    return staff, ''


def external_first_session(source, *, using='default'):
    """Return the linked coach and public Bookings link for a verified assignment.

    A public link is a handoff to Microsoft, never evidence of an appointment.
    Internal booking remains a separate mode so the application cannot create
    a competing calendar event when Bookings owns the reservation.
    """
    assignment = effective(source, using=using)
    if assignment['source'] not in {'individual', 'inherit', 'provisional'} or not assignment['staffUuid']:
        return None, ''
    if assignment['bookingReviewRequired']:
        return None, ''
    staff = StaffUser.objects.using(using).filter(uuid=assignment['staffUuid']).first()
    if coach_issue(staff, using=using):
        return None, ''
    config = CoachDirectoryConfiguration.objects.using(using).filter(staff_id=staff.uuid).first()
    if config is None:
        return staff, ''
    return staff, assignment['booking']['externalUrl']


def _has_booking(source, *, using='default'):
    if ExternalFirstSessionBooking.objects.using(using).filter(
            learner_id=source.pk, status__in=['confirmed', 'review_required']).exclude(
                appointment_id='').exists():
        return True
    profile_ids = list(LearnerProfile.objects.using(using).filter(
        enrolment_id=source.pk).values_list('pk', flat=True))
    associated = Q(learner_id__in=[source.pk, *profile_ids])
    if source.email:
        associated |= Q(learner_email__iexact=source.email)
    return CoachCalendarEvent.objects.using(using).filter(associated).exclude(
        status=CoachCalendarEvent.STATUS_CANCELLED).exists()


def _project(source, staff, *, using='default'):
    from .learner_dates import save_enrolment_fields
    name = str(staff.username or '').strip() if staff else ''
    email = str(staff.email or '').strip() if staff else ''
    if (str(source.coach_name or '').strip(), str(source.coach_email or '').strip()) == (name, email):
        return None
    source.coach_name, source.coach_email = name, email
    return save_enrolment_fields(source, {'coach_name': name, 'coach_email': email}, using=using)


def _history(state, *, actor, previous, group, staff, reason):
    state.revision += 1
    state.history = [*state.history, {'revision': state.revision, 'actor': str(actor),
        'before': previous, 'after': str(staff.uuid) if staff else None,
        'group': str(group.pk) if group else None, 'reason': reason,
        'at': timezone.now().isoformat()}]


def _inherit_locked(source, group, *, actor, using='default'):
    state = LearnerCoachAssignment.objects.using(using).select_for_update().filter(
        learner_id=source.pk).first()
    if state is None:
        if group is None:
            return None
        # Historical nonblank values are not proof of inheritance, even when
        # they happen to equal the current group default.
        if source.coach_name or source.coach_email:
            return None
        state = LearnerCoachAssignment.objects.using(using).create(
            learner_id=source.pk, mode=LearnerCoachAssignment.MODE_INHERIT,
            staff=None, group=group,
            history=[{'revision': 1, 'actor': str(actor), 'before': None,
                      'after': None, 'group': str(group.pk) if group else None,
                      'reason': 'allocation', 'at': timezone.now().isoformat()}])
    if state.mode != LearnerCoachAssignment.MODE_INHERIT:
        return state
    candidate = group.local_skills_coach if group else None
    staff = candidate if candidate and not coach_issue(candidate, using=using) else None
    if state.staff_id != (staff.uuid if staff else None) and _has_booking(source, using=using):
        state.booking_review_required = True
        state.save(using=using, update_fields=['booking_review_required', 'updated_at'])
        return state
    previous = str(state.staff_id) if state.staff_id else None
    changed = state.staff_id != (staff.uuid if staff else None) or state.group_id != (group.pk if group else None)
    if changed:
        state.staff, state.group, state.booking_review_required = staff, group, False
        _history(state, actor=actor, previous=previous, group=group, staff=staff,
                 reason='group_default')
        state.save(using=using)
    elif state.booking_review_required:
        state.booking_review_required = False
        state.save(using=using, update_fields=['booking_review_required', 'updated_at'])
    _project(source, staff, using=using)
    return state


def sync_after_allocation(source, group, *, actor, using='default'):
    """Called by the existing allocation transaction after a verified placement."""
    state = LearnerCoachAssignment.objects.using(using).select_for_update().filter(learner_id=source.pk).first()
    if state and state.mode == LearnerCoachAssignment.MODE_PROVISIONAL:
        # Keep the organiser chosen before final placement. effective() exposes
        # any mismatch with the confirmed group's default for Admin review.
        return state
    return _inherit_locked(source, group, actor=actor, using=using)


def sync_group_change(group, *, actor, using='default'):
    """Refresh only proven inheritors; never bulk-adopt old learner contacts."""
    ids = list(CohortGroupAllocation.objects.using(using).filter(
        status='assigned', group_id__in=[str(group.pk), group.external_id or str(group.pk)],
        pool__cohort_id__in=[str(group.cohort_id), group.cohort.external_id or str(group.cohort_id)],
    ).values_list('learner_id', flat=True))
    inheritors = LearnerCoachAssignment.objects.using(using).filter(
        learner_id__in=ids, mode=LearnerCoachAssignment.MODE_INHERIT,
    ).values_list('learner_id', flat=True)
    for source in EnrolmentUser.all_learners.using(using).select_for_update().filter(pk__in=inheritors).order_by('pk'):
        _inherit_locked(source, group, actor=actor, using=using)


def assign_provisional_after_submission(source, cohort, row, *, actor, using='default'):
    """Choose a coach once at Finish, using the allocation service's seat view.

    The caller holds the learner and cohort pool locks in the Finish transaction.
    This method locks groups in stable order, so concurrent submissions in the
    same cohort serialize before counting pending provisional choices.
    """
    from programme_suitability.allocation_service import _groups, group_availability

    existing = LearnerCoachAssignment.objects.using(using).select_for_update().filter(
        learner_id=source.pk).first()
    if existing or source.coach_name or source.coach_email:
        return existing  # Explicit overrides and historical contacts are protected.
    if (_has_booking(source, using=using) or
            ExternalFirstSessionBooking.objects.using(using).filter(learner_id=source.pk).exists()):
        return None
    ids = [group.pk for group in _groups(cohort, using=using)]
    # PostgreSQL cannot lock the nullable coach side of select_related's outer
    # join. Lock the groups only; coach records are read separately below.
    groups = list(CatalogGroup.objects.using(using).select_for_update().filter(
        pk__in=ids).order_by('pk'))
    eligible = [(group, group.local_skills_coach) for group in groups
                if not group.archived_at
                and str(group.source_status or '').casefold() not in {'cancelled', 'deleted', 'archived', 'inactive'}
                and group.local_skills_coach
                and not coach_issue(group.local_skills_coach, using=using)]
    distinct = {staff.uuid for _, staff in eligible}
    candidate = None
    selection_group = None
    issue = ''
    if len(distinct) == 1:
        candidate = eligible[0][1]
    elif len(distinct) > 1:
        available = []
        for group, staff in eligible:
            capacity = group_availability(group, using=using)
            if capacity['status'] != 'Available' or capacity['confirmedLearners'] is None:
                continue
            pending = LearnerCoachAssignment.objects.using(using).filter(
                mode=LearnerCoachAssignment.MODE_PROVISIONAL, group=group).count()
            available.append((capacity['confirmedLearners'], pending, str(group.pk), group, staff))
        if available:
            _, _, _, selection_group, candidate = min(available, key=lambda item: item[:3])
        else:
            issue = 'No coach-bearing group has verified available capacity. Review group settings and allocation data.'
    else:
        issue = 'No eligible Skills Coach is configured for this programme cohort. Assign one in Staff Management and Programme Structure, or set an individual coach.'
    row.review = {**(row.review or {}), 'provisionalCoachSelection': {
        'status': 'assigned' if candidate else 'unassigned', 'source': 'cohort_load_balance',
        'cohortId': str(cohort.pk), 'staffUuid': str(candidate.uuid) if candidate else None,
        'selectionGroupId': str(selection_group.pk) if selection_group else None,
        'issue': issue, 'at': timezone.now().isoformat()}}
    row.save(using=using, update_fields=['review'])
    if not candidate:
        return None
    state = LearnerCoachAssignment.objects.using(using).create(
        learner_id=source.pk, mode=LearnerCoachAssignment.MODE_PROVISIONAL,
        staff=candidate, group=selection_group, revision=1,
        history=[{'revision': 1, 'actor': str(actor), 'before': None,
                  'after': str(candidate.uuid), 'group': str(selection_group.pk) if selection_group else None,
                  'cohort': str(cohort.pk), 'reason': 'cohort_load_balance',
                  'at': timezone.now().isoformat()}])
    _project(source, candidate, using=using)
    return state


def set_assignment(learner_id, *, mode, staff_uuid=None, actor='staff', using='enrolment'):
    with transaction.atomic(using=using):
        return _set_assignment_locked(learner_id, mode=mode, staff_uuid=staff_uuid,
                                      actor=actor, using=using)


def _set_assignment_locked(learner_id, *, mode, staff_uuid, actor, using):
    if mode not in {LearnerCoachAssignment.MODE_INHERIT,
                    LearnerCoachAssignment.MODE_INDIVIDUAL,
                    LearnerCoachAssignment.MODE_UNASSIGNED}:
        raise ValidationError('Choose group inheritance, an individual coach, or unassigned.')
    source = EnrolmentUser.all_learners.using(using).select_for_update().get(pk=learner_id)
    group = _group(source.pk, using=using)
    if mode == LearnerCoachAssignment.MODE_INHERIT and group is None:
        raise ValidationError('Assign the learner to a verified group before restoring inheritance.')
    staff = None
    if mode == LearnerCoachAssignment.MODE_INDIVIDUAL:
        try:
            identity = UUID(str(staff_uuid))
        except (TypeError, ValueError):
            raise ValidationError('Choose an eligible Skills Coach.') from None
        staff = StaffUser.objects.using(using).filter(uuid=identity).first()
        problem = coach_issue(staff, using=using)
        if problem:
            raise ValidationError(problem)
    elif staff_uuid:
        raise ValidationError('A staff identity is only valid for an individual assignment.')
    if mode == LearnerCoachAssignment.MODE_INHERIT:
        candidate = group.local_skills_coach
        staff = candidate if candidate and not coach_issue(candidate, using=using) else None
    state = LearnerCoachAssignment.objects.using(using).select_for_update().filter(learner_id=learner_id).first()
    previous = str(state.staff_id) if state and state.staff_id else None
    if state is None:
        state = LearnerCoachAssignment(learner_id=learner_id, revision=0, history=[])
    changed = (state.mode != mode or state.staff_id != (staff.uuid if staff else None)
               or state.group_id != (group.pk if mode == LearnerCoachAssignment.MODE_INHERIT else None))
    if changed:
        state.mode, state.staff = mode, staff
        state.group = group if mode == LearnerCoachAssignment.MODE_INHERIT else None
        state.booking_review_required = _has_booking(source, using=using) and previous != (
            str(staff.uuid) if staff else None)
        _history(state, actor=actor, previous=previous, group=state.group, staff=staff,
                 reason='individual_choice')
        state.save(using=using)
    handover = _project(source, staff, using=using)
    return {**effective(source, using=using), **(handover or {})}
