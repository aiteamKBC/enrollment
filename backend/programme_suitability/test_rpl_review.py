"""Report-only assessment regression tests; the runner forbids external networking."""
from copy import deepcopy
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
import json

from django.test import SimpleTestCase, TestCase, RequestFactory, override_settings

from .rpl_review import calculate, catalogue_baseline
from .rpl_report import _save_report, _report_json, ReportInputError, refresh_rpl_evidence, rpl_calculations, _render_draft_preview, _proposal_preview
from .test_rpl_report import base_payload, source_snapshot


def baseline():
    snapshot = source_snapshot()
    modules = [dict(moduleId=key, title=f'Synthetic {key}', plannedHours=hours,
                    ksbCodes=['K1'], deliveryId=f'{key}-home', revisionId=f'{key}-revision')
               for key, hours in [('a', '138.00'), ('b', '109.99'), ('c', '110.01')]]
    offers = [dict(id=f'{key}-home', moduleId=key, requiredModuleId=key, revisionId=f'{key}-revision',
                   programmeId='p', cohortId='home', cohortName='Home', home=True, equivalence='verified',
                   plannedHours=hours, start=start, end=end)
              for key, hours, start, end in [('a', '138.00', '2027-02-01', '2027-06-20'),
                                             ('b', '109.99', '2027-06-21', '2027-09-26'),
                                             ('c', '110.01', '2027-09-28', '2028-01-04')]]
    offers.append(dict(id='c-alternative', moduleId='different-c', requiredModuleId='c',
                       revisionId='alternative-pinned', programmeId='p', cohortId='other', cohortName='Other',
                       home=False, equivalence='unverified', plannedHours='98.26', start='2027-06-10', end='2027-09-15'))
    snapshot['trainingPlan'] = dict(source='programme_structure', available=True, modules=modules,
        plannedHours='358.00', deliveries=offers, pricing={'originalPrice': '6000.00', 'epaCost': '900.00'})
    return snapshot


class DevelopmentProposalPreviewTests(SimpleTestCase):
    def test_submitted_snapshot_has_priority_without_reading_draft(self):
        submitted = {'saved': {'selections': []}, 'status': 'provisional'}
        with patch('programme_suitability.rpl_report.ExtendedIlr.objects') as drafts:
            result = _proposal_preview('apprenticeship', 1, SimpleNamespace(review={'yourModulesProposal': submitted}))
        self.assertEqual(result, {'source': 'submitted', 'proposal': submitted})
        drafts.filter.assert_not_called()

    def test_both_debug_and_explicit_flag_are_required(self):
        for debug, enabled in [(False, False), (False, True), (True, False)]:
            with self.subTest(debug=debug, enabled=enabled), override_settings(DEBUG=debug, RPL_DEVELOPMENT_PROPOSAL_PREVIEW_ENABLED=enabled), patch('programme_suitability.rpl_report.ExtendedIlr.objects') as drafts:
                self.assertIsNone(_proposal_preview('apprenticeship', 1, None))
                drafts.filter.assert_not_called()

    @override_settings(DEBUG=True, RPL_DEVELOPMENT_PROPOSAL_PREVIEW_ENABLED=True)
    def test_finalised_report_does_not_read_live_proposals(self):
        with patch('programme_suitability.rpl_report.ExtendedIlr.objects') as drafts:
            self.assertIsNone(_proposal_preview('apprenticeship', 1, None, SimpleNamespace(status='finalised')))
        drafts.filter.assert_not_called()

    @override_settings(DEBUG=True, RPL_DEVELOPMENT_PROPOSAL_PREVIEW_ENABLED=True)
    def test_draft_resolution_reuses_screening_and_validation_without_writes(self):
        data = {'status': 'ready', 'modules': []}
        state = {'excludedModuleIds': ['b']}
        saved = {'contextKey': 'current', 'selections': [], 'complete': False}
        with patch('programme_suitability.rpl_report.ExtendedIlr.objects') as drafts, patch('programme_suitability.your_modules.learner_data', return_value=data) as resolve, patch('programme_suitability.your_modules_proposal.context', return_value=state) as screen, patch('programme_suitability.your_modules_proposal.validate') as validate:
            drafts.filter.return_value.values_list.return_value.first.return_value = saved
            result = _proposal_preview('apprenticeship', 1, None)
        resolve.assert_called_once_with('apprenticeship', 1, require_layout=False)
        screen.assert_called_once_with('apprenticeship', 1, data)
        validate.assert_called_once_with(data, state, saved)
        self.assertEqual(result['source'], 'development_draft')
        self.assertEqual(result['proposal']['saved'], saved)
        self.assertNotIn('submittedAt', result['proposal'])
        drafts.create.assert_not_called()
        drafts.update.assert_not_called()

    @override_settings(DEBUG=True, RPL_DEVELOPMENT_PROPOSAL_PREVIEW_ENABLED=True)
    def test_stale_draft_is_not_presented_as_valid_evidence(self):
        from .your_modules_proposal import ProposalError
        with patch('programme_suitability.rpl_report.ExtendedIlr.objects') as drafts, patch('programme_suitability.your_modules.learner_data', return_value={'status': 'ready'}), patch('programme_suitability.your_modules_proposal.context', return_value={'excludedModuleIds': ['b']}), patch('programme_suitability.your_modules_proposal.validate', side_effect=ProposalError('Review Your Modules again')):
            drafts.filter.return_value.values_list.return_value.first.return_value = {'contextKey': 'stale'}
            result = _proposal_preview('apprenticeship', 1, None)
        self.assertNotIn('proposal', result)
        self.assertEqual(result['message'], 'Review Your Modules again')


class RplCalculationTests(SimpleTestCase):
    def test_approved_example_keeps_suggestion_unconfirmed(self):
        result = calculate(baseline(), [{'moduleId': 'b', 'reducedHours': '109.99'}])
        self.assertEqual(result['originalHours'], '358.00')
        self.assertEqual(result['remainingHours'], '248.01')
        self.assertEqual(result['suggestedDiscount'], '1566.90')
        self.assertEqual(result['suggestedAdjustedPrice'], '4433.10')
        self.assertIsNone(result['confirmedDiscount'])
        self.assertIsNone(result['adjustedPrice'])
        self.assertEqual(result['epaCost'], '900.00')
        self.assertAlmostEqual(float(result['reductionPercentage']), 30.723463687, places=7)

    def test_alternative_difference_is_not_an_rpl_discount(self):
        result = calculate(baseline(), [{'moduleId': 'b', 'reducedHours': '109.99'}],
                           [{'moduleId': 'c', 'deliveryId': 'c-alternative'}])
        self.assertEqual(result['deliveryHoursDifference'], '-11.75')
        self.assertEqual(result['projectedDeliveryHours'], '236.26')
        self.assertEqual(result['reductionHours'], '109.99')
        self.assertEqual(result['suggestedDiscount'], '1566.90')
        self.assertEqual(result['selectedDeliveries'][0]['revisionId'], 'alternative-pinned')

    def test_partial_multiple_and_standard_calculations(self):
        standard = calculate(baseline(), [])
        self.assertEqual(standard['remainingHours'], '358.00')
        self.assertEqual(standard['suggestedDiscount'], '0.00')
        result = calculate(baseline(), [{'moduleId': 'a', 'reducedHours': '.01'}, {'moduleId': 'b', 'reducedHours': '10.02'}])
        self.assertEqual(result['remainingHours'], '347.97')
        self.assertEqual(result['reductionHours'], '10.03')

    def test_explicit_suggestion_or_manual_override(self):
        rows = [{'moduleId': 'b', 'reducedHours': '109.99'}]
        key = calculate(baseline(), rows)['contextKey']
        confirmed = calculate(baseline(), rows, confirmed='1566.90', context=key)
        self.assertEqual(confirmed['adjustedPrice'], '4433.10')
        manual = calculate(baseline(), rows, confirmed='1000', reason='Assessor agreed adjustment', context=key)
        self.assertEqual(manual['adjustedPrice'], '5000.00')
        self.assertEqual(manual['financialReason'], 'Assessor agreed adjustment')
        zero = calculate(baseline(), rows, confirmed='0', reason='No monetary reduction agreed', context=key)
        self.assertEqual(zero['confirmedDiscount'], '0')
        self.assertIsNone(calculate(baseline(), rows, confirmed='')['confirmedDiscount'])

    def test_invalid_financial_values_and_missing_override_reason(self):
        rows = [{'moduleId': 'b', 'reducedHours': '109.99'}]
        key = calculate(baseline(), rows)['contextKey']
        for value in ['-1', 'NaN', 'Infinity', 'wrong', '5100.01', '1.001', True]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                calculate(baseline(), rows, confirmed=value, reason='test', context=key)
        with self.assertRaisesRegex(ValueError, 'reason'):
            calculate(baseline(), rows, confirmed='1000', context=key)

    def test_changed_hours_prices_or_delivery_invalidates_financial_context(self):
        rows = [{'moduleId': 'b', 'reducedHours': '109.99'}]
        key = calculate(baseline(), rows)['contextKey']
        for change in ['hours', 'price', 'delivery']:
            source, updated, selections = baseline(), deepcopy(rows), []
            if change == 'hours': updated[0]['reducedHours'] = '100'
            if change == 'price': source['trainingPlan']['pricing']['originalPrice'] = '6100'
            if change == 'delivery': selections = [{'moduleId': 'c', 'deliveryId': 'c-alternative'}]
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'changed'):
                calculate(source, updated, selections, confirmed='1000', reason='test', context=key)

    def test_missing_is_distinct_from_zero(self):
        source = baseline()
        source['trainingPlan']['pricing']['originalPrice'] = None
        self.assertIsNone(calculate(source, [])['trainingCost'])
        source['trainingPlan']['pricing'] = {'originalPrice': '0', 'epaCost': '0'}
        self.assertEqual(calculate(source, [])['trainingCost'], '0')
        source['trainingPlan']['plannedHours'] = '0'
        self.assertIsNone(calculate(source, [])['reductionPercentage'])
        source['trainingPlan']['plannedHours'] = None
        self.assertIsNone(calculate(source, [])['remainingHours'])

    def test_invalid_modules_hours_and_deliveries_are_rejected(self):
        for rows in [[{'moduleId': 'b', 'reducedHours': '-1'}], [{'moduleId': 'b', 'reducedHours': '110'}],
                     [{'moduleId': 'missing', 'reducedHours': '1'}], [{'moduleId': 'b', 'reducedHours': 'NaN'}],
                     [{'moduleId': 'b', 'reducedHours': '1'}] * 2]:
            with self.subTest(rows=rows), self.assertRaises(ValueError): calculate(baseline(), rows)
        for choices in [[{'moduleId': 'a', 'deliveryId': 'c-alternative'}], [{'moduleId': 'c', 'deliveryId': 'missing'}]]:
            with self.assertRaises(ValueError): calculate(baseline(), [], choices)
        with self.assertRaisesRegex(ValueError, 'excluded'):
            calculate(baseline(), [{'moduleId': 'c', 'reducedHours': '110.01'}], [{'moduleId': 'c', 'deliveryId': 'c-alternative'}])

    def test_excessive_adjusted_overlap_rejected(self):
        source = baseline()
        source['trainingPlan']['deliveries'][-1]['start'] = '2027-02-01'
        with self.assertRaisesRegex(ValueError, 'overlap'):
            calculate(source, [{'moduleId': 'b', 'reducedHours': '109.99'}], [{'moduleId': 'c', 'deliveryId': 'c-alternative'}])


class RplReviewPersistenceTests(TestCase):
    def setUp(self):
        self.request = RequestFactory().put('/report/', '{}', content_type='application/json')
        self.request.login_account = SimpleNamespace(id=9, pk=9, role='admin', display_name='Synthetic Admin', email='test@example.invalid', is_active=True)
        self.learner = SimpleNamespace(pk=41)
        self.context = dict(key='a'*64, programmeId='p', programmeName='Synthetic', enrolmentReference='test', practicalStartDate='2027-02-01', _sourceProgrammeId='p', _referenceNumber='test')

    def save(self, payload, source=None):
        with patch('programme_suitability.rpl_report.build_source_snapshot', return_value=(source or baseline(), {})):
            return _save_report(self.request, self.learner, 'apprenticeship', self.context, None, payload)

    def reduction_payload(self, **updates):
        return base_payload(relevantPriorLearning=True, reductionJustified=True,
                            reductions=[dict(moduleId='b', reducedHours='109.99')], **updates)

    def test_report_roundtrip_approval_invalidation_and_no_operational_application(self):
        report = self.save(self.reduction_payload())
        review = _report_json(report)['assessmentReview']
        self.assertIsNone(review['confirmedDiscount'])
        report = self.save(self.reduction_payload(revision=report.revision, financialReduction='1566.90', financialContext=review['contextKey']))
        self.assertIsNotNone(report.rpl_reviewed_at)
        self.assertEqual(_report_json(report)['assessmentReview']['adjustedPrice'], '4433.10')
        payload = self.reduction_payload(revision=report.revision)
        payload['reductions'][0]['reducedHours'] = '100'
        report = self.save(payload)
        self.assertIsNone(report.rpl_reviewed_at)
        self.assertIsNone(_report_json(report)['assessmentReview']['confirmedDiscount'])
        self.assertFalse(_report_json(report)['assessmentReview']['operationallyApplied'])

    def test_finalisation_requires_financial_confirmation_and_is_immutable(self):
        report = self.save(self.reduction_payload())
        with self.assertRaisesRegex(ReportInputError, 'financial'):
            self.save(self.reduction_payload(revision=report.revision, finalise=True))
        key = _report_json(report)['assessmentReview']['contextKey']
        report = self.save(self.reduction_payload(revision=report.revision, finalise=True,
                         financialReduction='1566.90', financialContext=key))
        self.assertEqual(report.status, 'finalised')
        with self.assertRaisesRegex(ReportInputError, 'immutable'):
            self.save(self.reduction_payload(revision=report.revision))

    def test_no_rpl_has_no_proposal_or_financial_requirement(self):
        report = self.save(base_payload())
        report = self.save(base_payload(revision=report.revision, finalise=True))
        self.assertEqual(report.status, 'finalised')
        self.assertEqual(report.source_versions['rplAssessment']['reductionHours'], '0')

    def test_changed_displayed_baseline_is_rejected_without_saving(self):
        from .models import SuitabilityRplReport
        with self.assertRaisesRegex(ReportInputError, 'baseline changed'):
            self.save(base_payload(baselineHash='stale'))
        self.assertFalse(SuitabilityRplReport.objects.exists())

    def test_calculator_is_non_persistent_and_admin_only(self):
        from .models import SuitabilityRplReport
        request = RequestFactory().post('/calculations/', json.dumps(self.reduction_payload()), content_type='application/json')
        request.login_account = self.request.login_account
        request._dont_enforce_csrf_checks = True
        with patch('programme_suitability.rpl_report._learner', return_value=self.learner), patch('programme_suitability.rpl_report._programme_assessment', return_value=None), patch('programme_suitability.rpl_report._context', return_value=self.context), patch('programme_suitability.rpl_report.build_source_snapshot', return_value=(baseline(), {})):
            result = rpl_calculations(request, 'apprenticeship', 41)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(json.loads(result.content)['calculation']['suggestedDiscount'], '1566.90')
        self.assertFalse(SuitabilityRplReport.objects.exists())
        request.login_account = SimpleNamespace(role='learner', is_active=True)
        self.assertEqual(rpl_calculations(request, 'apprenticeship', 41).status_code, 403)

    def test_preview_and_saved_report_share_exact_financial_results(self):
        report = self.save(self.reduction_payload())
        key = report.source_versions['rplAssessment']['contextKey']
        payload = self.reduction_payload(revision=report.revision, financialReduction='1566.90', financialContext=key)
        request = RequestFactory().post('/preview/', json.dumps(payload), content_type='application/json')
        with patch('programme_suitability.rpl_report.render_report', return_value=b'pdf') as render:
            _render_draft_preview(request, self.learner, 'apprenticeship', None, self.context, report)
        preview = render.call_args.args[0].source_versions['rplAssessment']
        saved = self.save(payload).source_versions['rplAssessment']
        for field in ('originalHours', 'reductionHours', 'remainingHours', 'suggestedDiscount', 'confirmedDiscount', 'adjustedPrice'):
            self.assertEqual(preview[field], saved[field])
        report.refresh_from_db()
        with patch('programme_suitability.rpl_report.render_report', return_value=b'pdf') as render:
            _render_draft_preview(request, self.learner, 'apprenticeship', None, self.context, report)
        self.assertEqual(render.call_args.args[0].source_versions['rplAssessment']['financialReviewedAt'], saved['financialReviewedAt'])

    def test_legacy_draft_is_not_silently_rebased(self):
        source = source_snapshot()
        report = self.save(base_payload(), source)
        saved = self.save(base_payload(revision=report.revision), baseline())
        self.assertEqual(saved.source_snapshot, source)
        self.assertNotIn('rplAssessment', saved.source_versions)

    @override_settings(DEBUG=True, RPL_DEVELOPMENT_PROPOSAL_PREVIEW_ENABLED=True)
    def test_development_display_payload_cannot_become_finalised_evidence(self):
        preview = {'source': 'development_draft', 'proposal': {'draftOnlyMarker': 'NEVER ISSUE THIS'}}
        with patch('programme_suitability.rpl_report._proposal_preview', side_effect=AssertionError('Display preview must not feed report persistence')):
            report = self.save(base_payload(proposalPreview=preview, proposedPlan=preview['proposal']))
            report = self.save(base_payload(revision=report.revision, finalise=True, proposalPreview=preview))
        self.assertEqual(report.status, 'finalised')
        self.assertNotIn('draftOnlyMarker', json.dumps(report.source_snapshot))
        self.assertNotIn('draftOnlyMarker', json.dumps(report.source_versions))
        from .server_pdf import render_report
        from pypdf import PdfReader
        text = '\n'.join(page.extract_text() for page in PdfReader(BytesIO(render_report(report))).pages)
        self.assertNotIn('NEVER ISSUE THIS', text)

    def test_refresh_preserves_previous_decisions_and_rejects_stale_or_finalised(self):
        report = self.save(self.reduction_payload())
        def refresh(revision, source=None):
            request = RequestFactory().post('/refresh/', json.dumps(dict(revision=revision, reason='Catalogue correction', resetDecisions=True)), content_type='application/json')
            request.login_account = self.request.login_account
            request._dont_enforce_csrf_checks = True
            with patch('programme_suitability.rpl_report._learner', return_value=self.learner), patch('programme_suitability.rpl_report._programme_assessment', return_value=None), patch('programme_suitability.rpl_report._context', return_value=self.context), patch('programme_suitability.rpl_report.build_source_snapshot', return_value=(source or baseline(), {})):
                return refresh_rpl_evidence(request, 'apprenticeship', 41)
        self.assertEqual(refresh(report.revision - 1).status_code, 400)
        missing = baseline(); missing['trainingPlan']['available'] = False
        self.assertEqual(refresh(report.revision, missing).status_code, 400)
        response = refresh(report.revision)
        self.assertEqual(response.status_code, 200, response.content)
        report.refresh_from_db()
        self.assertFalse(report.reductions.exists())
        self.assertIsNone(report.rpl_reviewed_at)
        self.assertEqual(report.source_versions['evidenceRefreshHistory'][0]['report']['reductions'][0]['moduleId'], 'b')
        report = self.save(base_payload(revision=report.revision))
        report = self.save(base_payload(revision=report.revision, finalise=True))
        self.assertEqual(refresh(report.revision).status_code, 400)

    def test_pdf_uses_same_server_calculation_and_labels_confirmation(self):
        from .server_pdf import render_report
        from pypdf import PdfReader
        report = self.save(self.reduction_payload())
        document = render_report(report)
        text = '\n'.join(page.extract_text() for page in PdfReader(BytesIO(document)).pages)
        self.assertIn('£1,566.90', text)
        self.assertIn('£900.00', text)
        self.assertIn('358 hours', text)
        self.assertIn('109.99 hours', text)
        self.assertIn('248.01 hours', text)
        self.assertIn('30.72%', text)
        self.assertIn('Not confirmed', text)
        self.assertIn('Report-only assessment', text)
        self.assertNotIn('Under Review', text)  # No submitted proposal in this fixture.
        self.assertNotIn('£4,433.10', text)  # Suggested adjusted price is not a confirmed price.
