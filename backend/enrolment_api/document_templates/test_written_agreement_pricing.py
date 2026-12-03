"""Written Agreement Create uses saved pricing; isolated SQLite, no live writes."""
import copy
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase, override_settings

from learner_api.models import EnrolmentUser, LearnerProfile, WrittenAgreement
from learner_api.written_agreement import _programme_costs, COST_ITEMS
from programme_suitability.catalog_models import CatalogProgramme
from . import preview, revisions, service
from .models import IssuedTemplate
from .registry import seed


@override_settings(DOCUMENT_REVISIONS_ENABLED=True)
class WrittenAgreementPricingTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.programme = CatalogProgramme.objects.create(name='Marketing Executive Level 4', code='PROG-ME-L4',
            external_id='PROG-ME-L4', source_system='lms', level=4, status='draft',
            total_cost=Decimal('6000'), epa_cost=Decimal('900'), funding_band_maximum=Decimal('6000'))
        self.learner = EnrolmentUser.all_learners.create(username='Synthetic pricing learner',
            email='pricing@example.test', learner_type='apprenticeship', programme=self.programme.name,
            learner_start_date='2030-02-01', learner_end_date='2031-02-01', learning_plan=[])
        self.profile = LearnerProfile.objects.create(enrolment_id=self.learner.pk,
            programme_id=self.programme.external_id, cohort_id='', group_id='')
        # Unrelated learner-document sources are mocked. Pricing and document
        # snapshot storage use real isolated tables and the production functions.
        for target, value in (
            ('learner_api.written_agreement._plan_modules', []),
            ('learner_api.written_agreement._module_breakdown', {}),
            ('learner_api.written_agreement._employer_address', ''),
            ('learner_api.training_plan_document._extended_ilr_answers', {}),
            ('enrolment_api.document_templates.learner_sources.employment_details', None),
            ('enrolment_api.document_templates.learner_sources.programme_level', '4'),
            ('enrolment_api.document_templates.learner_sources.employer_postcode', ''),
        ):
            mock = patch(target, return_value=value)
            mock.start(); self.addCleanup(mock.stop)

    def test_create_and_preview_use_the_same_saved_programme_breakdown_without_a_group(self):
        from learner_api.written_agreement import _document_json
        historic = {'items': [{'item': 'Historical amount', 'price': 17}], 'total': 17}
        original = WrittenAgreement.objects.create(learner_id=self.learner.pk,
            learner_kind='apprenticeship', costs=historic, fully_signed=True,
            learner_signature='synthetic historical mark')
        IssuedTemplate.objects.create(document_key='written-agreement', source_id=str(original.pk),
            learner_id=self.learner.pk, learner_kind='apprenticeship',
            template_snapshot=service.reference(seed('written-agreement')), field_values={})
        before = copy.deepcopy(self.learner.learning_plan)
        data = preview.render_payload(seed('written-agreement'), self.learner)
        draft = revisions.create_draft('written-agreement', original.pk, self.learner,
            'Synthetic Admin', mode='learner', request_id=str(uuid4()))
        costs = draft.data['costs']
        self.assertEqual(costs, data['data']['costs'])
        self.assertEqual([row['price'] for row in costs['items']],
            [2040, 2040, None, 765, None, 255, None, None, None, None, None, 900, None, None, None])
        self.assertEqual(costs['total'], 6000)
        self.assertEqual(costs['fundingBandMaximum'], 6000)
        self.assertIsNone(costs['balanceDue'])  # No payment/balance source in the breakdown.
        self.assertEqual(costs['pricingSnapshot']['programme_id'], str(self.programme.pk))
        self.assertEqual(costs['pricingSnapshot']['allocations']['materials'], '255.00')
        self.assertEqual(costs['pricingSnapshot']['module_ids'], [])
        CatalogProgramme.objects.filter(pk=self.programme.pk).update(total_cost=8000)
        draft.refresh_from_db(); original.refresh_from_db(); self.learner.refresh_from_db(); self.profile.refresh_from_db()
        self.assertEqual(revisions.preview_response(draft)['data']['costs'], costs)
        self.assertEqual(_document_json(original)['costs'], historic)
        self.assertEqual(original.learner_signature, 'synthetic historical mark')
        self.assertEqual(self.learner.learning_plan, before)
        self.assertEqual(self.profile.group_id, '')
        self.assertEqual(_programme_costs(self.learner)['total'], 8000)

    def test_stable_programme_ids_win_over_renamed_or_identically_named_programmes(self):
        CatalogProgramme.objects.filter(pk=self.programme.pk).update(name='Renamed official programme')
        CatalogProgramme.objects.create(name=self.learner.programme, code='UNRELATED', level=4,
            total_cost=9999, epa_cost=1000, status='active')
        self.assertEqual(_programme_costs(self.learner)['total'], 6000)
        self.profile.programme_id = str(self.programme.pk); self.profile.save()
        self.learner.refresh_from_db()
        self.assertEqual(_programme_costs(self.learner)['total'], 6000)

    def test_unresolved_saved_id_does_not_fall_back_to_another_programmes_name(self):
        self.profile.programme_id = 'unknown-programme'; self.profile.save()
        costs = _programme_costs(self.learner)
        self.assertIsNone(costs['total'])
        self.assertTrue(all(row['price'] is None for row in costs['items']))

    def test_legacy_name_requires_one_available_programme(self):
        self.profile.programme_id = ''; self.profile.save()
        self.assertEqual(_programme_costs(self.learner)['total'], 6000)
        CatalogProgramme.objects.create(name=self.learner.programme, code='AMBIGUOUS', level=4,
            total_cost=9000, epa_cost=1000, status='active')
        self.assertIsNone(_programme_costs(self.learner)['total'])

    def test_archived_programme_is_not_used_for_new_pricing(self):
        CatalogProgramme.objects.filter(pk=self.programme.pk).update(status='archived')
        self.assertIsNone(_programme_costs(self.learner)['total'])

    def test_zero_costs_are_real_values_and_missing_funding_or_other_categories_stay_blank(self):
        CatalogProgramme.objects.filter(pk=self.programme.pk).update(total_cost=0, epa_cost=0, funding_band_maximum=None)
        costs = _programme_costs(self.learner)
        self.assertEqual(costs['total'], 0)
        self.assertIsNone(costs['fundingBandMaximum'])
        self.assertEqual([row['item'] for row in costs['items']], list(COST_ITEMS))
        self.assertEqual([costs['items'][i]['price'] for i in (0, 1, 3, 5, 11)], [0, 0, 0, 0, 0])
        self.assertIsNone(costs['items'][2]['price'])
