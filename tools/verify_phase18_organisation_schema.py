"""Verify the latest Organisation mapping against saved schema on loopback only.

No dotenv, production connection, migration, Graph transport or real data restore.
Only the saved Organisations CREATE TABLE statement and synthetic test rows run.
"""
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import hashlib
import json
import os
import re
import socket
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
os.environ['DJANGO_SETTINGS_MODULE']='personal_calendar.postgres_test_settings'
os.environ['CURRICULUM_WARM']='0'
os.environ['ENGLAND_HOLIDAY_AUTO_SYNC']='0'

# Fail before any accidental external connection, even from an imported module.
original_connect=socket.socket.connect
def local_only(sock,address):
    if not isinstance(address,tuple) or address[0] not in ('127.0.0.1','::1') or address[1]!=55439:
        raise AssertionError('Only dedicated loopback PostgreSQL is permitted.')
    return original_connect(sock,address)
socket.socket.connect=local_only

import django
django.setup()
from django.conf import settings
from django.db import connections
from django.test.utils import CaptureQueriesContext
import psycopg
from psycopg import sql

from learner_api.models import Organisation,OrganisationContact
from learner_api.apprenticeship_agreement import _employer_address
from enrolment_api.ilr_employer_details import organisation_for_learner,employer_details_for
from enrolment_api.document_templates.learner_sources import employer_postcode

snapshot=ROOT/'private/phase15-storage-activation-20261211/pre-data-original.sql'
source=snapshot.read_text(encoding='utf-8')
match=re.search(r'CREATE TABLE enrolment\."Organisations" \(.*?\n\);',source,re.S)
if not match:raise RuntimeError('Saved schema evidence has no Organisations CREATE TABLE statement.')
ddl=match.group(0)
assert '"Logo_url"' not in ddl and '"Logo" bytea' in ddl
assert not any(f.column=='Logo_url' for f in Organisation._meta.fields)
name='phase18_organisation_'+uuid4().hex
config=connections['default'].settings_dict
if config['HOST']!='127.0.0.1' or str(config['PORT'])!='55439':raise RuntimeError('Unsafe database target.')
admin_args=dict(host='127.0.0.1',port=55439,dbname='postgres',user=config['USER'],password=config['PASSWORD'],autocommit=True)
created=False
try:
    with psycopg.connect(**admin_args) as admin:
        admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
    created=True
    settings.DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter']
    for alias in ('default','enrolment'):
        connections[alias].close();connections[alias].settings_dict['NAME']=name
    db=connections['enrolment']
    with db.cursor() as cursor:
        cursor.execute('CREATE SCHEMA enrolment');cursor.execute(ddl)
        cursor.execute('''INSERT INTO enrolment."Organisations" (id,"Name","Post_code","Address_1","City_Town")
            VALUES (6001,'Synthetic employer','TEST 1AA','Synthetic workplace','Synthetic town')''')
    with db.schema_editor() as editor:editor.create_model(OrganisationContact)
    contact=OrganisationContact.objects.create(id=6002,organisation_id=6001,
        contact_name='Synthetic Manager',contact_email='manager@example.invalid',
        contact_phone='00000000000',contact_type=OrganisationContact.LINE_MANAGER)
    assert contact._state.db=='enrolment'
    learner=SimpleNamespace(organisation_id=6001,line_manager_contact_id=contact.pk,
        employer_address='Recorded fallback',organization='',employer='Recorded employer')
    with CaptureQueriesContext(db) as queries:
        org=organisation_for_learner(learner)
        address=_employer_address(learner)
        postcode=employer_postcode(learner,{'postcode':'Wrong fallback'})
        details=employer_details_for(learner)
    assert org.name=='Synthetic employer' and org._state.db=='enrolment'
    assert address=='Synthetic workplace\nSynthetic town\nTEST 1AA' and postcode=='TEST 1AA'
    assert details['organisationName']=='Synthetic employer' and details['postcode']==postcode
    assert details['lineManagerName']=='Synthetic Manager' and details['lineManagerEmail']=='manager@example.invalid'
    assert all('Logo_url' not in q['sql'] for q in queries)
    result={'result':'passed','databaseScope':'new disposable loopback PostgreSQL database',
        'actualRouter':settings.DATABASE_ROUTERS,'schemaEvidence':str(snapshot.relative_to(ROOT)),
        'schemaStatementSha256':hashlib.sha256(ddl.encode()).hexdigest(),
        'logoUrlAbsentInSavedDDL':True,'logoUrlAbsentInCurrentModel':True,
        'checkedPaths':['organisation_for_learner','_employer_address','employer_postcode','employer_details_for'],
        'queries':len(queries),'newlyAppliedMigrations':0,'productionConnections':0,'graphRequests':0}
    (ROOT/'private/phase18-organisation-schema.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))
finally:
    connections.close_all()
    if created:
        if not name.startswith('phase18_organisation_'):raise RuntimeError('Unsafe disposable database name.')
        with psycopg.connect(**admin_args) as admin:
            admin.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(name)))
