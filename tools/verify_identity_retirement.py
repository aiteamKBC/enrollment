"""Synthetic identity/retirement regressions on disposable loopback PostgreSQL.

No production settings, dotenv, Graph, Azure or LMS. The legacy table is actually
dropped in tests; ordinary application requests must continue to work afterwards.
"""
import json
import os
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
import socket
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urlparse
from uuid import uuid4

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
os.environ.update(CURRICULUM_WARM='0', ENGLAND_HOLIDAY_AUTO_SYNC='0', ENROLMENT_API_REQUIRE_AUTH='0')
config = json.loads((ROOT / 'private/enrollment_rehearsal.json').read_text(encoding='utf-8'))
parsed = urlparse(config['url'])
if parsed.hostname != '127.0.0.1' or parsed.port != 55439:
    raise SystemExit('Only the existing private loopback PostgreSQL cluster is permitted.')
database = 'identity_retirement_' + uuid4().hex
with psycopg.connect(config['url'], autocommit=True) as control:
    directory = control.execute('SHOW data_directory').fetchone()[0]
    if Path(directory).resolve() != (ROOT / 'private/postgres-data').resolve():
        raise SystemExit('Unexpected PostgreSQL data directory; no writes performed.')
    control.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(database)))

def refused(*args, **kwargs):
    raise AssertionError('External network calls are forbidden in this rehearsal.')
socket.create_connection = socket.socket.connect = socket.socket.connect_ex = refused

from django.conf import settings
from enrollment_service import settings_test
options = {key: getattr(settings_test, key) for key in dir(settings_test) if key.isupper()}
db = {'ENGINE': 'django.db.backends.postgresql', 'NAME': database, 'HOST': '127.0.0.1', 'PORT': 55439,
      'USER': unquote(parsed.username), 'PASSWORD': unquote(parsed.password),
      'OPTIONS': {'options': '-c statement_timeout=30000 -c lock_timeout=5000'}}
options.update(DATABASES={alias: dict(db) for alias in ('default', 'enrolment')},
               DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter'])
settings.configure(**options)
import django
django.setup()

from django.db import connections, transaction
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext
from enrolment_api import extended_ilr
from enrolment_api.ilr_learner_record import ilr_learner_record
from enrolment_api.models import (ExtendedIlr, WizardPersonalDetails, WizardIlrLearnerDetails,
    WizardPlr, WizardPlrRecord, WizardSkillsRadar, WizardKsbAssessment, WizardCvJob, WizardPolicyAck)
from enrolment_api.personal_details import ARCHIVE_KEY, personal_record
from enrolment_api.personal_retirement import archive_and_retire
from enrolment_api.plr_pdf_preview import build_preview
from enrolment_api.plr_pdf import PlrError
from enrolment_api.tests_ilr_finalisation import PERSONAL, DETAILS
from enrolment_api.wizard_steps import project_draft, read_projection
from learner_api.models import EnrolmentUser, StaffUser
from learner_api.mappers import restrict_to_self_writable


class IdentityRetirement(unittest.TestCase):
    def setUp(self):
        self.tx = transaction.atomic(using='enrolment')
        self.tx.__enter__()
        self.addCleanup(lambda: self.tx.__exit__(RuntimeError, RuntimeError('test rollback'), None))
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        for target, value in (
            ('enrolment_api.extended_ilr.read_plr', {'uln': '', 'records': []}),
            ('enrolment_api.extended_ilr.project_custom_fields', None),
            ('enrolment_api.extended_ilr.published_ilr_custom_keys', set()),
            ('enrolment_api.ilr_finalisation.read_current', None),
            ('enrolment_api.eligibility_prefill.add_defaults', None),
            ('enrolment_api.eligibility_link.verified_application', None),
            ('enrolment_api.skills_radar.service.prepare_answers', None),
            ('programme_suitability.programme_change.stale_draft_message', None),
        ):
            self.stack.enter_context(patch(target, return_value=value))
        self.learner = EnrolmentUser.objects.create(username='Original Synthetic Learner',
            learner_type='apprenticeship', programme_status='Onboarding', title='Ms', country='United Kingdom',
            current_postcode='CT1 1AA', date_of_birth='1991-06-12', phone_number='07123456789',
            email='synthetic@example.test', address_line_1='1 High Street', address_line_3='Canterbury')
        self.admin = StaffUser.objects.create(username='Synthetic Admin', position='Admin', access='enrolment')
        self.scope = {'learner_kind': 'apprenticeship', 'learner_id': self.learner.pk}
        self.draft = {'personalDetails': {**deepcopy(PERSONAL), 'firstName': 'Original Synthetic',
            'lastName': 'Learner', 'dob': '1991-06-12', 'signatureDate': '2026-11-04'},
            'ilrDetails': deepcopy(DETAILS), 'policies': {'acknowledged': {'existing': True}}}
        project_draft('apprenticeship', self.learner.pk, self.draft)

    def request(self, draft=None, *, role='learner', finalize=False, method='PUT', kind='apprenticeship'):
        factory = RequestFactory()
        request = factory.get('/synthetic/') if method == 'GET' else factory.put('/synthetic/',
            data=json.dumps({'draft': draft, 'finalizeIlr': finalize}), content_type='application/json')
        request.login_account = SimpleNamespace(id=7, role=role, subject_id=self.admin.pk if role == 'admin' else self.learner.pk,
                                               subject_type='learner' if role == 'learner' else 'staff', is_active=True)
        response = extended_ilr.extended_ilr(request, kind, self.learner.pk)
        return response.status_code, json.loads(response.content)

    def sign(self):
        status, result = self.request(self.draft, finalize=True)
        self.assertEqual(status, 200, result)
        self.assertTrue(result['meta']['ilrFinalisedAt'])
        return deepcopy(WizardIlrLearnerDetails.objects.get(**self.scope).ilr_signed_snapshot)

    def test_signed_learner_and_admin_see_correction_without_resign_or_historical_mutation(self):
        snapshot = self.sign()
        EnrolmentUser.objects.filter(pk=self.learner.pk).update(username='Corrected Synthetic Learner',
            date_of_birth='1992-07-13', phone_number='07987654321', address_line_1='2 Corrected Street')
        for role in ('learner', 'admin'):
            status, payload = self.request(method='GET', role=role)
            self.assertEqual(status, 200, payload)
            personal = payload['draft']['personalDetails']
            self.assertEqual(personal['firstName'], 'Corrected Synthetic')
            self.assertEqual(personal['dob'], '1992-07-13')
            self.assertEqual(personal['phone'], '07987654321')
            self.assertEqual(personal['signature'], snapshot['personalDetails']['signature'])
            self.assertEqual(personal['signatureDate'], snapshot['personalDetails']['signatureDate'])
            request = RequestFactory().get('/synthetic-record/')
            request.login_account = SimpleNamespace(role=role)
            errors = []
            def diagnosed(execute, sql, params, many, context):
                try:
                    return execute(sql, params, many, context)
                except Exception as exc:
                    errors.append(str(exc))
                    raise
            with connections['enrolment'].execute_wrapper(diagnosed):
                response = ilr_learner_record(request, 'apprenticeship', self.learner.pk)
            self.assertEqual(response.status_code, 200, (response.content, errors))
            self.assertEqual(json.loads(response.content)['givenNames'], 'Corrected Synthetic')
        self.assertEqual(WizardIlrLearnerDetails.objects.get(**self.scope).ilr_signed_snapshot, snapshot)

    def test_stale_signed_tab_can_save_other_steps_but_cannot_undo_admin_identity(self):
        snapshot = self.sign()
        EnrolmentUser.objects.filter(pk=self.learner.pk).update(username='Corrected Learner', date_of_birth='1992-07-13')
        stale = {**deepcopy(self.draft), 'policies': {'acknowledged': {'new': True}}}
        status, result = self.request(stale)
        self.assertEqual(status, 200, result)
        self.learner.refresh_from_db()
        self.assertEqual(self.learner.username, 'Corrected Learner')
        self.assertEqual(str(self.learner.date_of_birth), '1992-07-13')
        self.assertEqual(result['draft']['personalDetails']['firstName'], 'Corrected')
        self.assertEqual(WizardIlrLearnerDetails.objects.get(**self.scope).ilr_signed_snapshot, snapshot)

    def test_forged_identity_is_ignored_before_signing_and_signature_forgery_after_signing_is_denied(self):
        forged = deepcopy(self.draft)
        forged['personalDetails'].update(firstName='Forged', dob='2000-01-01', phone='07000000000')
        status, result = self.request(forged)
        self.assertEqual(status, 200, result)
        self.learner.refresh_from_db()
        self.assertEqual(self.learner.username, 'Original Synthetic Learner')
        self.assertEqual(str(self.learner.date_of_birth), '1991-06-12')
        snapshot = self.sign()
        forged = deepcopy(self.draft)
        forged['personalDetails']['signature'] = 'data:image/png;base64,FORGED'
        self.assertEqual(self.request(forged)[0], 409)
        self.assertEqual(WizardIlrLearnerDetails.objects.get(**self.scope).ilr_signed_snapshot, snapshot)
        allowed, rejected = restrict_to_self_writable({'username': 'Forged', 'dob': '2000-01-01',
                                                      'phone': '07000000000', 'onboardingStatus': 'Submitted'})
        self.assertEqual(allowed, {'onboardingStatus': 'Submitted'})
        self.assertEqual(set(rejected), {'username', 'dob', 'phone'})

    def test_plr_uses_current_identity_even_when_draft_and_legacy_names_disagree(self):
        WizardPersonalDetails.objects.create(**self.scope, first_name='Wrong', last_name='Old',
                                             date_of_birth='1980-01-01')
        report = {'name': self.learner.username, 'dob': '1991-06-12', 'uln': '1234509876',
                  'records': [], 'reportCounts': {'Learning Events': 0}}
        with patch('enrolment_api.plr_pdf_preview.read_uln', return_value=''):
            self.assertTrue(build_preview(report, self.learner, 'apprenticeship')['identityVerified'])
            with self.assertRaises(PlrError):
                build_preview({**report, 'name': 'Wrong Old'}, self.learner, 'apprenticeship')

    def test_archive_preserves_conflicting_signatures_and_orphans_and_is_idempotent(self):
        old = WizardPersonalDetails.objects.create(**self.scope, first_name='Old', last_name='Name',
            signature='data:image/png;base64,LEGACY', signature_date='2025-01-02')
        orphan = WizardPersonalDetails.objects.create(learner_kind='commercial', learner_id=999999,
            first_name='Orphan', signature='data:image/png;base64,ORPHAN')
        history = self.sign()
        before = ExtendedIlr.objects.get(**self.scope).updated_at
        first = archive_and_retire()
        self.assertEqual(first['archived'], 2)
        self.assertEqual(first['orphans'], 1)
        row = ExtendedIlr.objects.get(**self.scope)
        archived = row.wizard_draft[ARCHIVE_KEY][str(old.pk)]
        self.assertEqual(archived['Signature'], old.signature)
        self.assertEqual(row.wizard_draft['personalDetails']['signature'], self.draft['personalDetails']['signature'])
        self.assertEqual(row.updated_at, before)
        self.assertEqual(archive_and_retire()['archived'], 2)
        self.assertEqual(ExtendedIlr.objects.get(learner_kind='commercial', learner_id=999999)
                         .wizard_draft[ARCHIVE_KEY][str(orphan.pk)]['Signature'], orphan.signature)
        self.assertEqual(WizardIlrLearnerDetails.objects.get(**self.scope).ilr_signed_snapshot, history)
        status, payload = self.request(method='GET')
        self.assertEqual(status, 200, payload)
        self.assertNotIn(ARCHIVE_KEY, payload['draft'])

    def test_application_read_and_save_work_after_the_legacy_table_is_physically_dropped(self):
        WizardPersonalDetails.objects.create(**self.scope, signature='data:image/png;base64,LEGACY')
        snapshot = self.sign()
        result = archive_and_retire(drop=True)
        self.assertTrue(result['dropped'])
        with CaptureQueriesContext(connections['enrolment']) as queries:
            status, payload = self.request(method='GET')
            self.assertEqual(status, 200, payload)
            status, payload = self.request({'policies': {'acknowledged': {'new': True}}})
            self.assertEqual(status, 200, payload)
            projected = read_projection('apprenticeship', self.learner.pk)
            self.assertEqual(projected['personalDetails']['signature'], self.draft['personalDetails']['signature'])
            self.assertEqual(personal_record('apprenticeship', self.learner.pk).signature, self.draft['personalDetails']['signature'])
        self.assertFalse(any('Wizard_Personal_Details' in q['sql'] for q in queries))
        self.assertEqual(WizardIlrLearnerDetails.objects.get(**self.scope).ilr_signed_snapshot, snapshot)

    def test_custom_answers_uploads_and_pinned_layout_bindings_work_after_drop(self):
        from enrolment_api.wizard_custom_uploads import _read, _write
        from enrolment_api.wizard_layout import apply_plan, project_custom_fields
        field = {'key': 'syntheticNote', 'table': 'Wizard_Personal_Details', 'column': 'Custom_note', 'type': 'single_line'}
        upload = {'key': 'syntheticFiles', 'table': 'Wizard_Personal_Details', 'column': 'Custom_files', 'type': 'upload'}
        layout = {'steps': [{'slug': 'personal-details', 'items': [field, upload]}]}
        old = WizardPersonalDetails.objects.create(**self.scope)
        files = [{'id': 'synthetic-file', 'filename': 'synthetic.pdf'}]
        with connections['enrolment'].cursor() as cursor:
            cursor.execute('CREATE TABLE enrolment."Wizard_Form_Layouts" (id serial PRIMARY KEY,"Layout" jsonb)')
            cursor.execute('INSERT INTO enrolment."Wizard_Form_Layouts" ("Layout") VALUES (%s::jsonb)', [json.dumps(layout)])
            cursor.execute('ALTER TABLE enrolment."Wizard_Personal_Details" ADD COLUMN "Custom_note" text, ADD COLUMN "Custom_files" jsonb')
            cursor.execute('UPDATE enrolment."Wizard_Personal_Details" SET "Custom_note"=%s,"Custom_files"=%s::jsonb WHERE id=%s',
                           ['historical custom answer', json.dumps(files), old.pk])
        archive_and_retire(drop=True)
        row = ExtendedIlr.objects.get(**self.scope)
        self.assertEqual(row.wizard_draft['custom']['syntheticNote'], 'historical custom answer')
        with connections['enrolment'].cursor() as cursor:
            self.assertEqual(_read(cursor, 'Wizard_Personal_Details', 'Custom_files', 'apprenticeship', self.learner.pk), files)
            _write(cursor, 'Wizard_Personal_Details', 'Custom_files', 'apprenticeship', self.learner.pk, [])
            self.assertEqual(_read(cursor, 'Wizard_Personal_Details', 'Custom_files', 'apprenticeship', self.learner.pk), [])
            apply_plan(cursor, {'Wizard_Personal_Details': {'create': True, 'index': 'unused', 'columns': {'Custom_other': 'text'}}})
            cursor.execute("SELECT to_regclass('enrolment.\"Wizard_Personal_Details\"')")
            self.assertIsNone(cursor.fetchone()[0])
        project_custom_fields('apprenticeship', self.learner.pk, {'custom': {'syntheticNote': ' updated answer '}}, layout=layout)
        self.assertEqual(ExtendedIlr.objects.get(**self.scope).wizard_draft['custom']['syntheticNote'], ' updated answer ')
        with patch('enrolment_api.wizard_layout._is_shown', return_value=False):
            project_custom_fields('apprenticeship', self.learner.pk, {'custom': {'syntheticNote': 'retained hidden answer'}}, layout=layout)
        self.assertEqual(ExtendedIlr.objects.get(**self.scope).wizard_draft['custom']['syntheticNote'], 'retained hidden answer')

    def test_unbound_custom_data_stops_retirement_and_rolls_back(self):
        WizardPersonalDetails.objects.create(**self.scope)
        before = deepcopy(ExtendedIlr.objects.get(**self.scope).wizard_draft)
        with connections['enrolment'].cursor() as cursor:
            cursor.execute('ALTER TABLE enrolment."Wizard_Personal_Details" ADD COLUMN "Custom_unknown" text DEFAULT \'retained\'')
        with self.assertRaisesRegex(ValueError, 'unbound legacy custom field'):
            archive_and_retire(drop=True)
        self.assertEqual(ExtendedIlr.objects.get(**self.scope).wizard_draft, before)
        self.assertEqual(WizardPersonalDetails.objects.filter(**self.scope).count(), 1)

    def test_changed_old_writer_is_detected_without_overwriting_the_archive(self):
        old = WizardPersonalDetails.objects.create(**self.scope, signature='original-signature')
        archive_and_retire()
        before = deepcopy(ExtendedIlr.objects.get(**self.scope).wizard_draft)
        old.signature = 'later-old-writer-signature'
        old.save(update_fields=['signature'])
        with self.assertRaisesRegex(ValueError, 'archived source changed'):
            archive_and_retire(drop=True)
        self.assertEqual(ExtendedIlr.objects.get(**self.scope).wizard_draft, before)
        self.assertTrue(WizardPersonalDetails.objects.filter(pk=old.pk).exists())

    def test_a_learner_cannot_replace_server_archival_metadata(self):
        old = WizardPersonalDetails.objects.create(**self.scope, signature='historical-signature')
        archive_and_retire()
        before = deepcopy(ExtendedIlr.objects.get(**self.scope).wizard_draft[ARCHIVE_KEY])
        status, payload = self.request({**deepcopy(self.draft), ARCHIVE_KEY: {'forged': {}}})
        self.assertEqual(status, 200, payload)
        self.assertNotIn(ARCHIVE_KEY, payload['draft'])
        self.assertEqual(ExtendedIlr.objects.get(**self.scope).wizard_draft[ARCHIVE_KEY], before)

    def test_commercial_signatures_and_current_identity_survive_retirement(self):
        EnrolmentUser.all_learners.filter(pk=self.learner.pk).update(learner_type='commercial')
        WizardPersonalDetails.objects.create(learner_kind='commercial', learner_id=self.learner.pk,
            first_name='Historic', last_name='Commercial', signature='commercial-signature', signature_date='2020-01-02')
        archive_and_retire(drop=True)
        status, payload = self.request(method='GET', kind='commercial')
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload['draft']['personalDetails']['firstName'], 'Original Synthetic')

        self.assertEqual(payload['draft']['personalDetails']['signature'], 'commercial-signature')
        self.assertEqual(payload['draft']['personalDetails']['signatureDate'], '2020-01-02')
        stale = {**payload['draft'], 'personalDetails': {**payload['draft']['personalDetails'], 'firstName': 'Forged'}}
        status, payload = self.request(stale, kind='commercial')
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload['draft']['personalDetails']['firstName'], 'Original Synthetic')

    def test_document_identity_is_current_after_retirement_and_signed_history_is_unchanged(self):
        from learner_api import ilr_document
        WizardPersonalDetails.objects.create(**self.scope, first_name='Old', last_name='Document Name',
                                             date_of_birth='1980-01-01')
        snapshot = self.sign()
        archive_and_retire(drop=True)
        EnrolmentUser.objects.filter(pk=self.learner.pk).update(username='Corrected Document Learner', date_of_birth='1992-07-13')
        self.learner.refresh_from_db()
        with patch.object(ilr_document, '_rpl_detail', return_value=None), patch.object(ilr_document, '_wizard_plr', return_value=None):
            document = ilr_document.derive_learner_details(self.learner)
        self.assertEqual(document['givenNames'], 'Corrected Document')
        self.assertEqual(document['familyName'], 'Learner')
        self.assertEqual(document['dateOfBirth'], '1992-07-13')
        self.assertEqual(WizardIlrLearnerDetails.objects.get(**self.scope).ilr_signed_snapshot, snapshot)



try:
    connection = connections['enrolment']
    with connection.cursor() as cursor:
        cursor.execute('CREATE SCHEMA enrolment')
    with connection.schema_editor() as editor:
        for model in (EnrolmentUser, StaffUser, ExtendedIlr, WizardPersonalDetails, WizardIlrLearnerDetails, WizardPlr,
                      WizardPlrRecord, WizardSkillsRadar, WizardKsbAssessment, WizardCvJob, WizardPolicyAck):
            editor.create_model(model)
    with connection.cursor() as cursor:
        for model in (ExtendedIlr, WizardPersonalDetails, WizardIlrLearnerDetails):
            cursor.execute(f'CREATE UNIQUE INDEX ON {connection.ops.quote_name(model._meta.db_table)} ("Learner_kind","Learner_id")')
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(IdentityRetirement))
finally:
    connections.close_all()
    with psycopg.connect(config['url'], autocommit=True) as control:
        control.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(database)))
raise SystemExit(not result.wasSuccessful())
