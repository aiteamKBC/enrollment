"""Read-only ILR Admin source and template preview contracts."""
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from .admin_preview import _provisional_programme, learner_admin_preview
from .learner_repository import LearnerIlrError


class AdminPreviewTests(SimpleTestCase):
    def setUp(self):
        details_patch = patch('ilr_reporting.admin_preview.WizardIlrLearnerDetails.objects')
        table_patch = patch('ilr_reporting.admin_preview._table_exists', return_value=False)
        details = details_patch.start()
        table_patch.start()
        self.addCleanup(details_patch.stop)
        self.addCleanup(table_patch.stop)
        details.using.return_value.filter.return_value.first.return_value = None

    def learner(self):
        return SimpleNamespace(id=42, uuid=None, learner_type='apprenticeship',
                               reference_number=None, programme='Programme A', cohort='',
                               learner_start_date='', learner_end_date='', start_date=None,
                               end_date=None)

    def test_provisional_programme_requires_one_unambiguous_catalogue_match(self):
        programme = SimpleNamespace(pk='p1', name='Programme A')
        with patch('ilr_reporting.admin_preview.Assessment.objects') as assessments, \
             patch('ilr_reporting.admin_preview.CatalogProgramme.objects') as catalogues:
            assessments.filter.return_value.first.return_value = None
            catalogues.filter.return_value.__getitem__.return_value = [programme]
            self.assertEqual(_provisional_programme(42, 'Programme A'), programme)
            catalogues.filter.return_value.__getitem__.return_value = [programme, SimpleNamespace(pk='p2')]
            self.assertIsNone(_provisional_programme(42, 'Programme A'))

    def test_saved_programme_change_does_not_reuse_stale_assessment_selection(self):
        old = SimpleNamespace(pk='old', name='Old programme')
        current = SimpleNamespace(pk='new', name='Current programme')
        assessment = SimpleNamespace(selected_programme='old', configuration={
            'programmes': [{'id': 'old', 'level': 4}]})
        with patch('ilr_reporting.admin_preview.Assessment.objects') as assessments, \
             patch('ilr_reporting.admin_preview.programme_for', return_value=old), \
             patch('ilr_reporting.admin_preview.CatalogProgramme.objects') as catalogues:
            assessments.filter.return_value.first.return_value = assessment
            catalogues.filter.return_value.__getitem__.return_value = [current]
            self.assertEqual(_provisional_programme(42, 'Current programme'), current)

    def test_incomplete_learner_is_visible_without_a_write_or_row_lock(self):
        with patch('ilr_reporting.admin_preview.EnrolmentUser.all_learners') as learners, \
             patch('ilr_reporting.admin_preview._confirmed_placement',
                   side_effect=LearnerIlrError('programme_unconfirmed', 'Confirm the programme')) as placement, \
             patch('ilr_reporting.admin_preview._provisional_programme', return_value=None), \
             patch('ilr_reporting.admin_preview.IlrProviderIdentity.objects') as providers:
            learners.using.return_value.only.return_value.filter.return_value.first.return_value = self.learner()
            providers.filter.return_value.only.return_value.__getitem__.return_value = []
            result = learner_admin_preview(42, '2026-27')
        self.assertIsNone(result['template'])
        self.assertIsNone(result['placement'])
        self.assertIn('Confirm the programme', result['missing'])
        self.assertIn('Learner ILR reference is not recorded.', result['missing'])
        self.assertEqual(placement.call_args.kwargs['lock'], False)
        learners.using.return_value.only.return_value.filter.return_value.first.assert_called_once_with()

    def test_historical_text_dates_and_missing_dates_do_not_break_the_preview(self):
        learner = self.learner()
        learner.learner_start_date = '15/01/2027'
        learner.learner_end_date = ''
        learner.learner_type = None
        learner.start_date = '2027-01-15'
        learner.end_date = '31/01/2028'
        with patch('ilr_reporting.admin_preview.EnrolmentUser.all_learners') as learners, \
             patch('ilr_reporting.admin_preview._confirmed_placement',
                   side_effect=LearnerIlrError('programme_unconfirmed', 'Confirm the programme')), \
             patch('ilr_reporting.admin_preview._provisional_programme', return_value=None), \
             patch('ilr_reporting.admin_preview.IlrProviderIdentity.objects') as providers:
            learners.using.return_value.only.return_value.filter.return_value.first.return_value = learner
            providers.filter.return_value.only.return_value.__getitem__.return_value = []
            result = learner_admin_preview(42, '2026-27', recorded_start='2027-01-16')
        self.assertEqual(result['identity']['learner_start_date'], '15/01/2027')
        self.assertIsNone(result['identity']['learner_end_date'])
        self.assertEqual(result['identity']['cohort_start_date'], '2027-01-15')
        self.assertEqual(result['identity']['cohort_end_date'], '31/01/2028')
        self.assertIn('Confirm the programme', result['missing'])
        self.assertTrue(any('recorded ILR learning start differs' in warning for warning in result['warnings']))

    def test_unconfirmed_onboarding_can_preview_an_unambiguous_programme_template(self):
        programme = SimpleNamespace(pk='programme-1', name='Programme A')
        version = SimpleNamespace(number=1, effective_from=date(2026, 8, 1),
                                  effective_to=None, snapshot={'programme_aim': {'learn_aim_ref': 'Z123'}},
                                  snapshot_sha256='reviewed-digest')
        with patch('ilr_reporting.admin_preview.EnrolmentUser.all_learners') as learners, \
             patch('ilr_reporting.admin_preview._confirmed_placement',
                   side_effect=LearnerIlrError('programme_unconfirmed', 'Confirm the programme')), \
             patch('ilr_reporting.admin_preview._provisional_programme', return_value=programme), \
             patch('ilr_reporting.admin_preview.select_effective_version', return_value=version), \
             patch('ilr_reporting.admin_preview.publication_snapshot',
                   return_value=(version.snapshot, 'reviewed-digest')), \
             patch('ilr_reporting.admin_preview.IlrProviderIdentity.objects') as providers:
            learners.using.return_value.only.return_value.filter.return_value.first.return_value = self.learner()
            providers.filter.return_value.only.return_value.__getitem__.return_value = []
            result = learner_admin_preview(42, '2026-27')
        self.assertFalse(result['placement']['confirmed'])
        self.assertEqual(result['template']['snapshot']['programme_aim']['learn_aim_ref'], 'Z123')
        self.assertIn('Confirm the programme', result['missing'])

    def test_missing_template_shows_only_the_verified_generic_proposed_aim(self):
        programme = SimpleNamespace(pk='programme-1', name='Programme A', standard='Descriptive standard')
        generic = {'valid': True, 'aim': SimpleNamespace(code='ZPROG001', title='Generic programme aim')}
        with patch('ilr_reporting.admin_preview.EnrolmentUser.all_learners') as learners, \
             patch('ilr_reporting.admin_preview._confirmed_placement',
                   side_effect=LearnerIlrError('programme_unconfirmed', 'Confirm the programme')), \
             patch('ilr_reporting.admin_preview._provisional_programme', return_value=programme), \
             patch('ilr_reporting.admin_preview.select_effective_version', return_value=None), \
             patch('ilr_reporting.admin_preview.aim_status', return_value=generic) as lars, \
             patch('ilr_reporting.admin_preview.IlrProviderIdentity.objects') as providers:
            learners.using.return_value.only.return_value.filter.return_value.first.return_value = self.learner()
            providers.filter.return_value.only.return_value.__getitem__.return_value = []
            result = learner_admin_preview(42, '2026-27')
        self.assertIsNone(result['template'])
        self.assertEqual(result['placement']['catalogue_standard'], 'Descriptive standard')
        self.assertEqual(result['proposed_aims']['programme_aim']['learn_aim_ref'], 'ZPROG001')
        self.assertEqual(result['proposed_aims']['component_aims'], [])
        self.assertNotIn('funding_model', result['proposed_aims']['programme_aim'])
        self.assertIn('No published ILR programme template covers the preview date.', result['missing'])
        lars.assert_called_once()

    def test_changed_placement_uses_current_published_template_without_pinning_it(self):
        learner = self.learner()
        learner.uuid = 'existing-uuid'
        learner.reference_number = 'KBC0001'
        learner.learner_start_date = '2026-09-01'
        cohort = SimpleNamespace(programme_id='programme-1',
                                 programme=SimpleNamespace(name='Confirmed programme'), name='Cohort A')
        version = SimpleNamespace(number=2, effective_from=date(2026, 8, 1),
                                  effective_to=None, snapshot={'programme_aim': {'learn_aim_ref': 'Z123'}},
                                  snapshot_sha256='reviewed-digest')
        with patch('ilr_reporting.admin_preview.EnrolmentUser.all_learners') as learners, \
             patch('ilr_reporting.admin_preview._confirmed_placement', return_value=(None, cohort)), \
             patch('ilr_reporting.admin_preview.select_effective_version', return_value=version) as select, \
             patch('ilr_reporting.admin_preview.publication_snapshot',
                   return_value=(version.snapshot, 'reviewed-digest')), \
             patch('ilr_reporting.admin_preview.IlrProviderIdentity.objects') as providers:
            learners.using.return_value.only.return_value.filter.return_value.first.return_value = learner
            providers.filter.return_value.only.return_value.__getitem__.return_value = []
            result = learner_admin_preview(42, '2026-27')
        self.assertEqual(result['placement']['programme'], 'Confirmed programme')
        self.assertEqual(result['template']['snapshot']['programme_aim']['learn_aim_ref'], 'Z123')
        select.assert_called_once_with('programme-1', '2026-27', date(2026, 9, 1))

    def test_mismatched_template_digest_is_not_displayed_as_applicable(self):
        cohort = SimpleNamespace(programme_id='programme-1',
                                 programme=SimpleNamespace(name='Programme A'), name='Cohort A')
        version = SimpleNamespace(snapshot={}, snapshot_sha256='expected')
        with patch('ilr_reporting.admin_preview.EnrolmentUser.all_learners') as learners, \
             patch('ilr_reporting.admin_preview._confirmed_placement', return_value=(None, cohort)), \
             patch('ilr_reporting.admin_preview.select_effective_version', return_value=version), \
             patch('ilr_reporting.admin_preview.publication_snapshot', return_value=({}, 'wrong')), \
             patch('ilr_reporting.admin_preview.IlrProviderIdentity.objects') as providers:
            learners.using.return_value.only.return_value.filter.return_value.first.return_value = self.learner()
            providers.filter.return_value.only.return_value.__getitem__.return_value = []
            result = learner_admin_preview(42, '2026-27')
        self.assertIsNone(result['template'])
        self.assertIsNone(result['proposed_aims'])
        self.assertIn('The published ILR programme template failed its integrity check.', result['missing'])
