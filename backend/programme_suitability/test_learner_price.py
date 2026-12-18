"""An RPL suggestion or incomplete pricing marker cannot issue an agreement."""
from django.test import SimpleTestCase

from .learner_price import approved_quote, approved_tnp_amounts


class LearnerPriceTests(SimpleTestCase):
    def test_price_requires_explicit_review_evidence_and_balanced_snapshot(self):
        quote = {'policy_version': 1, 'currency': 'GBP', 'total_cost': '6000.00',
                 'funding_band_maximum': '8000.00', 'allocations': {
                     'kbc_training': '2200.00', 'distance_training': '2200.00',
                     'assessment': '825.00', 'materials': '275.00', 'epa': '500.00'}}
        marker = {'status': 'approved', 'approvedTotal': '6000.00',
                  'fundingYear': '2026-27', 'fundingReviewReference': 'Synthetic policy review',
                  'employerAgreementReference': 'Synthetic employer approval',
                  'approvedBy': 9, 'approvedAt': '2026-12-16T12:00:00Z',
                  'pricingSnapshot': quote}
        self.assertEqual(approved_quote({'learnerPriceApproval': marker}), quote)
        self.assertIsNone(approved_quote({'learnerPriceApproval': {
            **marker, 'employerAgreementReference': ''}}))
        self.assertIsNone(approved_quote({'learnerPriceApproval': {
            **marker, 'pricingSnapshot': {**quote, 'total_cost': '6500.00'}}}))
        self.assertIsNone(approved_quote({'rplAssessment': {'suggestedAdjustedPrice': '6000.00'}}))

    def test_report_approved_quote_yields_whole_pound_training_and_epa_tnp(self):
        from .catalog_pricing import price_programme
        from decimal import Decimal
        from types import SimpleNamespace
        from datetime import datetime, timezone

        programme = SimpleNamespace(pk='p', code='ME_L4', updated_at=datetime(2026, 12, 16, tzinfo=timezone.utc),
            total_cost=Decimal('9000.00'), epa_cost=Decimal('1350.00'),
            funding_band_maximum=Decimal('10000.00'), lecture_hours=Decimal('2.50'))
        quote = price_programme(programme, adjusted_total=Decimal('7068.74'))
        marker = {'status': 'approved', 'source': 'finalised_rpl_report',
            'approvedTotal': '7068.74', 'originalPrice': '9000.00',
            'confirmedReduction': '1931.26', 'pricingSnapshot': quote,
            'reportId': 17, 'reportVersion': 2, 'reportRevision': 5,
            'planHash': 'plan', 'sourcePricingVersion': quote['programme_updated_at'],
            'approvedBy': 9, 'approvedAt': '2026-12-16T12:00:00Z'}
        review = {'trainingPlanApproval': {'status': 'approved', 'reportId': 17, 'planHash': 'plan'},
                  'learnerPriceApproval': marker}
        self.assertEqual(approved_quote(review), quote)
        self.assertEqual(approved_tnp_amounts(review), {'1': 5719, '2': 1350})
        self.assertIsNone(approved_quote({**review, 'learnerPriceApproval': {**marker, 'planHash': 'stale'}}))
        self.assertIsNone(approved_quote({**review, 'learnerPriceApproval': {**marker, 'confirmedReduction': '1931.25'}}))
