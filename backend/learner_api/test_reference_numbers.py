"""Synthetic reference allocation tests without an application database."""
import re
import uuid
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.db import IntegrityError
from django.test import SimpleTestCase

from .reference_numbers import (
    ALPHABET, PREFIX, ReferenceAllocationError,
    _database_alias, _is_reference_collision, generate_reference, save_new_learner,
)


def integrity_error(constraint):
    error = IntegrityError('synthetic unique violation')
    error.__cause__ = Exception('synthetic driver error')
    error.__cause__.diag = SimpleNamespace(constraint_name=constraint)
    return error


class LearnerReferencePolicyTests(SimpleTestCase):
    @patch('learner_api.reference_numbers.router.db_for_write', return_value='enrolment')
    @patch('learner_api.reference_numbers.connections')
    def test_same_postgres_database_accepts_implicit_default_port(self, connections, _router):
        common = {'ENGINE': 'django.db.backends.postgresql', 'NAME': 'neondb',
                  'HOST': 'child.example.test', 'USER': 'neondb_owner'}
        connections.__getitem__.side_effect = {
            'default': SimpleNamespace(settings_dict={**common, 'PORT': '5432'}),
            'enrolment': SimpleNamespace(settings_dict={**common, 'PORT': ''},
                                         vendor='postgresql'),
        }.__getitem__
        self.assertEqual(_database_alias(SimpleNamespace(), None), 'enrolment')
        connections['enrolment'].settings_dict['HOST'] = 'source.example.test'
        with self.assertRaisesRegex(ReferenceAllocationError, 'colocated'):
            _database_alias(SimpleNamespace(), None)

    def test_secure_generator_format_and_alphabet(self):
        with patch('learner_api.reference_numbers.secrets.choice', return_value='7') as choice:
            self.assertEqual(generate_reference(), 'KBC777777777')
            self.assertEqual(choice.call_count, 9)
            self.assertTrue(all(call.args == (ALPHABET,) for call in choice.call_args_list))
        generated = {generate_reference() for _ in range(500)}
        self.assertEqual(len(generated), 500)
        self.assertTrue(all(re.fullmatch(r'KBC[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{9}', value)
                            for value in generated))
        self.assertEqual(PREFIX, 'KBC')

    def test_only_reference_uniqueness_errors_are_retryable(self):
        self.assertTrue(_is_reference_collision(integrity_error('created_users_ilr_reference_unique')))
        self.assertTrue(_is_reference_collision(integrity_error('ilr_learner_reference_value_key')))
        self.assertTrue(_is_reference_collision(integrity_error('ilr_reference_value_normalized_uq')))
        self.assertFalse(_is_reference_collision(integrity_error('some_other_unique_key')))

    @patch('learner_api.reference_numbers._database_alias', return_value='enrolment')
    @patch('learner_api.reference_numbers.transaction.atomic', side_effect=lambda **_: nullcontext())
    @patch('learner_api.reference_numbers.generate_reference', side_effect=['KBC777777777', 'KBC888888888'])
    @patch('programme_suitability.phase4b_identity_models.IlrLearnerReference.objects')
    def test_collision_retries_with_same_learner_uuid(self, reservations, _generate, _atomic, _alias):
        identity = uuid.uuid4()
        instance = SimpleNamespace(reference_number=None, pk=None, uuid=identity,
                                   _state=SimpleNamespace(adding=True))
        saved = []

        def save_base(*_args, **_kwargs):
            saved.append((instance.reference_number, instance.uuid))
            instance.pk = 42
            if len(saved) == 1:
                raise integrity_error('created_users_ilr_reference_unique')

        save_new_learner(instance, save_base, (), {})
        self.assertEqual(saved, [('KBC777777777', identity), ('KBC888888888', identity)])
        self.assertEqual(instance.reference_number, 'KBC888888888')
        reservations.using.return_value.create.assert_called_once_with(
            learner_id=42, learner_uuid=identity, value='KBC888888888',
            source='generated', created_by='system:learner_creation',
        )

    @patch('learner_api.reference_numbers._database_alias', return_value='enrolment')
    def test_client_supplied_reference_is_rejected_before_write(self, _alias):
        instance = SimpleNamespace(reference_number='KBC777777777')
        with self.assertRaisesRegex(ReferenceAllocationError, 'assigned by the backend'):
            save_new_learner(instance, Mock(), (), {})
