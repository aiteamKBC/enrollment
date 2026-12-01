"""Administrator decisions that bypass only the contract assessment gate."""
from django.db import connections, transaction

from .domain import ContractConflict
from .models import AssessmentAccessOverride

DB = 'enrolment'
TABLE = 'enrolment."Contract_assessment_access_overrides"'


def schema_ready():
    with connections[DB].cursor() as cursor:
        cursor.execute('SELECT to_regclass(%s)', [TABLE])
        return cursor.fetchone()[0] is not None


def latest(learner_id):
    if not schema_ready():
        return None
    return (AssessmentAccessOverride.objects.using(DB)
            .filter(learner_id=learner_id).order_by('-revision').first())


def enabled_for(learner_id):
    row = latest(learner_id)
    return bool(row and row.new_state)


def serialize(row):
    return {'revision': row.revision, 'previousState': row.previous_state,
            'enabled': row.new_state, 'reason': row.reason,
            'actorEmail': row.actor_email, 'at': row.occurred_at.isoformat()}


def state(learner_id, *, history=False):
    if not schema_ready():
        raise ContractConflict('Assessment access override schema is unavailable.')
    rows = AssessmentAccessOverride.objects.using(DB).filter(learner_id=learner_id).order_by('-revision')
    current = rows.first()
    return {'enabled': bool(current and current.new_state),
            'revision': current.revision if current else 0,
            'grantedBy': current.actor_email if current and current.new_state else None,
            'grantedAt': current.occurred_at.isoformat() if current and current.new_state else None,
            'reason': current.reason if current and current.new_state else None,
            'history': [serialize(row) for row in rows] if history else []}


def change(learner_id, *, enabled, reason, expected_revision, actor):
    from .prerequisite import requirement_for

    if type(enabled) is not bool or type(expected_revision) is not int or expected_revision < 0:
        raise ValueError('A valid state and expected revision are required.')
    if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 1000:
        raise ValueError('Record a reason of up to 1000 characters.')
    if not schema_ready():
        raise ContractConflict('Assessment access override schema is unavailable.')
    with transaction.atomic(using=DB):
        with connections[DB].cursor() as cursor:
            cursor.execute('SELECT pg_advisory_xact_lock(%s)', [int(learner_id)])
        requirement = requirement_for(learner_id)
        if requirement is None or not requirement.required:
            raise ContractConflict('The Contract of Services prerequisite does not apply to this learner.')
        previous = (AssessmentAccessOverride.objects.using(DB)
                    .filter(learner_id=learner_id).order_by('-revision').first())
        revision = previous.revision if previous else 0
        prior_state = bool(previous and previous.new_state)
        if expected_revision != revision:
            raise ContractConflict('This exception changed in another admin session. Reload its latest history.')
        if enabled == prior_state:
            raise ContractConflict('The requested exception state is already current.')
        AssessmentAccessOverride.objects.using(DB).create(
            learner_id=learner_id, revision=revision + 1,
            previous_state=prior_state, new_state=enabled, reason=reason.strip(),
            actor_account_id=actor.pk, actor_email=actor.email)
    return state(learner_id, history=True)
