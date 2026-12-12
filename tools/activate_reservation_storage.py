"""Explicitly approved 0005/0006 only; snapshot, full restore and data guards."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from datetime import datetime,timezone

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from activate_meeting_occurrences import connect,original_tables
from django.conf import settings
from django.db import connections,transaction,migrations
from django.db.migrations.executor import MigrationExecutor
from psycopg import sql
import psycopg

ART=ROOT/'private/reservation-storage-activation-20261209'
CONTAINER='codex-reservation-storage-rehearsal-20261209'
PORT=55442
TARGET=('personal_calendar','0006_reservation_query_indexes')
APPROVED=[('personal_calendar','0005_meeting_reservations'),TARGET]
TABLE='personal_calendar_meeting_reservations'


def save(name,value):
    ART.mkdir(exist_ok=True)
    (ART/name).write_text(json.dumps(value,indent=2,default=str),encoding='utf8')


def hashes():
    return {name:hashlib.sha256((ROOT/'backend/personal_calendar/migrations'/f'{name}.py').read_bytes()).hexdigest()
            for _,name in APPROVED}


def tables(c):
    with c.cursor() as q:
        q.execute("""SELECT n.nspname,c.relname,c.oid,pg_get_userbyid(c.relowner),c.relacl::text
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relkind='r'
            AND n.nspname !~ '^pg_' AND n.nspname<>'information_schema' ORDER BY 1,2""")
        return {f'{s}.{t}':{'schema':s,'name':t,'oid':oid,'owner':owner,'acl':acl} for s,t,oid,owner,acl in q.fetchall()}


def data(c,inventory,*,stable=False):
    result={}
    with c.cursor() as q:
        for key,row in inventory.items():
            if key=='public.django_migrations':continue
            table=c.ops.quote_name(row['schema'])+'.'+c.ops.quote_name(row['name'])
            expression="(to_jsonb(t)-'Last_seen_at'-'Expires_at')::text" if stable and key=='login.Login_sessions' else 'row_to_json(t)::text'
            q.execute(f"SELECT count(*),md5(coalesce(string_agg(h,'' ORDER BY h),'')) FROM (SELECT md5({expression}) h FROM {table} t) hashes")
            count,digest=q.fetchone();result[key]={'rows':count,'md5':digest}
    return result


def structure(c,inventory):
    result={key:{'columns':[],'constraints':[],'indexes':[]} for key in inventory}
    by_oid={row['oid']:key for key,row in inventory.items()}
    with c.cursor() as q:
        q.execute('''SELECT a.attrelid,a.attname,format_type(a.atttypid,a.atttypmod),a.attnotnull,
                pg_get_expr(d.adbin,d.adrelid) FROM pg_attribute a LEFT JOIN pg_attrdef d
                ON d.adrelid=a.attrelid AND d.adnum=a.attnum WHERE a.attrelid=ANY(%s) AND a.attnum>0
                AND NOT a.attisdropped ORDER BY a.attrelid,a.attnum''',[list(by_oid)])
        for oid,*row in q.fetchall():result[by_oid[oid]]['columns'].append(tuple(row))
        q.execute('SELECT conrelid,conname,pg_get_constraintdef(oid),convalidated FROM pg_constraint WHERE conrelid=ANY(%s) ORDER BY conrelid,conname',[list(by_oid)])
        for oid,*row in q.fetchall():result[by_oid[oid]]['constraints'].append(tuple(row))
        q.execute('''SELECT x.indrelid,i.relname,pg_get_indexdef(i.oid) FROM pg_index x
            JOIN pg_class i ON i.oid=x.indexrelid WHERE x.indrelid=ANY(%s) ORDER BY x.indrelid,i.relname''',[list(by_oid)])
        for oid,*row in q.fetchall():result[by_oid[oid]]['indexes'].append(tuple(row))
    return result


def migration_plan(c,expected):
    assert settings.PERSONAL_CALENDAR_RESERVATIONS_ENABLED is False
    executor=MigrationExecutor(c)
    executor.loader.check_consistent_history(c)
    assert not executor.loader.detect_conflicts(),'Conflicting migration graph; stop.'
    plan=executor.migration_plan([TARGET])
    assert [(m.app_label,m.name,b) for m,b in plan]==[(a,n,False) for a,n in expected], 'Unexpected migration dependency/plan.'
    for a,n in APPROVED:
        node=executor.loader.graph.nodes[(a,n)]
        if n.startswith('0005'):
            assert len(node.operations)==1 and isinstance(node.operations[0],migrations.CreateModel)
            assert node.operations[0].name=='MeetingReservation'
            assert node.operations[0].options['db_table']=='"curriculum"."'+TABLE+'"'
            assert type(node.operations[0]).__name__=='PreservePopulatedCreateModel'
            assert type(node.operations[0]).database_forwards is migrations.CreateModel.database_forwards
        else:
            assert len(node.operations)==2 and all(type(op) is migrations.AddIndex for op in node.operations)
            assert {op.index.name for op in node.operations}=={'pc_reservation_expiry','pc_reservation_resources'}
    return executor,plan


def recorder_fingerprint(c):
    with c.cursor() as q:
        q.execute("""SELECT count(*),md5(coalesce(string_agg(h,'' ORDER BY h),'')) FROM
            (SELECT md5(row_to_json(m)::text) h FROM django_migrations m WHERE NOT
            (app='personal_calendar' AND name IN (%s,%s))) old""",[n for _,n in APPROVED])
        count,digest=q.fetchone();return {'rows':count,'md5':digest}


def inspect_new(c):
    with c.cursor() as q:
        q.execute('''SELECT n.nspname,c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE c.relname=%s AND c.relkind='r' ORDER BY n.nspname''',[TABLE])
        locations=q.fetchall();assert len(locations)==1 and locations[0][0]=='curriculum'
        q.execute('SELECT count(*) FROM curriculum.'+TABLE);count=q.fetchone()[0];assert count==0,'Unexpected retrospective reservation.'
        q.execute('''SELECT conname,contype,convalidated,pg_get_constraintdef(oid),confrelid::regclass::text
            FROM pg_constraint WHERE conrelid=%s ORDER BY conname''',[locations[0][1]])
        constraints=q.fetchall();assert all(row[2] for row in constraints)
        checks={row[0]:row[3] for row in constraints if row[1]=='c'}
        assert 'pc_reservation_48_hours' in checks and 'created_at' in checks['pc_reservation_48_hours']
        assert all(status in checks['pc_reservation_status'] for status in
            ('temporarily_reserved','confirmed_internally','expired','superseded','requires_rescheduling'))
        targets={row[4] for row in constraints if row[1]=='f'}
        assert targets=={'enrolment."Created_users"','enrolment."Training_Plan_Documents"',
            'personal_calendar_learningcalendar','personal_calendar_learningcalendarrevision','curriculum.'+TABLE},targets
        q.execute('''SELECT i.relname,x.indisvalid,x.indisready,pg_get_indexdef(i.oid) FROM pg_index x
            JOIN pg_class i ON i.oid=x.indexrelid WHERE x.indrelid=%s ORDER BY i.relname''',[locations[0][1]])
        indexes=q.fetchall();assert all(row[1] and row[2] for row in indexes)
        definitions={row[0]:row[3] for row in indexes}
        assert all(part in definitions['pc_reservation_resources'] for part in ('USING gin','jsonb_path_query_array','jsonb_path_ops','WHERE'))
        assert 'expires_at' in definitions['pc_reservation_expiry'] and 'temporarily_reserved' in definitions['pc_reservation_expiry']
        assert {'pc_reservation_expiry','pc_reservation_resources','pc_reservation_active','pc_reservation_version','pc_reservation_request'}.issubset({row[0] for row in indexes})
        q.execute("SELECT current_setting('search_path')");path=q.fetchone()[0];assert path=='"$user", public'
    return {'locations':locations,'rows':count,'constraints':constraints,'indexes':indexes,'searchPath':path}


def baseline(c):
    migration_plan(c,APPROVED)
    with transaction.atomic(using=c.alias),c.cursor() as q:
        q.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        q.execute("SET LOCAL statement_timeout='120s'")
        original_tables(c)
        inventory=tables(c)
        assert not any(row['name']==TABLE for row in inventory.values())
        q.execute('SELECT DISTINCT unnest(roles) FROM pg_policies')
        roles=[row[0] for row in q.fetchall() if row[0]!='public']
        q.execute('SELECT pg_export_snapshot()');snapshot=q.fetchone()[0]
        state={'tables':inventory,'data':data(c,inventory),'structure':structure(c,inventory),
            'hashes':hashes(),'createdAt':datetime.now(timezone.utc).isoformat(),'policyRoles':roles}
        filename=ART/'pre-activation-full.dump';assert not filename.exists()
        env=os.environ.copy();config=c.settings_dict
        env.update(PGHOST=config['HOST'],PGPORT=str(config.get('PORT') or 5432),PGDATABASE=config['NAME'],
            PGUSER=config['USER'],PGPASSWORD=config['PASSWORD'],PGSSLMODE='require',
            PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=120000')
        command=['docker','run','--rm']
        for name in ('PGHOST','PGPORT','PGDATABASE','PGUSER','PGPASSWORD','PGSSLMODE','PGOPTIONS'):command+=['-e',name]
        command+=['postgres:18-alpine','pg_dump','--format=custom','--lock-wait-timeout=5s','--snapshot='+snapshot]
        with filename.open('wb') as target:
            process=subprocess.run(command,env=env,stdout=target,stderr=subprocess.PIPE,timeout=600)
        if process.returncode:
            save('backup-error.json',{'exitCode':process.returncode})
            raise RuntimeError('Full backup failed; no production activation.')
    state['archive']={'file':str(filename.relative_to(ROOT)),'sha256':hashlib.sha256(filename.read_bytes()).hexdigest(),'bytes':filename.stat().st_size}
    save('baseline.json',state)
    print(json.dumps({'backup':state['archive'],'sourceTables':len(inventory),'publicTables':sum(r['schema']=='public' for r in inventory.values())}),flush=True)


def local_connection(source):
    config=copy.deepcopy(source.settings_dict)
    config.update(HOST='127.0.0.1',PORT=str(PORT),NAME='reservation_restore',USER='postgres',PASSWORD='',OPTIONS={},CONN_MAX_AGE=0)
    connections.databases['reservation_restore']=config
    return connections['reservation_restore']


def compatibility(local,fixed_time):
    """Read current restored learner data; no issuance/signature or save call."""
    from unittest.mock import patch
    from personal_calendar import service,reservations
    from personal_calendar.models import LearningCalendar
    from learner_api.models import EnrolmentUser
    from learner_api.training_plan_document import derive_content
    from django.test.utils import CaptureQueriesContext
    for alias in ('default','enrolment'):
        connections[alias].close()
        config=copy.deepcopy(local.settings_dict)
        connections[alias].settings_dict=config
        connections.databases[alias]=config
        with connections[alias].cursor() as q:q.execute('SET default_transaction_read_only=on')
    result=[]
    with patch('django.utils.timezone.now',return_value=fixed_time):
        for calendar in LearningCalendar.objects.all():
            value=service.build(calendar.learner_kind,calendar.learner_id,now=fixed_time)
            learner=EnrolmentUser.all_learners.get(pk=calendar.learner_id)
            content=derive_content(learner,activities=True)
            with CaptureQueriesContext(connections['default']) as captured:
                assert reservations.current(calendar.learner_kind,calendar.learner_id) is None
            assert len(captured)==0
            result.append({'calendarId':calendar.pk,'calendarStatus':value.get('status'),
                'events':len(value.get('events',[])),'requirements':len(value.get('requirements',[])),
                'calendarHash':hashlib.sha256(json.dumps(value,sort_keys=True,default=str).encode()).hexdigest(),
                'trainingPlanHash':hashlib.sha256(json.dumps(content,sort_keys=True,default=str).encode()).hexdigest(),
                'disabledReservationQueries':0})
    return result


def rehearse(c):
    state=json.loads((ART/'baseline.json').read_text(encoding='utf8'))
    assert state['hashes']==hashes()
    filename=ROOT/state['archive']['file']
    assert hashlib.sha256(filename.read_bytes()).hexdigest()==state['archive']['sha256']
    subprocess.run(['docker','run','--rm','-d','--name',CONTAINER,'-e','POSTGRES_HOST_AUTH_METHOD=trust',
        '-e','POSTGRES_DB=reservation_restore','-p',f'127.0.0.1:{PORT}:5432','postgres:18-alpine'],check=True,stdout=subprocess.DEVNULL)
    for _ in range(60):
        result=subprocess.run(['docker','exec',CONTAINER,'pg_isready','-U','postgres'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if result.returncode==0:break
        time.sleep(0.5)
    with psycopg.connect(host='127.0.0.1',port=PORT,dbname='reservation_restore',user='postgres',autocommit=True) as local:
        for role in state['policyRoles']:
            if role!='postgres':local.execute(sql.SQL('CREATE ROLE {} NOLOGIN').format(sql.Identifier(role)))
    with filename.open('rb') as dump:
        result=subprocess.run(['docker','exec','-i',CONTAINER,'pg_restore','-U','postgres','-d','reservation_restore',
            '--no-owner','--no-acl','--exit-on-error'],stdin=dump,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=600)
    if result.returncode:
        (ART/'restore-error.txt').write_bytes(result.stderr)
        raise RuntimeError('Full restore failed; no production activation.')
    local=local_connection(c)
    for delta in state['archive'].get('deltas',[]):
        delta_path=ROOT/delta['file']
        assert hashlib.sha256(delta_path.read_bytes()).hexdigest()==delta['sha256']
        # Only the verified rolling login-session snapshot needs refreshing.
        assert delta_path.name=='auth-session-refresh.dump'
        assert local.settings_dict['HOST']=='127.0.0.1'
        with local.cursor() as q:
            q.execute("SELECT count(*) FROM pg_constraint WHERE contype='f' AND confrelid='login.\"Login_sessions\"'::regclass")
            assert q.fetchone()[0]==0
            q.execute('TRUNCATE ONLY login."Login_sessions"')
        with delta_path.open('rb') as dump:
            subprocess.run(['docker','exec','-i',CONTAINER,'pg_restore','-U','postgres','-d','reservation_restore',
                '--no-owner','--no-acl','--data-only','--exit-on-error'],stdin=dump,check=True,timeout=120)
    old=tables(local)
    assert set(old)==set(state['tables'])
    assert data(local,old)==state['data'],'Restored production data differs.'
    recorder_before=recorder_fingerprint(local)
    fixed_time=datetime.fromisoformat(state['createdAt'])
    before_compatibility=compatibility(local,fixed_time)
    executor,_=migration_plan(local,APPROVED)
    with transaction.atomic(using=local.alias),local.cursor() as q:
        q.execute("SET LOCAL lock_timeout='5s'");q.execute("SET LOCAL statement_timeout='45s'")
        executor.migrate([TARGET]);new=inspect_new(local)
    assert data(local,old)==state['data'],'Rehearsal changed existing rows.'
    assert {k:v['oid'] for k,v in tables(local).items() if k in old}=={k:v['oid'] for k,v in old.items()}
    migration_plan(local,[])
    assert recorder_fingerprint(local)==recorder_before
    after_compatibility=compatibility(local,fixed_time)
    assert before_compatibility==after_compatibility,'Storage changed restored calendar/Training Plan output.'
    result={'passed':True,'allRestoredTables':len(old),'allSourceFkDefinitionsRestored':True,
        'existingDataUnchanged':True,'existingLocalOidsUnchanged':True,'hashes':hashes(),'newTable':new,'archive':state['archive'],
        'compatibility':after_compatibility,'migrationRecorderBaseline':recorder_before}
    save('rehearsal.json',result)
    print(json.dumps({'restoredTables':len(old),'migrationTest':'passed','newRows':new['rows']}),flush=True)


def apply(c):
    state=json.loads((ART/'baseline.json').read_text(encoding='utf8'))
    rehearsal=json.loads((ART/'rehearsal.json').read_text(encoding='utf8'))
    assert rehearsal['passed'] and rehearsal['hashes']==state['hashes']==hashes()
    assert recorder_fingerprint(c)==rehearsal['migrationRecorderBaseline']
    assert hashlib.sha256((ROOT/state['archive']['file']).read_bytes()).hexdigest()==state['archive']['sha256']
    for delta in state['archive'].get('deltas',[]):
        assert hashlib.sha256((ROOT/delta['file']).read_bytes()).hexdigest()==delta['sha256']
    current=tables(c)
    assert current==state['tables'],'Unexpected table/schema/OID/permissions change; stop.'
    assert structure(c,current)=={k:{f:[tuple(x) for x in rows] for f,rows in v.items()} for k,v in state['structure'].items()},'Unexpected column/constraint/index change; stop.'
    stable='stableData' in state
    current_data=data(c,current,stable=stable)
    assert current_data==state.get('stableData',state['data']),'Source data changed since restored rehearsal; refresh preflight, do not activate.'
    executor,_=migration_plan(c,APPROVED)
    started=datetime.now(timezone.utc).isoformat()
    start_clock=time.perf_counter()
    ddl=[]
    def only_approved_writes(execute,statement,params,many,context):
        normalized=statement.lstrip();upper=normalized.upper()
        qualified='"curriculum"."'+TABLE+'"'
        if upper.startswith('INSERT'):
            assert normalized.startswith('INSERT INTO "django_migrations"')
            assert params and params[0]=='personal_calendar' and params[1] in {n for _,n in APPROVED}
        elif upper.startswith('CREATE TABLE'):
            assert normalized.startswith('CREATE TABLE '+qualified)
        elif upper.startswith(('CREATE INDEX','CREATE UNIQUE INDEX')):
            assert ' ON '+qualified in normalized
        elif upper.startswith('ALTER TABLE'):
            assert normalized.startswith('ALTER TABLE '+qualified)
        else:
            assert upper.startswith(('SELECT','SHOW','SET','SAVEPOINT','RELEASE','ROLLBACK','BEGIN','COMMIT')),'Unapproved SQL operation.'
        if upper.startswith(('CREATE','ALTER','INSERT')):ddl.append(normalized)
        return execute(statement,params,many,context)
    with c.execute_wrapper(only_approved_writes),transaction.atomic(using=c.alias),c.cursor() as q:
        q.execute("SET LOCAL lock_timeout='5s'");q.execute("SET LOCAL statement_timeout='45s'")
        executor.migrate([TARGET]);verified=inspect_new(c)
    committed=datetime.now(timezone.utc).isoformat();ddl_seconds=time.perf_counter()-start_clock
    save('committed.json',{'applied':APPROVED,'committedAt':committed,'ddlTransactionSeconds':ddl_seconds,
        'newTable':verified,'featureEnabled':False,'approvedWriteSql':ddl})
    assert {k:v for k,v in tables(c).items() if k in current}==current
    assert data(c,current,stable=stable)==current_data,'Existing data changed after activation; investigate without automatic restore.'
    assert structure(c,current)=={k:{f:[tuple(x) for x in rows] for f,rows in v.items()} for k,v in state['structure'].items()}
    migration_plan(c,[])
    assert recorder_fingerprint(c)==rehearsal['migrationRecorderBaseline']
    assert settings.PERSONAL_CALENDAR_RESERVATIONS_ENABLED is False
    result={'applied':APPROVED,'project':'frosty-hall-78301843','branch':'production','branchId':'br-wild-rain-aqcd99bk',
        'database':'neondb','startedAt':started,'committedAt':committed,'ddlTransactionSeconds':ddl_seconds,'completedAt':datetime.now(timezone.utc).isoformat(),
        'newTable':verified,'allExistingTablesUnchanged':len(current),'publicTablesUnchanged':sum(v['schema']=='public' for v in current.values()),
        'allExistingStableDataHashesUnchanged':True,'expectedExternalAuthRenewalFields':
            ['login.Login_sessions.Last_seen_at','login.Login_sessions.Expires_at'] if stable else [],
        'featureEnabled':False,'hashes':hashes(),'recovery':state['archive']}
    save('activation.json',result)
    print(json.dumps({'applied':APPROVED,'newRows':verified['rows'],'oldTablesUnchanged':len(current),'featureEnabled':False}),flush=True)


if __name__=='__main__':
    assert len(sys.argv)==2 and sys.argv[1] in ('backup','rehearse','apply')
    ART.mkdir(exist_ok=True)
    c=connect()
    assert c.settings_dict['HOST']=='ep-delicate-lab-aqejxa89.c-8.us-east-1.aws.neon.tech' and c.settings_dict['NAME']=='neondb'
    try:{'backup':baseline,'rehearse':rehearse,'apply':apply}[sys.argv[1]](c)
    finally:connections.close_all()
