import os
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from .cv_answer_review import review_answers


@override_settings(OPENAI_API_KEY='synthetic-key')
class CvAnswerReviewTests(SimpleTestCase):
    def review(self, *, layout=None, has_cv=False, custom=None, field_key=None, review_tokens=None, **cv):
        draft = {
            'cvJob': {
                'programmeUnderstanding': 'I will learn how to plan and measure campaigns.',
                'careerProgression': 'I want to manage campaigns independently.',
                'jobRoleRelevance': 'As a marketing assistant I report on campaign performance.',
                'experienceText': 'I write campaign reports and schedule email campaigns.',
                'highestQualification': 'BA',
                'highestQualificationField': 'Film',
                'hasFieldQualification': False,
                **cv,
            },
            'custom': custom or {},
        }
        return review_answers(layout, draft, {}, has_cv=has_cv, programme='Marketing Executive',
                              scope=('apprenticeship', 1), field_key=field_key, review_tokens=review_tokens)

    @patch.dict(os.environ, {'CV_ANSWERS_AI_ENABLED': '0'})
    def test_experience_requires_text_or_a_saved_cv(self):
        for value in ('', 'N/A'):
            with self.subTest(value=value):
                self.assertEqual(self.review(experienceText=value)['feedback']['experienceText']['level'], 'error')
                self.assertEqual(self.review(experienceText=value, has_cv=True)['feedback'], {})
        self.assertEqual(self.review()['feedback'], {})

    @patch.dict(os.environ, {'CV_ANSWERS_AI_ENABLED': '1'})
    @patch('enrolment_api.cv_answer_review._ai_verdicts')
    def test_local_failures_are_reported_together_before_calling_ai(self, ai):
        result = self.review(jobRoleRelevance='!!!', highestQualification='https://example.test/',
                             highestFieldQualification='qwerty', hasFieldQualification=True)
        self.assertEqual(set(result['feedback']), {'jobRoleRelevance', 'highestQualification', 'highestFieldQualification'})
        ai.assert_not_called()

    @patch.dict(os.environ, {'CV_ANSWERS_AI_ENABLED': '1', 'CV_ANSWERS_AI_MODEL': 'synthetic-model'})
    @patch('enrolment_api.cv_answer_review.cache')
    @patch('enrolment_api.cv_answer_review._ai_verdicts')
    def test_one_batch_includes_visible_questions_and_uses_configured_model(self, ai, cache):
        layout = {
            'texts': {'cv.careerProgression.label': 'How will this support your goals?'},
            'steps': [{'slug': 'cv-job', 'items': [
                {'key': 'cf_context', 'type': 'multi_line', 'label': 'What else should we know?'},
                {'key': 'cf_hidden', 'type': 'single_line', 'hidden': True},
            ]}],
        }
        cache.get.return_value = None

        def classify(programme, questions, model):
            self.assertEqual(programme, 'Marketing Executive')
            self.assertEqual(model, 'synthetic-model')
            fields = {item['key']: item for item in questions}
            self.assertEqual(fields['careerProgression']['question'], 'How will this support your goals?')
            self.assertEqual(fields['highestQualification']['answer'], 'BA')
            self.assertTrue(fields['highestQualification']['short'])
            self.assertNotIn('experienceText', fields)
            self.assertNotIn('highestFieldQualification', fields)
            self.assertNotIn('cf_hidden', fields)
            return {**dict.fromkeys(fields, 'ok'), 'careerProgression': 'detail',
                    'jobRoleRelevance': 'uncertain', 'cf_context': 'unrelated'}

        ai.side_effect = classify
        result = self.review(layout=layout, has_cv=True, experienceText='N/A',
                             custom={'cf_context': 'Some text', 'cf_hidden': 'Secret'})
        self.assertEqual({key: value['level'] for key, value in result['feedback'].items()},
                         {'careerProgression': 'warning', 'cf_context': 'error'})
        ai.assert_called_once()
        cache.set.assert_called_once()

    @patch.dict(os.environ, {'CV_ANSWERS_AI_ENABLED': '1'})
    @patch('enrolment_api.cv_answer_review.cache')
    @patch('enrolment_api.cv_answer_review._ai_verdicts', side_effect=ValueError('Incomplete response'))
    def test_model_failure_allows_progress(self, ai, cache):
        cache.get.return_value = None
        with self.assertLogs('enrolment_api.cv_answer_review', level='WARNING'):
            result = self.review()
        self.assertEqual(result, {'feedback': {}, 'aiUnavailable': True})

    @patch.dict(os.environ, {'CV_ANSWERS_AI_ENABLED': '1'})
    @patch('enrolment_api.cv_answer_review.cache')
    @patch('enrolment_api.cv_answer_review._ai_verdicts')
    def test_blur_reviews_one_answer_and_next_only_sends_new_or_unchecked_answers(self, ai, cache):
        cache.get.return_value = None

        def classify(_programme, fields, _model):
            return {field['key']: 'gibberish' if field['answer'] == 'lkokopkoklk' else 'ok' for field in fields}

        ai.side_effect = classify
        review = self.review(field_key='jobRoleRelevance', jobRoleRelevance='lkokopkoklk', careerProgression='!!!')
        self.assertEqual(set(review['feedback']), {'jobRoleRelevance'})
        self.assertEqual([field['key'] for field in ai.call_args.args[1]], ['jobRoleRelevance'])

        tokens = {'jobRoleRelevance': review['reviewToken']}
        result = self.review(review_tokens=tokens, jobRoleRelevance='lkokopkoklk')
        self.assertEqual(result['feedback']['jobRoleRelevance']['level'], 'error')
        ai.assert_called_once()

        result = self.review(review_tokens=tokens, jobRoleRelevance='I report on the email campaigns I schedule.')
        self.assertEqual(result['feedback'], {})
        self.assertIn('jobRoleRelevance', [field['key'] for field in ai.call_args.args[1]])

        result = self.review(review_tokens=result['reviewTokens'], jobRoleRelevance='I report on the email campaigns I schedule.',
                             careerProgression='I want to lead marketing projects.')
        self.assertEqual(result['feedback'], {})
        self.assertEqual([field['key'] for field in ai.call_args.args[1]], ['careerProgression'])
