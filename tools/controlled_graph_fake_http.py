"""Prepared-request simulation for this controlled runner only. No sockets."""
from copy import deepcopy
from datetime import datetime,timedelta
from types import SimpleNamespace
from urllib.parse import urlsplit,parse_qs,unquote
from uuid import uuid4
import json

from controlled_graph_guard import ORGANIZER,OP_PROPERTY,require,instant
from controlled_graph_live_transport import ControlledTransport,ADMIN_EVIDENCE
from controlled_live_probe import FOLDER


class FakeSession:
    def __init__(self):self.events={};self.trust_env=False;self.sequence=0

    def send(self,prepared,**kwargs):
        require(kwargs.get('allow_redirects') is False,'Offline redirect test.')
        payload=json.loads(prepared.body) if prepared.body else None
        if prepared.url.endswith('/$batch'):
            require(all(r.get('body') is None or r.get('headers',{}).get('Content-Type')=='application/json'
                for r in payload['requests']),'Batch body Content-Type is required by Graph.')
            body={'responses':[{'id':r['id'],**self.operation(r)} for r in payload['requests']]};status=200
        else:
            result=self.operation({'method':prepared.method,'url':prepared.url,'headers':dict(prepared.headers),'body':payload})
            status,body=result['status'],result.get('body',{})
        return SimpleNamespace(status_code=status,headers={},json=lambda:deepcopy(body))

    def operation(self,request):
        path=urlsplit(request['url']).path;query=parse_qs(urlsplit(request['url']).query)
        body=request.get('body');method=request['method']
        missing={'status':404,'body':{'error':{'code':'ErrorItemNotFound'}}}
        if path.endswith('/calendar/getSchedule'):
            start,end=instant(body['startTime']),instant(body['endTime'])
            busy=[e for e in self.events.values() if instant(e['start'])<end and instant(e['end'])>start]
            grid='';cursor=start
            while cursor<end:
                grid+='2' if any(instant(e['start'])<cursor+timedelta(minutes=5) and instant(e['end'])>cursor for e in busy) else '0'
                cursor+=timedelta(minutes=5)
            return {'status':200,'body':{'value':[{'scheduleId':ORGANIZER,'availabilityView':grid,
                'workingHours':{'daysOfWeek':['monday','tuesday','wednesday','thursday','friday'],
                    'startTime':'09:00:00','endTime':'17:00:00','timeZone':{'name':'GMT Standard Time'}},
                'scheduleItems':[{'status':'busy','start':e['start'],'end':e['end']} for e in busy]}]}}
        if path.endswith('/calendar'):return {'status':200,'body':{'owner':{'address':ORGANIZER},'allowedOnlineMeetingProviders':['teamsForBusiness']}}
        if path.endswith('/calendarView'):
            from controlled_graph_guard import moment
            start,end=moment(query['startDateTime'][0]),moment(query['endDateTime'][0])
            return {'status':200,'body':{'value':[deepcopy(e) for e in self.events.values() if instant(e['start'])<end and instant(e['end'])>start]}}
        if path.endswith('/events'):
            if method=='GET':
                return {'status':200,'body':{'value':[deepcopy(e) for e in self.events.values() if all(
                    p['value'] in query['$filter'][0] for p in e['singleValueExtendedProperties'] if p['id'].endswith(('EnrolmentTemporaryHold','EnrolmentAcceptanceRun')))]}}
            require(method=='POST','Unknown fake create verb.')
            self.sequence+=1;eid='offline-event-'+str(self.sequence)
            event=deepcopy(body);event.update(id=eid,organizer={'emailAddress':{'address':ORGANIZER}},
                isCancelled=False,isAllDay=False,recurrence=None,type='singleInstance',onlineMeeting=None)
            event['@odata.etag']='"created-'+str(self.sequence)+'"';self.events[eid]=event
            return {'status':201,'body':deepcopy(event)}
        eid=unquote(path.rsplit('/',1)[-1]);event=self.events.get(eid)
        if event is None:return missing
        if method=='GET':return {'status':200,'body':deepcopy(event)}
        require(request['headers'].get('If-Match')==event['@odata.etag'],'Fake ETag mismatch.')
        if method=='DELETE':del self.events[eid];return {'status':204}
        require(method=='PATCH','Unknown fake event verb.')
        event.update(deepcopy(body));self.sequence+=1;event['@odata.etag']='"updated-'+str(self.sequence)+'"'
        if body.get('isOnlineMeeting'):event['onlineMeeting']={'joinUrl':'https://teams.microsoft.com/l/meetup-join/offline-'+eid}
        return {'status':200,'body':deepcopy(event)}


def transport(confirmed):
    client=SimpleNamespace(config={'base':'https://graph.microsoft.com/v1.0'},metrics={'tokenRequests':0},token=lambda:'SYNTHETIC')
    return ControlledTransport(FOLDER/('offline-ledger-'+str(uuid4())+'.json'),client,
        evidence=ADMIN_EVIDENCE,confirmation_reader=confirmed,session=FakeSession())
