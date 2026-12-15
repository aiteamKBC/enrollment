"""Explicit, transactional retirement of the legacy personal-details projection.

Never called by application requests or startup. Check mode is read-only.
Apply/drop require a separate, reviewed database activation and recovery point.
"""
import json
from copy import deepcopy

from django.db import connections, transaction

from .models import ExtendedIlr
from .personal_details import ARCHIVE_KEY, UPLOADS_KEY, LEGACY_TABLE

SOURCE = 'enrolment."Wizard_Personal_Details"'
FIELD_MAP = {'First_name': 'firstName', 'Last_name': 'lastName', 'Email': 'email', 'Phone': 'phone',
             'Address': 'address', 'Date_of_birth': 'dob', 'Age': 'age', 'Sex': 'sex',
             'Signature': 'signature', 'Signature_date': 'signatureDate'}


def _decoded(value):
    return json.loads(value) if isinstance(value, str) else value


def inspect(using='enrolment'):
    with connections[using].cursor() as cursor:
        cursor.execute('SELECT to_regclass(%s)', [SOURCE])
        if cursor.fetchone()[0] is None:
            return {'table_exists': False, 'rows': 0, 'signatures': 0, 'orphans': 0}
        cursor.execute(f'''SELECT count(*),count(*) FILTER(WHERE nullif(p."Signature",'') IS NOT NULL),
            count(*) FILTER(WHERE u.id IS NULL) FROM {SOURCE} p
            LEFT JOIN enrolment."Created_users" u ON u.id=p."Learner_id"''')
        rows, signatures, orphans = cursor.fetchone()
        return {'table_exists': True, 'rows': rows, 'signatures': signatures, 'orphans': orphans}


def archive_and_retire(*, using='enrolment', drop=False):
    """Archive every exact source row, including orphans, without rewriting history.

    Existing draft values/clears win over older projections. All original source
    fields, IDs, timestamps and conflicting signatures are retained in the archive.
    """
    connection = connections[using]
    if connection.vendor != 'postgresql':
        raise ValueError('Retirement must be rehearsed/applied on PostgreSQL.')
    with transaction.atomic(using=using):
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL lock_timeout = '5s'")
            cursor.execute("SET LOCAL statement_timeout = '30s'")
            before = inspect(using)
            if not before['table_exists']:
                return {**before, 'archived': 0, 'dropped': False}
            cursor.execute(f'LOCK TABLE {SOURCE} IN ACCESS EXCLUSIVE MODE')
            # Lock the destination too: stopped old writers are an activation
            # prerequisite, but a concurrent new save must not race the archive.
            cursor.execute('LOCK TABLE enrolment."Extended_ILR" IN SHARE ROW EXCLUSIVE MODE')
            cursor.execute(f'SELECT to_jsonb(p)::text FROM {SOURCE} p ORDER BY p.id')
            originals = [json.loads(row[0]) for row in cursor.fetchall()]
            cursor.execute("SELECT to_regclass('enrolment.\"Wizard_Form_Layouts\"')")
            layouts = []
            if cursor.fetchone()[0]:
                cursor.execute('SELECT "Layout" FROM enrolment."Wizard_Form_Layouts"')
                layouts = [_decoded(row[0]) for row in cursor.fetchall()]
        bindings = {}
        for layout in layouts:
            for step in (layout or {}).get('steps') or []:
                for item in step.get('items') or []:
                    if item.get('table') == LEGACY_TABLE and item.get('column') and item.get('key'):
                        bindings.setdefault(item['column'], []).append(item)
        for original in originals:
            scope = {'learner_kind': original['Learner_kind'], 'learner_id': original['Learner_id']}
            row, _ = ExtendedIlr.objects.using(using).select_for_update().get_or_create(**scope)
            draft = deepcopy(row.wizard_draft or {})
            archives = draft.setdefault(ARCHIVE_KEY, {})
            key = str(original['id'])
            if key in archives and archives[key] != original:
                raise ValueError('An archived source changed. Review the old writer before retirement.')
            archives[key] = original
            personal = draft.setdefault('personalDetails', {})
            for source, target in FIELD_MAP.items():
                personal.setdefault(target, original.get(source))
            for column, value in original.items():
                if not column.startswith('Custom_'):
                    continue
                if value is not None and column not in bindings:
                    raise ValueError('An unbound legacy custom field requires review; nothing was retired.')
                for binding in bindings.get(column, []):
                    if binding.get('type') == 'upload':
                        draft.setdefault(UPLOADS_KEY, {}).setdefault(column, value or [])
                    else:
                        draft.setdefault('custom', {}).setdefault(binding['key'], value)
            # Preserve pre-existing timestamps: this is archival metadata, not a
            # newly answered questionnaire or a newly supplied signature.
            ExtendedIlr.objects.using(using).filter(pk=row.pk).update(wizard_draft=draft)
        with connection.cursor() as cursor:
            cursor.execute(f'''SELECT count(*) FROM {SOURCE} p
                JOIN enrolment."Extended_ILR" e ON (e."Learner_kind",e."Learner_id")=(p."Learner_kind",p."Learner_id")
                WHERE e."Wizard_draft"->%s->(p.id::text) = to_jsonb(p)''', [ARCHIVE_KEY])
            verified = cursor.fetchone()[0]
            if verified != before['rows']:
                raise ValueError('Exact source-row preservation failed. The transaction was rolled back.')
            if drop:
                cursor.execute(f'DROP TABLE {SOURCE}')  # No CASCADE: unexpected dependencies abort safely.
        return {**before, 'archived': verified, 'dropped': drop}
