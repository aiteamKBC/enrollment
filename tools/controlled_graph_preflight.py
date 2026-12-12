"""Strictly read-only preflight for the explicitly approved three identities.

No Django setup, ORM, database credentials, event writes or attendee mailbox
reads. Existing Graph authentication is reused. Raw responses/tokens are never
logged. The transport has no calendar-write capability.
"""
from pathlib import Path
from datetime import datetime,date,time,timedelta,timezone
from zoneinfo import ZoneInfo
from urllib.parse import quote,urlsplit,parse_qs
from uuid import uuid4,UUID
import ast
import base64
import json
import sys

import requests

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from personal_calendar.graph_availability import Client

ORGANIZER='Mohamed.Gamal@kentbusinesscollege.com'
LEARNER='Gamal.Ahmed@kentbusinesscollege.com'
MANAGER='Ahmed.Hisham@kentbusinesscollege.com'
UK=ZoneInfo('Europe/London')
BASE='https://graph.microsoft.com/v1.0'
CALENDAR='/v1.0/users/'+quote(ORGANIZER.casefold(),safe='')+'/calendar'


def main():
    run=str(uuid4());folder=ROOT/'private'/('controlled-live-'+run)
    folder.mkdir(parents=True,exist_ok=False)
    report={'runUuid':run,'status':'preflight','organizer':ORGANIZER,
        'approvedRecipients':{'MCM':[LEARNER],'PR':[LEARNER,MANAGER]},
        'counts':{'oauth':0,'graph':0,'sql':0,'created':0,'deleted':0},'events':[]}
    path=folder/'preflight.json'
    def save():path.write_text(json.dumps(report,indent=2),encoding='utf-8')
    save()
    try:
        from controlled_live_probe import production_disabled
        production_disabled()
        report['productionFlagsDisabled']=True;report['databaseAccess']='none; no ORM/settings setup'
        # Match the existing standalone service's parser without importing its
        # production settings or loading any database environment variables.
        env={};section={};inside=False
        for raw in (ROOT/'backend/.env').read_text(encoding='utf-8-sig').splitlines():
            line=raw.strip()
            if 'PR' in line.upper() and 'MCM' in line.upper() and '=' not in line:inside=True
            if line and not line.startswith('#') and '=' in line:
                key,value=line.split('=',1);key=key.strip();value=value.strip().strip('"').strip("'")
                env.setdefault(key,value)
                if inside and key.startswith('MICROSOFT_'):section.setdefault(key,value)
        if not all(section.get(key) for key in ('MICROSOFT_TENANT_ID','MICROSOFT_CLIENT_ID','MICROSOFT_CLIENT_SECRET')):
            raise RuntimeError('The PR & MCM credential section could not be verified.')
        config={key:env.get(name,'').strip() for key,name in (
            ('tenant','MICROSOFT_TENANT_ID'),('client','MICROSOFT_CLIENT_ID'),
            ('secret','MICROSOFT_CLIENT_SECRET'),('scope','MICROSOFT_GRAPH_SCOPE'),('base','MICROSOFT_GRAPH_BASE_URL'))}
        if any(config[key]!=section[name] for key,name in (('tenant','MICROSOFT_TENANT_ID'),('client','MICROSOFT_CLIENT_ID'),('secret','MICROSOFT_CLIENT_SECRET'))):
            raise RuntimeError('Runtime credentials differ from the PR & MCM section.')
        if not all(config.values()) or config['base'].rstrip('/')!=BASE or config['scope']!='https://graph.microsoft.com/.default':
            raise RuntimeError('Existing PR & MCM Graph configuration is incomplete or unexpected.')
        UUID(config['tenant']);UUID(config['client'])
        auth_url='https://login.microsoftonline.com/'+config['tenant']+'/oauth2/v2.0/token'
        session=requests.Session();session.trust_env=False
        def authenticate(url,**kwargs):
            if url!=auth_url or set(kwargs.get('data',{}))!={'grant_type','client_id','client_secret','scope'}:
                raise RuntimeError('Token request is outside the approved authentication scope.')
            report['counts']['oauth']+=1;save()
            return session.post(url,**kwargs)
        client=Client(config=config,transport=authenticate)
        token=client.token()
        # Claims come directly from the TLS-verified Microsoft token response;
        # only necessary role/type checks are reported, never the token itself.
        part=token.split('.')[1]
        claims=json.loads(base64.urlsafe_b64decode(part+'='*((-len(part))%4)))
        if claims.get('tid','').casefold()!=config['tenant'].casefold() or (claims.get('appid') or claims.get('azp','')).casefold()!=config['client'].casefold():
            raise RuntimeError('Access token application/tenant identity did not match existing credentials.')
        roles=claims.get('roles') or []
        report['authentication']='success';report['authenticationType']='delegated' if claims.get('scp') else 'application'
        report['calendarPermissions']=[r for r in roles if isinstance(r,str) and r.startswith('Calendars.')]
        if report['authenticationType']!='application' or 'Calendars.ReadWrite' not in roles:
            raise RuntimeError('Application Calendars.ReadWrite permission was not verified.')
        def get(resource,params):
            if resource not in (CALENDAR,CALENDAR.rsplit('/calendar',1)[0]+'/calendarView'):
                raise RuntimeError('Calendar request is outside the exact organizer allowlist.')
            expected={'owner','allowedOnlineMeetingProviders'} if resource==CALENDAR else {'start','end','showAs','isCancelled'}
            if set(params.get('$select','').split(','))!=expected:
                raise RuntimeError('Read projection is outside the private-data allowlist.')
            report['counts']['graph']+=1;save()
            response=session.get('https://graph.microsoft.com'+resource,params=params,
                headers={'Authorization':'Bearer '+token,'Prefer':'outlook.timezone="UTC"'},timeout=(3,10),allow_redirects=False)
            if response.status_code!=200:raise RuntimeError(f'Approved organizer read failed: HTTP {response.status_code}.')
            body=response.json()
            if not isinstance(body,dict) or body.get('@odata.nextLink'):raise RuntimeError('Calendar read coverage is incomplete.')
            return body
        calendar=get(CALENDAR,{'$select':'owner,allowedOnlineMeetingProviders'})
        if str((calendar.get('owner') or {}).get('address','')).casefold()!=ORGANIZER.casefold():
            raise RuntimeError('Calendar owner identity does not exactly match the approved organizer.')
        report['organizerAccess']='verified';report['calendarOwnerExactMatch']=True
        report['teamsForBusiness']='teamsForBusiness' in (calendar.get('allowedOnlineMeetingProviders') or [])
        if not report['teamsForBusiness']:raise RuntimeError('The approved calendar does not advertise teamsForBusiness.')
        # Select timings/status only. No subjects, bodies, attendee lists,
        # contacts, inboxes, mailbox settings or other mailbox calendars.
        windows=[(date(2026,12,14),date(2026,12,15)),(date(2026,12,25),date(2027,1,1))]
        now=datetime.now(timezone.utc)
        report['availability']=[]
        from personal_calendar.graph_availability import instant
        for first,last in windows:
            begins=datetime.combine(first,time.min,UK);ends=datetime.combine(last,time.min,UK)
            if begins<=now:raise RuntimeError('The proposed bounded availability window is no longer in the future.')
            body=get(CALENDAR.rsplit('/calendar',1)[0]+'/calendarView',{'startDateTime':begins.isoformat(),
                'endDateTime':ends.isoformat(),'$select':'start,end,showAs,isCancelled','$top':'1000'})
            values=body.get('value')
            if not isinstance(values,list):raise RuntimeError('Calendar availability response is incomplete.')
            busy=[]
            for event in values:
                if not isinstance(event,dict):raise RuntimeError('Calendar interval response is malformed.')
                if event.get('isCancelled') is True or event.get('showAs')=='free':continue
                a,b=instant(event['start']),instant(event['end'])
                if a>=b:raise RuntimeError('Calendar interval response is invalid.')
                busy.append((a,b))
            candidates=[];day=first
            while day<last:
                for hour in range(9,17):
                    for minute in (0,30):
                        a=datetime.combine(day,time(hour,minute),UK);b=a+timedelta(minutes=50)
                        if b.time()>time(17) or any(x<b and a<y for x,y in busy):continue
                        candidates.append({'start':a.isoformat(),'end':b.isoformat()})
                day+=timedelta(days=1)
            report['availability'].append({'from':first.isoformat(),'until':last.isoformat(),
                'freeCandidateIntervals':candidates,'workingHoursVerified':False})
        report['status']='read_only_preflight_complete'
        report['recipientIdentityScope']='Exact user-approved addresses only; no recipient account/calendar/directory reads performed.'
        report['mailboxScope']='Only approved organizer calendar accessed; tenant Exchange/RBAC restrictions not independently inspected.'
    except Exception as exc:
        report['status']='blocked_before_writes'
        # Never print generic exception payloads from authentication/HTTP stacks.
        report['blocker']=str(exc) if isinstance(exc,RuntimeError) else 'Preflight failed: '+type(exc).__name__
    finally:
        save()
        print(json.dumps({'report':str(path),'status':report['status'],'counts':report['counts'],
            'blocker':report.get('blocker'),'teamsForBusiness':report.get('teamsForBusiness'),
            'calendarPermissions':report.get('calendarPermissions')},indent=2))


if __name__=='__main__':main()
