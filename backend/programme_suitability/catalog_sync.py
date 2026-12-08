"""Persistent, per-programme LMS polling. LMS reads remain in catalog_lms."""
import uuid
from contextlib import contextmanager
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .catalog_lms import CatalogLmsError, apply_updates, check_updates
from .catalog_models import CatalogLmsSyncRun, CatalogLmsSyncSetting, CatalogProgramme

MINUTES = {'minutes': 1, 'hours': 60, 'days': 1440, 'weeks': 10080}
MIN_INTERVAL_MINUTES = 15
LEASE_MINUTES = 15


def interval(value, unit):
    if type(value) is not int or not 1 <= value <= 10000 or unit not in MINUTES or value * MINUTES[unit] < MIN_INTERVAL_MINUTES:
        raise ValidationError({'interval': 'Choose an interval of at least 15 minutes.'})
    return timedelta(minutes=value * MINUTES[unit])


def get_setting(programme):
    if programme.source_system != 'lms':
        raise CatalogLmsError('This programme is not linked to LMS.', 'lms_not_linked', 404)
    return CatalogLmsSyncSetting.objects.get_or_create(programme=programme)[0]


def configure(programme, *, enabled, interval_value, interval_unit, mode):
    if type(enabled) is not bool or mode not in ('approval', 'safe_auto'):
        raise ValidationError({'sync': 'Choose a valid enabled state and sync mode.'})
    delay = interval(interval_value, interval_unit)
    with transaction.atomic():
        setting = CatalogLmsSyncSetting.objects.select_for_update().get(pk=get_setting(programme).pk)
        setting.enabled, setting.interval_value, setting.interval_unit, setting.mode = enabled, interval_value, interval_unit, mode
        setting.next_sync_at = timezone.now() + delay if enabled else None
        setting.save()
    return setting


@contextmanager
def operation(programme):
    setting = get_setting(programme)
    token = uuid.uuid4()
    now = timezone.now()
    acquired = CatalogLmsSyncSetting.objects.filter(pk=setting.pk).filter(
        Q(lease_until__isnull=True) | Q(lease_until__lte=now),
    ).update(lease_token=token, lease_until=now + timedelta(minutes=LEASE_MINUTES), status='running')
    if not acquired:
        raise CatalogLmsError('A sync is already running for this programme.', 'lms_sync_running', 409)
    try:
        yield setting
    finally:
        CatalogLmsSyncSetting.objects.filter(pk=setting.pk, lease_token=token).update(lease_token=None, lease_until=None)


def counts(comparison):
    from collections import Counter
    states = Counter(change['state'] for change in comparison['changes'])
    return {'new': states['new'], 'modified': states['modified'], 'unchanged': comparison.get('unchanged_count', 0),
            'removed': states['missing_source'], 'conflict': states['conflict']}


def safe_keys(changes, snapshot=None):
    """Allow safe metadata and complete additions; changed schedules, EPA and curriculum need review."""
    safe_fields = {
        'programme': {'name', 'description'}, 'cohort': {'name', 'source_status'},
        'group': {'name', 'source_status'}, 'module_template': {'source_status'},
    }
    additions = {'cohort', 'group', 'ksb'}
    complete_modules = {item['id'] for item in (snapshot or {}).get('modules', [])
                        if item.get('source_curriculum', {}).get('hours_state') == 'available'}
    return [change['key'] for change in changes if (
        change['state'] == 'new' and (change['entity_type'] in additions or
                                     change['entity_type'] == 'module_template'
                                     and change['source_id'] in complete_modules)
        or change['state'] == 'modified' and change['entity_type'] in safe_fields
        and {field['field'] for field in change['fields']} <= safe_fields[change['entity_type']]
    )]


def check(programme, *, kind='manual', apply_safe=False):
    with operation(programme) as setting:
        try:
            comparison = check_updates(programme)
            detected = counts(comparison)
            applied = 0
            if apply_safe:
                keys = safe_keys(comparison['changes'], comparison['snapshot']) if not comparison['performance_warnings'] else []
                if keys:
                    result = apply_updates(programme, comparison['preview_fingerprint'], keys, 'automatic-lms-sync', programme.revision)
                    applied = result['applied']
                    programme.refresh_from_db()
                    comparison = check_updates(programme)
            summary = counts(comparison)
            from programme_delivery_sessions.service import refresh_for_sync
            comparison['session_scheduling'] = refresh_for_sync(programme)
            setting.refresh_from_db()
            setting.last_success_at = timezone.now()
            setting.pending_changes = len(comparison['changes'])
            setting.status = 'pending_approval' if setting.pending_changes else 'idle'
            setting.last_error = ''
            setting.next_sync_at = setting.last_success_at + interval(setting.interval_value, setting.interval_unit) if setting.enabled else None
            setting.save(update_fields=['last_success_at', 'pending_changes', 'status', 'last_error', 'next_sync_at', 'updated_at'])
            CatalogLmsSyncRun.objects.create(programme=programme, kind=kind, status='success', detected=detected, applied=applied)
            comparison['record_counts'] = summary
            return comparison
        except Exception as exc:
            setting.refresh_from_db()
            setting.status = 'error'
            setting.last_error = getattr(exc, 'code', type(exc).__name__)
            setting.next_sync_at = timezone.now() + timedelta(minutes=MIN_INTERVAL_MINUTES) if setting.enabled else None
            setting.save(update_fields=['status', 'last_error', 'next_sync_at', 'updated_at'])
            CatalogLmsSyncRun.objects.create(programme=programme, kind=kind, status='error', error_code=setting.last_error)
            raise


def approve(programme, fingerprint, selected, actor, revision, *, archive_keys=()):
    with operation(programme) as setting:
        result = apply_updates(programme, fingerprint, selected, actor, revision, archive_keys=archive_keys)
        from programme_delivery_sessions.service import refresh_for_sync
        result['session_scheduling'] = refresh_for_sync(programme)
        setting.pending_changes = max(0, setting.pending_changes - len(selected) - len(archive_keys))
        setting.status = 'pending_approval' if setting.pending_changes else 'idle'
        setting.last_error = ''
        setting.save(update_fields=['status', 'pending_changes', 'last_error', 'updated_at'])
        CatalogLmsSyncRun.objects.create(programme=programme, kind='approval', status='success', applied=result['applied'])
        return result


def due():
    """One pass for a server-side scheduler process; failed reads never archive."""
    now = timezone.now()
    ids = list(CatalogLmsSyncSetting.objects.filter(enabled=True, next_sync_at__lte=now).values_list('programme_id', flat=True)[:20])
    for programme_id in ids:
        programme = CatalogProgramme.objects.get(pk=programme_id)
        setting = get_setting(programme)
        try:
            check(programme, kind='automatic', apply_safe=setting.mode == 'safe_auto')
        except CatalogLmsError as exc:
            if exc.code != 'lms_sync_running':
                continue
        except Exception:
            continue
