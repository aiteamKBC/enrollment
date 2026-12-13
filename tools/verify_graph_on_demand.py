"""Read-only authorised staff diagnostics; never prints mailbox/event/token data."""
import sys, json, time, hashlib
from pathlib import Path
from datetime import date
from concurrent.futures import ThreadPoolExecutor
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from activate_meeting_occurrences import connect
from django.db import connections
from learner_api.models import StaffUser
from login.models import LoginAccount
from login.identity import accesses_for_staff
from personal_calendar.graph_availability import Client, Provider, Unavailable
from personal_calendar.test_recurring import fixture
from personal_calendar.requirements import requirements

c=connect()
for alias in ('default','enrolment'):
    with connections[alias].cursor() as q:q.execute('SET default_transaction_read_only=on')
people=[]
prior=json.loads((ROOT/'private/graph-calendar-diagnostic-2026-12-07.json').read_text())
verified={p['email'].casefold() for item in prior['configurations'] for p in item['coaches'] if p.get('calendar',{}).get('http')==200}
for person in StaffUser.objects.only('id','uuid','username','email','position','status','access','access_extra').filter(email__in=verified).order_by('id'):
    if (person.status or '').casefold() in {'inactive','archived','deleted','disabled','suspended'}:continue
    if (person.position or '').casefold()!='admin' and 'tutor' not in accesses_for_staff(person):continue
    if not LoginAccount.objects.filter(subject_type='staff',subject_id=person.pk,is_active=True).exists():continue
    if person.email.casefold() in {p.email.casefold() for p in people}:continue
    people.append(person)
    if len(people)==2:break
connections.close_all()
assert people,'No existing authorised diagnostic mailboxes.'
client=Client();report={'diagnosticOnly':True,'eventWrites':0,'mailboxes':len(people),'scenarios':[]}
try:
    start=time.perf_counter();client.token()
    report['authentication']='success';report['authenticationMs']=round((time.perf_counter()-start)*1000)
except Unavailable as exc:
    report['authentication']='failed';report['errorCode']=exc.code
    (ROOT/'private/graph-on-demand/live-diagnostics.json').write_text(json.dumps(report,indent=2));sys.exit(1)
for programme in ('ME_L4','MM_L6','APM_L4','PCP_L6'):
    for months in (3,12):
        academic=fixture(programme)
        academic['period']={'start':'2027-01-01','end':'2027-03-31' if months==3 else '2027-12-31'}
        academic['deliveries'][0].update(start='2027-01-01',end=academic['period']['end'])
        required=requirements(academic,date(2026,12,10))[0]
        dates=sorted({date.fromisoformat(day) for r in required for day in r['dates']})
        boxes={p.email.casefold():set(dates) for p in people} if programme in ('APM_L4','PCP_L6') else {people[0].email.casefold():set(dates)}
        before=dict(client.metrics);start=time.perf_counter()
        provider=Provider(client).load(boxes)
        result={'programme':programme,'months':months,'candidateDates':len(dates),'mailboxes':len(boxes),
            'elapsedMs':round((time.perf_counter()-start)*1000),
            'counts':{key:client.metrics[key]-before[key] for key in before},
            'successfulCoverageChunks':sum(len(v) for v in provider.observations.values()),
            'failures':[{'mailboxHash':hashlib.sha256(box.encode()).hexdigest()[:12],'codes':sorted(codes)} for box,codes in provider.failures.items()],
            'workingTimezones':sorted({str(v.working_zone) for values in provider.observations.values() for v in values})}
        report['scenarios'].append(result)
        (ROOT/'private/graph-on-demand/live-diagnostics.json').write_text(json.dumps(report,indent=2))
        print(json.dumps({k:v for k,v in result.items() if k not in ('failures',)}),flush=True)
from datetime import datetime,timedelta,timezone
from threading import Barrier
start=datetime(2027,2,1,tzinfo=timezone.utc);end=start+timedelta(days=7)
barrier=Barrier(4);before=dict(client.metrics)
def concurrent(_):
    barrier.wait();return client.schedules([people[0].email],start,end)
t=time.perf_counter()
try:
    with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(concurrent,range(4)))
except Unavailable as exc:
    report['concurrencyError']=exc.code
report['concurrent']={'callers':4,'elapsedMs':round((time.perf_counter()-t)*1000),
                     'counts':{k:client.metrics[k]-before[k] for k in before}}
report['totalCounts']=client.metrics
(ROOT/'private/graph-on-demand/live-diagnostics.json').write_text(json.dumps(report,indent=2))
print(json.dumps({'concurrent':report['concurrent'],'totalCounts':client.metrics}),flush=True)
