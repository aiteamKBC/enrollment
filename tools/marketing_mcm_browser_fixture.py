"""Disposable loopback PostgreSQL + real calendar views; synthetic Graph reads.

No .env, Enrolment/LMS connection, external HTTP, event transport or worker.
Run from the repository root. Stop via POST /fixture/stop on 127.0.0.1:8892.
"""
import os
import sys
import json
import inspect
import time
from contextlib import ExitStack
from importlib import import_module
from copy import deepcopy
from datetime import date, datetime, timedelta
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
os.environ.update(DJANGO_SETTINGS_MODULE='personal_calendar.postgres_test_settings',CURRICULUM_WARM='0',ENGLAND_HOLIDAY_AUTO_SYNC='0')
import django
django.setup()
from django.conf import settings
from django.db import connections
from django.test import RequestFactory, override_settings
from django.test.utils import CaptureQueriesContext
from personal_calendar.postgres_test_runner import OccurrenceRunner
from personal_calendar import service, views, occurrences
from personal_calendar.test_occurrences import fixture
from personal_calendar.test_ownership import OwnershipTests
from personal_calendar.test_graph_availability import Transport, config
from personal_calendar.graph_availability import Client, Provider, instant
from personal_calendar.policy import UK
from programme_suitability.catalog_models import CatalogDelivery, CatalogGroup, CatalogCohort, CatalogModule, CatalogModuleRevision
from programme_delivery_sessions.models import DeliverySession, ProgrammeScheduleSync
import psycopg

cfg=connections['default'].settings_dict
with psycopg.connect(host='127.0.0.1',port=55439,dbname='postgres',user=cfg['USER'],password=cfg['PASSWORD']) as control:
    assert Path(control.execute('SHOW data_directory').fetchone()[0]).resolve()==(ROOT/'private/postgres-data').resolve()
runner=OccurrenceRunner(verbosity=0)
old=runner.setup_databases()
try:
    programme=os.environ.get('CALENDAR_BROWSER_PROGRAMME','MM_L6')
    assert programme in ('ME_L4','MM_L6','APM_L4','PCP_L6')
    review_test=os.environ.get('CALENDAR_BROWSER_REVIEW_TEST')=='1'
    learner,academic=fixture(programme,5001)
    academic['period']['end']=academic['homeCohort']['end']='2027-05-31'
    academic['deliveries']=academic['deliveries'][:1]
    academic['deliveries'][0]['end']='2027-05-31'
    academic['originalDeliveries']=deepcopy(academic['deliveries'])
    academic['learnerGroup']=''
    CatalogDelivery.objects.filter(pk=academic['deliveries'][0]['id']).update(end_date_override=date(2027,5,31))
    CatalogCohort.objects.filter(pk=academic['homeCohort']['id']).update(training_end_date=date(2027,5,31))
    coach=OwnershipTests.person(SimpleNamespace(),72001,'Admin','coach')
    tutor=OwnershipTests.person(SimpleNamespace(),72002,'Tutor','tutor')
    CatalogDelivery.objects.filter(pk=academic['deliveries'][0]['id']).update(local_tutor_id=tutor.uuid)
    CatalogGroup.objects.filter(cohort_id=academic['homeCohort']['id']).update(local_skills_coach_id=coach.uuid)
    ProgrammeScheduleSync.objects.create(programme_id=academic['programmeId'],last_success_at=django.utils.timezone.now())
    d=academic['deliveries'][0]
    for day in (date(2027,2,3),date(2027,2,10),date(2027,2,17),date(2027,2,24)):
        start=datetime.combine(day,datetime.min.time().replace(hour=9),tzinfo=UK)
        DeliverySession.objects.create(programme_id=academic['programmeId'],cohort_id=d['cohortId'],group_id=d['groupId'],
            delivery_id=d['id'],curriculum_revision_id=d['revisionId'],week_id=day.isoformat(),component_id='teaching',
            occurrence_id=day.isoformat(),source_key='synthetic-'+day.isoformat(),delivery_date=day,start_at=start,end_at=start+timedelta(hours=2),title='Synthetic teaching session')

    dynamic=os.environ.get('CALENDAR_BROWSER_DYNAMIC_PERIOD')=='1'
    scenarios={}
    if dynamic:
        project=programme in ('APM_L4','PCP_L6')
        academic['period']={'start':'2027-02-01','end':'2028-06-30'}
        academic['homeCohort'].update(academic['period'])
        home=CatalogCohort.objects.get(pk=academic['homeCohort']['id'])
        home.training_end_date=date(2028,6,30);home.save(update_fields=['training_end_date'])
        group=CatalogGroup.objects.get(pk=d['groupId'])
        dates=[('Strategy','2027-02-03','2027-06-09'),('Journey','2027-06-10' if project else '2027-06-16','2027-09-26' if project else '2027-10-12'),
               ('Intelligence','2027-10-13','2028-01-26'),('AI','2028-02-02','2028-05-30')]
        from personal_calendar.academic import _delivery
        homes=[]
        for index,(name,start,end) in enumerate(dates):
            if not index:
                delivery=CatalogDelivery.objects.get(pk=d['id'])
                delivery.start_date=date.fromisoformat(start);delivery.end_date_override=date.fromisoformat(end)
                delivery.save(update_fields=['start_date','end_date_override'])
            else:
                module=CatalogModule.objects.create(programme_id=academic['programmeId'],name=name,weeks=20)
                revision=CatalogModuleRevision.objects.create(module=module,number=1,name=name,weeks=20)
                delivery=CatalogDelivery.objects.create(group=group,module=module,module_revision=revision,
                    start_date=start,end_date_override=end,local_tutor_id=tutor.uuid)
                delivery.refresh_from_db()
            homes.append(_delivery(delivery))
        older=CatalogCohort.objects.create(programme_id=academic['programmeId'],name='Synthetic older cohort',start_date='2026-10-01',training_end_date='2028-06-30',epa_period=0,epa_unit='days')
        alt_group=CatalogGroup.objects.create(cohort=older,name='Older group',weekday=2,start_time='09:00',end_time='11:00')
        alternative=CatalogDelivery.objects.create(group=alt_group,module_id=homes[-1]['moduleId'],module_revision_id=homes[-1]['revisionId'],
            start_date='2027-09-27',end_date_override='2028-01-28' if project else '2028-01-23',local_tutor_id=tutor.uuid)
        alternative.refresh_from_db();alt=_delivery(alternative,homes[-1]['academicModuleId'])
        academic.update(deliveries=homes,originalDeliveries=deepcopy(homes),contingentDeliveries=[])
        scenarios['none']=deepcopy(academic)
        academic.update(deliveries=[*homes[:2],alt],contingentDeliveries=[homes[2]])
        academic['meetingBasis']['hasPotentialPriorLearning']=True
        scenarios['ppl']=deepcopy(academic)
        scenarios['incomplete']=deepcopy(academic)
        scenarios['incomplete']['meetingBasis']['proposalComplete']=False
        scenarios['changed']=deepcopy(academic)
        scenarios['changed']['deliveries'][-1]['end']='2028-03-23'
        for item in [*homes,alt]:
            day=date.fromisoformat(item['start']);start=datetime.combine(day,datetime.min.time().replace(hour=9),tzinfo=UK)
            DeliverySession.objects.create(programme_id=academic['programmeId'],cohort_id=item['cohortId'],group_id=item['groupId'],
                delivery_id=item['id'],curriculum_revision_id=item['revisionId'],week_id='dynamic-'+item['id'],component_id='teaching',
                occurrence_id='dynamic-'+item['id'],source_key='dynamic-'+item['id'],delivery_date=day,start_at=start,end_at=start+timedelta(hours=2),title='Synthetic teaching session')

    class Calendars(Transport):
        def __call__(self,url,**kwargs):
            response=super().__call__(url,**kwargs)
            if not url.endswith('/token'):
                start,end=instant(kwargs['json']['startTime']),instant(kwargs['json']['endTime'])
                busy=datetime(2027,2,25,11,tzinfo=UK)
                if start<=busy<end:
                    for row in response.json()['value']:
                        row['scheduleItems'].append({'status':'busy','start':{'dateTime':busy.isoformat(),'timeZone':'UTC'},
                            'end':{'dateTime':(busy+timedelta(hours=1)).isoformat(),'timeZone':'UTC'}})
                review_busy=datetime(2027,3,10,13,tzinfo=UK)
                if review_test and start<=review_busy<end:
                    for row in response.json()['value']:
                        row['scheduleItems'].append({'status':'busy','start':{'dateTime':review_busy.isoformat(),'timeZone':'UTC'},
                            'end':{'dateTime':(review_busy+timedelta(hours=1)).isoformat(),'timeZone':'UTC'}})
            return response

    clients=[];counts={};request_metrics=[];last_preview=None;stopped=False;hold_metrics=[]
    from personal_calendar.test_holds import FakeGraph
    fake_holds=FakeGraph()
    def provider():
        client=Client(config(),Calendars());clients.append(client);return Provider(client)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def reply(self,value,status=200):
            self.send_response(status);self.send_header('Content-Type','application/json');self.end_headers()
            self.wfile.write(json.dumps(value,default=str).encode())
        def do_GET(self):self.handle_api()
        def do_POST(self):self.handle_api()
        def handle_api(self):
            global stopped,last_preview
            if self.path=='/fixture/stop' and self.command=='POST':stopped=True;return self.reply({'stopped':True})
            if self.path=='/fixture/process-holds' and self.command=='POST' and os.environ.get('CALENDAR_BROWSER_HOLDS')=='1':
                from personal_calendar import holds
                from personal_calendar.models import MeetingReservation
                row=MeetingReservation.objects.get(learner_id=learner.pk)
                before=len(fake_holds.calls);began=time.perf_counter()
                with CaptureQueriesContext(connections['default']) as queries:
                    holds.run(limit=1,client=fake_holds,reservation_id=row.pk)
                calls=fake_holds.calls[before:]
                hold_metrics.append({'elapsedMs':round((time.perf_counter()-began)*1000),'queries':len(queries),
                    'batches':len(calls),'operations':sum(len(c) for c in calls),
                    'stages':{stage:sum(s==stage for c in calls for _,s in c) for stage in ('discover','create','verify')}})
                return self.reply({'processed':True,'metrics':hold_metrics[-1]})
            if self.path.startswith('/fixture/scenario/') and self.command=='POST' and dynamic:
                name=self.path.rsplit('/',1)[-1]
                if name not in scenarios:return self.reply({'error':'Unknown isolated scenario'},400)
                academic.clear();academic.update(deepcopy(scenarios[name]));last_preview=None
                return self.reply({'scenario':name})
            if self.path=='/learner_api/enrollment-csrf/':return self.reply({'csrfToken':'synthetic-only'})
            if self.path=='/fixture/state':
                calendar=service.build('apprenticeship',learner.pk)
                rows=calendar.get('occurrences',[])
                from personal_calendar.models import MeetingReservation
                return self.reply({'calendar':views.calendar_payload(calendar,SimpleNamespace(GET={'projection':'recurring'})),
                    'rows':rows,'preview':last_preview,'counts':counts,'requestMetrics':request_metrics,
                    'reservations':list(MeetingReservation.objects.filter(learner_id=learner.pk).values('id','status','created_at','expires_at')),
                    'expectedReviewStaffUuid':str(tutor.uuid if programme in ('APM_L4','PCP_L6') else coach.uuid),
                    'graphReadMetrics':[c.metrics for c in clients],'holdMetrics':hold_metrics,'liveGraphRequests':0})
            key='availability' if 'meeting-availability' in self.path else 'reservation' if 'meeting-reservation' in self.path else 'calendar'
            counts[self.command+' '+key]=counts.get(self.command+' '+key,0)+1
            body=self.rfile.read(int(self.headers.get('Content-Length',0))) if self.command=='POST' else None
            request=RequestFactory().generic(self.command,self.path,data=body or b'',content_type='application/json')
            handler={'availability':views.meeting_availability,'reservation':views.meeting_reservation,'calendar':views.learning_calendar}[key]
            began=time.perf_counter()
            stages={}
            def measured(module,name,label):
                original=getattr(module,name)
                def invoke(*args,**kwargs):
                    started=time.perf_counter();before=len(connections['default'].queries_log)+len(connections['enrolment'].queries_log)
                    try:return original(*args,**kwargs)
                    finally:
                        slot=stages.setdefault(label,{'calls':0,'ms':0,'queries':0});slot['calls']+=1
                        slot['ms']+=round((time.perf_counter()-started)*1000,2)
                        slot['queries']+=len(connections['default'].queries_log)+len(connections['enrolment'].queries_log)-before
                return invoke
            with CaptureQueriesContext(connections['default']) as q0,CaptureQueriesContext(connections['enrolment']) as q1,ExitStack() as timing:
                if os.environ.get('RESERVATION_AUDIT_STAGES')=='1':
                    for module,name,label in [('academic','resolve','academic'),('ownership','load','ownership'),('sessions','project','teaching'),
                        ('on_demand','fetch','freshAvailability'),('service','preview','calculation'),('reservations','protect_slots','internalConflictLocks'),('occurrences','persist','occurrencePersistence')]:
                        target=import_module('personal_calendar.'+module)
                        timing.enter_context(patch.object(target,name,side_effect=measured(target,name,label)))
                    timing.enter_context(patch.object(views,'build',side_effect=measured(views,'build','calendarResponse')))
                response=inspect.unwrap(handler)(request,'apprenticeship',learner.pk)
            request_metrics.append({'method':self.command,'endpoint':key,'action':(json.loads(body or b'{}')).get('action'),
                'sqlQueries':len(q0)+len(q1),'elapsedMs':round((time.perf_counter()-began)*1000),'responseBytes':len(response.content),
                **({'stages':stages,'sqlMs':round(sum(float(q['time']) for q in [*q0,*q1])*1000,2)} if stages else {})})
            value=json.loads(response.content)
            if self.command=='POST' and key=='calendar' and (json.loads(body or b'{}')).get('action')=='preview_recurring':last_preview=value
            self.reply(value,response.status_code)

    with override_settings(DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter'],PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True,PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED=os.environ.get('CALENDAR_BROWSER_HOLDS')=='1'), \
         patch('personal_calendar.academic.resolve',side_effect=lambda *a,**k:deepcopy(academic)), \
         patch('personal_calendar.on_demand.Provider',side_effect=provider), \
         patch('requests.sessions.Session.request',side_effect=AssertionError('External HTTP prohibited')):
        current=service.build('apprenticeship',learner.pk)
        service.save('apprenticeship',learner.pk,{'action':'reconcile','revision':current['revision'],'contextKey':current['contextKey']},'synthetic')
        port=int(os.environ.get('CALENDAR_BROWSER_PORT','8892'))
        server=HTTPServer(('127.0.0.1',port),Handler)
        print(f'ISOLATED_MARKETING_MCM_UI_READY 127.0.0.1:{port}',flush=True)
        try:
            while not stopped:server.handle_request()
        finally:server.server_close()
finally:
    runner.teardown_databases(old)
