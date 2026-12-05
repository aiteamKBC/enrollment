"""Wizard revision and receipt queries on the enrolment transaction."""
import hashlib
import json
import re
import uuid

from django.conf import settings
from django.db import connections

RECEIPT_RETENTION_DAYS = 7


def mode():
    return getattr(settings, 'ENROLMENT_ANSWER_REVISION_MODE', 'off')


def current(kind, learner_id):
    with connections['enrolment'].cursor() as cursor:
        cursor.execute('SELECT revision FROM enrolment."Wizard_Answer_Revisions" WHERE learner_kind=%s AND learner_id=%s',
                       [kind, learner_id])
        row = cursor.fetchone()
    return str(row[0]) if row else '0'


def mutation(request, body):
    expected, mutation_id = body.get('expectedAnswersRevision'), body.get('mutationId')
    if expected is None and mutation_id is None:
        return None
    if not isinstance(expected, str) or not re.fullmatch(r'0|[1-9][0-9]{0,18}', expected):
        raise ValueError('Provide a valid answer revision.')
    if not isinstance(mutation_id, str):
        raise ValueError('Provide a valid mutation ID.')
    key = str(uuid.UUID(mutation_id))
    account = getattr(request, 'login_account', None)
    actor = f'account:{account.pk}' if account is not None else f'django:{request.user.pk}'
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return expected, actor, key, digest


def receipt(kind, learner_id, operation):
    _, actor, key, _ = operation
    with connections['enrolment'].cursor() as cursor:
        cursor.execute('''SELECT payload_hash, revision,
            accepted_at >= statement_timestamp() - make_interval(days => %s)
            FROM enrolment."Wizard_Answer_Mutations"
            WHERE learner_kind=%s AND learner_id=%s AND actor=%s AND mutation_id=%s''',
                       [RECEIPT_RETENTION_DAYS, kind, learner_id, actor, key])
        return cursor.fetchone()


def advance(kind, learner_id, operation=None):
    """Called after the projections, while the writer still holds the learner lock."""
    with connections['enrolment'].cursor() as cursor:
        cursor.execute('''INSERT INTO enrolment."Wizard_Answer_Revisions" (learner_kind, learner_id, revision)
            VALUES (%s, %s, 1) ON CONFLICT (learner_kind, learner_id)
            DO UPDATE SET revision = "Wizard_Answer_Revisions".revision + 1 RETURNING revision''',
                       [kind, learner_id])
        revision = cursor.fetchone()[0]
        if operation is not None:
            _, actor, key, digest = operation
            cursor.execute('''INSERT INTO enrolment."Wizard_Answer_Mutations"
                (learner_kind, learner_id, actor, mutation_id, payload_hash, revision)
                VALUES (%s, %s, %s, %s, %s, %s)''', [kind, learner_id, actor, key, digest, revision])
    return str(revision)
