"""Report-only assessment regression tests; the runner forbids external networking."""
from copy import deepcopy
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
import json

from django.test import SimpleTestCase, TestCase, RequestFactory, override_settings

from .rpl_review import calculate, catalogue_baseline
from .rpl_report import _save_report, _report_json, ReportInputError, refresh_rpl_evidence, rpl_calculations, _render_draft_preview, _preview_hours_snapshot, _validated_reductions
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


class RplCalculationTests(SimpleTestCase):
    def test_temporary_hours_preview_reuses_calculator_without_changing_authority(self):
        frozen = baseline()
        preview, overrides = _preview_hours_snapshot(frozen, {'a': '150.25', 'b': '120.50'})
        rows = _validated_reductions({'reductions': [{'moduleId': 'b', 'reducedHours': '120.50'}]},
                                     preview, True, True)
        result = calculate(preview, rows)
        self.assertEqual(overrides, {'a': '150.25', 'b': '120.50'})
        self.assertEqual(result['originalHours'], '380.76')
        self.assertEqual(result['reductionHours'], '120.50')
        self.assertEqual(result['remainingHours'], '260.26')
        self.assertEqual(result['trainingCost'], '5100.00')
        self.assertEqual(result['suggestedDiscount'], '1614.01')
        self.assertEqual(result['suggestedAdjustedPrice'], '4385.99')
        self.assertEqual(frozen['trainingPlan']['plannedHours'], '358.00')
        self.assertEqual(frozen['trainingPlan']['modules'][0]['plannedHours'], '138.00')
        self.assertEqual(frozen['trainingPlan']['deliveries'][0]['plannedHours'], '138.00')

    def test_missing_and_invalid_temporary_hours_have_precise_errors(self):
        frozen = baseline()
        frozen['trainingPlan']['modules'][1]['plannedHours'] = None
        frozen['trainingPlan']['available'] = False
        with self.assertRaisesRegex(ReportInputError, 'Set temporary hours for these modules before calculating: Synthetic b'):
            _preview_hours_snapshot(frozen, {'a': '140'})
        for value in ('', '0', '-1', '10000.01', '1.001', 'NaN', True):
            with self.subTest(value=value), self.assertRaises(ReportInputError):
                _preview_hours_snapshot(baseline(), {'a': value})

    def test_missing_authoritative_hours_names_module_and_required_refresh(self):
        frozen = baseline()
        frozen['trainingPlan']['modules'][0]['plannedHours'] = None
        frozen['trainingPlan']['available'] = False
        with self.assertRaisesRegex(ReportInputError, 'Synthetic a.*Programme Structure update.*refresh'):
            _validated_reductions({'reductions': [{'moduleId': 'b', 'reducedHours': '109.99'}]},
                                  frozen, True, True)

    def test_ai_narrative_rejects_internal_catalogue_and_calculation_field_names(self):
        from .rpl_report import _validate_rpl_narrative
        report = SimpleNamespace(relevant_prior_learning=True, reduction_justified=True)
        for field in ('relevantPriorLearning', 'reductionJustified', 'plannedHours', 'reducedHours', 'remainingHours', 'assessorEvidenceReview', 'suggestedDiscount'):
            with self.subTest(field=field), self.assertRaisesRegex(ReportInputError, 'technical or internal'):
                _validate_rpl_narrative(f'The saved {field} is recorded in the assessment.', report, {})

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

    @override_settings(SUITABILITY_RPL_AI_ENABLED=True, OPENAI_API_KEY='synthetic-key')
    @patch('openai.OpenAI')
    def test_ai_endpoint_supports_catalogue_calculations_both_outcomes_and_resets_approval(self, provider):
        from .rpl_report import suitability_rpl_ai
        provider.return_value.chat.completions.create.return_value = SimpleNamespace(choices=[
            SimpleNamespace(message=SimpleNamespace(content=json.dumps({'justification': 'The supplied evidence requires assessor review before any training change.'})), finish_reason='stop')])
        saved = None
        for reducing in (False, True):
            payload = self.reduction_payload(revision=saved.revision if saved else 0) if reducing else base_payload()
            saved = self.save(payload)
            before = deepcopy(saved.source_versions['rplAssessment'])
            request = RequestFactory().post('/ai/rpl/', '{}', content_type='application/json')
            request.login_account = self.request.login_account
            request._dont_enforce_csrf_checks = True
            with patch('programme_suitability.rpl_report._learner', return_value=self.learner), patch('programme_suitability.rpl_report._programme_assessment', return_value=None), patch('programme_suitability.rpl_report._context', return_value=self.context):
                result = suitability_rpl_ai(request, 'apprenticeship', 41, 'rpl')
            self.assertEqual(result.status_code, 200, result.content)
            saved.refresh_from_db()
            self.assertIsNone(saved.rpl_reviewed_at)
            self.assertEqual(saved.status, 'draft')
            self.assertEqual(saved.source_versions['rplAssessment'], before)
            prompt = provider.return_value.chat.completions.create.call_args.kwargs['messages'][1]['content']
            self.assertIn('programme_structure', prompt)
            self.assertIn('358.00', prompt)
            if reducing:
                self.assertIn('109.99', prompt)
                self.assertNotIn('1566.90', prompt)  # Commercial price stays outside narrative AI.

    @override_settings(SUITABILITY_RPL_AI_ENABLED=True, OPENAI_API_KEY='synthetic-key', AZURE_STORAGE_ACCOUNT='', AZURE_STORAGE_KEY='', AZURE_APPROVED_CONTAINER='approved')
    def test_ai_missing_storage_returns_actionable_503_without_updating_report(self):
        from .rpl_report import suitability_rpl_ai
        snapshot = baseline()
        snapshot['evidence']['cv'] = {'status': 'provided', 'sourceDocuments': [
            {'id': 'approved-cv', 'kind': 'cv', 'container': 'approved', 'blobName': 'cv.pdf'}]}
        saved = self.save(base_payload(rplReviewed=False), snapshot)
        revision = saved.revision
        request = RequestFactory().post('/ai/rpl/', '{}', content_type='application/json')
        request.login_account = self.request.login_account
        request._dont_enforce_csrf_checks = True
        with patch('programme_suitability.rpl_report._learner', return_value=self.learner), patch('programme_suitability.rpl_report._programme_assessment', return_value=None), patch('programme_suitability.rpl_report._context', return_value=self.context), patch('openai.OpenAI') as provider:
            result = suitability_rpl_ai(request, 'apprenticeship', 41, 'rpl')
        self.assertEqual(result.status_code, 503)
        self.assertIn('AZURE_STORAGE_ACCOUNT', json.loads(result.content)['error'])
        provider.assert_not_called()
        saved.refresh_from_db()
        self.assertEqual(saved.revision, revision)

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

    def test_numeric_serialisation_does_not_invalidate_human_rpl_approval(self):
        payload = self.reduction_payload()
        payload['reductions'][0]['reducedHours'] = '100.00'
        report = self.save(payload)
        # Approve the persisted decision after the initial decision change.
        payload.update(revision=report.revision)
        report = self.save(payload)
        approved_at = report.rpl_reviewed_at
        self.assertIsNotNone(approved_at)
        payload.update(revision=report.revision)
        payload['reductions'][0]['reducedHours'] = 100
        report = self.save(payload)
        self.assertIsNotNone(report.rpl_reviewed_at)
        self.assertEqual(report.rpl_reviewed_by, self.request.login_account.id)
        payload.update(revision=report.revision)
        payload['reductions'][0]['reducedHours'] = 99
        report = self.save(payload)
        self.assertIsNone(report.rpl_reviewed_at)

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

    def test_calculator_uses_multiple_temporary_hours_only_for_draft_estimate(self):
        from .models import SuitabilityRplReport

        source = baseline()
        payload = self.reduction_payload()
        payload['reductions'][0]['reducedHours'] = '120.50'
        payload['draftHoursOverrides'] = {'a': '150.25', 'b': '120.50'}
        payload['financialReduction'] = '1600.00'
        request = RequestFactory().post('/calculations/', json.dumps(payload), content_type='application/json')
        request.login_account = self.request.login_account
        request._dont_enforce_csrf_checks = True
        with patch('programme_suitability.rpl_report._learner', return_value=self.learner), \
             patch('programme_suitability.rpl_report._programme_assessment', return_value=None), \
             patch('programme_suitability.rpl_report._context', return_value=self.context), \
             patch('programme_suitability.rpl_report.build_source_snapshot', return_value=(source, {})):
            response = rpl_calculations(request, 'apprenticeship', 41)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content)['calculation']
        self.assertEqual((result['originalHours'], result['reductionHours'], result['remainingHours']),
                         ('380.76', '120.50', '260.26'))
        self.assertEqual((result['trainingCost'], result['suggestedDiscount'], result['suggestedAdjustedPrice']),
                         ('5100.00', '1614.01', '4385.99'))
        self.assertTrue(result['draftEstimate'])
        self.assertIsNone(result['confirmedDiscount'])
        self.assertEqual(source['trainingPlan']['plannedHours'], '358.00')
        self.assertFalse(SuitabilityRplReport.objects.exists())

    def test_calculator_names_missing_authoritative_hours_without_persisting(self):
        from .models import SuitabilityRplReport
        source = baseline()
        source['trainingPlan']['modules'][0]['plannedHours'] = None
        source['trainingPlan']['plannedHours'] = None
        source['trainingPlan']['available'] = False
        request = RequestFactory().post('/calculations/', json.dumps(self.reduction_payload()), content_type='application/json')
        request.login_account = self.request.login_account
        request._dont_enforce_csrf_checks = True
        with patch('programme_suitability.rpl_report._learner', return_value=self.learner), \
             patch('programme_suitability.rpl_report._programme_assessment', return_value=None), \
             patch('programme_suitability.rpl_report._context', return_value=self.context), \
             patch('programme_suitability.rpl_report.build_source_snapshot', return_value=(source, {})):
            response = rpl_calculations(request, 'apprenticeship', 41)
        self.assertEqual(response.status_code, 400)
        self.assertIn('Synthetic a', json.loads(response.content)['error'])
        self.assertIsNone(source['trainingPlan']['modules'][0]['plannedHours'])
        self.assertFalse(SuitabilityRplReport.objects.exists())

    def test_same_session_save_then_calculate_uses_current_revision_without_writing(self):
        saved = self.save(base_payload())
        saved = self.save(self.reduction_payload(revision=saved.revision))
        revision = saved.revision

        def calculate_at(expected_revision):
            request = RequestFactory().post('/calculations/',
                json.dumps(self.reduction_payload(revision=expected_revision)), content_type='application/json')
            request.login_account = self.request.login_account
            request._dont_enforce_csrf_checks = True
            with patch('programme_suitability.rpl_report._learner', return_value=self.learner), \
                 patch('programme_suitability.rpl_report._programme_assessment', return_value=None), \
                 patch('programme_suitability.rpl_report._context', return_value=self.context):
                return rpl_calculations(request, 'apprenticeship', 41)

        self.assertEqual(calculate_at(revision).status_code, 200)
        self.assertEqual(calculate_at(revision - 1).status_code, 400)
        saved.refresh_from_db()
        self.assertEqual(saved.revision, revision)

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

    def test_development_display_payload_cannot_become_finalised_evidence(self):
        preview = {'source': 'development_draft', 'proposal': {'draftOnlyMarker': 'NEVER ISSUE THIS'}}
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
        self.assertIn('historical report-only assessment', text)
        self.assertNotIn('Under Review', text)  # No submitted proposal in this fixture.
        self.assertNotIn('£4,433.10', text)  # Suggested adjusted price is not a confirmed price.
