"""Current availability handler performance, authorised in-process read only."""
import sys,json,time
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from activate_meeting_occurrences import connect
from django.db import connections
from django.conf import settings
from django.test import RequestFactory
from personal_calendar.models import LearningCalendar
from personal_calendar.views import meeting_availability
c=connect()
for alias in ('default','enrolment'):
    with connections[alias].cursor() as q:q.execute('SET default_transaction_read_only=on')
calendar=LearningCalendar.objects.only('learner_kind','learner_id').first()
request=RequestFactory().get('/diagnostic/')
request.user=SimpleNamespace(is_authenticated=True,is_staff=True,is_superuser=True,pk=0)
request.login_account=None
queries=[]
def capture(execute,sql,params,many,context):
    assert sql.lstrip().upper().startswith(('SELECT','SET','BEGIN','COMMIT','SAVEPOINT','RELEASE'))
    result=execute(sql,params,many,context)
    queries.append({'alias':context['connection'].alias,'rows':max(0,context['cursor'].rowcount),
                    'assessment':'FROM "programme_suitability_assessments"' in sql})
    return result
started=time.perf_counter()
with ExitStack() as stack:
    for alias in ('default','enrolment'):stack.enter_context(connections[alias].execute_wrapper(capture))
    response=meeting_availability(request,kind=calendar.learner_kind,learner_id=calendar.learner_id)
value=json.loads(response.content)
result={'readOnly':True,'inProcessHandlerNotBrowser':True,'httpStatus':response.status_code,
        'elapsedMs':round((time.perf_counter()-started)*1000),'allConnectionQueries':len(queries),
        'defaultQueries':sum(q['alias']=='default' for q in queries),
        'assessmentQueries':sum(q['assessment'] for q in queries),'rows':sum(q['rows'] for q in queries),
        'payloadBytes':len(response.content),'status':value.get('status'),'metrics':value.get('metrics'),
        'featureEnabled':settings.PERSONAL_CALENDAR_RESERVATIONS_ENABLED}
(ROOT/'private/graph-on-demand/live-handler-after.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result))
connections.close_all()
