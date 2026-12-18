"""Public booking cards, with directory management restricted to authorised staff."""
import json
from urllib.parse import unquote, urlsplit

from django.db import connections, DatabaseError, IntegrityError, transaction
from django.http import JsonResponse
from django.utils.text import slugify
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET
from .permissions import require_access
from learner_api.models import StaffUser
from learner_api.skills_coach_eligibility import issue as coach_issue
from programme_suitability.models import CoachDirectoryConfiguration

ONE_TO_ONE = 'one_to_one'
LINK_FIELDS = ('first_session', 'support_session', 'coaching_session', 'progress_review', ONE_TO_ONE)
TABLE = 'login.coach_directory'


def validated(payload):
    if not isinstance(payload, dict):
        raise ValueError('A coach object is required.')
    name = str(payload.get('name') or '').strip()
    if not name or len(name) > 255:
        raise ValueError('Enter a coach name of up to 255 characters.')
    links = payload.get('links', {})
    if not isinstance(links, dict):
        raise ValueError('Booking links must be an object.')
    clean = {}
    for key in LINK_FIELDS:
        value = links.get(key) or ''
        if not isinstance(value, str):
            raise ValueError('Booking links must be URLs.')
        value = value.strip()
        if value:
            parsed = urlsplit(value)
            if (len(value) > 2048 or any(c.isspace() or ord(c) < 32 for c in value)
                    or '\\' in value or parsed.scheme not in ('https', 'http')
                    or not parsed.hostname or parsed.username or parsed.password):
                raise ValueError('Use a valid http or https booking URL without credentials.')
            parsed.port
        clean[key] = value
    return name, clean


def rows(cursor, *, using='enrolment'):
    result = []
    fetched = cursor.fetchall()
    configurations = {config.directory_id: config for config in
        CoachDirectoryConfiguration.objects.using(using).select_related('staff').filter(
            directory_id__in=[row[0] for row in fetched])}
    for row in fetched:
        links = row[3] if isinstance(row[3], dict) else json.loads(row[3])
        # Rows saved before a booking type existed simply lack its key; report it
        # as blank so every client sees the same set of options.
        links = {**{key: '' for key in LINK_FIELDS}, **links}
        config = configurations.get(row[0])
        staff = config.staff if config else None
        problem = coach_issue(staff, using=using) if staff else 'Choose a Skills Coach'
        enabled = bool(config and config.internal_first_session_enabled)
        result.append({'id': row[0], 'name': staff.username if staff else row[1],
            'pageName': row[1], 'slug': row[2], 'links': links, 'version': row[4],
            'staffUuid': str(staff.uuid) if staff else None,
            'staffEmail': staff.email if staff else '',
            'internalFirstSessionEnabled': enabled,
            'bookingReadiness': 'ready' if enabled and not problem else
                'disabled' if config and not enabled else 'incomplete',
            'bookingIssue': problem if staff and problem else
                'Link an eligible Skills Coach account to configure internal booking.' if config is None else '',
            'connectivity': 'not_verified'})
    return result


def save_configuration(directory_id, payload, *, using='enrolment'):
    if 'staffUuid' not in payload and 'internalFirstSessionEnabled' not in payload:
        return
    current = CoachDirectoryConfiguration.objects.using(using).select_for_update().filter(
        directory_id=directory_id).first()
    raw_identity = payload.get('staffUuid', str(current.staff_id) if current else None)
    enabled = payload.get('internalFirstSessionEnabled',
                          current.internal_first_session_enabled if current else False)
    if type(enabled) is not bool:
        raise ValueError('Choose whether internal first-session booking is enabled.')
    if not raw_identity:
        if enabled:
            raise ValueError('Choose a Skills Coach before enabling internal booking.')
        if current:
            current.delete(using=using)
        return
    try:
        from uuid import UUID
        identity = UUID(str(raw_identity))
    except (TypeError, ValueError):
        raise ValueError('Choose an existing Skills Coach account.') from None
    staff = StaffUser.objects.using(using).filter(uuid=identity).first()
    if staff is None:
        raise ValueError('Choose an existing Skills Coach account.')
    # A directory identity can be recorded while Staff Management is correcting
    # access. It does not make the staff member eligible for an appointment.
    # Enabling internal booking (or adding a public First session link) still
    # requires the normal Coach policy and an active sign-in account.
    if enabled:
        problem = coach_issue(staff, using=using)
        if problem:
            raise ValueError(f'This Skills Coach is unavailable: {problem}.')
    if CoachDirectoryConfiguration.objects.using(using).filter(
            staff_id=identity).exclude(directory_id=directory_id).exists():
        raise ValueError('This Skills Coach already has a directory page.')
    if current is None:
        CoachDirectoryConfiguration.objects.using(using).create(
            directory_id=directory_id, staff=staff,
            internal_first_session_enabled=enabled)
    else:
        current.staff = staff
        current.internal_first_session_enabled = enabled
        current.save(using=using, update_fields=['staff', 'internal_first_session_enabled', 'updated_at'])


def _bookings_business(url):
    parsed = urlsplit(url)
    segments = parsed.path.strip('/').split('/')
    if parsed.hostname in {'outlook.office.com', 'bookings.cloud.microsoft'} and len(segments) >= 3 and segments[0].casefold() == 'book':
        return unquote(segments[1]).casefold()
    return None


def validate_first_session_link(directory_id, links, previous='', *, using='enrolment'):
    """A newly enabled public option must have a stable eligible coach identity."""
    first_session = links['first_session']
    if not first_session or first_session == previous:
        return
    config = CoachDirectoryConfiguration.objects.using(using).select_related('staff').filter(
        directory_id=directory_id).first()
    if config is None:
        raise ValueError('Link an eligible Skills Coach account before adding a public First session URL.')
    problem = coach_issue(config.staff, using=using)
    if problem:
        raise ValueError(f'The linked Skills Coach cannot offer a new First session link: {problem}.')
    businesses = {_bookings_business(links.get(key) or '') for key in LINK_FIELDS
                  if key != 'first_session' and links.get(key)}
    if len(businesses) == 1 and None not in businesses and _bookings_business(first_session) not in businesses:
        raise ValueError('Use the same Microsoft Bookings business as this coach’s existing session links.')


def _pages_named(name):
    with connections['enrolment'].cursor() as cursor:
        cursor.execute(
            f'SELECT id,name,slug,links,version FROM {TABLE} WHERE lower(btrim(name))=lower(%s) OR slug=%s',
            [name, slugify(name)],
        )
        return rows(cursor)


def one_to_one_page(owner_name):
    """The directory page offering a one-to-one with this case owner, or None.

    ``Case_owner`` holds the staff member's name, and the directory is keyed by
    name too, so the match is on the name (or the slug it produced). Ambiguous
    matches return None rather than risk sending a learner to another coach, and
    a page without a one-to-one link is not offered at all.

    ``Case_owner`` is a full name ("Med Maher") while most pages carry only the
    first name ("Med"), so when no page has the full name the first name is
    tried instead -- still only accepted when exactly one page has it.
    """
    owner_name = str(owner_name or '').strip()
    if not owner_name:
        return None
    found = _pages_named(owner_name)
    first_name = owner_name.split()[0]
    if not found and first_name != owner_name:
        found = _pages_named(first_name)
    if len(found) != 1 or not found[0]['links'].get(ONE_TO_ONE):
        return None
    return {'name': found[0]['name'], 'slug': found[0]['slug']}


@require_GET
def public_coach(request, slug):
    try:
        with connections['enrolment'].cursor() as cursor:
            cursor.execute(f'SELECT id,name,slug,links,version FROM {TABLE} WHERE slug=%s', [slug])
            found = rows(cursor)
        if not found:
            return JsonResponse({'error': 'Coach page not found.'}, status=404)
        # No account identifiers, emails, internal staff records or admin metadata.
        return JsonResponse({key: found[0][key] for key in ('name', 'slug', 'links')})
    except DatabaseError:
        return JsonResponse({'error': 'Coach bookings are temporarily unavailable.'}, status=503)


@csrf_exempt
@require_access('enrolment', 'curriculum')
def directory(request, pk=None):
    if request.method not in ('GET', 'POST', 'PUT', 'DELETE'):
        return JsonResponse({'error': 'Method not allowed.'}, status=405)
    if request.method != 'GET' and request.headers.get('X-Requested-With') != 'XMLHttpRequest':
        return JsonResponse({'error': 'Missing X-Requested-With header.'}, status=403)
    try:
        with transaction.atomic(using='enrolment'), connections['enrolment'].cursor() as cursor:
            if request.method == 'GET' and pk is None:
                cursor.execute(f'SELECT id,name,slug,links,version FROM {TABLE} ORDER BY lower(name),id')
                return JsonResponse({'coaches': rows(cursor)})
            payload = json.loads(request.body or b'{}')
            if not isinstance(payload, dict):
                raise ValueError('A coach object is required.')
            if request.method == 'POST' and pk is None:
                name, links = validated(payload)
                slug = slugify(name)
                if not slug:
                    raise ValueError('The coach name must contain letters or numbers.')
                cursor.execute(f'INSERT INTO {TABLE} (name,slug,links) VALUES (%s,%s,%s::jsonb) RETURNING id,name,slug,links,version', [name, slug, json.dumps(links)])
                created = cursor.fetchone()
                save_configuration(created[0], payload)
                validate_first_session_link(created[0], links)
                cursor.execute(f'SELECT id,name,slug,links,version FROM {TABLE} WHERE id=%s', [created[0]])
                return JsonResponse(rows(cursor)[0], status=201)
            if request.method in ('PUT', 'DELETE') and pk is not None:
                version = payload.get('version')
                if type(version) is not int or version < 1:
                    raise ValueError('Reload the coach before saving changes.')
                if request.method == 'DELETE':
                    cursor.execute(f'SELECT version FROM {TABLE} WHERE id=%s FOR UPDATE', [pk])
                    locked = cursor.fetchone()
                    if not locked or locked[0] != version:
                        return JsonResponse({'error': 'Coach changed or was removed. Reload and retry.'}, status=409)
                    CoachDirectoryConfiguration.objects.using('enrolment').filter(directory_id=pk).delete()
                    cursor.execute(f'DELETE FROM {TABLE} WHERE id=%s AND version=%s RETURNING id', [pk, version])
                    if not cursor.fetchone():
                        return JsonResponse({'error': 'Coach changed or was removed. Reload and retry.'}, status=409)
                    return JsonResponse({'deleted': True})
                cursor.execute(f'SELECT version,links FROM {TABLE} WHERE id=%s FOR UPDATE', [pk])
                locked = cursor.fetchone()
                if not locked or locked[0] != version:
                    return JsonResponse({'error': 'Coach changed or was removed. Reload and retry.'}, status=409)
                name, links = validated(payload)
                save_configuration(pk, payload)
                previous_links = locked[1] if isinstance(locked[1], dict) else json.loads(locked[1])
                validate_first_session_link(pk, links, previous_links.get('first_session') or '')
                cursor.execute(f'UPDATE {TABLE} SET name=%s,links=%s::jsonb,version=version+1,updated_at=now() WHERE id=%s AND version=%s RETURNING id,name,slug,links,version', [name, json.dumps(links), pk, version])
                found = rows(cursor)
                if not found:
                    raise ValueError('Coach changed or was removed. Reload and retry.')
                return JsonResponse(found[0])
            return JsonResponse({'error': 'Method not allowed.'}, status=405)
    except (ValueError, TypeError) as exc:
        return JsonResponse({'error': str(exc)}, status=400)
    except IntegrityError:
        return JsonResponse({'error': 'A coach with this page address already exists.'}, status=409)
    except DatabaseError:
        return JsonResponse({'error': 'Coach directory is temporarily unavailable.'}, status=503)
