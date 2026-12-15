"""Synthetic batch acceptance on the identity-checked disposable PostgreSQL 18 DB."""
import hashlib
import json
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import django
django.setup()

from django.conf import settings  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.db import DatabaseError, connection, connections, transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402
from lxml import etree  # noqa: E402

from learner_api.models import EnrolmentUser  # noqa: E402
from programme_suitability.learner_ilr_models import IlrLearnerEpisode, IlrLearningDelivery  # noqa: E402
from programme_suitability.phase4b_models import IlrReportingRevision  # noqa: E402
from programme_suitability.phase7_models import IlrBatch, IlrBatchMembership, IlrXmlArtifact  # noqa: E402
from programme_suitability.phase8b_access_models import (  # noqa: E402
    IlrLearnerProviderAssignment, IlrProviderStaffGrant)
from . import phase4b_postgres_rehearsal as phase4b_fixture  # noqa: E402
from .phase4b_service import Phase4bError, create_profile, open_correction  # noqa: E402
from .phase5_qa import run_validation  # noqa: E402
from .phase7_batch import generate_batch, management_list, preview_batch  # noqa: E402
from .phase6_xml import schema_release  # noqa: E402


class Phase7PostgresRehearsal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        phase4b_fixture._local_only()

    setUp = phase4b_fixture.Phase4bPostgresRehearsal.setUp
    _valid_qa_candidate = phase4b_fixture.Phase4bPostgresRehearsal._valid_qa_candidate

    def _second_learner(self):
        learner = EnrolmentUser.all_learners.using('enrolment').create(
            username='Synthetic second batch learner',
            email=f'phase7-{uuid.uuid4().hex}@example.invalid', learner_type='apprenticeship')
        episode = IlrLearnerEpisode.objects.create(
            learner_id=learner.id, learner_uuid=learner.uuid,
            catalogue_programme=self.programme, confirmed_cohort=self.cohort,
            template_version=self.template, collection_year='2026-27',
            learning_start_date=date(2026, 9, 10), episode_number=1,
            idempotency_key=uuid.uuid4(), source_assessment_id=2,
            source_assessment_revision=1, source_confirmation_at=timezone.now(),
            source_placement={}, created_by=self.actor)
        programme = IlrLearningDelivery.objects.create(
            episode=episode, learner_id=learner.id, aim_type='1', aim_seq_number=1,
            learn_aim_ref='SYN001', funding_model='36', programme_type='25',
            standard_code='100', start_date=date(2026, 9, 10),
            created_by=self.actor, updated_by=self.actor)
        component = IlrLearningDelivery.objects.create(
            episode=episode, learner_id=learner.id, parent_aim=programme,
            aim_type='3', aim_seq_number=2, learn_aim_ref='SYN002',
            funding_model='36', programme_type='25', standard_code='100',
            start_date=date(2026, 9, 10), created_by=self.actor, updated_by=self.actor)
        profile = create_profile(learner.id, provider_id=self.provider.id,
            year='2026-27', reporting_date='2026-12-12', actor=self.actor,
            reason='Synthetic second batch learner')
        IlrLearnerProviderAssignment.objects.create(learner_id=learner.id,
            provider=self.provider, reason='Synthetic scope', assigned_by=self.actor)
        return learner, episode, programme, component, profile

    def test_batch_persistence_replay_repeated_return_and_exact_download(self):
        candidate_1 = self._valid_qa_candidate()
        run_validation(self.profile.id, actor=self.actor)
        first_profile = self.profile
        self.learner, self.episode, self.programme_aim, self.component_aim, self.profile = self._second_learner()
        candidate_2 = self._valid_qa_candidate(
            uln='1000000019', ni='AB123457C', given='Second', family='Synthetic')
        run_validation(self.profile.id, actor=self.actor)
        entries = [
            {'profile_id': str(first_profile.id), 'candidate_id': str(candidate_1.id),
             'candidate_sha256': candidate_1.snapshot_sha256},
            {'profile_id': str(self.profile.id), 'candidate_id': str(candidate_2.id),
             'candidate_sha256': candidate_2.snapshot_sha256},
        ]
        preview = preview_batch(provider_id=self.provider.id, year='2026-27', period='R04',
            export_type='diagnostic_filtered', entries=entries)
        self.assertTrue(preview['eligible'], preview['blockers'])
        self.assertEqual(preview['aim_count'], 4)
        early = preview_batch(provider_id=self.provider.id, year='2026-27', period='R01',
            export_type='diagnostic_filtered', entries=entries)
        self.assertFalse(early['eligible'])
        self.assertTrue(any('cutoff' in item for item in early['blockers']))
        full = preview_batch(provider_id=self.provider.id, year='2026-27', period='R04',
            export_type='full_provider', entries=[])
        self.assertFalse(full['eligible'])
        self.assertTrue(full['blockers'])
        key = uuid.uuid4()
        args = dict(provider_id=self.provider.id, year='2026-27', period='R04',
            export_type='diagnostic_filtered', entries=entries, reason='Synthetic batch test',
            request_key=key, actor=self.actor)
        batch = generate_batch(**args)
        artifact = IlrXmlArtifact.objects.get(batch=batch)
        original = bytes(artifact.xml_bytes)
        self.assertEqual(hashlib.sha256(original).hexdigest(), artifact.artifact_sha256)
        self.assertTrue(artifact.filename.startswith('DIAGNOSTIC-ILR-'))
        self.assertTrue(schema_release()[0].validate(etree.fromstring(original)))
        ns = {'i': 'ILR/2026-27'}
        root = etree.fromstring(original)
        self.assertEqual(len(root.xpath('/i:Message/i:Header', namespaces=ns)), 1)
        self.assertEqual(len(root.xpath('/i:Message/i:Learner', namespaces=ns)), 2)
        self.assertEqual(len(root.xpath('//i:LearningDelivery', namespaces=ns)), 4)
        for field in ('ULN', 'NINumber'):
            values = root.xpath(f'/i:Message/i:Learner/i:{field}/text()', namespaces=ns)
            self.assertEqual(len(values), 2)
            self.assertEqual(len(set(values)), 2)
        for field in ('FamilyName', 'GivenNames', 'DateOfBirth'):
            self.assertEqual(len(root.xpath(f'/i:Message/i:Learner/i:{field}', namespaces=ns)), 2)
        self.assertEqual(IlrBatchMembership.objects.filter(batch=batch).count(), 2)
        self.assertEqual(generate_batch(**args).id, batch.id)
        with self.assertRaises(Phase4bError):
            generate_batch(**{**args, 'reason': 'Changed request'})
        next_batch = generate_batch(**{**args, 'period': 'R05', 'request_key': uuid.uuid4()})
        self.assertNotEqual(next_batch.id, batch.id)
        self.assertEqual(IlrReportingRevision.objects.filter(profile=first_profile).count(), 1)
        self.assertEqual(IlrBatchMembership.objects.filter(revision=candidate_1).count(), 2)
        concurrent_args = {**args, 'period': 'R07', 'request_key': uuid.uuid4()}
        def repeat(_):
            try:
                return generate_batch(**concurrent_args).id
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            concurrent_ids = list(pool.map(repeat, (1, 2)))
        self.assertEqual(concurrent_ids[0], concurrent_ids[1])
        self.assertEqual(IlrBatch.objects.filter(request_key=concurrent_args['request_key']).count(), 1)
        client = Client()
        if settings.SETTINGS_MODULE == 'ilr_reporting.postgres_phase8b_settings':
            user = User.objects.create_user(username=f'batch-test-{uuid.uuid4().hex}',
                                            is_staff=True, is_superuser=True)
            IlrProviderStaffGrant.objects.create(provider=self.provider,
                principal=f'django:{user.pk}', reason='Synthetic batch download',
                granted_by=self.actor)
            client.force_login(user)
        response = client.get(f'/enrolment_api/ilr/batches/{batch.id}/download/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, original)
        self.assertIn(artifact.filename, response['Content-Disposition'])
        detail = client.get(f'/enrolment_api/ilr/batches/{batch.id}/')
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(len(detail.json()['members']), 2)
        self.assertEqual({row['revision_id'] for row in detail.json()['members']},
                         {str(candidate_1.id), str(candidate_2.id)})
        visible_second = management_list(provider_id=self.provider.id, year='2026-27',
            search='Synthetic second batch learner')
        self.assertEqual(visible_second['learners'][0]['programme'], self.programme.name)
        self.assertEqual(visible_second['learners'][0]['cohort'], self.cohort.name)
        filtered_second = management_list(provider_id=self.provider.id, year='2026-27',
            programme=self.programme.name, cohort=self.cohort.name,
            search='Synthetic second batch learner')
        self.assertEqual(filtered_second['total'], 1)
        listing = management_list(provider_id=self.provider.id, year='2026-27',
                                  search='Synthetic legacy collision')
        self.assertEqual(listing['learners'], [])  # Unassigned legacy identities cannot leak across providers.
        self.assertFalse(listing['full_return']['eligible'])
        with self.assertRaises(DatabaseError):
            IlrXmlArtifact.objects.filter(pk=artifact.id).update(filename='changed.xml')
        with self.assertRaises(DatabaseError):
            IlrBatchMembership.objects.filter(batch=batch).delete()
        member = IlrBatchMembership.objects.get(batch=batch, profile=first_profile)
        wrong_reference = self.profile.initial_reference_id
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute('INSERT INTO public.ilr_batch_membership '
                        '(id, batch_id, profile_id, revision_id, reference_id, validation_event_id, '
                        'snapshot_sha256, source_digest, validation_digest, aim_count) '
                        'VALUES (gen_random_uuid(), %s, %s, %s, %s, %s, %s, %s, %s, %s)',
                        [str(batch.id), str(first_profile.id), str(candidate_1.id),
                         str(wrong_reference), str(member.validation_event_id),
                         member.snapshot_sha256, member.source_digest,
                         member.validation_digest, member.aim_count])
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                IlrXmlArtifact.objects.create(batch=next_batch, xml_bytes=b'bad',
                    artifact_sha256='0' * 64, filename=artifact.filename,
                    xsd_sha256=artifact.xsd_sha256, rule_sha256=artifact.rule_sha256,
                    generated_at=timezone.now())
        open_correction(first_profile.id, request_key=uuid.uuid4(),
            expected_candidate=candidate_1.id, actor=self.actor, reason='Synthetic later correction')
        with self.assertRaises(Phase4bError):
            generate_batch(**{**args, 'period': 'R06', 'request_key': uuid.uuid4()})

    def test_cross_learner_duplicate_uln_and_ni_block_batch(self):
        first = self._valid_qa_candidate()
        run_validation(self.profile.id, actor=self.actor)
        first_profile = self.profile
        self.learner, self.episode, self.programme_aim, self.component_aim, self.profile = self._second_learner()
        second = self._valid_qa_candidate(given='Second', family='Synthetic')
        run_validation(self.profile.id, actor=self.actor)
        entries = [
            {'profile_id': str(profile.id), 'candidate_id': str(revision.id),
             'candidate_sha256': revision.snapshot_sha256}
            for profile, revision in ((first_profile, first), (self.profile, second))]
        preview = preview_batch(provider_id=self.provider.id, year='2026-27', period='R04',
            export_type='diagnostic_filtered', entries=entries)
        self.assertFalse(preview['eligible'])
        self.assertTrue(any('R_59' in message for message in preview['blockers']))
        self.assertTrue(any('Identity review' in message for message in preview['blockers']))
        with self.assertRaises(Phase4bError):
            generate_batch(provider_id=self.provider.id, year='2026-27', period='R04',
                export_type='diagnostic_filtered', entries=entries, reason='Negative identity fixture',
                request_key=uuid.uuid4(), actor=self.actor)
