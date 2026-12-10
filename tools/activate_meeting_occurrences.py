"""Bounded Enrolment persistence preflight, recovery and isolated rehearsal.

Default inspection is read-only. No LMS/Graph integration is imported/called.
Live activation stopped after a pre-existing authoritative learner column
mismatch was detected. This tool exposes no live --apply operation.
"""
import copy
import hashlib
import json
import os
import sys
import subprocess
from pathlib import Path
from collections import Counter
from io import StringIO
from datetime import datetime

from activate_delivery_session_dates import target_connection, EXPECTED_HOST, DIRECT_HOST
from django.db import connections, transaction, migrations
from django.db.migrations.executor import MigrationExecutor
from personal_calendar.management.commands.backfill_calendar_occurrences import plan
from django.core.management import call_command
from personal_calendar.models import LearningCalendar, MonthlyCoachingMeeting, ProgressReview
from personal_calendar import occurrences

ROOT=Path(__file__).resolve().parents[1]
TARGET=('personal_calendar','0004_monthlycoachingmeeting_pc_mcm_original_month_and_more')
EXPECTED=[('personal_calendar','0002_occurrence_storage_version'),
          ('personal_calendar','0003_meeting_occurrences'),TARGET]
NEW=('personal_calendar_monthly_coaching_meetings','personal_calendar_progress_reviews')
ARTIFACT=ROOT/'private/meeting-occurrence-activation'
RECOVERY_CONTAINER='codex-meeting-recovery-20261208'


def connect():
    direct=target_connection()
    # The existing management command and calendar services use default. Use
    # the verified direct endpoint for this process only; no settings/env edits.
    for alias in ('default','enrolment'):
        current=connections[alias]
        assert current.settings_dict['ENGINE']=='django.db.backends.postgresql'
        assert current.settings_dict['NAME']=='neondb'
        assert current.settings_dict['HOST'] in (EXPECTED_HOST,DIRECT_HOST)
        current.close()
        configuration=copy.deepcopy(current.settings_dict)
        configuration['HOST']=DIRECT_HOST
        configuration['OPTIONS'].pop('pool',None)
        configuration['CONN_MAX_AGE']=0
        current.settings_dict=configuration
        connections.databases[alias]=configuration
    return connections['default']


def original_tables(connection):
    baseline=json.loads((ROOT/'private/meeting-schema-live-verification.json').read_text())
    assert baseline['project']=='frosty-hall-78301843' and len(baseline['tables'])==28
    result={}
    with connection.cursor() as cursor:
        for row in baseline['tables']:
            table=row['table_name']
            cursor.execute('''SELECT c.oid,n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE c.relname=%s AND n.nspname IN ('public','enrolment','curriculum') AND c.relkind IN ('r','p')''',[table])
            found=cursor.fetchall()
            assert found==[(row['oid'],'public')], f'Unexpected existing table location/OID for {table}.'
            result[table]=row['oid']
    return result


def fingerprints(connection):
    tables=original_tables(connection)
    # Calendar/history are intentionally adopted; all other original tables
    # are evidence that catalogue/RPL/teaching data was not rewritten.
    protected=[('public',t) for t in tables if t not in ('personal_calendar_learningcalendar','personal_calendar_learningcalendarrevision')]
    protected += [('enrolment','Created_users'),('enrolment','Training_Plan_Documents'),('Learner','coach_calendar_event')]
    result={}
    with connection.cursor() as cursor:
        for schema,table in protected:
            qualified=f'"{schema}"."{table}"'
            cursor.execute(f"SELECT count(*),md5(coalesce(string_agg(md5(row_to_json(t)::text),'' ORDER BY md5(row_to_json(t)::text)),'')) FROM {qualified} t")
            count,digest=cursor.fetchone()
            result[f'{schema}.{table}']={'count':count,'digest':digest}
    return result


def table_hashes(connection, tables):
    result={}
    with connection.cursor() as cursor:
        for schema,table in tables:
            cursor.execute(f'''SELECT count(*),md5(coalesce(string_agg(md5(row_to_json(t)::text),'' ORDER BY md5(row_to_json(t)::text)),''))
                FROM "{schema}"."{table}" t''')
            count,digest=cursor.fetchone()
            result[f'{schema}.{table}']={'count':count,'digest':digest}
    return result


def recovery_backup(connection):
    """Read-only consistent logical recovery point; verify by actual restore."""
    import psycopg
    tables=[('public',t) for t in original_tables(connection)] + [('public','django_migrations'),('enrolment','Created_users')]
    filename=ARTIFACT/'pre-activation.dump'
    assert not filename.exists(), 'Do not overwrite a previous recovery archive.'
    environment=os.environ.copy()
    configuration=connection.settings_dict
    environment.update(PGHOST=DIRECT_HOST,PGPORT=str(configuration.get('PORT') or 5432),
        PGDATABASE='neondb',PGUSER=configuration['USER'],PGPASSWORD=configuration['PASSWORD'],PGSSLMODE='require')
    with transaction.atomic(),connection.cursor() as cursor:
        cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        cursor.execute('SELECT pg_export_snapshot()')
        exported=cursor.fetchone()[0]
        before=table_hashes(connection,tables)
        command=['docker','run','--rm']
        for key in ('PGHOST','PGPORT','PGDATABASE','PGUSER','PGPASSWORD','PGSSLMODE'):
            command += ['-e',key]
        command += ['postgres:18-alpine','pg_dump','--format=custom','--snapshot='+exported]
        for schema,table in tables:
            command += ['--table='+f'"{schema}"."{table}"']
        with filename.open('wb') as output:
            process=subprocess.run(command,env=environment,stdout=output,stderr=subprocess.PIPE,timeout=240)
        if process.returncode:
            raise RuntimeError('Read-only PostgreSQL recovery export failed; no activation performed.')
    return restore_archive(connection, expected=before)


def restore_archive(connection, expected=None):
    """Restore scoped archive; external, untouched FK dependencies stay live.

    The archive retains every source FK. Only four existing Created_users FKs
    to non-exported Learner/organisation tables are omitted in the disposable
    local fixture. Meeting-table FKs are applied and checked in rehearsal.
    """
    import psycopg
    filename=ARTIFACT/'pre-activation.dump'
    tables=[('public',t) for t in original_tables(connection)] + [('public','django_migrations'),('enrolment','Created_users')]
    if expected is None:
        with transaction.atomic(),connection.cursor() as cursor:
            cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            expected=table_hashes(connection,tables)
    listing=subprocess.run(['docker','run','--rm','-i','postgres:18-alpine','pg_restore','--list'],
        input=filename.read_bytes(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True).stdout.decode()
    excluded=[line for line in listing.splitlines() if 'FK CONSTRAINT enrolment Created_users ' in line]
    assert len(excluded)==4, 'Unexpected external reference dependency set.'
    toc=ARTIFACT/'isolated-restore.list'
    toc.write_text('\n'.join(line for line in listing.splitlines() if line not in excluded)+'\n',encoding='utf-8')
    # No source credentials are passed to this local verification container.
    subprocess.run(['docker','stop',RECOVERY_CONTAINER],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    subprocess.run(['docker','run','--rm','-d','--name',RECOVERY_CONTAINER,
        '-e','POSTGRES_HOST_AUTH_METHOD=trust','-e','POSTGRES_DB=recovery_probe',
        '-p','127.0.0.1:55440:5432','postgres:18-alpine'],check=True,stdout=subprocess.DEVNULL)
    import time
    for _ in range(30):
        process=subprocess.run(['docker','exec',RECOVERY_CONTAINER,'pg_isready','-h','127.0.0.1','-U','postgres'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if process.returncode==0: break
        time.sleep(0.5)
    with psycopg.connect(host='127.0.0.1',port=55440,dbname='recovery_probe',user='postgres',autocommit=True) as probe:
        probe.execute('CREATE SCHEMA enrolment')
        probe.execute('CREATE SCHEMA curriculum')
    subprocess.run(['docker','cp',str(toc),RECOVERY_CONTAINER+':/tmp/meeting-restore.list'],check=True,stdout=subprocess.DEVNULL)
    with filename.open('rb') as source:
        process=subprocess.run(['docker','exec','-i',RECOVERY_CONTAINER,'pg_restore','-U','postgres',
            '-d','recovery_probe','--no-owner','--no-acl','--exit-on-error','--use-list=/tmp/meeting-restore.list'],stdin=source,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=180)
    if process.returncode:
        (ARTIFACT/'isolated-restore-error.txt').write_bytes(process.stderr)
        raise RuntimeError('Recovery archive restore verification failed; no activation performed.')
    # Use a separate Django connection, never redirect the verified live one.
    config=copy.deepcopy(connection.settings_dict)
    config.update(HOST='127.0.0.1',PORT='55440',NAME='recovery_probe',USER='postgres',PASSWORD='',OPTIONS={},CONN_MAX_AGE=0)
    connections.databases['meeting_recovery_probe']=config
    local=connections['meeting_recovery_probe']
    assert table_hashes(local,tables)==expected, 'Restored recovery-point rows differ.'
    local.close()
    result={'archive':str(filename.relative_to(ROOT)), 'sha256':hashlib.sha256(filename.read_bytes()).hexdigest(),
        'bytes':filename.stat().st_size,'restoredAndCompared':True,'tables':expected,
        'localFixtureOnlyExternalFkOmissions':4,'allSourceFkDefinitionsRetainedInArchive':True,
        'scope':'28 existing public application tables, migration recorder and authoritative learner reference table; read-only source export'}
    (ARTIFACT/'recovery.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    return result


def command_backfill(*, apply=False):
    output=StringIO()
    call_command('backfill_calendar_occurrences',apply=apply,stdout=output)
    result=json.loads(output.getvalue())
    if any(row['mode']=='blocked' for row in result['calendars']):
        (ARTIFACT/'backfill-blocked.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    assert not any(row['mode']=='blocked' for row in result['calendars']), 'Backfill blocked; transaction must be rolled back.'
    return result


def original_state(connection):
    with connection.cursor() as cursor:
        cursor.execute('SELECT id,learner_kind,learner_id,revision,academic_snapshot,preferences FROM public.personal_calendar_learningcalendar ORDER BY id')
        calendars=[dict(zip(('id','kind','learner','revision','snapshot','preferences'),row)) for row in cursor.fetchall()]
        cursor.execute('SELECT id,md5(row_to_json(t)::text) FROM public.personal_calendar_learningcalendarrevision t ORDER BY id')
        history=dict(cursor.fetchall())
    return {'calendars':calendars,'history':history}


def verification(connection, original, expected):
    """Actual typed rows and constraints, never calendar-title content."""
    result={'tables':{},'calendars':[]}
    for model in (MonthlyCoachingMeeting,ProgressReview):
        table=model._meta.db_table
        with connection.cursor() as cursor:
            cursor.execute('''SELECT a.attname,n.nspname,c.relname,k.convalidated FROM pg_constraint k
                JOIN pg_class c ON k.confrelid=c.oid JOIN pg_namespace n ON c.relnamespace=n.oid
                JOIN pg_attribute a ON a.attrelid=k.conrelid AND a.attnum=k.conkey[1]
                WHERE k.conrelid=%s::regclass AND k.contype='f' ''',[table])
            fks=cursor.fetchall()
            target={r[0]:(r[1],r[2]) for r in fks}
            assert all(r[3] for r in fks)
            expected_fk={'learner_id':('enrolment','Created_users'),'calendar_id':('public','personal_calendar_learningcalendar'),
                'programme_id':('public','programme_suitability_catalogprogramme'),'cohort_id':('public','programme_suitability_catalogcohort'),
                'preference_revision_id':('public','personal_calendar_learningcalendarrevision')}
            if model is ProgressReview:
                expected_fk.update(academic_module_id=('public','programme_suitability_catalogmodule'),module_delivery_id=('public','programme_suitability_catalogdelivery'))
            assert target==expected_fk
            cursor.execute(f'''SELECT count(*) FROM {table} o LEFT JOIN enrolment."Created_users" u ON u.id=o.learner_id WHERE u.id IS NULL''')
            assert cursor.fetchone()[0]==0
            cursor.execute(f'''SELECT learner_id,requirement_id,count(*) FROM {table} GROUP BY learner_id,requirement_id HAVING count(*)>1''')
            assert not cursor.fetchall()
            columns='learner_id,coaching_month' if model is MonthlyCoachingMeeting else 'learner_id,academic_module_id,review_number'
            where="status IN ('unverified_preference','availability_verified','confirmed','needs_rescheduling')"+(' AND required' if model is ProgressReview else '')
            cursor.execute(f'SELECT {columns},count(*) FROM {table} WHERE {where} GROUP BY {columns} HAVING count(*)>1')
            assert not cursor.fetchall()
            cursor.execute(f'''SELECT count(*) FROM {table} WHERE status NOT IN ('historical','confirmed','cancelled','superseded')
                AND (duration_minutes<>50 OR (start_at IS NOT NULL AND end_at<>start_at+interval '50 minutes'))''')
            assert cursor.fetchone()[0]==0
            cursor.execute('SELECT to_regclass(%s),to_regclass(%s),to_regclass(%s)',[table,
                'public.'+model._meta.db_table.replace('"','').split('.')[-1],
                'enrolment.'+model._meta.db_table.replace('"','').split('.')[-1]])
            present,public,other=cursor.fetchone()
            assert present and not public and not other
        result['tables'][table.replace('"','')]={'count':model.objects.count(),
            'statuses':dict(Counter(model.objects.values_list('status',flat=True))),
            'learnerForeignKeyValid':True,'foreignKeys':expected_fk,'duplicates':0,'provisionalDurationViolations':0}
    current_history=original_state(connection)['history']
    assert all(current_history.get(key)==value for key,value in original['history'].items()), 'Existing revision history changed.'
    for old in original['calendars']:
        calendar=LearningCalendar.objects.get(pk=old['id'])
        saved=occurrences.read(calendar)
        assert calendar.occurrence_storage_version==1 and calendar.preferences=={}
        assert calendar.academic_snapshot.get('_recurringPreferences',{})==old['snapshot'].get('_recurringPreferences',{})
        planned=expected[old['id']]
        assert set(old['preferences']) <= set(saved), 'An original saved preference was lost.'
        for key,previous in old['preferences'].items():
            actual=saved[key]; selected=planned[key]
            assert actual['status']==selected['status']
            for attribute in ('start','end'):
                if selected.get(attribute):
                    assert datetime.fromisoformat(actual[attribute])==datetime.fromisoformat(selected[attribute])
            if previous.get('status') in ('historical','confirmed','cancelled','superseded') or previous.get('externalEventId'):
                assert actual['status']==previous['status']
                for attribute in ('start','end'):
                    assert actual.get(attribute)==previous.get(attribute)
        result['calendars'].append({'calendarId':calendar.pk,'legacyPreferencesRetained':len(old['preferences']),
            'savedPreferences':len(saved),'mcmRows':MonthlyCoachingMeeting.objects.filter(calendar=calendar).count(),
            'prRows':ProgressReview.objects.filter(calendar=calendar).count(),'recurringPreferencesPreserved':True})
    result['existingHistoryPreserved']=True
    return result


def migrate_and_backfill(connection, *, rehearsal=False):
    assert rehearsal and connection.settings_dict['HOST']=='127.0.0.1' and str(connection.settings_dict['PORT'])=='55440' and connection.settings_dict['NAME']=='recovery_probe', 'Live activation is blocked pending authoritative learner model/schema review.'
    # The isolated rehearsal is one transaction, so a blocked backfill cannot
    # leave partial migrations or data changes even in the recovery fixture.
    with transaction.atomic(),connection.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout='5s'")
        cursor.execute("SET LOCAL statement_timeout='120s'")
        cursor.execute('LOCK TABLE public.personal_calendar_learningcalendar,public.personal_calendar_learningcalendarrevision IN SHARE ROW EXCLUSIVE MODE')
        executor=MigrationExecutor(connection)
        pending=executor.migration_plan([TARGET])
        assert [(m.app_label,m.name) for m,b in pending if not b]==EXPECTED and not any(b for _,b in pending)
        old=original_state(connection)
        state=executor.loader.project_state([('personal_calendar','0001_initial')])
        legacy=state.apps.get_model('personal_calendar','LearningCalendar')
        expected={c.pk:plan(c)[1] for c in legacy.objects.all()}
        executor.migrate([TARGET])
        dry=command_backfill()
        applied=command_backfill(apply=True)
        assert len(applied['calendars'])==len(old['calendars'])
        checked=verification(connection,old,expected)
        identities={(model._meta.db_table,str(row.pk),row.requirement_id) for model in (MonthlyCoachingMeeting,ProgressReview) for row in model.objects.all()}
        history_before=len(original_state(connection)['history'])
        repeat=command_backfill(apply=True)
        assert repeat['calendars']==[]
        assert identities=={(model._meta.db_table,str(row.pk),row.requirement_id) for model in (MonthlyCoachingMeeting,ProgressReview) for row in model.objects.all()}
        assert history_before==len(original_state(connection)['history'])
        checked.update(rehearsal=rehearsal,appliedMigrations=EXPECTED,backfillDryRun=dry,backfillApplied=applied,
            repeatedBackfillIdempotent=True,stableMeetingIds=True)
    return checked


def rehearse():
    for alias in ('default','enrolment'):
        current=connections[alias]
        current.close()
        config=copy.deepcopy(current.settings_dict)
        config.update(HOST='127.0.0.1',PORT='55440',NAME='recovery_probe',USER='postgres',PASSWORD='',OPTIONS={},CONN_MAX_AGE=0)
        current.settings_dict=config
        connections.databases[alias]=config
    assert connections['default'].settings_dict['HOST']=='127.0.0.1'
    def diagnose(execute,sql,params,many,context):
        try:
            return execute(sql,params,many,context)
        except Exception as error:
            cause=getattr(error,'__cause__',None)
            diag=getattr(cause,'diag',None)
            if diag:
                # No SQL parameters, row contents or event metadata are logged.
                (ARTIFACT/'rehearsal-error.json').write_text(json.dumps({
                    'constraint':diag.constraint_name,'table':diag.table_name,
                    'column':diag.column_name,'primaryMessage':diag.message_primary},indent=2),encoding='utf-8')
            raise
    with connections['default'].execute_wrapper(diagnose):
        result=migrate_and_backfill(connections['default'],rehearsal=True)
    (ARTIFACT/'rehearsal.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    return result


def inspect(connection):
    executor=MigrationExecutor(connection)
    pending=executor.migration_plan([TARGET])
    assert [(m.app_label,m.name) for m,back in pending if not back]==EXPECTED and not any(back for _,back in pending), 'Unexpected migration plan; stop.'
    operations=[]; hashes={}
    for migration,_ in pending:
        name=migration.name
        hashes[name]=hashlib.sha256((ROOT/'backend/personal_calendar/migrations'/f'{name}.py').read_bytes()).hexdigest()
        operations.append({'migration':name,'dependencies':migration.dependencies,
                           'operations':[type(op).__name__ for op in migration.operations]})
        if name.startswith('0002'):
            assert len(migration.operations)==1
            op=migration.operations[0]
            assert isinstance(op,migrations.AddField) and op.model_name=='learningcalendar' and op.name=='occurrence_storage_version'
        elif name.startswith('0003'):
            assert len(migration.operations)==3
            assert isinstance(migration.operations[0],migrations.RunPython) and migration.operations[0].code.__name__=='require_curriculum_schema'
            creates=migration.operations[1:]
            assert all(isinstance(op,migrations.CreateModel) for op in creates)
            assert {op.options['db_table'] for op in creates}=={f'"curriculum"."{t}"' for t in NEW}
        else:
            assert len(migration.operations)==3 and all(isinstance(op,migrations.AddConstraint) for op in migration.operations)
            assert {op.model_name for op in migration.operations}=={'monthlycoachingmeeting','progressreview'}
    sql='\n'.join(executor.loader.collect_sql(pending))
    assert not any(word in sql.upper() for word in ('SET SCHEMA','SEARCH_PATH','ALTER DATABASE','ALTER ROLE','DROP TABLE','CREATE SCHEMA'))
    legacy=executor.loader.project_state([('personal_calendar','0001_initial')]).apps.get_model('personal_calendar','LearningCalendar')
    details=[]
    for calendar in legacy.objects.using('default').all():
        snapshot,prefs,required,contingent,summary=plan(calendar)
        durations=Counter(int((__import__('datetime').datetime.fromisoformat(v['end'])-__import__('datetime').datetime.fromisoformat(v['start'])).total_seconds()/60)
                          for v in calendar.preferences.values() if v.get('start') and v.get('end'))
        details.append({'calendarId':calendar.pk,'legacyPreferences':len(calendar.preferences),
            'requiredOccurrences':len(required),'contingentOccurrences':len(contingent),
            'plannedPreferences':len(prefs),'originalStatuses':dict(Counter(v.get('status') for v in calendar.preferences.values())),
            'plannedStatuses':dict(Counter(v.get('status') for v in prefs.values())),
            'legacyDurations':dict(durations),'requiresReview':len(summary['affected'])})
    with connection.cursor() as cursor:
        cursor.execute('SELECT current_database(),current_setting(%s),version()', ['search_path'])
        database,path,version=cursor.fetchone()
        assert database=='neondb'
        cursor.execute('SELECT has_schema_privilege(current_user,%s,%s),has_schema_privilege(current_user,%s,%s)', ['curriculum','USAGE','curriculum','CREATE'])
        assert all(cursor.fetchone())
        for table in NEW:
            cursor.execute('SELECT to_regclass(%s),to_regclass(%s),to_regclass(%s)', [f'curriculum.{table}',f'public.{table}',f'enrolment.{table}'])
            assert cursor.fetchone()==(None,None,None), 'Unexpected pre-existing occurrence table.'
    ARTIFACT.mkdir(parents=True,exist_ok=True)
    (ARTIFACT/'reviewed-migrations.sql').write_text(sql,encoding='utf-8')
    result={'project':'frosty-hall-78301843','branch':'br-wild-rain-aqcd99bk','branchName':'production','database':database,
            'serverVersion':version,'searchPath':path,'migrations':operations,'migrationSha256':hashes,
            'originalTableOids':original_tables(connection),'protected':fingerprints(connection),'backfillPlan':details}
    (ARTIFACT/'preflight.json').write_text(json.dumps(result,indent=2,default=str),encoding='utf-8')
    return result


if __name__=='__main__':
    if set(sys.argv[1:])-{'--backup','--restore-recovery','--rehearse'}:
        raise SystemExit('Unsupported operation. Live activation remains blocked; only inspection/recovery/rehearsal are available.')
    if '--rehearse' in sys.argv:
        result=rehearse()
        print(json.dumps(result))
        connections.close_all()
        sys.exit(0)
    connection=connect()
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
        cursor.execute("SET LOCAL statement_timeout='60s'")
        result=inspect(connection)
    print(json.dumps({k:result[k] for k in ('project','branch','database','serverVersion','searchPath','backfillPlan')}))
    if '--backup' in sys.argv:
        recovery=recovery_backup(connection)
        print(json.dumps({k:recovery[k] for k in ('archive','sha256','bytes','restoredAndCompared')}))
    if '--restore-recovery' in sys.argv:
        recovery=restore_archive(connection)
        print(json.dumps({k:recovery[k] for k in ('archive','sha256','bytes','restoredAndCompared')}))
    connections.close_all()
