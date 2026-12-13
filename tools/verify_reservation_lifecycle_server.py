"""Loopback-only reservation verification against synthetic PostgreSQL records."""
import os,sys,json
from pathlib import Path
from copy import deepcopy
from datetime import datetime,timedelta
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
os.environ['DJANGO_SETTINGS_MODULE']='personal_calendar.postgres_test_settings'
import django
django.setup()
from django.conf import settings
from django.db import connection,connections
from django.test import RequestFactory
from personal_calendar.postgres_test_runner import prepare
from personal_calendar.test_occurrences import fixture
from personal_calendar.models import LearningCalendar
from personal_calendar import reservations as r,service
from personal_calendar.views import learning_calendar,meeting_reservation
from personal_calendar.policy import UK
from uuid import uuid4

assert connection.settings_dict['HOST']=='127.0.0.1' and str(connection.settings_dict['PORT'])=='55439' and connection.settings_dict['NAME']=='occurrence_isolated'
settings.PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True
prepare()
contexts={};clock=datetime(2026,12,9,10,tzinfo=UK)
patch('personal_calendar.academic.resolve',side_effect=lambda kind,learner_id,**kwargs:deepcopy(contexts[int(learner_id)])).start()
patch('personal_calendar.sessions.project',return_value=([],[],[],'synthetic-complete')).start()
patch('personal_calendar.service.timezone.now',side_effect=lambda:clock).start()
programmes=[]
base_learner_id=620000+(uuid4().int%1000000)*10
for index,code in enumerate(('ME_L4','MM_L6','PCP_L6','APM_L4')):
    learner_id=base_learner_id+index
    if LearningCalendar.objects.filter(learner_id=learner_id).exists():
        contexts[learner_id]=LearningCalendar.objects.get(learner_id=learner_id).academic_snapshot
    else:
        learner,academic=fixture(code,learner_id);contexts[learner_id]=academic
        data=service.build('apprenticeship',learner_id)
        r.reserve('apprenticeship',learner_id,{'revision':data['revision'],'contextKey':data['contextKey'],'requestId':str(uuid4()),
            'recurring':{'coaching':{'key':'last:1' if code in ('PCP_L6','APM_L4') else '25','time':'11:00'},'progress':{'key':'1','time':'13:00'}}},'synthetic-browser')
    programmes.append({'code':code,'learnerId':learner_id})
clock+=timedelta(hours=48)
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):self.handle_api()
    def do_POST(self):self.handle_api()
    def handle_api(self):
        path=self.path.split('?',1)[0]
        try:
            if path=='/__reservation-verification/programmes/':return self.reply(200,{'programmes':programmes})
            if path.startswith('/__reservation-verification/document/'):
                learner_id=int(path.rstrip('/').split('/')[-1])
                academic=contexts[learner_id]
                overview={'version':'activities-overview-v6','programme':academic['programmeName'],'startDate':'2027-02-01','endDate':'2028-01-31',
                    'deliveryResponsibility':'Kent Business College','deliverySchedule':'Existing synthetic academic plan',
                    'modules':[{'academicModuleId':academic['deliveries'][0]['academicModuleId'],'title':academic['deliveries'][0]['name'],
                        'description':'Synthetic academic content','hours':100,'startDate':'2027-02-01','endDate':'2027-06-20',
                        'weeks':[],'weekSummaries':[],'activities':[],'coveredKsbs':[]}],
                    'totals':{'moduleHours':100,'meetingHours':0,'totalHours':100},'reviews':[],'unassignedMeetings':[],'warnings':[],'blockers':[]}
                otjh={'activitiesOverview':overview};r.apply_document_schedule(otjh,'apprenticeship',learner_id)
                return self.reply(200,otjh)
            if not path.startswith('/enrolment_api/programme-suitability/'):return self.reply(404,{'error':'Unknown synthetic fixture endpoint'})
            parts=path.rstrip('/').split('/');learner_id=int(parts[-2]);assert learner_id in contexts
            payload=self.rfile.read(int(self.headers.get('Content-Length',0))) if self.command=='POST' else b''
            request=RequestFactory().generic(self.command,path,payload,content_type='application/json');request._dont_enforce_csrf_checks=True
            request.user=SimpleNamespace(is_authenticated=True,is_staff=True,is_superuser=True,pk=0)
            request.login_account=SimpleNamespace(pk=uuid4(),is_active=True,role='learner',subject_type='learner',subject_id=learner_id)
            view=meeting_reservation if parts[-1]=='meeting-reservation' else learning_calendar
            response=view(request,kind='apprenticeship',learner_id=learner_id)
            return self.reply(response.status_code,json.loads(response.content))
        finally:connections.close_all()
    def reply(self,status,data):
        self.send_response(status);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(json.dumps(data).encode())
class Server(ThreadingHTTPServer):request_queue_size=128
print('Synthetic reservation verification ready on 127.0.0.1:8776; PostgreSQL 55439 only.',flush=True)
Server(('127.0.0.1',8776),Handler).serve_forever()
