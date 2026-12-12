"""Read only the authoritative, local Programme Structure scheduling mirror."""
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from enrollment_service.lms_catalogue_source import canonical_fingerprint
from programme_delivery_sessions.models import DeliverySession, ProgrammeScheduleSync
from programme_delivery_sessions.service import ready
from programme_suitability.catalog_models import CatalogModuleRevision
from .models import ProgrammeSessionSnapshot
from .session_source import SessionsUnavailable

INACTIVE = {'inactive', 'archived', 'deleted', 'cancelled', 'canceled'}


def _rows(programme_id, deliveries=None):
    if not ready():
        raise SessionsUnavailable('programme_structure_sessions_setup_required')
    state = ProgrammeScheduleSync.objects.filter(programme_id=programme_id).first()
    if not state or not state.last_success_at:
        raise SessionsUnavailable('programme_structure_sessions_not_synced')
    query = DeliverySession.objects.filter(programme_id=programme_id)
    if deliveries is not None:
        scope = Q(pk__in=[])
        identities = {(d['id'], d['revisionId'], d['cohortId'], d['groupId']) for d in deliveries}
        for delivery, revision, cohort, group in identities:
            scope |= Q(delivery_id=delivery, curriculum_revision_id=revision, cohort_id=cohort, group_id=group)
        query = query.filter(scope)
    return state, list(query.values())


def sync(programme):
    """Refresh an optional audit snapshot from LOCAL storage only.

Calendar reads consume Programme Structure directly, so Sync Now changes do
not require another copy/synchronisation before appearing in the calendar.
"""
    with transaction.atomic():
        state, rows = _rows(programme.pk)
        serialised = [{key: value.isoformat() if hasattr(value, 'isoformat') else str(value)
                       if value is not None and not isinstance(value, (str, int, bool)) else value
                       for key, value in row.items()} for row in rows]
        fingerprint = canonical_fingerprint(serialised)
        snapshot = ProgrammeSessionSnapshot.objects.filter(programme=programme).first()
        if not snapshot or snapshot.fingerprint != fingerprint:
            ProgrammeSessionSnapshot.objects.update_or_create(programme=programme, defaults={
                'source_branch_id': state.source_branch_id, 'sessions': serialised,
                'coverage': {'source': 'programme_structure'}, 'fingerprint': fingerprint,
                'synced_at': timezone.now()})
    return {'count': len(rows), 'syncedAt': state.last_success_at.isoformat(), 'source': 'programme_structure'}


def project(academic):
    if not academic.get('programmeId'):
        return [], [], [], ''
    deliveries = academic.get('deliveries', []) + (academic.get('originalDeliveries', []) if academic['status'] != 'approved' else [])
    try:
        state, rows = _rows(academic['programmeId'], deliveries)
    except SessionsUnavailable as error:
        return [], [], [{'code': error.code, 'message': 'Programme Structure teaching sessions are not available yet. No dates or times have been assumed.'}], ''
    revisions = {str(pk): curriculum for pk,curriculum in CatalogModuleRevision.objects.filter(
        pk__in={d['revisionId'] for d in deliveries}).values_list('id','source_curriculum')}
    problems, fingerprint_rows = [], []

    def issue(code, delivery, message):
        problems.append({'code': code, 'deliveryId': delivery['id'], 'message': f'{delivery["name"]}: {message}'})

    def events(selected):
        result = []
        for delivery in selected:
            scoped = [row for row in rows if tuple(str(row[key]) for key in ('delivery_id', 'curriculum_revision_id', 'cohort_id', 'group_id')) ==
                      tuple(delivery[key] for key in ('id', 'revisionId', 'cohortId', 'groupId'))]
            fingerprint_rows.extend({key: str(value) if key.endswith('_id') or key == 'id' else value
                                     for key, value in row.items()} for row in scoped)
            expected = {(str(w['id']), str(c['id'])) for w in revisions.get(delivery['revisionId'], {}).get('weeks', [])
                        for c in w.get('components', []) if c.get('type') in ('live_session', 'live-session')
                        and str(c.get('status', c.get('source_status', 'active'))).lower() not in INACTIVE
                        and str(w.get('status', w.get('source_status', 'active'))).lower() not in INACTIVE}
            covered = {(row['week_id'], row['component_id']) for row in scoped if row['delivery_date'] and str(row['status']).lower() not in INACTIVE}
            if expected - covered or not scoped or any(not row['delivery_date'] for row in scoped if str(row['status']).lower() not in INACTIVE):
                issue('teaching_dates_incomplete', delivery, 'Some teaching dates are unavailable in Programme Structure. Conflict checks are incomplete; no missing dates have been generated.')
            seen = set()
            for row in scoped:
                if str(row['status']).lower() in INACTIVE or not row['delivery_date']:
                    continue
                identity = row['occurrence_id'] or str(row['id'])
                if identity in seen:
                    continue
                seen.add(identity)
                start, end = row['start_at'], row['end_at']
                timed = bool(start and end and start < end)
                if not timed:
                    issue('teaching_times_incomplete', delivery, 'Session dates are available but some start/end times are unavailable. These are date-only sessions, not verified appointment times; conflict checks are incomplete.')
                result.append({'id': f'{delivery["id"]}:{identity}', 'type': 'teaching',
                    'title': row['title'] or delivery['name'], 'moduleName': delivery['name'],
                    'moduleId': delivery['academicModuleId'], 'deliveryId': delivery['id'],
                    'revisionId': delivery['revisionId'], 'cohortId': delivery['cohortId'], 'groupId': delivery['groupId'],
                    'cohortName': delivery['cohortName'], 'groupName': delivery['groupName'],
                    'weekId': row['week_id'], 'weekNumber': row['week_number'], 'componentId': row['component_id'],
                    'liveSessionId': row['live_session_id'], 'occurrenceId': row['occurrence_id'],
                    'date': row['delivery_date'].isoformat(), 'start': start.isoformat() if timed else None,
                    'end': end.isoformat() if timed else None, 'timeVerified': timed,
                    'dateBasis': row['date_basis'], 'source': 'programme_structure',
                    'sourceStatus': row['status'], 'status': academic['status'], 'provisional': academic['status'] != 'approved'})
        return result

    teaching = events(academic.get('deliveries', []))
    original = events(academic.get('originalDeliveries', [])) if academic['status'] != 'approved' else []
    if state.last_error:
        problems.append({'code': 'teaching_refresh_failed', 'message': 'The latest Programme Structure refresh failed. Previously synchronised dates are shown; conflict checks remain incomplete.'})
    problems = list({(p['code'], p.get('deliveryId', '')): p for p in problems}.values())
    fingerprint = canonical_fingerprint({'records': fingerprint_rows, 'expected': revisions, 'error': state.last_error})
    return teaching, original, problems, fingerprint
