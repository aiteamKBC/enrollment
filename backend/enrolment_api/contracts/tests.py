"""Database-free service rules and an isolated in-memory SQL constraint smoke test."""
import sqlite3
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch
from django.test import SimpleTestCase

from .backfill import classify_legacy
from .domain import ContractConflict, completion_valid, issuance_missing, merge_answers, transition
from . import services


class ContractDomainTests(SimpleTestCase):
    def test_draft_merge_and_validation(self):
        saved = merge_answers({'organisation': {'size': 8}}, {'organisation': {'levy_status': 'no'}})
        self.assertEqual(saved['organisation'], {'size': 8, 'levy_status': 'no'})
        with self.assertRaises(ValueError):
            merge_answers(saved, {'admin_role': {'grant': True}})

    def test_issuance_and_completion_are_independent_of_status(self):
        answers = {'representative': {'name': 'A', 'email': 'a@example.test', 'phone': '111', 'authority_declared': True},
                   'organisation': {'name': 'Example Ltd', 'address_1': '1 Example Street', 'city': 'London',
                                    'postcode': 'E1 1AA', 'size': 8, 'levy_status': 'no',
                                    'agreement_type': 'fixed', 'agreement_expires_at': '2028-12-31'},
                   'learner': {'name': 'B', 'email': 'b@example.test', 'phone': '222'},
                   'programme': {'programme_ref': 'ME_L4', 'delivery_model': 'Online'},
                   'functional_skills': {'opt_in': False},
                   'line_manager': {'same_as_representative': True, 'confirmed': True},
                   'declarations': {'employer': True, 'terms_accepted': True, 'terms_version': 'v1'}}
        self.assertEqual(issuance_missing(answers, False, verified_email=True), [])
        self.assertIn('pending_sensitive_corrections', issuance_missing(answers, True, verified_email=True))
        employer = SimpleNamespace(pdf_sha256='hash', authority_declared=True,
                                   verified_email='rep@example.test', employer_id=None, account_id=None)
        self.assertFalse(completion_valid(issue_id='issue', artifact_hash='hash', employer_signature=employer,
            provider_signature=None, provider_required=True, pending_sensitive=False, manager_assigned=True,
            representative_email='rep@example.test'))
        self.assertTrue(completion_valid(issue_id='issue', artifact_hash='hash', employer_signature=employer,
            provider_signature=None, provider_required=False, pending_sensitive=False, manager_assigned=True,
            representative_email='rep@example.test'))
        self.assertFalse(completion_valid(issue_id='issue', artifact_hash='hash', employer_signature=employer,
            provider_signature=None, provider_required=False, pending_sensitive=False, manager_assigned=True,
            representative_email='other@example.test'))

    def test_transitions_reject_shortcuts(self):
        self.assertEqual(transition('awaiting_provider_signature', 'completed'), 'completed')
        with self.assertRaises(ContractConflict):
            transition('draft', 'completed')

    def test_backfill_never_auto_verifies(self):
        learner = {'employer_id': 4, 'organisation_id': 2}
        employer = {'id': 4, 'email': 'a@example.test', 'employer_group_ids': [2]}
        organisation = {'id': 2}
        self.assertEqual(classify_legacy(learner, employer, organisation)[0], 'candidate')
        self.assertEqual(classify_legacy(learner, {**employer, 'employer_group_ids': [3]}, organisation)[0], 'inconsistent')
        self.assertEqual(classify_legacy(learner, None, organisation)[0], 'orphan')

    def test_isolated_database_rejects_duplicate_active_relationships(self):
        database = sqlite3.connect(':memory:')
        try:
            database.executescript('''
                CREATE TABLE memberships (id TEXT PRIMARY KEY, employer_id INTEGER, organisation_id INTEGER, ended_at TEXT);
                CREATE UNIQUE INDEX active_membership ON memberships(employer_id, organisation_id) WHERE ended_at IS NULL;
                CREATE TABLE assignments (id TEXT PRIMARY KEY, learner_id INTEGER, ended_at TEXT);
                CREATE UNIQUE INDEX active_manager ON assignments(learner_id) WHERE ended_at IS NULL;
            ''')
            database.execute('INSERT INTO memberships VALUES (?,?,?,NULL)', ('a', 1, 2))
            with self.assertRaises(sqlite3.IntegrityError):
                database.execute('INSERT INTO memberships VALUES (?,?,?,NULL)', ('b', 1, 2))
            database.execute('INSERT INTO assignments VALUES (?,?,NULL)', ('a', 3))
            with self.assertRaises(sqlite3.IntegrityError):
                database.execute('INSERT INTO assignments VALUES (?,?,NULL)', ('b', 3))
        finally:
            database.close()

    def test_correction_detects_stale_master_without_writing_it(self):
        correction = SimpleNamespace(pk='correction', contract_id='contract', scope_id=None,
            target_kind='organisation', field_key='name', status='pending', original_value='Old', proposed_value='New',
            decided_by_account_id=None, decided_at=None, decision_reason=None, save=Mock())
        manager = Mock()
        manager.using.return_value.select_for_update.return_value.get.return_value = correction
        accounts = Mock()
        accounts.using.return_value.filter.return_value.exists.return_value = True
        with patch.object(services.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(services.ContractCorrection, 'objects', manager), \
             patch.object(services.LoginAccount, 'objects', accounts), \
             patch.object(services.ContractEvent, 'objects'), \
             patch.object(services, '_current_master_value', return_value='Changed') as current:
            result = services.decide_correction('correction', approver_account_id=1, approve=True, reason='Reviewed')
        self.assertEqual(result.status, 'stale')
        current.assert_called_once_with(correction)
        correction.save.assert_called_once()

    def test_account_conflict_never_reuses_other_subject(self):
        person = SimpleNamespace(pk=5)
        other = SimpleNamespace(subject_type='staff', subject_id=2, role='staff')
        with patch.object(services, 'ensure_account', return_value=(other, False)):
            with self.assertRaises(ContractConflict):
                services._account(person)

    def test_representative_only_is_contact_and_only_manager_is_provisioned(self):
        representative = {'name': 'Representative', 'email': 'rep@example.test', 'phone': '111'}
        manager = {'name': 'Manager', 'email': 'manager@example.test', 'phone': '222'}
        person = SimpleNamespace(pk=7, email='manager@example.test')
        membership = SimpleNamespace(pk='membership')
        account = SimpleNamespace(pk=8)
        with patch.object(services, '_person', return_value=(person, True)) as create_person, \
             patch.object(services, '_membership', return_value=membership) as create_membership, \
             patch.object(services, '_account', return_value=(account, True)) as create_account:
            self.assertEqual(services._provision_manager(representative, manager, 10),
                             (person, membership, account, True))
        create_person.assert_called_once_with('manager@example.test', 'Manager', '222')
        create_membership.assert_called_once_with(person, 10)
        create_account.assert_called_once_with(person)

    def test_self_nominated_manager_uses_contact_identity_once(self):
        representative = {'name': 'Representative', 'email': 'rep@example.test', 'phone': '111'}
        with patch.object(services, '_person', return_value=(SimpleNamespace(pk=7), True)) as create_person, \
             patch.object(services, '_membership', return_value=SimpleNamespace(pk=9)), \
             patch.object(services, '_account', return_value=(SimpleNamespace(pk=8), True)):
            services._provision_manager(representative, {'same_as_representative': True}, 10)
        create_person.assert_called_once_with('rep@example.test', 'Representative', '111')
