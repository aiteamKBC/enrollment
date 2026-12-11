"""Read-only before/after replay. Previous code is executed in memory only.

No checkout, file reversion, writes, cache or synthetic production records.
"""
from contextlib import ExitStack
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sys
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from activate_meeting_occurrences import connect
from django.db import connections
from django.test import RequestFactory
from types import SimpleNamespace
from personal_calendar import academic,ownership,service
from personal_calendar.models import LearningCalendar
from personal_calendar.views import meeting_availability
from personal_calendar.policy import UK

OUT=ROOT/'private/graph-on-demand'
c=connect()
for alias in ('default','enrolment'):
    with connections[alias].cursor() as cursor:
        cursor.execute('SET default_transaction_read_only=on')
        cursor.execute("SET statement_timeout='30s'")

def signature():
    result={}
    with c.cursor() as cursor:
        for table in ('personal_calendar_monthly_coaching_meetings','personal_calendar_progress_reviews','personal_calendar_meeting_reservations'):
            cursor.execute("SELECT count(*),md5(coalesce(string_agg(md5(row_to_json(t)::text),'' ORDER BY id),'')) FROM curriculum."+table+' t')
            result[table]=cursor.fetchone()
    return result

def baseline_function():
    source=(ROOT/'backend/personal_calendar/academic.py').read_text()
    source=source.replace("EnrolmentUser.all_learners.only('id', 'group', 'coach_name', 'coach_email')",'EnrolmentUser.all_learners')
    start=source.index('    row = Assessment.objects.filter(')
    end=source.index('    if row is None',start)
    source=source[:start]+"    row = Assessment.objects.filter(learner_id=learner_id, learner_kind=kind).first()\n"+source[end:]
    source=source.replace(', assessment=row','')
    source=re.sub(r"\.only\(\s*'id','module_id','group_id','module_revision_id'.*?'module_revision__weeks'\)", '',source,flags=re.S)
    source=source.replace('        source = EnrolmentUser.all_learners.get(pk=learner_id)\n','')
    namespace=dict(academic.__dict__)
    exec(compile(source,'<prior-academic-read-only-replay>','exec'),namespace)
    return namespace['resolve']

before_rows=signature()
calendar=LearningCalendar.objects.only('learner_kind','learner_id').first()
fixed=datetime.now(UK)
results=[];semantic=None
old_resolve=baseline_function()
old_ownership_source=(ROOT/'backend/personal_calendar/ownership.py').read_text().replace(
    ".select_related('module', 'group__cohort__programme').defer(\n        'staff_assignment_history', 'group__staff_assignment_history')",
    ".select_related('module_revision', 'module', 'group__cohort__programme')")
namespace=dict(ownership.__dict__);exec(compile(old_ownership_source,'<prior-ownership-read-only-replay>','exec'),namespace)
for mode in ('before','after','after-repeat'):
    queries=[]
    def measure(execute,sql,params,many,context):
        if not sql.lstrip().upper().startswith(('SELECT','SET','BEGIN','COMMIT','SAVEPOINT','RELEASE')):
            raise AssertionError('Only reads allowed.')
        started=time.perf_counter();result=execute(sql,params,many,context)
        queries.append({'sql':sql,'ms':round((time.perf_counter()-started)*1000,2),'rows':max(0,context['cursor'].rowcount)})
        return result
    with ExitStack() as stack:
        for alias in ('default','enrolment'):
            stack.enter_context(connections[alias].execute_wrapper(measure))
        stack.enter_context(patch('django.utils.timezone.now',return_value=fixed))
        if mode=='before':
            stack.enter_context(patch('personal_calendar.academic.resolve',old_resolve))
            stack.enter_context(patch('personal_calendar.ownership.load',namespace['load']))
        started=time.perf_counter();data=service.build(calendar.learner_kind,calendar.learner_id)
        elapsed=round((time.perf_counter()-started)*1000)
    digest=hashlib.sha256(json.dumps(data,sort_keys=True,default=str).encode()).hexdigest()
    semantic=semantic or digest
    assert semantic==digest,'Optimisation changed calendar/academic/ownership output.'
    assessment=[q for q in queries if 'FROM "programme_suitability_assessments"' in q['sql']]
    result={'mode':mode,'elapsedMs':elapsed,'queries':len(queries),'rows':sum(q['rows'] for q in queries),
        'assessmentQueries':len(assessment),'assessmentSelectsHistory':any('"history"' in q['sql'].split(' FROM ')[0] for q in assessment),
        'events':len(data['events']),'requirements':len(data['requirements']),'outputHash':digest,
        'sqlElapsedMs':round(sum(q['ms'] for q in queries))}
    results.append(result);print(json.dumps(result),flush=True)
    (OUT/f'schedule-profile-{mode}.json').write_text(json.dumps(queries,indent=2))
after_rows=signature();assert before_rows==after_rows
report={'readOnly':True,'frozenAt':fixed.isoformat(),'results':results,'sameSemanticOutput':True,
        'beforeRows':before_rows,'afterRows':after_rows,'meetingDataUnchanged':True,
        'baseline':'in-memory exact replay of the pre-optimisation reader; no files reverted'}
(OUT/'schedule-optimisation-comparison.json').write_text(json.dumps(report,indent=2))
connections.close_all()
