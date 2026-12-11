"""Loopback-only synthetic Programme Structure staff verification API."""
import sys,os,json,re
from pathlib import Path
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
os.environ['DJANGO_SETTINGS_MODULE']='personal_calendar.postgres_test_settings'
import django
django.setup()
from personal_calendar.postgres_test_runner import prepare
from personal_calendar.test_occurrences import fixture
from programme_suitability.catalog_models import CatalogProgramme,CatalogGroup,CatalogDelivery
from programme_suitability import staff_assignments
from learner_api.models import StaffUser
from login.models import LoginAccount
from enrolment_api import programme_catalog as api
from django.test import RequestFactory
from django.db import connections

prepare()
if not CatalogProgramme.objects.filter(code='PROG-PCP-L6').exists():
    for i,(code,name) in enumerate((('ME_L4','Marketing Executive Level 4'),('MM_L6','Marketing Manager Level 6'),('PCP_L6','Project Controls Professional Level 6'),('APM_L4','Associate Project Manager Level 4'))):
        _,academic=fixture(code,8100+i)
        programme=CatalogProgramme.objects.get(pk=academic['programmeId'])
        programme.name=name;programme.code='PROG-'+code.replace('_','-');programme.save()
        group=CatalogGroup.objects.get(cohort_id=academic['homeCohort']['id'])
        group.name='Group 1';group.save()
        group.cohort.name='Feb 2027';group.cohort.save()
        CatalogGroup.objects.create(cohort=group.cohort,name='Group 2')
        deliveries=list(CatalogDelivery.objects.filter(group=group).select_related('module_revision'))
        for row,title in zip(deliveries,('Stakeholder Management & Reporting','Planning, Scheduling & Integrated Controls')):
            row.module_revision.name=title;row.module_revision.save(update_fields=['name'])
    for pk,name,position,access in ((9101,'Alex Morgan','Admin','coach'),(9102,'Alex Morgan','Admin','enrolment'),(9103,'Taylor Reed','Tutor','tutor'),(9104,'Jordan Ellis','Tutor','tutor'),(9105,'Inactive Admin','Admin','coach')):
        person=StaffUser.objects.create(id=pk,username=name,email=f'{name.lower().replace(" ",".")}.{pk}@example.test',position=position,access=access,status='Inactive' if pk==9105 else 'Active')
        LoginAccount.objects.create(id=pk,subject_type='staff',subject_id=pk,email=person.email,role='staff',is_active=pk!=9105)

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):self.handle_api()
    def do_PATCH(self):self.handle_api()
    def do_POST(self):self.handle_api()
    def handle_api(self):
        try:
            route=self.path.split('?',1)[0]
            prefix='/enrolment_api/programme-structure/catalog/'
            request=RequestFactory().generic(self.command,self.path,data=self.rfile.read(int(self.headers.get('Content-Length',0))),content_type='application/json')
            request._dont_enforce_csrf_checks=True
            request.user=SimpleNamespace(is_authenticated=True,is_staff=True,is_superuser=True,pk=9999)
            path=route.removeprefix(prefix)
            match=re.fullmatch(r'programmes/([^/]+)/(groups|deliveries)/([^/]+)/staff-assignment/',path)
            if route=='/__staff_verification/mutate/' and self.command=='POST':
                # Test-only loopback service already guarded by prepare().
                # Real authoritative fixture rows; never a production route.
                data=json.loads(request.body);pk=data['id'];assert pk in (9101,9200,9201)
                values={key:data[key] for key in ('username','position','access','status') if key in data}
                StaffUser.objects.update_or_create(id=pk,defaults={**values,'email':f'synthetic-{pk}@example.test'})
                LoginAccount.objects.update_or_create(id=pk,defaults={'subject_type':'staff','subject_id':pk,'email':f'synthetic-{pk}@example.test','role':'staff','is_active':True})
                from django.http import JsonResponse
                response=JsonResponse({'saved':True})
            elif match: response=api.staff_assignment(request,programme_id=match[1],resource=match[2],record_id=match[3])
            elif path=='assignment-staff/':response=api.assignment_staff_options(request)
            elif path=='staff/':response=api.staff_options(request)
            elif path=='programmes/':response=api.programmes(request)
            elif re.fullmatch(r'programmes/[^/]+/',path):response=api.programme_detail(request,programme_id=path.split('/')[1])
            else:
                from django.http import JsonResponse
                response=JsonResponse({'referenceRequired':False,'eligibleGroupIds':[],'assigned':0,'available':20,'maximumCapacity':20,'status':'Available'},status=200)
            self.send_response(response.status_code);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(response.content)
        finally:connections.close_all()

print('Synthetic staff verification API ready on 127.0.0.1:8772',flush=True)
ThreadingHTTPServer(('127.0.0.1',8772),Handler).serve_forever()
