"""Programme rules and deterministic provisional recurrences. No external calls.

Availability observations remain the responsibility of scheduling.options; this
module consumes eligible learner times and never asserts participant availability.
"""
from copy import deepcopy
from datetime import date

from .policy import draft_times, local_interval, policy, MARKETING_MCM_FIRST_DAY, MARKETING_MCM_WEEKDAYS
from .availability import overlaps

VERSION = 4
BASE_RULES_VERSION = 3
MARKETING_RULES_VERSION = 6
MARKETING = {'ME_L4', 'MM_L6'}
PROJECT = {'PCP_L6', 'APM_L4'}
PROJECT_MEETING_WEEKDAYS = (2, 3, 4)  # Python weekday: Wednesday through Friday.
WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']


def rules(academic):
    identity = academic.get('confirmedProgrammeId')
    category = 'marketing' if identity in MARKETING else 'project' if identity in PROJECT else 'unknown'
    return {'version': VERSION if category == 'project' else MARKETING_RULES_VERSION if category == 'marketing' else BASE_RULES_VERSION,
            'programmeId': identity, 'category': category, 'meetingMinutes': policy()['meeting_minutes'],
            'reviewPreferenceMode':'week_weekday', 'reviewPreferenceVersion':1, 'reviewWeekdays':review_weekdays(category),
            **({'coachingWindowStartDay': MARKETING_MCM_FIRST_DAY, 'coachingRecurrence': 'weekday',
                'coachingWeekdays': list(MARKETING_MCM_WEEKDAYS)} if category == 'marketing' else {}),
            'weekdays': list(PROJECT_MEETING_WEEKDAYS) if category == 'project' else list(range(7)) if category == 'marketing' else []}


def participants(kind, category='marketing'):
    responsible = 'Tutor' if category == 'project' else 'Skills Coach'
    return ['Learner', responsible, 'Manager'] if kind == 'progress' else ['Learner', responsible]


def review_weekdays(category):
    # Intersect the existing programme restriction with the explicitly required
    # weekend exclusion. Tutor working hours further restrict these dates.
    existing=PROJECT_MEETING_WEEKDAYS if category=='project' else range(7) if category=='marketing' else ()
    return [day for day in existing if day<5]


def review_pattern(key):
    if not isinstance(key,str) or not key.startswith('week:'):
        return None
    parts=key.split(':')
    if len(parts)!=3 or parts[1] not in ('1','2') or parts[2] not in {str(n) for n in range(7)}:
        raise ValueError('Choose the first or second review week and a valid weekday.')
    return int(parts[1]),int(parts[2])


def meeting_reference(required, preferences, kind):
    return next(iter(sorted((item for item in required if item['type']==kind and item['dates']
        and not preferences.get(item['id'],{}).get('externalEventId')
        and preferences.get(item['id'],{}).get('status') not in ('confirmed','historical')),
        key=lambda item:(item.get('month',item.get('windowStart','')),item['id']))), None)


def marketing_reference(required, preferences):
    return meeting_reference(required,preferences,'coaching')


def weekday_reference(key):
    """New keys encode weekday AND exact reference date; numeric keys stay legacy.

    Both forms fit the existing JSON contract without changing persisted dates.
    """
    if not isinstance(key,str) or not key.startswith('weekday:'):
        return None
    try:
        _, weekday, raw = key.split(':',2)
        day = date.fromisoformat(raw)
        if raw != day.isoformat() or weekday != str(day.weekday()) or day.day < MARKETING_MCM_FIRST_DAY:
            raise ValueError()
        return day
    except (ValueError, TypeError):
        raise ValueError('Choose a valid weekday and reference date inside the monthly window.') from None


def choices(category, kind, *, reference=None):
    if category == 'unknown':
        return []
    if kind == 'coaching':
        if category == 'project':
            return [{'key': f'{period}:{weekday}', 'label': f'{WEEKDAYS[weekday]} — {label}'}
                    for period, label in [('last', 'Last week of month'), ('next', 'First week of next month')]
                    for weekday in PROJECT_MEETING_WEEKDAYS]
        return [{'key': f'weekday:{day.weekday()}:{raw}', 'label': f'{WEEKDAYS[day.weekday()]} — {day.day} {day:%b}',
                 'referenceDate':raw, 'weekday':day.weekday()}
                for raw in (reference or {}).get('dates',[]) for day in [date.fromisoformat(raw)]]
    if reference:
        return [{'key':f'week:{1 if day.day<=7 else 2}:{day.weekday()}',
                 'label':f'{WEEKDAYS[day.weekday()]} — {day.day} {day:%b}', 'referenceDate':raw,
                 'week':1 if day.day<=7 else 2,'weekday':day.weekday()}
                for raw in reference.get('calendarDates',reference['dates']) for day in [date.fromisoformat(raw)]]
    return [{'key': str(day), 'label': WEEKDAYS[day]} for day in review_weekdays(category)]


def candidate_dates(item, key, category):
    if item['type'] == 'progress':
        pattern=review_pattern(key)
        if pattern:
            week,weekday=pattern
            return [day for day in item['dates'] if date.fromisoformat(day).weekday()==weekday and (1 if int(day[-2:])<=7 else 2)==week][:1]
        return [day for day in item['dates'] if str(date.fromisoformat(day).weekday()) == key]
    if category == 'marketing':
        reference = weekday_reference(key)
        if reference:
            if reference.weekday() not in MARKETING_MCM_WEEKDAYS:
                return []
            if reference.strftime('%Y-%m') == item['month']:
                return [reference.isoformat()] if reference.isoformat() in item['dates'] else []
            # Do not search availability for a different occurrence to conceal a
            # busy preferred appointment. Exceptions always require learner input.
            return [day for day in item['dates'] if date.fromisoformat(day).weekday()==reference.weekday()][:1]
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
        if not isinstance(value.get('key'),str):
            raise ValueError('Choose a valid recurring day pattern.')
        reference = weekday_reference(value.get('key')) if category=='marketing' and kind=='coaching' else None
        review=review_pattern(value.get('key')) if kind=='progress' else None
        valid_marketing = reference and reference.weekday() in MARKETING_MCM_WEEKDAYS or value.get('key') in {str(day) for day in range(MARKETING_MCM_FIRST_DAY,32)}
        if not (valid_marketing if category=='marketing' and kind=='coaching' else review[1] in review_weekdays(category) if review else value.get('key') in {choice['key'] for choice in choices(category, kind)}):
            raise ValueError('This recurring day is not eligible for the confirmed programme.')
        if value.get('time') not in draft_times():
            raise ValueError('Choose a valid provisional UK time.')
        exceptions = value.get('exceptions', {})
        if not isinstance(exceptions, dict) or any(not isinstance(k, str) for k in exceptions):
            raise ValueError('Explicit time exceptions must identify the meeting and an eligible UK time.')
        for exception in exceptions.values():
            if isinstance(exception, str) and exception in draft_times():
                continue  # Existing time-only PR/project and legacy MCM values.
            if not (kind=='progress' or kind=='coaching' and category=='marketing') or not isinstance(exception, dict) or not exception or set(exception) - {'date', 'time'}:
                raise ValueError('Only Marketing MCM and Progress Review exceptions may select an individual date and time.')
            if 'time' in exception and (not isinstance(exception['time'], str) or exception['time'] not in draft_times()):
                raise ValueError('Choose an eligible UK time for the monthly meeting.')
            if 'date' in exception:
                try:
                    if not isinstance(exception['date'], str) or date.fromisoformat(exception['date']).isoformat() != exception['date']:
                        raise ValueError()
                except (ValueError, TypeError):
                    raise ValueError('Choose a valid calendar date for the monthly meeting.') from None
        result[kind] = {'key': value['key'], 'time': value['time'], 'exceptions': deepcopy(exceptions)}
    return result


def generate(requirements, availability, preferences, recurring, category, *, selections=None):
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
    if selections is not None and (category not in ('marketing','project') or not isinstance(selections, dict) or set(selections) - all_ids):
        raise ValueError('Preserved appointments must belong to the current meeting schedule.')
    for value in (selections or {}).values():
        if not isinstance(value, dict) or set(value) != {'date', 'time'} or not all(isinstance(v, str) for v in value.values()):
            raise ValueError('Each preserved appointment needs an explicit date and time.')
    for kind, spec in recurring.items():
        if set(spec['exceptions']) - {item['id'] for item in selected if item['type'] == kind}:
            raise ValueError('A time exception does not belong to the current recurring requirements.')
    # Solve the whole set before proposing exceptions. A flexible review must
    # not consume the only Tuesday another review can use. Dates remain in
    # ascending order, and no time/day is changed by this search.
    candidates = {}
    def requested(item):
        spec = recurring[item['type']]
        exception = spec['exceptions'].get(item['id'], {})
        clock = exception if isinstance(exception, str) else exception.get('time', spec['time'])
        days = ([exception['date']] if isinstance(exception, dict) and exception.get('date') else candidate_dates(item, spec['key'], category))
        return [day for day in days if day in item['dates'] and not (category=='marketing' and item['type']=='coaching'
            and date.fromisoformat(day).weekday() not in MARKETING_MCM_WEEKDAYS) and not
            (item['type']=='progress' and date.fromisoformat(day).weekday() not in review_weekdays(category))], clock
    for item in selected:
        days, clock = requested(item)
        retained = (selections or {}).get(item['id'])
        candidates[item['id']] = []
        for day in days:
            if retained and retained != {'date': day, 'time': clock}:
                continue  # Explicitly preserved choices are never moved.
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
    for item in sorted(selected, key=lambda r: (r['id'] not in (selections or {}), r['dates'][-1] if r['dates'] else '9999', r['type'], r['id'])):
        spec = recurring[item['type']]
        days, clock = requested(item)
        def eligible(day, at):
            if category=='marketing' and item['type']=='coaching' and date.fromisoformat(day).weekday() not in MARKETING_MCM_WEEKDAYS:
                return False
            if item['type']=='progress' and date.fromisoformat(day).weekday() not in review_weekdays(category):
                return False
            if not any(slot['time'] == at for slot in availability[item['id']].get(day, [])):
                return False
            start, end = local_interval(day, at, item['minutes'])
            return not overlaps(start, end, occupied)
        chosen = next((choice['date'] for choice in candidates[item['id']] if eligible(choice['date'], clock)), None)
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
                           'alternativeTimes': alternatives,
                           **({'alternativeDates': {day: sorted({slot['time'] for slot in availability[item['id']].get(day, []) if eligible(day, slot['time'])})
                                for day in item['dates'] if any(eligible(day, slot['time']) for slot in availability[item['id']].get(day, []))}}
                              if item['type']=='progress' or category == 'marketing' and item['type'] == 'coaching' else {})})
    return {'preferences': result, 'issues': issues, 'complete': len(result) == len(all_ids),
            'status': 'provisional_unverified', 'recurring': recurring}


def recurring_options(required, availability, preferences, category):
    result = {}
    for kind in ('coaching', 'progress'):
        confirmed = {key for key, value in preferences.items() if value.get('externalEventId') or value.get('status') == 'confirmed'
                     or (kind=='progress' or category=='marketing' and kind=='coaching') and value.get('status')=='historical'}
        items = [item for item in required if item['type'] == kind and item['id'] not in confirmed]
        own_ids = {item['id'] for item in items}
        other = [value for key, value in preferences.items() if key not in own_ids and value.get('start')
                 and value.get('status') not in ('superseded', 'needs_rescheduling', 'cancelled')]
        rows = []
        reference=meeting_reference(required,preferences,kind) if kind=='progress' or category=='marketing' and kind=='coaching' else None
        for choice in choices(category, kind, reference=reference):
            # A day can be eligible even if preferred times need explicit exceptions.
            daily = [[slot for day in candidate_dates(item, choice['key'], category)
                      for slot in availability[item['id']].get(day, [])
                      if not overlaps(*local_interval(day, slot['time'], item['minutes']), other)] for item in items]
            # Marketing preferences are a starting point, with explicit monthly
            # exceptions. One short/busy month must not disable the global day.
            valid = (bool(items) and choice['weekday'] in review_weekdays(category) and choice['referenceDate'] in reference['dates'] if kind=='progress' and reference else
                     bool(items) and choice['weekday'] in MARKETING_MCM_WEEKDAYS if category == 'marketing' and kind == 'coaching' else bool(items) and all(daily))
            rows.append({**choice, 'disabled': not valid,
                'reason': '' if valid else 'This day cannot cover every required meeting within its scheduling window.',
                'times': [{'time': clock, 'coverage': sum(any(s['time'] == clock for s in slots) for slots in daily),
                           'total': len(items)} for clock in draft_times()]})
        result[kind] = rows
    return result
