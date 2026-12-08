"""Allowlisted scheduling reads using the existing LMS account, never a writer."""
from urllib.parse import urlsplit
import os
from psycopg import IsolationLevel
from psycopg.rows import dict_row
from enrollment_service import lms_catalogue_source as catalogue
from enrollment_service import lms_readonly as reader

REQUIRED = {
    'modules': ('module_catalogue_id', 'programme_id', 'cohort_id', 'group_id', 'title', 'status', 'teams_shared_source_module_id'),
    'weeks': ('id', 'module_catalogue_id', 'week_number', 'display_order', 'status', 'copied_from_id'),
    'components': ('id', 'week_id', 'module_catalogue_id', 'type', 'title', 'status', 'settings_json', 'copied_from_id'),
    'live_sessions': ('id', 'module_catalogue_id', 'module_title', 'timezone', 'status'),
    'live_session_occurrences': ('id', 'live_session_id', 'session_number', 'scheduled_start', 'scheduled_end', 'status'),
}
SCHEMA_SQL = """SELECT c.relname AS table_name,a.attname AS column_name,
 has_schema_privilege(current_user,n.oid,'USAGE') AND has_column_privilege(current_user,c.oid,a.attnum,'SELECT') AS readable
 FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
 JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname='curriculum' AND c.relname=ANY(%s) AND a.attnum>0 AND NOT a.attisdropped"""
MODULES_SQL = """SELECT module_catalogue_id,programme_id,cohort_id,group_id,title,status,teams_shared_source_module_id
 FROM curriculum.modules WHERE programme_id=%s ORDER BY module_catalogue_id LIMIT 5001"""
WEEKS_SQL = """SELECT w.id,w.module_catalogue_id,w.week_number,w.display_order,w.status,w.copied_from_id
 FROM curriculum.weeks w JOIN curriculum.modules m ON m.module_catalogue_id=w.module_catalogue_id
 WHERE m.programme_id=%s ORDER BY w.module_catalogue_id,w.display_order,w.id LIMIT 10001"""
COMPONENTS_SQL = """SELECT c.id,c.module_catalogue_id,c.week_id,c.type,c.title,c.status,c.copied_from_id,
 c.settings_json->>'sessionDate' AS saved_date,c.settings_json->>'sessionTime' AS saved_time,
 c.settings_json->>'sessionTimeZone' AS saved_timezone,c.settings_json->>'sessionDateTimeUtc' AS saved_instant,
 c.settings_json->>'durationMinutes' AS duration_minutes,
 c.settings_json->>'teamsLiveSessionId' AS series_id,c.settings_json->>'teamsOccurrenceId' AS occurrence_id,
 c.settings_json->>'teamsSessionNumber' AS session_number,
 c.settings_json->>'extraTeamsLiveSessionId' AS extra_series_id,
 c.settings_json->>'teamsMeetingScope' AS meeting_scope
 FROM curriculum.components c JOIN curriculum.modules m ON m.module_catalogue_id=c.module_catalogue_id
 WHERE m.programme_id=%s AND c.type IN ('live_session','live-session') ORDER BY c.module_catalogue_id,c.week_id,c.id LIMIT 20001"""
OCCURRENCES_SQL = """SELECT s.id AS live_session_id,s.module_catalogue_id,s.module_title AS title,
 s.timezone,s.status AS series_status,o.id AS id,o.session_number,o.scheduled_start,o.scheduled_end,o.status
 FROM curriculum.live_sessions s JOIN curriculum.modules m ON m.module_catalogue_id=s.module_catalogue_id
 JOIN curriculum.live_session_occurrences o ON o.live_session_id=s.id
 WHERE m.programme_id=%s ORDER BY s.module_catalogue_id,o.scheduled_start,o.id LIMIT 20001"""


class SourceUnavailable(ValueError):
    def __init__(self, code, missing=()):
        self.code, self.missing = code, list(missing)
        super().__init__(code)


def connect():
    original = urlsplit(os.environ.get('LMS_READONLY_DATABASE_URL', ''))
    if (not catalogue._source_identity_is_exact()
        or (original.hostname or '').replace('-pooler.', '.') != 'ep-odd-grass-ab4t9q2o.eu-west-2.aws.neon.tech'):
        raise SourceUnavailable('schedule_source_identity_mismatch')
    connection, failure = reader._connect_safely()
    if failure:
        raise SourceUnavailable('schedule_connection_unavailable')
    return connection


def read(programme_id):
    if not catalogue._valid_identifier(programme_id):
        raise SourceUnavailable('schedule_programme_mapping_unavailable')
    connection = None
    try:
        connection = connect()
        connection.read_only = True
        connection.isolation_level = IsolationLevel.REPEATABLE_READ
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(catalogue._GUARD_SQL)
            guard = cursor.fetchone()
            if guard['read_only'] != 'on' or guard['reader_role'] != reader.READER_ROLE:
                raise SourceUnavailable('schedule_read_only_unconfirmed')
            cursor.execute(SCHEMA_SQL, (list(REQUIRED),))
            columns = {(r['table_name'], r['column_name']): r['readable'] for r in cursor.fetchall()}
            missing_columns = [f'curriculum.{table}.{col}' for table, cols in REQUIRED.items() for col in cols if (table,col) not in columns]
            if missing_columns:
                raise SourceUnavailable('schedule_columns_unavailable', missing_columns)
            denied = [f'curriculum.{table}' for table, cols in REQUIRED.items() if any(not columns[table,col] for col in cols)]
            if denied:
                raise SourceUnavailable('schedule_select_denied', denied)
            result = {}
            for key, query, limit in [('modules',MODULES_SQL,5000),('weeks',WEEKS_SQL,10000),('components',COMPONENTS_SQL,20000),('occurrences',OCCURRENCES_SQL,20000)]:
                cursor.execute(query, (programme_id,))
                rows = cursor.fetchall()
                if len(rows)>limit or len({r.get('id',r.get('module_catalogue_id')) for r in rows}) != len(rows):
                    raise SourceUnavailable('schedule_result_incomplete')
                result[key] = rows
            return result
    except SourceUnavailable:
        raise
    except Exception:
        raise SourceUnavailable('schedule_read_failed') from None
    finally:
        if connection is not None:
            for action in (connection.rollback, connection.close):
                try: action()
                except Exception: pass
