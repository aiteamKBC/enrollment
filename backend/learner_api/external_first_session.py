"""Verify a Microsoft Bookings owned First Learning Session without creating one.

The public service link is only a handoff. A proposed start date requires an
actual Bookings appointment matching the learner, service, and sole coach.
"""
import json
import logging
from datetime import datetime, timedelta, timezone as utc_timezone
from urllib.parse import quote, urlsplit
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

from django.db import DatabaseError, transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from coach_api.views import microsoft_graph_request
from login.permissions import learner_self_or_staff
from programme_suitability.models import CoachDirectoryConfiguration, ExternalFirstSessionBooking

from .coach_assignment_state import external_first_session
from .models import EnrolmentUser

logger = logging.getLogger(__name__)
UK = ZoneInfo('Europe/London')


def _business_and_service_token(url):
    parsed = urlsplit(url)
    parts = parsed.path.strip('/').split('/')
    if parsed.scheme != 'https' or parsed.hostname not in {'bookings.cloud.microsoft', 'outlook.office.com'}:
        raise ValueError('The configured First Learning Session URL is not a Microsoft Bookings service.')
    if len(parts) < 4 or parts[0].casefold() != 'book' or parts[2].casefold() != 's':
        raise ValueError('The configured First Learning Session URL is not a service link.')
    return parts[1], parts[3]


def _service_identity(url, coach_email):
    business, token = _business_and_service_token(url)
    base = 'solutions/bookingBusinesses/' + quote(business, safe='')
    services = list(_graph_pages(base + '/services'))
    matching = [item for item in services if urlsplit(str(item.get('webUrl') or '')).path.rstrip('/').split('/')[-1] == token]
    if len(matching) != 1:
        raise ValueError('Microsoft Bookings did not identify one First Learning Session service for this link.')
    service = matching[0]
    staff_ids = service.get('staffMemberIds') or []
    if len(staff_ids) != 1:
        raise ValueError('This First Learning Session service must be assigned to one Skills Coach.')
    staff = list(_graph_pages(base + '/staffMembers'))
    assigned = [item for item in staff if item.get('id') == staff_ids[0]
                and str(item.get('emailAddress') or '').casefold() == coach_email.casefold()]
    if len(assigned) != 1:
        raise ValueError('Microsoft Bookings assigns this service to a different staff member.')
    return business, str(service['id']), str(staff_ids[0])


def _graph_pages(path):
    """Bounded, same-origin pagination of read-only Bookings appointments."""
    for _ in range(20):
        data = microsoft_graph_request('GET', path)
        yield from data.get('value') or []
        next_url = data.get('@odata.nextLink')
        if not next_url:
            return
        parsed = urlsplit(next_url)
        if parsed.scheme != 'https' or parsed.hostname != 'graph.microsoft.com' or not parsed.path.startswith('/v1.0/solutions/bookingBusinesses/'):
            raise ValueError('Microsoft Bookings returned an unexpected continuation link.')
        path = parsed.path.removeprefix('/v1.0/') + ('?' + parsed.query if parsed.query else '')
    raise ValueError('Microsoft Bookings returned too many appointment pages to verify safely.')


def _appointment_time(value):
    if not isinstance(value, dict):
        raise ValueError('Microsoft Bookings omitted the appointment time.')
    raw = str(value.get('dateTime') or '').strip()
    zone = str(value.get('timeZone') or '').strip()
    when = datetime.fromisoformat(raw.replace('Z', '+00:00'))
    if when.tzinfo is None:
        if zone in {'UTC', 'Etc/UTC'}:
            when = when.replace(tzinfo=utc_timezone.utc)
        elif zone in {'GMT Standard Time', 'Europe/London'}:
            when = when.replace(tzinfo=UK)
        else:
            raise ValueError('Microsoft Bookings used an unsupported appointment timezone.')
    return when.astimezone(utc_timezone.utc)


def _created_at(appointment):
    raw = str(appointment.get('createdDateTime') or '').strip()
    if not raw:
        return None
    try:
        value = datetime.fromisoformat(raw.replace('Z', '+00:00'))
    except ValueError:
        return None
    return value.astimezone(utc_timezone.utc) if value.tzinfo else None


def _matching_appointments(business, service_id, staff_id, learner_email, learner_name='',
                           *, earliest_created_at=None, pinned_id=''):
    now = timezone.now().astimezone(utc_timezone.utc)
    start = (now - timedelta(days=365)).isoformat().replace('+00:00', 'Z')
    end = (now + timedelta(days=730)).isoformat().replace('+00:00', 'Z')
    base = 'solutions/bookingBusinesses/' + quote(business, safe='')
    path = base + '/calendarView?start=' + quote(start, safe='') + '&end=' + quote(end, safe='')
    if pinned_id:
        # An identified appointment can move outside the calendarView window.
        # Fetch its saved identity directly instead of searching for a replacement.
        try:
            appointments = [microsoft_graph_request('GET', base + '/appointments/' + quote(pinned_id, safe=''))]
        except RuntimeError as exc:
            if isinstance(exc.__cause__, HTTPError) and exc.__cause__.code == 404:
                appointments = []
            else:
                raise
    else:
        appointments = _graph_pages(path)
    found = []
    for appointment in appointments:
        if pinned_id and str(appointment.get('id') or '') != pinned_id:
            continue
        if str(appointment.get('serviceId') or '') != service_id:
            continue
        if appointment.get('staffMemberIds') != [staff_id]:
            continue
        if not pinned_id:
            created_at = _created_at(appointment)
            if not created_at or not earliest_created_at or created_at < earliest_created_at - timedelta(minutes=5) or created_at > now + timedelta(minutes=5):
                continue
            try:
                session_start = _appointment_time(appointment.get('start') or appointment.get('startDateTime'))
            except (ValueError, TypeError):
                continue
            if session_start < earliest_created_at - timedelta(days=1):
                continue
        customers = [{'emailAddress': appointment.get('customerEmailAddress'),
                      'name': appointment.get('customerName')},
                     *(customer for customer in appointment.get('customers') or [] if isinstance(customer, dict))]
        expected_name = ' '.join(str(learner_name or '').split()).casefold()
        if not any(str(customer.get('emailAddress') or '').strip().casefold() == learner_email.strip().casefold()
                   and (not expected_name or ' '.join(str(customer.get('name') or '').split()).casefold() == expected_name)
                   for customer in customers):
            continue
        if not appointment.get('id'):
            continue
        found.append(appointment)
    return found


def _public_state(record):
    if record is None:
        return {'status': 'not-booked', 'displayStatus': 'Awaiting booking', 'provisionalStartDate': None}
    confirmed = record.status == 'confirmed' and record.start_at is not None
    start = record.start_at.astimezone(UK) if confirmed else None
    history = record.history if isinstance(record.history, list) else []
    confirmed_starts = [entry.get('startAt') for entry in history if isinstance(entry, dict)
                        and entry.get('status') == 'confirmed' and entry.get('startAt')]
    rescheduled = confirmed and len(set(confirmed_starts)) > 1
    display_status = ('Rescheduled' if rescheduled else 'Booking confirmed') if confirmed else (
        'Requires Admin review' if record.status == 'review_required' else
        'Needs verification' if record.last_checked_at else 'Awaiting booking')
    return {'status': record.status, 'displayStatus': display_status,
            'provisionalStartDate': start.date().isoformat() if start else None,
            'startsAt': start.isoformat() if start else None,
            'endsAt': record.end_at.astimezone(UK).isoformat() if confirmed and record.end_at else None,
            'durationMinutes': int((record.end_at - record.start_at).total_seconds() // 60)
                if confirmed and record.end_at else None,
            'appointmentId': record.appointment_id if confirmed else None,
            'meetingLink': record.meeting_link if confirmed else '',
            'lastCheckedAt': record.last_checked_at.isoformat() if record.last_checked_at else None}


@csrf_exempt
@learner_self_or_staff(kwarg='pk')
def external_first_session_action(request, kind, pk):
    if request.method != 'POST' or kind != 'apprenticeship':
        return JsonResponse({'error': 'Method not allowed.'}, status=405)
    if request.headers.get('X-Requested-With') != 'XMLHttpRequest':
        return JsonResponse({'error': 'Missing X-Requested-With header.'}, status=403)
    try:
        body = json.loads(request.body or b'{}')
    except (TypeError, ValueError):
        return JsonResponse({'error': 'Provide a valid action.'}, status=400)
    action = body.get('action') if isinstance(body, dict) else None
    if action not in {'begin', 'verify'}:
        return JsonResponse({'error': 'Choose begin or verify.'}, status=400)
    learner = EnrolmentUser.all_learners.filter(pk=pk).first()
    if learner is None:
        return JsonResponse({'error': 'Learner not found.'}, status=404)
    if str(learner.onboarding_status or '').casefold() not in {'submitted', 'completed'}:
        return JsonResponse({'error': 'Submit enrolment before booking the First Learning Session.'}, status=409)
    if not str(learner.username or '').strip() or not str(learner.email or '').strip():
        return JsonResponse({'error': 'Save your learner name and email before verifying a Microsoft booking.'}, status=409)
    staff, url = external_first_session(learner)
    if not staff or not url:
        return JsonResponse({'error': 'An eligible Skills Coach with a First Learning Session link is required.'}, status=409)
    config = CoachDirectoryConfiguration.objects.get(staff_id=staff.uuid)
    existing = ExternalFirstSessionBooking.objects.filter(learner_id=pk).first()
    if existing and existing.staff_id != staff.uuid:
        return JsonResponse({'error': 'An existing booking needs Admin review after the Skills Coach changed.'}, status=409)
    if action == 'begin':
        business, _ = _business_and_service_token(url)
        with transaction.atomic():
            record, _created = ExternalFirstSessionBooking.objects.select_for_update().get_or_create(
                learner_id=pk, defaults={
                    'staff': staff, 'directory_id': config.directory_id,
                    'business_id': business, 'service_id': '', 'booking_staff_id': '',
                    'history': [{'status': 'pending', 'at': timezone.now().isoformat(),
                                 'source': 'learner_opened_booking_page'}],
                })
            if record.staff_id != staff.uuid:
                return JsonResponse({'error': 'The Skills Coach changed. Ask Admin to review the existing booking.'}, status=409)
        return JsonResponse(_public_state(record))
    try:
        business, service_id, booking_staff_id = _service_identity(url, staff.email)
        # Historical confirmed rows already pin an appointment ID. Preserve
        # that identity even if the learner later changes their display name;
        # new email-based discovery must also match the saved name.
        match_name = '' if existing and existing.appointment_id else learner.username or ''
        earliest = existing.created_at if existing else None
        if earliest is None:
            from programme_suitability.models import Assessment
            review = Assessment.objects.filter(learner_id=pk, learner_kind='apprenticeship').values_list('review', flat=True).first() or {}
            submitted_at = (review.get('learnerFinishCompleted') or {}).get('at')
            if submitted_at:
                earliest = datetime.fromisoformat(str(submitted_at).replace('Z', '+00:00'))
        if earliest is None:
            return JsonResponse({'error': 'Open your Skills Coach booking page before checking its appointment.'}, status=409)
        matches = _matching_appointments(business, service_id, booking_staff_id,
                                         learner.email or '', match_name,
                                         earliest_created_at=earliest,
                                         pinned_id=existing.appointment_id if existing else '')
    except (ValueError, RuntimeError, OSError) as exc:
        logger.warning('Could not verify Microsoft Bookings appointment for learner %s: %s', pk, exc)
        return JsonResponse({'error': 'Microsoft booking verification is temporarily unavailable. Your programme team can help.'}, status=503)
    with transaction.atomic():
        record, _created = ExternalFirstSessionBooking.objects.select_for_update().get_or_create(
            learner_id=pk, defaults={
                'staff': staff, 'directory_id': config.directory_id, 'business_id': business,
                'service_id': service_id, 'booking_staff_id': booking_staff_id,
            })
        if record and record.staff_id != staff.uuid:
            return JsonResponse({'error': 'The Skills Coach changed. Ask Admin to review the existing booking.'}, status=409)
        previous = (record.status, record.appointment_id, record.start_at, record.end_at, record.meeting_link)
        record.business_id, record.service_id, record.booking_staff_id = business, service_id, booking_staff_id
        record.last_checked_at = timezone.now()
        # Once an appointment has been identified, never silently switch this
        # learner to another appointment sharing their email and service.
        identified = ([item for item in matches if str(item.get('id')) == record.appointment_id]
                      if record.appointment_id else matches)
        if len(identified) == 1:
            appointment = identified[0]
            try:
                start_at = _appointment_time(appointment.get('start') or appointment.get('startDateTime'))
                end_at = _appointment_time(appointment.get('end') or appointment.get('endDateTime'))
            except (ValueError, TypeError):
                return JsonResponse({'error': 'Microsoft returned an appointment time that needs Admin review.'}, status=503)
            if end_at <= start_at:
                return JsonResponse({'error': 'Microsoft returned an appointment time that needs Admin review.'}, status=503)
            record.status = 'confirmed'
            record.appointment_id = str(appointment['id'])
            record.start_at, record.end_at = start_at, end_at
            link = str(appointment.get('joinWebUrl') or appointment.get('anonymousJoinWebUrl') or '')
            record.meeting_link = link if urlsplit(link).scheme == 'https' else ''
        elif record.status == 'confirmed':
            record.status = 'review_required'
            record.meeting_link = ''
        else:
            record.status = 'pending' if not matches else 'review_required'
        current = (record.status, record.appointment_id, record.start_at, record.end_at, record.meeting_link)
        if current != previous:
            record.history = [*record.history, {
                'status': record.status, 'appointmentId': record.appointment_id,
                'startAt': record.start_at.isoformat() if record.start_at else None,
                'endAt': record.end_at.isoformat() if record.end_at else None,
                'at': record.last_checked_at.isoformat(),
                'createdAt': str(identified[0].get('createdDateTime') or '') if len(identified) == 1 else '',
                'source': 'microsoft_bookings_read'}]
        record.save()
    return JsonResponse(_public_state(record))
