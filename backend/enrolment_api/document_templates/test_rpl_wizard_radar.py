"""Wizard Skills Radar -> RPL Issue; synthetic SQLite fixtures, no networking."""
import copy
import json
from unittest.mock import patch

from django.db import DatabaseError, connection
from django.test import TestCase, override_settings

from learner_api import review_form
from learner_api.models import EnrolmentReview
from enrolment_api.models import ExtendedIlr, WizardKsbAssessment, WizardSkillsRadar
from enrolment_api.skills_radar import service as radar_service
from enrolment_api.skills_radar.catalogue import initial, version, KEY
from . import service
from . import test_rpl_wizard_plr as plr_fixtures
from .models import IssuedTemplate

REAL_CONTEXT = review_form._skills_radar_context


class RplWizardRadarTests(TestCase):
    databases = {'default', 'enrolment'}
    issue = plr_fixtures.RplWizardPlrTests.issue
    review = plr_fixtures.RplWizardPlrTests.review

    def setUp(self):
        plr_fixtures.RplWizardPlrTests.setUp(self)
        patch.object(review_form, '_skills_radar_context', side_effect=REAL_CONTEXT).start()
        self.published = patch.object(radar_service, 'published', return_value=(1, {})).start()
        self.catalogue = initial('ME_L4')
        self.question = self.catalogue['records'][0]
        self.set_answers(self.people[0], 'never', 'Synthetic learner A note')
        self.set_answers(self.people[1], 'champion', 'Synthetic learner B note')

    def set_answers(self, person, level, note=''):
        ExtendedIlr.objects.update_or_create(learner_kind='apprenticeship', learner_id=person.pk,
            defaults={'wizard_draft': {'skillsRadar': {'standardId': 'standard:synthetic',
                'assessments': {self.question['id']: {'level': level, 'note': note}}}}})

    def context(self, person=None):
        person = person or self.people[0]
        return REAL_CONTEXT(self.review(person), person)

    def test_issue_captures_independent_ratings_and_question_text_for_each_learner(self):
        for person, score, level, note in zip(self.people, (1, 9), ('never', 'champion'),
                ('Synthetic learner A note', 'Synthetic learner B note')):
            self.assertEqual(self.issue(person).status_code, 201)
            data = self.context(person)
            self.assertEqual(data['skillsRadarSource'], 'wizard')
            radar = data['skillsRadar']
            self.assertEqual((radar['answered'], radar['total'], radar['maxScore']), (1, len(self.catalogue['records']), 9))
            answer = next(i for i in radar['items'] if i['ksbId'] == self.question['id'])
            self.assertEqual((answer['score'], answer['level'], answer['note']), (score, level, note))
            self.assertEqual((answer['codes'], answer['title']), ([self.question['code']], self.question['description']))

    def test_prefers_saved_wizard_json_to_an_older_projection_without_writing_either(self):
        person = self.people[1]
        row = WizardKsbAssessment.objects.create(learner_kind='apprenticeship', learner_id=person.pk,
            ksb_id=self.question['id'], level='never', score=1)
        before = copy.deepcopy(ExtendedIlr.objects.get(learner_id=person.pk).wizard_draft)
        self.assertEqual(self.issue(person).status_code, 201)
        self.assertEqual(self.context(person)['skillsRadar']['items'][0]['score'], 9)
        row.refresh_from_db(); self.assertEqual(row.level, 'never')
        self.assertEqual(ExtendedIlr.objects.get(learner_id=person.pk).wizard_draft, before)

    def test_legacy_per_step_answers_are_used_when_no_json_assessment_exists(self):
        person = self.people[0]
        ExtendedIlr.objects.filter(learner_id=person.pk).update(wizard_draft={})
        WizardSkillsRadar.objects.create(learner_kind='apprenticeship', learner_id=person.pk, standard_id='standard:synthetic')
        WizardKsbAssessment.objects.create(learner_kind='apprenticeship', learner_id=person.pk,
            ksb_id=self.question['id'], level='frequently', score=6, note='Legacy saved note')
        self.assertEqual(self.issue().status_code, 201)
        answer = self.context()['skillsRadar']['items'][0]
        self.assertEqual((answer['score'], answer['note']), (4, 'Legacy saved note'))

    def test_uses_the_saved_question_version_instead_of_newer_published_text(self):
        old = copy.deepcopy(self.catalogue)
        old['records'][0]['description'] = 'Synthetic saved question wording'
        old['version'] = version('ME_L4', old['records'])
        with connection.cursor() as cursor:
            cursor.execute('INSERT INTO enrolment."Wizard_Form_Layouts" ("Layout") VALUES (%s)', [json.dumps({KEY: {'ME_L4': old}})])
        stored = ExtendedIlr.objects.get(learner_id=self.people[0].pk)
        stored.wizard_draft['skillsRadar']['catalogueVersions'] = {'ME_L4': old['version']}; stored.save()
        newer = copy.deepcopy(old); newer['records'][0]['description'] = 'Unrelated newer wording'
        newer['version'] = version('ME_L4', newer['records'])
        self.published.return_value = (2, {KEY: {'ME_L4': newer}})
        self.assertEqual(self.issue().status_code, 201)
        self.assertEqual(self.context()['skillsRadar']['items'][0]['title'], 'Synthetic saved question wording')
        self.assertEqual(self.context()['skillsRadar']['catalogueVersion'], old['version'])

    def test_final_issue_preserves_reviewed_answers_and_stays_frozen_on_wizard_edits(self):
        self.assertEqual(self.issue(initial=True).status_code, 201)
        self.set_answers(self.people[0], 'expert', 'Latest before Issue')
        row = self.review(); row.form_completed = True; row.save()
        self.assertEqual(self.issue(action='finalize', initial=True).status_code, 200)
        frozen = self.context()
        self.assertEqual(frozen['skillsRadar']['items'][0]['score'], 1)
        self.set_answers(self.people[0], 'never', 'Later wizard edit')
        with patch.object(radar_service, 'learner_payload', side_effect=AssertionError('No historical lookup')):
            self.assertEqual(self.context(), frozen)

    def test_signed_history_keeps_its_original_assessment(self):
        self.assertEqual(self.issue().status_code, 201)
        row = self.review(); binding = service.binding_for('review-rpl', row)
        historical = {'skillsRadar': {'items': [], 'answered': 0, 'total': 0, 'standardId': 'old', 'standardLabel': 'Old'}}
        binding.review_snapshot = historical; binding.save()
        row.admin_signature = 'historical mark'; row.save()
        service.bind_review_issue(row, self.people[0])
        self.assertEqual(self.context(), historical)

    def test_no_assessment_is_valid_and_is_not_an_error(self):
        ExtendedIlr.objects.filter(learner_id=self.people[0].pk).update(wizard_draft={})
        self.assertEqual(self.issue().status_code, 201)
        self.assertEqual(self.context()['skillsRadar']['items'], [])
        self.assertEqual(self.context()['skillsRadar']['answered'], 0)

    def test_read_failure_is_explicit_and_cannot_issue_an_empty_assessment(self):
        self.published.side_effect = DatabaseError('sensitive learner or connection details')
        row = EnrolmentReview(learner_id=self.people[0].pk, learner_kind='apprenticeship', review_type='workspace')
        context = REAL_CONTEXT(row, self.people[0])
        self.assertIsNone(context['skillsRadar']); self.assertTrue(context['skillsRadarLoadError'])
        self.assertNotIn('sensitive', json.dumps(context))
        self.assertEqual(self.issue().status_code, 409)
        self.assertFalse(IssuedTemplate.objects.exists()); self.assertFalse(EnrolmentReview.objects.exists())

    def test_non_rpl_review_does_not_read_skills_radar(self):
        row = EnrolmentReview(learner_id=self.people[0].pk, learner_kind='apprenticeship', review_type='eligibility-review')
        with patch.object(radar_service, 'published', side_effect=AssertionError('Unrelated section')):
            self.assertEqual(REAL_CONTEXT(row, self.people[0]), {})

    @override_settings(DOCUMENT_BRANDED_PDF_ENABLED=True)
    def test_real_pdf_contains_this_learners_saved_assessment_and_note(self):
        import fitz
        from . import pdf_artifacts as pdf
        self.assertEqual(self.issue(initial=True).status_code, 201)
        data = review_form._serialize_form(self.review(), self.people[0], None)
        document = fitz.open(stream=pdf.render({'template': data['template'], 'data': data}), filetype='pdf')
        text = ' '.join('\n'.join(page.get_text() for page in document).split())
        self.assertIn('Never (1/9)', text)
        self.assertIn('Synthetic learner A note', text)
        self.assertNotIn('Synthetic learner B note', text)
