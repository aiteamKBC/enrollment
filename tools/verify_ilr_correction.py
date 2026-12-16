"""Exercise the real ILR correction endpoint on disposable local PostgreSQL only.

Uses the existing private local cluster, synthetic data and actual ORM/router.
Does not import .env or production settings. All unrelated services are mocked.
"""
import json
import os
from pathlib import Path
import socket
import sys
from contextlib import ExitStack
from copy import deepcopy
from datetime import timedelta
from time import perf_counter
from types import SimpleNamespace
from unittest import TestCase, TextTestRunner, defaultTestLoader
from unittest.mock import patch
from urllib.parse import urlparse, unquote
from uuid import uuid4

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
os.environ.update(CURRICULUM_WARM='0', ENGLAND_HOLIDAY_AUTO_SYNC='0', ENROLMENT_API_REQUIRE_AUTH='1')
config = json.loads((ROOT / 'private/enrollment_rehearsal.json').read_text())
parsed = urlparse(config['url'])
if parsed.hostname != '127.0.0.1' or parsed.port != 55439:
    raise SystemExit('Only the existing isolated loopback PostgreSQL cluster is permitted.')
database = 'ilr_correction_' + uuid4().hex
with psycopg.connect(config['url'], autocommit=True) as control:
    directory = control.execute('SHOW data_directory').fetchone()[0]
    if Path(directory).resolve() != (ROOT / 'private/postgres-data').resolve():
        raise SystemExit('Unexpected local PostgreSQL cluster; no writes performed.')
    control.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(database)))


def refused(*args, **kwargs):
    raise AssertionError('Network calls are forbidden in the isolated ILR rehearsal.')


socket.create_connection = socket.socket.connect = socket.socket.connect_ex = refused
from django.conf import settings
from enrollment_service import settings_test

options = {key: getattr(settings_test, key) for key in dir(settings_test) if key.isupper()}
db = {'ENGINE': 'django.db.backends.postgresql', 'NAME': database,
      'HOST': '127.0.0.1', 'PORT': 55439, 'USER': unquote(parsed.username), 'PASSWORD': unquote(parsed.password),
      'OPTIONS': {'options': '-c statement_timeout=10000 -c lock_timeout=5000'}}
options.update(DATABASES={alias: dict(db) for alias in ('default', 'enrolment')},
               DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter'])
settings.configure(**options)
import django
django.setup()

from django.db import connections, transaction, DatabaseError
from django.test import RequestFactory
from django.utils import timezone
from django.test.utils import CaptureQueriesContext
from enrolment_api import extended_ilr
from enrolment_api.ilr_learner_record import ilr_learner_record
from enrolment_api.models import (ExtendedIlr, WizardPersonalDetails, WizardIlrLearnerDetails,
                                 WizardCvJob, WizardPolicyAck, WizardPlr, WizardPlrRecord,
                                 WizardSkillsRadar, WizardKsbAssessment)
from enrolment_api.tests_ilr_finalisation import PERSONAL, DETAILS
from enrolment_api.wizard_steps import project_draft
from learner_api.models import EnrolmentUser
from programme_suitability.programme_change import stale_draft_message as real_stale_draft_message


class CorrectionPersistence(TestCase):
    def setUp(self):
        self.tx = transaction.atomic(using='enrolment')
        self.tx.__enter__()
        self.addCleanup(lambda: self.tx.__exit__(None, None, None))
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        for target, value in (
            ('enrolment_api.extended_ilr.read_plr', {'uln': '', 'records': []}),
            ('enrolment_api.extended_ilr.project_custom_fields', None),
            ('enrolment_api.ilr_finalisation.read_current', None),
            ('enrolment_api.eligibility_prefill.add_defaults', None),
            ('enrolment_api.eligibility_link.verified_application', None),
            ('enrolment_api.skills_radar.service.prepare_answers', None),
            ('enrolment_api.skills_radar.service.read_legacy_radar', None),
            ('programme_suitability.programme_change.stale_draft_message', None),
        ):
            self.stack.enter_context(patch(target, return_value=value))
        self.learner = EnrolmentUser.objects.create(username='Synthetic ILR Learner',
            learner_type='apprenticeship', programme_status='Onboarding', title='Ms',
            country='United Kingdom', current_postcode='CT1 1AA', date_of_birth='1991-06-12',
            phone_number='07123456789', email='synthetic@example.test',
            address_line_1='1 High Street', address_line_3='Canterbury')
        self.scope = {'learner_kind': 'apprenticeship', 'learner_id': self.learner.pk}
        self.original = {'personalDetails': deepcopy(PERSONAL), 'ilrDetails': {**DETAILS, 'yearsAtAddress': None},
                         'ilrCustom': {}, 'finalisedAt': '2026-11-04T12:00:00Z',
                         'learnerRecord': {'dateOfBirth': ''}}
        project_draft('apprenticeship', self.learner.pk, self.original)
        WizardIlrLearnerDetails.objects.filter(**self.scope).update(
            ilr_signed_snapshot=self.original, ilr_finalised_at='2026-11-04T12:00:00Z', ilr_finalised_by=7)
        self.other = {'policies': {'acknowledged': {'existing': True}}, 'completedContentSteps': {'plr': True}}
        ExtendedIlr.objects.create(**self.scope, learner_name=self.learner.username,
                                  answers={'untouched': True}, wizard_draft={**self.other, 'personalDetails': PERSONAL})

    def request(self, body=None, method='PUT', learner_id=None):
        request = RequestFactory().generic(method, '/synthetic-ilr/',
            data=json.dumps(body).encode() if body is not None else b'', content_type='application/json')
        request.login_account = SimpleNamespace(id=7, role='learner', subject_id=self.learner.pk,
                                               is_active=True, subject_type='apprenticeship')
        response = extended_ilr.extended_ilr(request, kind='apprenticeship', learner_id=learner_id or self.learner.pk)
        return response.status_code, json.loads(response.content)

    def begin(self, expected=None):
        status, payload = self.request({'reviseIlr': True, 'expectedIlrFinalisedAt': expected or self.original['finalisedAt']})
        self.assertEqual(status, 200, payload)
        return payload

    def test_correction_reload_resigning_and_lock_with_history(self):
        for version in range(1):
            expected = self.original['finalisedAt'] if version == 0 else finalised
            payload = self.begin(expected)
            token = payload['meta']['ilrCorrectionToken']
            self.assertTrue(token)
            self.assertEqual(payload['draft']['personalDetails']['signature'], '')
            self.assertIsNone(payload['draft']['personalDetails']['signatureDeclaration'])
            self.assertEqual(payload['draft']['policies'], self.other['policies'])
            status, reloaded = self.request(method='GET')
            self.assertEqual(status, 200)
            self.assertEqual(reloaded['meta']['ilrCorrectionToken'], token)
            self.assertEqual(reloaded['draft']['personalDetails']['signature'], '')
            signed = deepcopy(payload['draft'])
            signed['ilrDetails'].update(DETAILS)
            signed['personalDetails'].update(signature='data:image/png;base64,NEW', signatureDeclaration={
                **PERSONAL['signatureDeclaration'], 'confirmedAt': (timezone.now() + timedelta(seconds=1)).isoformat()})
            status, saved = self.request({'draft': signed, 'finalizeIlr': True, 'ilrCorrectionToken': token})
            self.assertEqual(status, 200, saved)
            finalised = saved['meta']['ilrFinalisedAt']
            self.assertTrue(finalised)
            row = WizardIlrLearnerDetails.objects.get(**self.scope)
            self.assertEqual(len(row.ilr_signed_snapshot['previousVersions']), version + 1)
            self.assertEqual(row.ilr_signed_snapshot['previousVersions'][0], {**self.original, 'finalisedBy': 7})
            self.assertEqual(row.ilr_signed_snapshot['finalisedBy'], 7)
            self.assertEqual(row.ilr_signed_snapshot['personalDetails']['dob'], '1991-06-12')
            self.assertEqual(ExtendedIlr.objects.get(**self.scope).answers, {'untouched': True})
            status, reloaded = self.request(method='GET')
            self.assertEqual(status, 200)
            self.assertEqual(reloaded['draft']['personalDetails']['signature'], 'data:image/png;base64,NEW')
            self.assertEqual(reloaded['draft']['policies'], self.other['policies'])
            status, result = self.request({'reviseIlr': True, 'expectedIlrFinalisedAt': finalised})
            self.assertEqual(status, 409, result)
            self.assertIn('complete and signed', result['error'])
            status, _ = self.request({'draft': {'personalDetails': {**signed['personalDetails'], 'title': 'Dr'}}})
            self.assertEqual(status, 409)

    def test_incomplete_or_old_signature_cannot_complete_correction(self):
        payload = self.begin()
        token = payload['meta']['ilrCorrectionToken']
        for personal, details in ((PERSONAL, DETAILS), (PERSONAL, {**DETAILS, 'yearsAtAddress': None})):
            status, result = self.request({'draft': {**payload['draft'], 'personalDetails': personal, 'ilrDetails': details},
                                          'finalizeIlr': True, 'ilrCorrectionToken': token})
            self.assertEqual(status, 400, result)
        self.assertEqual(WizardIlrLearnerDetails.objects.get(**self.scope).ilr_signed_snapshot['personalDetails'], PERSONAL)

    def test_stale_tabs_and_cross_learner_access_are_refused(self):
        self.begin()
        status, _ = self.request({'draft': self.other})
        self.assertEqual(status, 409)
        status, _ = self.request({'reviseIlr': True, 'expectedIlrFinalisedAt': self.original['finalisedAt']})
        self.assertEqual(status, 409)
        status, _ = self.request(method='GET', learner_id=self.learner.pk + 1000)
        self.assertEqual(status, 404)

    def test_failed_begin_rolls_back_projection_and_signed_state(self):
        with patch.object(extended_ilr, 'read_extended_ilr', side_effect=DatabaseError('synthetic failure')):
            status, result = self.request({'reviseIlr': True, 'expectedIlrFinalisedAt': self.original['finalisedAt']})
        self.assertEqual(status, 503, result)
        self.assertEqual(WizardPersonalDetails.objects.get(**self.scope).signature, PERSONAL['signature'])
        self.assertEqual(WizardIlrLearnerDetails.objects.get(**self.scope).ilr_signed_snapshot, self.original)

    def test_partial_next_preserves_other_sections_and_rejects_stale_or_signed_edits(self):
        from programme_suitability.programme_change import stale_draft_message
        stale_draft_message.side_effect = real_stale_draft_message
        row = ExtendedIlr.objects.get(**self.scope)
        row.wizard_draft = {**row.wizard_draft, 'programmeChangeRevision': 3, 'cvJob': {'experienceText': 'Old'}}
        row.save(update_fields=['wizard_draft'])
        status, result = self.request({'mergeDraft': True, 'draft': {'programmeChangeRevision': 2, 'cvJob': {'experienceText': 'Wrong'}}})
        self.assertEqual(status, 409, result)
        status, result = self.request({'mergeDraft': True, 'draft': {'programmeChangeRevision': 3, 'cvJob': {'experienceText': ''}}})
        self.assertEqual(status, 200, result)
        self.assertEqual(result['draft']['cvJob']['experienceText'], '')
        self.assertEqual(result['draft']['policies'], self.other['policies'])
        self.assertEqual(result['draft']['ilrDetails'], self.original['ilrDetails'])
        status, result = self.request({'mergeDraft': True, 'draft': {'programmeChangeRevision': 3, 'personalDetails': {'title': 'Forged'}}})
        self.assertEqual(status, 409, result)
        status, result = self.request({'mergeDraft': True, 'draft': {'programmeChangeRevision': 3, 'completedContentSteps': {'introduction': True}}})
        self.assertEqual(status, 200, result)
        self.assertEqual(result['draft']['cvJob']['experienceText'], '')
        self.assertEqual(WizardIlrLearnerDetails.objects.get(**self.scope).ilr_signed_snapshot, self.original)

    def test_first_content_next_creates_only_its_draft_and_rolls_back_on_failure(self):
        self.stack.enter_context(patch('enrolment_api.eligibility_link.may_enter_onboarding', return_value=True))
        ExtendedIlr.objects.filter(**self.scope).delete()
        WizardIlrLearnerDetails.objects.filter(**self.scope).delete()
        self.learner.programme_status = 'Fresh user'
        self.learner.save(update_fields=['programme_status'])
        body = {'mergeDraft': True, 'draft': {'completedContentSteps': {'introduction': True}}}
        with patch.object(extended_ilr, 'project_custom_fields', side_effect=DatabaseError('synthetic failure')):
            status, result = self.request(body)
        self.assertEqual(status, 503, result)
        self.assertFalse(ExtendedIlr.objects.filter(**self.scope).exists())
        self.learner.refresh_from_db()
        self.assertEqual(self.learner.programme_status, 'Fresh user')
        status, result = self.request(body)
        self.assertEqual(status, 200, result)
        self.assertTrue(result['draft']['completedContentSteps']['introduction'])
        self.learner.refresh_from_db()
        self.assertEqual(self.learner.programme_status, 'Onboarding')

    def test_extended_ilr_next_checks_required_answers_atomically_and_preserves_signed_ilr(self):
        from enrolment_api.tests_extended_ilr_validation import complete_answers
        before = ExtendedIlr.objects.get(**self.scope).answers
        with patch('enrolment_api.wizard_layout.effective_layout', return_value=None):
            status, result = self.request({'answers': {}, 'draft': self.other, 'validateExtendedIlr': True})
            self.assertEqual(status, 400, result)
            self.assertEqual(ExtendedIlr.objects.get(**self.scope).answers, before)
            answers = complete_answers()
            status, result = self.request({'answers': answers, 'draft': self.other, 'validateExtendedIlr': True})
            self.assertEqual(status, 200, result)
            self.assertEqual(ExtendedIlr.objects.get(**self.scope).answers, answers)
        self.assertEqual(WizardIlrLearnerDetails.objects.get(**self.scope).ilr_signed_snapshot, self.original)

    def test_unrelated_next_does_not_rebuild_saved_proposal_but_full_checkpoint_validates(self):
        proposal = {'contextKey': 'synthetic-context', 'offeringIds': ['synthetic-offer']}
        row = ExtendedIlr.objects.get(**self.scope)
        row.wizard_draft = {**row.wizard_draft, 'yourModulesProposal': proposal}
        row.save(update_fields=['wizard_draft'])
        with patch('programme_suitability.your_modules.learner_data') as schedule, \
             patch('programme_suitability.your_modules_proposal.context') as screening, \
             patch('programme_suitability.your_modules_proposal.validate') as validate:
            status, result = self.request({'mergeDraft': True, 'draft': {'cvJob': {'experienceText': 'Changed answer'}}})
            self.assertEqual(status, 200, result)
            self.assertEqual(result['draft']['yourModulesProposal'], proposal)
            schedule.assert_not_called()
            screening.assert_not_called()
            validate.assert_not_called()
            schedule.return_value = {'status': 'ready'}
            screening.return_value = {'excludedModuleIds': ['synthetic-module'], 'contextKey': 'synthetic-context'}
            status, result = self.request({'draft': {**self.other, 'yourModulesProposal': proposal}})
            self.assertEqual(status, 200, result)
            schedule.assert_called_once_with('apprenticeship', self.learner.pk)
            screening.assert_called_once()
            validate.assert_called_once_with(schedule.return_value, screening.return_value, proposal)
        self.assertEqual(WizardIlrLearnerDetails.objects.get(**self.scope).ilr_signed_snapshot, self.original)

    def test_learner_record_uses_current_identity_during_correction(self):
        self.begin()
        request = RequestFactory().get('/synthetic-ilr-record/')
        request.login_account = SimpleNamespace(role='learner', subject_id=self.learner.pk, is_active=True)
        response = ilr_learner_record(request, kind='apprenticeship', learner_id=self.learner.pk)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)['dateOfBirth'], '1991-06-12')

    def test_historical_submitted_signature_can_start_an_explicit_correction(self):
        self.learner.onboarding_status = 'Submitted'
        self.learner.save(update_fields=['onboarding_status'])
        WizardIlrLearnerDetails.objects.filter(**self.scope).update(ilr_finalised_at=None, ilr_signed_snapshot=None)
        status, payload = self.request({'reviseIlr': True, 'expectedIlrFinalisedAt': ''})
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload['meta']['ilrCorrectionToken'])
        self.assertFalse(payload['meta']['ilrLegacyReadOnly'])
        self.assertEqual(payload['draft']['personalDetails']['signature'], '')
        archived = WizardIlrLearnerDetails.objects.get(**self.scope).ilr_signed_snapshot
        self.assertEqual(archived['personalDetails']['signature'], PERSONAL['signature'])
        self.assertTrue(archived['historical'])
        self.assertEqual(archived['finalisedAt'], '')

    def test_measure_next_request_cost_and_preservation(self):
        from enrolment_api.wizard_steps import read_plr
        draft = {**self.other, 'cvJob': {'highestQualification': 'Synthetic qualification'},
                 'skillsRadar': {'standardId': 'synthetic', 'assessments': {
                     f'K{i}': {'ksbId': f'K{i}', 'level': 'rarely', 'note': 'Synthetic note', 'evidenceFiles': []}
                     for i in range(20)}},
                 'plr': {'uln': '', 'records': [{'id': f'synthetic-{i}', 'placeOfStudy': 'Synthetic College',
                     'qualificationType': 'GCSE', 'subject': f'Synthetic subject {i}', 'credits': 0,
                     'recordType': 'Manual'} for i in range(10)]}}
        project_draft('apprenticeship', self.learner.pk, draft)
        row = ExtendedIlr.objects.get(**self.scope)
        draft['plr'] = read_plr('apprenticeship', self.learner.pk)
        row.wizard_draft = draft
        row.save(update_fields=['wizard_draft'])
        record_ids = list(WizardPlrRecord.objects.filter(**self.scope).order_by('id').values_list('id', flat=True))
        radar_ids = list(WizardKsbAssessment.objects.filter(**self.scope).order_by('id').values_list('id', flat=True))
        record_state = list(WizardPlrRecord.objects.filter(**self.scope).order_by('id').values_list('id', 'subject', 'grade', 'record_type', 'updated_at'))
        radar_state = list(WizardKsbAssessment.objects.filter(**self.scope).order_by('id').values_list('id', 'level', 'score', 'note', 'updated_at'))
        signed_before = WizardIlrLearnerDetails.objects.get(**self.scope).ilr_signed_snapshot
        with CaptureQueriesContext(connections['enrolment']) as content_queries:
            status, merged = self.request({'mergeDraft': True, 'draft': {
                'completedContentSteps': {'introduction': True, 'before-you-begin': True}}})
        self.assertEqual(status, 200, merged)
        for key in ('cvJob', 'skillsRadar', 'plr', 'policies', 'personalDetails'):
            self.assertEqual(merged['draft'].get(key), draft.get(key))
        self.assertEqual(WizardIlrLearnerDetails.objects.get(**self.scope).ilr_signed_snapshot, signed_before)
        self.assertFalse(any('Wizard_Plr' in query['sql'] or 'Wizard_Ksb_Assessment' in query['sql'] for query in content_queries))
        print('ISOLATED_CONTENT_NEXT_MEASUREMENT', json.dumps({'sql': len(content_queries), 'note': 'real PostgreSQL, no PLR/Radar projection; no live timing claim'}))
        status, invalid = self.request({'mergeDraft': True, 'draft': {}, 'finalizeIlr': True})
        self.assertEqual(status, 400, invalid)
        results = []
        with patch.object(extended_ilr, 'read_plr', side_effect=read_plr):
            for index in range(5):
                sending = deepcopy(draft)
                sending['policies'] = {'acknowledged': {'existing': index % 2 == 0}}
                started = perf_counter()
                with CaptureQueriesContext(connections['enrolment']) as queries:
                    status, payload = self.request({'draft': sending, 'answers': {'untouched': True}})
                self.assertEqual(status, 200, payload)
                results.append((len(queries), round((perf_counter() - started) * 1000, 2)))
        self.assertEqual(list(WizardPlrRecord.objects.filter(**self.scope).order_by('id').values_list('id', flat=True)), record_ids)
        self.assertEqual(list(WizardKsbAssessment.objects.filter(**self.scope).order_by('id').values_list('id', flat=True)), radar_ids)
        self.assertEqual(list(WizardPlrRecord.objects.filter(**self.scope).order_by('id').values_list('id', 'subject', 'grade', 'record_type', 'updated_at')), record_state)
        self.assertEqual(list(WizardKsbAssessment.objects.filter(**self.scope).order_by('id').values_list('id', 'level', 'score', 'note', 'updated_at')), radar_state)
        print('ISOLATED_NEXT_MEASUREMENT ' + json.dumps({'fixture': '20 radar answers, 10 PLR records; real ORM, other services mocked',
              'samples': [{'sql': count, 'ms': ms} for count, ms in results]}), flush=True)

    def test_changed_radar_answer_keeps_identity_score_evidence_and_other_answers(self):
        radar = {'skillsRadar': {'standardId': 'synthetic', 'assessments': {
            'K1': {'level': 'rarely', 'note': 'Original'}, 'K2': {'level': 'proficient'}}}}
        project_draft('apprenticeship', self.learner.pk, radar)
        first = WizardKsbAssessment.objects.get(**self.scope, ksb_id='K1')
        second = WizardKsbAssessment.objects.get(**self.scope, ksb_id='K2')
        radar['skillsRadar']['assessments']['K1'] = {'level': 'expert', 'note': 'Updated',
            'actionPlan': {'text': 'Synthetic plan', 'goal': 'Synthetic goal', 'dueDate': '2027-03-01'},
            'evidenceFiles': [{'path': 'synthetic/evidence.pdf'}]}
        project_draft('apprenticeship', self.learner.pk, radar)
        changed = WizardKsbAssessment.objects.get(**self.scope, ksb_id='K1')
        untouched = WizardKsbAssessment.objects.get(**self.scope, ksb_id='K2')
        self.assertEqual(changed.pk, first.pk)
        self.assertEqual((changed.level, changed.score, changed.note), ('expert', 7, 'Updated'))
        self.assertEqual(changed.evidence_files, [{'path': 'synthetic/evidence.pdf'}])
        self.assertEqual(changed.due_date.isoformat(), '2027-03-01')
        self.assertEqual(untouched.updated_at, second.updated_at)


try:
    connection = connections['enrolment']
    with connection.cursor() as cursor:
        cursor.execute('CREATE SCHEMA enrolment')
    with connection.schema_editor() as editor:
        for model in (EnrolmentUser, ExtendedIlr, WizardPersonalDetails, WizardIlrLearnerDetails,
                      WizardCvJob, WizardPolicyAck, WizardPlr, WizardPlrRecord, WizardSkillsRadar, WizardKsbAssessment):
            editor.create_model(model)
    result = TextTestRunner(verbosity=2).run(defaultTestLoader.loadTestsFromTestCase(CorrectionPersistence))
finally:
    connections.close_all()
    with psycopg.connect(config['url'], autocommit=True) as control:
        control.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(database)))
raise SystemExit(not result.wasSuccessful())
