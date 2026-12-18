"""One policy for new group, learner, and booking-directory coach selections."""
from login.identity import accesses_for_staff
from login.models import LoginAccount

INACTIVE = {'inactive', 'archived', 'disabled', 'deleted', 'suspended', 'unavailable'}


def active_staff_ids(staff_rows, *, using='default'):
    ids = [staff.pk for staff in staff_rows]
    if not ids:
        return set()
    return set(LoginAccount.objects.using(using).filter(
        subject_type='staff', subject_id__in=ids, is_active=True,
    ).values_list('subject_id', flat=True))


def issue(staff, *, using='default', active_ids=None):
    if staff is None:
        return 'Staff account unavailable'
    if 'coach' not in accesses_for_staff(staff):
        return 'Coach access required'
    if str(getattr(staff, 'status', '') or '').strip().casefold() in INACTIVE:
        return 'Inactive staff account'
    if not str(getattr(staff, 'username', '') or '').strip():
        return 'Staff name unavailable'
    if not str(getattr(staff, 'email', '') or '').strip():
        return 'Staff email unavailable'
    if not getattr(staff, 'uuid', None):
        return 'Staff identity unavailable'
    if active_ids is None:
        active_ids = active_staff_ids([staff], using=using)
    if staff.pk not in active_ids:
        return 'No active sign-in account'
    return ''
