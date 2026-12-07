"""Derived contract dimensions with fictional, database-free evidence."""
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from . import prerequisite, status_presentation as presentation


class ContractPresentationTests(SimpleTestCase):
    def contract(self, status='draft', *, issued=False, provider=True):
        return SimpleNamespace(status=status, current_issue_id='issue' if issued else None,
                               provider_signature_required=provider)

    def display(self, status='draft', **kwargs):
        return presentation.dimensions(required=True, missing=[], contract=self.contract(status), **kwargs)

    def test_lifecycle_matrix(self):
        cases = [
            (None, 'ready_to_send'), ('draft', 'ready_to_send'),
            ('invited', 'awaiting_employer'), ('ready_to_issue', 'employer_completing'),
            ('correction_pending', 'correction_requested'),
            ('awaiting_employer_signature', 'awaiting_employer_signature'),
            ('awaiting_provider_signature', 'employer_signed_awaiting_kbc'),
            ('completed', 'fully_signed'), ('cancelled', 'cancelled'),
        ]
        for persisted, shown in cases:
            with self.subTest(persisted=persisted):
                self.assertEqual(presentation.dimensions(required=True, missing=[],
                    contract=self.contract(persisted) if persisted else None)['lifecycleStatus'], shown)
        self.assertEqual(presentation.dimensions(required=False, missing=[])['lifecycleStatus'], 'not_required')
        self.assertEqual(presentation.dimensions(required=False, missing=[], assessment_allowed=True)['assessmentStatus'],
                         'available_contract_not_required')
        self.assertEqual(presentation.dimensions(required=True, missing=['legal_unavailable'])['lifecycleStatus'],
                         'awaiting_legal_approval')
        self.assertEqual(presentation.dimensions(required=True, missing=['organisation_incomplete'])['lifecycleStatus'],
                         'setup_incomplete')

    def test_invitation_delivery_matrix_and_expiry_only_after_issue(self):
        invitation = SimpleNamespace(expires_at=SimpleNamespace(isoformat=lambda: '2027-01-01'))
        cases = [
            ('pending', None, None, False, 'created', 'created'),
            ('pending', None, object(), False, 'queued', 'queued'),
            ('pending', {'sent': True}, object(), False, 'sent', 'sent'),
            ('pending', {'sent': False}, object(), False, 'failed', 'retry_available'),
            ('pending', {'sent': True}, object(), True, 'opened', 'sent'),
            ('verified', {'sent': True}, object(), False, 'verified', 'sent'),
            ('expired', {'sent': True}, object(), False, 'expired', 'sent'),
            ('revoked', {'sent': True}, object(), False, 'revoked', 'sent'),
        ]
        for raw, details, attempt, opened, invitation_state, delivery_state in cases:
            with self.subTest(raw=raw, invitation=invitation_state):
                with patch('enrolment_api.contracts.invitation_workflow.invitation_status', return_value=raw):
                    shown = presentation.dimensions(required=True, missing=[], contract=self.contract('invited'),
                        invitation=invitation, delivery=SimpleNamespace(details=details) if details else None,
                        delivery_attempt=attempt, opened=opened)['invitationDelivery']
                self.assertEqual((shown['invitation'], shown['delivery']), (invitation_state, delivery_state))
                self.assertEqual(shown['expiresAt'], '2027-01-01')
        self.assertIsNone(self.display()['invitationDelivery']['expiresAt'])
        with patch('enrolment_api.contracts.invitation_workflow.invitation_status', return_value='expired'):
            expired = presentation.dimensions(required=True, missing=[], contract=self.contract('invited'),
                                              invitation=invitation)
        self.assertEqual(expired['lifecycleStatus'], 'expired')

    def test_signature_and_assessment_remain_independent(self):
        waiting = self.display('awaiting_employer_signature')
        self.assertEqual(waiting['signatureProgress'], {'employer': 'awaiting', 'kbc': 'not_started'})
        shown = presentation.dimensions(required=True, missing=[],
            contract=self.contract('awaiting_provider_signature', issued=True),
            assessment_allowed=True, assessment_reason='employer_requirements_complete',
            employer_signed=True)
        self.assertEqual(shown['signatureProgress'], {'employer': 'signed', 'kbc': 'awaiting'})
        self.assertEqual(shown['assessmentStatus'], 'available_employer_requirements')
        exception = self.display(assessment_allowed=True, assessment_reason='admin_assessment_exception')
        self.assertEqual(exception['assessmentStatus'], 'available_admin_exception')
        self.assertEqual(exception['lifecycleStatus'], 'ready_to_send')
        self.assertEqual(self.display(assessment_completed=True)['assessmentStatus'], 'completed')
        self.assertEqual(self.display()['assessmentStatus'], 'locked_contract_outstanding')
        optional = presentation.dimensions(required=True, missing=[],
            contract=self.contract('completed', issued=True, provider=False))
        self.assertEqual(optional['signatureProgress']['kbc'], 'not_required')
        fully_signed = presentation.dimensions(required=True, missing=[],
            contract=self.contract('completed', issued=True), employer_signed=True, provider_signed=True)
        self.assertEqual(fully_signed['signatureProgress'], {'employer': 'signed', 'kbc': 'signed'})

    def test_readiness_sources_and_employer_owned_declarations(self):
        answers = {'organisation': {'name': 'Example Ltd'}, 'representative': {},
                   'learner': {'name': 'Example Learner'}, 'programme': {'programme_ref': 'PCP_L6'}}
        items = presentation.readiness(answers, ['representative_missing'],
            organisation_assigned=True, legal_available=False)
        self.assertEqual(len(items), 7)
        self.assertEqual(items[1]['source'], 'Organisation primary contact')
        self.assertEqual(items[-1]['owner'], 'employer')
        self.assertFalse(items[-1]['complete'])
        self.assertFalse(items[4]['complete'])

    def test_all_three_bksb_operations_use_the_same_backend_gate(self):
        with patch.object(prerequisite, 'enabled', return_value=True), \
             patch.object(prerequisite, 'check', return_value=(False, 'contract_incomplete', None)), \
             patch.object(prerequisite, 'assessment_started', return_value=False), \
             patch.object(prerequisite, 'active_attempt', return_value=False):
            for operation in ('status', 'launch', 'account'):
                with self.subTest(operation=operation):
                    denial = prerequisite.bksb_denial('apprenticeship', 41,
                                                       operation=operation, subject='english')
                    self.assertEqual(denial.status_code, 409)
        with patch.object(prerequisite, 'enabled', return_value=True), \
             patch.object(prerequisite, 'check', return_value=(True, 'admin_assessment_exception', None)):
            for operation in ('status', 'launch', 'account'):
                self.assertIsNone(prerequisite.bksb_denial('apprenticeship', 41,
                                                           operation=operation, subject='english'))
