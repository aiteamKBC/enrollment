"""Read-only verification of the real protected learner. No programme mutation."""
import os
import subprocess
import activate_delivery_session_dates as target
from login.models import LoginAccount
from login.sessions import issue_session, revoke_session, COOKIE_NAME
from programme_suitability.models import Assessment, SuitabilityRplReport
from learner_api.models import EnrolmentUser

owner = target.target_connection()
learner_id = 1601
account = LoginAccount.objects.filter(is_active=True, subject_type='learner', subject_id=learner_id).first()
assert account and SuitabilityRplReport.objects.filter(learner_id=learner_id, status='finalised').exists()
def state():
    return {'assessment': list(Assessment.objects.filter(learner_id=learner_id).values()),
            'reports': list(SuitabilityRplReport.objects.filter(learner_id=learner_id).values()),
            'learner': list(EnrolmentUser.all_learners.filter(pk=learner_id).values('programme', 'cohort', 'group', 'learning_plan', 'onboarding_status'))}
before = state()
token, session, _ = issue_session(account, user_agent='programme-change-read-only-verification')
try:
    subprocess.run(['node', 'tools/verify_programme_change_protected.mjs'], env={**os.environ, 'CHANGE_COOKIE': COOKIE_NAME, 'CHANGE_TOKEN': token}, check=True, timeout=180)
    assert state() == before, 'Protected learner state changed.'
    print('Actual finalised-report learner: administrator review enforced; assessment, reports, placement and plan unchanged.')
finally:
    revoke_session(session)
    owner.close()
