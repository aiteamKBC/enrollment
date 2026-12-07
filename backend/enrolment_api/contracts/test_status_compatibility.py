"""Contract status and schema checks with fictional, database-free records."""
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase, override_settings

from . import http_api, phase9_api, prerequisite, services


class ContractStatusCompatibilityTests(SimpleTestCase):
    def test_manual_learner_reports_all_missing_business_data_without_503(self):
        learner = SimpleNamespace(organisation_id=9)
        prepared = {'answers': {
            'organisation': {'name': 'Example Ltd'},
            'programme': {'programme_ref': 'PCP_L6', 'title': 'Project Controls',
                          'planned_start_date': '2027-02-01',
                          'planned_end_date': '2029-02-01', 'duration_months': 24},
        }}
        with patch.object(phase9_api.prerequisite, 'requirement_for', return_value=SimpleNamespace(required=True)), \
             patch.object(phase9_api.prerequisite, 'check', return_value=(False, 'contract_incomplete', None)), \
             patch.object(phase9_api.prerequisite, 'assessment_started', return_value=False), \
             patch.object(phase9_api.EnrolmentUser, 'all_learners') as learners, \
             patch.object(phase9_api.ContractScope, 'objects') as scopes, \
             patch.object(phase9_api, 'prepare_prefill', return_value=prepared), \
             patch.object(phase9_api, '_version', return_value=None), \
             patch.object(phase9_api, '_current_contract', return_value=(None, None)):
            learners.using.return_value.get.return_value = learner
            scopes.using.return_value.filter.return_value.exists.return_value = False
            scopes.using.return_value.filter.return_value.select_related.return_value.order_by.return_value.first.return_value = None
            status = phase9_api._status(1629)
        self.assertEqual(status['state'], 'legal_unavailable')
        self.assertEqual(status['missingInformation'],
                         ['organisation_incomplete', 'representative_missing',
                          'learner_incomplete', 'cohort_incomplete', 'legal_unavailable'])
        self.assertEqual(status['lifecycleStatus'], 'setup_incomplete')
        self.assertEqual([item['key'] for item in status['readiness']],
                         ['organisation', 'representative', 'learner', 'programme',
                          'legal', 'corrections', 'declarations'])
        self.assertFalse(status['canInvite'])
        self.assertFalse(status['complete'])

    def test_missing_organisation_is_actionable(self):
        with patch.object(phase9_api.prerequisite, 'requirement_for', return_value=SimpleNamespace(required=True)), \
             patch.object(phase9_api.prerequisite, 'check', return_value=(False, 'organisation_missing', None)), \
             patch.object(phase9_api.prerequisite, 'assessment_started', return_value=False), \
             patch.object(phase9_api.EnrolmentUser, 'all_learners') as learners:
            learners.using.return_value.get.return_value = SimpleNamespace(organisation_id=None)
            status = phase9_api._status(41)
        self.assertEqual(status['state'], 'organisation_missing')
        self.assertIn('Learner Profile', status['message'])
        self.assertFalse(status['complete'])

    def test_missing_representative_does_not_create_draft_with_approved_template(self):
        prepared = {'answers': {'organisation': {'name': 'Example Ltd'},
                                'programme': {'programme_ref': 'PCP_L6'}}}
        with patch.object(phase9_api.prerequisite, 'requirement_for', return_value=SimpleNamespace(required=True)), \
             patch.object(phase9_api.prerequisite, 'check', return_value=(False, 'contract_incomplete', None)), \
             patch.object(phase9_api.prerequisite, 'assessment_started', return_value=False), \
             patch.object(phase9_api.EnrolmentUser, 'all_learners') as learners, \
             patch.object(phase9_api.ContractScope, 'objects') as scopes, \
             patch.object(phase9_api, 'prepare_prefill', return_value=prepared), \
             patch.object(phase9_api, '_version', return_value=object()), \
             patch.object(phase9_api, '_current_contract') as create:
            learners.using.return_value.get.return_value = SimpleNamespace(organisation_id=9)
            scopes.using.return_value.filter.return_value.exists.return_value = False
            scopes.using.return_value.filter.return_value.select_related.return_value.order_by.return_value.first.return_value = None
            status = phase9_api._status(41)
            create.assert_not_called()
        self.assertIn('representative_missing', status['missingInformation'])
        self.assertFalse(status['canInvite'])

    def test_existing_unissued_correction_remains_visible_when_master_data_regresses(self):
        prepared = {'answers': {'organisation': {'name': 'Example Ltd'},
                                'programme': {'programme_ref': 'PCP_L6'}}}
        contract = SimpleNamespace(pk='draft', organisation_id=9, current_issue_id=None,
                                   draft_answers={}, status='correction_pending',
                                   updated_at=SimpleNamespace(isoformat=lambda: '2026-12-06'),
                                   provider_signature_required=True)
        scope = SimpleNamespace(contract=contract, programme_ref='PCP_L6')
        with patch.object(phase9_api.prerequisite, 'requirement_for', return_value=SimpleNamespace(required=True)), \
             patch.object(phase9_api.prerequisite, 'check', return_value=(False, 'contract_incomplete', None)), \
             patch.object(phase9_api.prerequisite, 'assessment_started', return_value=False), \
             patch.object(phase9_api.EnrolmentUser, 'all_learners') as learners, \
             patch.object(phase9_api.ContractScope, 'objects') as scopes, \
             patch.object(phase9_api.Organisation, 'objects') as organisations, \
             patch.object(phase9_api.ContractInvitation, 'objects') as invitations, \
             patch.object(phase9_api.ContractCorrection, 'objects') as corrections, \
             patch.object(phase9_api.ContractEvent, 'objects') as events, \
             patch.object(phase9_api, 'prepare_prefill', return_value=prepared), \
             patch.object(phase9_api, '_version', return_value=object()), \
             patch.object(phase9_api, '_current_contract') as create:
            learners.using.return_value.get.return_value = SimpleNamespace(organisation_id=9)
            scopes.using.return_value.filter.return_value.select_related.return_value.order_by.return_value.first.return_value = scope
            organisations.using.return_value.get.return_value = SimpleNamespace(name='Example Ltd')
            invitations.using.return_value.filter.return_value.order_by.return_value.first.return_value = None
            corrections.using.return_value.filter.return_value.exists.return_value = True
            events.using.return_value.filter.return_value.order_by.return_value.first.return_value = None
            status = phase9_api._status(41)
            create.assert_not_called()
        self.assertEqual(status['lifecycleStatus'], 'correction_requested')
        self.assertFalse(next(item for item in status['readiness'] if item['key'] == 'corrections')['complete'])
        self.assertFalse(status['canInvite'])

    def test_programme_and_cohort_are_distinct(self):
        base = {'organisation': {'name': 'Example Ltd', 'address_1': 'One Street',
                                 'city': 'London', 'postcode': 'E1 1AA', 'size': 5,
                                 'levy_status': 'no'},
                'representative': {'name': 'Example Rep', 'email': 'rep@example.test'}}
        self.assertIn('programme_missing', phase9_api._missing_information(base))
        base['programme'] = {'programme_ref': 'PCP_L6'}
        self.assertIn('cohort_incomplete', phase9_api._missing_information(base))

    def test_active_rollout_fails_closed_when_schema_is_unavailable(self):
        with patch.object(prerequisite, 'enabled', return_value=False), patch.dict(
                prerequisite.os.environ, {
                    'CONTRACT_STANDARD_RUNTIME_ENABLED': '1',
                    'CONTRACT_STANDARD_SCHEMA_APPROVED': '1',
                    'CONTRACT_STANDARD_ONBOARDING_ENABLED': '1',
                    'CONTRACT_STANDARD_SIGNING_ENABLED': '1'}):
            response = prerequisite.bksb_denial('apprenticeship', 41, operation='launch')
        self.assertEqual(response.status_code, 503)

    def test_unissued_draft_reloads_master_data_and_revokes_old_invitation(self):
        contract = SimpleNamespace(pk='fictional', status='invited', current_issue_id=None,
            draft_answers={'representative': {'name': 'Old Representative',
                                              'email': 'old@example.test'},
                           'line_manager': {'email': 'manager@example.test'}},
            draft_source={'fields': {
                'representative.name': {'value': 'Old Representative', 'source_entity': 'organisation_contact'},
                'representative.email': {'value': 'old@example.test', 'source_entity': 'organisation_contact'}},
                'section_confirmations': {'employer': {'revision': 1}}},
            revision=1, save=MagicMock())
        prepared = {'answers': {'representative': {'name': 'New Representative',
                                                   'email': 'new@example.test'}},
                    'source': {'fields': {
                        'representative.name': {'value': 'New Representative', 'source_entity': 'organisation_contact'},
                        'representative.email': {'value': 'new@example.test', 'source_entity': 'organisation_contact'}},
                        'representative': {'organisation_id': 9}}}
        with patch.object(services.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(services.Contract, 'objects') as contracts, \
             patch.object(services.ContractInvitation, 'objects') as invitations, \
             patch.object(services.ContractEvent, 'objects'):
            contracts.using.return_value.select_for_update.return_value.get.return_value = contract
            services.refresh_unissued_draft('fictional', prepared)
            invitations.using.return_value.filter.return_value.update.assert_called_once()
        self.assertEqual(contract.status, 'draft')
        self.assertEqual(contract.draft_answers['representative']['email'], 'new@example.test')
        self.assertEqual(contract.draft_answers['line_manager']['email'], 'manager@example.test')
        self.assertNotIn('employer', contract.draft_source['section_confirmations'])
        self.assertEqual(contract.revision, 2)

    def test_issued_draft_is_immutable_after_master_data_change(self):
        contract = SimpleNamespace(status='completed', current_issue_id='issued',
                                   draft_answers={'representative': {'email': 'signed@example.test'}})
        with patch.object(services.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(services.Contract, 'objects') as contracts, \
             patch.object(services.ContractInvitation, 'objects') as invitations:
            contracts.using.return_value.select_for_update.return_value.get.return_value = contract
            self.assertIs(services.refresh_unissued_draft('fictional', {'source': {'fields': {}}}), contract)
            invitations.using.assert_not_called()

    @override_settings(CONTRACT_PHASE7_ISOLATED=False)
    def test_standard_gate_detects_missing_model_column(self):
        models = (http_api.Contract, http_api.ContractScope, http_api.EmployerMembership,
                  http_api.ManagerAssignment, http_api.ContractInvitation,
                  http_api.ContractCorrection, http_api.ContractSignature,
                  http_api.ContractRequirement, http_api.ContractEvent,
                  http_api.Organisation, http_api.OrganisationContact,
                  http_api.TemplateDraft, http_api.TemplateDraftRevision, http_api.TemplateVersion)
        columns = [(model._meta.db_table.rsplit('"', 1)[-1], field.column)
                   for model in models for field in model._meta.concrete_fields]
        connection = MagicMock()
        connection.settings_dict = {'ENGINE': 'django.db.backends.postgresql'}
        connection.cursor.return_value.__enter__.return_value.fetchall.return_value = columns
        with patch.dict(http_api.os.environ, {'CONTRACT_STANDARD_RUNTIME_ENABLED': '1',
                                              'CONTRACT_STANDARD_SCHEMA_APPROVED': '1'}), \
             patch.object(http_api, 'connections', {'enrolment': connection}):
            self.assertTrue(http_api.standard_database())
            connection.cursor.return_value.__enter__.return_value.fetchall.return_value = [
                item for item in columns if item != ('Organisations', 'Name')]
            self.assertFalse(http_api.standard_database())
