"""Programme rules and deterministic provisional recurrences. No external calls.

Availability observations remain the responsibility of scheduling.options; this
module consumes eligible learner times and never asserts participant availability.
"""
from copy import deepcopy
from datetime import date

from .policy import draft_times, local_interval, policy
from .availability import overlaps

VERSION = 4
BASE_RULES_VERSION = 3  # Marketing and unknown-programme rules are unchanged.
MARKETING = {'ME_L4', 'MM_L6'}
PROJECT = {'PCP_L6', 'APM_L4'}
PROJECT_MEETING_WEEKDAYS = (2, 3, 4)  # Python weekday: Wednesday through Friday.
WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']


def rules(academic):
    identity = academic.get('confirmedProgrammeId')
    category = 'marketing' if identity in MARKETING else 'project' if identity in PROJECT else 'unknown'
    return {'version': VERSION if category == 'project' else BASE_RULES_VERSION,
            'programmeId': identity, 'category': category, 'meetingMinutes': policy()['meeting_minutes'],
            'weekdays': list(PROJECT_MEETING_WEEKDAYS) if category == 'project' else list(range(7)) if category == 'marketing' else []}


def participants(kind, category='marketing'):
    responsible = 'Tutor' if category == 'project' else 'Skills Coach'
    return ['Learner', responsible, 'Manager'] if kind == 'progress' else ['Learner', responsible]


def choices(category, kind):
    if category == 'unknown':
        return []
    if kind == 'coaching':
        if category == 'project':
            return [{'key': f'{period}:{weekday}', 'label': f'{WEEKDAYS[weekday]} — {label}'}
                    for period, label in [('last', 'Last week of month'), ('next', 'First week of next month')]
                    for weekday in PROJECT_MEETING_WEEKDAYS]
        return [{'key': str(day), 'label': f'Day {day}'} for day in range(22, 32)]
    return [{'key': str(day), 'label': WEEKDAYS[day]}
            for day in (PROJECT_MEETING_WEEKDAYS if category == 'project' else range(7))]


def candidate_dates(item, key, category):
    if item['type'] == 'progress':
        return [day for day in item['dates'] if str(date.fromisoformat(day).weekday()) == key]
    if category == 'marketing':
        return [day for day in item['dates'] if str(int(day[-2:])) == key]
    period, weekday = key.split(':')
    return [day for day in item['dates'] if date.fromisoformat(day).weekday() == int(weekday)
            and (day[:7] == item['month']) == (period == 'last')]


def normalize(raw, category):
    if not isinstance(raw, dict) or set(raw) - {'coaching', 'progress'}:
        raise ValueError('Provide only MCM and Progress Review recurring preferences.')
    result = {}
    for kind, value in raw.items():
        if not isinstance(value, dict) or set(value) - {'key', 'time', 'exceptions'}:
            raise ValueError('A recurring preference needs a day pattern and preferred time.')
        if value.get('key') not in {choice['key'] for choice in choices(category, kind)}:
            raise ValueError('This recurring day is not eligible for the confirmed programme.')
        if value.get('time') not in draft_times():
            raise ValueError('Choose a valid provisional UK time.')
        exceptions = value.get('exceptions', {})
        if not isinstance(exceptions, dict) or any(not isinstance(k, str) or v not in draft_times() for k, v in exceptions.items()):
            raise ValueError('Explicit time exceptions must identify the meeting and an eligible UK time.')
        result[kind] = {'key': value['key'], 'time': value['time'], 'exceptions': deepcopy(exceptions)}
    return result


def generate(requirements, availability, preferences, recurring, category):
    """Earliest eligible dates, ordered by deadline, reserving distinct meetings.

    Existing meetings outside the requested recurrence types remain constraints.
    This function returns candidates only; the caller must reject incomplete plans.
    """
    selected = [item for item in requirements if item['type'] in recurring]
    ids = {item['id'] for item in selected}
    occupied = [value for key, value in preferences.items() if key not in ids
                and value.get('start') and value.get('status') not in ('superseded', 'needs_rescheduling', 'cancelled')]
    result, issues = {}, []
    all_ids = {item['id'] for item in selected}
    for kind, spec in recurring.items():
        if set(spec['exceptions']) - {item['id'] for item in selected if item['type'] == kind}:
            raise ValueError('A time exception does not belong to the current recurring requirements.')
    # Solve the whole set before proposing exceptions. A flexible review must
    # not consume the only Tuesday another review can use. Dates remain in
    # ascending order, and no time/day is changed by this search.
    candidates = {}
    for item in selected:
        spec = recurring[item['type']]
        clock = spec['exceptions'].get(item['id'], spec['time'])
        candidates[item['id']] = []
        for day in candidate_dates(item, spec['key'], category):
            if any(s['time'] == clock for s in availability[item['id']].get(day, [])):
                start, end = local_interval(day, clock, item['minutes'])
                if not overlaps(start, end, occupied):
                    candidates[item['id']].append({'date':day, 'time':clock, 'start':start.isoformat(), 'end':end.isoformat()})
    attempts = 0
    def search(remaining, reserved):
        nonlocal attempts
        attempts += 1
        if attempts > 10000:
            return None  # Never claim an unchecked plan is valid.
        if not remaining:
            return {}
        possible = {r['id']: [c for c in candidates[r['id']] if not overlaps(
            *local_interval(c['date'], c['time'], r['minutes']), reserved)] for r in remaining}
        item = min(remaining, key=lambda r: (len(possible[r['id']]), r['dates'][-1] if r['dates'] else '9999', r['id']))
        for choice in possible[item['id']]:
            tail = search([r for r in remaining if r['id'] != item['id']], reserved + [choice])
            if tail is not None:
                return {item['id']: choice, **tail}
        return None
    solved = search(selected, occupied)
    if solved is not None:
        for item in selected:
            choice = solved[item['id']]
            result[item['id']] = {**choice, 'status':'unverified_preference',
                'requirement': {k:v for k,v in item.items() if k != 'options'},
                'timeException':choice['time'] != recurring[item['type']]['time'], 'externalEventId':None}
        return {'preferences':result, 'issues':[], 'complete':True, 'status':'provisional_unverified', 'recurring':recurring}
    for item in sorted(selected, key=lambda r: (r['dates'][-1] if r['dates'] else '9999', r['type'], r['id'])):
        spec = recurring[item['type']]
        clock = spec['exceptions'].get(item['id'], spec['time'])
        days = candidate_dates(item, spec['key'], category)
        def eligible(day, at):
            if not any(slot['time'] == at for slot in availability[item['id']].get(day, [])):
                return False
            start, end = local_interval(day, at, item['minutes'])
            return not overlaps(start, end, occupied)
        chosen = next((day for day in days if eligible(day, clock)), None)
        if chosen:
            start, end = local_interval(chosen, clock, item['minutes'])
            result[item['id']] = {'date': chosen, 'time': clock, 'start': start.isoformat(), 'end': end.isoformat(),
                'status': 'unverified_preference', 'requirement': {k: v for k, v in item.items() if k != 'options'},
                'timeException': clock != spec['time'], 'externalEventId': None}
            occupied.append(result[item['id']])
        else:
            alternatives = sorted({slot['time'] for day in days for slot in availability[item['id']].get(day, [])
                                   if eligible(day, slot['time'])})
            issues.append({'id': item['id'], 'title': item['title'], 'reason': 'No eligible date for this recurring day inside the scheduling boundaries.' if not days
                           else 'The preferred time conflicts with a known learner commitment or another required meeting.',
                           'alternativeTimes': alternatives})
    return {'preferences': result, 'issues': issues, 'complete': len(result) == len(all_ids),
            'status': 'provisional_unverified', 'recurring': recurring}


def recurring_options(required, availability, preferences, category):
    result = {}
    for kind in ('coaching', 'progress'):
        confirmed = {key for key, value in preferences.items() if value.get('externalEventId') or value.get('status') == 'confirmed'}
        items = [item for item in required if item['type'] == kind and item['id'] not in confirmed]
        own_ids = {item['id'] for item in items}
        other = [value for key, value in preferences.items() if key not in own_ids and value.get('start')
                 and value.get('status') not in ('superseded', 'needs_rescheduling', 'cancelled')]
        rows = []
        for choice in choices(category, kind):
            # A day can be eligible even if preferred times need explicit exceptions.
            daily = [[slot for day in candidate_dates(item, choice['key'], category)
                      for slot in availability[item['id']].get(day, [])
                      if not overlaps(*local_interval(day, slot['time'], item['minutes']), other)] for item in items]
            valid = bool(items) and all(daily)
            rows.append({**choice, 'disabled': not valid,
                'reason': '' if valid else 'This day cannot cover every required meeting within its scheduling window.',
                'times': [{'time': clock, 'coverage': sum(any(s['time'] == clock for s in slots) for slots in daily),
                           'total': len(items)} for clock in draft_times()]})
        result[kind] = rows
    return result
