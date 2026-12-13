"""Approved Phase 15 storage only. Every production write is separately guarded.

inspect/backup/rehearse are production read-only; apply requires the verified
current-data restore and exact single-migration plan. No Graph calls; any LMS
document references use only the existing explicitly read-only reader account.
"""
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from activate_reservation_storage import connect,tables,data,structure,original_tables
from django.conf import settings
from django.db import connections,transaction,migrations
from django.db.migrations.executor import MigrationExecutor
from psycopg import sql
import psycopg

TARGET=('personal_calendar','0007_outlook_hold_lifecycle')
PREVIOUS=('personal_calendar','0006_reservation_query_indexes')
TABLE='curriculum.personal_calendar_meeting_reservations'
FIELDS={'hold_operations','hold_state','hold_next_attempt_at','hold_lease_id','hold_lease_until'}
INDEXES={'pc_hold_due','pc_hold_lease'}
CHECKS={'pc_hold_state','pc_hold_claim'}
ART=ROOT/'private/phase15-storage-activation-20261211'
MIGRATION=ROOT/'backend/personal_calendar/migrations/0007_outlook_hold_lifecycle.py'
HOST='ep-delicate-lab-aqejxa89.c-8.us-east-1.aws.neon.tech'
META=ART/'neon-target.json'


def save(name,value):
    ART.mkdir(exist_ok=True)
    (ART/name).write_text(json.dumps(value,indent=2,default=str),encoding='utf-8')


def load(name):return json.loads((ART/name).read_text(encoding='utf-8'))
def digest():return hashlib.sha256(MIGRATION.read_bytes()).hexdigest()


def gates():
    names=('PERSONAL_CALENDAR_RESERVATIONS_ENABLED','PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED','PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED')
    result={name:getattr(settings,name,None) for name in names}
    assert all(value is False for value in result.values()),'Unexpected enabled feature gate; stop.'
    return result


def verified_target(c):
    metadata=load('neon-target.json')
    assert metadata['project']=='frosty-hall-78301843' and metadata['branch']=='production'
    assert metadata['branchId']=='br-wild-rain-aqcd99bk' and metadata['host']==HOST
    assert (datetime.now(timezone.utc)-datetime.fromisoformat(metadata['verifiedAt'])).total_seconds()<7200
    assert c.settings_dict['HOST']==HOST and c.settings_dict['NAME']=='neondb'
    with c.cursor() as q:
        q.execute("SELECT current_database(),current_setting('search_path'),pg_is_in_recovery()")
        database,path,replica=q.fetchone()
        assert database=='neondb' and path=='"$user", public' and not replica
    gates()


def plan(c,expected=True):
    executor=MigrationExecutor(c)
    executor.loader.check_consistent_history(c)
    assert not executor.loader.detect_conflicts(),'Migration graph conflicts.'
    node=executor.loader.graph.nodes[TARGET]
    assert node.dependencies==[PREVIOUS] and node.atomic
    ops=node.operations
    assert [type(op) for op in ops]==[migrations.AddField]*5+[migrations.AddIndex]*2+[migrations.AddConstraint]*2
    assert {op.name for op in ops[:5]}==FIELDS
    assert all(op.model_name=='meetingreservation' for op in ops)
    assert {op.index.name for op in ops[5:7]}==INDEXES
    assert {op.constraint.name for op in ops[7:]}==CHECKS
    state=executor.loader.project_state([TARGET])
    assert state.apps.get_model('personal_calendar','MeetingReservation')._meta.db_table=='"curriculum"."personal_calendar_meeting_reservations"'
    migration_plan=executor.migration_plan([TARGET])
    assert [(m.app_label,m.name,back) for m,back in migration_plan]==[(TARGET[0],TARGET[1],False)]*int(expected),'Unexpected migration plan; stop.'
    assert PREVIOUS in executor.loader.applied_migrations
    return executor


def recorder(c):
    with c.cursor() as q:
        q.execute("SELECT app,name,applied::text FROM django_migrations WHERE NOT (app=%s AND name=%s) ORDER BY app,name",TARGET)
        return q.fetchall()


def protected_data(c,inventory):
    """Hash original columns only: additive reservation fields are excluded."""
    result=data(c,{k:v for k,v in inventory.items() if k!=TABLE})
    with c.cursor() as q:
        q.execute('''SELECT count(*),md5(coalesce(string_agg(h,'' ORDER BY h),'')) FROM
            (SELECT md5((to_jsonb(t)-%s::text[])::text) h FROM curriculum.personal_calendar_meeting_reservations t) s''',[sorted(FIELDS)])
        count,value=q.fetchone();result[TABLE]={'rows':count,'md5':value}
    return result


def inventory_snapshot(c):
    inventory=tables(c)
    return {'tables':inventory,'data':protected_data(c,inventory),'structure':structure(c,inventory),'recorder':recorder(c)}


def inspect(c):
    verified_target(c);executor=plan(c)
    with transaction.atomic(using=c.alias),c.cursor() as q:
        q.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        q.execute("SET LOCAL statement_timeout='120s'")
        old=original_tables(c)
        q.execute("SELECT attname FROM pg_attribute WHERE attrelid=%s::regclass AND attnum>0 AND NOT attisdropped",[TABLE])
        assert not (FIELDS & {row[0] for row in q.fetchall()}),'Unexpected partially present hold columns.'
        q.execute("SELECT count(*),pg_total_relation_size(%s::regclass) FROM curriculum.personal_calendar_meeting_reservations",[TABLE])
        count,size=q.fetchone()
        q.execute('SELECT current_timestamp,pg_current_wal_lsn()::text,version()')
        server=q.fetchone()
        q.execute("SELECT count(*) FROM pg_locks WHERE relation=%s::regclass AND NOT granted",[TABLE])
        waiting=q.fetchone()[0];assert waiting==0,'Waiting reservation-table locks; stop.'
    result={'project':'frosty-hall-78301843','branch':'production','database':'neondb','migration':TARGET,
        'sha256':digest(),'gates':gates(),'rows':count,'tableBytes':size,'originalPublicTables':len(old),
        'serverTime':server[0],'walLsn':server[1],'serverVersion':server[2],
        'operations':[op.describe() for op in executor.loader.graph.nodes[TARGET].operations]}
    save('inspection.json',result);print(json.dumps(result,default=str),flush=True)


def backup(c):
    verified_target(c);plan(c)
    archive=ART/'pre-0007-full.dump';assert not archive.exists(),'Recovery archive already exists; refusing overwrite.'
    with transaction.atomic(using=c.alias),c.cursor() as q:
        q.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        q.execute("SET LOCAL statement_timeout='120s'")
        q.execute("SET LOCAL idle_in_transaction_session_timeout='15min'")
        q.execute('SELECT pg_export_snapshot(),current_timestamp,pg_current_wal_lsn()::text')
        exported,at,lsn=q.fetchone()
        state=inventory_snapshot(c)
        q.execute('SELECT DISTINCT unnest(roles) FROM pg_policies')
        roles=[r[0] for r in q.fetchall() if r[0]!='public']
        env=os.environ.copy();config=c.settings_dict
        env.update(PGHOST=HOST,PGPORT=str(config.get('PORT') or 5432),PGDATABASE='neondb',
            PGUSER=config['USER'],PGPASSWORD=config['PASSWORD'],PGSSLMODE='require',PGOPTIONS='-c default_transaction_read_only=on')
        with archive.open('wb') as output:
            result=subprocess.run([str(ROOT/'private/pgsql/bin/pg_dump.exe'),'--format=custom','--lock-wait-timeout=5s','--snapshot='+exported],
                env=env,stdout=output,stderr=subprocess.PIPE,timeout=600,creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            (ART/'backup-error.txt').write_bytes(result.stderr)
            raise RuntimeError('Recovery export failed; no production activation.')
    state.update(createdAt=at,walLsn=lsn,sha256=digest(),policyRoles=roles,
        archive={'file':str(archive.relative_to(ROOT)),'sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'bytes':archive.stat().st_size})
    save('baseline.json',state)
    print(json.dumps({'archive':state['archive'],'sourceTables':len(state['tables']),'recordCounts':{k:v['rows'] for k,v in state['data'].items() if k.startswith('curriculum.personal_calendar')}}),flush=True)


def validate_existing_archive(c):
    """Recover manifest only if a completed archive subsequently matches production.

    An idle timeout closed the original read-only exporter after pg_dump had
    imported its snapshot. pg_dump completed; a read-only COMMIT failure does
    not invalidate its independent imported snapshot. Restore comparison below
    remains mandatory; this action alone cannot authorize activation.
    """
    verified_target(c);plan(c)
    assert not (ART/'baseline.json').exists()
    archive=ART/'pre-0007-full.dump'
    assert archive.exists()
    checked=subprocess.run([str(ROOT/'private/pgsql/bin/pg_restore.exe'),'--list',str(archive)],
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=60,creationflags=subprocess.CREATE_NO_WINDOW)
    assert checked.returncode==0,'Incomplete archive; stop.'
    (ART/'archive-toc.txt').write_bytes(checked.stdout)
    with transaction.atomic(using=c.alias),c.cursor() as q:
        q.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        q.execute("SET LOCAL statement_timeout='120s'")
        state=inventory_snapshot(c)
        q.execute('SELECT current_timestamp,pg_current_wal_lsn()::text');at,lsn=q.fetchone()
        q.execute('SELECT DISTINCT unnest(roles) FROM pg_policies');roles=[r[0] for r in q.fetchall() if r[0]!='public']
    state.update(createdAt=at,walLsnAtValidation=lsn,sha256=digest(),policyRoles=roles,
        archive={'file':str(archive.relative_to(ROOT)),'sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),
                 'bytes':archive.stat().st_size,'originalExporterIdleTimeout':True,
                 'validation':'Requires full restore and comparison to current production before use.'})
    save('baseline.json',state)
    print(json.dumps({'archiveBytes':archive.stat().st_size,'currentSourceTables':len(state['tables']),'restoreComparisonRequired':True}),flush=True)


def local_connection():
    local=load('local-target.json')
    config=copy.deepcopy(connections['default'].settings_dict)
    credentials=json.loads((ROOT/'private/local-postgres.json').read_text())
    config.update(HOST='127.0.0.1',PORT='55439',NAME=local['database'],USER='enrollment_test_owner',PASSWORD=credentials['password'],OPTIONS={},CONN_MAX_AGE=0)
    assert config['NAME'].startswith('phase15_restore_')
    connections.databases['phase15_restore']=config
    return connections['phase15_restore']


def restore():
    state=load('baseline.json');archive=ROOT/state['archive']['file']
    assert hashlib.sha256(archive.read_bytes()).hexdigest()==state['archive']['sha256']
    credentials=json.loads((ROOT/'private/local-postgres.json').read_text())
    name='phase15_restore_'+datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')
    with psycopg.connect(host='127.0.0.1',port=55439,dbname='postgres',user='enrollment_test_owner',password=credentials['password'],autocommit=True) as admin:
        cursor=admin.execute('SELECT current_setting(\'data_directory\')')
        assert Path(cursor.fetchone()[0]).resolve()==(ROOT/'private/postgres-data').resolve()
        admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
    save('local-target.json',{'database':name,'host':'127.0.0.1','port':55439})
    local=local_connection()
    with local.cursor() as q:
        for role in state['policyRoles']:
            q.execute('SELECT 1 FROM pg_roles WHERE rolname=%s',[role])
            if not q.fetchone():q.execute(sql.SQL('CREATE ROLE {} NOLOGIN').format(sql.Identifier(role)))
    env=os.environ.copy()
    env.update(PGHOST='127.0.0.1',PGPORT='55439',PGDATABASE=name,PGUSER='enrollment_test_owner',PGPASSWORD=credentials['password'],PGSSLMODE='disable',PGOPTIONS='')
    # Source column option pg_attver is not supported by vanilla PostgreSQL.
    # Remove ONLY its standalone storage-metadata setters from the local DDL;
    # the original recovery archive remains byte-for-byte untouched.
    filtered_options=0
    for section in ('pre-data','data','post-data'):
        if section=='data':
            command=[str(ROOT/'private/pgsql/bin/pg_restore.exe'),'--section=data','--no-owner','--no-acl','--exit-on-error',str(archive),'--dbname='+name]
        else:
            original=ART/(section+'-original.sql');adapted=ART/(section+'-local.sql')
            result=subprocess.run([str(ROOT/'private/pgsql/bin/pg_restore.exe'),'--section='+section,'--no-owner','--no-acl','--file='+str(original),str(archive)],
                env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=120,creationflags=subprocess.CREATE_NO_WINDOW)
            assert result.returncode==0,'Schema extraction failed.'
            lines=original.read_text(encoding='utf-8').splitlines(keepends=True)
            excluded=[line for line in lines if re.fullmatch(r'ALTER TABLE ONLY .+ ALTER COLUMN .+ SET \(pg_attver=[0-9]+\);',line.strip())]
            filtered_options+=len(excluded)
            adapted.write_text(''.join(line for line in lines if line not in excluded),encoding='utf-8')
            command=[str(ROOT/'private/pgsql/bin/psql.exe'),'--no-psqlrc','--set=ON_ERROR_STOP=1','--file='+str(adapted),'--dbname='+name]
        result=subprocess.run(command,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=600,creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            (ART/'restore-error.txt').write_bytes(result.stderr);raise RuntimeError('Full recovery restore failed in '+section+'; stop.')
    restored=protected_data(local,tables(local))
    assert restored==state['data'],'Restored data differs from recovery snapshot.'
    assert set(tables(local))==set(state['tables'])
    assert schema_equivalent(structure(local,tables(local)))==schema_equivalent(state['structure']),'Restored logical schema differs.'
    result={'restored':True,'fullSchemaAndData':True,'tables':len(state['tables']),'matchedAllDataHashes':True,'archive':state['archive'],'database':name}
    result['localOnlyUnsupportedPgAttverSettersExcluded']=filtered_options
    save('restored.json',result);print(json.dumps(result),flush=True)


def normalized(value):return json.loads(json.dumps(value,default=str))


def schema_equivalent(value):
    """Only normalize varchar-array -> text casts moved into literal elements.

    PostgreSQL minor-version parsing/deparsing can print these equivalent forms
    differently. Names, literals, ordering, column types, all other predicates,
    FK targets, uniqueness and validation flags remain exact comparisons.
    """
    if isinstance(value,dict):return {k:schema_equivalent(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [schema_equivalent(v) for v in value]
    if not isinstance(value,str):return value
    literal=r"'(?:''|[^'])*'"
    source=r'\(ARRAY\[('+literal+r'::character varying(?:, '+literal+r'::character varying)*)\]\)::text\[\]'
    local=r'ARRAY\[(\('+literal+r'::character varying\)::text(?:, \('+literal+r'::character varying\)::text)*)\]'
    def canonical(match):
        literals=re.findall('('+literal+r')::character varying',match.group(1))
        return 'ARRAY['+', '.join(item+'::text' for item in literals)+']'
    return re.sub(local,canonical,re.sub(source,canonical,value))


def validate_restored(c):
    state=load('baseline.json');local=local_connection();inventory=tables(local)
    assert protected_data(local,inventory)==state['data'],'Restored data differs from current production snapshot.'
    assert set(inventory)==set(state['tables'])
    assert schema_equivalent(structure(local,inventory))==schema_equivalent(state['structure']),'Restored logical schema differs.'
    removed=0
    for section in ('pre-data','post-data'):
        removed+=sum(bool(re.fullmatch(r'ALTER TABLE ONLY .+ ALTER COLUMN .+ SET \(pg_attver=[0-9]+\);',line.strip()))
            for line in (ART/(section+'-original.sql')).read_text(encoding='utf-8').splitlines())
    result={'restored':True,'fullSchemaAndData':True,'tables':len(inventory),'matchedAllDataHashes':True,
        'archive':state['archive'],'database':local.settings_dict['NAME'],'localOnlyUnsupportedPgAttverSettersExcluded':removed,
        'equivalentTextArrayCastRenderingNormalized':True,'allOtherLogicalSchemaDefinitionsMatch':True}
    save('restored.json',result);print(json.dumps(result),flush=True)


def verify_schema(c):
    inventory=tables(c)
    meeting_names={'personal_calendar_monthly_coaching_meetings','personal_calendar_progress_reviews','personal_calendar_meeting_reservations'}
    found={key:value for key,value in inventory.items() if value['name'] in meeting_names}
    assert len(found)==3 and all(v['schema']=='curriculum' for v in found.values())
    current=structure(c,{TABLE:inventory[TABLE]})[TABLE]
    fields={row[0]:row for row in current['columns']}
    assert FIELDS.issubset(fields)
    assert fields['hold_operations'][1]=='jsonb' and fields['hold_operations'][2]
    assert fields['hold_state'][1]=='character varying(24)' and fields['hold_state'][2]
    assert fields['hold_lease_id'][1]=='uuid' and not fields['hold_lease_id'][2]
    assert all(fields[name][1]=='timestamp with time zone' and not fields[name][2]
        for name in ('hold_next_attempt_at','hold_lease_until'))
    constraints={row[0]:row for row in current['constraints']}
    assert CHECKS.issubset(constraints) and all(constraints[n][2] for n in CHECKS)
    with c.cursor() as q:
        q.execute('''SELECT i.relname,x.indisvalid,x.indisready,pg_get_indexdef(i.oid) FROM pg_index x
            JOIN pg_class i ON i.oid=x.indexrelid WHERE x.indrelid=%s::regclass ORDER BY i.relname''',[TABLE])
        indexes=q.fetchall();assert all(row[1] and row[2] for row in indexes)
        definitions={row[0]:row[3] for row in indexes}
        assert INDEXES.issubset(definitions)
        assert all(part in definitions['pc_hold_due'] for part in ('hold_next_attempt_at','pending','cleanup_pending','WHERE'))
        assert all(part in definitions['pc_hold_lease'] for part in ('hold_lease_until','processing','WHERE'))
        q.execute('''SELECT conname,confrelid::regclass::text,convalidated FROM pg_constraint
            WHERE conrelid=%s::regclass AND contype='f' ORDER BY conname''',[TABLE])
        foreign_keys=q.fetchall();assert all(row[2] for row in foreign_keys)
        assert 'enrolment."Created_users"' in {row[1] for row in foreign_keys}
        q.execute('''SELECT count(*),count(*) FILTER (WHERE hold_state<>'not_requested'),
            count(*) FILTER (WHERE hold_operations<>'[]'::jsonb OR hold_next_attempt_at IS NOT NULL
            OR hold_lease_id IS NOT NULL OR hold_lease_until IS NOT NULL) FROM curriculum.personal_calendar_meeting_reservations''')
        counts=q.fetchone()
        q.execute("SHOW search_path");assert q.fetchone()[0]=='"$user", public'
        occurrence_integrity={}
        for key in sorted(found):
            q.execute(sql.SQL('SELECT count(*),count(*) FILTER (WHERE u.id IS NULL) FROM {} m LEFT JOIN enrolment."Created_users" u ON u.id=m.learner_id').format(sql.Identifier('curriculum',key.split('.',1)[1])))
            count,orphans=q.fetchone();assert orphans==0
            occurrence_integrity[key]={'rows':count,'orphanLearners':orphans}
    return {'locations':list(found),'columns':current['columns'],'checks':[constraints[n] for n in sorted(CHECKS)],
        'indexes':indexes,'foreignKeys':foreign_keys,'reservationRows':counts[0],
        'holdLifecycles':counts[1],'populatedHoldStorageRows':counts[2],'meetingLearnerIntegrity':occurrence_integrity}


def new_not_null_constraints(c):
    # PostgreSQL 18 materializes the two AddField NOT NULL requirements as named
    # constraints. They belong to the approved new fields, not old table changes.
    with c.cursor() as q:
        q.execute('''SELECT k.conname,a.attname,k.convalidated FROM pg_constraint k
            JOIN pg_attribute a ON a.attrelid=k.conrelid AND a.attnum=ANY(k.conkey)
            WHERE k.conrelid=%s::regclass AND k.contype='n' AND a.attname=ANY(%s)''',
            [TABLE,['hold_operations','hold_state']])
        rows=q.fetchall()
    assert {r[1] for r in rows}=={'hold_operations','hold_state'} and all(r[2] for r in rows)
    return {r[0] for r in rows}


def unchanged(c,before):
    after=tables(c)
    assert normalized(after)==normalized(before['tables']),'Unexpected table/schema/OID/owner/permissions change.'
    actual=structure(c,after)
    not_null_names=new_not_null_constraints(c)
    for key,expected in before['structure'].items():
        value=actual[key]
        if key==TABLE:
            value={
                'columns':[r for r in value['columns'] if r[0] not in FIELDS],
                'constraints':[r for r in value['constraints'] if r[0] not in CHECKS|not_null_names],
                'indexes':[r for r in value['indexes'] if r[0] not in INDEXES]}
        assert normalized(value)==normalized(expected),'Unexpected existing schema change: '+key
    fingerprints=protected_data(c,after)
    assert fingerprints==before['data'],'Unexpected existing record changes.'
    assert normalized(recorder(c))==normalized(before['recorder']),'Unrelated migration recorder change.'
    return {'tables':len(after),'publicTables':sum(v['schema']=='public' for v in after.values()),'allOidsOwnersAclsUnchanged':True,
        'allExistingColumnsConstraintsIndexesUnchanged':True,'allExistingDataHashesUnchanged':True,
        'counts':{k:v['rows'] for k,v in fingerprints.items() if k.startswith('curriculum.personal_calendar') or k in ('enrolment.Created_users','enrolment.Training_Plan_Documents','public.personal_calendar_learningcalendar','public.personal_calendar_learningcalendarrevision')}}


def compatibility(local,fixed_time,*,allow_production=False):
    """Restored learner data; any LMS references are explicitly SELECT-only."""
    from unittest.mock import patch
    from personal_calendar import service,reservations
    from personal_calendar.models import LearningCalendar
    from learner_api.models import EnrolmentUser
    from learner_api.training_plan_document import derive_content
    import socket
    from urllib.parse import urlsplit
    saved={alias:copy.deepcopy(connections[alias].settings_dict) for alias in ('default','enrolment')}
    original_connect=socket.socket.connect
    original_pg_connect=psycopg.connect
    lms_host=urlsplit(os.environ.get('LMS_READONLY_DATABASE_URL','')).hostname
    lms_reads=0
    def guarded_pg_connect(*args,**kwargs):
        nonlocal lms_reads
        driver_options={'autocommit','prepare_threshold','row_factory','cursor_factory','context'}
        parameters=psycopg.conninfo.conninfo_to_dict(args[0] if args else '',**{k:v for k,v in kwargs.items() if k not in driver_options})
        if parameters.get('host')=='127.0.0.1':
            assert str(parameters.get('port'))=='55439'
        elif allow_production and parameters.get('host')==HOST:
            kwargs['options']=kwargs.get('options','')+' -c default_transaction_read_only=on'
        else:
            assert parameters.get('host')==lms_host and parameters.get('user')=='enrolment_modules_reader','Unapproved external database access.'
            kwargs['options']=kwargs.get('options','')+' -c default_transaction_read_only=on'
            lms_reads+=1
        return original_pg_connect(*args,**kwargs)
    def only_local(sock,address):
        if not isinstance(address,tuple) or address[0]!='127.0.0.1' or address[1]!=55439:
            raise RuntimeError('Compatibility attempted an external connection; stop.')
        return original_connect(sock,address)
    try:
        for alias in saved:
            connections[alias].close();config=copy.deepcopy(local.settings_dict)
            connections[alias].settings_dict=config;connections.databases[alias]=config
            with connections[alias].cursor() as q:q.execute('SET default_transaction_read_only=on')
        result=[]
        with patch('django.utils.timezone.now',return_value=fixed_time),patch('socket.socket.connect',only_local),patch('psycopg.connect',guarded_pg_connect):
            for calendar in LearningCalendar.objects.all():
                value=service.build(calendar.learner_kind,calendar.learner_id,now=fixed_time)
                learner=EnrolmentUser.all_learners.only('id').get(pk=calendar.learner_id)
                content=derive_content(learner,activities=True)
                assert reservations.current(calendar.learner_kind,calendar.learner_id) is None
                result.append({'calendarId':calendar.pk,'status':value.get('status'),'events':len(value.get('events',[])),
                    'requirements':len(value.get('requirements',[])),
                    'calendarHash':hashlib.sha256(json.dumps(value,sort_keys=True,default=str).encode()).hexdigest(),
                    'trainingPlanHash':hashlib.sha256(json.dumps(content,sort_keys=True,default=str).encode()).hexdigest()})
        compatibility.lms_reads=getattr(compatibility,'lms_reads',0)+lms_reads
        return result
    finally:
        for alias,config in saved.items():
            connections[alias].close();connections[alias].settings_dict=config;connections.databases[alias]=config


def storage_probe(local):
    """Commit/reconnect on local-only synthetic rows; all probes removed afterward."""
    from uuid import uuid4
    from datetime import timedelta
    from personal_calendar.models import MeetingReservation
    from django.db.models import Max
    assert local.settings_dict['HOST']=='127.0.0.1' and local.settings_dict['NAME'].startswith('phase15_restore_')
    with local.cursor() as q:
        q.execute('''SELECT c.id,c.learner_id,r.id FROM public.personal_calendar_learningcalendar c
            JOIN public.personal_calendar_learningcalendarrevision r ON r.calendar_id=c.id
            JOIN enrolment."Created_users" u ON u."id"=c.learner_id ORDER BY c.id,r.id LIMIT 1''')
        reference=q.fetchone()
    assert reference,'No valid restored calendar/learner/revision available for persistence probe.'
    calendar,learner,revision=reference;now=datetime.now(timezone.utc)
    base=(MeetingReservation.objects.using(local.alias).filter(calendar_id=calendar).aggregate(v=Max('version'))['v'] or 0)+100
    probe_id=uuid4();lease=uuid4();operation=str(uuid4());occurrence=str(uuid4())
    ledger=[{'identity':operation,'reservationId':str(probe_id),'version':base,'occurrenceId':occurrence,
        'staffUuid':str(uuid4()),'mailbox':'synthetic@example.invalid','eventId':'SYNTHETIC-NOT-AN-OUTLOOK-EVENT',
        'stage':'delete_verify','attempts':3,'cleanup':True,'creationUncertain':False,'nextAttemptAt':now.isoformat(),
        'start':now.isoformat(),'end':(now+timedelta(minutes=50)).isoformat()}]
    try:
        row=MeetingReservation.objects.using(local.alias).create(id=probe_id,calendar_id=calendar,learner_id=learner,
            schedule_revision_id=revision,version=base,request_id=uuid4(),status='expired',created_at=now-timedelta(days=3),
            expires_at=now-timedelta(days=1),schedule_hash='synthetic-storage-probe',hold_operations=ledger,
            hold_state='processing',hold_next_attempt_at=now,hold_lease_id=lease,hold_lease_until=now+timedelta(minutes=5))
        local.close()
        restored=MeetingReservation.objects.using(local.alias).get(pk=probe_id)
        assert restored.hold_operations==ledger and restored.hold_lease_id==lease
        assert restored.hold_operations[0]['attempts']==3 and restored.hold_state=='processing'
        # Preserve the old event identity while adding another historical version.
        previous=copy.deepcopy(restored.hold_operations)
        restored.hold_operations.append({**ledger[0],'identity':str(uuid4()),'version':base-1,'eventId':'SYNTHETIC-HISTORICAL-HOLD','stage':'deleted'})
        restored.save(using=local.alias,update_fields=['hold_operations'])
        local.close();restored=MeetingReservation.objects.using(local.alias).get(pk=probe_id)
        assert restored.hold_operations[0]==previous[0] and len(restored.hold_operations)==2
        from django.db import IntegrityError
        rejected=[]
        for values,name in (({'hold_state':'invalid','hold_lease_id':None,'hold_lease_until':None},'pc_hold_state'),({'hold_lease_id':None},'pc_hold_claim')):
            try:
                with transaction.atomic(using=local.alias):MeetingReservation.objects.using(local.alias).filter(pk=probe_id).update(**values)
            except IntegrityError as exc:
                assert exc.__cause__.diag.constraint_name==name
                rejected.append(name)
            else:raise AssertionError('Expected hold storage constraint rejection.')
        # 10,000 local history rows and sparse due cleanup/abandoned claims.
        history=[MeetingReservation(calendar_id=calendar,learner_id=learner,schedule_revision_id=revision,version=base+1+i,
            request_id=uuid4(),status='expired',created_at=now-timedelta(days=10),expires_at=now-timedelta(days=8),
            schedule_hash='synthetic-index-probe',hold_state='cleaned') for i in range(10000)]
        with transaction.atomic(using=local.alias):
            MeetingReservation.objects.using(local.alias).bulk_create(history,batch_size=500)
            MeetingReservation.objects.using(local.alias).filter(pk=probe_id).update(hold_state='cleanup_pending',hold_lease_id=None,hold_lease_until=None)
            with local.cursor() as q:
                q.execute('ANALYZE curriculum.personal_calendar_meeting_reservations')
                q.execute("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) SELECT id FROM curriculum.personal_calendar_meeting_reservations WHERE (hold_state IN ('pending','cleanup_pending') AND hold_next_attempt_at<=%s) OR (hold_state='processing' AND hold_lease_until<=%s) ORDER BY hold_next_attempt_at,id LIMIT 1 FOR NO KEY UPDATE SKIP LOCKED",[now,now])
                explain=q.fetchone()[0]
                if isinstance(explain,str):explain=json.loads(explain)
                assert 'pc_hold_due' in json.dumps(explain) and 'pc_hold_lease' in json.dumps(explain)
            transaction.set_rollback(True,using=local.alias)
        return {'committedReconnected':True,'historicalIdentitiesPreserved':True,'retryStateAndLeasePreserved':True,
            'invalidStatesRejected':rejected,'indexProbeRows':10001,'indexPlan':explain,'graphRequests':0}
    finally:
        MeetingReservation.objects.using(local.alias).filter(pk=probe_id).delete()


def sql_guard(c,approved_sql,ddl):
    """Same exact tested SQL allowlist for the local rehearsal and production."""
    def guarded(execute,statement,params,many,context):
        rendered_statement=statement.as_string(c.connection) if hasattr(statement,'as_string') else str(statement)
        stripped=rendered_statement.strip();upper=stripped.upper()
        if upper.startswith(('ALTER TABLE','CREATE INDEX')):
            rendered=c.ops.compose_sql(stripped,params) if params else stripped
            assert rendered.rstrip(';') in {s.strip().rstrip(';') for s in approved_sql},'Unexpected migration DDL.'
            assert '"curriculum"."personal_calendar_meeting_reservations"' in stripped
            ddl.append(rendered)
        elif upper.startswith('INSERT'):
            assert stripped.startswith('INSERT INTO "django_migrations"') and params and tuple(params[:2])==TARGET
        else:
            assert upper.startswith(('SELECT','SHOW','SET','SAVEPOINT','RELEASE','ROLLBACK','BEGIN','COMMIT')),'Unapproved SQL operation; stop.'
        return execute(statement,params,many,context)
    return guarded


def rehearse():
    state=load('baseline.json');assert digest()==state['sha256']
    assert load('restored.json')['restored']
    local=local_connection();before=inventory_snapshot(local)
    assert before['data']==state['data']
    before_compat=compatibility(local,datetime.fromisoformat(state['createdAt']))
    executor=plan(local)
    with local.schema_editor(collect_sql=True,atomic=True) as editor:
        node=executor.loader.graph.nodes[TARGET]
        node.apply(executor._create_project_state(with_applied_migrations=True),editor)
    save('proposed-sql.json',editor.collected_sql)
    began=time.perf_counter()
    tested_ddl=[]
    with local.execute_wrapper(sql_guard(local,editor.collected_sql,tested_ddl)),transaction.atomic(using=local.alias),local.cursor() as q:
        q.execute("SET LOCAL lock_timeout='5s'");q.execute("SET LOCAL statement_timeout='45s'")
        executor.migrate([TARGET]);verified=verify_schema(local)
    migration_seconds=time.perf_counter()-began
    preserved=unchanged(local,before)
    after_compat=compatibility(local,datetime.fromisoformat(state['createdAt']))
    assert before_compat==after_compat,'Calendar or Training Plan output changed.'
    probe=storage_probe(local)
    unchanged(local,before)
    result={'passed':True,'sha256':digest(),'archive':state['archive'],'migrationSeconds':migration_seconds,
        'schema':verified,'preservation':preserved,'compatibility':after_compat,'storageProbe':probe,'featureGates':gates(),
        'lmsReferenceConnectionsReadOnly':getattr(compatibility,'lms_reads',0),'testedDdlAllowlist':tested_ddl}
    save('rehearsal.json',result)
    print(json.dumps({'rehearsal':'passed','restoredTables':preserved['tables'],'calendarsCompared':len(after_compat),'migrationSeconds':migration_seconds,'storageAndIndexes':'passed'}),flush=True)


def reset_rehearsal(c):
    local=local_connection()
    assert local.settings_dict['HOST']=='127.0.0.1' and local.settings_dict['NAME'].startswith('phase15_restore_')
    with local.cursor() as q:
        q.execute('SELECT count(*) FROM curriculum.personal_calendar_meeting_reservations')
        assert q.fetchone()[0]==0,'Do not reverse populated hold storage.'
    executor=MigrationExecutor(local)
    reverse=executor.migration_plan([PREVIOUS])
    assert [(m.app_label,m.name,back) for m,back in reverse]==[(TARGET[0],TARGET[1],True)]
    executor.migrate([PREVIOUS])
    print('Only the isolated empty-table rehearsal was reset to 0006.',flush=True)


def apply(c):
    """Only 0007, after full restored-current-data rehearsal and exact drift checks."""
    verified_target(c)
    state=load('baseline.json');rehearsal=load('rehearsal.json');restored=load('restored.json')
    assert rehearsal['passed'] and restored['restored']
    assert digest()==state['sha256']==rehearsal['sha256']
    archive=ROOT/state['archive']['file']
    assert hashlib.sha256(archive.read_bytes()).hexdigest()==state['archive']['sha256']
    assert (datetime.now(timezone.utc)-datetime.fromisoformat(state['createdAt'])).total_seconds()<7200,'Recovery/preflight too old.'
    executor=plan(c)
    with transaction.atomic(using=c.alias),c.cursor() as q:
        q.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        before=inventory_snapshot(c)
        assert normalized(before['tables'])==normalized(state['tables']),'Existing tables/OIDs/ACLs changed since backup; stop.'
        assert normalized(before['structure'])==normalized(state['structure']),'Schema drift since restored rehearsal; stop.'
        differences=[key for key,value in before['data'].items() if value!=state['data'].get(key)]
        assert not differences,'Data changed since restored preflight; stop: '+','.join(differences)
        assert normalized(before['recorder'])==normalized(state['recorder']),'Migration history drift; stop.'
        original_tables(c)
    save('immediate-pre-activation.json',before)
    assert not (ART/'committed.json').exists(),'Activation already committed; verify instead of applying again.'
    approved_sql=load('proposed-sql.json')
    # Django uses parameters only for the migration recorder INSERT. All DDL
    # must exactly match the statements tested on the full restored database.
    ddl=[]
    guarded=sql_guard(c,approved_sql,ddl)
    started=datetime.now(timezone.utc).isoformat();began=time.perf_counter()
    try:
        with c.cursor() as q:q.execute('SET default_transaction_read_only=off')
        with c.execute_wrapper(guarded),transaction.atomic(using=c.alias),c.cursor() as q:
            q.execute("SET LOCAL lock_timeout='5s'")
            q.execute("SET LOCAL statement_timeout='45s'")
            executor.migrate([TARGET])
    finally:
        with c.cursor() as q:q.execute('SET default_transaction_read_only=on')
    committed={'migration':TARGET,'startedAt':started,'committedAt':datetime.now(timezone.utc).isoformat(),
        'transactionSeconds':time.perf_counter()-began,'sha256':digest(),'ddl':ddl,'gates':gates(),'archive':state['archive']}
    save('committed.json',committed)
    verify(c)


def verify(c):
    verified_target(c);plan(c,False)
    before=load('immediate-pre-activation.json')
    with transaction.atomic(using=c.alias),c.cursor() as q:
        q.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        schema=verify_schema(c);preserved=unchanged(c,before);original_tables(c)
        assert schema['reservationRows']==before['data'][TABLE]['rows']
        assert schema['holdLifecycles']==0 and schema['populatedHoldStorageRows']==0
        q.execute('SELECT applied::text FROM django_migrations WHERE app=%s AND name=%s',TARGET)
        applied=q.fetchone()[0]
        q.execute("EXPLAIN (FORMAT JSON) SELECT id FROM curriculum.personal_calendar_meeting_reservations WHERE (hold_state IN ('pending','cleanup_pending') AND hold_next_attempt_at<=now()) OR (hold_state='processing' AND hold_lease_until<=now()) ORDER BY hold_next_attempt_at,id LIMIT 1")
        production_plan=q.fetchone()[0]
    result={'applied':TARGET,'appliedAt':applied,'project':'frosty-hall-78301843','branch':'production','branchId':'br-wild-rain-aqcd99bk',
        'database':'neondb','host':HOST,'schema':schema,'preservation':preserved,'featureGates':gates(),
        'recovery':load('baseline.json')['archive'],'rehearsalPassed':load('rehearsal.json')['passed'],
        'productionEmptyTablePlan':production_plan,'verifiedAt':datetime.now(timezone.utc).isoformat()}
    save('activation.json',result)
    print(json.dumps({'applied':TARGET,'targetTable':TABLE,'reservationRows':schema['reservationRows'],
        'existingRowsUnchanged':True,'existingTablesUnchanged':preserved['tables'],'originalPublicTablesVerified':28,
        'featureGates':gates()}),flush=True)


def production_compatibility(c):
    verified_target(c);plan(c,False)
    with c.cursor() as q:
        q.execute('SHOW default_transaction_read_only');assert q.fetchone()[0]=='on'
    value=compatibility(c,datetime.fromisoformat(load('baseline.json')['createdAt']),allow_production=True)
    expected=load('rehearsal.json')['compatibility']
    assert value==expected,'Actual production read outputs differ from the restored rehearsal.'
    result={'passed':True,'calendarsCompared':len(value),'productionOutputsMatchRestoredBeforeAndAfter':True,
        'calendarAndTrainingPlanHashes':value,'allEnrolmentReadsReadOnly':True,
        'lmsConnectionsReadOnly':getattr(compatibility,'lms_reads',0),'graphRequests':0,'featureGates':gates()}
    save('production-compatibility.json',result)
    print(json.dumps({'productionCompatibility':'passed','calendarsCompared':len(value),'graphRequests':0}),flush=True)


if __name__=='__main__':
    assert len(sys.argv)==2 and sys.argv[1] in ('inspect','backup','validate-archive','restore','validate-restored','reset-rehearsal','rehearse','apply','verify','verify-compatibility')
    ART.mkdir(exist_ok=True)
    connection=connect()
    # Read-only is the default, even while preparing a future apply step.
    for alias in ('default','enrolment','delivery_activation'):
        with connections[alias].cursor() as cursor:cursor.execute('SET default_transaction_read_only=on')
    try:{'inspect':inspect,'backup':backup,'validate-archive':validate_existing_archive,'restore':lambda c:restore(),'validate-restored':validate_restored,'reset-rehearsal':reset_rehearsal,'rehearse':lambda c:rehearse(),'apply':apply,'verify':verify,'verify-compatibility':production_compatibility}[sys.argv[1]](connection)
    finally:connections.close_all()
