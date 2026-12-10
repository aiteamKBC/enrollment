"""Read-only actual UI verification. Only a temporary login session is issued."""
import json
import os
import subprocess
from pathlib import Path
import activate_delivery_session_dates as target
from django.db import transaction
from login.models import LoginAccount
from login.sessions import issue_session, revoke_session, COOKIE_NAME
from programme_suitability.catalog_models import CatalogProgramme, CatalogCohort
from programme_suitability.models import ModuleConfigurationDraft
from programme_suitability.modules_service import published_modules
from programme_suitability import cohort_pathways as scoped

connection = target.target_connection()
programme = CatalogProgramme.objects.get(external_id='PROG-PCP-L6', archived_at__isnull=True)
cohorts = list(CatalogCohort.objects.filter(programme=programme, archived_at__isnull=True, name__in=['Feb 2027', 'October 2026']).order_by('start_date'))
assert len(cohorts) == 2
before = (published_modules(validate_rules=False), list(ModuleConfigurationDraft.objects.order_by('pk').values()))
with transaction.atomic(using=connection.alias):
    with connection.cursor() as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
    protected = target.protected_fingerprints(connection)
expected = []
for cohort in cohorts:
    source = scoped.source(programme.pk, cohort.pk)
    expected.append({'id': str(cohort.pk), 'name': cohort.name, 'options': scoped.options(source)})
Path('private/cohort-pathways-live-scope.json').write_text(json.dumps(expected, indent=2), encoding='utf-8')
account = LoginAccount.objects.filter(is_active=True, role='admin').order_by('pk').first()
assert account
token, session, _ = issue_session(account, user_agent='cohort-pathways-read-only-browser-verification')
try:
    subprocess.run(['node', 'tools/verify_cohort_pathways_live.mjs'], check=True, timeout=240,
        env={**os.environ, 'PATHWAY_COOKIE': COOKIE_NAME, 'PATHWAY_TOKEN': token,
             'PATHWAY_PROGRAMME': str(programme.pk), 'PATHWAY_COHORTS': json.dumps(expected)})
    assert before == (published_modules(validate_rules=False), list(ModuleConfigurationDraft.objects.order_by('pk').values()))
    with transaction.atomic(using=connection.alias):
        with connection.cursor() as cursor:
            cursor.execute('SET TRANSACTION READ ONLY')
        assert protected == target.protected_fingerprints(connection)
    print('Published settings, private drafts and all protected Programme Structure rows unchanged.')
finally:
    revoke_session(session)
    connection.close()
