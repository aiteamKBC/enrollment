"""Explicitly gated Graph hold transport. No availability cache or automatic writes."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import requests
import math
from django.conf import settings
from django.db import connections

from .graph_availability import Client, TIMEOUT, _network

PROPERTY = 'String {6b3d5b6c-5477-4bcf-b341-f5be1d1869d4} Name EnrolmentTemporaryHold'
FIELDS = 'id,start,end,attendees,isOnlineMeeting,onlineMeeting,showAs'


def path(op):
    return '/users/' + quote(op['mailbox'], safe='') + '/events'


def request(op, stage):
    base = path(op)
    headers = {'Prefer': 'IdType="ImmutableId"'}
    if stage == 'discover':
        query = "singleValueExtendedProperties/Any(ep: ep/id eq '%s' and ep/value eq '%s')" % (PROPERTY, op['identity'])
        expand = "singleValueExtendedProperties($filter=id eq '%s')" % PROPERTY
        return {'method': 'GET', 'url': base+'?$filter='+quote(query, safe='')+'&$expand='+quote(expand, safe='')+'&$select='+FIELDS+'&$top=2', 'headers': headers}
    if stage == 'create':
        body = {'subject': 'Temporary enrolment meeting reservation', 'showAs': 'busy',
                'attendees': [], 'isOnlineMeeting': False, 'isReminderOn': False,
                'transactionId': op['identity'], 'singleValueExtendedProperties': [{'id':PROPERTY,'value':op['identity']}],
                'start': {'dateTime':op['start'], 'timeZone':'UTC'}, 'end': {'dateTime':op['end'],'timeZone':'UTC'}}
        return {'method':'POST','url':base,'headers':headers,'body':body}
    url = base+'/'+quote(op['eventId'], safe='')
    if stage in ('verify','delete_verify'):
        return {'method':'GET','url':url+'?$expand='+quote("singleValueExtendedProperties($filter=id eq '%s')" % PROPERTY, safe='')+'&$select='+FIELDS, 'headers':headers}
    if stage == 'delete':
        headers['If-Match'] = op['etag']
        return {'method':'DELETE','url':url,'headers':headers}
    if stage == 'own_availability':
        query='startDateTime='+quote(op['start'],safe='')+'&endDateTime='+quote(op['end'],safe='')
        return {'method':'GET','url':base.rsplit('/events',1)[0]+'/calendarView?'+query+'&$top=1000&$select='+FIELDS+'&$expand='+quote("singleValueExtendedProperties($filter=id eq '%s')" % PROPERTY,safe=''),'headers':headers}
    raise ValueError('Unknown hold operation stage.')


def valid_event(event, op):
    """Fail closed if a hold was repurposed, moved, or given attendees."""
    from .graph_availability import instant
    try:
        return (event['id'] == op['eventId'] and isinstance(event.get('attendees'),list) and not event['attendees'] and
                event.get('isOnlineMeeting') is False and not event.get('onlineMeeting') and
                event.get('showAs') == 'busy' and isinstance(event.get('@odata.etag'),str) and event['@odata.etag'] and
                instant(event['start']) == datetime.fromisoformat(op['start']) and
                instant(event['end']) == datetime.fromisoformat(op['end']) and
                any(p.get('id') == PROPERTY and p.get('value') == op['identity']
                    for p in event.get('singleValueExtendedProperties', [])))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def retry_seconds(headers, attempts, now):
    raw = next((v for k,v in headers.items() if k.lower() == 'retry-after'), None)
    if raw:
        try:
            value=float(raw)
            if not math.isfinite(value):raise ValueError()
            return max(1,value)
        except (ValueError, TypeError):
            try:
                return max(1, (parsedate_to_datetime(raw)-now).total_seconds())
            except (ValueError, TypeError):
                pass
    return min(3600, 30 * 2**min(attempts, 7))


class HoldClient:
    def __init__(self, client=None, transport=None):
        self.client = client or Client()
        self.transport = transport or requests.post
        self.metrics = {'batchRequests':0,'operations':0}

    def batch(self, jobs):
        if any(stage!='own_availability' for _,stage in jobs) and not getattr(settings, 'PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED', False):
            raise RuntimeError('Outlook writes are disabled.')
        if any(connections[a].in_atomic_block for a in ('default','enrolment')):
            raise RuntimeError('Graph operations must execute outside transactions.')
        if not 1 <= len(jobs) <= 20:
            raise ValueError('Graph batches require 1..20 operations.')
        requests_body = [{'id':str(i), **request(op, stage)} for i,(op,stage) in enumerate(jobs)]
        self.metrics['batchRequests'] += 1
        self.metrics['operations'] += len(jobs)
        try:
            token = self.client.token()  # Reuses the PR & MCM app token cache.
            with _network:
                response = self.transport(self.client.config['base'].rstrip('/')+'/$batch',
                    headers={'Authorization':'Bearer '+token}, json={'requests':requests_body},
                    timeout=TIMEOUT, allow_redirects=False)
            if response.status_code != 200:
                if response.status_code==401:
                    from .graph_availability import _token_lock, _tokens
                    with _token_lock:_tokens.pop(self.client.key,None)
                return [{'status':response.status_code,'headers':dict(response.headers)} for _ in jobs]
            body = response.json()
            responses = body.get('responses', [])
            mapping = {r['id']:r for r in responses}
            if len(mapping) != len(responses) or set(mapping) != {str(i) for i in range(len(jobs))}:
                raise ValueError('Incomplete batch response.')
            ordered=[mapping[str(i)] for i in range(len(jobs))]
            if any(r.get('status')==401 for r in ordered):
                from .graph_availability import _token_lock, _tokens
                with _token_lock:_tokens.pop(self.client.key,None)
            return ordered
        except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
            return [{'status':503} for _ in jobs]
