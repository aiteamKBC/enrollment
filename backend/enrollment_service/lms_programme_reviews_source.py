"""Complete template definitions only. No learner records or LMS write surface."""
import os
from decimal import Decimal
from urllib.parse import parse_qsl, unquote, urlsplit

import certifi
import psycopg
from psycopg import IsolationLevel, sql
from psycopg.rows import dict_row
from psycopg.types.json import JsonLoader, JsonbLoader

from . import lms_readonly
from .lms_catalogue_source import SOURCE_PROJECT_ID, SOURCE_BRANCH_ID, SOURCE_DATABASE, _json_value

SOURCE_BRANCH_NAME = 'lms-ideal-architecture'
# Verified against Neon's endpoint inventory, 2026-12-03. Fail closed if moved.
SOURCE_HOST = 'ep-odd-grass-ab4t9q2o.eu-west-2.aws.neon.tech'
TABLE_COLUMNS = {
    'review_templates': '''id programme_id name enabled recurrence_interval recurrence_unit
        applicable_statuses signature_advisor signature_employer signature_participant signature_referrer
        visible_advisor visible_employer visible_participant visible_referrer record_time_spent
        allow_editing_prior_days notify_employer notify_participant incomplete_marker field_count
        deleted_at created_at updated_at schedule_anchor_date expected_otjh counts_towards_otjh
        occurrence_count coach_surface review_type_id applicability'''.split(),
    'review_types': 'id name code is_system is_active created_at updated_at'.split(),
    'review_sections': 'id review_id title estimated_minutes display_order enabled deleted_at created_at updated_at'.split(),
    'review_fields': '''id review_id title field_type required display_order configuration created_at
        updated_at section_id parent_field_id condition_value'''.split(),
}
METADATA_SQL = """SELECT c.relname AS table_name, a.attname AS column_name,
    has_column_privilege(c.oid,a.attnum,'SELECT') AS readable,
    has_schema_privilege(n.oid,'USAGE') AS schema_usage
    FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
    JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
    WHERE n.nspname='curriculum' AND c.relname=ANY(%s)
    AND a.attnum>0 AND NOT a.attisdropped"""


class ReviewsSourceError(RuntimeError):
    def __init__(self, code, message, **details):
        self.code, self.details = code, details
        super().__init__(message)


def _fail(code, message, **details):
    raise ReviewsSourceError(code, message, **details)


def _structured_value(value):
    # JSON storage retains precise decimal source configuration without float rounding.
    if isinstance(value, Decimal):
        return format(value, 'f')
    if isinstance(value, dict):
        return {key: _structured_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_structured_value(item) for item in value]
    return _json_value(value)


def _connect():
    # Optional credentials are isolated from all existing LMS readers. Never use
    # DATABASE_URL, a default branch, or change the existing reader's role.
    value = os.environ.get('LMS_REVIEWS_READONLY_DATABASE_URL') or os.environ.get('LMS_READONLY_DATABASE_URL', '')
    try:
        parsed = urlsplit(value)
        query = parse_qsl(parsed.query, strict_parsing=True)
        if (parsed.scheme not in {'postgres', 'postgresql'} or parsed.fragment or os.environ.get('PGSERVICE')
                or parsed.hostname not in {SOURCE_HOST, SOURCE_HOST.replace('.eu-', '-pooler.eu-', 1)}
                or unquote(parsed.path.lstrip('/')) != SOURCE_DATABASE
                or not parsed.username or not parsed.password or parsed.port not in (None, 5432)
                or any(k not in {'sslmode', 'sslrootcert', 'channel_binding', 'connect_timeout'} for k, _ in query)):
            _fail('reviews_source_mismatch', 'Reviews requires the verified lms-ideal-architecture connection. Production fallback is prohibited.')
        if not os.environ.get('LMS_REVIEWS_READONLY_DATABASE_URL'):
            if (os.environ.get('LMS_READONLY_PROJECT_ID') != SOURCE_PROJECT_ID
                    or os.environ.get('LMS_READONLY_BRANCH_ID') != SOURCE_BRANCH_ID
                    or os.environ.get('LMS_READONLY_DATABASE_NAME') != SOURCE_DATABASE):
                _fail('reviews_source_mismatch', 'The configured LMS source identity does not match the Reviews source.')
            conn, failure = lms_readonly._connect_safely()
            if failure:
                _fail('reviews_connection_unavailable', 'The LMS Reviews connection is unavailable.', reason=failure)
        else:
            conn = psycopg.connect(
                host=parsed.hostname, port=5432, dbname=SOURCE_DATABASE,
                user=unquote(parsed.username), password=unquote(parsed.password),
                sslmode='verify-full', sslrootcert=certifi.where(), channel_binding='require',
                connect_timeout=5, options='', autocommit=False, prepare_threshold=None,
                application_name='enrolment-programme-reviews-reader',
            )
        # Django's global compatibility loader returns JSON as text. This raw
        # Psycopg reader needs structured values; override only its connection.
        conn.adapters.register_loader('json', JsonLoader)
        conn.adapters.register_loader('jsonb', JsonbLoader)
        return conn
    except ReviewsSourceError:
        raise
    except Exception:
        _fail('reviews_connection_unavailable', 'The LMS Reviews connection is unavailable. Check the backend connection configuration.')


def read_review_snapshot(programme_id):
    if not isinstance(programme_id, str) or not programme_id or len(programme_id) > 200:
        _fail('reviews_mapping_unavailable', 'A verified LMS programme ID is required.')
    conn = _connect()
    try:
        conn.read_only = True
        conn.isolation_level = IsolationLevel.REPEATABLE_READ
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(lms_readonly._GUARD)
            if cur.fetchone()['read_only'] != 'on':
                _fail('reviews_read_only_unconfirmed', 'The LMS read-only transaction could not be confirmed.')
            cur.execute(METADATA_SQL, (list(TABLE_COLUMNS),))
            metadata = {(r['table_name'], r['column_name']): r for r in cur.fetchall()}
            for table, columns in TABLE_COLUMNS.items():
                if not any(t == table for t, _ in metadata):
                    _fail('reviews_table_unavailable', f'LMS source table curriculum.{table} is unavailable.', table=table)
                missing = [c for c in columns if (table, c) not in metadata]
                if missing:
                    _fail('reviews_columns_unavailable', f'LMS source columns are unavailable in {table}.', table=table, columns=missing)
                denied = [c for c in columns if not all(metadata[table, c][k] for k in ('readable', 'schema_usage'))]
                if denied:
                    _fail('reviews_select_denied', f'The configured LMS connection cannot read curriculum.{table}. No permissions were changed.', table=table, columns=denied)

            def select(table, where, params, order, limit):
                query = sql.SQL('SELECT {} FROM curriculum.{} WHERE {} ORDER BY {} LIMIT %s').format(
                    sql.SQL(',').join(map(sql.Identifier, TABLE_COLUMNS[table])), sql.Identifier(table),
                    sql.SQL(where), sql.SQL(order))
                cur.execute(query, (*params, limit + 1))
                rows = cur.fetchall()
                if len(rows) > limit:
                    _fail('reviews_result_incomplete', 'The Reviews result exceeds the safe retrieval limit.', table=table)
                return rows

            cur.execute('SELECT programme_id FROM curriculum.programmes WHERE programme_id=%s LIMIT 2', (programme_id,))
            if cur.fetchall() != [{'programme_id': programme_id}]:
                _fail('reviews_mapping_unavailable', 'The linked programme could not be verified in the LMS source.')
            templates = select('review_templates', 'programme_id=%s AND deleted_at IS NULL', (programme_id,), 'created_at,id', 500)
            ids = [r['id'] for r in templates]
            types = select('review_types', 'id=ANY(%s)', (list({r['review_type_id'] for r in templates if r['review_type_id']}),), 'id', 500)
            sections = select('review_sections', 'review_id=ANY(%s) AND deleted_at IS NULL', (ids,), 'review_id,display_order,id', 5000)
            fields = select('review_fields', 'review_id=ANY(%s) AND section_id=ANY(%s)', (ids, [s['id'] for s in sections]), 'review_id,section_id,display_order,id', 50000)
            snapshot = _structured_value({'programme_id': programme_id, 'templates': templates,
                                    'types': types, 'sections': sections, 'fields': fields})
            validate_snapshot(snapshot, programme_id)
            return snapshot
    except ReviewsSourceError:
        raise
    except Exception:
        _fail('reviews_read_failed', 'LMS Reviews retrieval failed. The previous successful import has been retained.')
    finally:
        cleanup_failed = False
        try:
            conn.rollback()
        except Exception:
            cleanup_failed = True
        try:
            conn.close()
        except Exception:
            cleanup_failed = True
        if cleanup_failed:
            _fail('reviews_connection_cleanup_failed', 'The LMS Reviews read connection could not be closed cleanly. No import was saved.')


def validate_snapshot(snapshot, programme_id):
    """Reject cross-programme, orphaned, duplicate or incomplete relationships."""
    def index(key):
        rows = snapshot[key]
        indexed = {r['id']: r for r in rows}
        if len(indexed) != len(rows):
            _fail('reviews_identity_conflict', 'Duplicate LMS review definition identifiers were returned.')
        return indexed

    templates, types, sections, fields = (index(k) for k in ('templates', 'types', 'sections', 'fields'))
    if snapshot['programme_id'] != programme_id or any(r['programme_id'] != programme_id for r in templates.values()):
        _fail('reviews_identity_conflict', 'The LMS returned reviews for a different programme.')
    if any(r.get('review_type_id') and r['review_type_id'] not in types for r in templates.values()):
        _fail('reviews_type_unavailable', 'A referenced LMS review type could not be retrieved.')
    if any(r['review_id'] not in templates for r in sections.values()):
        _fail('reviews_relationship_invalid', 'A review section has an invalid template relationship.')
    for row in fields.values():
        section, parent = sections.get(row['section_id']), fields.get(row.get('parent_field_id'))
        if (row['review_id'] not in templates or not section or section['review_id'] != row['review_id']
                or row.get('parent_field_id') and (not parent or parent['review_id'] != row['review_id'])):
            _fail('reviews_relationship_invalid', 'A review field has an invalid section or parent relationship.')
