"""RPL Issue reads the selected wizard only; all writes use isolated SQLite."""
import copy
import inspect
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.db import DatabaseError
from django.test import RequestFactory, TestCase, override_settings

from learner_api import review_form
from learner_api.models import EnrolmentUser, EnrolmentReview
from enrolment_api.models import WizardPlr, WizardPlrRecord, ExtendedIlr
from enrolment_api.plr_record_changes import DELETED_KEY
from enrolment_api.wizard_steps import read_plr
from . import service
from .models import IssuedTemplate
from .registry import REVIEW_KEYS


class RplWizardPlrTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.factory = RequestFactory()
        self.people = [EnrolmentUser.all_learners.create(username=f'Synthetic RPL learner {tag}',
            email=f'rpl-{tag}@example.test', learner_type='apprenticeship', programme='Marketing Executive Level 4',
            learner_start_date='2030-01-01', learner_end_date='2031-01-01') for tag in ('A', 'B')]
        for person, uln, subject in zip(self.people, ('0012345678', '0012345679'), ('Synthetic Alpha', 'Synthetic Beta')):
            WizardPlr.objects.create(learner_kind='apprenticeship', learner_id=person.pk, uln=uln)
            WizardPlrRecord.objects.create(learner_kind='apprenticeship', learner_id=person.pk,
                record_ref='record', place_of_study='Synthetic College', qualification_type='Diploma', subject=subject,
                level='3', credits=0, grade='Pass', record_type='Imported', award_date='2025-01-01')
        for target, value in (('_case_owner_record', ('', '', None)), ('_slots_payload', {'reviews': []}),
                              ('_skills_radar_context', {})):
            patch.object(review_form, target, return_value=value).start()
        self.addCleanup(patch.stopall)

    def issue(self, person=None, action='prepare', initial=False):
        person = person or self.people[0]
        request = self.factory.post('/', json.dumps({'type': 'workspace', 'action': action}), content_type='application/json',
            **({'HTTP_X_DOCUMENT_ISSUE_MODE': 'initial'} if initial else {}))
        request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_superuser=False,
            get_username=lambda: 'synthetic-admin')
        request.login_account = SimpleNamespace(role='staff', is_active=True, display_name='Synthetic Admin',
            email='admin@example.test')
        request._dont_enforce_csrf_checks = True
        # Exercise the real initial-issue wrapper; staff permission is unchanged.
        view = review_form.issue_onboarding_review if initial else inspect.unwrap(review_form.issue_onboarding_review)
        return view(request, kind='apprenticeship', pk=person.pk)

    def review(self, person=None):
        return EnrolmentReview.objects.get(learner_id=(person or self.people[0]).pk, review_type='workspace')

    def test_issue_captures_each_learners_own_uln_and_records(self):
        for person in self.people:
            self.assertEqual(self.issue(person).status_code, 201)
            row = self.review(person)
            context = review_form._plr_context(row, person)
            wizard = read_plr('apprenticeship', person.pk)
            self.assertEqual(context['uln'], wizard['uln'])
            self.assertEqual(context['plrRecords'], wizard['records'])
            self.assertEqual(context['plrSource'], 'wizard')
        self.assertNotEqual(review_form._plr_context(self.review(), self.people[0]),
                            review_form._plr_context(self.review(self.people[1]), self.people[1]))

    def test_uses_effective_wizard_json_records_and_does_not_restore_deleted_records(self):
        person = self.people[0]
        ExtendedIlr.objects.create(learner_id=person.pk, learner_kind='apprenticeship', wizard_draft={
            'plr': {'records': [{'id': 'json-only', 'subject': 'Legacy JSON qualification'},
                                {'id': 'deleted', 'subject': 'Must not return'}]}, DELETED_KEY: {'deleted': {}}})
        self.assertEqual(self.issue().status_code, 201)
        context = review_form._plr_context(self.review(), person)
        self.assertEqual(context['plrRecords'], read_plr('apprenticeship', person.pk)['records'])
        self.assertEqual({r['id'] for r in context['plrRecords']}, {'record', 'json-only'})
        self.assertEqual(next(r for r in context['plrRecords'] if r['id'] == 'record')['credits'], 0)

    def test_empty_uln_and_records_are_valid(self):
        person = self.people[0]
        WizardPlr.objects.filter(learner_id=person.pk).update(uln=None)
        WizardPlrRecord.objects.filter(learner_id=person.pk).delete()
        self.assertEqual(self.issue().status_code, 201)
        self.assertEqual(review_form._plr_context(self.review(), person), {'uln': '', 'plrRecords': [], 'plrSource': 'wizard'})

    def test_issued_context_is_frozen_and_does_not_query_current_plr(self):
        self.assertEqual(self.issue().status_code, 201)
        row = self.review(); before = review_form._plr_context(row, self.people[0])
        WizardPlrRecord.objects.filter(learner_id=self.people[0].pk).update(subject='Later edit')
        WizardPlr.objects.filter(learner_id=self.people[0].pk).update(uln=None)
        with patch('enrolment_api.wizard_steps.read_plr', side_effect=AssertionError('No historical reread')):
            self.assertEqual(review_form._plr_context(row, self.people[0]), before)

    def test_final_issue_preserves_the_reviewed_plr_snapshot_and_issues_the_prepared_copy(self):
        self.assertEqual(self.issue(initial=True).status_code, 201)
        row = self.review(); row.form_completed = True; row.save()
        WizardPlrRecord.objects.filter(learner_id=self.people[0].pk).update(subject='Latest before Issue')
        response = self.issue(action='finalize', initial=True)
        self.assertEqual(response.status_code, 200, response.content)
        row.refresh_from_db(); self.assertEqual(row.status, EnrolmentReview.STATUS_ISSUED)
        self.assertEqual(review_form._plr_context(row, self.people[0])['plrRecords'][0]['subject'], 'Synthetic Alpha')
        self.assertEqual(IssuedTemplate.objects.count(), 1)
        retry = self.issue(action='finalize', initial=True)
        self.assertEqual(retry.status_code, 201)
        self.assertEqual(json.loads(retry.content)['issuedDocumentSnapshot']['plrRecords'][0]['subject'], 'Synthetic Alpha')

    def test_signed_snapshot_wins_and_is_never_replaced(self):
        self.assertEqual(self.issue().status_code, 201)
        row = self.review(); binding = service.binding_for(REVIEW_KEYS['workspace'], row)
        binding.review_snapshot = {'uln': '1234567890', 'plrRecords': [{'subject': 'Historical signed record'}]}
        binding.save(); row.learner_signature = 'historical'; row.save()
        before = copy.deepcopy(binding.review_snapshot)
        service.bind_review_issue(row, self.people[0])
        binding.refresh_from_db(); self.assertEqual(binding.review_snapshot, before)
        self.assertEqual(review_form._plr_context(row, self.people[0]), before)

    def test_lookup_failure_does_not_issue_fake_empty_records(self):
        with patch('enrolment_api.wizard_steps.read_plr', return_value={'loadError': 'PLR unavailable'}):
            response = self.issue()
        self.assertEqual(response.status_code, 409)
        self.assertFalse(IssuedTemplate.objects.exists()); self.assertFalse(EnrolmentReview.objects.exists())

    def test_legacy_read_failure_is_local_and_not_an_empty_list(self):
        row = EnrolmentReview(learner_id=self.people[0].pk, learner_kind='apprenticeship', review_type='workspace')
        with patch('enrolment_api.wizard_steps.read_uln', side_effect=DatabaseError('private details')):
            context = review_form._plr_context(row, self.people[0])
        self.assertTrue(context['plrLoadError']); self.assertIsNone(context['plrRecords'])
        self.assertNotIn('private details', json.dumps(context))

    def test_non_rpl_review_never_reads_plr(self):
        row = EnrolmentReview(learner_id=self.people[0].pk, learner_kind='apprenticeship', review_type='eligibility-review')
        with patch('enrolment_api.wizard_steps.read_plr', side_effect=AssertionError('Unrelated section')):
            self.assertEqual(review_form._plr_context(row, self.people[0]), {})

    def test_final_issue_uses_its_reviewed_snapshot_when_the_live_wizard_is_unavailable(self):
        self.assertEqual(self.issue().status_code, 201)
        row = self.review(); row.form_completed = True; row.save()
        before = review_form._plr_context(row, self.people[0])
        with patch('enrolment_api.wizard_steps.read_plr', return_value={'loadError': 'PLR unavailable'}):
            response = self.issue(action='finalize', initial=True)
        self.assertEqual(response.status_code, 200, response.content)
        row.refresh_from_db(); self.assertEqual(row.status, EnrolmentReview.STATUS_ISSUED)
        self.assertEqual(review_form._plr_context(row, self.people[0]), before)

    def test_failed_legacy_plr_blocks_its_save_but_allows_other_review_sections(self):
        person = self.people[0]
        row = EnrolmentReview.objects.create(learner_id=person.pk, learner_kind='apprenticeship',
            review_type='workspace', event_key='legacy-review', status=EnrolmentReview.STATUS_BOOKED)
        with patch.object(review_form, '_lookup', return_value=(person, row, None, None)), \
             patch.object(review_form, 'sync_review_detail'), \
             patch('enrolment_api.wizard_steps.read_plr', return_value={'loadError': 'PLR unavailable'}):
            for section, expected in (('plr', 503), ('comments', 200)):
                request = self.factory.patch('/', json.dumps({'answers': {section: {'text': 'Synthetic comment'}}}), content_type='application/json')
                request.login_account = SimpleNamespace(role='admin')
                response = inspect.unwrap(review_form.enrolment_review_form)(request, kind='apprenticeship', pk=person.pk, event_key=row.event_key)
                self.assertEqual(response.status_code, expected, response.content)
            payload = json.loads(response.content)
            self.assertIsNone(payload['plrRecords']); self.assertTrue(payload['plrLoadError'])
        row.refresh_from_db(); self.assertNotIn('plr', row.form_answers)
        self.assertEqual(row.form_answers['comments']['text'], 'Synthetic comment')

    def test_one_learners_review_cannot_read_another_learners_plr(self):
        row = EnrolmentReview(learner_id=self.people[0].pk, learner_kind='apprenticeship', review_type='workspace')
        with self.assertRaises(ValueError):
            review_form._plr_context(row, self.people[1])

    @override_settings(DOCUMENT_BRANDED_PDF_ENABLED=True)
    def test_real_pdf_renderer_contains_the_issued_wizard_records(self):
        import fitz
        from . import pdf_artifacts as pdf
        WizardPlrRecord.objects.filter(learner_id=self.people[0].pk).update(subject='Synthetic issued qualification')
        response = self.issue(initial=True)
        self.assertEqual(response.status_code, 201, response.content)
        row = self.review(); row.form_completed = True; row.save()
        WizardPlrRecord.objects.filter(learner_id=self.people[0].pk).update(subject='Later wizard edit must not replace reviewed data')
        self.assertEqual(self.issue(action='finalize', initial=True).status_code, 200)
        data = review_form._serialize_form(self.review(), self.people[0], None)
        document = fitz.open(stream=pdf.render({'template': data['template'], 'data': data}), filetype='pdf')
        text = ' '.join('\n'.join(page.get_text() for page in document).split())
        self.assertIn('0012345678', text)
        self.assertIn('Synthetic issued qualification', text)
        self.assertNotIn('Later wizard edit', text)
        self.assertNotIn('Synthetic Beta', text)
