"""Administrator access remains available without rollout assignments."""
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from django.http import JsonResponse
from django.test import RequestFactory, SimpleTestCase

from .phase4b_views import _provider_gate
from .phase4b_service import Phase4bError, _aliases, create_profile
from .provider_access import ilr_administrator_required
from .learner_repository import LearnerIlrError, instantiate_episode
from .identity_verification import save_identity_verification
from .phase7_batch import _selection, preview_batch


class PermanentIlrAdministrationTests(SimpleTestCase):
    def setUp(self):
        self.request = RequestFactory().get('/enrolment_api/learners/42/ilr/reporting-profile/2026-27/')
        self.request.login_account = SimpleNamespace(pk=1, is_active=True, role='admin')
        self.view = Mock(return_value=JsonResponse({'profile': None}))

    def test_administrator_can_open_unassigned_learner_and_programme(self):
        self.assertEqual(ilr_administrator_required(self.view)(self.request, learner_id=42).status_code, 200)
        self.assertEqual(ilr_administrator_required(self.view)(self.request, programme_id=uuid4()).status_code, 200)
        self.assertEqual(self.view.call_count, 2)

    def test_non_administrator_cannot_open_ilr_administration(self):
        self.request.login_account.role = 'staff'
        self.assertEqual(ilr_administrator_required(self.view)(self.request, learner_id=42).status_code, 403)
        self.assertEqual(_provider_gate(self.request, edit=False).status_code, 403)
        self.view.assert_not_called()

    def test_administrator_provider_setup_does_not_require_separate_grant(self):
        self.assertIsNone(_provider_gate(self.request, edit=False))
        self.assertIsNone(_provider_gate(self.request, edit=True))
        self.assertIsNone(_provider_gate(self.request, approve=True))

    def test_implicit_postgresql_port_is_colocated_but_distinct_ports_are_not(self):
        default = {'ENGINE': 'django.db.backends.postgresql', 'NAME': 'neondb',
                   'HOST': 'approved.example', 'USER': 'owner', 'PORT': '5432'}
        enrolment = {**default, 'PORT': ''}
        aliases = {'default': SimpleNamespace(vendor='postgresql', settings_dict=default),
                   'enrolment': SimpleNamespace(settings_dict=enrolment)}
        with patch('ilr_reporting.phase4b_service.connections', aliases):
            self.assertIsNone(_aliases())
            enrolment['PORT'] = '6432'
            with self.assertRaises(Phase4bError) as raised:
                _aliases()
            self.assertEqual(raised.exception.code, 'database_boundary')

    @patch('ilr_reporting.learner_repository.select_effective_version', return_value=None)
    @patch('ilr_reporting.learner_repository.IlrLearnerEpisode.objects')
    @patch('ilr_reporting.learner_repository._confirmed_placement')
    @patch('ilr_reporting.learner_repository._identity')
    def test_episode_creation_reaches_template_check_without_assignments(
            self, identity, placement, episodes, _version):
        identity.return_value = SimpleNamespace()
        placement.return_value = (SimpleNamespace(), SimpleNamespace(
            programme=SimpleNamespace(pk=uuid4())))
        episodes.filter.return_value.first.return_value = None
        with self.assertRaises(LearnerIlrError) as raised:
            instantiate_episode.__wrapped__(42, collection_year='2026-27',
                learning_start_date='2026-09-10', idempotency_key=uuid4(),
                history_basis='no_prior_return_confirmed', history_note='Synthetic review',
                actual_commencement_confirmed=True, actor='synthetic:admin')
        self.assertEqual(raised.exception.code, 'template_missing')

    @patch('ilr_reporting.phase4b_service.IlrProviderIdentity.objects')
    @patch('ilr_reporting.phase4b_service._aliases')
    def test_ambiguous_identity_blocks_new_profile_without_writing(self, _aliases, providers):
        providers.filter.return_value.values_list.return_value.__getitem__.return_value = [uuid4(), uuid4()]
        with self.assertRaises(Phase4bError) as raised:
            create_profile.__wrapped__(42, provider_id=uuid4(), year='2026-27',
                reporting_date='2026-09-10', actor='synthetic:admin', reason='Review')
        self.assertEqual(raised.exception.code, 'provider_ambiguous')
        providers.create.assert_not_called()

    @patch('ilr_reporting.identity_verification.IlrReportingAuditEvent.objects')
    @patch('ilr_reporting.identity_verification.current_identity_verification')
    @patch('ilr_reporting.identity_verification._lock')
    def test_identity_decision_uses_existing_provider_learner_transaction_lock(
            self, lock, current, events):
        provider_id = uuid4()
        profile = SimpleNamespace(provider_id=provider_id, learner_id=42)
        current.side_effect = [
            {'verified': True, 'verification_date': '2026-09-10', 'details': 'Earlier check'},
            {'verified': False, 'verification_date': None, 'details': ''},
        ]
        save_identity_verification.__wrapped__(profile,
            values={'verified': False, 'verification_date': None, 'details': ''},
            actor='synthetic:admin', reason='Review changed')
        lock.assert_called_once_with(42, provider_id)
        events.create.assert_called_once()

    @patch('ilr_reporting.phase7_batch.qa_state')
    @patch('ilr_reporting.phase7_batch._management_profile_reads')
    @patch('ilr_reporting.phase7_batch.IlrLearnerReportingProfile.objects')
    def test_batch_selection_uses_pinned_profile_without_assignment(
            self, profiles, reads, eligibility):
        provider = SimpleNamespace(pk=uuid4())
        profile = SimpleNamespace(id=uuid4(), learner_id=42,
                                  provider_id=provider.pk, collection_year='2026-27')
        revision = SimpleNamespace(id=uuid4(), snapshot_sha256='sha')
        data = {'revision': revision, 'snapshot': {'episodes': []},
                'export_gate': {'eligible': True, 'blockers': []}}
        reads.return_value = {profile.id: data}
        profiles.filter.return_value.select_related.return_value = [profile]
        entry = {'profile_id': str(profile.id), 'candidate_id': str(revision.id),
                 'candidate_sha256': 'sha'}
        self.assertEqual(_selection(provider, '2026-27', [entry], 'R14')[0]['profile'], profile)
        eligibility.assert_called_once_with(profile.id, reads=data, summary_only=True)
        self.assertEqual(profiles.filter.call_args.kwargs['provider_id'], provider.pk)
        self.assertEqual(profiles.filter.call_args.kwargs['collection_year'], '2026-27')
        profiles.filter.return_value.select_related.return_value = []
        with self.assertRaises(Phase4bError) as raised:
            _selection(provider, '2026-27', [entry], 'R14')
        self.assertEqual(raised.exception.code, 'provider_scope')

    @patch('ilr_reporting.phase7_batch.management_list',
           return_value={'counts': {'reporting_not_started': 3}})
    @patch('ilr_reporting.phase7_batch._aliases')
    def test_full_official_return_remains_blocked(self, _aliases, _management):
        result = preview_batch(provider_id=uuid4(), year='2026-27', period='R01',
                               export_type='full_provider', entries=[])
        self.assertFalse(result['eligible'])
        self.assertFalse(result['historical_population_known'])
