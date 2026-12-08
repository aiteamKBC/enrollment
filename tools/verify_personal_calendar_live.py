"""Read actual running app calendars; never change shared learner evidence."""
import json
import os
from pathlib import Path
import subprocess
import activate_delivery_session_dates as target
from django.db.migrations.executor import MigrationExecutor
from login.models import LoginAccount
from login.sessions import issue_session, revoke_session, COOKIE_NAME
from login.identity import accesses_for_staff
from learner_api.models import StaffUser, EnrolmentUser
from programme_suitability.models import Assessment
from personal_calendar.service import build

ROOT = Path(__file__).resolve().parents[1]


def main():
    owner = target.target_connection()
    assert not MigrationExecutor(owner).migration_plan([('personal_calendar', '0001_initial')])
    before = target.protected_fingerprints(owner)
    selected = next(account for account in LoginAccount.objects.filter(is_active=True, subject_type='staff', role='admin')
                    if (staff := StaffUser.objects.filter(pk=account.subject_id).first()) and accesses_for_staff(staff) & {'enrolment', 'super-admin'})
    candidates = json.loads((ROOT / 'private/personal-calendar-actual-learners.json').read_text())
    case = next(case for case in candidates if case['teaching'])
    source = EnrolmentUser.all_learners.get(pk=case['learnerId'])
    original = {'cohort': source.cohort, 'group': source.group, 'learning_plan': source.learning_plan}
    value = build(case['kind'], case['learnerId'])
    data = {**case, 'expected': [{'id': event['id'], 'date': event.get('date'), 'start': event['start'], 'end': event['end'],
                               'deliveryId': event['deliveryId']} for event in value['events'] if event['type'] == 'teaching']}
    (ROOT / 'private/personal-calendar-running-case.json').write_text(json.dumps(data, indent=2))
    session = None
    try:
        token, session, _ = issue_session(selected, user_agent='calendar-activation-verification')
        environment = {**os.environ, 'CALENDAR_VERIFY_COOKIE_NAME': COOKIE_NAME, 'CALENDAR_VERIFY_COOKIE_TOKEN': token}
        subprocess.run(['node', 'tools/verify_personal_calendar_running_app.mjs'], cwd=ROOT, env=environment, check=True, timeout=500)
        source.refresh_from_db()
        assert original == {'cohort': source.cohort, 'group': source.group, 'learning_plan': source.learning_plan}
        assert target.protected_fingerprints(owner) == before
        print(json.dumps({'realApplicationVerified': True, 'learnerAcademicRecordsUnchanged': True,
                          'protectedCatalogueUnchanged': True, 'teaching': len(data['expected'])}))
    finally:
        if session is not None:
            revoke_session(session)
        owner.close()


if __name__ == '__main__':
    main()
