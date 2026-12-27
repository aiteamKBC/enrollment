"""Focused approved-source ILR draft mapping checks; no connected database writes."""
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from django.test import SimpleTestCase, TestCase
from lxml import etree

from programme_suitability.catalog_models import CatalogProgramme
from programme_suitability.learner_ilr_models import (
    IlrAimFam, IlrAimFinancialRecord, IlrAimHoursRecord, IlrLearnerEpisode,
    IlrLearningDelivery,
)

from .approved_sync import (_amount, _approved_dates, _approved_sources, _collection_year, _delivery_location, _sync_act,
                            _sync_aim, _sync_children, sync_approved_draft)
from .learner_repository import reporting_episodes
from .phase6_xml import serialize_individual
from .test_phase5_validation import candidate


class ApprovedSyncTests(SimpleTestCase):
    def test_legacy_approved_end_date_is_practical_end_and_missing_dates_skip_sync(self):
        state = {'startDate': '2026-12-30', 'practicalTrainingEndDate': '',
                 'endDate': '2028-02-13', 'apprenticeshipEndDate': '2028-07-13'}
        self.assertEqual(_approved_dates(state), (date(2026, 12, 30), date(2028, 2, 13)))
        self.assertIsNone(_approved_dates({**state, 'endDate': ''}))
        self.assertIsNone(_approved_dates({**state, 'endDate': '2026-12-29'}))

    def setUp(self):
        self.report = SimpleNamespace(pk=8, revision=13, report_version=1)
        self.sources = {'report': self.report, 'start': date(2026, 12, 30),
                        'end': date(2028, 2, 13), 'hours': {'1': 401, '4': 132},
                        'financial': {'TNP1': 5719, 'TNP2': 1350, 'RIP1': 1931}}
        self.programme = SimpleNamespace(standard='348', custom_fields=[],
                                         epao_registration_number='EPA0240')
        self.episode = SimpleNamespace(catalogue_programme=self.programme,
                                       catalogue_programme_id='programme')

    def aim(self, role='1'):
        return SimpleNamespace(pk='aim', episode=self.episode, aim_type=role,
            start_date=None, planned_end_date=None, standard_code='348',
            assessment_organisation='EPA0240' if role == '1' else '',
            field_provenance={}, revision=1, updated_by='', save=Mock())

    def test_approved_rounding_and_collection_year(self):
        self.assertEqual([_amount(value) for value in ('401.02', '131.53', '5718.74', '1350', '1931.26')],
                         [401, 132, 5719, 1350, 1931])
        self.assertEqual(_collection_year(date(2026, 12, 30)), '2026-27')
        self.assertEqual(_collection_year(date(2027, 7, 31)), '2026-27')
        self.assertIsNone(_amount('not a number'))

    def test_both_aims_receive_approved_dates_and_keep_staff_corrections(self):
        for role in ('1', '3'):
            with self.subTest(role=role):
                aim = self.aim(role)
                self.assertEqual(_sync_aim(aim, self.sources, 'admin'), ['start_date', 'planned_end_date'])
                self.assertEqual((aim.start_date, aim.planned_end_date),
                                 (date(2026, 12, 30), date(2028, 2, 13)))
                self.assertEqual(aim.field_provenance['start_date']['source'], 'approved_programme_dates')
                aim.planned_end_date = date(2028, 3, 1)
                aim.field_provenance['planned_end_date'] = {'source': 'staff_correction'}
                self.assertEqual(_sync_aim(aim, self.sources, 'admin'), [])
                self.assertEqual(aim.planned_end_date, date(2028, 3, 1))
                self.assertIsNone(getattr(aim, 'original_start_date', None))

    @patch('ilr_reporting.approved_sync.Organisation')
    @patch('ilr_reporting.approved_sync.verified_application')
    def test_delivery_default_prefers_verified_workplace_and_avoids_remote_inference(self, application, organisations):
        learner = SimpleNamespace(pk=42, organisation_id=7)
        application.return_value = {'id': 12, 'workplace_arrangement': 'different',
            'main_workplace_postcode': 'me141xq', 'employer_postcode': 'SA1 1AD'}
        self.assertEqual(_delivery_location(learner), {'postcode': 'ME14 1XQ',
            'source': 'verified_workplace', 'reference_id': '12'})
        organisations.objects.filter.assert_not_called()
        application.return_value = {**application.return_value, 'workplace_arrangement': 'same',
                                    'main_workplace_postcode': '', 'employer_postcode': 'SA1 1AD'}
        self.assertEqual(_delivery_location(learner)['postcode'], 'SA1 1AD')
        application.return_value = {**application.return_value, 'workplace_arrangement': 'different',
                                    'main_workplace_postcode': ''}
        self.assertIsNone(_delivery_location(learner))
        application.return_value = {**application.return_value,
            'workplace_arrangement': 'remote_hybrid_multiple'}
        self.assertIsNone(_delivery_location(learner))
        organisations.objects.filter.assert_not_called()
        application.return_value = None
        organisations.objects.filter.return_value.first.return_value = SimpleNamespace(pk=7, post_code='ct11aa')
        self.assertEqual(_delivery_location(learner), {'postcode': 'CT1 1AA',
            'source': 'employer_organisation', 'reference_id': '7'})

    def test_both_draft_aims_receive_workplace_postcode_without_overwriting_manual_values(self):
        sources = {**self.sources, 'delivery_location': {'postcode': 'ME14 1XQ',
            'source': 'verified_workplace', 'reference_id': '12'}}
        for role in ('1', '3'):
            with self.subTest(role=role):
                aim = self.aim(role)
                aim.delivery_postcode = ''
                self.assertIn('delivery_postcode', _sync_aim(aim, sources, 'admin'))
                self.assertEqual(aim.delivery_postcode, 'ME14 1XQ')
                self.assertEqual(aim.field_provenance['delivery_postcode']['source'], 'verified_workplace')
                self.assertNotIn('delivery_postcode', _sync_aim(aim, sources, 'admin'))
                aim.delivery_postcode = 'SW1A 2AA'
                aim.field_provenance['delivery_postcode'] = {'source': 'staff_correction'}
                self.assertNotIn('delivery_postcode', _sync_aim(aim, sources, 'admin'))
                self.assertEqual(aim.delivery_postcode, 'SW1A 2AA')

    def test_new_approved_date_replaces_only_a_previous_approved_projection(self):
        aim = self.aim()
        _sync_aim(aim, self.sources, 'admin')
        revised = {**self.sources, 'end': date(2028, 3, 1)}
        self.assertEqual(_sync_aim(aim, revised, 'admin'), ['planned_end_date'])
        self.assertEqual(aim.planned_end_date, date(2028, 3, 1))
        self.assertEqual(aim.field_provenance['planned_end_date']['value'], '2028-03-01')

    @patch('ilr_reporting.approved_sync._sync_act', return_value=True)
    @patch('ilr_reporting.approved_sync.IlrAimHoursRecord')
    @patch('ilr_reporting.approved_sync.IlrAimFinancialRecord')
    def test_programme_aim_receives_hours_price_and_rpl_once(self, financial, hours, act):
        hours.objects.filter.return_value.__iter__.return_value = iter([])
        financial.objects.filter.return_value.__iter__.return_value = iter([])
        aim = self.aim()
        self.assertEqual(_sync_children(aim, self.sources, 'admin'),
                         ['ACT1', 'HRS1', 'HRS4', 'TNP1', 'TNP2', 'RIP1'])
        self.assertEqual([(call.kwargs['hours_code'], call.kwargs['amount'])
                          for call in hours.objects.create.call_args_list], [('1', 401), ('4', 132)])
        self.assertEqual([(call.kwargs['financial_type'], call.kwargs['financial_code'],
                           call.kwargs['amount'], call.kwargs['record_date'])
                          for call in financial.objects.create.call_args_list],
                         [('TNP', '1', 5719, date(2026, 12, 30)),
                          ('TNP', '2', 1350, date(2026, 12, 30)),
                          ('RIP', '1', 1931, date(2026, 12, 30))])
        act.return_value = False
        hours.objects.filter.return_value.__iter__.side_effect = lambda: iter([SimpleNamespace(source='staff_correction', state='draft')])
        financial.objects.filter.return_value.__iter__.side_effect = lambda: iter([SimpleNamespace(source='staff_correction', state='draft')])
        self.assertEqual(_sync_children(aim, self.sources, 'admin'), [])
        self.assertEqual(hours.objects.create.call_count, 2)
        self.assertEqual(financial.objects.create.call_count, 3)

    @patch('ilr_reporting.approved_sync._sync_act', return_value=False)
    @patch('ilr_reporting.approved_sync.IlrAimHoursRecord')
    @patch('ilr_reporting.approved_sync.IlrAimFinancialRecord')
    def test_revised_approved_amounts_update_only_unedited_draft_rows(self, financial, hours, _act):
        hours_row = SimpleNamespace(amount=400, state='draft', source='approved_training_plan',
                                    revision=1, updated_by='', save=Mock())
        financial_row = SimpleNamespace(amount=5700, record_date=date(2026, 12, 30),
                                        state='draft', source='approved_learner_price',
                                        revision=1, updated_by='', save=Mock())
        hours.objects.filter.return_value.__iter__.side_effect = lambda: iter([hours_row])
        financial.objects.filter.return_value.__iter__.side_effect = lambda: iter([financial_row])
        changes = _sync_children(self.aim(), {**self.sources, 'hours': {'1': 401},
                                                  'financial': {'TNP1': 5719}}, 'admin')
        self.assertEqual(changes, ['HRS1', 'TNP1'])
        self.assertEqual((hours_row.amount, financial_row.amount), (401, 5719))
        hours_row.source = 'staff_correction'
        financial_row.source = 'staff_correction'
        self.assertEqual(_sync_children(self.aim(), {**self.sources, 'hours': {'1': 402},
                                                 'financial': {'TNP1': 5720}}, 'admin'), [])

    @patch('ilr_reporting.approved_sync._sync_act', return_value=False)
    @patch('ilr_reporting.approved_sync.IlrAimHoursRecord')
    @patch('ilr_reporting.approved_sync.IlrAimFinancialRecord')
    def test_manually_removed_approved_rows_stay_removed(self, financial, hours, _act):
        aim = self.aim()
        aim.field_provenance['approved_sync_suppressed'] = ['hours:HRS1', 'hours:HRS4',
            'financial:TNP1', 'financial:TNP2', 'financial:RIP1']
        self.assertEqual(_sync_children(aim, self.sources, 'admin'), [])
        hours.objects.create.assert_not_called()
        financial.objects.create.assert_not_called()

    @patch('ilr_reporting.approved_sync.publication_snapshot')
    @patch('ilr_reporting.approved_sync.select_effective_version')
    @patch('ilr_reporting.approved_sync.IlrAimFam')
    def test_act_requires_the_published_programme_arrangement(self, fam, version, snapshot):
        aim = self.aim()
        fam.objects.filter.return_value.__iter__.return_value = iter([])
        version.return_value = SimpleNamespace(pk='version', snapshot={}, snapshot_sha256='digest')
        snapshot.return_value = ({'programme_aim': {'fam_defaults': [{'type': 'ACT', 'code': '1'}]}}, 'digest')
        self.assertTrue(_sync_act(aim, self.sources))
        self.assertEqual(fam.objects.create.call_args.kwargs['date_from'], date(2026, 12, 30))
        self.assertEqual(fam.objects.create.call_args.kwargs['fam_code'], '1')
        fam.objects.create.reset_mock()
        fam.objects.filter.return_value.__iter__.return_value = iter([SimpleNamespace(source='staff_correction')])
        self.assertFalse(_sync_act(aim, self.sources))
        fam.objects.create.assert_not_called()

    @patch('ilr_reporting.approved_sync.approved_quote')
    @patch('ilr_reporting.approved_sync.current_dates')
    @patch('ilr_reporting.approved_sync.EnrolmentUser')
    @patch('ilr_reporting.approved_sync.SuitabilityRplReport')
    @patch('ilr_reporting.approved_sync.Assessment')
    def test_values_require_matching_finalised_plan_price_and_dates(self, assessment_model,
            report_model, learner_model, dates, quote):
        report = SimpleNamespace(pk=8, status='finalised', report_version=1, revision=13,
            source_versions={'planApplication': {'planHash': 'hash', 'assignedHours': '401.02'},
                             'rplAssessment': {'projectedDeliveryHours': '401.02',
                                               'reductionHours': '131.53',
                                               'confirmedDiscount': '1931.26'}},
            reductions=SimpleNamespace(all=Mock(return_value=[SimpleNamespace(reduced_hours=Decimal('131.53'))])))
        report_model.STATUS_FINALISED = 'finalised'
        report_model.objects.filter.return_value.first.return_value = report
        review = {'trainingPlanApproval': {'status': 'approved', 'reportId': 8,
                                           'reportVersion': 1, 'planHash': 'hash'},
                  'learnerPriceApproval': {'reportId': 8, 'reportVersion': 1,
                                           'reportRevision': 13, 'planHash': 'hash',
                                           'confirmedReduction': '1931.26'}}
        assessment_model.objects.filter.return_value.first.return_value = SimpleNamespace(review=review)
        learner_model.all_learners.using.return_value.filter.return_value.first.return_value = object()
        dates.return_value = {'confirmed': True, 'startDate': '2026-12-30',
                              'practicalTrainingEndDate': '2028-02-13'}
        quote.return_value = {'programme_id': 'programme', 'base_cost': '5718.74',
                              'allocations': {'epa': '1350.00'}, 'total_cost': '7068.74'}
        self.assertEqual(_approved_sources(42)['financial'], self.sources['financial'])
        review['learnerPriceApproval']['reportRevision'] = 12
        self.assertIsNone(_approved_sources(42))


class ApprovedSyncPersistenceTests(TestCase):
    """Run with programme_suitability.test_settings and its in-memory runner."""
    databases = {'default'}

    def test_approved_values_persist_idempotently_without_erasing_staff_changes(self):
        programme = CatalogProgramme.objects.create(
            name='Fixture Marketing', code='fixture-marketing', level=6,
            total_cost=Decimal('9000.00'), epa_cost=Decimal('1350.00'),
            standard='348', epao_registration_number='EPA0240')
        episode = IlrLearnerEpisode.objects.create(
            learner_id=999999, learner_uuid=uuid4(), catalogue_programme=programme,
            collection_year='2026-27', episode_number=1, idempotency_key=uuid4(),
            source_placement={'administrative_entry': True}, created_by='fixture')
        parent = IlrLearningDelivery.objects.create(
            episode=episode, learner_id=999999, aim_seq_number=1, aim_type='1',
            learn_aim_ref='ZPROG001', funding_model='36', programme_type='25',
            standard_code='348', delivery_postcode='', completion_status='1',
            created_by='fixture', updated_by='fixture')
        component = IlrLearningDelivery.objects.create(
            episode=episode, learner_id=999999, parent_aim=parent, aim_seq_number=2,
            aim_type='3', learn_aim_ref='Z0002077', funding_model='36',
            programme_type='25', standard_code='348', delivery_postcode='',
            completion_status='1', created_by='fixture', updated_by='fixture')
        for aim in (parent, component):
            IlrAimFam.objects.create(aim=aim, fam_type='SOF', fam_code='105', source='programme_default')
        report = SimpleNamespace(pk=8, revision=13, report_version=1)
        sources = {'report': report, 'programme_id': str(programme.pk),
                   'start': date(2026, 12, 30), 'end': date(2028, 2, 13),
                   'delivery_location': {'postcode': 'ME14 1XQ', 'source': 'verified_workplace',
                                         'reference_id': '12'},
                   'hours': {'1': 401, '4': 132},
                   'financial': {'TNP1': 5719, 'TNP2': 1350, 'RIP1': 1931}}
        snapshot = {'programme_aim': {'fam_defaults': [{'type': 'ACT', 'code': '1'}]}}
        with patch('ilr_reporting.approved_sync._approved_sources', return_value=sources), \
             patch('ilr_reporting.approved_sync.select_effective_version',
                   return_value=SimpleNamespace(pk=uuid4(), snapshot=snapshot, snapshot_sha256='hash')), \
             patch('ilr_reporting.approved_sync.publication_snapshot', return_value=(snapshot, 'hash')):
            self.assertEqual(len(sync_approved_draft(999999, 'fixture')), 2)
            self.assertEqual(sync_approved_draft(999999, 'fixture'), [])
            parent.refresh_from_db()
            component.refresh_from_db()
            episode.refresh_from_db()
            self.assertIsNone(episode.learning_start_date)
            for aim in (parent, component):
                self.assertEqual((aim.start_date, aim.planned_end_date),
                                 (date(2026, 12, 30), date(2028, 2, 13)))
                self.assertEqual(aim.standard_code, '348')
                self.assertEqual(aim.delivery_postcode, 'ME14 1XQ')
            self.assertEqual(parent.assessment_organisation, 'EPA0240')
            self.assertEqual(list(IlrAimFam.objects.filter(aim=parent, fam_type='ACT')
                                  .values_list('fam_code', 'date_from')), [('1', date(2026, 12, 30))])
            self.assertEqual(list(IlrAimHoursRecord.objects.filter(aim=parent)
                                  .order_by('hours_code').values_list('hours_code', 'amount')),
                             [('1', 401), ('4', 132)])
            self.assertEqual(list(IlrAimFinancialRecord.objects.filter(aim=parent)
                                  .order_by('financial_type', 'financial_code')
                                  .values_list('financial_type', 'financial_code', 'amount')),
                             [('RIP', '1', 1931), ('TNP', '1', 5719), ('TNP', '2', 1350)])
            xml_snapshot = candidate()
            xml_snapshot['episodes'] = reporting_episodes(999999, '2026-27')
            xml_bytes, _ = serialize_individual(xml_snapshot, ukprn=12345678,
                prepared_at=datetime(2026, 12, 30, 12, tzinfo=timezone.utc))
            xml = etree.fromstring(xml_bytes)
            ns = {'i': 'ILR/2026-27'}
            self.assertEqual(xml.xpath('//i:LearningDelivery/i:LearnStartDate/text()', namespaces=ns),
                             ['2026-12-30', '2026-12-30'])
            self.assertEqual(xml.xpath('//i:LearningDelivery/i:LearnPlanEndDate/text()', namespaces=ns),
                             ['2028-02-13', '2028-02-13'])
            self.assertEqual(xml.xpath('//i:LearningDelivery/i:DelLocPostCode/text()', namespaces=ns),
                             ['ME14 1XQ', 'ME14 1XQ'])
            self.assertEqual(xml.xpath('//i:HRSRecord/i:HRSAmount/text()', namespaces=ns), ['401', '132'])
            self.assertEqual(xml.xpath('//i:AppFinRecord/i:AFinAmount/text()', namespaces=ns),
                             ['1931', '5719', '1350'])
            parent.planned_end_date = date(2028, 3, 1)
            parent.field_provenance['planned_end_date'] = {'source': 'staff_correction'}
            parent.delivery_postcode = 'SW1A 2AA'
            parent.field_provenance['delivery_postcode'] = {'source': 'staff_correction'}
            parent.save(update_fields=('planned_end_date', 'delivery_postcode', 'field_provenance'))
            hours = IlrAimHoursRecord.objects.get(aim=parent, hours_code='1')
            hours.amount, hours.source = 402, 'staff_correction'
            hours.save(update_fields=('amount', 'source'))
            sources['end'] = date(2028, 4, 1)
            sources['hours']['1'] = 403
            self.assertEqual(len(sync_approved_draft(999999, 'fixture')), 1)
            parent.refresh_from_db()
            component.refresh_from_db()
            hours.refresh_from_db()
            self.assertEqual(parent.planned_end_date, date(2028, 3, 1))
            self.assertEqual(component.planned_end_date, date(2028, 4, 1))
            self.assertEqual(parent.delivery_postcode, 'SW1A 2AA')
            self.assertEqual(component.delivery_postcode, 'ME14 1XQ')
            self.assertEqual(hours.amount, 402)
