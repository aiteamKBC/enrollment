"""Run cohort-coverage ORM regressions on the existing private local PG cluster."""
import json
import os
from pathlib import Path
import socket
import sys
import unittest
from urllib.parse import urlparse, unquote
from uuid import uuid4

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
os.environ.update(CURRICULUM_WARM='0', ENGLAND_HOLIDAY_AUTO_SYNC='0')
config = json.loads((ROOT / 'private/enrollment_rehearsal.json').read_text(encoding='utf-8'))
url = urlparse(config['url'])
if url.hostname != '127.0.0.1' or url.port != 55439:
    raise SystemExit('Only the existing private loopback PostgreSQL cluster is permitted.')
database = 'radar_coverage_' + uuid4().hex
with psycopg.connect(config['url'], autocommit=True) as control:
    directory = control.execute('SHOW data_directory').fetchone()[0]
    if Path(directory).resolve() != (ROOT / 'private/postgres-data').resolve():
        raise SystemExit('Unexpected PostgreSQL cluster; no writes performed.')
    control.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(database)))

def blocked(*args, **kwargs):
    raise AssertionError('External network access is forbidden in isolated radar tests.')

socket.create_connection = socket.socket.connect = socket.socket.connect_ex = blocked
try:
    from django.conf import settings
    from enrollment_service import settings_test
    options = {k: getattr(settings_test, k) for k in dir(settings_test) if k.isupper()}
    db = dict(ENGINE='django.db.backends.postgresql', NAME=database, HOST='127.0.0.1', PORT=55439,
              USER=unquote(url.username), PASSWORD=unquote(url.password),
              OPTIONS={'options': '-c statement_timeout=30000 -c lock_timeout=5000'})
    options.update(DATABASES={a: dict(db) for a in ('default', 'enrolment')},
                   DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter'], ENROLMENT_PROGRAMME_SOURCE='catalogue')
    settings.configure(**options)
    import django
    django.setup()
    from django.db import connections
    # One physical connection makes rollback fixtures visible through both real
    # router aliases. Neither alias can connect to the shared Enrolment or LMS DB.
    connections['default'] = connections['enrolment']
    connection = connections['enrolment']
    from learner_api.models import EnrolmentUser, LearnerProfile, StaffUser
    from programme_suitability.catalog_models import (CatalogProgramme, CatalogCohort, CatalogGroup,
        CatalogKsb, CatalogModule, CatalogModuleRevision, CatalogDelivery, CatalogSourceLink)
    from programme_suitability.models import Assessment, SkillsRadarScreeningSetting, CohortGroupPool, CohortGroupAllocation
    from enrolment_api.models import ExtendedIlr, WizardSkillsRadar, WizardKsbAssessment
    with connection.cursor() as cursor:
        cursor.execute('CREATE SCHEMA enrolment')
        cursor.execute('CREATE SCHEMA "Learner"')
    with connection.schema_editor() as editor:
        for model in (EnrolmentUser, StaffUser, LearnerProfile, ExtendedIlr, Assessment, CatalogProgramme,
                      CatalogCohort, CatalogGroup, CatalogKsb, CatalogModule, CatalogModuleRevision,
                      CatalogDelivery, CatalogSourceLink, WizardSkillsRadar, WizardKsbAssessment, SkillsRadarScreeningSetting, CohortGroupPool, CohortGroupAllocation):
            # Unrelated account/Organisation FKs are outside this scoped fixture;
            # real programme/module/revision FKs remain enforced by PostgreSQL.
            unrelated = [f for f in model._meta.fields if getattr(f, 'db_constraint', False)] if model in (EnrolmentUser, StaffUser, LearnerProfile) else []
            for field in unrelated:
                field.db_constraint = False
            try:
                editor.create_model(model)
            finally:
                for field in unrelated:
                    field.db_constraint = True
    if '--browser' in sys.argv:
        from your_modules_browser_fixture import serve
        serve()
        result = unittest.TestResult()
    else:
        from programme_suitability.test_your_modules_integration import YourModulesIntegrationTests
        result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(YourModulesIntegrationTests))
finally:
    if 'connections' in globals():
        connections.close_all()
    with psycopg.connect(config['url'], autocommit=True) as control:
        control.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(database)))
raise SystemExit(not result.wasSuccessful())
