"""Run synthetic workflow checks on the verified local PostgreSQL sandbox."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import base64
from contextlib import ExitStack
from datetime import date, timedelta
import hashlib
import json
from io import BytesIO, StringIO
from math import ceil
import os
import sys
from threading import Barrier, Event
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from performance_postgres import ROOT, install_guards, verified_connection


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mixed-soak-seconds', type=int, default=0,
                        help='Run a paced staff, learner and employer workload for up to 1800 seconds.')
    parser.add_argument('--soak-output', default='mixed-workflow-soak.json',
                        help='Filename inside the ignored sandbox artifact directory.')
    args = parser.parse_args()
    if not 0 <= args.mixed_soak_seconds <= 1800:
        parser.error('--mixed-soak-seconds must be between 0 and 1800')
    from pathlib import Path
    if Path(args.soak_output).name != args.soak_output:
        parser.error('--soak-output must be a filename')
    config = install_guards()
    sys.path.insert(0, str(ROOT / 'backend'))
    from django.conf import settings
    dsn = config['connection']
    database = {'ENGINE': 'django.db.backends.postgresql', 'NAME': dsn['dbname'],
                'HOST': dsn['host'], 'PORT': dsn['port'], 'USER': dsn['user'],
                'PASSWORD': dsn['password'], 'OPTIONS': {'options': '-c lock_timeout=5000 -c statement_timeout=10000'}}
    settings.DATABASES = {name: dict(database) for name in ('default', 'enrolment')}
    settings.DATABASE_ROUTERS = ['learner_api.routers.EnrolmentRouter']
    import django
    django.setup()
    from django.db import connections, transaction
    from django.utils import timezone
    from django.core.files.uploadedfile import SimpleUploadedFile
    from django.test import Client, RequestFactory, override_settings
    from enrolment_api import document_issues, document_tables, documents, extended_ilr
    from enrolment_api.models import (
        ExtendedIlr, WizardCvJob, WizardIlrLearnerDetails, WizardKsbAssessment,
        WizardPersonalDetails, WizardPlr, WizardPlrRecord, WizardPolicyAck, WizardSkillsRadar,
    )
    from learner_api.models import Employer, EnrolmentUser, LearnerProfile, StaffUser
    from learner_api.views import enrolment_users
    from login.models import LoginAccount, LoginSession
    from login.sessions import COOKIE_NAME, issue_session
    from programme_suitability import allocation_service, rpl_report
    from programme_suitability.catalog_models import (
        CatalogCohort, CatalogDelivery, CatalogGroup, CatalogKsb, CatalogModule, CatalogModuleRevision, CatalogProgramme,
    )
    from programme_suitability.models import (
        Assessment, CohortGroupAllocation, CohortGroupAllocationEvent, CohortGroupPool,
        ModuleConfigurationDraft, SuitabilityRplReduction, SuitabilityRplReport,
    )
    from enrollment_service import handoff

    db = connections['default']
    for alias in connections:
        with connections[alias].cursor() as cursor:
            cursor.execute('SELECT marker FROM public.performance_sandbox_identity')
            assert cursor.fetchall() == [(config['marker'],)]
    with db.cursor() as cursor:
        cursor.execute('CREATE SCHEMA IF NOT EXISTS enrolment; CREATE SCHEMA IF NOT EXISTS login; CREATE SCHEMA IF NOT EXISTS "Learner"')
        cursor.execute((ROOT / 'database/reference-schema.sql').read_text())
    wizard_models = (ExtendedIlr, WizardCvJob, WizardIlrLearnerDetails, WizardKsbAssessment,
                     WizardPersonalDetails, WizardPlr, WizardPlrRecord, WizardPolicyAck, WizardSkillsRadar)
    for model in (EnrolmentUser, LearnerProfile, StaffUser, LoginAccount, LoginSession, Assessment, CohortGroupPool, CohortGroupAllocation,
                  CohortGroupAllocationEvent, ModuleConfigurationDraft, SuitabilityRplReport, SuitabilityRplReduction, *wizard_models):
        with db.cursor() as cursor:
            cursor.execute('SELECT to_regclass(%s)', [db.ops.quote_name(model._meta.db_table)])
            exists = cursor.fetchone()[0]
        if not exists:
            with db.schema_editor() as editor:
                editor.create_model(model)
    # Cohort and group have reciprocal foreign keys. Defer their FK DDL until
    # both relations exist, as the ordinary catalogue migration does.
    with db.schema_editor() as editor:
        for model in (CatalogProgramme, CatalogCohort, CatalogGroup, CatalogKsb, CatalogModule, CatalogModuleRevision, CatalogDelivery):
            with db.cursor() as cursor:
                cursor.execute('SELECT to_regclass(%s)', [db.ops.quote_name(model._meta.db_table)])
                exists = cursor.fetchone()[0]
            if not exists:
                editor.create_model(model)
    # Empty table fixtures for the portions of the handoff contract outside
    # this check's learner + login scenario. Never replace existing tables.
    with db.cursor() as cursor:
        cursor.execute((ROOT / 'database/wizard-answer-revisions.sql').read_text())
        cursor.execute((ROOT / 'database/enrolment-document-issues.sql').read_text())
    document_tables.ensure_enrolment_documents_table()
    with db.cursor() as cursor:
        for table in handoff.DOCUMENTS:
            cursor.execute(f'CREATE TABLE IF NOT EXISTS enrolment."{table}" ("Learner_id" bigint)')
        cursor.execute('CREATE TABLE IF NOT EXISTS enrolment."Employers" (id bigint)')
        for table, column in (
            ('learner_training_plan_modules', 'learner_id'),
            ('learner_training_plan_weeks', 'plan_module_id'),
            ('learner_training_plan_components', 'plan_week_id'),
            ('learner_free_courses', 'learner_id'), ('learner_ksb_assignments', 'learner_id'),
            ('coach_calendar_event', 'learner_id'),
        ):
            cursor.execute(f'CREATE TABLE IF NOT EXISTS "Learner"."{table}" (id bigint, "{column}" bigint)')

    actor = SimpleNamespace(pk=901, id=901, role='admin', is_active=True, subject_type='staff')
    source = EnrolmentUser.all_learners.create(username='Synthetic Workflow', email='workflow@example.invalid',
                                               learner_type='apprenticeship', programme_status='Onboarding')
    account = LoginAccount.objects.create(subject_type='learner', subject_id=source.pk, role='learner',
                                           email=source.email)
    context = {'key': 'a' * 64}
    report = SuitabilityRplReport.objects.create(learner_kind='apprenticeship', learner_id=source.pk,
                                                 context_key=context['key'], report_reference=str(uuid4()))
    assessment = Assessment.objects.create(learner_kind='apprenticeship', learner_id=source.pk,
                                           configuration_version=1, configuration={}, pathway='marketing',
                                           review={'trainingPlanApproval': {'status': 'approved', 'reportId': str(report.pk)}})
    pool = CohortGroupPool.objects.create(programme_id='synthetic-check', cohort_id=str(uuid4()))
    allocation = CohortGroupAllocation.objects.create(
        pool=pool, learner_id=source.pk, learner_kind='apprenticeship', managed_by_auto_allocation=True,
        group_name='Synthetic group', group_id='synthetic', seat=1, academic_ids=[], offerings=[],
        configuration_version=1, selection_revision=1)

    class Checks(unittest.TestCase):
        def test_issued_documents_authenticated_signing_race_and_provenance(self):
            import fitz
            from django.db import IntegrityError
            from PIL import Image, ImageDraw

            staff = StaffUser.objects.create(username='Synthetic Member of Staff', access='enrolment')
            officer = LoginAccount.objects.create(subject_type='staff', subject_id=staff.pk, role='staff',
                                                  email='synthetic.staff@example.invalid')
            outsider = LoginAccount.objects.create(subject_type='learner', subject_id=source.pk + 1, role='learner',
                                                   email='synthetic.other@example.invalid')
            base = f'/enrolment_api/documents/apprenticeship/{source.pk}/'
            collection = base + 'issues/'
            csrf = 'a' * 32
            session_ids = []

            def client_for(identity):
                token, session, _ = issue_session(identity)
                session_ids.append(session.pk)
                client = Client(enforce_csrf_checks=True)
                client.cookies[COOKIE_NAME] = token
                client.cookies[settings.CSRF_COOKIE_NAME] = csrf
                return client

            self.addCleanup(lambda: StaffUser.objects.filter(pk=staff.pk).delete())
            self.addCleanup(lambda: LoginAccount.objects.filter(pk__in=[officer.pk, outsider.pk]).delete())
            self.addCleanup(lambda: LoginSession.objects.filter(pk__in=session_ids).delete())
            self.addCleanup(lambda: _cleanup_legacy())

            def _cleanup_legacy():
                with connections['enrolment'].cursor() as cursor:
                    cursor.execute('DELETE FROM enrolment."Enrolment_Documents" WHERE "Learner_id"=%s', [source.pk])

            staff_client, learner_client, outsider_client = map(client_for, (officer, account, outsider))
            with fitz.open() as pdf:
                pdf.new_page().insert_text((72, 80), 'Synthetic agreement')
                original = pdf.tobytes()
            png = BytesIO()
            mark = Image.new('RGB', (80, 35), 'white')
            ImageDraw.Draw(mark).line((10, 12, 65, 25), fill='black', width=3)
            mark.save(png, format='PNG')
            signature = 'data:image/png;base64,' + base64.b64encode(png.getvalue()).decode()
            storage = {}
            race = Barrier(2)
            pids = set()

            def upload(stream, container, blob, content_type, *, overwrite):
                self.assertFalse(overwrite)
                self.assertFalse(connections['enrolment'].in_atomic_block)
                self.assertEqual(content_type, 'application/pdf')
                self.assertNotIn((container, blob), storage)
                storage[container, blob] = stream.read()

            def download(container, blob, max_bytes):
                data = storage[container, blob]
                self.assertLessEqual(len(data), max_bytes)
                return data

            def form(**extra):
                return {'file': SimpleUploadedFile('Synthetic.pdf', original, 'application/pdf'),
                        'doc_type': 'apprenticeship-agreement', **extra}

            def post(client, path, body):
                return client.post(path, body, content_type='application/json', HTTP_X_CSRFTOKEN=csrf)

            with (
                override_settings(ENROLMENT_IMMUTABLE_DOCUMENT_ISSUANCE=True),
                patch.object(document_issues, 'azure_configured', return_value=True),
                patch.object(document_issues, 'upload_blob', side_effect=upload),
                patch.object(document_issues, 'download_blob_bytes', side_effect=download),
                patch.object(document_issues, 'delete_blob', side_effect=lambda c, b: storage.pop((c, b))),
                patch.object(documents, 'azure_configured', return_value=True),
                patch.object(documents, 'upload_blob', side_effect=upload),
                patch.object(documents, 'blob_url', side_effect=lambda c, b: f'/synthetic/{b}'),
                patch.object(documents, '_record_document'),
            ):
                self.assertEqual(Client().get(collection).status_code, 401)
                with override_settings(ENROLMENT_IMMUTABLE_DOCUMENT_ISSUANCE=False):
                    self.assertEqual(staff_client.post(collection, form(), HTTP_X_CSRFTOKEN=csrf).status_code, 503)
                    self.assertEqual(staff_client.get(collection).json()['results'], [])
                self.assertEqual(staff_client.post(collection, form()).status_code, 403)
                self.assertEqual(learner_client.post(collection, form(), HTTP_X_CSRFTOKEN=csrf).status_code, 403)
                self.assertEqual(outsider_client.get(collection).status_code, 404)
                issued = staff_client.post(collection, form(), HTTP_X_CSRFTOKEN=csrf)
                self.assertEqual(issued.status_code, 201, issued.content)
                record = issued.json()
                detail = collection + record['id'] + '/'
                self.assertEqual(record['contentSha256'], hashlib.sha256(original).hexdigest())
                self.assertEqual(len(learner_client.get(collection).json()['results']), 1)
                unsigned = learner_client.get(record['unsignedUrl'])
                self.assertEqual(b''.join(unsigned.streaming_content), original)
                self.assertIn('no-store', unsigned['Cache-Control'])
                legacy = staff_client.post(base, form(signed='true', source='external-original')).json()
                self.assertTrue(legacy['signed'])
                self.assertEqual(legacy['signatureVerification'], 'unverified')
                self.assertEqual(staff_client.get(base).json()['results'][0]['source'], 'external-original')
                for identifier in (record['id'], legacy['id']):
                    self.assertEqual(staff_client.post(base + identifier + '/file/', form()).status_code, 404)
                    self.assertEqual(post(staff_client, base + identifier + '/sign/', {'name': 'Synthetic',
                                                                                      'signature': signature}).status_code, 404)
                body = {'action': 'sign', 'party': 'employer', 'name': 'Synthetic signer', 'signature': signature,
                        'contentSha256': record['contentSha256'], 'expectedRevision': 0}
                self.assertEqual(post(learner_client, detail, body).status_code, 403)
                self.assertEqual(post(staff_client, detail, {**body, 'contentSha256': '0' * 64}).status_code, 409)
                self.assertEqual(post(staff_client, detail, {**body, 'signature': 'invalid'}).status_code, 400)
                renderer = document_issues._render

                def render_for_race(*args):
                    with connections['enrolment'].cursor() as cursor:
                        cursor.execute('SELECT pg_backend_pid()')
                        pids.add(cursor.fetchone()[0])
                    race.wait(timeout=5)
                    return renderer(*args)

                clients = ((staff_client, 'employer'), (learner_client, 'learner'))

                def attempt(pair):
                    client, party = pair
                    try:
                        return post(client, detail, {**body, 'party': party}).status_code
                    finally:
                        connections.close_all()

                with patch.object(document_issues, '_render', side_effect=render_for_race):
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        statuses = list(pool.map(attempt, clients))
                self.assertEqual(len(pids), 2)
                self.assertEqual(sorted(statuses), [200, 409])
                self.assertEqual(len(storage), 3)  # original, external original, and the winning derivative
                loser, party = clients[statuses.index(409)]
                retry = {**body, 'party': party, 'expectedRevision': 1}
                with patch.object(document_issues, 'upload_blob', side_effect=OSError('synthetic storage outage')):
                    self.assertEqual(post(loser, detail, retry).status_code, 502)
                self.assertEqual(staff_client.get(detail).json()['revision'], 1)
                completed = post(loser, detail, retry).json()
                self.assertTrue(completed['signed'])
                artifact = staff_client.get(completed['signedUrl'])
                derivative = b''.join(artifact.streaming_content)
                self.assertEqual(hashlib.sha256(derivative).hexdigest(), completed['signedSha256'])
                with fitz.open(stream=derivative, filetype='pdf') as signed_pdf:
                    self.assertEqual(len(signed_pdf), 2)
                    self.assertIn('Synthetic agreement', signed_pdf[0].get_text())
                    self.assertIn(record['contentSha256'], signed_pdf[1].get_text())
                withdrawn = post(loser, detail, {**retry, 'expectedRevision': 2, 'action': 'withdraw'}).json()
                self.assertFalse(withdrawn['signed'])
                self.assertEqual(len(withdrawn['parties']), 1)
                self.assertEqual(learner_client.get(completed['signedUrl']).status_code, 404)
                archived = staff_client.get(completed['signedUrl'])
                self.assertEqual(b''.join(archived.streaming_content), derivative)
                with override_settings(ENROLMENT_IMMUTABLE_DOCUMENT_ISSUANCE=False):
                    self.assertEqual(staff_client.get(detail).json()['revision'], 3)
                    historical = staff_client.get(completed['signedUrl'])
                    self.assertEqual(b''.join(historical.streaming_content), derivative)
                with connections['enrolment'].cursor() as cursor:
                    cursor.execute('''SELECT revision, action, completed FROM enrolment."Document_Issue_Events"
                        WHERE issue_id=%s ORDER BY revision''', [record['id']])
                    self.assertEqual(cursor.fetchall(), [(1, 'sign', False), (2, 'sign', True), (3, 'withdraw', False)])
                    with self.assertRaises(IntegrityError), transaction.atomic(using='enrolment'):
                        cursor.execute('UPDATE enrolment."Document_Issues" SET filename=%s WHERE id=%s',
                                       ['changed.pdf', record['id']])
                    with self.assertRaises(IntegrityError), transaction.atomic(using='enrolment'):
                        cursor.execute('DELETE FROM enrolment."Document_Issue_Events" WHERE issue_id=%s', [record['id']])
                with patch.object(document_issues, 'download_blob_bytes', return_value=b'other content'):
                    self.assertEqual(staff_client.get(record['unsignedUrl']).status_code, 502)
                from django.core.management import call_command
                from enrolment_api.management.commands import check_document_issue_blobs as inventory

                old = timezone.now() - timedelta(days=10)
                blobs = [SimpleNamespace(name=name, last_modified=old) for _, name in storage if name.startswith('issued-v1/')]
                blobs.append(SimpleNamespace(name=f'issued-v1/{uuid4()}/unsigned.pdf', last_modified=old))
                blobs.append(SimpleNamespace(name=f'issued-v1/{uuid4()}/unsigned.pdf', last_modified=timezone.now()))

                class PageIterator:
                    continuation_token = None

                    def __next__(self):
                        return iter(blobs)

                with patch.object(inventory, 'azure_configured', return_value=True), \
                        patch.object(inventory, '_service_client') as service:
                    listing = service.return_value.get_container_client.return_value.list_blobs
                    listing.return_value.by_page.return_value = PageIterator()
                    output = StringIO()
                    call_command('check_document_issue_blobs', min_age_hours=168, stdout=output)
                    self.assertIn('Unreferenced candidates: 1', output.getvalue())
                    self.assertNotIn(record['id'], output.getvalue())

        def test_aptem_freshness_reports_counts_without_identifiers(self):
            from django.core.management import call_command

            # The command uses the enrolment connection, so its read sees the
            # synthetic rows in this rollback-only transaction.
            with transaction.atomic(using='enrolment'), connections['enrolment'].cursor() as cursor:
                cursor.execute('UPDATE enrolment."Created_users" SET aptem_id=%s WHERE id=%s',
                               ['000987654', source.pk])
                output = StringIO()
                call_command('check_aptem_reference', max_age_hours=24, stdout=output)
                self.assertIn('Linked IDs: 1, missing: 1, stale: 0', output.getvalue())
                cursor.execute('''INSERT INTO enrollment_reference.aptem_status ("ID", "Program-Status", refreshed_at)
                    VALUES (987654, 'Withdrawn', now() - interval '2 days')''')
                output = StringIO()
                call_command('check_aptem_reference', max_age_hours=24, stdout=output)
                self.assertIn('Linked IDs: 1, missing: 0, stale: 1', output.getvalue())
                self.assertNotIn('987654', output.getvalue())
                transaction.set_rollback(True, using='enrolment')

        def test_aptem_incomplete_refresh_preserves_withdrawal_and_age(self):
            from refresh_aptem_reference import known_statuses, update_reference

            with transaction.atomic(using='enrolment'), connections['enrolment'].cursor() as cursor:
                cursor.execute('''INSERT INTO enrollment_reference.aptem_status ("ID", "Program-Status", refreshed_at)
                    VALUES (987654, 'Withdrawn', now() - interval '2 days') RETURNING refreshed_at''')
                previous = cursor.fetchone()[0]
                update_reference(cursor, known_statuses([(987654, '  '), (987655, 'Active'), (987654, None)]))
                with self.assertRaises(RuntimeError):
                    known_statuses([(987654, 'Withdrawn'), (987654, 'Active')])
                cursor.execute('SELECT "Program-Status", refreshed_at FROM enrollment_reference.aptem_status WHERE "ID"=987654')
                self.assertEqual(cursor.fetchone(), ('Withdrawn', previous))
                update_reference(cursor, known_statuses([(987654, 'Active')]))
                cursor.execute('SELECT "Program-Status", refreshed_at FROM enrollment_reference.aptem_status WHERE "ID"=987654')
                status, refreshed_at = cursor.fetchone()
                self.assertEqual(status, 'Active')
                self.assertGreater(refreshed_at, previous)
                transaction.set_rollback(True, using='enrolment')

        def test_canonical_uln_contenders_use_one_advisory_lock(self):
            from enrolment_api.plr_uln import UlnAssignmentError
            from enrolment_api.plr_uln_storage import read_uln, write_uln

            alias, kind = 'enrolment', 'apprenticeship'
            connection = connections[alias]
            with connection.cursor() as cursor:
                cursor.execute('''SELECT EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_schema='enrolment' AND table_name='Created_users' AND column_name='ULN')''')
                if not cursor.fetchone()[0]:
                    cursor.execute((ROOT / 'backend/sql/uln_created_users/01_expand.sql').read_text())
            learners = [EnrolmentUser.all_learners.create(username='Synthetic ULN contender',
                                                          email=f'uln-{index}@example.invalid', learner_type=kind).pk
                        for index in range(2)]
            uln = '9876543210'
            second_pid = []
            second_ready = Event()

            def challenge():
                try:
                    with connections[alias].cursor() as cursor:
                        cursor.execute('SELECT pg_backend_pid()')
                        second_pid.append(cursor.fetchone()[0])
                    second_ready.set()
                    with self.assertRaises(UlnAssignmentError):
                        write_uln(kind, learners[1], uln)
                finally:
                    connections.close_all()

            try:
                with override_settings(ENROLMENT_ULN_STORAGE='created_users'), ThreadPoolExecutor(max_workers=1) as worker:
                    with transaction.atomic(using=alias), connection.cursor() as cursor:
                        cursor.execute('SELECT pg_backend_pid()')
                        first_pid = cursor.fetchone()[0]
                        write_uln(kind, learners[0], uln)
                        pending = worker.submit(challenge)
                        self.assertTrue(second_ready.wait(4))
                        self.assertNotEqual(first_pid, second_pid[0])
                        with verified_connection(config) as monitor:
                            monitor.autocommit = True
                            deadline = time.monotonic() + 3
                            while time.monotonic() < deadline:
                                waiters = monitor.execute('SELECT pg_blocking_pids(%s)', second_pid).fetchone()[0]
                                if first_pid in waiters:
                                    break
                                time.sleep(.01)
                            else:
                                self.fail('Duplicate ULN writer did not wait for the canonical claim.')
                    pending.result(timeout=8)
                    self.assertEqual([read_uln(kind, learner_id) for learner_id in learners], [uln, ''])
                    self.assertEqual(WizardPlr.objects.filter(learner_id__in=learners, uln=uln).count(), 1)
            finally:
                with connection.cursor() as cursor:
                    cursor.execute('DELETE FROM enrolment."Wizard_Plr" WHERE "Learner_id"=ANY(%s)', [learners])
                    cursor.execute('DELETE FROM enrolment."Created_users" WHERE id=ANY(%s)', [learners])

        def test_guest_capacity_queries_are_batched_across_groups(self):
            from django.test.utils import CaptureQueriesContext
            from programme_suitability.approved_plan import guest_members, guest_reservations

            groups = [str(uuid4()) for _ in range(3)]
            with transaction.atomic(using='default'):
                report.source_versions = {'planApplication': {'reservations': [
                    {'groupId': group, 'deliveryId': f'example-{index}'} for index, group in enumerate(groups)
                ]}}
                report.save(update_fields=['source_versions'])
                with CaptureQueriesContext(db) as repeated:
                    original = {group: guest_members(group) for group in groups}
                with CaptureQueriesContext(db) as batched:
                    result = guest_reservations(groups)
                self.assertEqual(result, original)
                self.assertEqual(result[groups[0]], {'example-0': {source.pk}})
                self.assertEqual(len(repeated), 6)
                self.assertEqual(len(batched), 2)
                transaction.set_rollback(True, using='default')

        def test_review_mail_claim_releases_lock_and_preserves_a_new_review(self):
            from programme_suitability import notifications

            row = Assessment.objects.create(learner_id=source.pk + 1_000_000, learner_kind='apprenticeship',
                                             pathway='marketing', configuration_version=1, revision=5,
                                             configuration={'programmes': [{'id': 'synthetic', 'title': 'Programme', 'level': 4}]},
                                             review={'notificationStatus': 'PENDING_DELIVERY',
                                                     'recommendedProgramme': 'synthetic', 'reason': 'Synthetic review'})
            send_started, accept_send = Event(), Event()

            def send(**message):
                self.assertFalse(connections['default'].in_atomic_block)
                self.assertEqual(message['to'], 'synthetic-mail@example.invalid')
                send_started.set()
                self.assertTrue(accept_send.wait(5))
                return True, 'accepted'

            def deliver():
                try:
                    notifications.deliver_review_notification(row.pk, 5)
                finally:
                    connections.close_all()

            try:
                with (patch.object(notifications, 'learner_email', return_value='synthetic-mail@example.invalid'),
                      patch.object(notifications.email_azure, 'send_mail', side_effect=send) as provider,
                      ThreadPoolExecutor(max_workers=1) as worker):
                    completion = worker.submit(deliver)
                    try:
                        self.assertTrue(send_started.wait(5))
                        notifications.deliver_review_notification(row.pk, 5)
                        with transaction.atomic():
                            latest = Assessment.objects.select_for_update(nowait=True).get(pk=row.pk)
                            self.assertEqual(latest.review['notificationStatus'], 'DELIVERING')
                            latest.revision = 6
                            latest.review = {'notificationStatus': 'AVAILABLE_IN_ASSESSMENT', 'reason': 'New review'}
                            latest.save(update_fields=['revision', 'review'])
                    finally:
                        accept_send.set()
                    completion.result(timeout=8)
                    provider.assert_called_once()
                row.refresh_from_db()
                self.assertEqual(row.revision, 6)
                self.assertEqual(row.review, {'notificationStatus': 'AVAILABLE_IN_ASSESSMENT', 'reason': 'New review'})
            finally:
                row.delete()

        def test_radar_resave_reduces_queries_and_keeps_per_answer_audit_history(self):
            from django.db.models.signals import post_save, pre_save
            from django.test.utils import CaptureQueriesContext
            from enrolment_api import wizard_steps

            alias = 'enrolment'
            using = connections[alias]
            scope = {'learner_kind': 'apprenticeship', 'learner_id': source.pk}
            draft = {'skillsRadar': {'standardId': 'synthetic-standard', 'assessments': {
                f'K{i}': {'level': 'champion', 'note': 'Synthetic note', 'evidenceFiles': ['synthetic evidence']}
                for i in range(71)
            }}}

            with transaction.atomic(using=alias):
                self.assertTrue(post_save.has_listeners(WizardKsbAssessment))
                wizard_steps.project_draft('apprenticeship', source.pk, draft)
                rows = WizardKsbAssessment.objects.filter(**scope)
                fields = ('pk', 'ksb_id', 'level', 'score', 'note', 'evidence_files', 'created_at')
                expected = list(rows.order_by('pk').values_list(*fields))
                def resave():
                    started = time.perf_counter()
                    with (patch('system_audit.writes.record_table_rows') as audit, CaptureQueriesContext(using) as queries):
                        wizard_steps.project_draft('apprenticeship', source.pk, draft)
                    elapsed = (time.perf_counter() - started) * 1000
                    calls = [call for call in audit.call_args_list if call.args[0] == WizardKsbAssessment._meta.db_table]
                    return calls, len(queries), elapsed

                with patch.object(wizard_steps, '_locked_ksb_assessments', return_value={}):
                    previous, previous_queries, previous_ms = resave()
                before_update = rows.order_by('pk').first().updated_at
                signals = []

                def before_save(sender, instance, update_fields, **kwargs):
                    signals.append((instance.pk, frozenset(update_fields)))

                pre_save.connect(before_save, sender=WizardKsbAssessment)
                try:
                    audit_calls, queries, elapsed = resave()
                finally:
                    pre_save.disconnect(before_save, sender=WizardKsbAssessment)
                self.assertEqual(list(rows.order_by('pk').values_list(*fields)), expected)
                self.assertEqual(len(expected), 71)
                self.assertTrue(all(row[2:4] == ('champion', 9) for row in expected))
                self.assertEqual(audit_calls, previous)
                self.assertEqual(len(audit_calls), len(expected))
                self.assertEqual(len(signals), len(expected))
                self.assertTrue(all({'created_at', 'updated_at', 'score'} <= fields for _, fields in signals))
                self.assertGreater(rows.order_by('pk').first().updated_at, before_update)
                self.assertTrue(all(call.kwargs['before_rows'][0]['score'] == 9 for call in audit_calls))
                self.assertLess(queries, previous_queries)
                print(f'KSB resave (71 answers, audit sink mocked): {previous_queries} to {queries} SQL statements, '
                      f'{previous_ms:.2f} to {elapsed:.2f} ms for one sample.')

                changes = {'skillsRadar': {'standardId': 'synthetic-standard', 'assessments': {
                    'K0': {'level': 'never'}, 'K71': {'level': 'expert'},
                }}}
                with self.assertRaisesRegex(RuntimeError, 'synthetic rollback'), transaction.atomic(using=alias):
                    wizard_steps.project_draft('apprenticeship', source.pk, changes)
                    self.assertEqual(rows.get(ksb_id='K0').pk, expected[0][0])
                    self.assertEqual(set(rows.values_list('ksb_id', 'level')), {('K0', 'never'), ('K71', 'expert')})
                    raise RuntimeError('synthetic rollback')
                self.assertEqual(list(rows.order_by('pk').values_list(*fields)), expected)
                transaction.set_rollback(True, using=alias)

        def test_ksb_commit_persists_exact_audit_history(self):
            from curriculum_api import versioning
            from enrolment_api.wizard_steps import project_draft

            scope = {'learner_kind': 'apprenticeship', 'learner_id': source.pk}
            answers = {'K1': {'level': 'champion', 'note': 'Initial A'},
                       'K2': {'level': 'expert', 'note': 'Initial B'}}
            identifiers = set()
            radar_ids = set()
            alias = 'enrolment'

            def saved(values):
                # Mirror the production request-scoped audit buffer.
                with transaction.atomic(using=alias):
                    project_draft(scope['learner_kind'], source.pk, {'skillsRadar': {'assessments': values}})
                    identifiers.update(str(value) for value in WizardKsbAssessment.objects.filter(**scope).values_list('pk', flat=True))
                    radar_ids.update(str(value) for value in WizardSkillsRadar.objects.filter(**scope).values_list('pk', flat=True))

            def history():
                with db.cursor() as cursor:
                    cursor.execute('''SELECT entity_id, action, snapshot, changed_fields, actor_email
                        FROM curriculum.record_revisions
                        WHERE entity_type='wizard_ksb_assessment' AND entity_id=ANY(%s)
                        ORDER BY id''', [list(identifiers)])
                    records = cursor.fetchall()
                    self.assertTrue(all(email == account.email for _, _, _, _, email in records))
                    return [(identity, action, versioning.as_dict(snapshot), versioning.as_list(changed))
                            for identity, action, snapshot, changed, _ in records]

            with patch.object(versioning.schema_gate, 'runtime_bootstrap_allowed', return_value=True):
                self.assertTrue(versioning.provision_history_tables())
            versioning.discard_pending()
            versioning.set_actor(account)
            try:
                saved(answers)
                created = history()
                self.assertEqual({(action, data['ksb_id'], data['score']) for _, action, data, _ in created},
                                 {('created', 'K1', 9), ('created', 'K2', 7)})
                saved(answers)
                self.assertEqual(history(), created)
                saved({'K1': {'level': 'champion', 'note': 'Edited A'}})
                revisions = history()
                created_ids = {data['ksb_id']: identity for identity, _, data, _ in created}
                self.assertEqual({(action, identity) for identity, action, _, _ in revisions[len(created):]},
                                 {('updated', created_ids['K1']), ('deleted', created_ids['K2'])})
                edited = next(fields for _, action, _, fields in revisions if action == 'updated')
                self.assertEqual([item['field'] for item in edited], ['note'])
                with transaction.atomic(using=alias):
                    saved({'K1': {'level': 'never', 'note': 'Rolled back'},
                           'K3': {'level': 'expert'}})
                    transaction.set_rollback(True, using=alias)
                self.assertEqual(history(), revisions)
                self.assertEqual(list(WizardKsbAssessment.objects.filter(**scope).values_list('ksb_id', 'score', 'note')),
                                 [('K1', 9, 'Edited A')])
            finally:
                versioning.set_actor(None)
                versioning.discard_pending()
                with connections[alias].cursor() as cursor:
                    cursor.execute('DELETE FROM enrolment."Wizard_Ksb_Assessments" WHERE "Learner_id"=%s', [source.pk])
                    cursor.execute('DELETE FROM enrolment."Wizard_Skills_Radar" WHERE "Learner_id"=%s', [source.pk])
                with db.cursor() as cursor:
                    cursor.execute('DELETE FROM curriculum.record_revisions WHERE entity_type=%s AND entity_id=ANY(%s)',
                                   ['wizard_ksb_assessment', list(identifiers)])
                    cursor.execute('DELETE FROM curriculum.record_revisions WHERE entity_type=%s AND entity_id=ANY(%s)',
                                   ['wizard_skills_radar', list(radar_ids)])

        def test_wizard_concurrent_writes_and_receipt_are_atomic(self):
            from django.db import DatabaseError
            from django.test import override_settings
            barrier = Barrier(2)
            scope = {'learner_kind': 'apprenticeship', 'learner_id': source.pk}
            operations = [
                {'answers': {'marker': label}, 'draft': {'policies': {'acknowledged': {'test': True}},
                                                         'ilrDetails': {'jobTitle': label},
                                                         'skillsRadar': {'assessments': {'K1': {'level': 'expert', 'note': label}}}},
                 'expectedAnswersRevision': '0', 'mutationId': str(uuid4())}
                for label in ('staff', 'learner')
            ]

            def save(index, body):
                request = RequestFactory().put('/', json.dumps(body), content_type='application/json')
                if index == 0:
                    request.user = SimpleNamespace(pk=92, is_authenticated=True, is_superuser=True)
                else:
                    request.login_account = account
                return extended_ilr.extended_ilr(request, kind='apprenticeship', learner_id=source.pk)

            def compete(index):
                try:
                    barrier.wait(timeout=4)
                    return save(index, operations[index]).status_code
                finally:
                    connections.close_all()

            with (
                override_settings(ENROLMENT_ANSWER_REVISION_MODE='required'),
                patch('enrolment_api.eligibility_prefill.add_defaults'),
                patch('enrolment_api.skills_radar.service.published', return_value=(None, {})),
            ):
                with ThreadPoolExecutor(max_workers=2) as worker:
                    statuses = list(worker.map(compete, range(2)))
                self.assertEqual(sorted(statuses), [200, 409])
                winner = statuses.index(200)
                self.assertEqual(ExtendedIlr.objects.get(**scope).answers, operations[winner]['answers'])
                self.assertEqual(WizardPolicyAck.objects.filter(**scope).count(), 1)
                self.assertTrue(WizardPolicyAck.objects.get(**scope).acknowledged)
                self.assertEqual(WizardIlrLearnerDetails.objects.get(**scope).job_title,
                                 operations[winner]['draft']['ilrDetails']['jobTitle'])
                original_radar = WizardKsbAssessment.objects.get(**scope, ksb_id='K1')
                self.assertEqual((original_radar.level, original_radar.note),
                                 ('expert', operations[winner]['answers']['marker']))
                replay = save(winner, operations[winner])
                self.assertEqual(replay.status_code, 200)
                self.assertEqual(json.loads(replay.content)['meta']['answersRevision'], '1')
                next_body = {**operations[winner], 'mutationId': str(uuid4()), 'expectedAnswersRevision': '1',
                             'answers': {'marker': 'rollback'}, 'draft': {'policies': {'acknowledged': {'test': False}},
                                                                          'ilrDetails': {'jobTitle': 'Changed'},
                                                                          'skillsRadar': {'assessments': {
                                                                              'K1': {'level': 'never', 'note': 'Changed'}}}}}
                with patch.object(extended_ilr, 'project_custom_fields', side_effect=DatabaseError('Synthetic projection failure')):
                    self.assertEqual(save(winner, next_body).status_code, 503)
                self.assertEqual(ExtendedIlr.objects.get(**scope).answers, operations[winner]['answers'])
                self.assertTrue(WizardPolicyAck.objects.get(**scope).acknowledged)
                self.assertEqual(WizardIlrLearnerDetails.objects.get(**scope).job_title,
                                 operations[winner]['draft']['ilrDetails']['jobTitle'])
                self.assertEqual(extended_ilr.answer_revisions.current('apprenticeship', source.pk), '1')
                self.assertEqual(WizardKsbAssessment.objects.get(pk=original_radar.pk).note, original_radar.note)
                self.assertEqual(save(winner, next_body).status_code, 200)
                original_radar.refresh_from_db()
                self.assertEqual((original_radar.level, original_radar.note), ('never', 'Changed'))
                self.assertFalse(WizardPolicyAck.objects.get(**scope).acknowledged)
                self.assertEqual(save(winner, operations[winner]).status_code, 409)
                self.assertEqual(save(winner, {'answers': {}}).status_code, 409)
                from django.core.management import call_command

                with connections['enrolment'].cursor() as cursor:
                    cursor.execute('''UPDATE enrolment."Wizard_Answer_Mutations"
                        SET accepted_at=now() - interval '8 days' WHERE learner_id=%s AND mutation_id=%s''',
                                   [source.pk, next_body['mutationId']])
                self.assertEqual(save(winner, next_body).status_code, 409)
                output = StringIO()
                call_command('prune_wizard_answer_receipts', batch_size=1, stdout=output)
                self.assertIn('1 expired receipts eligible', output.getvalue())
                call_command('prune_wizard_answer_receipts', apply=True, batch_size=1, stdout=output)
                self.assertIn('Removed 1 expired receipts', output.getvalue())
                self.assertEqual(save(winner, next_body).status_code, 409)
                self.assertEqual(extended_ilr.answer_revisions.current('apprenticeship', source.pk), '2')
                with override_settings(ENROLMENT_ANSWER_REVISION_MODE='compatible'):
                    legacy = save(winner, {'answers': {'legacy': True}})
                    self.assertEqual(legacy.status_code, 200)
                    self.assertEqual(json.loads(legacy.content)['meta']['answersRevision'], '3')

        def test_wizard_revision_rollout_keeps_legacy_clients_compatible_until_required(self):
            learner = EnrolmentUser.all_learners.create(username='Synthetic Rollout', email='rollout@example.invalid',
                                                       learner_type='apprenticeship', programme_status='Onboarding')
            try:
                view = extended_ilr.extended_ilr
                legacy = {'answers': {'rollout': True}}
                author = SimpleNamespace(pk=92, is_authenticated=True, is_superuser=True)

                def save(mode, body):
                    request = RequestFactory().put('/', json.dumps(body), content_type='application/json')
                    request.user = author
                    with override_settings(ENROLMENT_ANSWER_REVISION_MODE=mode):
                        return view(request, kind='apprenticeship', learner_id=learner.pk)

                with patch('enrolment_api.eligibility_prefill.add_defaults'):
                    original = save('off', legacy)
                    self.assertEqual(original.status_code, 200)
                    self.assertNotIn('answersRevision', json.loads(original.content)['meta'])
                    compatible = save('compatible', legacy)
                    self.assertEqual(compatible.status_code, 200)
                    self.assertEqual(json.loads(compatible.content)['meta']['answersRevision'], '1')
                    self.assertEqual(save('required', legacy).status_code, 409)
                    self.assertEqual(save('required', {**legacy, 'expectedAnswersRevision': '1',
                                                        'mutationId': str(uuid4())}).status_code, 200)
            finally:
                with connections['enrolment'].cursor() as cursor:
                    cursor.execute('DELETE FROM enrolment."Extended_ILR" WHERE "Learner_id"=%s', [learner.pk])
                    for table in ('Wizard_Answer_Mutations', 'Wizard_Answer_Revisions'):
                        cursor.execute(f'DELETE FROM enrolment."{table}" WHERE learner_id=%s', [learner.pk])
                    cursor.execute('DELETE FROM enrolment."Created_users" WHERE id=%s', [learner.pk])

        def test_wizard_finalisation_and_plr_import_share_the_answer_revision(self):
            from django.core import signing
            from enrolment_api import plr_pdf_import, wizard_layout
            from enrolment_api.tests_ilr_finalisation import DETAILS, PERSONAL

            kind, alias = 'apprenticeship', 'enrolment'
            with (override_settings(ENROLMENT_ANSWER_REVISION_MODE='required'),
                  patch('enrolment_api.eligibility_prefill.add_defaults'), transaction.atomic(using=alias)):
                learner = EnrolmentUser.all_learners.create(username='Synthetic Finalisation',
                                                            email='finalisation@example.invalid',
                                                            learner_type=kind, programme_status='Onboarding')
                actor_account = LoginAccount.objects.create(subject_type='learner', subject_id=learner.pk,
                                                            role='learner', email=learner.email)
                scope = {'learner_kind': kind, 'learner_id': learner.pk}
                with connections[alias].cursor() as cursor:
                    wizard_layout.ensure_layout_table(cursor)
                    cursor.execute('INSERT INTO enrolment."Wizard_Form_Layouts" ("Layout") VALUES (%s::jsonb) RETURNING id', ['{"steps":[]}'])
                    version = cursor.fetchone()[0]

                def save(body):
                    request = RequestFactory().put('/', json.dumps(body), content_type='application/json')
                    request.login_account = actor_account
                    return extended_ilr.extended_ilr(request, kind=kind, learner_id=learner.pk)

                signed_body = {'draft': {'personalDetails': PERSONAL, 'ilrDetails': DETAILS}, 'finalizeIlr': True,
                               'expectedAnswersRevision': '0', 'mutationId': str(uuid4()), 'layoutVersion': version,
                               'layoutToken': signing.dumps({'kind': kind, 'learnerId': learner.pk, 'version': version},
                                                            salt='enrolment.wizard-layout.learner-version')}
                self.assertEqual(save({**signed_body, 'layoutToken': 'invalid'}).status_code, 409)
                signed = save(signed_body)
                self.assertEqual(signed.status_code, 200, signed.content)
                snapshot = WizardIlrLearnerDetails.objects.get(**scope)
                self.assertEqual(snapshot.ilr_finalised_by, actor_account.pk)
                self.assertEqual(snapshot.ilr_signed_snapshot['ilrDetails']['employmentStatus'], DETAILS['employmentStatus'])
                self.assertEqual(json.loads(save(signed_body).content)['meta']['answersRevision'], '1')
                changed = {**signed_body, 'finalizeIlr': False, 'expectedAnswersRevision': '1', 'mutationId': str(uuid4()),
                           'draft': {'ilrDetails': {**DETAILS, 'employmentStartDate': '2024-03-12'}}}
                self.assertEqual(save(changed).status_code, 409)
                report = {'uln': '0123456789', 'records': [{'subject': 'Synthetic award'}]}
                preview = {'identityVerified': True, 'records': [{'subject': 'Synthetic award', 'credits': None}]}
                with patch.object(plr_pdf_import, 'build_preview', return_value=preview):
                    imported = plr_pdf_import.import_report(report, kind, learner.pk)
                self.assertEqual(imported['added'], 1)
                self.assertEqual(imported['plr']['uln'], '0123456789')
                self.assertEqual(extended_ilr.answer_revisions.current(kind, learner.pk), '2')
                stale = {'draft': {'policies': {'acknowledged': {'test': True}}}, 'expectedAnswersRevision': '1',
                         'mutationId': str(uuid4())}
                self.assertEqual(save(stale).status_code, 409)
                self.assertEqual(WizardPlrRecord.objects.get(**scope).subject, 'Synthetic award')
                self.assertEqual(WizardIlrLearnerDetails.objects.get(**scope).ilr_signed_snapshot, snapshot.ilr_signed_snapshot)
                transaction.set_rollback(True, using=alias)

        def test_ai_output_cannot_overwrite_a_concurrent_report_edit(self):
            request = RequestFactory().post('/', '{}', content_type='application/json')
            request.login_account = actor
            request._dont_enforce_csrf_checks = True

            def generate(row, draft_type):
                self.assertFalse(db.in_atomic_block)
                with verified_connection(config) as writer:
                    writer.execute('UPDATE suitability_rpl_reports SET final_summary=%s, revision=revision+1 WHERE id=%s',
                                   ['Concurrent approved edit', row.pk])
                return 'Discard this superseded draft.', {}

            with (
                patch.object(rpl_report, '_learner', return_value=source),
                patch.object(rpl_report, '_programme_assessment', return_value=assessment),
                patch.object(rpl_report, '_context', return_value=context),
                patch.object(rpl_report, 'generate_ai_justification', side_effect=generate),
            ):
                response = rpl_report.suitability_rpl_ai(request, 'apprenticeship', source.pk, 'suitability')
            self.assertEqual(response.status_code, 409)
            report.refresh_from_db()
            self.assertEqual(report.final_summary, 'Concurrent approved edit')
            self.assertEqual(report.suitability_justification, '')

        def test_ai_transport_timeout_leaves_report_unchanged(self):
            import httpx
            from openai import APITimeoutError

            request = RequestFactory().post('/', '{}', content_type='application/json')
            request.login_account = actor
            request._dont_enforce_csrf_checks = True
            before = SuitabilityRplReport.objects.get(pk=report.pk)
            with (
                patch.object(rpl_report, '_learner', return_value=source),
                patch.object(rpl_report, '_programme_assessment', return_value=assessment),
                patch.object(rpl_report, '_context', return_value=context),
                patch.object(rpl_report, 'generate_ai_justification',
                             side_effect=lambda *args: rpl_report._ai_completion('synthetic', None, {})),
                patch('openai.OpenAI') as provider,
            ):
                provider.return_value.chat.completions.create.side_effect = APITimeoutError(
                    request=httpx.Request('POST', 'https://synthetic.invalid'))
                response = rpl_report.suitability_rpl_ai(request, 'apprenticeship', source.pk, 'suitability')
            self.assertEqual(response.status_code, 503)
            self.assertEqual(provider.call_args.kwargs['max_retries'], 0)
            provider.return_value.close.assert_called_once()
            report.refresh_from_db()
            self.assertEqual(report.revision, before.revision)
            self.assertEqual(report.suitability_justification, before.suitability_justification)

        def test_ready_evidence_schema_uses_one_catalog_read_and_marks_after_commit(self):
            from django.test.utils import CaptureQueriesContext
            from learner_api import evidence_tables

            connection = connections['enrolment']
            evidence_tables.ensure_evidence_tables()
            with patch.object(evidence_tables, '_READY', False):
                with transaction.atomic(using='enrolment'):
                    evidence_tables.ensure_evidence_tables()
                    self.assertFalse(evidence_tables._READY)
                    transaction.set_rollback(True, using='enrolment')
                self.assertFalse(evidence_tables._READY)
                with CaptureQueriesContext(connection) as queries:
                    evidence_tables.ensure_evidence_tables()
                    evidence_tables.ensure_evidence_tables()
                self.assertEqual(len(queries), 1)
                self.assertIn('pg_attribute', queries[0]['sql'])
                self.assertTrue(evidence_tables._READY)

        def test_directory_pagination_keeps_the_legacy_response_and_counts(self):
            def get(params):
                request = RequestFactory().get('/', params)
                request.login_account = actor
                return enrolment_users(request)
            legacy = json.loads(get({}).content)
            self.assertEqual(set(legacy), {'count', 'results'})
            paged = get({'pageSize': '1', 'search': 'Synthetic Workflow', 'sort': '-name'})
            self.assertEqual(paged.status_code, 200)
            body = json.loads(paged.content)
            self.assertEqual(body['count'], 1)
            self.assertEqual(body['results'][0]['id'], str(source.pk))
            self.assertTrue(body['results'][0]['hasAccount'])
            self.assertFalse(body['hasMore'])
            self.assertEqual(get({'pageSize': '201'}).status_code, 400)

        def test_users_directory_facets_and_filtered_pages_match_legacy_rows(self):
            alias = 'enrolment'

            def get(params):
                request = RequestFactory().get('/', params)
                request.login_account = actor
                response = enrolment_users(request)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertIn('no-store', response['Cache-Control'])
                return json.loads(response.content)

            with transaction.atomic(using=alias), connections[alias].cursor() as cursor:
                apprentices, commercial = [EnrolmentUser.all_learners.create(
                    username=f'Synthetic boundary {index}', email=f'boundary{index}@example.invalid',
                    learner_type=kind, programme=' Diploma ', cohort=' Autumn ', group=' Evening ',
                    case_owner=' Synthetic owner ', programme_status='Active', status='FullUser',
                ) for index, kind in enumerate(('apprenticeship', 'commercial'))]
                cursor.execute('UPDATE enrolment."Created_users" SET aptem_id=%s WHERE id=%s', ['000912345', apprentices.pk])
                cursor.execute('''INSERT INTO enrollment_reference.aptem_status ("ID", "Program-Status")
                    VALUES (912345, ' Withdrawn ') ON CONFLICT ("ID") DO UPDATE SET "Program-Status"=EXCLUDED."Program-Status"''')
                cursor.execute('CREATE TABLE IF NOT EXISTS "Learner".attendance_preferences (learner_id bigint PRIMARY KEY, mode text)')
                cursor.execute('INSERT INTO "Learner".attendance_preferences (learner_id,mode) VALUES (%s,%s)', [apprentices.pk, 'lazy'])
                legacy = get({})['results']
                expected = [row for row in legacy if row['id'] in {str(apprentices.pk), str(commercial.pk)}]
                summary = get({'directory': 'facets'})
                self.assertEqual(summary['learners'], len(legacy))
                self.assertEqual(summary['active'], sum(row['programmeStatus'] == 'Active' for row in legacy))
                self.assertIn(['Diploma', 'Autumn', 'Evening'], summary['placements'])
                self.assertIn('Synthetic owner', summary['caseOwners'])
                params = {'directory': 'users', 'pageSize': 1, 'search': 'evENing', 'programme': 'diploma',
                          'cohort': ' AUTUMN ', 'groups': ['absent', 'evening'], 'caseOwner': 'Synthetic OWNER',
                          'name': 'BOUNDARY', 'email': 'example.invalid', 'statuses': ['FullUser'], 'type': 'User'}
                self.assertEqual(get({**params, 'sort': '-name'})['results'][0]['id'], str(commercial.pk))
                self.assertEqual(get({**params, 'sort': 'programme'})['results'][0]['id'], str(apprentices.pk))
                restricted = RequestFactory().get('/', params)
                restricted.login_account = account
                self.assertEqual(enrolment_users(restricted).status_code, 403)
                for index, (row, mode) in enumerate(zip(expected, ('lazy', 'live')), start=1):
                    page = get({**params, 'page': index})
                    self.assertEqual(page['total'], 2)
                    self.assertEqual(page['results'], [{**row, 'attendanceMode': mode}])
                self.assertEqual(get({**params, 'page': 3})['results'], [])
                self.assertEqual(get({**params, 'summary': 'active'})['results'][0]['id'], str(commercial.pk))
                self.assertEqual(get({**params, 'attendanceMode': 'lazy', 'programmeStatus': 'Withdrawn'})['results'][0]['id'], str(apprentices.pk))
                self.assertEqual(get({**params, 'attendanceMode': 'live'})['results'][0]['id'], str(commercial.pk))
                self.assertEqual(get({**params, 'summary': 'employers'})['total'], 0)
                transaction.set_rollback(True, using=alias)

        def test_handoff_keeps_matching_learner_and_login_during_an_edit(self):
            def interleave(execute, sql, params, many, context):
                result = execute(sql, params, many, context)
                if 'SELECT row_to_json' in sql and '"Created_users"' in sql:
                    with verified_connection(config) as writer:
                        writer.execute('UPDATE enrolment."Created_users" SET "Email"=%s WHERE id=%s',
                                       ['edited@example.invalid', source.pk])
                        writer.execute('UPDATE login."Login_accounts" SET "Email"=%s WHERE id=%s',
                                       ['edited@example.invalid', account.pk])
                return result
            try:
                with connections['enrolment'].execute_wrapper(interleave):
                    payload = handoff.snapshot(source.pk)
                self.assertEqual(payload['rows']['enrolment.Created_users'][0]['Email'], source.email)
                self.assertEqual(payload['rows']['login.Login_accounts'][0]['Email'], source.email)
                self.assertEqual(handoff.snapshot(source.pk)['rows']['login.Login_accounts'][0]['Email'],
                                 'edited@example.invalid')
            finally:
                EnrolmentUser.all_learners.filter(pk=source.pk).update(email=source.email)
                LoginAccount.objects.filter(pk=account.pk).update(email=source.email)

        def test_lms_receiver_rolls_back_and_recovers_after_lost_acknowledgement(self):
            from enrollment_service import lms_receiver
            from enrollment_service.handoff_contract import encode, signature

            with db.cursor() as cursor:
                cursor.execute((ROOT / 'integrations/lms-receiver.sql').read_text())
                # The unmanaged model omits this destination-side link.
                cursor.execute('ALTER TABLE enrolment."Created_users" ADD COLUMN IF NOT EXISTS learner_id bigint')
            email = f'handoff-{uuid4()}@example.invalid'
            learner = EnrolmentUser.all_learners.create(username='Synthetic destination recovery',
                email=email, learner_type='apprenticeship')
            try:
                session_account = LoginAccount.objects.create(role='learner', subject_type='learner',
                                                                subject_id=learner.pk, email=email)
                payload = handoff.snapshot(learner.pk)
                session_account.delete()
                with db.cursor() as cursor:
                    cursor.execute('DELETE FROM enrolment."Created_users" WHERE id=%s', [learner.pk])
                collision = LoginAccount.objects.create(role='learner', subject_type='learner', subject_id=learner.pk + 1,
                                                           email=email)
                secret = 'synthetic-receiver-secret-for-isolated-test'

                def receive(data):
                    now = str(int(time.time()))
                    body = encode(data)
                    statuses = []
                    environ = {'PATH_INFO': '/handoff', 'REQUEST_METHOD': 'POST', 'CONTENT_LENGTH': str(len(body)),
                               'wsgi.input': BytesIO(body), 'HTTP_X_ENROLLMENT_TIME': now,
                               'HTTP_X_ENROLLMENT_SIGNATURE': signature(secret, now, body)}
                    with ExitStack() as stack:
                        connection = verified_connection(config)
                        stack.callback(connection.close)
                        stack.enter_context(patch.object(lms_receiver.psycopg, 'connect', return_value=connection))
                        stack.enter_context(patch.dict(os.environ, {'LMS_HANDOFF_SECRET': secret,
                            'LMS_HANDOFF_DATABASE_HOST': 'localhost', 'LMS_HANDOFF_DATABASE_URL': 'postgresql://localhost/unused'}))
                        result = lms_receiver.application(environ, lambda status, headers: statuses.append(status))
                    return statuses[0], json.loads(b''.join(result))['status']

                def count_receipts():
                    with db.cursor() as cursor:
                        cursor.execute('SELECT count(*) FROM enrollment_integration.handoff_receipts WHERE learner_uuid=%s',
                                       [learner.uuid])
                        return cursor.fetchone()[0]

                self.assertEqual(receive(payload), ('409 Conflict', 'identity-or-dependency-conflict'))
                self.assertFalse(EnrolmentUser.all_learners.filter(pk=learner.pk).exists())
                self.assertEqual(count_receipts(), 0)
                collision.delete()
                self.assertEqual(receive(payload), ('200 OK', 'accepted'))
                # The sender may retry after the commit without seeing the reply.
                self.assertEqual(receive(payload), ('200 OK', 'already-accepted'))
                self.assertEqual(count_receipts(), 1)
                self.assertEqual(EnrolmentUser.all_learners.get(pk=learner.pk).uuid, learner.uuid)
                self.assertEqual(LoginAccount.objects.filter(subject_id=learner.pk, email=email).count(), 1)
            finally:
                LoginAccount.objects.filter(email=email).delete()
                with db.cursor() as cursor:
                    cursor.execute('DELETE FROM enrollment_integration.handoff_receipts WHERE learner_uuid=%s', [learner.uuid])
                    cursor.execute('DELETE FROM enrolment."Created_users" WHERE id=%s', [learner.pk])

        def test_withdraw_waits_for_assessment_before_locking_learner(self):
            requesting = Event()
            pid = []

            def withdraw():
                connection = connections['default']
                try:
                    with connection.cursor() as cursor:
                        cursor.execute('SELECT pg_backend_pid()')
                        pid.append(cursor.fetchone()[0])
                    requesting.set()
                    return allocation_service.withdraw(source.pk, actor='synthetic', reason='Synthetic withdrawal')
                finally:
                    connection.close()

            with ThreadPoolExecutor(max_workers=1) as worker:
                with transaction.atomic():
                    row = Assessment.objects.select_for_update().get(pk=assessment.pk)
                    pending = worker.submit(withdraw)
                    self.assertTrue(requesting.wait(3))
                    with verified_connection(config) as monitor:
                        monitor.autocommit = True
                        end = time.monotonic() + 3
                        while time.monotonic() < end:
                            waiting = monitor.execute('SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s',
                                                      pid).fetchone()
                            if waiting == ('Lock',):
                                break
                            time.sleep(.01)
                        else:
                            self.fail('Withdrawal did not wait on PostgreSQL')
                    # This would deadlock if withdrawal held the learner lock
                    # while waiting for the assessment held by this connection.
                    EnrolmentUser.all_learners.using('default').select_for_update(nowait=True).get(pk=source.pk)
                    row.review['concurrentMarker'] = 'retained'
                    row.save(update_fields=['review'])
                self.assertEqual(pending.result(timeout=8).status, 'withdrawn')
            assessment.refresh_from_db()
            self.assertEqual(assessment.review['concurrentMarker'], 'retained')
            self.assertIn('reservationsReleasedAt', assessment.review['trainingPlanApproval'])
            self.assertEqual(CohortGroupAllocationEvent.objects.filter(allocation=allocation).count(), 1)
            self.assertEqual(allocation_service.withdraw(source.pk, actor='synthetic', reason='Retry').status, 'withdrawn')
            self.assertEqual(CohortGroupAllocationEvent.objects.filter(allocation=allocation).count(), 1)

        def test_programme_publication_waits_then_rejects_the_replaced_shared_draft(self):
            from enrolment_api.programme_structure_views import SHARED_DRAFT_KEY, programme_structure_publish

            using = 'enrolment'
            structure = {'_draftRevision': 1}
            draft = ModuleConfigurationDraft.objects.using(using).create(pk=SHARED_DRAFT_KEY, configuration=structure)
            waiting = Event()
            pids = []

            def publish():
                try:
                    request = RequestFactory().post('/', json.dumps({'structure': structure, 'baseVersion': None,
                                                                      'revision': 1}), content_type='application/json')
                    request.user = SimpleNamespace(pk=92, is_authenticated=True, is_staff=True, is_superuser=True)
                    request._dont_enforce_csrf_checks = True
                    with connections[using].cursor() as cursor:
                        cursor.execute('SELECT pg_backend_pid()')
                        pids.append(cursor.fetchone()[0])
                    waiting.set()
                    return programme_structure_publish(request)
                finally:
                    connections.close_all()

            try:
                with override_settings(PROGRAMME_STRUCTURE_PUBLISHING_ENABLED=True), ThreadPoolExecutor(max_workers=1) as workers:
                    with transaction.atomic(using=using), connections[using].cursor() as cursor:
                        ModuleConfigurationDraft.objects.using(using).select_for_update().get(pk=draft.pk)
                        cursor.execute('SELECT pg_backend_pid()')
                        holder = cursor.fetchone()[0]
                        future = workers.submit(publish)
                        self.assertTrue(waiting.wait(3))
                        with verified_connection(config) as monitor:
                            monitor.autocommit = True
                            until = time.monotonic() + 3
                            while time.monotonic() < until:
                                if holder in monitor.execute('SELECT pg_blocking_pids(%s)', pids).fetchone()[0]:
                                    break
                                time.sleep(.01)
                            else:
                                self.fail('Publication did not wait on the authoritative shared draft lock.')
                        ModuleConfigurationDraft.objects.using(using).filter(pk=draft.pk).update(configuration={'_draftRevision': 2})
                    response = future.result(timeout=8)
                    self.assertEqual(response.status_code, 409, response.content)
                    self.assertIn('shared draft changed', json.loads(response.content)['error'])
                draft.refresh_from_db(using=using)
                self.assertEqual(draft.configuration, {'_draftRevision': 2})
            finally:
                draft.delete(using=using)

        def test_approval_and_reconciliation_share_the_assessment_lock(self):
            from programme_suitability import approved_plan

            original = Assessment.objects.get(pk=assessment.pk).review
            operator = LoginAccount.objects.create(role='admin', subject_type='staff', subject_id=991122,
                                                   email='plan-contention@example.invalid')
            ready = Barrier(3)
            pids = []
            marker = {'status': 'approved', 'reportId': report.pk, 'reconciliation': {'expectedHash': 'synthetic-replay'}}

            def operate(reconcile):
                try:
                    with connections['default'].cursor() as cursor:
                        cursor.execute('SELECT pg_backend_pid()')
                        pids.append(cursor.fetchone()[0])
                    ready.wait(timeout=4)
                    if reconcile:
                        return approved_plan.reconcile_finalised_plan(report.pk, actor=operator.pk,
                            expected_hash='synthetic-replay', reason='Synthetic replay')
                    with transaction.atomic(using='default'):
                        try:
                            approved_plan.apply(report, [], actor=operator.pk)
                        except approved_plan.PlanApplicationError as error:
                            return str(error)
                        self.fail('A second approval was accepted.')
                finally:
                    connections.close_all()

            try:
                with ThreadPoolExecutor(max_workers=2) as workers:
                    with transaction.atomic(using='default'):
                        Assessment.objects.select_for_update().get(pk=assessment.pk)
                        approval, reconciliation = (workers.submit(operate, mode) for mode in (False, True))
                        ready.wait(timeout=4)
                        with verified_connection(config) as monitor:
                            monitor.autocommit = True
                            until = time.monotonic() + 3
                            while time.monotonic() < until:
                                observed = monitor.execute('SELECT count(*) FROM pg_stat_activity WHERE pid=ANY(%s) AND wait_event_type=\'Lock\'',
                                                           [pids]).fetchone()[0]
                                if observed == 2:
                                    break
                                time.sleep(.01)
                            else:
                                self.fail('Approval and reconciliation did not both wait on the assessment.')
                        Assessment.objects.filter(pk=assessment.pk).update(review={'trainingPlanApproval': marker})
                    self.assertIn('already has an approved operational plan', approval.result(timeout=8))
                    self.assertEqual(reconciliation.result(timeout=8), marker)
                self.assertNotEqual(pids[0], pids[1])
            finally:
                Assessment.objects.filter(pk=assessment.pk).update(review=original)
                operator.delete()

        def test_last_seat_and_rollback_on_two_postgresql_connections(self):
            programme = CatalogProgramme.objects.create(name='Synthetic capacity', code=str(uuid4()),
                                                         level=4, total_cost=100, epa_cost=0)
            cohort = CatalogCohort.objects.create(programme=programme, name='Synthetic intake',
                                                   start_date=date(2027, 1, 10), training_end_date=date(2027, 12, 30))
            group = CatalogGroup.objects.create(cohort=cohort, name='Group 1', maximum_capacity=1,
                                                 allocation_enabled=True, accept_new_learners=True,
                                                 occupancy_verified_at=timezone.now(),
                                                 occupancy_verification_evidence='Synthetic empty roster',
                                                 occupancy_verified_members=[])
            ids = [EnrolmentUser.all_learners.create(username='Synthetic capacity candidate',
                                                      email=f'{index}@example.invalid', learner_type='apprenticeship',
                                                      programme=programme.name, cohort=cohort.name).pk for index in range(2)]
            ready, assigned, release_first = Barrier(2), Event(), Event()
            pids = {}

            def worker(index):
                # Resolve the wrapper in this thread. The parent wrapper is
                # deliberately kept outside worker operations.
                try:
                    with transaction.atomic(using='default'), connections['default'].cursor() as cursor:
                        cursor.execute('SELECT pg_backend_pid()')
                        pids[index] = cursor.fetchone()[0]
                        learner = EnrolmentUser.all_learners.using('default').select_for_update().get(pk=ids[index])
                        ready.wait(timeout=4)
                        if index == 1:
                            self.assertTrue(assigned.wait(4))
                        placement = allocation_service._assign(None, learner, cohort, actor='synthetic')
                        if index == 0:
                            assigned.set()
                            self.assertTrue(release_first.wait(4))
                        return placement.status
                finally:
                    connections.close_all()

            try:
                # Only the published delivery lookup is substituted. Pool,
                # roster, reservations, seat, learner and ledger are real.
                with patch.object(allocation_service, '_offerings', return_value=[{'deliveryId': 'synthetic'}]):
                    with ThreadPoolExecutor(max_workers=2) as workers:
                        attempts = [workers.submit(worker, index) for index in range(2)]
                        try:
                            self.assertTrue(assigned.wait(4))
                            self.assertNotEqual(pids[0], pids[1])
                            with verified_connection(config) as monitor:
                                monitor.autocommit = True
                                until = time.monotonic() + 3
                                while time.monotonic() < until:
                                    blockers = monitor.execute('SELECT pg_blocking_pids(%s)', [pids[1]]).fetchone()[0]
                                    if pids[0] in blockers:
                                        break
                                    time.sleep(.01)
                                else:
                                    self.fail('The second allocation did not wait on the first')
                        finally:
                            release_first.set()
                        self.assertEqual([future.result(timeout=8) for future in attempts], ['assigned', 'awaiting_group'])
                    self.assertEqual(CohortGroupAllocation.objects.filter(learner_id__in=ids, status='assigned').count(), 1)
                    self.assertEqual(CohortGroupAllocationEvent.objects.filter(allocation__learner_id__in=ids).count(), 2)
                    with self.assertRaisesRegex(RuntimeError, 'synthetic rollback'), transaction.atomic():
                        allocation_service.withdraw(ids[0], actor='synthetic', reason='Rollback exercise')
                        raise RuntimeError('synthetic rollback')
                    self.assertEqual(CohortGroupAllocation.objects.get(learner_id=ids[0]).status, 'assigned')
                    self.assertNotEqual(EnrolmentUser.all_learners.get(pk=ids[0]).programme_status, 'Withdrawn')
                    self.assertEqual(CohortGroupAllocationEvent.objects.filter(allocation__learner_id__in=ids).count(), 2)
            finally:
                CohortGroupAllocationEvent.objects.filter(allocation__learner_id__in=ids).delete()
                CohortGroupAllocation.objects.filter(learner_id__in=ids).delete()
                CohortGroupPool.objects.filter(cohort_id=str(cohort.pk)).delete()
                with db.cursor() as cursor:
                    cursor.execute('DELETE FROM enrolment."Created_users" WHERE id=ANY(%s)', [ids])
                    for model, pk in ((CatalogGroup, group.pk), (CatalogCohort, cohort.pk), (CatalogProgramme, programme.pk)):
                        cursor.execute(f'DELETE FROM {db.ops.quote_name(model._meta.db_table)} WHERE id=%s', [pk])

        def test_opposite_transfers_keep_capacity_and_ledger_on_independent_connections(self):
            programme = CatalogProgramme.objects.create(name='Synthetic transfer', code=str(uuid4()),
                                                         level=4, total_cost=100, epa_cost=0)
            cohorts, groups, deliveries, ids = [], [], [], []
            module = revision = None
            try:
                module = CatalogModule.objects.create(programme=programme, name='Transfer curriculum', weeks=4)
                revision = CatalogModuleRevision.objects.create(module=module, number=1, name=module.name, weeks=4)
                for index in range(2):
                    cohort = CatalogCohort.objects.create(programme=programme, name=f'Intake {index}',
                                                          start_date=date(2027, 1 + index, 10),
                                                          training_end_date=date(2027, 12, 30))
                    cohorts.append(cohort)
                    group = CatalogGroup.objects.create(cohort=cohort, name=f'Group {index}', maximum_capacity=2,
                                                        allocation_enabled=True, accept_new_learners=True,
                                                        occupancy_verified_at=timezone.now(),
                                                        occupancy_verification_evidence='Synthetic empty roster',
                                                        occupancy_verified_members=[])
                    groups.append(group)
                    deliveries.append(CatalogDelivery.objects.create(group=group, module=module, module_revision=revision,
                                                                    start_date=cohort.start_date))
                    learner = EnrolmentUser.all_learners.create(username='Synthetic transfer candidate',
                        email=f'transfer-{uuid4()}@example.invalid', learner_type='apprenticeship',
                        programme=programme.name, cohort=cohort.name)
                    ids.append(learner.pk)
                    row = Assessment.objects.create(learner_kind='apprenticeship', learner_id=learner.pk,
                        configuration_version=1, configuration={'programmes': [
                            {'id': 'transfer', 'level': 4, 'catalogueId': str(programme.pk)}]},
                        selected_programme='transfer', confirmed_at=timezone.now(), selection_confirmed_at=timezone.now())
                    with transaction.atomic(using='default'):
                        self.assertEqual(allocation_service._assign(row, learner, cohort, actor='synthetic').status, 'assigned')

                barrier = Barrier(2)
                pids = set()

                def move(index):
                    target = 1 - index
                    db = connections['default']
                    try:
                        with db.cursor() as cursor:
                            cursor.execute('SELECT pg_backend_pid()')
                            pids.add(cursor.fetchone()[0])
                        barrier.wait(timeout=5)
                        return allocation_service.manual_change(ids[index], cohorts[target].pk, groups[target].pk,
                                                                actor='synthetic', reason='Opposite transfer').group_id
                    finally:
                        db.close()

                with ThreadPoolExecutor(max_workers=2) as workers:
                    futures = [workers.submit(move, index) for index in range(2)]
                    self.assertEqual([future.result(timeout=12) for future in futures],
                                     [str(groups[1].pk), str(groups[0].pk)])
                self.assertEqual(len(pids), 2)
                transfers = CohortGroupAllocation.objects.filter(learner_id__in=ids, status='assigned')
                self.assertEqual(set(transfers.values_list('group_id', flat=True)), {str(group.pk) for group in groups})
                events = CohortGroupAllocationEvent.objects.filter(allocation__learner_id__in=ids)
                self.assertEqual(events.count(), 4)
                self.assertEqual(sum(event.before.get('cohortId') != event.after.get('cohortId')
                                     for event in events.filter(reason='Opposite transfer')), 2)
            finally:
                CohortGroupAllocationEvent.objects.filter(allocation__learner_id__in=ids).delete()
                CohortGroupAllocation.objects.filter(learner_id__in=ids).delete()
                CohortGroupPool.objects.filter(programme_id=str(programme.pk)).delete()
                Assessment.objects.filter(learner_id__in=ids).delete()
                with db.cursor() as cursor:
                    cursor.execute('DELETE FROM enrolment."Created_users" WHERE id=ANY(%s)', [ids])
                    for record in [*deliveries, revision, module, *groups, *cohorts, programme]:
                        if record is not None:
                            cursor.execute(f'DELETE FROM {db.ops.quote_name(record._meta.db_table)} WHERE id=%s', [record.pk])

    def mixed_soak(seconds):
        from enrolment_api.document_templates.models import IssuedTemplate, RenderHistory, TemplateVersion
        from learner_api import employer_portal

        with db.schema_editor() as editor:
            for model in (TemplateVersion, IssuedTemplate, RenderHistory):
                with db.cursor() as cursor:
                    cursor.execute('SELECT to_regclass(%s)', [db.ops.quote_name(model._meta.db_table)])
                    exists = cursor.fetchone()[0]
                if not exists:
                    editor.create_model(model)
        # The earlier snapshot test only needs an empty employer table.
        # Add the real field definitions in this dedicated fixture database.
        with db.cursor() as cursor:
            cursor.execute('''SELECT attname FROM pg_attribute WHERE attrelid = 'enrolment."Employers"'::regclass
                              AND attnum > 0 AND NOT attisdropped''')
            columns = {name for (name,) in cursor.fetchall()}
        missing_fields = [field for field in Employer._meta.local_fields if field.column not in columns]
        if missing_fields:
            with db.schema_editor() as editor:
                for field in missing_fields:
                    editor.add_field(Employer, field)
        # The existing snapshot fixture has no ID sequence. This explicit ID
        # is reserved only inside the isolated fixture and removed afterwards.
        employer_id = 880001
        staff = StaffUser.objects.create(username='Synthetic soak operator', access='enrolment')
        employer = Employer.objects.create(pk=employer_id, first_name='Synthetic', surname='Employer')
        staff_login = LoginAccount.objects.create(role='staff', subject_type='staff', subject_id=staff.pk,
                                                   email='soak-staff@example.invalid')
        employer_login = LoginAccount.objects.create(role='employer', subject_type='employer', subject_id=employer.pk,
                                                        email='soak-employer@example.invalid')
        source_link = source.employer_id
        EnrolmentUser.all_learners.filter(pk=source.pk).update(employer_id=employer.pk)
        document_id = uuid4()
        with db.cursor() as cursor:
            cursor.execute('''INSERT INTO enrolment."Enrolment_Documents"
                (id, "Learner_kind", "Learner_id", "Doc_type", "Doc_name", "Container", "Blob_name", "Doc_path")
                VALUES (%s, 'apprenticeship', %s, 'apprenticeship-agreement', 'Synthetic agreement.pdf',
                        'synthetic-soak', %s, 'https://example.invalid/document')''',
                [document_id, source.pk, str(document_id)])
        csrf = 'a' * 32
        sessions = []
        clients = {}
        for label, role_account in (('staff', staff_login), ('learner', account), ('employer', employer_login)):
            token, session, _ = issue_session(role_account)
            sessions.append(session.pk)
            client = Client(enforce_csrf_checks=True)
            client.cookies[COOKIE_NAME] = token
            client.cookies[settings.CSRF_COOKIE_NAME] = csrf
            clients[label] = client
        directory = '/learner_api/enrolment-users/?directory=users&pageSize=8'
        wizard = f'/enrolment_api/extended-ilr/apprenticeship/{source.pk}/'
        documents_path = f'/learner_api/employer-portal/{employer.pk}/documents/'
        legacy_path = f'/enrolment_api/documents/apprenticeship/{source.pk}/'
        stopped = Event()
        def operation(label, iteration):
            client = clients[label]
            if label == 'staff':
                return client.get(directory if iteration % 3 else legacy_path), 200
            if label == 'employer':
                if iteration % 50 == 49:
                    return client.get(f'/learner_api/employer-portal/{employer.pk + 1}/documents/'), 404
                response = client.get(documents_path)
                if iteration == 0 and response.status_code == 200:
                    assert any(item.get('id') == str(document_id) for item in response.json()['items'])
                return response, 200
            if iteration % 3 == 2:
                payload = {'answers': {'syntheticSoak': iteration}}
                if iteration % 30 == 29:
                    payload.update(expectedAnswersRevision='0', mutationId=str(uuid4()))
                    return client.put(wizard, payload, content_type='application/json', HTTP_X_CSRFTOKEN=csrf), 409
                return client.put(wizard, payload, content_type='application/json', HTTP_X_CSRFTOKEN=csrf), 200
            return client.get(wizard), 200

        def traffic(label):
            samples = []
            try:
                while not stopped.is_set() and time.monotonic() < deadline:
                    started = time.monotonic()
                    response, expected = operation(label, len(samples))
                    samples.append(((time.monotonic() - started) * 1000, response.status_code, expected))
                    if response.status_code != expected:
                        stopped.set()
                    stopped.wait(.25)
            except BaseException:
                stopped.set()
                raise
            finally:
                connections.close_all()
            return samples

        def windows_rss():
            import ctypes
            class ProcessMemoryCounters(ctypes.Structure):
                _fields_ = [('size', ctypes.c_uint32), ('page_faults', ctypes.c_uint32), ('sizes', ctypes.c_size_t * 8)]
            memory = ProcessMemoryCounters()
            memory.size = ctypes.sizeof(memory)
            process = ctypes.c_void_p(-1)
            if ctypes.windll.psapi.GetProcessMemoryInfo(process, ctypes.byref(memory), memory.size):
                return memory.sizes[1]
            return None

        cpu = time.process_time()
        started = time.monotonic()
        deadline = started + seconds
        try:
            # The existing PostgreSQL profile intentionally omits historical
            # document and curriculum-review schemas. The rest of the employer
            # request, including identity and learner scoping, stays real.
            with (override_settings(ENROLMENT_ANSWER_REVISION_MODE='compatible'),
                  patch('enrolment_api.eligibility_prefill.add_defaults'),
                  patch.object(employer_portal, '_review_signing_rows_for', side_effect=lambda rows: {(kind, pk): [] for kind, pk, _ in rows}),
                  patch.object(employer_portal, '_active_documents', return_value={})):
                with ThreadPoolExecutor(max_workers=3) as pool, verified_connection(config) as monitor:
                    monitor.autocommit = True
                    workers = {label: pool.submit(traffic, label) for label in clients}
                    bindings = []
                    while not all(future.done() for future in workers.values()):
                        connections_used, lock_waits = monitor.execute('''SELECT count(*) FILTER (WHERE pid <> pg_backend_pid()),
                            count(*) FILTER (WHERE wait_event_type = 'Lock') FROM pg_stat_activity WHERE datname = current_database()''').fetchone()
                        rss = windows_rss() if os.name == 'nt' else None
                        bindings.append({'seconds': round(time.monotonic() - started, 2), 'rss_bytes': rss,
                                         'connections': connections_used, 'lock_waits': lock_waits})
                        time.sleep(min(5, seconds))
                    results = {label: future.result() for label, future in workers.items()}
            metrics = {}
            elapsed = time.monotonic() - started
            for label, samples in results.items():
                durations = sorted(item[0] for item in samples)
                quantiles = (50, 95, 99) if len(durations) >= 1000 else (50, 95)
                metrics[label] = {'requests': len(samples), 'requests_per_second': round(len(samples) / elapsed, 2),
                                  'statuses': sorted({status for _, status, _ in samples}),
                                  'errors': sum(actual != expected for _, actual, expected in samples),
                                  'expected_rejections': sum(expected != 200 for _, _, expected in samples),
                                  **{f'p{p}_ms': round(durations[ceil(p * len(durations) / 100) - 1], 2)
                                     for p in quantiles if durations}}
            learner_saves = [i for i, (_, actual, _) in enumerate(results['learner']) if i % 3 == 2 and actual == 200]
            correct_save = bool(learner_saves) and ExtendedIlr.objects.get(
                learner_kind='apprenticeship', learner_id=source.pk,
            ).answers.get('syntheticSoak') == learner_saves[-1]
            summary = {'elapsed_seconds': round(elapsed, 2), 'final_save_verified': correct_save,
                       'cpu_seconds': round(time.process_time() - cpu, 2), 'workflows': metrics, 'samples': bindings}
            from performance_postgres import PRIVATE
            (PRIVATE / args.soak_output).write_text(json.dumps(summary, indent=2))
            print(json.dumps({key: value for key, value in summary.items() if key != 'samples'}, indent=2))
            return correct_save and not any(row['errors'] for row in metrics.values())
        finally:
            LoginSession.objects.filter(pk__in=sessions).delete()
            LoginAccount.objects.filter(pk__in=[staff_login.pk, employer_login.pk]).delete()
            EnrolmentUser.all_learners.filter(pk=source.pk).update(employer_id=source_link)
            with db.cursor() as cursor:
                cursor.execute('DELETE FROM enrolment."Enrolment_Documents" WHERE id=%s', [document_id])
                cursor.execute('DELETE FROM enrolment."Employers" WHERE id=%s', [employer.pk])
            StaffUser.objects.filter(pk=staff.pk).delete()

    try:
        if args.mixed_soak_seconds:
            successful = mixed_soak(args.mixed_soak_seconds)
        else:
            successful = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Checks)).wasSuccessful()
    finally:
        CohortGroupAllocationEvent.objects.filter(allocation=allocation).delete()
        CohortGroupAllocation.objects.filter(pk=allocation.pk).delete()
        pool.delete()
        assessment.delete()
        report.delete()
        account.delete()
        # ORM collect would traverse unrelated apps' tables outside the fixture.
        with connections['enrolment'].cursor() as cursor:
            for model in wizard_models:
                table = db.ops.quote_name(model._meta.db_table)
                cursor.execute(f'DELETE FROM {table} WHERE "Learner_id"=%s', [source.pk])
            for table in ('Wizard_Answer_Mutations', 'Wizard_Answer_Revisions'):
                cursor.execute(f'DELETE FROM enrolment."{table}" WHERE learner_id=%s', [source.pk])
            cursor.execute('DELETE FROM enrolment."Created_users" WHERE id=%s', [source.pk])
        connections.close_all()
    return int(not successful)


if __name__ == '__main__':
    raise SystemExit(main())
