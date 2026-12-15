from datetime import datetime, timedelta

from .availability import DisconnectedAvailability, overlaps
from .policy import UK, draft_times, local_interval, policy
from . import ownership


def options(requirement, teaching, original, preferences, *, provider=None, now=None):
    provider = provider or DisconnectedAvailability()
    now = now or datetime.now(UK)
    last_time = policy()['slot_end']
    result = {}
    other = [event for key, event in preferences.items() if key != requirement['id'] and event.get('start') and event.get('status') not in ('superseded', 'needs_rescheduling', 'cancelled')]
    for day in requirement['dates']:
        if datetime.fromisoformat(day).weekday() not in requirement.get('allowedWeekdays', range(7)):
            result[day] = []  # Retain visible calendar dates; never offer weekend MCM slots.
            continue
        owner = ownership.at(requirement, day)
        choices = []
        first = (datetime.fromisoformat(day) - timedelta(days=1)).date().isoformat()
        last = (datetime.fromisoformat(day) + timedelta(days=1)).date().isoformat()
        nearby = [event for event in teaching if event.get('start') and event.get('end') and event['start'][:10] <= last and event['end'][:10] >= first]
        originals = [event for event in original if event.get('start') and event.get('end') and event['start'][:10] <= last and event['end'][:10] >= first]
        for clock in draft_times():
            start, end = local_interval(day, clock, requirement['minutes'])
            if start <= now or end.date() != start.date() or end.strftime('%H:%M') > last_time or overlaps(start, end, [*nearby, *other]):
                continue
            observed = (provider.available(owner.get('email'), start, end) if owner['status'] == 'resolved' else None) if 'ownershipByDate' in requirement else provider.available((requirement.get('organiser') or {}).get('email'), start, end)
            if observed is False:
                continue
            choices.append({'time': clock, 'verified': observed is True, 'compatibleWithOriginal': not overlaps(start, end, originals),
                            'ownershipResolved': owner['status'] == 'resolved', 'bookable': observed is True and owner['status'] == 'resolved'})
        result[day] = choices
    return result


def assess_preference(requirement, saved, teaching, other, *, provider=None, now=None):
    if not saved or saved.get('date') not in requirement['dates'] or not saved.get('time'):
        return 'needs_rescheduling'
    try:
        start, end = local_interval(saved['date'], saved['time'], requirement['minutes'])
        if (start.weekday() not in requirement.get('allowedWeekdays', range(7)) or
                saved['time'] not in draft_times() or start.date() != end.date() or end.strftime('%H:%M') > policy()['slot_end']):
            return 'needs_rescheduling'
    except (ValueError, TypeError):
        return 'needs_rescheduling'
    now = now or datetime.now(UK)
    if start <= now:
        return 'historical'
    if overlaps(start, end, [*teaching, *other]):
        return 'needs_rescheduling'
    owner = ownership.at(requirement, saved['date'])
    observed = ((provider or DisconnectedAvailability()).available(owner.get('email'), start, end) if owner['status'] == 'resolved' else None) if 'ownershipByDate' in requirement else (provider or DisconnectedAvailability()).available((requirement.get('organiser') or {}).get('email'), start, end)
    return 'needs_rescheduling' if observed is False else 'unverified_preference'


def reconcile(previous, requirements, teaching, *, now=None, provider=None, coaching_scope=None):
    """Only our support preferences change. No academic/report/assignment writes."""
    now = now or datetime.now(UK)
    result = {key: dict(value) for key, value in previous.items()}
    current = {item['id']: item for item in requirements}
    # Project every future, unconfirmed interval to the current duration before
    # checking overlaps. Otherwise a preceding 30-minute preference could conceal
    # a newly introduced conflict. Past records and real bookings stay untouched.
    for key, saved in result.items():
        if (key in current and saved.get('start') and datetime.fromisoformat(saved['start']) > now
                and not saved.get('externalEventId') and saved.get('status') != 'confirmed'):
            try:
                start, end = local_interval(saved['date'], saved['time'], current[key]['minutes'])
                saved.update(start=start.isoformat(), end=end.isoformat(), requirement=dict(current[key]))
            except (ValueError, TypeError, KeyError):
                pass  # assess_preference will flag the invalid preference.
    preserved, affected, superseded = [], [], []
    for key, saved in result.items():
        # Calendar preferences never cancel, move or relabel real bookings.
        if saved.get('externalEventId') or saved.get('status') in ('confirmed','cancelled','historical'):
            preserved.append(key)
            continue
        if saved.get('start') and datetime.fromisoformat(saved['start']) <= now:
            saved['status'] = 'historical'
            continue
        if key.startswith('coaching:') and coaching_scope is not None and (not coaching_scope
                or not coaching_scope['start'] <= (saved.get('date') or '') <= coaching_scope['end']):
            saved['status'] = 'superseded'; superseded.append(key)
            continue
        requirement = current.get(key)
        if requirement is None:
            saved['status'] = 'superseded'; superseded.append(key)
            continue
        other = [event for k, event in result.items() if k != key
                 and (k in current or event.get('externalEventId') or event.get('status') == 'confirmed')
                 and event.get('start') and event.get('status') not in ('superseded', 'needs_rescheduling', 'cancelled')]
        status = assess_preference(requirement, saved, teaching, other, provider=provider, now=now)
        saved['status'] = status
        if status == 'needs_rescheduling':
            affected.append(key)
        else:
            start, end = local_interval(saved['date'], saved['time'], requirement['minutes'])
            saved.update(start=start.isoformat(), end=end.isoformat(), requirement=dict(requirement))
            preserved.append(key)
    added = [key for key in current if key not in result]
    return result, {'preserved': preserved, 'affected': affected, 'added': added, 'superseded': superseded}


def monthly_options(requirements, availability, *, category=None):
    monthly = [item for item in requirements if item['type'] == 'coaching']
    result = []
    for day in range(20, 32):
        dates = [[value for value in item['dates'] if int(value[-2:]) == day] for item in monthly]
        daily = [availability[item['id']].get(values[0], []) if values else [] for item, values in zip(monthly, dates)]
        shared = set.intersection(*(set(v['time'] for v in choices) for choices in daily)) if daily else set()
        valid = bool(monthly) if category == 'marketing' else bool(monthly) and all(daily)
        verified = bool(monthly) and all(daily) and all(all(choice['verified'] for choice in choices) for choices in daily)
        result.append({'day': day, 'disabled': not valid, 'status': 'green' if verified and shared else 'amber' if verified else 'unverified' if valid else 'unavailable',
                       'commonTimes': sorted(shared), 'months': len(monthly),
                       'times': [{'time': clock, 'coverage': sum(any(choice['time'] == clock for choice in choices) for choices in daily),
                                  'compatibleWithBoth': all(any(c['time'] == clock and c['compatibleWithOriginal'] for c in choices) for choices in daily)}
                                 for clock in draft_times()]})
    return result
