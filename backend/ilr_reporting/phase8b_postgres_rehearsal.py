"""Authenticated, two-provider negative access tests on the disposable PG18 DB."""
import hashlib
import json
import unittest
import uuid
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import django
django.setup()

from django.contrib.auth.models import User  # noqa: E402
from django.db import DatabaseError, transaction  # noqa: E402
from django.test import Client, RequestFactory  # noqa: E402
from django.contrib.auth.models import AnonymousUser  # noqa: E402
from django.utils import timezone  # noqa: E402

from programme_suitability.phase4b_identity_models import IlrProviderIdentity  # noqa: E402
from programme_suitability.catalog_models import CatalogCohort, CatalogProgramme  # noqa: E402
from programme_suitability.learner_ilr_models import IlrLearnerEpisode  # noqa: E402
from programme_suitability.phase8b_access_models import (  # noqa: E402
    IlrLearnerProviderAssignment, IlrProgrammeProviderAssignment,
    IlrProviderStaffGrant)
from programme_suitability.phase7_models import IlrXmlArtifact  # noqa: E402
from .phase4b_postgres_rehearsal import _local_only  # noqa: E402
from .phase7_postgres_rehearsal import Phase7PostgresRehearsal  # noqa: E402
from .phase5_qa import run_validation  # noqa: E402
from .phase7_batch import generate_batch, management_list, preview_batch  # noqa: E402
from .phase4b_service import Phase4bError  # noqa: E402
from .template_repository import publish_template, save_draft  # noqa: E402
from .template_rules import publication_snapshot  # noqa: E402
from .test_template_rules import synthetic_template  # noqa: E402
from . import phase4b_views  # noqa: E402


class Phase8bPostgresRehearsal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _local_only()

    setUp = Phase7PostgresRehearsal.setUp
    _valid_qa_candidate = Phase7PostgresRehearsal._valid_qa_candidate

    def _client(self, label, provider=None, *, admin=False):
        user = User.objects.create_user(username=f'{label}-{uuid.uuid4().hex[:12]}',
                                        is_staff=True, is_superuser=admin)
        if provider:
            IlrProviderStaffGrant.objects.create(provider=provider,
                principal=f'django:{user.pk}', reason='Synthetic provider access',
                granted_by=self.actor)
        client = Client()
        client.force_login(user)
        return client, user

    def test_two_provider_http_object_boundary_and_exact_artifact(self):
        other = IlrProviderIdentity.objects.create(
            ukprn=uuid.uuid4().int % 90000000 + 10000000, status='approved',
            approved_by=self.actor, approved_at=timezone.now(), created_by=self.actor)
        allowed, owner = self._client('owner', self.provider, admin=True)
        denied, outsider = self._client('outsider', other, admin=True)
        missing, no_grant = self._client('missing', admin=True)
        candidate = self._valid_qa_candidate()
        run_validation(self.profile.id, actor=self.actor)
        batch = generate_batch(provider_id=self.provider.id, year='2026-27',
            period='R04', export_type='diagnostic_filtered',
            entries=[{'profile_id': str(self.profile.id), 'candidate_id': str(candidate.id),
                      'candidate_sha256': candidate.snapshot_sha256}],
            reason='Synthetic provider access', request_key=uuid.uuid4(), actor=self.actor)
        artifact = IlrXmlArtifact.objects.get(batch=batch)
        routes = [
            f'/enrolment_api/ilr/providers/{self.provider.id}/config/?year=2026-27',
            f'/enrolment_api/programme-structure/catalog/programmes/{self.programme.id}/ilr-template/?year=2026-27',
            f'/enrolment_api/learners/{self.learner.id}/ilr/episodes/',
            f'/enrolment_api/learners/{self.learner.id}/ilr/reporting-profile/2026-27/',
            f'/enrolment_api/learners/{self.learner.id}/ilr/reporting-profile/2026-27/validation/',
            f'/enrolment_api/learners/{self.learner.id}/ilr/reporting-profile/2026-27/diagnostic-xml/',
            f'/enrolment_api/learners/{self.learner.id}/ilr/reporting-profile/2026-27/batch-decisions/',
            f'/enrolment_api/ilr/management/?provider_id={self.provider.id}&year=2026-27',
            f'/enrolment_api/ilr/batches/{batch.id}/',
            f'/enrolment_api/ilr/batches/{batch.id}/download/',
        ]
        for path in routes:
            with self.subTest(path=path):
                self.assertEqual(allowed.get(path).status_code, 200, path)
                self.assertEqual(denied.get(path).status_code, 403, path)
                self.assertEqual(missing.get(path).status_code, 403, path)
        for path, payload in (
            ('/enrolment_api/ilr/batches/preview/', {'provider_id': str(self.provider.id)}),
            ('/enrolment_api/ilr/batches/', {'provider_id': str(self.provider.id)}),
            (f'/enrolment_api/learners/{self.learner.id}/ilr/reporting-profile/2026-27/',
             {'provider_id': str(other.id)}),
        ):
            with self.subTest(post=path):
                self.assertEqual(denied.post(path, data=json.dumps(payload),
                    content_type='application/json').status_code, 403)
        self.assertEqual(allowed.post(
            f'/enrolment_api/learners/{self.learner.id}/ilr/reporting-profile/2026-27/',
            data=json.dumps({'provider_id': str(other.id)}),
            content_type='application/json').status_code, 403)
        downloaded = allowed.get(routes[-1]).content
        self.assertEqual(downloaded, bytes(artifact.xml_bytes))
        self.assertEqual(hashlib.sha256(downloaded).hexdigest(), artifact.artifact_sha256)
        self.assertEqual(len(allowed.get(routes[-2]).json()['members']), 1)
        self.assertEqual(len(denied.get('/enrolment_api/ilr/providers/').json()['providers']), 1)
        self.assertEqual(denied.get('/enrolment_api/ilr/providers/').json()['providers'][0]['id'], str(other.id))
        self.assertEqual(missing.get('/enrolment_api/ilr/providers/').json()['providers'], [])
        from learner_api.models import EnrolmentUser
        unassigned = EnrolmentUser.all_learners.create(username='Synthetic unassigned learner',
            email=f'unassigned-{uuid.uuid4().hex}@example.invalid', learner_type='apprenticeship')
        self.assertEqual(allowed.get(
            f'/enrolment_api/learners/{unassigned.id}/ilr/episodes/').status_code, 403)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                IlrLearnerProviderAssignment.objects.filter(learner_id=self.learner.id).update(provider=other)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                IlrProgrammeProviderAssignment.objects.filter(programme=self.programme).delete()

    def test_admin_assignment_api_and_grant_revocation(self):
        admin, user = self._client('bootstrap', self.provider, admin=True)
        staff, staff_user = self._client('staff', admin=False)
        path = f'/enrolment_api/ilr/providers/{self.provider.id}/access/'
        payload = {'kind': 'staff', 'principal': f'django:{staff_user.pk}',
                   'reason': 'Synthetic two-provider assignment'}
        self.assertEqual(staff.post(path, data=json.dumps(payload),
            content_type='application/json').status_code, 403)
        self.assertEqual(admin.post(path, data=json.dumps(payload),
            content_type='application/json').status_code, 201)
        profile_path = f'/enrolment_api/learners/{self.learner.id}/ilr/reporting-profile/2026-27/'
        self.assertEqual(staff.get(profile_path).status_code, 200)
        self.assertEqual(admin.post(path, data=json.dumps({
            'kind': 'revoke_staff', 'principal': f'django:{staff_user.pk}',
            'reason': 'Synthetic revocation'}), content_type='application/json').status_code, 200)
        grant = IlrProviderStaffGrant.objects.get(principal=f'django:{staff_user.pk}', provider=self.provider)
        self.assertEqual((grant.revoked_by, grant.revocation_reason),
                         (f'django:{user.pk}', 'Synthetic revocation'))
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                IlrProviderStaffGrant.objects.filter(pk=grant.pk).update(active=True)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                IlrProviderStaffGrant.objects.filter(pk=grant.pk).delete()
        self.assertEqual(staff.get(profile_path).status_code, 403)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(user)
        self.assertEqual(csrf_client.post(path, data=json.dumps(payload),
            content_type='application/json').status_code, 403)

    def test_platform_staff_identity_uses_the_same_provider_boundary(self):
        other = IlrProviderIdentity.objects.create(
            ukprn=uuid.uuid4().int % 90000000 + 10000000, status='approved',
            approved_by=self.actor, approved_at=timezone.now(), created_by=self.actor)
        path = f'/enrolment_api/learners/{self.learner.id}/ilr/reporting-profile/2026-27/'
        def request(pk):
            value = RequestFactory().get(path)
            value.user = AnonymousUser()
            value.login_account = SimpleNamespace(pk=pk, role='staff',
                subject_type='staff', is_active=True)
            return value
        IlrProviderStaffGrant.objects.create(provider=self.provider, principal='platform:101',
            reason='Synthetic platform scope', granted_by=self.actor)
        IlrProviderStaffGrant.objects.create(provider=other, principal='platform:102',
            reason='Synthetic platform scope', granted_by=self.actor)
        with patch('enrolment_api.auth._accesses_of', return_value=frozenset({'enrolment'})):
            self.assertEqual(phase4b_views.learner_reporting_profile(
                request(101), learner_id=self.learner.id, year='2026-27').status_code, 200)
            self.assertEqual(phase4b_views.learner_reporting_profile(
                request(102), learner_id=self.learner.id, year='2026-27').status_code, 403)

    def test_cross_provider_episode_is_excluded_from_routes_ledger_and_batch(self):
        other = IlrProviderIdentity.objects.create(
            ukprn=uuid.uuid4().int % 90000000 + 10000000, status='approved',
            approved_by=self.actor, approved_at=timezone.now(), created_by=self.actor)
        programme = CatalogProgramme.objects.create(
            name='Synthetic other provider programme', code=f'OTHER-{uuid.uuid4().hex[:10]}',
            level=4, total_cost='10000.00', epa_cost='2000.00', status='active')
        cohort = CatalogCohort.objects.create(
            programme=programme, name='Synthetic other provider cohort',
            start_date=date(2026, 9, 1), training_end_date=date(2027, 9, 1),
            epa_unit='months')
        IlrProgrammeProviderAssignment.objects.create(
            programme=programme, provider=other, reason='Synthetic boundary', assigned_by=self.actor)
        template = synthetic_template()
        save_draft(programme.pk, '2026-27', expected_revision=0,
                   template=template, actor=self.actor)
        template_id = uuid.UUID(publish_template(
            programme.pk, '2026-27', expected_revision=1,
            reviewed_hash=publication_snapshot(template)[1],
            publication_key=uuid.uuid4(), actor=self.actor)['id'])
        IlrLearnerEpisode.objects.create(
            learner_id=self.learner.id, learner_uuid=self.learner.uuid,
            catalogue_programme=programme, confirmed_cohort=cohort,
            template_version_id=template_id, collection_year='2026-27',
            learning_start_date=date(2026, 10, 10), episode_number=2,
            idempotency_key=uuid.uuid4(), source_assessment_id=99,
            source_assessment_revision=1, source_confirmation_at=timezone.now(),
            source_placement={}, created_by=self.actor)
        client, _ = self._client('programme-boundary', self.provider)
        self.assertEqual(client.get(
            f'/enrolment_api/learners/{self.learner.id}/ilr/episodes/').status_code, 403)
        ledger = management_list(provider_id=self.provider.id, year='2026-27')
        self.assertNotIn(self.learner.id, [row['id'] for row in ledger['learners']])
        with self.assertRaises(Phase4bError) as raised:
            preview_batch(provider_id=self.provider.id, year='2026-27', period='R04',
                export_type='diagnostic_filtered', entries=[{
                    'profile_id': str(self.profile.id), 'candidate_id': str(uuid.uuid4()),
                    'candidate_sha256': '0' * 64}])
        self.assertEqual(raised.exception.code, 'provider_scope')


if __name__ == '__main__':
    unittest.main(verbosity=2)
