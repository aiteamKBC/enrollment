"""Exercise the affected learner's normal Back action with a temporary session."""
import os
import subprocess
import activate_delivery_session_dates as target
from login.models import LoginAccount
from login.sessions import issue_session, revoke_session, COOKIE_NAME

owner = target.target_connection()
account = LoginAccount.objects.filter(is_active=True, subject_type='learner', subject_id=1601).first()
assert account is not None
token, session, _ = issue_session(account, user_agent='learner-navigation-diagnostic')
try:
    subprocess.run(['node', 'tools/diagnose_learner_navigation.mjs'], check=True,
        env={**os.environ, 'NAV_COOKIE': COOKIE_NAME, 'NAV_TOKEN': token}, timeout=600)
finally:
    revoke_session(session)
    owner.close()
