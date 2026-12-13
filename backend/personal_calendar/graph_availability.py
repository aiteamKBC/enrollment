"""App-only getSchedule reader. Never performs event/subscription writes.

Only in-flight work and expiring OAuth tokens are shared in this worker. Complete
free/busy observations live only in the requesting interaction, never a cache.
"""
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
import math
import os
from threading import Lock, BoundedSemaphore
import time as clock
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests

UTC = timezone.utc
MAX_ENTITIES = 20
MAX_JOBS = 96
TIMEOUT = (3, 10)
_network = BoundedSemaphore(4)
_flights_lock = Lock()
_flights = {}
_token_lock = Lock()
_tokens = {}

# CLDR global territory mappings; unknown identifiers fail closed. In particular,
# Middle East Standard Time is Beirut, not Cairo or a fixed +02:00 offset.
WINDOWS_ZONES = {'UTC': 'UTC', 'GMT Standard Time': 'Europe/London',
    'Middle East Standard Time': 'Asia/Beirut', 'Egypt Standard Time': 'Africa/Cairo',
    'Arab Standard Time': 'Asia/Riyadh', 'Arabian Standard Time': 'Asia/Dubai',
    'Jordan Standard Time': 'Asia/Amman', 'Israel Standard Time': 'Asia/Jerusalem',
    'Turkey Standard Time': 'Europe/Istanbul', 'W. Europe Standard Time': 'Europe/Berlin',
    'Central Europe Standard Time': 'Europe/Budapest', 'Romance Standard Time': 'Europe/Paris',
    'Eastern Standard Time': 'America/New_York', 'Central Standard Time': 'America/Chicago',
    'Mountain Standard Time': 'America/Denver', 'Pacific Standard Time': 'America/Los_Angeles',
    'India Standard Time': 'Asia/Kolkata', 'Pakistan Standard Time': 'Asia/Karachi',
    'Singapore Standard Time': 'Asia/Singapore', 'Tokyo Standard Time': 'Asia/Tokyo',
    'AUS Eastern Standard Time': 'Australia/Sydney', 'E. Australia Standard Time': 'Australia/Brisbane',
    'South Africa Standard Time': 'Africa/Johannesburg', 'FLE Standard Time': 'Europe/Kyiv'}


class Unavailable(ValueError):
    def __init__(self, code='graph_unavailable'):
        self.code = code
        super().__init__('Staff calendar availability could not be verified. Retry or contact the enrolment team.')


def zone(name):
    if not isinstance(name, str):
        raise Unavailable('timezone_configuration')
    try:
        return ZoneInfo(WINDOWS_ZONES.get(name, name))
    except (ZoneInfoNotFoundError, ValueError):
        raise Unavailable('timezone_configuration') from None


def instant(value):
    try:
        result = datetime.fromisoformat(value['dateTime'].replace('Z', '+00:00'))
        if result.tzinfo is None:
            result = result.replace(tzinfo=zone(value['timeZone']))
            if result.utcoffset() != result.replace(fold=1).utcoffset() or result.astimezone(UTC).astimezone(result.tzinfo).replace(tzinfo=None) != result.replace(tzinfo=None):
                raise Unavailable('ambiguous_calendar_time')
        return result.astimezone(UTC)
    except (KeyError, TypeError, ValueError):
        raise Unavailable('invalid_calendar_interval') from None


def configuration():
    # The standalone service already loads backend/.env. These are the verified
    # PR & MCM names, not the LMS's GRAPH_* settings or delegated OAuth client.
    result = {key: os.environ.get(name, '').strip() for key, name in (
        ('tenant', 'MICROSOFT_TENANT_ID'), ('client', 'MICROSOFT_CLIENT_ID'),
        ('secret', 'MICROSOFT_CLIENT_SECRET'), ('scope', 'MICROSOFT_GRAPH_SCOPE'),
        ('base', 'MICROSOFT_GRAPH_BASE_URL'))}
    if not all(result.values()) or result['scope'] != 'https://graph.microsoft.com/.default' or result['base'].rstrip('/') != 'https://graph.microsoft.com/v1.0':
        raise Unavailable('graph_configuration')
    if any(c not in '0123456789abcdefABCDEF-' for c in result['tenant']):
        raise Unavailable('graph_configuration')
    return result


def singleflight(key, operation):
    with _flights_lock:
        future = _flights.get(key)
        leader = future is None
        if leader:
            future = _flights[key] = Future()
    if not leader:
        return future.result(timeout=100)
    try:
        result = operation()
        future.set_result(result)
        return result
    except Exception as exc:
        future.set_exception(exc)
        raise
    finally:
        with _flights_lock:
            if _flights.get(key) is future:
                del _flights[key]


class Client:
    def __init__(self, config=None, transport=None, sleep=None):
        self.config = config or configuration()
        self.transport = transport or requests.post
        self.sleep = sleep or clock.sleep
        self.key = hashlib.sha256(json.dumps(self.config, sort_keys=True).encode()).hexdigest()
        self.metrics = {'tokenRequests': 0, 'tokenReuses': 0, 'scheduleRequests': 0, 'retryRequests': 0}
        self.metrics_lock = Lock()

    def count(self, key):
        with self.metrics_lock:
            self.metrics[key] += 1

    def token(self):
        with _token_lock:
            cached = _tokens.get(self.key)
            if cached and cached[1] > clock.monotonic():
                self.count('tokenReuses')
                return cached[0]
            data = {'grant_type': 'client_credentials', 'client_id': self.config['client'],
                    'client_secret': self.config['secret'], 'scope': self.config['scope']}
            response = self.post('https://login.microsoftonline.com/'+self.config['tenant']+'/oauth2/v2.0/token', data=data)
            try:
                token, expiry = response['access_token'], float(response['expires_in'])
                if not isinstance(token, str) or not token or expiry <= 0:
                    raise ValueError()
            except (KeyError, TypeError, ValueError):
                raise Unavailable('token_invalid') from None
            _tokens[self.key] = (token, clock.monotonic()+max(0, expiry-min(120, expiry/4)))
            return token

    def post(self, url, **kwargs):
        for attempt in range(3):
            try:
                if url.endswith('/calendar/getSchedule'):
                    self.count('scheduleRequests')
                elif url.endswith('/oauth2/v2.0/token'):
                    self.count('tokenRequests')
                with _network:
                    response = self.transport(url, timeout=TIMEOUT, allow_redirects=False, **kwargs)
                if response.status_code == 200:
                    result = response.json()
                    if not isinstance(result, dict):
                        raise Unavailable('invalid_response')
                    return result
                try:
                    excessive = str(response.json().get('error', {}).get('code')) == '5006'
                except (TypeError, AttributeError, ValueError):
                    excessive = False
                if excessive:
                    raise Unavailable('too_many_entries')
                if response.status_code == 401:
                    raise Unavailable('graph_authentication')
                if response.status_code not in (429, 500, 502, 503, 504):
                    raise Unavailable('mailbox_access' if response.status_code in (403, 404) else 'graph_response')
                raw = response.headers.get('Retry-After', '')
                try:
                    delay = float(raw) if raw else 0.5 * (2**attempt)
                except ValueError:
                    try:
                        delay = (parsedate_to_datetime(raw)-datetime.now(UTC)).total_seconds()
                    except (TypeError, ValueError):
                        raise Unavailable('throttled') from None
                if delay > 3:
                    raise Unavailable('throttled')
            except (requests.RequestException, ValueError) as exc:
                if isinstance(exc, Unavailable):
                    raise
                delay = 0.5 * (2**attempt)
            if attempt == 2:
                raise Unavailable('retry_exhausted')
            self.count('retryRequests'); self.sleep(max(0, delay))
        raise Unavailable()

    def schedules(self, mailboxes, start, end):
        mailboxes = tuple(sorted(set(m.casefold() for m in mailboxes)))
        if not mailboxes or len(mailboxes) > MAX_ENTITIES or not timedelta(0) < end-start < timedelta(days=62):
            raise Unavailable('invalid_request_scope')
        def retrieve():
            for attempt in range(2):
                access_token=self.token()
                try:
                    raw = self.post(self.config['base'].rstrip('/')+'/users/'+quote(mailboxes[0], safe='')+'/calendar/getSchedule',
                        headers={'Authorization': 'Bearer '+access_token, 'Prefer': 'outlook.timezone="UTC"'},
                        json={'schedules': list(mailboxes), 'startTime': {'dateTime': start.astimezone(UTC).replace(tzinfo=None).isoformat(), 'timeZone': 'UTC'},
                              'endTime': {'dateTime': end.astimezone(UTC).replace(tzinfo=None).isoformat(), 'timeZone': 'UTC'}, 'availabilityViewInterval': 5})
                    break
                except Unavailable as exc:
                    if exc.code!='graph_authentication' or attempt:
                        raise
                    with _token_lock:
                        cached=_tokens.get(self.key)
                        if cached and cached[0]==access_token:
                            _tokens.pop(self.key,None)
            # Discard subject/location/private properties immediately. They never
            # leave this transport boundary, enter a token, or get logged.
            result = {}
            if raw.get('@odata.nextLink') or not isinstance(raw.get('value'), list):
                raise Unavailable('incomplete_coverage')
            for row in raw['value']:
                if not isinstance(row, dict):
                    raise Unavailable('invalid_mailbox_response')
                identity = str(row.get('scheduleId', '')).casefold()
                if identity not in mailboxes or identity in result:
                    raise Unavailable('invalid_mailbox_response')
                result[identity] = {k: row.get(k) for k in ('error','workingHours','availabilityView')}
                if isinstance(row.get('scheduleItems'), list):
                    if any(not isinstance(item, dict) for item in row['scheduleItems']):
                        raise Unavailable('invalid_calendar_interval')
                    result[identity]['scheduleItems'] = [{k: item.get(k) for k in ('status','start','end')} for item in row['scheduleItems']]
            return result
        try:
            return singleflight((self.key, mailboxes, start, end), retrieve)
        except TimeoutError:
            raise Unavailable('inflight_timeout') from None


@dataclass(frozen=True)
class Observation:
    start: datetime
    end: datetime
    busy: tuple
    working_days: tuple
    work_start: time
    work_end: time
    working_zone: object

    def free(self, start, end):
        if not self.start <= start < end <= self.end:
            return False
        local_start, local_end = start.astimezone(self.working_zone), end.astimezone(self.working_zone)
        if local_start.date() != local_end.date() or local_start.strftime('%A').lower() not in self.working_days:
            return False
        return (self.work_start <= local_start.time().replace(tzinfo=None) and local_end.time().replace(tzinfo=None) <= self.work_end
                and not any(a < end and start < b for a, b in self.busy))


def parse(row, start, end):
    if row.get('error'):
        raise Unavailable('mailbox_access')
    try:
        hours = row['workingHours']; z = zone(hours['timeZone']['name'])
        # Custom timezone definitions are not silently treated as UTC/fixed bias.
        if hours['timeZone'].get('@odata.type', '').endswith('customTimeZone'):
            raise Unavailable('timezone_configuration')
        days = tuple(d.lower() for d in hours['daysOfWeek'])
        valid_days = {'monday','tuesday','wednesday','thursday','friday','saturday','sunday'}
        begins, ends = time.fromisoformat(hours['startTime']), time.fromisoformat(hours['endTime'])
        if not days or set(days)-valid_days or not begins < ends or begins.tzinfo or ends.tzinfo:
            raise ValueError()
        items, grid = row['scheduleItems'], row['availabilityView']
        if not isinstance(items, list) or not isinstance(grid, str) or len(grid) != math.ceil((end-start).total_seconds()/300) or set(grid)-set('01234'):
            raise Unavailable('incomplete_coverage')
        busy = []
        for item in items:
            a, b = instant(item['start']), instant(item['end'])
            if not a < b or not isinstance(item['status'], str):
                raise ValueError()
            if item['status'].casefold() != 'free':
                busy.append((a, b))  # tentative/busy/oof/workingElsewhere/unknown
        # Unknown nonzero grid without an explaining exact busy interval is not
        # interpreted as free. Exact intervals avoid 5/30-minute rounding errors.
        for i, status in enumerate(grid):
            if status != '0':
                a = start+timedelta(minutes=5*i); b = min(end, a+timedelta(minutes=5))
                if not any(x < b and a < y for x, y in busy):
                    raise Unavailable('incomplete_coverage')
        return Observation(start, end, tuple(busy), days, begins, ends, z)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        if isinstance(exc, Unavailable):
            raise
        raise Unavailable('working_hours_configuration') from None


class Provider:
    """Complete bounded coverage for selected mailbox periods; partial failure closes."""
    def __init__(self, client=None):
        self.client = client or Client()
        self.observations = {}
        self.failures = {}
        self.jobs = 0
        self.lock = Lock()
        self.deadline = float('inf')

    def _retrieve(self, boxes, start, end, depth=0):
        if clock.monotonic() > self.deadline:
            return [(box,None,'retrieval_budget') for box in boxes]
        with self.lock:
            self.jobs += 1
            if self.jobs > MAX_JOBS:
                raise Unavailable('coverage_budget')
        try:
            rows = self.client.schedules(boxes, start, end)
        except Unavailable as exc:
            if exc.code == 'too_many_entries' and depth < 4 and end-start > timedelta(days=1):
                middle = start+(end-start)/2
                return self._retrieve(boxes,start,middle,depth+1)+self._retrieve(boxes,middle,end,depth+1)
            return [(box, None, exc.code) for box in boxes]
        result = []
        for box in boxes:
            row = rows.get(box)
            if row and str((row.get('error') or {}).get('responseCode')) == '5006' and depth < 4 and end-start > timedelta(days=1):
                middle = start+(end-start)/2
                result += self._retrieve([box], start, middle, depth+1)+self._retrieve([box], middle, end, depth+1)
            else:
                try:
                    if row is None:
                        raise Unavailable('incomplete_coverage')
                    result.append((box, parse(row, start, end), None))
                except Unavailable as exc:
                    result.append((box, None, exc.code))
        return result

    def load(self, dates_by_mailbox):
        # Request only calendar-month spans containing a required candidate date.
        # Shared spans batch compatible owners, with <=20 mailboxes / <62 days.
        self.deadline = clock.monotonic()+25
        jobs = {}
        for box, dates in dates_by_mailbox.items():
            for year, month in sorted({(d.year, d.month) for d in dates}):
                # Bound further to actually needed days inside this month.
                needed = [d for d in dates if (d.year, d.month)==(year, month)]
                first = datetime.combine(min(needed), time.min, UTC)-timedelta(hours=1)
                last = datetime.combine(max(needed)+timedelta(days=1), time.min, UTC)
                jobs.setdefault((first, last), []).append(box.casefold())
        tasks = [(boxes[i:i+MAX_ENTITIES], a, b) for (a,b),boxes in jobs.items() for i in range(0,len(boxes),MAX_ENTITIES)]
        if len(tasks) > MAX_JOBS:
            raise Unavailable('coverage_budget')
        with ThreadPoolExecutor(max_workers=4) as pool:
            for result in pool.map(lambda job: self._retrieve(*job), tasks):
                for box, observation, error in result:
                    if error:
                        self.failures.setdefault(box, set()).add(error)
                    else:
                        self.observations.setdefault(box, []).append(observation)
        return self

    def available(self, mailbox, start, end):
        if not mailbox:
            return False
        box = mailbox.casefold()
        # A failed chunk makes the horizon incomplete for this mailbox.
        if box in self.failures:
            return False
        return any(value.free(start, end) for value in self.observations.get(box, []))
