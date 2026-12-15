"""Explicit read-only Enrolment diagnostic. No Graph, LMS, learner writes or .env edits."""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import traceback
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote, urlparse

parser=argparse.ArgumentParser()
parser.add_argument('--learner-id',type=int,required=True)
parser.add_argument('--phase',choices=('before','after'),required=True)
args=parser.parse_args()
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'backend'))
os.environ.update(PYTHONDONTWRITEBYTECODE='1',CURRICULUM_WARM='0',ENGLAND_HOLIDAY_AUTO_SYNC='0')
values={}
for raw in (root/'backend/.env').read_text(encoding='utf-8-sig').splitlines():
    line=raw.strip()
    if line and not line.startswith('#') and '=' in line:
        key,value=line.split('=',1);values[key.strip()]=value.strip().strip(chr(34)+chr(39))
target=urlparse(values['DATABASE_URL']);host=target.hostname.replace('-pooler','')
assert host=='ep-delicate-lab-aqejxa89.c-8.us-east-1.aws.neon.tech' and target.path=='/neondb'
from django.conf import settings
from enrollment_service import settings_test
config={key:getattr(settings_test,key) for key in dir(settings_test) if key.isupper()}
db={'ENGINE':'django.db.backends.postgresql','NAME':'neondb','HOST':host,'PORT':target.port or 5432,
    'USER':unquote(target.username),'PASSWORD':unquote(target.password),
    'OPTIONS':{'sslmode':'require','options':'-c default_transaction_read_only=on -c statement_timeout=30000'}}
config.update(DATABASES={key:dict(db) for key in ('default','enrolment')},
              DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter'],
              ENROLMENT_PROGRAMME_SOURCE=values.get('ENROLMENT_PROGRAMME_SOURCE','catalogue'))
settings.configure(**config)
import requests
with patch.object(requests.sessions.Session,'request',side_effect=AssertionError('External HTTP prohibited.')):
    import django
    django.setup()
    from django.db import connections
    from personal_calendar import service
    for alias in ('default','enrolment'):
        with connections[alias].cursor() as cursor:
            cursor.execute("SELECT current_database(),current_setting('transaction_read_only')")
            assert cursor.fetchone()==('neondb','on')
    queries=[]
    def measured(execute,sql,params,many,context):
        verb=sql.lstrip().split()[0].upper()
        assert verb in ('SELECT','SET','SHOW'),verb
        began=time.perf_counter();result=execute(sql,params,many,context)
        elapsed=(time.perf_counter()-began)*1000
        stack=[f'{Path(f.filename).relative_to(root)}:{f.lineno}:{f.name}'
               for f in traceback.extract_stack() if str(root/'backend') in f.filename and '.venv' not in f.filename]
        tables=re.findall(r'\b(?:FROM|JOIN)\s+((?:"?[\w]+"?\.)?"?[\w]+"?)',sql,re.I)
        queries.append({'tables':tables,'elapsedMs':round(elapsed,2),'rows':context['cursor'].rowcount,
                        'columns':[d.name for d in context['cursor'].description] if context['cursor'].description else [],
                        'identity':hashlib.sha256((sql+repr(params)).encode()).hexdigest()[:16],'stack':stack[-8:]})
        return result
    began=time.perf_counter()
    with ExitStack() as stack:
        for alias in ('default','enrolment'):stack.enter_context(connections[alias].execute_wrapper(measured))
        current=service.build('apprenticeship',args.learner_id,reservation=None)
    elapsed=round((time.perf_counter()-began)*1000)
    counts=Counter(q['identity'] for q in queries)
    output={'phase':args.phase,'verifiedTarget':'frosty-hall-78301843 / br-wild-rain-aqcd99bk / neondb',
            'readOnly':True,'databaseWrites':0,'GraphRequests':0,'elapsedMs':elapsed,
            'sqlElapsedMs':round(sum(q['elapsedMs'] for q in queries),2),'queryCount':len(queries),
            'duplicateQueryExecutions':sum(c-1 for c in counts.values()),
            'programme':current.get('schedulingRules',{}).get('programmeId'),
            'supportPeriod':current.get('supportPeriod'),'requirements':len(current['requirements']),
            'queries':queries}
    folder=root/'private/support-scheduling-performance';folder.mkdir(exist_ok=True)
    (folder/f'{args.phase}-read-only.json').write_text(json.dumps(output,indent=2))
    print(json.dumps({k:v for k,v in output.items() if k!='queries'}))
