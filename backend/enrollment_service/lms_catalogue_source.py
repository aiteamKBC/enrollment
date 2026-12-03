"""Bounded, explicit reads for Programme Catalogue LMS import and sync.

This module exposes no generic SQL surface. Every operation opens a short-lived
connection through the existing least-privilege LMS reader, confirms READ ONLY,
validates the exact source identity/schema, executes four parameterised data
queries, rolls back, and closes the connection.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import date, datetime, time as time_value
from hashlib import sha256
from urllib.parse import unquote, urlsplit

from psycopg import IsolationLevel
from psycopg.rows import dict_row

from .lms_readonly import LmsReadUnavailable, READER_ROLE, _connect_safely


SOURCE_SYSTEM = 'lms'
SOURCE_PROJECT_ID = 'green-term-97168878'
SOURCE_BRANCH_ID = 'br-raspy-sky-abvs8lq9'
SOURCE_DATABASE = 'neondb'
MAX_COHORT_ROWS = 2_000
MAX_GROUP_ROWS = 5_000
MAX_MODULE_ROWS = 5_000
MAX_WEEK_ROWS = 5_000
MAX_COMPONENT_ROWS = 50_000
MAX_KSB_ROWS = 500
MAX_STANDARD_ROWS = 100

_IDENTIFIER = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,199}$')
_REQUIRED_COLUMNS = {
    'programmes': {'programme_id', 'name', 'level', 'description', 'status', 'standard_ref', 'standard_version', 'required_otjh', 'updated_at'},
    'cohorts': {'cohort_id', 'cohort_name', 'programme_id', 'start_date', 'end_date', 'duration_months', 'epa_months', 'apprenticeship_end_date', 'status', 'updated_at'},
    'groups': {'group_id', 'group_name', 'cohort_id', 'programme_id', 'session_week_day', 'session_start_time', 'session_end_time', 'status', 'updated_at'},
    'modules': {'module_catalogue_id', 'programme_id', 'cohort_id', 'group_id', 'title', 'sessions_number', 'start_date', 'end_date', 'status', 'source_type', 'source_id', 'updated_at'},
    'weeks': {'id', 'module_catalogue_id', 'week_number', 'title', 'display_order', 'status', 'updated_at'},
    'components': {'id', 'week_id', 'module_catalogue_id', 'type', 'expected_otjh', 'status'},
    'ksb_component_mappings': {'component_id', 'standard_ksb_id', 'weight', 'weight_class', 'classification', 'status'},
    'ksb_standard_definitions': {'id', 'standard_ref', 'standard_version', 'ksb_code', 'ksb_type', 'ksb_description', 'updated_at'},
}

_GUARD_SQL = """
SELECT current_user AS reader_role,
       pg_catalog.current_setting('transaction_read_only') AS read_only,
       pg_catalog.set_config('statement_timeout', '8000', true),
       pg_catalog.set_config('lock_timeout', '1000', true)
"""
_SCHEMA_SQL = """
SELECT table_name, column_name
FROM information_schema.columns
WHERE table_schema = 'curriculum'
  AND (table_name || '.' || column_name) = ANY(%s)
ORDER BY table_name, ordinal_position
"""
_PROGRAMME_SQL = """
SELECT p.programme_id, p.name, p.level, p.description, p.status,
       p.standard_ref, p.standard_version, p.required_otjh, p.updated_at
FROM curriculum.programmes p
WHERE p.programme_id = %s
LIMIT 2
"""
_COHORTS_SQL = f"""
SELECT c.cohort_id, c.cohort_name, c.programme_id, c.start_date, c.end_date,
       c.duration_months, c.epa_months, c.apprenticeship_end_date,
       c.status, c.updated_at
FROM curriculum.cohorts c
WHERE c.programme_id = %s
ORDER BY c.start_date NULLS FIRST, c.cohort_id
LIMIT {MAX_COHORT_ROWS + 1}
"""

_GROUPS_SQL = f"""
SELECT g.group_id, g.group_name, g.cohort_id, g.programme_id,
       g.session_week_day, g.session_start_time, g.session_end_time,
       g.status, g.updated_at
FROM curriculum.groups g
WHERE g.programme_id = %s
ORDER BY g.cohort_id NULLS FIRST, g.group_id
LIMIT {MAX_GROUP_ROWS + 1}
"""

_MODULES_SQL = f"""
SELECT m.module_catalogue_id, m.programme_id, m.cohort_id, m.group_id,
       m.title, m.sessions_number, m.start_date, m.end_date, m.status,
       m.source_type, m.source_id, m.updated_at, to_jsonb(m)->>'description' AS description
FROM curriculum.modules m
WHERE m.programme_id = %s
ORDER BY m.cohort_id NULLS FIRST, m.group_id NULLS FIRST,
         m.start_date NULLS FIRST, m.module_catalogue_id
LIMIT {MAX_MODULE_ROWS + 1}
"""
_WEEKS_SQL = f"""
SELECT w.id, w.module_catalogue_id, w.week_number, w.title,
       w.display_order, w.status, w.updated_at
FROM curriculum.weeks w
JOIN curriculum.modules m ON m.module_catalogue_id = w.module_catalogue_id
WHERE w.status = 'active'
  AND m.programme_id = %s
ORDER BY w.module_catalogue_id, w.display_order, w.week_number, w.id
LIMIT {MAX_WEEK_ROWS + 1}
"""

_COMPONENTS_SQL = f"""
SELECT c.id, c.week_id, c.module_catalogue_id, c.type,
       c.expected_otjh::text AS expected_otjh, c.status
FROM curriculum.components c
JOIN curriculum.weeks w
  ON w.id = c.week_id AND w.module_catalogue_id = c.module_catalogue_id
JOIN curriculum.modules m ON m.module_catalogue_id = c.module_catalogue_id
WHERE m.programme_id = %s AND w.status = 'active'
ORDER BY c.module_catalogue_id, c.week_id, c.id
LIMIT {MAX_COMPONENT_ROWS + 1}
"""
_KSBS_SQL = f"""
WITH selected_modules AS (
  SELECT DISTINCT m.module_catalogue_id
  FROM curriculum.modules m
  WHERE m.programme_id = %s
), coverage AS (
  SELECT c.module_catalogue_id, km.standard_ksb_id,
         COUNT(*) AS mapping_count,
         COUNT(*) FILTER (WHERE km.weight IS NULL) AS missing_weight_count,
         SUM(km.weight)::text AS total_weight,
         COUNT(*) FILTER (WHERE km.weight_class = 'hard') AS hard_count,
         COUNT(*) FILTER (WHERE km.weight_class = 'soft') AS soft_count,
         COUNT(*) FILTER (WHERE km.weight_class = 'possible') AS possible_count,
         COALESCE(SUM(km.weight) FILTER (WHERE km.weight_class = 'hard'), 0)::text AS hard_weight,
         COALESCE(SUM(km.weight) FILTER (WHERE km.weight_class = 'soft'), 0)::text AS soft_weight,
         COALESCE(SUM(km.weight) FILTER (WHERE km.weight_class = 'possible'), 0)::text AS possible_weight,
         COUNT(*) FILTER (WHERE km.classification = 'main') AS main_count,
         COUNT(*) FILTER (WHERE km.classification = 'secondary') AS secondary_count,
         COUNT(*) FILTER (WHERE km.classification = 'possible') AS possible_classification_count,
         COALESCE(SUM(km.weight) FILTER (WHERE km.classification = 'main'), 0)::text AS main_weight,
         COALESCE(SUM(km.weight) FILTER (WHERE km.classification = 'secondary'), 0)::text AS secondary_weight,
         COALESCE(SUM(km.weight) FILTER (WHERE km.classification = 'possible'), 0)::text AS possible_classification_weight
  FROM curriculum.components c
  JOIN selected_modules sm ON sm.module_catalogue_id = c.module_catalogue_id
  JOIN curriculum.weeks w
    ON w.id = c.week_id AND w.module_catalogue_id = c.module_catalogue_id
   AND w.status = 'active'
  JOIN curriculum.ksb_component_mappings km
    ON km.component_id = c.id AND km.status = 'active'
  WHERE c.status = 'active'
  GROUP BY c.module_catalogue_id, km.standard_ksb_id
)
SELECT d.id, d.ksb_code, d.ksb_type, d.ksb_description,
       d.standard_ref, d.standard_version, d.updated_at,
       COALESCE(array_agg(DISTINCT cv.module_catalogue_id)
         FILTER (WHERE cv.module_catalogue_id IS NOT NULL),
         ARRAY[]::varchar[]) AS module_ids,
       COALESCE(jsonb_agg(jsonb_build_object(
         'module_id', cv.module_catalogue_id,
         'total_weight', cv.total_weight,
         'mapping_count', cv.mapping_count,
         'missing_weight_count', cv.missing_weight_count,
         'hard_count', cv.hard_count, 'soft_count', cv.soft_count,
         'possible_count', cv.possible_count,
         'hard_weight', cv.hard_weight, 'soft_weight', cv.soft_weight,
         'possible_weight', cv.possible_weight,
         'main_count', cv.main_count, 'secondary_count', cv.secondary_count,
         'possible_classification_count', cv.possible_classification_count,
         'main_weight', cv.main_weight, 'secondary_weight', cv.secondary_weight,
         'possible_classification_weight', cv.possible_classification_weight
       ) ORDER BY cv.module_catalogue_id)
         FILTER (WHERE cv.module_catalogue_id IS NOT NULL), '[]'::jsonb) AS module_weights
FROM curriculum.ksb_standard_definitions d
LEFT JOIN coverage cv ON cv.standard_ksb_id = d.id
WHERE d.standard_ref = %s AND d.standard_version = %s
GROUP BY d.id, d.ksb_code, d.ksb_type, d.ksb_description,
         d.standard_ref, d.standard_version, d.updated_at
ORDER BY d.ksb_code
LIMIT {MAX_KSB_ROWS + 1}
"""

_STANDARD_OPTIONS_SQL = f"""
SELECT d.standard_ref, d.standard_version,
       COUNT(DISTINCT d.id) AS mapped_ksb_count
FROM curriculum.modules m
JOIN curriculum.components c
  ON c.module_catalogue_id = m.module_catalogue_id AND c.status = 'active'
JOIN curriculum.ksb_component_mappings km
  ON km.component_id = c.id AND km.status = 'active'
JOIN curriculum.ksb_standard_definitions d ON d.id = km.standard_ksb_id
WHERE m.programme_id = %s
GROUP BY d.standard_ref, d.standard_version
ORDER BY d.standard_ref, d.standard_version
LIMIT {MAX_STANDARD_ROWS + 1}
"""


def _valid_identifier(value):
    return isinstance(value, str) and bool(_IDENTIFIER.fullmatch(value))


def _source_identity_is_exact():
    values = {
        'project': os.environ.get('LMS_READONLY_PROJECT_ID', '').strip(),
        'branch': os.environ.get('LMS_READONLY_BRANCH_ID', '').strip(),
        'database': os.environ.get('LMS_READONLY_DATABASE_NAME', '').strip(),
    }
    if values != {'project': SOURCE_PROJECT_ID, 'branch': SOURCE_BRANCH_ID, 'database': SOURCE_DATABASE}:
        return False
    try:
        parsed = urlsplit(os.environ.get('LMS_READONLY_DATABASE_URL', '').strip())
    except ValueError:
        return False
    return unquote(parsed.path.lstrip('/')) == SOURCE_DATABASE and unquote(parsed.username or '') == READER_ROLE


def _json_value(value):
    if isinstance(value, (date, datetime, time_value)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return value


def canonical_fingerprint(value):
    payload = json.dumps(_json_value(value), sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return sha256(payload.encode('utf-8')).hexdigest()


def catalogue_query_sql():
    """Expose immutable SQL templates for plan verification tests only."""
    return (
        _PROGRAMME_SQL, _COHORTS_SQL, _GROUPS_SQL, _MODULES_SQL,
        _WEEKS_SQL, _COMPONENTS_SQL, _STANDARD_OPTIONS_SQL, _KSBS_SQL,
    )


def read_module_descriptions(placements):
    """Compatibility read for catalogue revisions synced before descriptions.

    Only descriptions are enriched; weeks, hours and KSB coverage stay pinned
    locally. One bounded read, exact four-part placement, no catalogue writes.
    """
    if not placements:
        return {}
    if len(placements) > 500 or any(not all(_valid_identifier(p.get(k)) for k in
            ('module_id', 'programme_id', 'cohort_id', 'group_id')) for p in placements):
        raise ValueError('Provide bounded, verified module placements.')
    if not _source_identity_is_exact():
        raise LmsReadUnavailable('catalogue_source_identity_mismatch')
    connection, failure = _connect_safely()
    if failure:
        raise LmsReadUnavailable(failure)
    try:
        connection.read_only = True
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(_GUARD_SQL)
            guard = cursor.fetchone()
            if guard['reader_role'] != READER_ROLE or guard['read_only'] != 'on':
                raise LmsReadUnavailable('read_only_not_confirmed')
            cursor.execute("""SELECT m.module_catalogue_id, to_jsonb(m)->>'description' AS description
                FROM curriculum.modules m
                JOIN jsonb_to_recordset(%s::jsonb) AS p(module_id text, programme_id text, cohort_id text, group_id text)
                ON m.module_catalogue_id=p.module_id AND m.programme_id=p.programme_id
                AND m.cohort_id=p.cohort_id AND m.group_id=p.group_id
                WHERE lower(coalesce(m.status,'')) NOT IN ('archived','deleted') LIMIT 501""",
                (json.dumps(placements),))
            rows = cursor.fetchall()
            if len(rows) > len(placements) or len({r['module_catalogue_id'] for r in rows}) != len(rows):
                raise LmsReadUnavailable('catalogue_description_identity_ambiguous')
            return {r['module_catalogue_id']: r['description'] for r in rows}
    except LmsReadUnavailable:
        raise
    except Exception:
        raise LmsReadUnavailable('catalogue_description_unavailable') from None
    finally:
        try:
            connection.rollback()
        finally:
            connection.close()


def read_catalogue_snapshot(programme_id, cohort_start_date=None, standard_ref=None, standard_version=None):
    """Read one complete programme scope; legacy date arguments are ignored."""
    if not _valid_identifier(programme_id):
        raise ValueError('Provide a valid LMS Programme ID.')
    if (standard_ref is None) != (standard_version is None):
        raise ValueError('Choose both the LMS standard and version.')
    if standard_ref is not None and not all(_valid_identifier(item) for item in (standard_ref, standard_version)):
        raise ValueError('Provide valid LMS standard identifiers.')
    if not _source_identity_is_exact():
        raise LmsReadUnavailable('catalogue_source_identity_mismatch')

    connection, failure = _connect_safely()
    if failure:
        raise LmsReadUnavailable(failure)
    started = time.perf_counter()
    query_metrics = []
    result = None
    try:
        connection.read_only = True
        # All hierarchy queries must see one source state. A concurrent LMS
        # edit between SELECTs must never look like a removed child record.
        connection.isolation_level = IsolationLevel.REPEATABLE_READ
        with connection.cursor(row_factory=dict_row) as cursor:
            def execute(name, sql, params=()):
                before = time.perf_counter()
                cursor.execute(sql, params)
                rows = cursor.fetchall()
                query_metrics.append({
                    'name': name, 'rows': len(rows),
                    'execution_ms': round((time.perf_counter() - before) * 1000, 2),
                })
                return rows

            guard_rows = execute('read_only_guard', _GUARD_SQL)
            guard = guard_rows[0] if guard_rows else {}
            if guard.get('reader_role') != READER_ROLE or guard.get('read_only') != 'on':
                raise LmsReadUnavailable('read_only_not_confirmed')
            required_names = [f'{table}.{column}' for table, columns in _REQUIRED_COLUMNS.items() for column in columns]
            schema_rows = execute('schema_guard', _SCHEMA_SQL, (required_names,))
            actual = {}
            for row in schema_rows:
                actual.setdefault(row['table_name'], set()).add(row['column_name'])
            if any(not columns.issubset(actual.get(table, set())) for table, columns in _REQUIRED_COLUMNS.items()):
                raise LmsReadUnavailable('catalogue_schema_mismatch')

            programmes = execute('programme', _PROGRAMME_SQL, (programme_id,))
            if len(programmes) != 1:
                raise LmsReadUnavailable('catalogue_programme_not_found')
            programme = programmes[0]
            cohorts = execute('cohorts', _COHORTS_SQL, (programme_id,))
            groups = execute('groups', _GROUPS_SQL, (programme_id,))
            modules = execute('modules', _MODULES_SQL, (programme_id,))
            weeks = execute('weekly_topics', _WEEKS_SQL, (programme_id,))
            components = execute('curriculum_components', _COMPONENTS_SQL, (programme_id,))
            standard_options = execute('standard_options', _STANDARD_OPTIONS_SQL, (programme_id,))
            direct_standard = (programme['standard_ref'], programme['standard_version'])
            option_pairs = {(row['standard_ref'], row['standard_version']) for row in standard_options}
            if all(direct_standard):
                resolved_standard = direct_standard
            elif standard_ref is not None and (standard_ref, standard_version) in option_pairs:
                resolved_standard = (standard_ref, standard_version)
            elif len(option_pairs) == 1:
                resolved_standard = next(iter(option_pairs))
            else:
                resolved_standard = (None, None)
            ksbs = execute('module_ksb_coverage', _KSBS_SQL, (
                programme_id, *resolved_standard,
            )) if all(resolved_standard) else []
            for row in ksbs:
                if isinstance(row['module_weights'], str):
                    row['module_weights'] = json.loads(row['module_weights'])
                if not isinstance(row['module_weights'], list):
                    raise LmsReadUnavailable('catalogue_weight_payload_invalid')
            if (len(cohorts) > MAX_COHORT_ROWS or len(groups) > MAX_GROUP_ROWS
                    or len(modules) > MAX_MODULE_ROWS or len(weeks) > MAX_WEEK_ROWS
                    or len(components) > MAX_COMPONENT_ROWS or len(ksbs) > MAX_KSB_ROWS
                    or len(standard_options) > MAX_STANDARD_ROWS):
                raise LmsReadUnavailable('catalogue_result_incomplete')
            result = _json_value({
                'programme': programme, 'cohorts': cohorts, 'groups': groups,
                'modules': modules, 'weeks': weeks, 'components': components,
                'ksbs': ksbs, 'standard_options': standard_options,
                'resolved_standard': {
                    'standard_ref': resolved_standard[0], 'standard_version': resolved_standard[1],
                },
            })
    except LmsReadUnavailable:
        raise
    except Exception:
        failure = 'catalogue_read_failed'
    finally:
        try:
            connection.rollback()
        except Exception:
            failure = failure or 'catalogue_read_failed'
        try:
            connection.close()
        except Exception:
            failure = failure or 'catalogue_read_failed'
    if failure:
        raise LmsReadUnavailable(failure)

    payload_bytes = len(json.dumps(result, separators=(',', ':'), ensure_ascii=False).encode('utf-8'))
    metrics = {
        'query_count': len(query_metrics),
        'data_query_count': 8 if result['resolved_standard']['standard_ref'] else 7,
        'rows_returned': sum(item['rows'] for item in query_metrics),
        'payload_bytes': payload_bytes,
        'payload_kb': round(payload_bytes / 1024, 2),
        'execution_ms': round((time.perf_counter() - started) * 1000, 2),
        'queries': query_metrics,
    }
    warnings = []
    if metrics['query_count'] != metrics['data_query_count'] + 2:
        warnings.append('Unexpected LMS SQL query count.')
    if metrics['payload_bytes'] > 512 * 1024:
        warnings.append('The LMS preview payload is larger than 512 KB.')
    if metrics['execution_ms'] > 5000:
        warnings.append('The LMS preview read took longer than 5 seconds.')
    return {**result, 'fingerprint': canonical_fingerprint(result), 'metrics': metrics, 'performance_warnings': warnings}
