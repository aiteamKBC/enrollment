"""Explicitly gated Graph hold transport. No availability cache or automatic writes."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import requests
import math
from django.conf import settings
from django.db import connections

from .graph_availability import Client, TIMEOUT, _network
from .integration_diagnostics import metadata as response_metadata

PROPERTY = 'String {6b3d5b6c-5477-4bcf-b341-f5be1d1869d4} Name EnrolmentTemporaryHold'
FIELDS = 'id,start,end,attendees,isOnlineMeeting,onlineMeeting,showAs'
FINAL_FIELDS = FIELDS+',subject,isCancelled,isAllDay,recurrence,type'
TEMPORARY_SUBJECTS = {
    'coaching': 'Temporary — Monthly Coaching Meeting',
    'progress': 'Temporary — Progress Review',
}


def path(op):
    return '/users/' + quote(op['mailbox'], safe='') + '/events'


def request(op, stage):
    base = path(op)
    headers = {'Prefer': 'IdType="ImmutableId"'}
    if stage.startswith('teams_'):
        if stage=='teams_calendar':
            return {'method':'GET','url':base.rsplit('/events',1)[0]+'/calendar?$select=allowedOnlineMeetingProviders','headers':headers}
        if stage in ('teams_verify','teams_conflicts','teams_invite_conflicts'):
            result=request(op,'final_verify' if stage=='teams_verify' else 'final_conflicts')
            result['url']=result['url'].replace('$select='+FINAL_FIELDS,'$select='+FINAL_FIELDS+',organizer,onlineMeetingProvider')
            return result
        headers['If-Match']=op['etag']
        if stage=='teams_enable':body={'isOnlineMeeting':True,'onlineMeetingProvider':'teamsForBusiness'}
        elif stage=='teams_invite':body={'attendees':[{'emailAddress':{'address':address},'type':'required'} for address in op['attendees']]}
        else:raise ValueError('Unknown Teams operation stage.')
        return {'method':'PATCH','url':base+'/'+quote(op['eventId'],safe=''),'headers':headers,'body':body}
    if stage.startswith('final_'):
        from .finalisation import FINAL_PROPERTY
        underlying={'final_verify':'verify','final_discover':'discover','final_conflicts':'own_availability','final_create':'create'}
        if stage in underlying:
            result=request(op,underlying[stage])
            result['url']=result['url'].replace('$select='+FIELDS,'$select='+FINAL_FIELDS)
            if stage=='final_create':
                result['body']['subject']=op['finalSubject']
                result['body']['transactionId']=op['finalTransactionId']
                result['body']['singleValueExtendedProperties'].append({'id':FINAL_PROPERTY,'value':op['finalStamp']})
            # Read only our two markers; the temporary marker remains the
            # durable identity after promotion, alongside the signed stamp.
            result['url']=result['url'].replace(quote("singleValueExtendedProperties($filter=id eq '%s')" % PROPERTY,safe=''),
                quote("singleValueExtendedProperties($filter=id eq '%s' or id eq '%s')" % (PROPERTY,FINAL_PROPERTY),safe=''))
            return result
        if stage=='final_promote':
            headers['If-Match']=op['etag']
            return {'method':'PATCH','url':base+'/'+quote(op['eventId'],safe=''),'headers':headers,
                'body':{'subject':op['finalSubject'],'showAs':'busy','singleValueExtendedProperties':[
                    {'id':PROPERTY,'value':op['identity']},{'id':FINAL_PROPERTY,'value':op['finalStamp']}]}}
        raise ValueError('Unknown final booking stage.')
    if stage == 'discover':
        query = "singleValueExtendedProperties/Any(ep: ep/id eq '%s' and ep/value eq '%s')" % (PROPERTY, op['identity'])
        expand = "singleValueExtendedProperties($filter=id eq '%s')" % PROPERTY
        return {'method': 'GET', 'url': base+'?$filter='+quote(query, safe='')+'&$expand='+quote(expand, safe='')+'&$select='+FIELDS+'&$top=2', 'headers': headers}
    if stage == 'create':
        body = {'subject': TEMPORARY_SUBJECTS[op['meetingType']], 'showAs': 'busy',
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
        if any(stage.startswith('final_') for _,stage in jobs):
            from .finalisation import enabled
            if not enabled():raise RuntimeError('Outlook finalisation is disabled.')
        if any(stage.startswith('teams_') for _,stage in jobs):
            from .invitations import enabled
            if not enabled():raise RuntimeError('Outlook invitations are disabled.')
        if any(connections[a].in_atomic_block for a in ('default','enrolment')):
            raise RuntimeError('Graph operations must execute outside transactions.')
        if not 1 <= len(jobs) <= 20:
            raise ValueError('Graph batches require 1..20 operations.')
        requests_body=[];indices=[];calendars={}
        for op,stage in jobs:
            # Deduplicate only identical read-only capability requests within
            # this batch. Never coalesce writes or introduce a shared cache.
            key=op['mailbox'].casefold() if stage=='teams_calendar' else None
            if key is not None and key in calendars:
                indices.append(calendars[key]);continue
            index=len(requests_body);indices.append(index)
            entry={'id':str(index),**request(op,stage)}
            # Graph JSON batches require Content-Type on each body-bearing
            # subrequest, independently of the outer HTTP request's headers.
            if 'body' in entry:
                entry['headers']={**entry.get('headers',{}),'Content-Type':'application/json'}
            requests_body.append(entry)
            if key is not None:calendars[key]=index
        self.metrics['batchRequests'] += 1
        self.metrics['operations'] += len(requests_body)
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
                result={'status':response.status_code,'headers':dict(response.headers)}
                try:failure_body=response.json()
                except ValueError:failure_body=None
                details=response_metadata({**result,'body':failure_body})
                return [{**result,'graphDiagnostics':details} for _ in jobs]
            body = response.json()
            responses = body.get('responses', [])
            mapping = {r['id']:r for r in responses}
            if len(mapping) != len(responses) or set(mapping) != {str(i) for i in range(len(requests_body))}:
                raise ValueError('Incomplete batch response.')
            ordered=[{**mapping[str(i)],'graphDiagnostics':response_metadata(mapping[str(i)],
                outer_headers=dict(response.headers))} for i in indices]
            if any(r.get('status')==401 for r in ordered):
                from .graph_availability import _token_lock, _tokens
                with _token_lock:_tokens.pop(self.client.key,None)
            return ordered
        except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
            return [{'status':503} for _ in jobs]
