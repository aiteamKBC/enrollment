"""Explicitly read-only LMS scheduling schema/access audit; no record changes."""
import json
import os
import sys
from pathlib import Path
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'backend'))
os.environ['DJANGO_SETTINGS_MODULE'] = 'enrollment_service.settings'
os.environ['CURRICULUM_WARM'] = '0'
os.environ['ENGLAND_HOLIDAY_AUTO_SYNC'] = '0'
import django
django.setup()
from personal_calendar.session_source import connect

conn = connect()
conn.read_only = True
result = {}
try:
    with conn.cursor() as cur:
        cur.execute("SELECT current_user,current_database(),current_setting('transaction_read_only')")
        role, database, readonly = cur.fetchone()
        result.update(role=role, database=database, branch='lms-ideal-architecture', readOnly=readonly == 'on')
        cur.execute("SELECT c.relname,a.attname,pg_catalog.format_type(a.atttypid,a.atttypmod),has_column_privilege(current_user,c.oid,a.attnum,'SELECT') FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid=a.attrelid JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='curriculum' AND c.relname=ANY(%s) AND a.attnum>0 AND NOT a.attisdropped ORDER BY c.relname,a.attnum", (['modules','weeks','components','live_sessions','live_session_occurrences','groups'],))
        result['columns'] = [{'table': t, 'column': c, 'type': typ, 'select': access} for t,c,typ,access in cur.fetchall()]
        cur.execute("SELECT c.relname,pg_catalog.pg_get_constraintdef(k.oid) FROM pg_catalog.pg_constraint k JOIN pg_catalog.pg_class c ON c.oid=k.conrelid JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='curriculum' AND c.relname=ANY(%s) AND k.contype='f'", (['modules','weeks','components','live_sessions','live_session_occurrences'],))
        result['relationships'] = cur.fetchall()
        cur.execute("SELECT c.relname FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='curriculum' AND (c.relname LIKE '%%session%%' OR c.relname LIKE '%%holiday%%') AND c.relkind='r'")
        result['relatedTables'] = [r[0] for r in cur.fetchall()]
        access = {(r['table'],r['column']):r['select'] for r in result['columns']}
        if all(access.get(pair) for pair in [('components','settings_json'),('weeks','id'),('modules','module_catalogue_id'),('live_sessions','id'),('live_session_occurrences','id')]):
            cur.execute("SELECT m.module_catalogue_id,m.title,m.cohort_id,m.group_id,m.start_date,m.session_week_day,m.session_start_time,m.session_end_time,m.weekly_schedule,m.session_overrides,c.cohort_name,g.group_name FROM curriculum.modules m JOIN curriculum.cohorts c ON c.cohort_id=m.cohort_id JOIN curriculum.groups g ON g.group_id=m.group_id WHERE m.programme_id=%s AND m.title ILIKE %s AND c.cohort_name ILIKE %s AND g.group_name IN ('G1','Group 1') LIMIT 4", ('PROG-ME-L4','Marketing Impact and Planning','%Feb%2027%'))
            result['referenceModules'] = [dict(zip([d.name for d in cur.description], row)) for row in cur.fetchall()]
            ids = [m['module_catalogue_id'] for m in result['referenceModules']]
            cur.execute("SELECT w.id,w.module_catalogue_id,w.week_number,w.display_order,c.id,c.type,c.title,c.status,jsonb_build_object('sessionDate',c.settings_json->'sessionDate','sessionTime',c.settings_json->'sessionTime','sessionDateTimeUtc',c.settings_json->'sessionDateTimeUtc','teamsLiveSessionId',c.settings_json->'teamsLiveSessionId','teamsOccurrenceId',c.settings_json->'teamsOccurrenceId','teamsSessionNumber',c.settings_json->'teamsSessionNumber','teamsStartDateTimeUtc',c.settings_json->'teamsStartDateTimeUtc','durationMinutes',c.settings_json->'durationMinutes','sessionTimeZone',c.settings_json->'sessionTimeZone') AS schedule FROM curriculum.weeks w LEFT JOIN curriculum.components c ON c.week_id=w.id AND c.module_catalogue_id=w.module_catalogue_id AND c.type='live_session' WHERE w.module_catalogue_id=ANY(%s) AND w.week_number<=6 ORDER BY w.module_catalogue_id,w.display_order,w.week_number,w.id,c.id", (ids,))
            result['referenceComponents'] = cur.fetchall()
            cur.execute("SELECT s.id,s.module_catalogue_id,s.module_title,s.timezone,s.status,o.id,o.session_number,o.scheduled_start,o.scheduled_end,o.status FROM curriculum.live_sessions s LEFT JOIN curriculum.live_session_occurrences o ON o.live_session_id=s.id WHERE s.module_catalogue_id=ANY(%s) ORDER BY o.scheduled_start NULLS LAST LIMIT 8", (ids,))
            result['referenceOccurrences'] = cur.fetchall()
finally:
    conn.rollback(); conn.close()
(root / 'private/delivery-schedule-source-schema.json').write_text(json.dumps(result,indent=2,default=str), encoding='utf-8')
print(json.dumps({k:v for k,v in result.items() if k in ('role','readOnly','referenceModules','referenceComponents','referenceOccurrences')},default=str))
