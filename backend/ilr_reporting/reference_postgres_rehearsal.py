"""Run directly with approved disposable settings; never through a shared DB."""
import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import django

django.setup()

from django.conf import settings  # noqa: E402
from django.db import DatabaseError, connections, router, transaction  # noqa: E402
from django.test import override_settings  # noqa: E402

from learner_api.models import EnrolmentUser  # noqa: E402
from learner_api.reference_numbers import ReferenceAllocationError, generate_reference  # noqa: E402
from programme_suitability.phase4b_identity_models import IlrLearnerReference  # noqa: E402


def _local_only():
    expected = ('django.db.backends.postgresql', '127.0.0.1', '55550', 'ilr_phase2b_disposable')
    if os.environ.get('ILR_DISPOSABLE_POSTGRES_APPROVED') != '1':
        raise RuntimeError('Disposable PostgreSQL approval flag required')
    for alias in ('default', 'enrolment'):
        cfg = connections[alias].settings_dict
        actual = (cfg['ENGINE'], cfg['HOST'], str(cfg['PORT']), cfg['NAME'])
        if actual != expected:
            raise RuntimeError('Refusing reference tests outside approved disposable PostgreSQL')
    if not settings.ILR_REFERENCE_ALLOCATION_ENABLED:
        raise RuntimeError('Reference allocation must be enabled in isolated settings')


class ReferencePostgresRehearsal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _local_only()

    def _create(self):
        return EnrolmentUser.all_learners.using('enrolment').create(
            username='Synthetic reference learner',
            email=f'synthetic-{uuid.uuid4().hex}@example.invalid',
            learner_type='apprenticeship',
        )

    def test_null_reference_is_rejected_when_allocator_disabled_after_0045(self):
        with self.assertRaises(DatabaseError):
            with override_settings(ILR_REFERENCE_ALLOCATION_ENABLED=False):
                EnrolmentUser.all_learners.using('enrolment').create(
                    username='Synthetic disabled allocator',
                    email=f'disabled-{uuid.uuid4().hex}@example.invalid',
                    learner_type='apprenticeship')

    def test_reporting_features_can_be_disabled_while_allocator_stays_on(self):
        with override_settings(ILR_TEMPLATE_PERSISTENCE_ENABLED=False,
                ILR_LEARNER_PERSISTENCE_ENABLED=False,
                ILR_PHASE4B_PERSISTENCE_ENABLED=False,
                ILR_PHASE5_QA_ENABLED=False,
                ILR_PHASE6_DIAGNOSTIC_XML_ENABLED=False,
                ILR_PHASE7_BATCH_ENABLED=False):
            learner = self._create()
        reservation = IlrLearnerReference.objects.using('enrolment').get(learner_id=learner.pk)
        self.assertEqual(reservation.value, learner.reference_number)

    def test_enrolment_alias_rollback_reverts_both_learner_and_reservation(self):
        email = f'rollback-{uuid.uuid4().hex}@example.invalid'
        with self.assertRaisesRegex(RuntimeError, 'synthetic abort'):
            with transaction.atomic(using='enrolment'):
                learner = EnrolmentUser.all_learners.using('enrolment').create(
                    username='Synthetic rollback', email=email,
                    learner_type='apprenticeship')
                self.assertTrue(IlrLearnerReference.objects.using('enrolment').filter(
                    learner_id=learner.pk).exists())
                raise RuntimeError('synthetic abort')
        self.assertFalse(EnrolmentUser.all_learners.using('enrolment').filter(email=email).exists())
        self.assertFalse(IlrLearnerReference.objects.using('enrolment').filter(
            learner_uuid=learner.uuid).exists())

    def test_default_alias_rollback_does_not_rollback_enrolment_alias(self):
        if router.db_for_write(EnrolmentUser) != 'enrolment':
            self.skipTest('Requires the actual EnrolmentRouter')
        email = f'alias-boundary-{uuid.uuid4().hex}@example.invalid'
        with self.assertRaisesRegex(RuntimeError, 'default abort'):
            with transaction.atomic(using='default'):
                learner = EnrolmentUser.all_learners.create(
                    username='Synthetic alias boundary', email=email,
                    learner_type='apprenticeship')
                raise RuntimeError('default abort')
        # The production router selects enrolment: physically colocated aliases
        # still own independent connections and transaction scopes.
        self.assertTrue(EnrolmentUser.all_learners.using('enrolment').filter(pk=learner.pk).exists())
        self.assertTrue(IlrLearnerReference.objects.using('enrolment').filter(
            learner_id=learner.pk).exists())

    def test_repeated_same_email_cannot_reserve_a_second_reference(self):
        first = self._create()
        before = IlrLearnerReference.objects.using('enrolment').filter(source='generated').count()
        with self.assertRaisesRegex(ReferenceAllocationError, 'already has an enrolment account'):
            EnrolmentUser.all_learners.using('enrolment').create(
                username='Repeated synthetic learner', email=first.email.upper(),
                learner_type='apprenticeship')
        self.assertEqual(IlrLearnerReference.objects.using('enrolment').filter(source='generated').count(), before)

    def test_two_connections_same_email_allocate_only_one_reference(self):
        address = f'parallel-{uuid.uuid4().hex}@example.invalid'
        before = IlrLearnerReference.objects.using('enrolment').filter(source='generated').count()
        def create(index):
            try:
                row = EnrolmentUser.all_learners.using('enrolment').create(
                    username=f'Synthetic parallel learner {index}', email=address,
                    learner_type='apprenticeship')
                return row.reference_number
            except ReferenceAllocationError:
                return None
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(create, (1, 2)))
        self.assertEqual(sum(bool(value) for value in results), 1)
        self.assertEqual(IlrLearnerReference.objects.using('enrolment').filter(source='generated').count(), before + 1)

    def test_unregistered_preexisting_legacy_reference_blocks_collision(self):
        legacy = EnrolmentUser.all_learners.using('enrolment').get(pk=900001)
        self.assertEqual(legacy.reference_number, 'KBC777777777')
        self.assertFalse(IlrLearnerReference.objects.using('enrolment').filter(value=legacy.reference_number).exists())
        fresh = generate_reference()
        while fresh == legacy.reference_number or IlrLearnerReference.objects.using('enrolment').filter(value=fresh).exists():
            fresh = generate_reference()
        with patch('learner_api.reference_numbers.generate_reference', side_effect=[legacy.reference_number, fresh]):
            allocated = self._create()
        self.assertEqual(allocated.reference_number, fresh)
        legacy.refresh_from_db(using='enrolment')
        self.assertEqual(legacy.reference_number, 'KBC777777777')

    def test_registry_cannot_claim_another_unregistered_legacy_reference(self):
        legacy = EnrolmentUser.all_learners.using('enrolment').get(pk=900001)
        self.assertFalse(IlrLearnerReference.objects.using('enrolment').filter(
            value=legacy.reference_number).exists())
        with self.assertRaises(DatabaseError):
            with transaction.atomic(using='enrolment'):
                IlrLearnerReference.objects.using('enrolment').create(
                    learner_id=900002, learner_uuid=uuid.uuid4(),
                    value=legacy.reference_number, source='historical_import',
                    evidence='Synthetic collision probe', created_by='test:synthetic')
        legacy.refresh_from_db(using='enrolment')
        self.assertEqual(legacy.reference_number, 'KBC777777777')

    def test_orm_allocation_collision_retry_and_permanence(self):
        first = self._create()
        self.assertRegex(first.reference_number,
                         r'^KBC[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{9}$')
        reservation = IlrLearnerReference.objects.using('enrolment').get(learner_id=first.pk)
        self.assertEqual((reservation.value, reservation.learner_uuid, reservation.source),
                         (first.reference_number, first.uuid, 'generated'))
        self.assertIsNone(reservation.provider_id)

        second_reference = generate_reference()
        while second_reference == first.reference_number or IlrLearnerReference.objects.using('enrolment').filter(
                value=second_reference).exists():
            second_reference = generate_reference()
        with patch('learner_api.reference_numbers.generate_reference',
                   side_effect=[first.reference_number, second_reference]):
            second = self._create()
        self.assertEqual(second.reference_number, second_reference)
        self.assertEqual(IlrLearnerReference.objects.using('enrolment').filter(
            learner_id=second.pk).count(), 1)

        first.programme = 'Synthetic new programme'
        first.employer = 'Synthetic new employer'
        first.save(using='enrolment', update_fields=['programme', 'employer'])
        first.refresh_from_db(using='enrolment')
        self.assertEqual(first.reference_number, reservation.value)

        with self.assertRaises(DatabaseError):
            with transaction.atomic(using='enrolment'):
                with connections['enrolment'].cursor() as cursor:
                    cursor.execute('UPDATE enrolment."Created_users" SET "Reference_number" = %s WHERE id = %s',
                                   ['KBC' + 'Y' * 9, first.pk])
        with self.assertRaises(DatabaseError):
            with transaction.atomic(using='enrolment'):
                IlrLearnerReference.objects.using('enrolment').filter(pk=reservation.pk).delete()

    def test_unreserved_insert_and_invalid_registry_value_fail(self):
        with self.assertRaises(DatabaseError):
            with transaction.atomic(using='enrolment'):
                with override_settings(ILR_REFERENCE_ALLOCATION_ENABLED=False):
                    EnrolmentUser.all_learners.using('enrolment').create(
                        username='Synthetic unreserved learner',
                        email=f'unreserved-{uuid.uuid4().hex}@example.invalid',
                        learner_type='apprenticeship',
                        reference_number='KBC' + 'X' * 9,
                    )
        with self.assertRaises(DatabaseError):
            with transaction.atomic(using='enrolment'):
                IlrLearnerReference.objects.using('enrolment').create(
                    learner_id=uuid.uuid4().int % 1_000_000_000 + 1000,
                    learner_uuid=uuid.uuid4(), value='KBC000000000',
                    source='generated', created_by='test:synthetic',
                )
        with self.assertRaises(DatabaseError):
            with transaction.atomic(using='enrolment'):
                IlrLearnerReference.objects.using('enrolment').create(
                    learner_id=uuid.uuid4().int % 1_000_000_000 + 1000,
                    learner_uuid=uuid.uuid4(), value='KBC' + 'W' * 9,
                    source='generated', created_by='test:synthetic',
                )

    def test_two_connections_cannot_allocate_same_reference(self):
        candidate = generate_reference()

        def create_one():
            try:
                learner = self._create()
                return ('ok', learner.pk)
            except ReferenceAllocationError:
                return ('collision', None)
            finally:
                connections.close_all()

        with patch('learner_api.reference_numbers.generate_reference', return_value=candidate), \
                patch('learner_api.reference_numbers.MAX_ATTEMPTS', 1):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: create_one(), range(2)))
        self.assertEqual(sorted(result[0] for result in results), ['collision', 'ok'])
        self.assertEqual(IlrLearnerReference.objects.using('enrolment').filter(value=candidate).count(), 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
