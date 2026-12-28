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
        self.assertEqual(issuance_missing(answers, verified_email=True), [])
        employer = SimpleNamespace(pdf_sha256='hash', authority_declared=True,
                                   verified_email='rep@example.test', employer_id=None, account_id=None)
        self.assertFalse(completion_valid(issue_id='issue', artifact_hash='hash', employer_signature=employer,
            provider_signature=None, provider_required=True, manager_assigned=True,
            representative_email='rep@example.test'))
        self.assertTrue(completion_valid(issue_id='issue', artifact_hash='hash', employer_signature=employer,
            provider_signature=None, provider_required=False, manager_assigned=True,
            representative_email='rep@example.test'))
        self.assertFalse(completion_valid(issue_id='issue', artifact_hash='hash', employer_signature=employer,
            provider_signature=None, provider_required=False, manager_assigned=True,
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

    def test_account_conflict_never_reuses_other_subject(self):
        person = SimpleNamespace(pk=5)
        other = SimpleNamespace(subject_type='staff', subject_id=2, role='staff')
        with patch.object(services, 'ensure_account', return_value=(other, False)):
            with self.assertRaises(ContractConflict):
                services._account(person)

    def test_shared_contact_service_resolves_contract_parties(self):
        representative = {'name': 'Representative', 'email': 'rep@example.test', 'phone': '111'}
        with patch.object(services, 'match_or_create_contact', return_value=SimpleNamespace(pk=7)) as match:
            self.assertEqual(services._contract_contact(representative, 10, services.REPRESENTATIVE).pk, 7)
            self.assertEqual(services._contract_contact(representative, 10, services.MANAGER).pk, 7)
        self.assertEqual([call.kwargs['contact_type'] for call in match.call_args_list],
                         [services.REPRESENTATIVE, services.MANAGER])
