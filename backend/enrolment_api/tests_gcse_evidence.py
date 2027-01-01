"""Synthetic certificates exercise the parser without accessing learner records."""
from unittest import skipUnless
from types import SimpleNamespace
from unittest.mock import patch

import pymupdf
from django.test import SimpleTestCase

from .cv_job_documents import normalise_gcse_choice, validate_gcse_submission
from .gcse_evidence import (
    UPLOADED_CERTIFICATES, PageText, _ocr_executable, assess_pages, evidence_results, read_pages,
)
from .gcse_vision import _read_vision, decide_vision_result

NAME = 'Alex Synthetic'
ENGLISH, MATHS = 'gcse-english', 'gcse-maths'
HEAD = 'AQA\nGeneral Certificate of Secondary Education\nAlex Synthetic\nJune 2025\n'
BOTH_YES = {'gcseEnglish': True, 'gcseMaths': True}


def certificate(*subjects, scanned=False):
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for y, line in enumerate(HEAD.splitlines(), 1):
            page.insert_text((65, y * 30 + 38), line, fontsize=17)
        for y, (subject, grade) in enumerate(subjects, 6):
            page.insert_text((65, y * 30 + 38), subject, fontsize=17)
            page.insert_text((380, y * 30 + 38), grade, fontsize=17)
        return page.get_pixmap(matrix=pymupdf.Matrix(3, 3)).tobytes('png') if scanned else pdf.tobytes()


class GcseExtractionTests(SimpleTestCase):
    def test_text_pdf_pairs_the_subject_and_grade_across_columns(self):
        result = assess_pages(read_pages(certificate(('English Language', 'C'), ('Mathematics', '5'))), ENGLISH, NAME)
        self.assertEqual([(result[key]['grade'], result[key]['level'], result[key]['status']) for key in (ENGLISH, MATHS)],
                         [('C', 2, 'accepted'), ('5', 2, 'accepted')])
        self.assertEqual(result[ENGLISH]['page'], 1)
        self.assertEqual(result[MATHS]['awardingBody'], 'AQA')

    @skipUnless(_ocr_executable(), 'Tesseract is not available on this test host')
    def test_tesseract_reads_grade_from_a_certificate_image(self):
        result = assess_pages(read_pages(certificate(('English Language', '5'), scanned=True)), ENGLISH, NAME)
        self.assertEqual(result[ENGLISH]['grade'], '5')
        self.assertEqual(result[ENGLISH]['method'], 'ocr')

    @skipUnless(_ocr_executable(), 'Tesseract is not available on this test host')
    def test_tesseract_reads_a_scanned_pdf_with_the_same_subject_rules(self):
        scanned = certificate(('English Language', '5'), ('Mathematics', '3'), scanned=True)
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_image(page.rect, stream=scanned)
            data = pdf.tobytes()
        result = assess_pages(read_pages(data), ENGLISH, NAME)
        self.assertEqual(result[ENGLISH]['status'], 'accepted')
        self.assertEqual(result[MATHS]['status'], 'below_grade')

    def test_wrong_slot_cannot_confirm_the_other_subject(self):
        result = assess_pages([PageText(1, HEAD + 'Mathematics 5')], ENGLISH, NAME)
        self.assertEqual(result, {ENGLISH: {'status': 'wrong_document', 'reason': 'subject_missing'}})

    def test_below_threshold_correct_certificate_keeps_the_grade_and_level(self):
        result = assess_pages([PageText(1, HEAD + 'English Language (9-1) 3 (THREE)\nEnglish Spoken Language Distinction')], ENGLISH, NAME)
        self.assertEqual((result[ENGLISH]['status'], result[ENGLISH]['grade'], result[ENGLISH]['level']),
                         ('below_grade', '3', 1))

    def test_unclear_or_provisional_results_cannot_claim_a_pass(self):
        for text, name in (
            (HEAD + 'English Language 5', 'Jamie Synthetic'),
            (HEAD + 'English Language 5\nEnglish Language 3', NAME),
            (HEAD + 'Provisional statement of results\nEnglish Language 5', NAME),
            (HEAD + 'English Language 5 (THREE)', NAME),
        ):
            with self.subTest(text=text, name=name):
                self.assertEqual(assess_pages([PageText(1, text)], ENGLISH, name)[ENGLISH]['status'], 'review')

    def test_shared_file_stops_counting_for_both_subjects_if_removed(self):
        results = assess_pages([PageText(1, HEAD + 'English Language A*\nMathematics 4')], ENGLISH, NAME)
        manifest = [{'id': 'proof', 'docKind': ENGLISH, 'path': 'approved/proof.pdf', 'gcseResults': results}]
        with patch('enrolment_api.cv_job_documents._saved_gcse_results', return_value=evidence_results(manifest)):
            self.assertEqual(normalise_gcse_choice('apprenticeship', 41, BOTH_YES)['functionalSkillsEnrol'],
                             UPLOADED_CERTIFICATES)
        with patch('enrolment_api.cv_job_documents._saved_gcse_results', return_value=evidence_results([])):
            saved = {**BOTH_YES, 'functionalSkillsEnrol': UPLOADED_CERTIFICATES}
            self.assertEqual(normalise_gcse_choice('apprenticeship', 41, saved)['functionalSkillsEnrol'], '')
            with self.assertRaisesMessage(ValueError, 'Upload your correct English GCSE'):
                validate_gcse_submission('apprenticeship', 41, saved)

    def test_submission_requires_learner_to_address_a_known_below_grade_result(self):
        results = assess_pages([PageText(1, HEAD + 'English Language 3\nMathematics 4')], ENGLISH, NAME)
        with patch('enrolment_api.cv_job_documents._saved_gcse_results', return_value=results):
            with self.assertRaisesMessage(ValueError, 'choose No for English'):
                validate_gcse_submission('apprenticeship', 41, BOTH_YES)
            validate_gcse_submission('apprenticeship', 41, {**BOTH_YES, 'gcseEnglish': False})

    def test_an_unreadable_ai_result_requires_new_evidence_before_submission(self):
        with patch('enrolment_api.cv_job_documents._saved_gcse_results', return_value={
            ENGLISH: {'status': 'review', 'method': 'ai', 'reason': 'grade_unclear'},
        }):
            with self.assertRaisesMessage(ValueError, 'Upload a clear copy of your English GCSE'):
                validate_gcse_submission('apprenticeship', 41, {'gcseEnglish': True})


class GcseVisionDecisionTests(SimpleTestCase):
    report = {
        'documentType': 'gcse_certificate',
        'candidateName': 'Alex Morgan Synthetic',
        'awardingBody': 'AQA',
        'awardYear': 2025,
        'results': [
            {'subject': 'English Language', 'printedGrade': '5', 'page': 1},
            {'subject': 'Mathematics', 'printedGrade': 'THREE', 'page': 1},
        ],
    }

    def test_ai_reads_the_result_and_the_grade_rule_decides_for_each_subject(self):
        result = decide_vision_result(self.report, ENGLISH, NAME, 1)
        self.assertEqual((result[ENGLISH]['status'], result[ENGLISH]['level']), ('accepted', 2))
        self.assertEqual((result[MATHS]['status'], result[MATHS]['level']), ('below_grade', 1))
        self.assertEqual(result[ENGLISH]['method'], 'ai')
        self.assertNotIn('candidateName', result[ENGLISH])

    def test_ai_cannot_confirm_another_name_an_unknown_grade_or_a_nonexistent_page(self):
        for report in (
            {**self.report, 'candidateName': 'Jamie Synthetic'},
            {**self.report, 'results': [{'subject': 'English Language', 'printedGrade': '65', 'page': 1}]},
            {**self.report, 'results': [{'subject': 'English Language', 'printedGrade': '4', 'page': 2}]},
        ):
            with self.subTest(report=report):
                self.assertEqual(decide_vision_result(report, ENGLISH, NAME, 1)[ENGLISH]['status'], 'review')

    def test_a_maths_only_image_in_the_english_slot_is_rejected_for_that_slot(self):
        report = {**self.report, 'results': self.report['results'][1:]}
        result = decide_vision_result(report, ENGLISH, NAME, 1)
        self.assertEqual(result, {ENGLISH: {'status': 'wrong_document', 'reason': 'subject_missing', 'method': 'ai'}})

    def test_a_shared_statement_reports_language_and_maths_without_claiming_final_certificates(self):
        report = {
            **self.report, 'documentType': 'provisional_results', 'awardingBody': None,
            'results': [
                {'subject': 'English Literature', 'printedGrade': '8', 'page': 1},
                {'subject': 'Mathematics', 'printedGrade': '6', 'page': 1},
                {'subject': 'English Language', 'printedGrade': '7', 'page': 1},
            ],
        }
        results = decide_vision_result(report, ENGLISH, NAME, 1)
        self.assertEqual(
            [(result['subject'], result['grade'], result['level'], result['status']) for result in results.values()],
            [('English Language', '7', 2, 'reported'), ('Mathematics', '6', 2, 'reported')],
        )
        manifest = [{'docKind': ENGLISH, 'path': 'approved/statement.pdf', 'gcseResults': results}]
        with patch('enrolment_api.cv_job_documents._saved_gcse_results', return_value=evidence_results(manifest)):
            self.assertNotIn('functionalSkillsEnrol', normalise_gcse_choice('apprenticeship', 41, BOTH_YES))
            validate_gcse_submission('apprenticeship', 41, BOTH_YES)
            with self.assertRaisesMessage(ValueError, 'English and Maths GCSEs are unconfirmed'):
                validate_gcse_submission('apprenticeship', 41, {**BOTH_YES, 'functionalSkillsEnrol': UPLOADED_CERTIFICATES})

    def test_the_extracted_statement_grade_is_visible_but_unverified_when_the_name_differs(self):
        report = {**self.report, 'documentType': 'provisional_results', 'candidateName': 'Jamie Synthetic'}
        results = decide_vision_result(report, ENGLISH, NAME, 1)
        self.assertEqual((results[ENGLISH]['status'], results[ENGLISH]['reason'], results[ENGLISH]['grade']),
                         ('review', 'name_unconfirmed', '5'))
        self.assertEqual(results[ENGLISH]['nameReview'], {'detectedName': 'Jamie Synthetic', 'learnerName': NAME})

    def test_the_raw_row_title_prevents_the_grade_from_another_subject_being_used(self):
        report = {
            **self.report,
            'results': [
                {'subject': 'Other', 'printedSubject': 'German Tier H', 'printedGrade': '4', 'page': 1},
                {'subject': 'English Language', 'printedSubject': 'English Language', 'qualificationType': 'other',
                 'printedGrade': 'A', 'page': 1},
                {'subject': 'English Language', 'printedSubject': 'German Tier H', 'printedGrade': '4', 'page': 1},
                {'subject': 'English Language', 'printedSubject': 'English Language', 'printedGrade': '7', 'page': 1},
                {'subject': 'Mathematics', 'printedSubject': 'Mathematics Option H', 'printedGrade': '6', 'page': 1},
            ],
        }
        result = decide_vision_result(report, ENGLISH, NAME, 1)
        self.assertEqual(result[ENGLISH]['grade'], '7')
        self.assertEqual(result[MATHS]['grade'], '6')

    def test_luna_reserves_the_output_for_transcription(self):
        with (patch.dict('os.environ', {'GCSE_AI_MODEL': 'gpt-6-luna'}),
              patch('enrolment_api.gcse_vision.OpenAI') as openai):
            request = openai.return_value.responses.create
            request.return_value = SimpleNamespace(status='completed', output_text='{}')
            self.assertEqual(_read_vision(['data:image/jpeg;base64,c3ludGhldGlj']), {})
        self.assertEqual(request.call_args.kwargs['reasoning'], {'effort': 'none'})
        self.assertFalse(request.call_args.kwargs['store'])
