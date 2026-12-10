"""Read-only academic verification; temporary UI login is revoked afterwards."""
import os
import subprocess
import activate_delivery_session_dates as target
from login.models import LoginAccount
from login.sessions import issue_session, revoke_session, COOKIE_NAME
from programme_suitability.models import ModuleConfigurationDraft
from programme_suitability.modules_service import published_modules
from programme_suitability.catalog_models import CatalogProgramme

owner = target.target_connection()
account = LoginAccount.objects.filter(is_active=True, role='admin').first()
assert account
pcp = CatalogProgramme.objects.get(source_system='lms', external_id='PROG-PCP-L6', archived_at__isnull=True)
other = CatalogProgramme.objects.filter(source_system='lms', external_id='PROG-ME-L4', archived_at__isnull=True).first()
before = (published_modules(), list(ModuleConfigurationDraft.objects.values()))
token, session, _ = issue_session(account, user_agent='pcp-pathways-read-only-verification')
try:
    subprocess.run(['node', 'tools/verify_pathways_live.mjs'], check=True, timeout=240,
        env={**os.environ, 'PATHWAY_COOKIE': COOKIE_NAME, 'PATHWAY_TOKEN': token,
             'PATHWAY_PROGRAMME': str(pcp.pk), 'PATHWAY_OTHER_PROGRAMME': str(other.pk)})
    assert before == (published_modules(), list(ModuleConfigurationDraft.objects.values())), 'Academic configuration changed during read-only verification.'
    print('Actual admin Pathways tab verified; publication and drafts unchanged; temporary session revoked.')
finally:
    revoke_session(session)
    owner.close()
