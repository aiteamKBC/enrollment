"""Acceptance-only Graph transport. No credentials, Django setup or default network.

Use only with synthetic isolated records. Every request in a batch is checked
before dispatch. The ledger reserves worst-case event/invitation budgets before
I/O and retains uncertainty across restarts. Nothing imports this in production.
"""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import RLock
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit
from uuid import UUID, uuid4, uuid5
import json
import os

ORGANIZER='Mohamed.Gamal@kentbusinesscollege.com'
LEARNER='Gamal.Ahmed@kentbusinesscollege.com'
MANAGER='Ahmed.Hisham@kentbusinesscollege.com'
PREFIX='[ENROLMENT INTEGRATION TEST] '
BASE='https://graph.microsoft.com/v1.0'
ROOT='/users/'+quote(ORGANIZER.casefold(),safe='')
OP_PROPERTY='String {6b3d5b6c-5477-4bcf-b341-f5be1d1869d4} Name EnrolmentTemporaryHold'
RUN_PROPERTY='String {6b3d5b6c-5477-4bcf-b341-f5be1d1869d4} Name EnrolmentAcceptanceRun'
FINAL_PROPERTY='String {6b3d5b6c-5477-4bcf-b341-f5be1d1869d4} Name EnrolmentFinalBooking'
VIEW_FIELDS='id,start,end,showAs,isCancelled'
EVENT_FIELDS='id,subject,start,end,showAs,attendees,organizer,isOnlineMeeting,onlineMeetingProvider,onlineMeeting,isCancelled,isAllDay,recurrence,type'
PROPERTY_EXPAND="singleValueExtendedProperties($filter="+' or '.join("id eq '%s'" % key for key in (OP_PROPERTY,RUN_PROPERTY,FINAL_PROPERTY))+")"
MAX_EVENTS=4
_mutex=RLock()


class SafetyViolation(RuntimeError):
    """Intentionally not ValueError: production retry handling must not swallow it."""


def require(condition, message):
    if not condition:raise SafetyViolation(message)


def moment(value):
    try:
        result=datetime.fromisoformat(value.replace('Z','+00:00'))
        require(result.tzinfo is not None,'An explicit timezone is required.')
        return result.astimezone(timezone.utc)
    except (ValueError,TypeError,AttributeError):raise SafetyViolation('Invalid timestamp.') from None


def instant(value):
    require(isinstance(value,dict) and set(value)=={'dateTime','timeZone'},'Unexpected event time shape.')
    require(value['timeZone']=='UTC','Acceptance wire times must use UTC.')
    text=value['dateTime']
    try:
        parsed=datetime.fromisoformat(text.replace('Z','+00:00'))
        if parsed.tzinfo is None:parsed=parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (ValueError,TypeError,AttributeError):raise SafetyViolation('Invalid event time.') from None


def email_set(values):
    require(isinstance(values,list),'Explicit attendees are required.')
    result=[]
    for value in values:
        require(isinstance(value,dict) and set(value)=={'emailAddress','type'},'Unexpected attendee fields.')
        require(value['type']=='required' and isinstance(value['emailAddress'],dict)
            and set(value['emailAddress'])=={'address'},'Only explicit required SMTP attendees are allowed.')
        address=value['emailAddress']['address']
        require(isinstance(address,str) and address==address.strip(),'Invalid attendee address.')
        result.append(address.casefold())
    require(len(result)==len(set(result)),'Duplicate attendees are forbidden.')
    return set(result)


class OfflineWire:
    """Concrete in-memory response queue; cannot open a socket."""
    def __init__(self,responses=()):self.responses=list(responses);self.calls=[]
    def __call__(self,method,url,**kwargs):
        self.calls.append((method,url,deepcopy(kwargs)))
        require(bool(self.responses),'No offline response queued.')
        result=self.responses.pop(0)
        if isinstance(result,Exception):raise result
        return deepcopy(result)


class Guard:
    @staticmethod
    def _limit(data):
        retry=data.get('activeRetry')
        if retry is None:return MAX_EVENTS
        require(isinstance(retry,dict) and (retry.get('startingAttempts'),retry.get('additionalLimit'),retry.get('cumulativeLimit')) in ((2,3,5),(4,3,7),(7,2,9),(9,2,11))
            and retry.get('acceptedPriorUncertainty') is True and bool(retry.get('approvalRef')),
            'Invalid explicit retry approval.')
        return retry['cumulativeLimit']

    def __init__(self,ledger,*,wire=None,live=False,administrative_evidence=None,
                 confirmation_reader=None,now=None):
        self.path=Path(ledger).resolve();self.path.parent.mkdir(parents=True,exist_ok=True)
        self.wire=wire;self.live=live;self.evidence=administrative_evidence
        self.confirmation_reader=confirmation_reader or (lambda operation:None)
        self.now=now or (lambda:datetime.now(timezone.utc))
        self._session=str(uuid4())
        with self._locked():
            if not self.path.exists():
                self._save({'version':1,'runUuid':str(uuid4()),'organizer':ORGANIZER,'operations':{},
                    'events':{},'createAttempts':0,'invitationEvents':{},'dispatches':0,'cleanup':False})
            self._load()

    @contextmanager
    def _locked(self):
        # OS locks release on process death. No stale-lock deletion or lease reset.
        with _mutex,open(str(self.path)+'.lock','a+b') as lock:
            lock.seek(0,2)
            if lock.tell()==0:lock.write(b'0');lock.flush()
            lock.seek(0)
            try:
                if os.name=='nt':
                    import msvcrt
                    msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
                else:
                    import fcntl
                    fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            except OSError:raise SafetyViolation('Another acceptance process owns the ledger lock.') from None
            try:yield
            finally:
                lock.seek(0)
                if os.name=='nt':msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)
                else:fcntl.flock(lock.fileno(),fcntl.LOCK_UN)

    def _load(self):
        try:data=json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError,ValueError):raise SafetyViolation('Unreadable acceptance ledger; no dispatch allowed.') from None
        require(isinstance(data,dict) and data.get('version')==1 and data.get('organizer')==ORGANIZER,'Unexpected ledger identity.')
        try:UUID(data['runUuid'])
        except (ValueError,TypeError,KeyError):raise SafetyViolation('Invalid run identity.') from None
        limit=self._limit(data)
        require(type(data.get('createAttempts')) is int and 0<=data['createAttempts']<=limit
            and isinstance(data.get('events'),dict) and len(data['events'])<=limit,'Invalid persisted event budget.')
        require(isinstance(data.get('operations'),dict) and len(data['operations'])<=limit
            and isinstance(data.get('invitationEvents'),dict)
            and set(data['invitationEvents']).issubset({'MCM','PR'}),'Invalid persisted operation/invitation budget.')
        return data

    def _save(self,data):
        temporary=self.path.with_name(self.path.name+'.'+self._session+'.tmp')
        with open(temporary,'w',encoding='utf-8') as handle:
            json.dump(data,handle,indent=2);handle.flush();os.fsync(handle.fileno())
        os.replace(temporary,self.path)

    def snapshot(self):
        with self._locked():return deepcopy(self._load())

    def authorize_fresh_retry(self,approval_ref):
        """Record the user's explicit residual-risk acceptance; no refund/reset.

        Historical uncertainty stays untouched. The new UUID isolates new event
        markers and cleanup inside the original durable cumulative ledger.
        """
        require(isinstance(approval_ref,str) and approval_ref.strip(),'Explicit approval reference required.')
        with self._locked():
            data=self._load()
            require(not data.get('activeRetry') and data['cleanup'] and not data.get('halted')
                and data['createAttempts']==2 and len(data['operations'])==2
                and not data['events'] and not data['invitationEvents']
                and all(o['creationState']=='uncertain' and o.get('attempted') for o in data['operations'].values()),
                'Fresh retry does not match the explicitly accepted historical state.')
            retry={'uuid':str(uuid4()),'approvalRef':approval_ref,'acceptedPriorUncertainty':True,
                'startingAttempts':2,'additionalLimit':3,'cumulativeLimit':5,
                'priorOperations':list(data['operations']),'at':self.now().isoformat()}
            data['activeRetry']=retry;data['cleanup']=False;self._save(data)
            return deepcopy(retry)

    def authorize_completion_retry(self,approval_ref):
        """Explicit new three-attempt approval after the prior run was cleaned."""
        require(isinstance(approval_ref,str) and approval_ref.strip(),'Explicit approval reference required.')
        with self._locked():
            data=self._load();previous=data.get('activeRetry')
            require(previous and previous['startingAttempts']==2 and data['createAttempts']==4
                and data['cleanup'] and not data['invitationEvents'],'Completion approval does not match prior accounting.')
            previous_ops={k:v for k,v in data['operations'].items() if v.get('retryUuid')==previous['uuid']}
            previous_events=[v for v in data['events'].values() if v['operation'] in previous_ops]
            require(len(previous_ops)==2 and all(v['creationState']=='absent' for v in previous_ops.values())
                and len(previous_events)==2 and all(v.get('deleted') for v in previous_events),
                'The prior acknowledged events must have exact verified cleanup.')
            retry={'uuid':str(uuid4()),'approvalRef':approval_ref,'acceptedPriorUncertainty':True,
                'startingAttempts':4,'additionalLimit':3,'cumulativeLimit':7,
                'priorOperations':list(data['operations']),'at':self.now().isoformat()}
            data.setdefault('retryHistory',[]).append(deepcopy(previous))
            data['activeRetry']=retry;data['cleanup']=False;data['halted']=False
            self._save(data);return deepcopy(retry)

    def authorize_manual_acceptance(self,approval_ref):
        """Explicit two-event run; retain prior invitations and uncertain attempts."""
        require(isinstance(approval_ref,str) and approval_ref.strip(),'Explicit approval required.')
        with self._locked():
            data=self._load();previous=data.get('activeRetry')
            require(previous and previous['cumulativeLimit']==7 and data['createAttempts']==7
                and data['cleanup'],'Manual acceptance must follow the exhausted cleaned run.')
            require(len(data['events'])==5 and all(e.get('deleted') for e in data['events'].values()),
                'All acknowledged historical events require verified cleanup.')
            retry={'uuid':str(uuid4()),'approvalRef':approval_ref,'acceptedPriorUncertainty':True,
                'startingAttempts':7,'additionalLimit':2,'cumulativeLimit':9,
                'priorOperations':list(data['operations']),'at':self.now().isoformat(),
                'invitationEvents':{}}
            data.setdefault('retryHistory',[]).append(deepcopy(previous))
            data['activeRetry']=retry;data['cleanup']=False;data['halted']=False
            self._save(data);return deepcopy(retry)

    def authorize_corrected_etag_acceptance(self,approval_ref):
        """Explicit 9+2 approval following the cleaned pre-invitation failure."""
        require(isinstance(approval_ref,str) and approval_ref.strip(),'Explicit approval required.')
        with self._locked():
            data=self._load();previous=data.get('activeRetry')
            require(previous and previous['cumulativeLimit']==9 and data['createAttempts']==9
                and data['cleanup'],'Corrected acceptance requires the exhausted cleaned nine-attempt state.')
            require(len(data['events'])==7 and all(e.get('deleted') for e in data['events'].values()),
                'Every acknowledged historical event requires verified cleanup.')
            retry={'uuid':str(uuid4()),'approvalRef':approval_ref,'acceptedPriorUncertainty':True,
                'startingAttempts':9,'additionalLimit':2,'cumulativeLimit':11,
                'priorOperations':list(data['operations']),'at':self.now().isoformat(),'invitationEvents':{}}
            data.setdefault('retryHistory',[]).append(deepcopy(previous))
            data['activeRetry']=retry;data['cleanup']=False;data['halted']=False
            self._save(data);return deepcopy(retry)

    def register(self,operation_id,kind,start,end):
        operation_id=str(UUID(operation_id));start=moment(start);end=moment(end)
        require(kind in ('MCM','PR') and end-start==timedelta(minutes=50),'A known 50-minute meeting is required.')
        value={'kind':kind,'start':start.isoformat(),'end':end.isoformat(),'creationState':'new'}
        with self._locked():
            data=self._load();require(not data['cleanup'],'Run is decommissioning.')
            old=data['operations'].get(operation_id)
            if old:
                require(all(old[key]==value[key] for key in ('kind','start','end')),'An operation identity cannot change.')
            else:
                require(len(data['operations'])<self._limit(data),'Too many registered event operations.')
                if data.get('activeRetry',{}).get('cumulativeLimit') in (9,11):
                    active=[v for v in data['operations'].values() if v.get('retryUuid')==data['activeRetry']['uuid']]
                    require(not any(v['kind']==kind for v in active),'Only one new event of each kind is approved.')
                if data.get('activeRetry'):value['retryUuid']=data['activeRetry']['uuid']
                data['operations'][operation_id]=value;self._save(data)
        return operation_id

    def _properties(self,data,operation):
        run=data['operations'][operation].get('retryUuid',data['runUuid'])
        return [{'id':OP_PROPERTY,'value':operation},{'id':RUN_PROPERTY,'value':run}]

    def _expected(self,operation):
        return {LEARNER.casefold()}|({MANAGER.casefold()} if operation['kind']=='PR' else set())

    def _title(self,operation,final=False):
        if final:
            require(bool(operation.get('finalSubject')),'Existing signed finalisation metadata has not been bound.')
            return PREFIX+operation['finalSubject']
        return PREFIX+'Temporary enrolment meeting reservation'

    def bind_finalisation(self,operation,subject,signed_stamp):
        """Observe existing service confirmation; never create signature authority."""
        self._confirmed(operation)
        require(isinstance(subject,str) and subject and len(subject)<=200 and not any(ord(c)<32 for c in subject),'Invalid synthetic final subject.')
        require(isinstance(signed_stamp,str) and len(signed_stamp)==64 and all(c in '0123456789abcdef' for c in signed_stamp),'A signed schedule hash is required.')
        with self._locked():
            data=self._load();require(operation in data['operations'] and not data['cleanup'],'Unknown/decommissioned operation.')
            op=data['operations'][operation]
            require(not op.get('finalSubject') or (op['finalSubject']==subject and op['finalStamp']==signed_stamp),'Do not rebind an existing signed commitment.')
            op.update(finalSubject=subject,finalStamp=signed_stamp);self._save(data)

    def request(self,action,operation=None,event_id=None,*,start=None,end=None):
        """Build acceptance wire metadata, never modify the production builder."""
        return self._request(self.snapshot(),action,operation,event_id,start=start,end=end)

    def _request(self,data,action,operation=None,event_id=None,*,start=None,end=None):
        headers={'Prefer':'IdType="ImmutableId"','Content-Type':'application/json'}
        if action=='calendar':
            return {'method':'GET','url':ROOT+'/calendar?$select=owner,allowedOnlineMeetingProviders','headers':headers}
        if action=='availability':
            return {'method':'GET','url':ROOT+'/calendarView?'+urlencode({'startDateTime':start,'endDateTime':end,
                '$select':VIEW_FIELDS,'$top':'1000'}),'headers':headers}
        if action=='schedule':
            return {'method':'POST','url':ROOT+'/calendar/getSchedule','headers':headers,'body':{
                'schedules':[ORGANIZER.casefold()],'availabilityViewInterval':5,
                'startTime':{'dateTime':moment(start).isoformat(),'timeZone':'UTC'},
                'endTime':{'dateTime':moment(end).isoformat(),'timeZone':'UTC'}}}
        require(operation in data['operations'],'Unknown operation.')
        op=data['operations'][operation]
        if action=='coverage':
            first=moment(op['start']).replace(hour=0,minute=0,second=0,microsecond=0)
            return self._request(data,'availability',start=first.isoformat(),end=(first+timedelta(days=1)).isoformat())
        if action=='discover':
            query="singleValueExtendedProperties/Any(ep: ep/id eq '%s' and ep/value eq '%s') and singleValueExtendedProperties/Any(ep: ep/id eq '%s' and ep/value eq '%s')" % (OP_PROPERTY,operation,RUN_PROPERTY,op.get('retryUuid',data['runUuid']))
            return {'method':'GET','url':ROOT+'/events?'+urlencode({'$filter':query,'$expand':PROPERTY_EXPAND,'$select':EVENT_FIELDS,'$top':'2'}),'headers':headers}
        if action in ('create','recreate'):
            final=action=='recreate'
            props=self._properties(data,operation)
            if final:require(bool(op.get('finalStamp')),'Signed finalisation metadata is required for recreation.')
            if final:props.append({'id':FINAL_PROPERTY,'value':op['finalStamp']})
            return {'method':'POST','url':ROOT+'/events','headers':headers,'body':{
                'subject':self._title(op,final),'showAs':'busy','attendees':[],'isOnlineMeeting':False,'isReminderOn':False,
                'transactionId':str(uuid5(UUID(operation),'final:'+op['finalStamp'])) if final else operation,
                'singleValueExtendedProperties':props,
                'start':{'dateTime':op['start'],'timeZone':'UTC'},'end':{'dateTime':op['end'],'timeZone':'UTC'}}}
        require(event_id in data['events'] and data['events'][event_id]['operation']==operation,'Event is outside the run ledger.')
        url=ROOT+'/events/'+quote(event_id,safe='')
        if action=='verify':return {'method':'GET','url':url+'?'+urlencode({'$select':EVENT_FIELDS,'$expand':PROPERTY_EXPAND}),'headers':headers}
        proof=data['events'][event_id].get('proof') or {};headers['If-Match']=proof.get('etag','')
        if action=='delete':return {'method':'DELETE','url':url,'headers':headers}
        bodies={'promote':{'subject':self._title(op,True),'showAs':'busy','singleValueExtendedProperties':[
                    *self._properties(data,operation),{'id':FINAL_PROPERTY,'value':op['finalStamp']}]},
            'teams':{'isOnlineMeeting':True,'onlineMeetingProvider':'teamsForBusiness'},
            'invite':{'attendees':[{'emailAddress':{'address':v},'type':'required'} for v in sorted(self._expected(op))]}}
        require(action in bodies,'Unknown acceptance action.')
        return {'method':'PATCH','url':url,'headers':headers,'body':bodies[action]}

    def begin_cleanup(self):
        with self._locked():
            data=self._load();data['cleanup']=True;self._save(data)

    def reconcile_absent(self,operation):
        """Explicit resolution needs both marker discovery and unfiltered coverage.

        Never refunds attempts or permits replay of the historical operation.
        A marker-index empty response by itself is deliberately insufficient.
        """
        with self._locked():
            data=self._load();op=data['operations'][operation]
            require(data['cleanup'] and not data.get('halted') and op['creationState']=='uncertain','Not a reconcilable cleanup operation.')
            proofs=[op.get('discoveryProof',{}),op.get('coverageProof',{})]
            require(all(p.get('session')==self._session and p.get('count')==0
                and 0<=(self.now()-moment(p['at'])).total_seconds()<=60 for p in proofs),
                'Fresh complete marker and independent calendar coverage evidence are required.')
            require(not any(e['operation']==operation and not e.get('deleted') for e in data['events'].values()),'Known live event must be cleaned first.')
            op.setdefault('history',[]).append({'previousState':op['creationState'],'at':self.now().isoformat(),
                'resolution':'marker_and_complete_original_day_coverage_absent','proofs':deepcopy(proofs),
                'attemptsPreserved':data['createAttempts']})
            op['creationState']='reconciled_absent';self._save(data)

    def _path(self,url,batch):
        require(isinstance(url,str) and not any(ord(c)<32 for c in url),'Invalid Graph URL.')
        parsed=urlsplit(url)
        if batch:require(not parsed.scheme and not parsed.netloc and url.startswith('/users/'),'Batch URLs must be organizer-relative.')
        else:
            require(parsed.scheme=='https' and parsed.netloc=='graph.microsoft.com'
                and parsed.path.startswith('/v1.0/users/'),'Unapproved Graph endpoint.')
        path=parsed.path if batch else parsed.path[len('/v1.0'):]
        pieces=path.split('/')
        require(len(pieces)>=4 and pieces[1]=='users' and unquote(pieces[2]).casefold()==ORGANIZER.casefold(),
            'Only the approved organizer resource is allowed.')
        require(pieces[2]==quote(ORGANIZER.casefold(),safe=''),'Noncanonical organizer path.')
        require(not parsed.fragment and '\\' not in path,'Invalid Graph path.')
        query=parse_qs(parsed.query,keep_blank_values=True)
        require(all(len(values)==1 for values in query.values()),'Duplicate query parameters are forbidden.')
        return path,{key:values[0] for key,values in query.items()}

    def _confirmed(self,operation):
        require(self.confirmation_reader(operation)=='confirmed_internally',
            'The existing reservation service has not confirmed this operation.')

    def _proof(self,event,headers):
        proof=event.get('proof') or {}
        require(not event.get('deleted') and event.get('identityVerified') is True and proof.get('session')==self._session
            and 0<=(self.now()-moment(proof['at'])).total_seconds()<=60
            and headers.get('If-Match')==proof.get('etag') and bool(proof.get('etag')),
            'A fresh exact-identity GET and matching ETag are required.')
        return proof

    def _validate(self,data,request,batch):
        require(isinstance(request,dict) and set(request).issubset({'id','method','url','headers','body'}),'Unknown request fields.')
        method=request.get('method');require(method in ('GET','POST','PATCH','DELETE'),'Unknown Graph method.')
        path,query=self._path(request.get('url'),batch)
        headers=request.get('headers',{});body=request.get('body')
        require(isinstance(headers,dict) and set(headers).issubset({'Prefer','If-Match','Content-Type'}),'Unapproved subrequest headers.')
        require(headers.get('Prefer')=='IdType="ImmutableId"','Immutable event identities are required.')
        if 'Content-Type' in headers:require(headers['Content-Type']=='application/json','Only JSON content type is allowed.')
        if batch and body is not None:
            require(headers.get('Content-Type')=='application/json','Graph batch subrequests with a body require JSON Content-Type.')
        if method in ('GET','DELETE'):require(body is None,'Unexpected body on a read/delete.')
        require(not data['cleanup'] or method in ('GET','DELETE'),'No new changes during decommissioning.')
        require(not data.get('halted') or method in ('GET','DELETE'),'Unsafe response halted mutations; reconcile/clean up only.')
        if method=='GET' and path==ROOT+'/calendar':
            require(not data['cleanup'] and query=={'$select':'owner,allowedOnlineMeetingProviders'},'Unapproved calendar projection.')
            return {'action':'calendar'}
        if method=='GET' and path==ROOT+'/calendarView':
            for identity in (data['operations'] if data['cleanup'] else ()):
                expected=self._request(data,'coverage',identity)
                _,expected_query=self._path(expected['url'],True)
                if query==expected_query:return {'action':'coverage','operation':identity}
            require(not data['cleanup'] and set(query)=={'startDateTime','endDateTime','$select','$top'}
                and query['$select']==VIEW_FIELDS and query['$top']=='1000','Only minimal availability fields are allowed.')
            start,end=moment(query['startDateTime']),moment(query['endDateTime'])
            require(start>self.now() and timedelta(0)<end-start<=timedelta(days=31),'Unapproved availability range.')
            return {'action':'availability'}
        if method=='POST' and path==ROOT+'/calendar/getSchedule':
            require(not query and isinstance(body,dict) and set(body)=={
                'schedules','availabilityViewInterval','startTime','endTime'}
                and body['schedules']==[ORGANIZER.casefold()] and body['availabilityViewInterval']==5,
                'Free/busy reads may target only the exact organizer.')
            start,end=instant(body['startTime']),instant(body['endTime'])
            require(start>=self.now()-timedelta(days=1) and end>self.now()
                and timedelta(0)<end-start<=timedelta(days=31),'Unapproved free/busy range.')
            return {'action':'schedule'}
        if path==ROOT+'/events' and method=='GET':
            for identity in data['operations']:
                expected=self._request(data,'discover',identity)
                _,expected_query=self._path(expected['url'],True)
                if query==expected_query:return {'action':'discover','operation':identity}
            raise SafetyViolation('Discovery must match this run AND one registered operation.')
        if path==ROOT+'/events' and method=='POST':
            require(not query and isinstance(body,dict),'Unexpected event creation shape.')
            props=body.get('singleValueExtendedProperties',[])
            require(isinstance(props,list),'Missing creation markers.')
            identities=[p.get('value') for p in props if isinstance(p,dict) and p.get('id')==OP_PROPERTY]
            require(len(identities)==1 and identities[0] in data['operations'],'Unknown creation identity.')
            identity=identities[0]
            op=data['operations'][identity]
            if data.get('activeRetry'):require(op.get('retryUuid')==data['activeRetry']['uuid'],'Historical operations cannot be replayed.')
            final=body.get('transactionId')!=identity
            require(body==self._request(data,'recreate' if final else 'create',identity)['body'],'Creation must have exact run markers, prefix, interval and no attendees/Teams.')
            if final:
                self._confirmed(identity)
                require(any(v['operation']==identity and v.get('deleted') for v in data['events'].values()),'Recreation requires verified missing original identity.')
            require(op['creationState'] in ('new','absent') and not any(v['operation']==identity and not v.get('deleted') for v in data['events'].values()),'Reconcile the existing/uncertain creation before any POST.')
            require(moment(op['start'])>self.now(),'Cannot create elapsed meetings.')
            require(data['createAttempts']<self._limit(data),'Cumulative creation attempt budget exhausted.')
            return {'action':'create','operation':identity,'final':final}
        event_id=next((identity for identity in data['events'] if path==ROOT+'/events/'+quote(identity,safe='')),None)
        require(event_id is not None,'Event identity is not a new event in this run.')
        event=data['events'][event_id];identity=event['operation'];op=data['operations'][identity]
        if method=='GET':
            require(query=={'$select':EVENT_FIELDS,'$expand':PROPERTY_EXPAND},'Unapproved test-event projection.')
            return {'action':'verify','event':event_id,'operation':identity}
        require(not query,'Queries on mutations are forbidden.')
        if data.get('activeRetry'):require(op.get('retryUuid')==data['activeRetry']['uuid'],'Historical events are outside new-run mutation scope.')
        proof=self._proof(event,headers)
        if method=='DELETE':
            require(data['cleanup'] or not proof['attendees'],'Confirmed invitations require explicit test decommissioning.')
            return {'action':'delete','event':event_id,'operation':identity}
        require(method=='PATCH' and isinstance(body,dict),'Unknown event operation.')
        self._confirmed(identity)
        for action in ('promote','teams','invite'):
            if body!=self._request(data,action,identity,event_id)['body']:continue
            if action=='promote':require(not proof['attendees'] and not proof['online'],'Do not overwrite an invited/online event.')
            else:require(proof['final'],'Final Outlook event verification is required.')
            if action=='teams':require(not proof['online'] and not proof['attendees'],'Do not repeat Teams enablement.')
            if action=='invite':
                require(proof['online'] and proof.get('joinUrl'),'Verified Teams join information is required before invitations.')
                require(not proof['attendees'],'Existing attendees must be reconciled, not blindly resent.')
                bucket=data['activeRetry']['invitationEvents'] if data.get('activeRetry',{}).get('cumulativeLimit') in (9,11) else data['invitationEvents']
                prior=bucket.get(op['kind'])
                require(prior is None or prior==event_id,'Only one final invited meeting of each type is allowed.')
            return {'action':action,'event':event_id,'operation':identity}
        raise SafetyViolation('PATCH is outside the exact allowed test operations/attendees.')

    def _check_event(self,data,identity,event,event_id=None):
        require(isinstance(event,dict),'Missing event identity response.')
        op=data['operations'][identity];eid=event.get('id')
        require(isinstance(eid,str) and eid and (event_id is None or eid==event_id),'Event ID mismatch.')
        props=event.get('singleValueExtendedProperties')
        require(isinstance(props,list),'Run/operation markers are missing.')
        for key,value in ((RUN_PROPERTY,op.get('retryUuid',data['runUuid'])),(OP_PROPERTY,identity)):
            matches=[p for p in props if isinstance(p,dict) and p.get('id')==key]
            require(len(matches)==1 and matches[0].get('value')==value,'Run or operation identity mismatch.')
        owner=event.get('organizer')
        require(isinstance(owner,dict) and isinstance(owner.get('emailAddress'),dict),'Missing event organizer.')
        require(owner['emailAddress'].get('address','').casefold()==ORGANIZER.casefold(),'Event ownership mismatch.')
        require(instant(event.get('start'))==moment(op['start']) and instant(event.get('end'))==moment(op['end']),'Event interval mismatch.')
        final=bool(op.get('finalSubject')) and event.get('subject')==self._title(op,True)
        require((event.get('subject')==self._title(op) or final) and event.get('showAs')=='busy','Unexpected test title/status.')
        if final:require(sum(isinstance(p,dict) and p.get('id')==FINAL_PROPERTY and p.get('value')==op['finalStamp'] for p in props)==1,'Signed final marker mismatch.')
        require(event.get('isCancelled') is False and event.get('isAllDay') is False
            and event.get('recurrence') is None and event.get('type')=='singleInstance','Unexpected event lifecycle/type.')
        # Graph attendee read responses can include status/name metadata. Never
        # persist it; validate only required type + exact approved SMTP addresses.
        raw=event.get('attendees');require(isinstance(raw,list),'Explicit observed attendees are required.')
        try:observed=email_set([{'type':v['type'],'emailAddress':{'address':v['emailAddress']['address']}} for v in raw])
        except (KeyError,TypeError):raise SafetyViolation('Malformed attendee response.') from None
        require(observed in (set(),self._expected(op)),'Unexpected observed attendees; do not alter or delete.')
        online=event.get('isOnlineMeeting');require(type(online) is bool,'Missing online state.')
        meeting=event.get('onlineMeeting')
        require(meeting is None or isinstance(meeting,dict),'Malformed online meeting metadata.')
        url=(meeting or {}).get('joinUrl','')
        if online:require(event.get('onlineMeetingProvider')=='teamsForBusiness','Unexpected online provider.')
        else:require(not url,'Unexpected online details.')
        if url:
            parsed=urlsplit(url)
            require(parsed.scheme=='https' and parsed.hostname and not parsed.username and not parsed.password,'Invalid actual join URL.')
        etag=event.get('@odata.etag');require(isinstance(etag,str) and etag,'An event ETag is required.')
        return eid,{'at':self.now().isoformat(),'session':self._session,'etag':etag,'attendees':sorted(observed),
            'online':online,'joinUrl':url,'final':final}

    def _reserve(self,data,plans):
        touched=set()
        for plan in plans:
            action=plan['action']
            if action in ('discover','coverage'):
                data['operations'][plan['operation']].pop('discoveryProof' if action=='discover' else 'coverageProof',None)
            if action in ('create','promote','teams','invite','delete'):
                key=plan.get('event',plan['operation'])
                require(key not in touched,'Multiple mutations for one identity in a batch are forbidden.')
                touched.add(key)
            if action=='create':
                data['createAttempts']+=1;require(data['createAttempts']<=self._limit(data),'Aggregate batch creation budget exhausted.')
                data['operations'][plan['operation']]['creationState']='uncertain'
                data['operations'][plan['operation']]['attempted']=True
            if action=='invite':
                kind=data['operations'][plan['operation']]['kind']
                bucket=data['invitationEvents']
                if data.get('activeRetry',{}).get('cumulativeLimit') in (9,11):
                    require(data['operations'][plan['operation']].get('retryUuid')==data['activeRetry']['uuid'],
                        'New invitation approval cannot mutate historical events.')
                    bucket=data['activeRetry']['invitationEvents']
                prior=bucket.get(kind)
                require(prior is None or prior==plan['event'],'Aggregate final-meeting budget exhausted.')
                bucket[kind]=plan['event']
            # A failed/changed GET must never leave an older deletion proof usable.
            if 'event' in plan:data['events'][plan['event']]['proof']=None
        data['dispatches']+=1

    def _administrative_gate(self):
        if isinstance(self.wire,OfflineWire):
            require(not self.live,'Offline transport cannot be used as live verification.')
            return
        require(self.live and callable(self.wire),'No default network transport is permitted.')
        evidence=self.evidence or {}
        require(evidence.get('scope_verified') is True and evidence.get('organizer')==ORGANIZER
            and set(evidence.get('verified_recipients',[]))=={LEARNER,MANAGER}
            and all(evidence.get(key) for key in ('scope_evidence_ref','recipient_evidence_ref','reviewed_by')),
            'Administrative scope and recipient verification are still required before live dispatch.')

    def send(self,request):
        """Dispatch one Graph request or a whole JSON batch through one boundary."""
        self._administrative_gate()
        envelope=deepcopy(request)
        is_batch=envelope.get('url')==BASE+'/$batch'
        if not is_batch and isinstance(envelope.get('url'),str) and envelope['url'].startswith('/users/'):
            envelope['url']=BASE+envelope['url']
        if is_batch:
            require(set(envelope)=={'method','url','body'} and envelope['method']=='POST'
                and isinstance(envelope['body'],dict) and set(envelope['body'])=={'requests'},'Invalid batch envelope.')
            jobs=envelope['body']['requests']
            require(isinstance(jobs,list) and 1<=len(jobs)<=20,'Batch size is outside 1..20.')
            ids=[job.get('id') if isinstance(job,dict) else None for job in jobs]
            require(all(isinstance(v,str) and v for v in ids) and len(set(ids))==len(ids),'Unique batch request IDs are required.')
        else:jobs=[envelope]
        with self._locked():
            data=self._load()
            plans=[self._validate(data,job,is_batch) for job in jobs]
            # All validation and aggregate limits finish before ledger/network
            # changes. A bad subrequest blocks every safe sibling too.
            self._reserve(data,plans);self._save(data)
        # Persisted budget and uncertainty survive transport errors/process death.
        result=self.wire(envelope['method'],envelope['url'],json=envelope.get('body'),
            headers=envelope.get('headers',{}),allow_redirects=False,timeout=(3,10))
        require(isinstance(result,dict) and isinstance(result.get('status'),int),'Malformed transport result; reconcile before retry.')
        require(not 300<=result['status']<400,'Redirects are forbidden.')
        if is_batch:
            if result['status']!=200:return result
            responses=(result.get('body') or {}).get('responses')
            require(isinstance(responses,list) and all(isinstance(v,dict) for v in responses),'Incomplete batch result.')
            mapping={v.get('id'):v for v in responses}
            require(len(mapping)==len(responses) and set(mapping)==set(ids),'Ambiguous/missing batch responses; reconcile.')
            results=[mapping[v] for v in ids]
        else:results=[result]
        # Do not hand private, unnecessary fields from availability responses to
        # the application. Preserve actual server timings/working hours only.
        for plan,response in zip(plans,results):
            if response.get('status')!=200:continue
            body=response.get('body')
            if not isinstance(body,dict) or body.get('@odata.nextLink'):continue
            if plan['action'] in ('availability','coverage') and isinstance(body.get('value'),list):
                require(all(isinstance(v,dict) for v in body['value']),'Malformed availability rows.')
                body['value']=[{key:v[key] for key in VIEW_FIELDS.split(',') if key in v} for v in body['value']]
            if plan['action']=='schedule':
                rows=body.get('value')
                require(isinstance(rows,list) and len(rows)==1 and isinstance(rows[0],dict)
                    and str(rows[0].get('scheduleId','')).casefold()==ORGANIZER.casefold(),'Unexpected free/busy identity.')
                row=rows[0];items=row.get('scheduleItems')
                require(isinstance(items,list) and all(isinstance(v,dict) for v in items),'Incomplete free/busy data.')
                body['value']=[{key:row[key] for key in ('scheduleId','availabilityView','workingHours','error') if key in row}]
                body['value'][0]['scheduleItems']=[{key:v[key] for key in ('start','end','status') if key in v} for v in items]
        with self._locked():
            data=self._load()
            unsafe=False
            for plan,response in zip(plans,results):
                try:self._record(data,plan,response)
                except SafetyViolation as exc:
                    unsafe=True;data['halted']=True
                    if plan.get('operation'):
                        response_body=response.get('body') or {}
                        candidates=response_body.get('value',[]) if isinstance(response_body,dict) else []
                        if isinstance(response_body,dict) and response_body.get('id'):candidates=[response_body]
                        candidates=candidates if isinstance(candidates,list) else []
                        data['operations'][plan['operation']].setdefault('validationFailures',[]).append({
                            'at':self.now().isoformat(),'action':plan['action'],'reason':str(exc),
                            'unverifiedCandidateIds':[v['id'] for v in candidates if isinstance(v,dict) and isinstance(v.get('id'),str)]})
            self._save(data)
            require(not unsafe,'Unsafe Graph response; valid identities retained, reconcile before any further changes.')
        return result

    def post(self,url,**kwargs):
        """requests.post-shaped adapter for the existing HoldClient transport.

        The injected live wire, if ever approved, owns existing-app HTTP auth.
        Caller tokens are neither logged nor written into the event ledger.
        """
        require(set(kwargs).issubset({'json','headers','timeout','allow_redirects'})
            and kwargs.get('allow_redirects') is False,'Redirects/unknown transport options are forbidden.')
        require(url==BASE+'/$batch','This post adapter accepts only Graph JSON batches.')
        require(set(kwargs.get('headers',{})).issubset({'Authorization'}),'Unexpected outer headers.')
        result=self.send({'method':'POST','url':url,'body':kwargs.get('json')})
        class Reply:
            status_code=result['status']
            headers=result.get('headers',{})
            def json(self):return deepcopy(result.get('body',{}))
        return Reply()

    def _record(self,data,plan,response):
        status=response.get('status');body=response.get('body') or {};action=plan['action']
        require(isinstance(status,int) and not 300<=status<400,'Invalid/redirected subresponse.')
        require(isinstance(body,dict) and not body.get('@odata.nextLink'),'Incomplete coverage; do not follow response links.')
        if action=='create' and status==201:
            # A POST acknowledgement is not an identity proof. Microsoft may
            # omit expanded properties here; retain only the returned candidate
            # ID and require a filtered exact GET before any PATCH or DELETE.
            eid=body.get('id')
            require(isinstance(eid,str) and bool(eid),'Creation acknowledgement has no candidate ID.')
            require(eid not in data['events'],'Reused event ID in a creation response.')
            op=data['operations'][plan['operation']]
            if 'singleValueExtendedProperties' in body:self._check_event(data,plan['operation'],body)
            else:
                expected=self._request(data,'recreate' if plan.get('final') else 'create',plan['operation'])
                for key in ('subject','showAs','attendees','isOnlineMeeting'):
                    if key in body:require(body[key]==expected['body'][key],'Creation acknowledgement metadata mismatch.')
                for key in ('start','end'):
                    if key in body:require(instant(body[key])==moment(op[key]),'Creation acknowledgement interval mismatch.')
                if 'organizer' in body:
                    require(body['organizer'].get('emailAddress',{}).get('address','').casefold()==ORGANIZER.casefold(),'Creation acknowledgement owner mismatch.')
            data['events'][eid]={'operation':plan['operation'],'createdByRun':True,'deleted':False,
                'identityVerified':False,'candidateSource':'guarded_POST_201','proof':None}
            op['creationState']='acknowledged_unverified'
            op.setdefault('acknowledgements',[]).append({'at':self.now().isoformat(),'eventId':eid,
                'returnedFieldNames':sorted(body),'identityVerified':False})
        elif action=='discover' and status==200:
            values=body.get('value');require(isinstance(values,list) and len(values)<=1,'Ambiguous creation discovery.')
            data['operations'][plan['operation']]['discoveryProof']={'at':self.now().isoformat(),'session':self._session,'count':len(values)}
            if values:
                require(data['operations'][plan['operation']].get('attempted') is True,
                    'Never adopt an event before this ledger dispatched its creation.')
                eid,proof=self._check_event(data,plan['operation'],values[0])
                require(eid not in data['events'] or data['events'][eid]['operation']==plan['operation'],'Discovery identity collision.')
                data['events'][eid]={'operation':plan['operation'],'createdByRun':True,'deleted':False,'identityVerified':True,'proof':proof}
                data['operations'][plan['operation']]['creationState']='created'
            else:
                # An empty result after a lost POST does not prove absence.
                if data['operations'][plan['operation']]['creationState']!='uncertain':
                    data['operations'][plan['operation']]['creationState']='absent'
        elif action=='verify' and status==200:
            _,proof=self._check_event(data,plan['operation'],body,plan['event'])
            data['events'][plan['event']]['proof']=proof
            data['events'][plan['event']]['identityVerified']=True
            data['operations'][plan['operation']]['creationState']='created'
        elif action in ('verify','delete') and status==404:
            require(isinstance(body.get('error'),dict) and body['error'].get('code')=='ErrorItemNotFound','Unverified generic 404.')
            data['events'][plan['event']]['deleted']=True
            data['events'][plan['event']]['proof']=None
            data['operations'][plan['operation']]['creationState']='absent'
        elif action=='delete' and status==204:
            # A subsequent exact GET/404 is required to verify cleanup.
            data['events'][plan['event']]['deleteAcknowledged']=True
        elif action=='coverage' and status==200:
            values=body.get('value');require(isinstance(values,list),'Incomplete original-day coverage.')
            op=data['operations'][plan['operation']];start,end=moment(op['start']),moment(op['end'])
            overlaps=0
            for event in values:
                require(isinstance(event,dict) and isinstance(event.get('id'),str),'Invalid coverage identity.')
                a,b=instant(event.get('start')),instant(event.get('end'))
                require(a<b,'Invalid coverage interval.')
                if a<end and start<b:overlaps+=1
            op['coverageProof']={'at':self.now().isoformat(),'session':self._session,'count':overlaps,
                'rows':len(values),'complete':True,'range':'original UTC calendar day'}
        elif action in ('calendar','availability') and status==200:
            if action=='availability':require(isinstance(body.get('value'),list),'Incomplete availability result.')

    def cleanup_verified(self):
        data=self.snapshot()
        return bool(data['cleanup']) and all(v.get('deleted') for v in data['events'].values()) and not any(
            v['creationState']=='uncertain' for v in data['operations'].values())

    def retry_cleanup_verified(self):
        data=self.snapshot();retry=data.get('activeRetry')
        require(retry is not None,'No separately authorized fresh run.')
        operations={k:v for k,v in data['operations'].items() if v.get('retryUuid')==retry['uuid']}
        return bool(data['cleanup']) and all(v.get('deleted') for v in data['events'].values()
            if v['operation'] in operations) and not any(v['creationState']=='uncertain' for v in operations.values())
