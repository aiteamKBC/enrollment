"""Learner-scoped, signed short-lived availability; no shared snapshot storage."""
from datetime import datetime, date, timedelta
import time

from django.core import signing
from django.db import connections
from django.utils import timezone

from . import recurring, ownership, occurrences
from .graph_availability import Provider, Unavailable
from .policy import UK, local_interval

FRESH_SECONDS = 60
SALT = 'personal-calendar-availability-v1'


def internal_intervals(resources, start, end, *, calendar_id=None, using='default', now=None):
    """Same indexed reservation membership/overlap predicate as protect_slots.

    Return only responsible resource and exact occupied intervals, no learner,
    event titles, requirement snapshots, or calendar revision JSON.
    """
    if not resources:
        return {}
    now = now or timezone.now()
    c = connections[using]
    keys = sorted(resources)
    from .reservations import resource_predicate
    contains,resource_params = resource_predicate(keys)
    result = {key: [] for key in keys}
    for model in occurrences.MODELS:
        table = c.ops.quote_name(model._meta.db_table)
        # Include confirmed occurrences even if their internal lease is absent;
        # ownership JSON is scoped by exact staff UUID and overlapping dates.
        sql = f'''SELECT DISTINCT resource.key,m.start_at,m.end_at FROM {table} m
            JOIN "curriculum"."personal_calendar_meeting_reservations" r
              ON r.calendar_id=m.calendar_id AND r.learner_id=m.learner_id
            CROSS JOIN unnest(%s::text[]) resource(key)
            WHERE m.start_at<%s AND m.end_at>%s AND m.calendar_id<>%s AND m.required
              AND m.status IN ('unverified_preference','availability_verified','confirmed','historical')
              AND r.status IN ('temporarily_reserved','confirmed_internally')
              AND (r.status='confirmed_internally' OR r.expires_at>%s)
              AND ({contains}) AND r.occurrence_ids ? m.id::text
              AND (r.resource_bindings -> m.id::text) ? resource.key
            UNION
            SELECT 'staff:'||(m.metadata->'ownership'->>'staffUuid'),m.start_at,m.end_at
            FROM {table} m WHERE m.start_at<%s AND m.end_at>%s AND m.calendar_id<>%s
              AND m.required AND m.status='confirmed'
              AND ('staff:'||(m.metadata->'ownership'->>'staffUuid'))=ANY(%s::text[])'''
        params = [keys, end, start, calendar_id or -1, now]+resource_params+[end,start,calendar_id or -1,keys]
        with c.cursor() as cursor:
            cursor.execute(sql, params)
            for key, begins, finishes in cursor.fetchall():
                result[key].append((begins, finishes))
    from .manager_review import staged_intervals
    for key,values in staged_intervals(resources,start,end,calendar_id=calendar_id,using=using,now=now).items():
        result[key].extend(values)
    return result


def scope(current):
    dates, resources, problems = {}, set(), []
    protected = {i['requirementId'] for i in current.get('ownershipIssues', []) if i.get('protected')}
    for item in current['requirements']:
        if item['id'] in protected:
            problems.append({'requirementId':item['id'],'code':'ownership_commitment_review','message':'Existing staff ownership commitments require review.'})
            continue
        for day, owner in item.get('ownershipByDate', {}).items():
            if owner.get('status') != 'resolved' or not owner.get('email'):
                problems.append({'requirementId':item['id'], 'code': owner.get('code', 'mailbox_missing'),
                                 'message':'Responsible staff ownership or mailbox requires review.'})
                continue
            dates.setdefault(owner['email'].casefold(), set()).add(date.fromisoformat(day))
            resources.add('staff:'+owner['staffUuid'])
    return dates, resources, list({(p['requirementId'],p['code']):p for p in problems}.values())


def filter_options(current, allowed, *, now=None):
    """Every reuse rechecks live internal reservations without another Graph call."""
    now = now or timezone.now()
    _, resources, _ = scope(current)
    all_days = [day for item in current['requirements'] for day in item['dates']]
    if resources and all_days:
        intervals = internal_intervals(resources, datetime.fromisoformat(min(all_days)).replace(tzinfo=UK),
            datetime.fromisoformat(max(all_days)).replace(tzinfo=UK)+timedelta(days=1),
            calendar_id=current.get('calendarId'), now=now)
    else:
        intervals = {}
    filtered = {}
    protected = {i['requirementId'] for i in current.get('ownershipIssues', []) if i.get('protected')}
    from .scheduling import options
    for item in current['requirements']:
        eligible = options(item, current['snapshot']['teaching'], [], {}, now=now)
        filtered[item['id']] = {}
        for day, slots in eligible.items():
            owner = ownership.at(item, day)
            permitted = set(allowed.get(item['id'], {}).get(day, []))
            candidates = []
            for slot in slots:
                start, end = local_interval(day, slot['time'], item['minutes'])
                occupied = intervals.get('staff:'+str(owner.get('staffUuid')), [])
                if (item['id'] not in protected and owner['status'] == 'resolved' and slot['time'] in permitted and start > now
                        and not any(a < end and start < b for a,b in occupied)):
                    candidates.append({**slot,'verified':True,'bookable':True,'ownershipResolved':True})
            filtered[item['id']][day] = candidates
    return filtered


def fetch(current, kind, learner_id, actor, *, provider=None):
    if current.get('status') != 'ready':
        raise Unavailable('academic_schedule_unavailable')
    if current.get('supportPeriod', {}).get('status') == 'unavailable':
        raise Unavailable('academic_schedule_incomplete')
    if any(connections[alias].in_atomic_block for alias in ('default','enrolment')):
        raise RuntimeError('Graph retrieval must run outside database transactions.')
    began = time.perf_counter()
    checked = timezone.now()
    dates, _, problems = scope(current)
    provider = provider or (Provider() if dates else None)
    if provider:
        provider.load(dates)
        from .holds import own_availability
        provider=own_availability(current,kind,learner_id,provider)
    allowed = {}
    from .scheduling import options
    for item in current['requirements']:
        slots = options(item, current['snapshot']['teaching'], [], {}, provider=provider, now=checked)
        allowed[item['id']] = {day: [s['time'] for s in values if s['verified'] and s.get('ownershipResolved')]
                               for day, values in slots.items()}
    if not current['sessionCoverageComplete']:
        allowed = {}
        problems.append({'requirementId':'teaching','code':'teaching_schedule_incomplete',
                         'message':'The learner teaching schedule must be complete before free meeting times can be verified.'})
    failures = []
    for box, codes in (provider.failures.items() if provider else []):
        # Expose affected requirement IDs, never mailbox/event content.
        affected = {r['id'] for r in current['requirements'] for o in r.get('ownershipByDate', {}).values()
                    if str(o.get('email','')).casefold()==box}
        failures.extend({'requirementId': identity, 'code': code, 'message':'Staff mailbox access, working hours or calendar coverage requires review.'}
                        for identity in sorted(affected) for code in sorted(codes))
    options_by_id = filter_options(current, allowed, now=checked)
    if (timezone.now()-checked).total_seconds() >= FRESH_SECONDS:
        raise Unavailable('freshness_budget')
    token = signing.dumps({'kind':kind,'learner':learner_id,'actor':actor,'context':current['contextKey'],
        'checked':checked.timestamp(),'allowed':allowed}, salt=SALT, compress=True)
    ready = not problems and not failures and bool(dates) and current['sessionCoverageComplete']
    return {'status':'ready' if ready else 'attention_required','checkedAt':checked.isoformat(),
        'expiresAt':(checked+timedelta(seconds=FRESH_SECONDS)).isoformat(),'freshSeconds':FRESH_SECONDS,
        'token':token,'contextKey':current['contextKey'],
        'recurringOptions':recurring.recurring_options(current['requirements'], options_by_id, current['preferences'], current['schedulingRules']['category']),
        'appointmentOptions':{item['id']: {day: [slot['time'] for slot in slots] for day, slots in options_by_id[item['id']].items() if slots}
            for item in current['requirements'] if item['type']=='progress' or item['type']=='coaching' and current['schedulingRules']['category']=='marketing'},
        'issues':problems+failures, 'managerAvailability':'not_checked','bookingStatus':'not_booked',
        'metrics':{'elapsedMs':round((time.perf_counter()-began)*1000),'mailboxes':len(dates),
                   **(provider.client.metrics if provider and hasattr(provider,'client') else {})}}


def restore(token, current, kind, learner_id, actor):
    try:
        if not isinstance(token,str) or len(token)>1_000_000:
            raise ValueError()
        value = signing.loads(token, salt=SALT, max_age=FRESH_SECONDS)
        if (value['kind'], value['learner'], value['actor'], value['context']) != (kind, learner_id, actor, current['contextKey']):
            raise ValueError()
        if not 0 <= timezone.now().timestamp()-value['checked'] <= FRESH_SECONDS:
            raise ValueError()
        return filter_options(current, value['allowed'])
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        raise ValueError('Staff availability expired or the assignments changed. Refresh availability before choosing meetings.') from None


def fresh_revalidation(kind, learner_id, actor):
    """Future reservation preflight. No DB locks while waiting on Graph.

    Caller must still compare context and use protect_slots/resource locks inside
    its write transaction. This function never creates/activates a reservation.
    """
    from .service import build
    return fetch(build(kind, learner_id), kind, learner_id, actor)
