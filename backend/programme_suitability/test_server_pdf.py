import re
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from pypdf import PdfReader

from .server_pdf import SECTION_TITLES, _radar_categories, _radar_colours, render_finalised_report, render_report


class ServerSuitabilityPdfTests(SimpleTestCase):
    def test_radar_colours_follow_the_questionnaire_scale(self):
        self.assertEqual([_radar_colours(score)[0] for score in (1, 3, 5, 7, 9, None)],
                         ['#15803D', '#65A30D', '#CA8A04', '#EA580C', '#B91C1C', '#64748B'])

    def test_finalised_entry_point_delegates_to_the_canonical_renderer(self):
        report = SimpleNamespace()
        with patch('programme_suitability.server_pdf.render_report', return_value=b'%PDF-canonical') as renderer:
            self.assertEqual(render_finalised_report(report), b'%PDF-canonical')
        renderer.assert_called_once_with(report)

    def test_finalised_pdf_uses_dates_approved_on_the_report(self):
        report = SimpleNamespace(
            status='finalised', practical_start_date='',
            source_snapshot={'programme': {'startDate': ''}},
            source_versions={'programmeDates': {
                'status': 'approved', 'startDate': '2026-12-30',
                'endDate': '2028-03-29', 'practicalTrainingEndDate': '2028-03-29',
                'apprenticeshipEndDate': '2028-06-29',
            }},
        )
        text = self.pdf_text(report)
        self.assertIn('Official programme start date 30 December 2026', text)
        self.assertIn('Practical training end date 29 March 2028', text)
        self.assertIn('Apprenticeship end date 29 June 2028', text)
        self.assertNotIn('Practical start date', text)

        # A stale snapshot must not replace the approved date.
        report.source_snapshot['programme']['startDate'] = '2026-12-01'
        self.assertIn('Official programme start date 30 December 2026', self.pdf_text(report))

    def test_unapproved_and_historical_dates_keep_the_frozen_snapshot(self):
        report = SimpleNamespace(
            status='draft', practical_start_date='',
            source_snapshot={'programme': {'startDate': '2026-12-01'}},
            source_versions={'programmeDates': {'status': 'approved', 'startDate': '2026-12-30'}},
        )
        self.assertIn('Practical start date 01 December 2026', self.pdf_text(report))
        report.status = 'finalised'
        report.source_versions = {'programmeDates': {'status': 'pending', 'startDate': '2026-12-30'}}
        self.assertIn('Practical start date 01 December 2026', self.pdf_text(report))
        report.source_versions = {}
        self.assertIn('Practical start date 01 December 2026', self.pdf_text(report))

    def test_render_uses_finalised_snapshot_and_excludes_private_metadata(self):
        report = SimpleNamespace(
            status='finalised', report_version=2, revision=3, finalised_at='2026-01-01',
            report_reference='RPL-TEST-1',
            relevant_prior_learning=False,
            reduction_justified=False,
            assessor_evidence_review='Saved assessor evidence review.',
            no_reduction_reason='',
            suitability_outcome='suitable',
            final_summary='Proceed with the full programme.',
            suitability_reviewed_at='2026-01-01',
            suitability_justification='Approved suitability narrative.',
            rpl_reviewed_at='2026-01-01',
            rpl_justification='Approved RPL narrative.',
            source_snapshot={
                'learner': {'id': '1601', 'reference': 'REF-1', 'jobTitle': 'Marketing Executive', 'employer': 'Synthetic Employer'},
                'programme': {'id': 'ME_L4', 'name': 'Marketing Executive Level 4', 'level': '4'},
                'programmeUnderstanding': [{'question': 'Q1', 'answer': 'Saved response'}],
                'programmeSuitability': {'responses': [{'group': 'Role', 'selectedOptions': [{'label': 'Campaign planning'}]}]},
                'skillsRadar': {'summary': [{'label': 'Communication', 'score': 7, 'answered': 2, 'total': 2}]},
                'trainingPlan': {'plannedHours': 368.25},
                'evidence': {'cv': {'status': 'provided', 'experience': 'Saved role experience.', 'extractedText': 'PRIVATE-CV-SECRET'}, 'qualifications': {'items': []}},
            },
            reductions=SimpleNamespace(all=lambda: []),
        )
        pdf = render_finalised_report(report)
        self.assertTrue(pdf.startswith(b'%PDF-'))
        text = '\n'.join(page.extract_text() or '' for page in PdfReader(BytesIO(pdf)).pages)
        for heading in SECTION_TITLES:
            self.assertIn(heading, text)
        self.assertIn('Kent Business College', text)
        self.assertIn('FINALISED', text)
        self.assertIn('Approved suitability narrative.', text)
        self.assertIn('Approved RPL narrative.', text)
        self.assertIn('Saved assessor evidence review.', text)
        self.assertIn('Proceed with the full programme.', text)
        self.assertNotIn('PRIVATE-CV-SECRET', text)
        self.assertNotRegex(text, re.compile(r'(?i)(extractedText|rplAiMetadata|suitabilityAiMetadata)'))

    def test_pending_draft_does_not_imply_an_approved_training_plan(self):
        for relevant, justified in ((None, None), (True, None)):
            with self.subTest(relevant=relevant):
                report = SimpleNamespace(
                    status='draft', source_snapshot={'trainingPlan': {'plannedHours': 200.35}},
                    relevant_prior_learning=relevant, reduction_justified=justified,
                )
                text = self.pdf_text(report)
                self.assertIn('RPL decision pending', text)
                self.assertIn('200.35 hours Pending decision Pending decision', text)
                self.assertNotIn('Full standard Training Plan', text)
                self.assertNotIn('No RPL reduction was approved', text)

    def test_no_reduction_retains_the_full_plan_only_when_recorded(self):
        for relevant, expected in ((False, 'No relevant prior learning'),
                                   (True, 'Relevant prior learning - no training reduction justified')):
            with self.subTest(relevant=relevant):
                report = SimpleNamespace(
                    status='finalised', source_snapshot={'trainingPlan': {'plannedHours': 200}},
                    relevant_prior_learning=relevant, reduction_justified=False,
                    no_reduction_reason='Verified evidence does not justify a reduction.',
                )
                text = self.pdf_text(report)
                self.assertIn(expected, text)
                self.assertIn('Full standard Training Plan retained. No RPL reduction was approved.', text)
                self.assertIn('200 hours 0 hours 200 hours', text)

        report.status = 'draft'
        text = self.pdf_text(report)
        self.assertIn('If finalised, the recorded decision would retain the full standard Training Plan.', text)
        self.assertNotIn('Full standard Training Plan retained', text)

    def test_approved_reduction_has_programme_totals_and_module_breakdown(self):
        rows = [
            SimpleNamespace(module_title='Applied knowledge', planned_hours=Decimal('50'),
                            reduced_hours=Decimal('12.25'), ksb_codes=['K1'], evidence='Verified certificate.'),
            SimpleNamespace(module_title='Professional skills', planned_hours=Decimal('20'),
                            reduced_hours=Decimal('0.05'), ksb_codes=['S3'], evidence='Verified portfolio.'),
        ]
        report = SimpleNamespace(
            status='finalised', source_snapshot={'trainingPlan': {'plannedHours': 200.35}},
            relevant_prior_learning=True, reduction_justified=True, reductions=SimpleNamespace(all=lambda: rows),
        )
        text = self.pdf_text(report)
        self.assertIn('Relevant prior learning - training reduction approved', text)
        self.assertIn('200.35 hours 12.3 hours 188.05 hours', text)
        self.assertIn('Applied knowledge 50 hours 12.25 hours 37.75 hours K1 Verified certificate.', text)
        self.assertIn('Professional skills 20 hours 0.05 hours 19.95 hours S3 Verified portfolio.', text)

        report.status = 'draft'
        text = self.pdf_text(report)
        self.assertIn('Relevant prior learning - training reduction proposed', text)
        self.assertIn('PROPOSED RPL REDUCTION', text)
        self.assertNotIn('training reduction approved', text)

    def test_zero_or_missing_programme_hours_are_distinct(self):
        report = SimpleNamespace(status='finalised', relevant_prior_learning=False, reduction_justified=False)
        for planned, expected in ((0, '0 hours 0 hours 0 hours'),
                                  (None, 'Not available 0 hours Not available')):
            with self.subTest(planned=planned):
                report.source_snapshot = {'trainingPlan': {'plannedHours': planned}}
                self.assertIn(expected, self.pdf_text(report))

    def test_draft_preview_shows_unapproved_narratives_without_claiming_approval(self):
        report = SimpleNamespace(status='draft', source_snapshot={},
            suitability_justification='Draft suitability explanation.', rpl_justification='Draft RPL explanation.')
        text = self.pdf_text(report)
        self.assertIn('Draft suitability explanation.', text)
        self.assertIn('Draft RPL explanation.', text)
        self.assertIn('DRAFT, AWAITING ASSESSOR APPROVAL', text)
        report.status = 'finalised'
        final = self.pdf_text(report)
        self.assertNotIn('Draft suitability explanation.', final)
        self.assertNotIn('Draft RPL explanation.', final)

    def test_saved_pathway_and_distinct_original_declarations(self):
        report = SimpleNamespace(status='draft', source_snapshot={'programmeSuitability': {'pathway': 'project-management'}})
        text = self.pdf_text(report)
        self.assertIn('PROGRAMME SUITABILITY PATHWAY Project Management', text)
        for statement in (
            'I have reviewed the evidence and approve the recorded assessment and training recommendation.',
            'The assessment and its outcome have been discussed with me, and I acknowledge this record.',
            'I have discussed the assessment and support the recorded programme recommendation.',
            'The parties confirm that they have reviewed this exact report version.',
            'Electronic signatures are recorded against the immutable issued PDF and its checksum.',
        ):
            self.assertIn(statement, text)

        report.source_snapshot = {'programmeSuitability': {'pathway': '  '}}
        self.assertNotIn('PROGRAMME SUITABILITY PATHWAY', self.pdf_text(report))

    @staticmethod
    def pdf_text(report):
        pages = PdfReader(BytesIO(render_report(report))).pages
        return ' '.join(' '.join(p.extract_text() or '' for p in pages).split())

    def test_three_radars_use_all_saved_category_responses_and_full_labels(self):
        long_label = 'Explain and apply the detailed professional requirements ' * 12 + 'UNTRUNCATED END.'
        items = [{'kind': kind, 'code': f'{prefix}{i + 1}', 'description': long_label if i == 0 else f'Saved {prefix}{i + 1}', 'score': score}
                 for kind, prefix, scores in [('Knowledge', 'K', [1] * 6 + [8]),
                                               ('Skill', 'S', [3] * 8), ('Behaviour', 'B', [9] * 9)]
                 for i, score in enumerate(scores)]
        report = SimpleNamespace(status='finalised', source_snapshot={'skillsRadar': {
            'scaleMaximum': 9, 'items': items,
            'summary': [{'label': 'Knowledge', 'score': 9}],  # Do not trust a stale summary.
        }})
        pdf = render_report(report)
        self.assertEqual(pdf, render_finalised_report(report))
        pages = PdfReader(BytesIO(pdf)).pages
        radar_page = next(page for page in pages if SECTION_TITLES[3] in page.extract_text())
        text = radar_page.extract_text()
        for value in ('Knowledge average', 'Skills average', 'Behaviours average', '2.0/9', '3.0/9', '9.0/9', 'K7', 'S8', 'B9'):
            self.assertIn(value, text)
        # Three grid polygons plus the complete score polygon in each category.
        operations = [op for _, op in radar_page.get_contents().operations]
        for sides in (7, 8, 9):
            polygon = [b'm', *([b'l'] * (sides - 1)), b'h']
            self.assertGreaterEqual(sum(operations[i:i + len(polygon)] == polygon for i in range(len(operations))), 4)
        full = ' '.join(' '.join(page.extract_text() for page in pages).split())
        self.assertIn(long_label, full)
        self.assertLess(full.index('UNTRUNCATED END.'), full.index(SECTION_TITLES[4]))
        for item in items:
            self.assertIn(item['code'], full)
        self.assertNotIn('first six', full)

    def test_missing_invalid_and_uncategorised_scores_are_not_zero_or_invented_averages(self):
        items = [{'code': 'B1', 'kind': 'behaviors', 'score': 7},
                 {'code': 'K1', 'kind': 'Knowledge', 'score': None},
                 {'code': 'S1', 'kind': 'Skills', 'score': 0},
                 {'code': 'S2', 'kind': 'Skills', 'score': float('nan')},
                 {'code': 'S3', 'kind': 'Skills', 'score': 10},
                 {'code': 'S4', 'kind': 'Skills', 'score': True},
                 {'code': 'unknown', 'kind': '', 'score': 9}]
        categories = _radar_categories(items)
        self.assertEqual([c['average'] for c in categories], [None, None, 7])
        report = SimpleNamespace(source_snapshot={'skillsRadar': {'items': items}})
        text = self.pdf_text(report)
        self.assertIn('7.0/9', text)
        self.assertIn('Not available', text)
        self.assertIn('Not answered', text)
        self.assertIn('unknown', text)  # Retained in the detailed table.
        self.assertNotIn('0.0/9', text)
        self.assertNotIn('9.0/9', text)

    def test_empty_evidence_does_not_substitute_category_summaries(self):
        report = SimpleNamespace(source_snapshot={'skillsRadar': {
            'summary': [{'label': 'Knowledge', 'score': 8}], 'items': []}})
        text = self.pdf_text(report)
        for category in ('Knowledge', 'Skills', 'Behaviours'):
            self.assertIn(category + ' average', text)
        self.assertIn('No saved scores', text)
        self.assertNotIn('8.0/9', text)

    def test_long_report_paginates_without_losing_approved_sections(self):
        report = SimpleNamespace(
            status='draft', report_reference='DRAFT', report_version=1, revision=4,
            finalised_at=None, practical_start_date='', relevant_prior_learning=False,
            reduction_justified=False, assessor_evidence_review='Reviewed evidence.',
            no_reduction_reason='', suitability_outcome='suitable', final_summary='Proceed.',
            suitability_reviewed_at='2026-01-01', suitability_justification='Suitable.',
            rpl_reviewed_at='2026-01-01', rpl_justification=('Long approved RPL narrative. ' * 400) + 'Narrative conclusion.',
            source_snapshot={
                'learner': {'name': 'Long Report Learner'},
                'programme': {'name': 'Marketing Executive Level 4'},
                'programmeUnderstanding': [
                    {'question': f'Question {index}', 'answer': ('Long saved response ' * 700) if index == 0 else ('A saved response ' * 12)}
                    for index in range(8)
                ],
                'programmeSuitability': {'responses': [{'group': f'Group {index}', 'answers': [f'Answer {index}', 'Second answer']} for index in range(30)]},
                'skillsRadar': {
                    'summary': [{'label': 'Knowledge', 'score': 7, 'answered': 60, 'total': 60}],
                    'items': [{'kind': 'Knowledge', 'code': f'K{index}', 'description': 'A saved skills radar item with descriptive content.', 'score': index % 9} for index in range(60)],
                },
                'evidence': {'cv': {'status': 'provided', 'documents': [{'filename': 'cv.pdf'}]}, 'qualifications': {'items': []}, 'plr': {'message': 'Not available'}},
                'trainingPlan': {'plannedHours': 368},
            },
            reductions=SimpleNamespace(all=lambda: []),
        )
        pdf = render_finalised_report(report)
        reader = PdfReader(BytesIO(pdf))
        text = '\n'.join(page.extract_text() or '' for page in reader.pages)
        self.assertGreater(len(reader.pages), 4)
        for heading in SECTION_TITLES:
            self.assertIn(heading, text)
        self.assertIn('Group 29', text)
        self.assertIn('K59', text)
        self.assertIn('Narrative conclusion.', ' '.join(text.split()))
        self.assertEqual(text.count('SKILLS RADAR & AVAILABLE EVIDENCE'), 1)
        self.assertIn('the detailed competency table appears below.', text)
