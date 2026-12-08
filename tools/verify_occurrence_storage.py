"""Synthetic PostgreSQL evidence. Never imports .env or a production connection.

Run --seed once; run again without it in a fresh process, including after
restarting the dedicated Docker database, to verify durable occurrence rows.
"""
import os
import sys
import json
from pathlib import Path
from unittest.mock import patch
from copy import deepcopy

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
os.environ['DJANGO_SETTINGS_MODULE']='personal_calendar.postgres_test_settings'
import django
django.setup()
from django.db import connection
from personal_calendar.postgres_test_runner import prepare
from personal_calendar.test_occurrences import fixture, NOW
from personal_calendar import service, occurrences
from personal_calendar.models import LearningCalendar,MonthlyCoachingMeeting,ProgressReview
from learner_api.models import EnrolmentUser

prepare()
if '--seed' in sys.argv:
    for index,code in enumerate(('ME_L4','MM_L6','PCP_L6','APM_L4')):
        learner_id=6001+index
        if EnrolmentUser.all_learners.filter(pk=learner_id).exists():
            continue
        learner,academic=fixture(code,learner_id)
        with patch('personal_calendar.academic.resolve',side_effect=lambda *a,**k:deepcopy(academic)), \
             patch('personal_calendar.sessions.project',return_value=([],[],[],'restart-fixture')), \
             patch('personal_calendar.service.timezone.now',return_value=NOW):
            current=service.build('apprenticeship',learner_id)
            service.save('apprenticeship',learner_id,{'action':'save_recurring','revision':0,'contextKey':current['contextKey'],
                'recurring':{'coaching':{'key':'last:2' if code in ('PCP_L6','APM_L4') else '25','time':'11:00'},
                             'progress':{'key':'1','time':'13:00'}}},'synthetic-restart-proof')

result={'scope':'Dedicated loopback PostgreSQL only; all learners and curriculum are synthetic','programmes':[], 'schema':{}}
from django.apps import apps
result['existingTableSchemas']={}
with connection.cursor() as cursor:
    for model in apps.get_models(include_auto_created=True):
        if (model._meta.managed and model._meta.app_label in ('programme_suitability','personal_calendar','programme_delivery_sessions')
                and model not in (MonthlyCoachingMeeting,ProgressReview)):
            cursor.execute('SELECT n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.oid=%s::regclass',[model._meta.db_table])
            schema=cursor.fetchone()[0]
            assert schema=='public'
            result['existingTableSchemas'][model._meta.db_table]=schema
assert len(result['existingTableSchemas'])==28
path=ROOT/'private/occurrence-storage-verification.json'
previous=json.loads(path.read_text(encoding='utf-8')) if path.exists() and '--seed' not in sys.argv else {}
previous_ids={r['programme']:r.get('occurrenceIds') for r in previous.get('programmes',[])}
for index,code in enumerate(('ME_L4','MM_L6','PCP_L6','APM_L4')):
    learner_id=6001+index
    calendar=LearningCalendar.objects.get(learner_id=learner_id)
    mcm=MonthlyCoachingMeeting.objects.filter(learner_id=learner_id,status='unverified_preference')
    pr=ProgressReview.objects.filter(learner_id=learner_id,status='unverified_preference')
    assert mcm.count()==12 and pr.count()==4
    assert len(occurrences.read(calendar))==16
    assert calendar.preferences=={} and calendar.occurrence_storage_version==1
    result['programmes'].append({'programme':code,'learnerId':learner_id,'mcmRows':mcm.count(),'prRows':pr.count(),
        'occurrenceIds':sorted(str(r.pk) for r in [*mcm,*pr]),
        'sameLearnerForeignKey':all(r.learner_id==learner_id for r in [*mcm,*pr]),
        'allFiftyMinutes':all((r.end_at-r.start_at).total_seconds()==3000 for r in [*mcm,*pr])})
for model in (MonthlyCoachingMeeting,ProgressReview):
    table=model._meta.db_table
    schema, bare_table = table.replace('"','').split('.')
    with connection.cursor() as cursor:
        cursor.execute('SELECT column_name,data_type,is_nullable FROM information_schema.columns WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position',[schema,bare_table])
        columns=cursor.fetchall()
        cursor.execute('''SELECT conname,pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid=%s::regclass ORDER BY conname''',[table])
        constraints=cursor.fetchall()
        cursor.execute('SELECT indexname,indexdef FROM pg_indexes WHERE schemaname=%s AND tablename=%s ORDER BY indexname',[schema,bare_table])
        indexes=cursor.fetchall()
    example=model.objects.filter(learner_id=6001).order_by('requirement_id').first()
    values={field.name:(getattr(example,field.attname)) for field in model._meta.fields if field.name not in ('metadata','requirement_snapshot')}
    result['schema'][table]={'columns':columns,'constraints':constraints,'indexes':indexes,'anonymisedExample':values}
result['stableIdsAcrossProcesses']=all(previous_ids.get(r['programme'])==r['occurrenceIds'] for r in result['programmes']) if previous_ids and all(previous_ids.values()) else None
if result['stableIdsAcrossProcesses'] is False:
    raise AssertionError('Occurrence identities changed across verification processes.')
path.write_text(json.dumps(result,indent=2,default=str),encoding='utf-8')
print(json.dumps({'independentProcessVerified':True,'stableIdsAcrossProcesses':result['stableIdsAcrossProcesses'],
                  'programmes':[{k:v for k,v in r.items() if k!='occurrenceIds'} for r in result['programmes']],'evidence':str(path)}))
