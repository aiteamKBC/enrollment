"""Approved organizer-only availability refresh, through the verified HTTP guard.

No event mutations, Django setup or database access. Callable by the isolated
acceptance runner; main performs this read-only part only.
"""
from pathlib import Path
from datetime import datetime,timedelta,time,timezone
from zoneinfo import ZoneInfo
import ast
import json
import sys
import os

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from controlled_graph_guard import require,ORGANIZER
from controlled_graph_live_transport import ControlledTransport,existing_configuration,ADMIN_EVIDENCE,_scoped_send,network_boundary
from personal_calendar.graph_availability import Client,parse

FOLDER=ROOT/'private/controlled-live-approved-20261211'


def production_disabled():
    from personal_calendar.feature_config import feature_flags,NAMES
    values={}
    for raw in (ROOT/'backend/.env').read_text(encoding='utf-8-sig').splitlines():
        if '=' not in raw or raw.lstrip().startswith('#'):continue
        key,value=raw.split('=',1);key=key.strip()
        if key in NAMES:values.setdefault(key,value.strip().strip('"').strip("'"))
    flags=feature_flags({**values,**{k:os.environ[k] for k in NAMES if k in os.environ}})
    require(not any(flags.values()),'Disable development meeting gates before a separately authorized dedicated acceptance run.')


def connection(confirmation_reader=lambda op:None,*,stop_on_error=False):
    production_disabled();config=existing_configuration(ROOT)
    import requests
    session=requests.Session();session.trust_env=False
    def authenticate(url,**kwargs):
        require(url=='https://login.microsoftonline.com/'+config['tenant']+'/oauth2/v2.0/token'
            and kwargs.get('allow_redirects') is False and set(kwargs.get('data',{}))=={
                'grant_type','client_id','client_secret','scope'},'Unapproved authentication request.')
        prepared=requests.Request('POST',url,data=kwargs['data']).prepare()
        return _scoped_send(session,prepared)
    client=Client(config=config,transport=authenticate)
    return ControlledTransport(FOLDER/'ledger.json',client,evidence=ADMIN_EVIDENCE,
        confirmation_reader=confirmation_reader,stop_on_error=stop_on_error)


def probe(transport):
    now=datetime.now(timezone.utc)
    require(now.date().isoformat()=='2026-12-11','Approval-date or fixture-time mismatch; reassess before using this run.')
    first=datetime(2026,12,12,tzinfo=timezone.utc);last=datetime(2027,1,1,tzinfo=timezone.utc)
    result=transport.send(transport.guard.request('schedule',start=first.isoformat(),end=last.isoformat()))
    require(result['status']==200,'Organizer getSchedule did not succeed; no writes permitted.')
    row=result['body']['value'][0];observation=parse(row,first,last)
    days={};cursor=first
    while cursor<last:
        slots=[]
        for hour in range(9,17):
            for minute in (0,30):
                start=cursor.replace(hour=hour,minute=minute);end=start+timedelta(minutes=50)
                if end.hour<=17 and end.time()<=time(17) and observation.free(start,end):slots.append(start.strftime('%H:%M'))
        days[cursor.date().isoformat()]=slots;cursor+=timedelta(days=1)
    report={'status':'availability_refreshed_read_only','scope':'potentially organization-wide; local allowlist only',
        'administratorEvidence':ADMIN_EVIDENCE,'runUuid':transport.guard.snapshot()['runUuid'],
        'workingHoursVerified':True,'workingDays':list(observation.working_days),
        'workingTimeZone':str(observation.working_zone),'availableStarts':days,
        'counts':transport.counts,'oauthRequests':transport.client.metrics['tokenRequests'],'createdEvents':0}
    FOLDER.mkdir(parents=True,exist_ok=True)
    (FOLDER/'availability.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    return report,observation


if __name__=='__main__':
    try:
        with network_boundary():
            transport=connection();report,_=probe(transport)
        print(json.dumps(report,indent=2))
    except Exception as exc:
        # No raw HTTP/authentication exception text or responses in diagnostics.
        print(json.dumps({'status':'stopped_before_writes','errorType':type(exc).__name__,
            'counts':transport.counts if 'transport' in globals() else {},'createdEvents':0}))
        sys.exit(1)
