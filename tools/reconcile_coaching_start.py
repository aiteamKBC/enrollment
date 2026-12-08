"""Inspect, then explicitly reconcile ONLY a learner's own calendar preferences.

No LMS reads/writes or academic workflow calls. --apply is already authorised
by the user's coaching-period correction request; default mode is read-only.
"""
import argparse
import hashlib
import json
from pathlib import Path
import activate_delivery_session_dates as target
from django.db import connections, transaction
from learner_api.models import EnrolmentUser
from personal_calendar.models import LearningCalendar, LearningCalendarRevision
from personal_calendar import service

ROOT = Path(__file__).resolve().parents[1]


def user_digest(source):
    connection = connections[source._state.db]
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT md5(row_to_json(t)::text) FROM {connection.ops.quote_name(source._meta.db_table)} t WHERE {connection.ops.quote_name(source._meta.pk.column)}=%s', [source.pk])
        return cursor.fetchone()[0]


def review_windows(value):
    return [(row['id'], row['windowStart'], row['windowEnd'], row['dates']) for row in value['requirements'] if row['type'] == 'progress']


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--learner', type=int, required=True)
    parser.add_argument('--kind', default='apprenticeship')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    owner = target.target_connection()
    source = EnrolmentUser.all_learners.get(pk=args.learner)
    protected = target.protected_fingerprints(owner)
    learner_before = user_digest(source)
    env_hash = hashlib.sha256((ROOT / 'backend/.env').read_bytes()).hexdigest()
    with transaction.atomic(using='default'), transaction.atomic(using='enrolment'):
        for alias in ('default', 'enrolment'):
            with connections[alias].cursor() as cursor:
                cursor.execute('SET TRANSACTION READ ONLY')
        value = service.build(args.kind, args.learner)
        assert value['status'] == 'ready'
        calendar = LearningCalendar.objects.filter(learner_kind=args.kind, learner_id=args.learner).first()
        before_preferences = json.loads(json.dumps(calendar.preferences)) if calendar else {}
        history_before = list(calendar.history.values('id', 'number', 'preferences')) if calendar else []
    monthly = [row for row in value['requirements'] if row['type'] == 'coaching']
    actual_start = min(row['start'] for row in value['academic']['deliveries'])
    assert value['coachingPeriod']['start'] == actual_start
    assert all(actual_start <= day <= value['academic']['period']['end'] for row in monthly for day in row['dates'])
    result = {'target': 'Enrolment Corner', 'learnerId': args.learner, 'kind': args.kind,
        'officialPeriod': value['academic']['period'], 'coachingPeriod': value['coachingPeriod'],
        'coachingMonths': [row['month'] for row in monthly], 'coachingCount': len(monthly),
        'outOfScopePreferences': [key for key, pref in value['preferences'].items() if key.startswith('coaching:') and pref.get('status') == 'superseded'],
        'progressReviews': [{'id': row['id'], 'start': row['windowStart'], 'end': row['windowEnd']} for row in value['requirements'] if row['type'] == 'progress'],
        'applied': False}
    if args.apply and calendar and value['reconciliationRequired']:
        after = service.save(args.kind, args.learner, {'action': 'reconcile', 'revision': value['revision'], 'contextKey': value['contextKey']}, 'authorised-coaching-period-correction')
        assert review_windows(after) == review_windows(value)
        for key in value['changeSummary']['preserved']:
            assert (after['preferences'][key]['date'], after['preferences'][key]['time']) == (before_preferences[key]['date'], before_preferences[key]['time'])
        assert list(calendar.history.filter(id__in=[row['id'] for row in history_before]).values('id', 'number', 'preferences')) == history_before
        assert not any(event['id'] in result['outOfScopePreferences'] for event in after['events'])
        result.update(applied=True, preservedPreferences=len(value['changeSummary']['preserved']), historyPreserved=True,
                      revision=after['revision'], progressReviewsUnchanged=True)
    assert user_digest(source) == learner_before
    assert target.protected_fingerprints(owner) == protected
    assert env_hash == hashlib.sha256((ROOT / 'backend/.env').read_bytes()).hexdigest()
    result.update(academicRecordsUnchanged=True, originalEnvUnchanged=True, lmsQueried=False)
    mode = 'applied' if args.apply else 'inspection'
    (ROOT / f'private/coaching-start-{mode}.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result))
    owner.close()


if __name__ == '__main__':
    main()
