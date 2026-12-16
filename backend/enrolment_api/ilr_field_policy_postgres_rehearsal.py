"""Disposable loopback-only ILR API/transaction rehearsal; no .env or shared data.

Run with the backend venv after setting ILR_TEST_PG_PASSWORD and optionally
ILR_TEST_PG_PORT / ILR_TEST_PG_USER. Uses the existing local private/postgres-data
cluster, verifies its data directory, creates a uniquely named database and drops
only that database in finally. No migrations, real accounts or external calls.
"""
from pathlib import Path
from contextlib import ExitStack
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
import json
import os
import sys
import uuid
import traceback

import psycopg
from psycopg import sql

def main():
    ROOT = Path(__file__).resolve().parents[2]
    OUT = ROOT / 'private/ilr-current'
    OUT.mkdir(parents=True, exist_ok=True)
    config = dict(host='127.0.0.1', port=int(os.environ.get('ILR_TEST_PG_PORT', '55439')),
                  user=os.environ.get('ILR_TEST_PG_USER', 'enrollment_test_owner'),
                  password=os.environ['ILR_TEST_PG_PASSWORD'])
    name = 'ilr_policy_' + uuid.uuid4().hex
    checks = []
    report = {'database': name, 'host': '127.0.0.1', 'checks': checks}
    with psycopg.connect(**config, dbname='postgres', autocommit=True) as admin:
        assert Path(admin.execute('SHOW data_directory').fetchone()[0]).resolve() == (ROOT / 'private/postgres-data').resolve()
        admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
    try:
        sys.path.insert(0, str(ROOT / 'backend'))
        os.environ.update(DJANGO_SETTINGS_MODULE='enrollment_service.settings_test', CURRICULUM_WARM='0',
                          ENGLAND_HOLIDAY_AUTO_SYNC='0', ENROLMENT_API_REQUIRE_AUTH='1')
        import enrollment_service.settings_test as isolated
        isolated.INSTALLED_APPS = [*isolated.INSTALLED_APPS, 'background_jobs']
        from django.conf import settings
        cfg = dict(ENGINE='django.db.backends.postgresql', HOST='127.0.0.1', PORT='55439', USER=config['user'],
                   PASSWORD=config['password'], NAME=name, OPTIONS={'options': '-c lock_timeout=5000 -c statement_timeout=20000'})
        settings.DATABASES = {'default': dict(cfg), 'enrolment': {**cfg, 'TEST': {'MIRROR': 'default'}}}
        settings.DATABASE_ROUTERS = ['learner_api.routers.EnrolmentRouter']
        import django
        django.setup()
        from django.db import connections, DatabaseError, transaction
        from django.db.models.signals import pre_save, post_save
        # Generic cross-workspace audit/outbox stores are outside this fixture.
        # The real ILR provenance, correction audit and signed snapshot stay enabled.
        pre_save.receivers = []; post_save.receivers = []
        from learner_api.models import Organisation, OrganisationContact, EnrolmentUser
        from enrolment_api.models import (ExtendedIlr, WizardIlrLearnerDetails, WizardPlr, WizardPlrRecord,
                                         WizardSkillsRadar, WizardKsbAssessment, WizardCvJob, WizardPolicyAck)
        from enrolment_api import extended_ilr as api, ilr_field_policy as policy
        from enrolment_api.wizard_layout import project_custom_fields
        from enrolment_api.tests_ilr_finalisation import DETAILS, PERSONAL
        from django.test import RequestFactory
        from django.utils import timezone
        with psycopg.connect(**config, dbname=name, autocommit=True) as db:
            db.execute('CREATE SCHEMA enrolment; CREATE SCHEMA login')
        with connections['enrolment'].schema_editor() as editor:
            for model in (Organisation, OrganisationContact, EnrolmentUser, ExtendedIlr, WizardIlrLearnerDetails, WizardPlr, WizardPlrRecord,
                          WizardSkillsRadar, WizardKsbAssessment, WizardCvJob, WizardPolicyAck):
                editor.create_model(model)
        with connections['enrolment'].cursor() as c:
            # The unmanaged model omits the unique key and SQL timestamp
            # defaults installed by the existing wizard table setup command.
            c.execute('''ALTER TABLE enrolment."Wizard_Ilr_Learner_Details"
              ADD UNIQUE ("Learner_kind", "Learner_id"),
              ALTER COLUMN "Created_at" SET DEFAULT now(), ALTER COLUMN "Updated_at" SET DEFAULT now()''')
            c.execute('''ALTER TABLE enrolment."Wizard_Ilr_Learner_Details"
              ADD COLUMN "Custom_review_note" text, ADD COLUMN "Custom_evidence" jsonb''')
            c.execute('''CREATE TABLE enrolment."Wizard_Form_Layouts" (id bigint PRIMARY KEY,"Layout" jsonb,
              "Created_at" timestamptz,"Created_by" text,"Scope" text,"Variant_name" text,"Parent_version" bigint,
              "Learner_kind" text,"Archived" boolean DEFAULT false)''')
            c.execute('''CREATE TABLE enrolment."Wizard_Layout_Assignments" (
              "Learner_kind" text NOT NULL, "Learner_id" bigint NOT NULL, "Override_version" bigint,
              "Submitted_version" bigint, "Pinned_version" bigint, PRIMARY KEY ("Learner_kind", "Learner_id"))''')
            layout = {'steps': [{'slug': 'ilr-details', 'items': [
                {'key': 'review-note', 'builtin': False, 'type': 'single_line', 'label': 'Custom note',
                 'table': 'Wizard_Ilr_Learner_Details', 'column': 'Custom_review_note'},
                {'key': 'evidence', 'builtin': False, 'type': 'upload', 'label': 'Custom evidence',
                 'table': 'Wizard_Ilr_Learner_Details', 'column': 'Custom_evidence'}]}]}
            c.execute('''INSERT INTO enrolment."Wizard_Form_Layouts" (id,"Layout","Scope","Learner_kind")
              VALUES (1,%s::jsonb,'default','apprenticeship')''', [json.dumps(layout)])
        person = EnrolmentUser.all_learners.using('enrolment').create(id=41, username='Fictional Learner',
            email='fictional@example.test', learner_type='apprenticeship', programme_status='Onboarding')
        factory = RequestFactory()
        source = None
        def account(role='learner', subject=41):
            return SimpleNamespace(role=role, subject_id=subject, id=7, is_active=True,
                                   subject_type='learner' if role == 'learner' else 'staff')
        def diagnose_sql(execute, statement, params, many, context):
            try:
                return execute(statement, params, many, context)
            except DatabaseError as exc:
                print('ISOLATED SQL FAILURE:', type(exc).__name__, str(exc))
                raise
        def send(draft=None, *, role='learner', finalise=False, extra=None, method='put', subject=41):
            data = {**({'draft': draft} if draft is not None else {}), **({'finalizeIlr': True} if finalise else {}), **(extra or {})}
            req = (factory.get('/enrolment_api/extended-ilr/apprenticeship/41/') if method == 'get' else
                   getattr(factory, method)('/enrolment_api/extended-ilr/apprenticeship/41/',
                                            json.dumps(data), content_type='application/json'))
            req.login_account = account(role, subject)
            with connections['enrolment'].execute_wrapper(diagnose_sql):
                return api.extended_ilr(req, kind='apprenticeship', learner_id=41)
        def expect(response, status):
            body = json.loads(response.content)
            assert response.status_code == status, (response.status_code, status, body.get('error'))
            return body
        def check(label):
            checks.append(label); print('PASS:', label)
        with ExitStack() as stack:
            stack.enter_context(patch('enrolment_api.auth._accesses_of', return_value=frozenset({'enrolment'})))
            stack.enter_context(patch('enrolment_api.plr_uln._accesses_of', return_value=frozenset({'enrolment'})))
            stack.enter_context(patch('enrolment_api.eligibility_prefill.defaults', side_effect=lambda _id, **_kwargs: deepcopy(source)))
            stack.enter_context(patch('programme_suitability.programme_change.stale_draft_message', return_value=None))
            stack.enter_context(patch('enrolment_api.skills_radar.service.prepare_answers'))
            stack.enter_context(patch.object(api, 'read_plr', return_value={'uln': '', 'records': []}))
            stack.enter_context(patch('enrolment_api.skills_radar.service.read_legacy_radar', return_value=None))
            # Exercise real custom-column persistence against this published
            # fixture, without unrelated Programme/Radar catalogue enrichment.
            stack.enter_context(patch.object(api, 'project_custom_fields', side_effect=lambda kind, learner_id, draft, **kwargs:
                project_custom_fields(kind, learner_id, draft, layout=layout, **{key: value for key, value in kwargs.items() if key != 'layout'})))
            stack.enter_context(patch.object(api, 'record_layout_progress'))
            stack.enter_context(patch('login.services.sync_account'))
            # Explicit Admin creation provenance: source values are protected; blanks remain unclaimed.
            with transaction.atomic(using='enrolment'):
                policy.record_staff_profile(person, {'username': person.username, 'email': person.email},
                                            SimpleNamespace(login_account=account('admin')), creating=True)
            source = {'applicationId': 'fictional-eligibility', 'draft': {'ilrDetails': {
                'employmentStatus': 'In paid employment', 'jobTitle': 'Analyst', 'fullTimeEducation': False}}}
            expect(send({'ilrDetails': {'jobTitle': 'Forged'}}), 403)
            check('verified Eligibility employment and education cannot be overwritten by a learner')
            source = None
            body = expect(send({'personalDetails': {'title': 'Ms', 'dob': '1991-06-12', 'country': 'United Kingdom',
                'currentPostcode': 'CT1 1AA', 'addressLine1': '1 Example Street', 'addressLine3': 'Canterbury', 'phone': '07123456789'}}), 200)
            assert body['meta']['ilrFieldPolicy']['fields']['personalDetails.title']['source'] == 'learner'
            person.refresh_from_db(using='enrolment'); assert person.title == 'Ms'
            check('missing first-time identity is persisted with explicit learner provenance')
            expect(send({'personalDetails': {'title': 'Dr'}}), 200)
            person.refresh_from_db(using='enrolment'); assert person.title == 'Dr'
            check('learner-entered identity remains editable across requests before finalisation')
            expect(send({'personalDetails': {'dob': '', 'currentPostcode': ''}}), 200)
            person.refresh_from_db(using='enrolment')
            assert person.date_of_birth == '' and person.current_postcode == ''
            cleared = expect(send(method='get'), 200)
            assert not cleared['meta']['ilrFieldPolicy']['fields']['personalDetails.dob']['readOnly']
            expect(send({'personalDetails': {'dob': '1991-06-12', 'currentPostcode': 'CT1 1AA'}}), 200)
            check('cleared learner-owned draft values remain editable and can be completed again')
            forged = {policy.KEY: {'fields': {'personalDetails.email': {'source': 'learner'}}},
                      'personalDetails': {'email': 'forged@example.test'}}
            expect(send(forged), 403)
            check('forged provenance cannot unlock an administrator-managed field')
            details = deepcopy(DETAILS)
            personal = {**PERSONAL, 'firstName': 'Fictional', 'lastName': 'Learner', 'email': person.email,
                        'dob': '1991-06-12', 'title': 'Dr', 'addressLine1': '1 Example Street'}
            row_before = ExtendedIlr.objects.using('enrolment').get(learner_id=41)
            original_draft = deepcopy(row_before.wizard_draft)
            with patch.object(api, 'project_draft', side_effect=DatabaseError('synthetic projection failure')):
                expect(send({'personalDetails': personal, 'ilrDetails': details}, finalise=True), 503)
            row_before.refresh_from_db(using='enrolment')
            assert row_before.wizard_draft == original_draft
            assert not WizardIlrLearnerDetails.objects.using('enrolment').filter(learner_id=41, ilr_finalised_at__isnull=False).exists()
            check('failed finalisation rolls back data and provenance without premature locking')
            custom = {'review-note': 'Learner original', 'evidence': []}
            expect(send({'custom': custom}, extra={'mergeDraft': True}), 200)
            expect(send({'custom': {'review-note': 'Learner revised'}}, extra={'mergeDraft': True}), 200)
            custom['review-note'] = 'Learner revised'
            with connections['enrolment'].cursor() as c:
                c.execute('SELECT "Custom_review_note" FROM enrolment."Wizard_Ilr_Learner_Details" WHERE "Learner_id"=41')
                assert c.fetchone()[0] == 'Learner revised'
            check('current custom fields persist in their real typed projection and remain editable before finalisation')
            expect(send({'personalDetails': personal, 'ilrDetails': details, 'custom': custom}, finalise=True), 200)
            signed = WizardIlrLearnerDetails.objects.using('enrolment').get(learner_id=41)
            snapshot = deepcopy(signed.ilr_signed_snapshot); stamp = signed.ilr_finalised_at
            assert snapshot['personalDetails']['signature'] == personal['signature']
            check('successful Sign + Next persists the original actor, signature and finalisation timestamp')
            expect(send({'ilrDetails': {**details, 'pronouns': 'changed'}}), 403)
            expect(send(extra={'reviseIlr': True, 'expectedIlrFinalisedAt': stamp.isoformat()}), 403)
            check('finalised learners cannot edit or reopen their answers through direct API requests')
            expect(send({'ilrDetails': {**details, 'pronouns': 'staff edit'}}, role='staff'), 403)
            check('non-Admin staff cannot correct finalised ILR answers')
            expect(send({'ilrDetails': {**details, 'pronouns': 'they/them'}}, role='admin', extra={'mergeDraft': True}), 200)
            signed.refresh_from_db(using='enrolment')
            assert signed.pronouns == 'they/them' and signed.ilr_signed_snapshot == snapshot and signed.ilr_finalised_at == stamp
            updated = ExtendedIlr.objects.using('enrolment').get(learner_id=41).wizard_draft
            assert updated[policy.HISTORY_KEY][-1]['actorId'] == '7'
            assert 'ilrDetails.pronouns' in updated[policy.HISTORY_KEY][-1]['changes']
            check('authorised Admin correction preserves immutable evidence and records an attributable correction history')
            api.read_extended_ilr('apprenticeship', 41, person.username, True, person)
            read = expect(send(method='get'), 200)
            assert read['draft']['ilrDetails']['pronouns'] == 'they/them'
            assert policy.KEY not in read['draft'] and policy.HISTORY_KEY not in read['draft']
            assert read['meta']['ilrFinalisedAt'] == stamp.isoformat()
            check('learner readback shows Admin corrections without exposing private audit metadata')
            expect(send({'personalDetails': read['draft']['personalDetails'],
                         'ilrDetails': read['draft']['ilrDetails']}, finalise=True), 200)
            signed.refresh_from_db(using='enrolment')
            assert signed.ilr_finalised_at == stamp and signed.ilr_signed_snapshot == snapshot
            check('returning to ILR and clicking Next after an Admin correction preserves the original signing event')
            expect(send({'custom': {'review-note': 'Admin corrected'}}, role='admin', extra={'mergeDraft': True}), 200)
            corrected = ExtendedIlr.objects.using('enrolment').get(learner_id=41).wizard_draft
            history = deepcopy(corrected[policy.HISTORY_KEY])
            assert history[-1]['changes']['custom.review-note'] == {'before': 'Learner revised', 'after': 'Admin corrected'}, history[-1]
            assert history[-1]['actorId'] == '7' and history[-1]['at']
            with connections['enrolment'].cursor() as c:
                c.execute('SELECT "Custom_review_note" FROM enrolment."Wizard_Ilr_Learner_Details" WHERE "Learner_id"=41')
                assert c.fetchone()[0] == 'Admin corrected'
            read = expect(send(method='get'), 200)
            assert read['draft']['custom']['review-note'] == 'Admin corrected'
            check('Admin custom correction updates actual JSON and typed storage, learner readback and attributable audit history')
            expect(send({'custom': {'review-note': 'Admin corrected', 'other-step': 'Allowed'}}, extra={'mergeDraft': True}), 200)
            expect(send({'personalDetails': read['draft']['personalDetails'], 'ilrDetails': read['draft']['ilrDetails'],
                         'custom': read['draft']['custom']}, finalise=True), 200)
            signed.refresh_from_db(using='enrolment')
            current = ExtendedIlr.objects.using('enrolment').get(learner_id=41).wizard_draft
            assert current['custom']['review-note'] == 'Admin corrected' and current['custom']['other-step'] == 'Allowed'
            assert current[policy.HISTORY_KEY] == history
            assert signed.ilr_signed_snapshot == snapshot and signed.ilr_finalised_at == stamp
            assert snapshot['ilrCustom']['review-note'] == 'Learner revised'
            check('unchanged corrected custom answers and Next succeed without 409, re-signing or changes to immutable evidence')
            for value in ('Learner revised', 'Forged', '', None):
                expect(send({'custom': {'review-note': value}}, extra={'mergeDraft': True}), 403)
            assert ExtendedIlr.objects.using('enrolment').get(learner_id=41).wizard_draft == current
            check('direct learner API edits and clears of finalised custom answers are rejected without data or audit changes')
            from enrolment_api import wizard_custom_uploads
            from django.core.files.uploadedfile import SimpleUploadedFile
            from django.test.utils import CaptureQueriesContext
            with patch.object(wizard_custom_uploads.uploads, 'store') as store, \
                    patch.object(wizard_custom_uploads.uploads, 'remove_blob') as remove:
                req = factory.post('/custom-uploads/evidence/', {'file': SimpleUploadedFile('fictional.pdf', b'%PDF synthetic')})
                req.login_account = account()
                expect(wizard_custom_uploads.custom_uploads(req, kind='apprenticeship', learner_id=41, field_key='evidence'), 403)
                req = factory.delete('/custom-uploads/evidence/fictional/')
                req.login_account = account()
                with CaptureQueriesContext(connections['enrolment']) as captured:
                    expect(wizard_custom_uploads.delete_custom_upload(req, kind='apprenticeship', learner_id=41,
                                                                    field_key='evidence', file_id='fictional'), 403)
                assert any('FOR UPDATE' in query['sql'] and 'Created_users' in query['sql'] for query in captured.captured_queries)
                store.assert_not_called(); remove.assert_not_called()
            check('actual authenticated custom upload and delete routes reject completed learner writes under PostgreSQL row locking')
            expect(send(method='get', subject=42), 404)
            check('another learner cannot access the record')
            before = policy.record_values(person); person.title = 'Prof'; person.save(using='enrolment', update_fields=['title'])
            with transaction.atomic(using='enrolment'):
                policy.record_staff_profile(person, {'title': 'Prof'}, SimpleNamespace(login_account=account('admin')), before=before)
            expect(send({'personalDetails': {'title': 'Dr'}}), 403)
            signed.refresh_from_db(using='enrolment'); assert signed.ilr_finalised_at == stamp and signed.ilr_signed_snapshot == snapshot
            check('later Admin master-record correction cannot be overwritten by a stale learner draft')
            before = policy.record_values(person)
            person.legal_sex = 'Male'
            person.save(using='enrolment', update_fields=['legal_sex'])
            with transaction.atomic(using='enrolment'):
                policy.record_staff_profile(person, {'legal_sex': 'Male'}, SimpleNamespace(login_account=account('admin')), before=before)
            signed.refresh_from_db(using='enrolment')
            assert signed.legal_sex == 'Male' and signed.ilr_signed_snapshot == snapshot and signed.ilr_finalised_at == stamp
            assert expect(send(method='get'), 200)['draft']['ilrDetails']['legalSex'] == 'Male'
            check('Admin master identity corrections update current ILR projections without changing the signed snapshot')
            from enrolment_api import wizard_progress
            req = factory.post('/enrolment_api/wizard-step/apprenticeship/41/', json.dumps({'step': 'personal-details'}), content_type='application/json')
            req.login_account = account()
            with patch.object(wizard_progress, 'effective_layout', return_value=(1, {'steps': [{'slug':'personal-details','hidden':False}]})), \
                    patch('personal_calendar.reservations.progression_error', return_value=None):
                expect(wizard_progress.complete_wizard_step(req, kind='apprenticeship', learner_id=41), 400)
            check('a visible legacy layout cannot restore a retired Personal Details completion receipt')
        report['passed'] = True
    except Exception as exc:
        report.update(passed=False, failure=type(exc).__name__, detail=str(exc)[:1000])
        traceback.print_exc()
        raise
    finally:
        (OUT / 'postgres-result.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        try:
            from django.db import connections
            connections.close_all()
        finally:
            assert name.startswith('ilr_policy_') and len(name) == len('ilr_policy_') + 32
            with psycopg.connect(**config, dbname='postgres', autocommit=True) as admin:
                admin.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
                assert not admin.execute('SELECT 1 FROM pg_database WHERE datname=%s', (name,)).fetchone()
                report['databaseDropped'] = True
            (OUT / 'postgres-result.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
