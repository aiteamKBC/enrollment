from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings

UK = ZoneInfo('Europe/London')
SUPPORT_MEETING_MINUTES = 50
MARKETING_MCM_FIRST_DAY = 20
MARKETING_MCM_WEEKDAYS = (0, 1, 2, 3, 4)
MEETING_RESERVATION_DURATION = timedelta(hours=48)


def policy():
    configured = getattr(settings, 'PERSONAL_CALENDAR_POLICY', {})
    result = {'slot_start': '09:00', 'slot_end': '17:00', 'slot_minutes': 30, **configured}
    # One duration for both meeting types, independent of the candidate-start
    # interval. Older deployment settings must not restore 30/60 minute meetings.
    result.update(meeting_minutes=SUPPORT_MEETING_MINUTES,
                  coaching_minutes=SUPPORT_MEETING_MINUTES, review_minutes=SUPPORT_MEETING_MINUTES)
    if any(type(result[key]) is not int or not 5 <= result[key] <= 240 for key in ('coaching_minutes', 'review_minutes', 'slot_minutes')):
        raise ValueError('Invalid provisional support meeting durations.')
    return result


def local_interval(day, clock, minutes):
    naive = datetime.fromisoformat(f'{day}T{clock}')
    aware = naive.replace(tzinfo=UK)
    # Reject skipped and ambiguous UK wall times rather than choosing a fold.
    if (aware.astimezone(ZoneInfo('UTC')).astimezone(UK).replace(tzinfo=None) != naive
            or aware.utcoffset() != naive.replace(tzinfo=UK, fold=1).utcoffset()):
        raise ValueError('This UK local time is ambiguous or does not exist.')
    return aware, (aware.astimezone(ZoneInfo('UTC')) + timedelta(minutes=minutes)).astimezone(UK)


def draft_times():
    rules = policy()
    start, end = time.fromisoformat(rules['slot_start']), time.fromisoformat(rules['slot_end'])
    cursor = datetime.combine(datetime(2000, 1, 1).date(), start)
    limit = datetime.combine(cursor.date(), end)
    result = []
    while cursor < limit:
        result.append(cursor.strftime('%H:%M'))
        cursor += timedelta(minutes=rules['slot_minutes'])
    return result
