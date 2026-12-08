"""Verify automatic whole-pathway loading in the real builder without saving."""
import json
import os
import subprocess
import activate_delivery_session_dates as target
from login.models import LoginAccount
from login.sessions import issue_session, revoke_session, COOKIE_NAME
from programme_suitability.models import ModuleConfigurationDraft
from programme_suitability.modules_service import published_modules
from programme_suitability.pathway_catalogue import pcp, whole_pathway_configuration
from programme_suitability.modules_rules import available_modules

connection = target.target_connection()
draft = next(d for d in ModuleConfigurationDraft.objects.all()
             if d.pk.startswith('platform:') and pcp(d.configuration).get('pathways'))
account = LoginAccount.objects.get(pk=int(draft.pk.split(':')[1]), is_active=True, role='admin')
expected = [{'id': path['id'], 'title': path['title'], 'modules': [m['title'] for m in available_modules(path['modules'])]}
            for path in pcp(whole_pathway_configuration(draft.configuration))['pathways'] if path['active']]
before = (published_modules(validate_rules=False), list(ModuleConfigurationDraft.objects.order_by('pk').values()))
token, session, _ = issue_session(account, user_agent='pcp-whole-pathway-read-only-verification')
try:
    subprocess.run(['node', 'tools/verify_pcp_whole_pathways_live.mjs'], check=True, timeout=240,
        env={**os.environ, 'PATHWAY_COOKIE': COOKIE_NAME, 'PATHWAY_TOKEN': token,
             'PATHWAY_SOURCE_EXPECTED': json.dumps(expected)})
    assert before == (published_modules(validate_rules=False), list(ModuleConfigurationDraft.objects.order_by('pk').values()))
    print('All published settings and private drafts remain unchanged.')
finally:
    revoke_session(session)
    connection.close()
