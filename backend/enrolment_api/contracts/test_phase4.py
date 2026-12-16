"""Phase 4 rules against fictional, in-memory records only."""
from contextlib import nullcontext
from copy import deepcopy
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from django.test import SimpleTestCase
from enrolment_api.document_templates.registry import PROGRAMMES, digest

from .catalogue import BY_PATH, catalogue
from .domain import ContractConflict, issuance_missing, validated_answers
from .prefill import build_prefill, _catalogue_programme, _catalogue_identity_matches, _cohort_duration_months
from .template import approved_terms, build_issue_snapshot, issued_binding_matches
from . import services


class Phase4Tests(SimpleTestCase):
    def records(self):
        learner = SimpleNamespace(pk=10, organisation_id=20, username='Current Learner',
            email='learner@example.test', phone_number='100', target_programme='ME_L4',
            programme='Old Programme', cohort='Feb 2027')
        organisation = SimpleNamespace(pk=20, name='Example Ltd', address_1='1 Example Street',
            address_2='', city_town='London', county='', post_code='E1 1AA',
            approx_no_of_employees=12, levy_status='Non Levy',
            contact=SimpleNamespace(pk=31, contact_name='Rita Rep', contact_email='rita@example.test',
                contact_phone='200', contact_role='Director'))
        eligibility = {'id': 'application-1', 'employer_name': 'Example Ltd',
            'first_name': 'Original', 'surname': 'Learner', 'work_email': 'old@example.test',
            'phone_number': '101', 'representative_name': 'Older Rep',
            'representative_email': 'older@example.test', 'programme': 'MM_L6',
            'employer_address_line1': 'Old Street', 'employer_postcode': 'E1 1AB'}
        published = {'programmeStructure': {'schemaVersion': 2, 'programmes': [
            {'id': 'ME_L4', 'title': 'Marketing Executive Level 4', 'cohorts': [
                {'id': 'cohort-1', 'name': 'Feb 2027', 'startDate': '2027-02-01', 'endDate': '2028-06-01',
                 'durationMonths': 16, 'deliveryNotes': 'Guided day release',
                 'modules': [{'id': 'module-1', 'title': 'Campaign Planning', 'sessions': 12}],
                 'mappings': []}], 'modules': [], 'ksbs': [], 'mappings': []}]}}
        return learner, organisation, eligibility, published

    def test_manual_and_eligibility_learners_use_the_same_current_master_records(self):
        learner, organisation, eligibility, published = self.records()
        manual = build_prefill(learner=learner, organisation=organisation,
            contact=organisation.contact, published=published, published_version=7)
        from_eligibility = build_prefill(learner=learner, organisation=organisation,
            contact=organisation.contact, eligibility=eligibility,
            published=published, published_version=7)
        for result in (manual, from_eligibility):
            self.assertEqual(result['answers']['organisation']['name'], 'Example Ltd')
            self.assertEqual(result['answers']['representative']['email'], 'rita@example.test')
            self.assertNotIn('same_as_representative', result['answers'].get('line_manager', {}))
        self.assertEqual(manual['answers']['programme']['programme_ref'], 'ME_L4')
        self.assertEqual(from_eligibility['answers']['programme']['programme_ref'], 'ME_L4')
        self.assertIsNone(manual['source']['representative']['application_id'])
        self.assertEqual(from_eligibility['source']['representative']['application_id'], 'application-1')

    def test_complete_prefill_priorities_provenance_and_no_unrelated_pii(self):
        learner, organisation, eligibility, published = self.records()
        manager = SimpleNamespace(pk=30, first_name='Mina', surname='Manager',
            full_name='Mina Manager', email='mina@example.test', mobile='300')
        assessment = SimpleNamespace(pk=40, selected_programme='ME_L4', selection_confirmed_at='2026-10-01')
        result = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact, eligibility=eligibility,
            manager=manager, manager_source='active_manager_assignment', assessment=assessment,
            published=published, published_version=7)
        answers, source = result['answers'], result['source']
        self.assertEqual(validated_answers(answers), answers)
        self.assertEqual(answers['learner']['email'], 'learner@example.test')
        self.assertEqual(answers['representative']['email'], 'rita@example.test')
        self.assertEqual(answers['programme']['programme_ref'], 'ME_L4')
        self.assertEqual(answers['programme']['schedule']['id'], 'cohort-1')
        self.assertEqual(answers['programme']['schedule']['durationMonths'], 16)
        self.assertEqual(answers['programme']['schedule']['deliveryNotes'], 'Guided day release')
        self.assertEqual(answers['programme']['schedule']['modules'],
                         [{'title': 'Campaign Planning', 'sessions': 12}])
        self.assertEqual(answers['line_manager']['first_name'], 'Mina')
        self.assertEqual(source['fields']['programme.programme_ref']['source_entity'], 'programme_assessment')
        self.assertEqual(source['fields']['learner.email']['source_record_id'], '10')
        self.assertTrue(source['fields']['learner.email']['prefilled_at'])
        self.assertEqual(source['fields']['representative.phone']['confirmation_status'], 'not_applicable')
        self.assertFalse(source['fields']['representative.phone']['correction_required'])
        self.assertFalse(any(row['field'] == 'learner.email' for row in source['conflicts']))
        self.assertNotIn('_learner', str(result))
        self.assertNotIn('date_of_birth', str(result))
        self.assertNotIn('company_registration_number', answers['organisation'])

    def test_programme_structure_dates_duration_price_and_funding_prefill(self):
        learner, organisation, eligibility, published = self.records()
        price = SimpleNamespace(pk=91, code='ME_L4', total_cost='6250.00', duration_months=18)
        assessment = SimpleNamespace(pk=40, selected_programme='ME_L4',
            selection_confirmed_at='2026-10-01', review={})
        result = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact,
            eligibility=eligibility, assessment=assessment, published=published, published_version=7,
            catalogue_lookup=lambda code, definition: price if code == definition['id'] == 'ME_L4' else None)
        values = result['answers']
        self.assertEqual(values['programme']['title'], 'Marketing Executive Level 4')
        self.assertEqual(values['programme']['planned_start_date'], '2027-02-01')
        self.assertEqual(values['programme']['planned_end_date'], '2028-06-01')
        self.assertEqual(values['programme']['duration_months'], 16)
        self.assertEqual(values['programme']['total_cost'], '6250.00')
        # Organisation levy status is evidence, not an employer funding choice.
        self.assertNotIn('option', values.get('funding', {}))
        self.assertEqual(result['source']['fields']['programme.total_cost']['source_entity'], 'programme_catalogue')
        self.assertFalse(any(row['field'] == 'programme.total_cost' for row in result['source']['conflicts']))

        without_price = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact,
            eligibility=eligibility, assessment=assessment, published=published)
        self.assertNotIn('total_cost', without_price['answers']['programme'])
        self.assertTrue(any(row['field'] == 'programme.total_cost' and row['action'] == 'staff_review_missing_programme_detail'
                            for row in without_price['source']['conflicts']))

    def test_contract_modules_follow_verified_your_modules_selection_order(self):
        learner, organisation, _, published = self.records()
        price = SimpleNamespace(pk=91, code='ME_L4', level=4, total_cost='6250.00', duration_months=18)
        cohort = SimpleNamespace(pk=92, start_date=date(2027, 2, 1),
            apprenticeship_end_date=date(2028, 6, 1), apprenticeship_duration_months=16)
        module_data = {'status': 'ready', 'programmeId': '91', 'homeCohort': {'id': '92'},
            'requiresModuleSelection': True,
            'modules': [{'id': 'm1', 'name': 'First catalogue row', 'weeks': 6},
                        {'id': 'm2', 'name': 'Second catalogue row', 'weeks': 8}],
            'proposalContext': {'contextKey': 'verified', 'selectionKnown': True,
                                'fixedModuleIds': ['m2'], 'excludedModuleIds': []},
            'submittedProposal': {'contextKey': 'verified', 'complete': True,
                                  'selections': [{'moduleId': 'm1', 'deliveryId': 'd1'}]}}
        result = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact,
            published=published, catalogue_lookup=lambda *_: price,
            catalogue_cohort_lookup=lambda *_: cohort, module_data=module_data,
            module_descriptions={'m1': 'First description', 'm2': 'Second description'})
        self.assertEqual([row['id'] for row in result['answers']['programme']['schedule']['modules']], ['m2', 'm1'])
        self.assertEqual(result['source']['fields']['programme.schedule']['source_entity'], 'your_modules')
        module_data['submittedProposal']['contextKey'] = 'stale'
        stale = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact,
            published=published, catalogue_lookup=lambda *_: price,
            catalogue_cohort_lookup=lambda *_: cohort, module_data=module_data)
        self.assertNotIn('modules', stale['answers']['programme']['schedule'])

    def test_funding_options_are_distinct_and_required_for_new_contracts(self):
        from .form_layout import default_layout, legacy_layout
        layout = default_layout()
        programme = next(row for row in layout if row['key'] == 'programme')
        self.assertEqual([row['path'] for row in programme['fields'] if row['visible']],
            ['programme.title', 'programme.planned_start_date', 'programme.planned_end_date',
             'programme.duration_months', 'programme.total_cost', 'funding.option'])
        funding = next(row for row in programme['fields'] if row['path'] == 'funding.option')
        self.assertEqual([option['value'] for option in funding['options']],
                         ['levy', 'non_levy', 'levy_transfer'])
        self.assertTrue(all(option['description'] for option in funding['options']))
        self.assertIn('funding.option_missing', issuance_missing({}, False, form_layout=layout))
        self.assertNotIn('funding.option_missing', issuance_missing({}, False, form_layout=legacy_layout()))

    def test_assigned_cohort_id_resolves_dates_and_missing_end_from_catalogue(self):
        learner, organisation, eligibility, published = self.records()
        structure = published['programmeStructure']['programmes'][0]
        structure['cohorts'][0].pop('endDate')
        structure['cohorts'].append({'id': 'cohort-2', 'name': 'Feb 2027',
                                     'startDate': '2027-02-15', 'endDate': '2028-08-31'})
        assessment = SimpleNamespace(pk=40, selected_programme='ME_L4',
            selection_confirmed_at='2026-10-01', review={'programmeAssignment': {
                'status': 'APPLIED', 'programmeId': 'ME_L4', 'cohortId': 'cohort-1',
                'cohortName': 'Feb 2027'}})
        price = SimpleNamespace(pk=91, code='ME_L4', total_cost='6250.00', duration_months=18)
        cohort = SimpleNamespace(pk=92, start_date=date(2027, 2, 1),
            apprenticeship_end_date=date(2028, 6, 1), apprenticeship_duration_months=16)
        result = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact,
            eligibility=eligibility, assessment=assessment, published=published,
            catalogue_lookup=lambda *_: price, catalogue_cohort_lookup=lambda *_: cohort)
        self.assertEqual(result['answers']['programme']['planned_start_date'], '2027-02-01')
        self.assertEqual(result['answers']['programme']['planned_end_date'], '2028-06-01')
        self.assertEqual(result['answers']['programme']['duration_months'], 16)
        self.assertEqual(result['source']['fields']['programme.planned_end_date']['source_entity'],
                         'programme_catalogue')
        assessment.review = {}
        unresolved = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact,
            eligibility=eligibility, assessment=assessment, published=published,
            catalogue_lookup=lambda *_: price)
        self.assertNotIn('planned_start_date', unresolved['answers']['programme'])
        self.assertTrue(any(row['action'] == 'staff_review_assigned_cohort'
                            for row in unresolved['source']['conflicts']))

    def test_inconsistent_published_and_catalogue_cohort_blocks_issuance(self):
        learner, organisation, eligibility, published = self.records()
        price = SimpleNamespace(pk=91, total_cost='6250.00', duration_months=18)
        cohort = SimpleNamespace(pk=92, start_date=date(2027, 2, 1),
            apprenticeship_end_date=date(2028, 7, 1), apprenticeship_duration_months=17)
        assessment = SimpleNamespace(pk=40, selected_programme='ME_L4', selection_confirmed_at='2026-10-01')
        result = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact,
            eligibility=eligibility, assessment=assessment, published=published,
            catalogue_lookup=lambda *_: price, catalogue_cohort_lookup=lambda *_: cohort)
        contract = SimpleNamespace(draft_source=result['source'])
        self.assertTrue(services._programme_source_mismatch(contract))
        self.assertTrue(any(row['action'] == 'staff_review_programme_source_mismatch'
                            for row in result['source']['conflicts']))

    def test_incomplete_prefill_keeps_missing_fields_empty(self):
        learner, organisation, _, _ = self.records()
        organisation.contact.contact_name = organisation.contact.contact_email = organisation.address_1 = None
        result = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact)
        self.assertNotIn('name', result['answers'].get('representative', {}))
        self.assertNotIn('address_1', result['answers']['organisation'])
        self.assertNotIn('representative.name', result['source']['fields'])
        with self.assertRaises(ContractConflict):
            build_prefill(learner=learner, organisation=SimpleNamespace(pk=21))

    def test_unrelated_eligibility_company_is_not_used_for_representative_or_address(self):
        learner, organisation, eligibility, _ = self.records()
        eligibility['employer_name'] = 'Another Employer'
        organisation.contact.contact_email = None
        organisation.address_1 = None
        result = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact, eligibility=eligibility)
        self.assertNotIn('email', result['answers']['representative'])
        self.assertNotIn('address_1', result['answers']['organisation'])
        self.assertEqual(result['source']['conflicts'][0]['action'], 'review_company_identity')

    def test_partial_organisation_contact_never_combines_two_people(self):
        learner, organisation, eligibility, _ = self.records()
        organisation.contact.contact_email = None
        result = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact, eligibility=eligibility)
        self.assertEqual(result['answers']['representative']['name'], 'Rita Rep')
        self.assertNotIn('email', result['answers']['representative'])
        self.assertTrue(any(row['field'] == 'representative.identity' for row in result['source']['conflicts']))
        self.assertTrue(services._source_identity_review_required(SimpleNamespace(draft_source=result['source'])))
        eligibility['representative_name'] = 'Rita Rep'
        matching = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact, eligibility=eligibility)
        self.assertNotIn('email', matching['answers']['representative'])

    def test_current_programme_precedes_eligibility_and_unconfirmed_assessment(self):
        learner, organisation, eligibility, published = self.records()
        eligibility['programme'] = 'Marketing Manager Level 6'
        assessment = SimpleNamespace(pk=40, selected_programme='PCP_L6', selection_confirmed_at=None)
        result = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact,
            eligibility=eligibility, assessment=assessment, published=published)
        self.assertEqual(result['answers']['programme']['programme_ref'], 'ME_L4')
        self.assertIn('schedule', result['answers']['programme'])
        eligibility['programme'] = 'Unknown programme'
        learner.target_programme = learner.programme = ''
        missing = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact, eligibility=eligibility)
        self.assertNotIn('programme', missing['answers'])

    def test_existing_and_new_manager_and_self_nomination_rules(self):
        learner, organisation, _, _ = self.records()
        manager = SimpleNamespace(pk=30, first_name='Mina', surname='Manager',
            full_name='Mina Manager', email='mina@example.test', mobile='300')
        result = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact, manager=manager)
        self.assertEqual(result['source']['existing_manager']['id'], '30')
        new = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact)
        self.assertIsNone(new['source']['existing_manager'])
        complete = {'representative': {'name': 'Rita Rep', 'email': 'rita@example.test', 'phone': '200', 'authority_declared': True},
            'organisation': {'name': 'Example Ltd', 'address_1': '1 Example Street', 'city': 'London',
                'postcode': 'E1 1AA', 'size': 12, 'levy_status': 'Non Levy', 'agreement_type': 'fixed',
                'agreement_expires_at': '2028-12-31'},
            'learner': {'name': 'Current Learner', 'email': 'learner@example.test', 'phone': '100'},
            'programme': {'programme_ref': 'ME_L4', 'delivery_model': 'Online'},
            'functional_skills': {'opt_in': False},
            'line_manager': {'same_as_representative': True, 'confirmed': True},
            'declarations': {'employer': True, 'terms_accepted': True, 'terms_version': 'approved-v1'}}
        self.assertEqual(issuance_missing(complete, False, verified_email=True), [])
        complete['representative']['email'] = 'learner@example.test'
        self.assertIn('learner_cannot_be_line_manager', issuance_missing(complete, False, verified_email=True))

    def test_catalogue_classifies_sensitive_and_conditional_fields(self):
        self.assertEqual(BY_PATH['organisation.name'].mode, 'correction')
        self.assertEqual(BY_PATH['programme.schedule'].mode, 'system')
        self.assertEqual(BY_PATH['line_manager.first_name'].when, 'not_same_as_representative')
        self.assertEqual(len(catalogue()), len(BY_PATH))

    def test_template_isolation_and_incomplete_legal_content(self):
        from .template_management import terms_text
        parts = [{'number': number, 'heading': f'Part {number}', 'body': 'Approved fixture only'}
                 for number in range(1, 6)]
        content = {'schemaVersion': 1, 'documentKey': 'contract-of-services', 'title': 'Contract of Services',
            'legalStatus': 'approved', 'termsVersion': 'v1', 'termsText': terms_text(parts),
            'termsParts': parts, 'completeParts': [1, 2, 3, 4, 5],
            'contractDeclarations': [{'key': key, 'text': f'Fixture {key}', 'required': True}
                                     for key in ('authority', 'employer', 'terms')],
            'signatureRequirements': {'employerRepresentative': True, 'provider': True},
            'legalApprovedBy': 'Legal reviewer',
            'legalApprovedAt': '2026-11-29'}
        version = SimpleNamespace(pk='template-1', document_key='contract-of-services',
            content=content, content_hash=digest(content), approval_note='Fixture approved')
        approved = approved_terms(version)
        answers = {'programme': {'programme_ref': 'ME_L4'}}
        answers['declarations'] = {'terms_version': 'v1'}
        contract = SimpleNamespace(pk='contract-1', organisation_id=20, status='ready_to_issue',
            revision=3, provider_signature_required=True,
            template_version_id='template-1', draft_answers=answers, draft_source={})
        snapshot = build_issue_snapshot(contract, version)
        issue = SimpleNamespace(version_id='template-1', template_snapshot=snapshot)
        self.assertTrue(issued_binding_matches(contract, issue, approved))
        version.content['termsText'] = 'Changed later'
        self.assertEqual(snapshot['templateContent']['termsText'], terms_text(parts))
        version.content['termsText'] = terms_text(parts)
        snapshot['templateContent']['termsText'] = 'Altered issue'
        self.assertFalse(issued_binding_matches(contract, issue, approved))
        issue.template_snapshot = build_issue_snapshot(contract, version)
        contract.draft_answers['programme']['programme_ref'] = 'MM_L6'
        self.assertFalse(issued_binding_matches(contract, issue, approved))
        incomplete = SimpleNamespace(**{**vars(version), 'content': {**content, 'completeParts': [1, 2, 3]}})
        with self.assertRaises(ContractConflict):
            approved_terms(incomplete)
        unstructured_content = {**content, 'termsParts': []}
        unstructured = SimpleNamespace(**{**vars(version), 'content': unstructured_content,
            'content_hash': digest(unstructured_content)})
        with self.assertRaises(ContractConflict):
            approved_terms(unstructured)

    def test_draft_persistence_locks_all_sourced_master_values_but_accepts_missing_fields(self):
        learner, organisation, _, _ = self.records()
        prepared = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact)
        contract = SimpleNamespace(status='draft', revision=1, draft_answers=prepared['answers'],
            draft_source=prepared['source'], save=Mock())
        manager = Mock()
        manager.using.return_value.select_for_update.return_value.get.return_value = contract
        with patch.object(services.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(services.Contract, 'objects', manager):
            with self.assertRaises(ContractConflict):
                services.save_draft('id', {'organisation': {'name': 'Changed Ltd'}}, expected_revision=1)
            with self.assertRaises(ContractConflict):
                services.save_draft('id', {'organisation': {'address_1': 'Changed Street'}}, expected_revision=1)
            with self.assertRaises(ContractConflict):
                services.save_draft('id', {'representative': {'phone': '201'}}, expected_revision=1)
            with self.assertRaises(ContractConflict):
                services.save_draft('id', {'learner': {'phone': '101'}}, expected_revision=1)
            with self.assertRaises(ContractConflict):
                services.save_draft('id', {'programme': {'schedule': {'id': 'fake'}}}, expected_revision=1)
            result = services.save_draft('id', {'organisation': {'address_2': 'Suite 2'}}, expected_revision=1)
        self.assertEqual(result.revision, 2)
        self.assertEqual(result.draft_answers['organisation']['address_2'], 'Suite 2')
        self.assertNotIn('organisation.address_2', result.draft_source['fields'])
        self.assertEqual(organisation.contact.contact_phone, '200')

    def test_missing_organisation_size_and_levy_are_draft_only_until_staff_correction(self):
        learner, organisation, _, _ = self.records()
        organisation.approx_no_of_employees = None
        organisation.levy_status = None
        prepared = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact)
        contract = SimpleNamespace(status='invited', revision=1, current_issue_id=None,
            draft_answers=prepared['answers'], draft_source=prepared['source'], save=Mock())
        objects = Mock()
        objects.using.return_value.select_for_update.return_value.get.return_value = contract
        with patch.object(services.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(services.Contract, 'objects', objects):
            saved = services.save_draft('fictional', {'organisation': {'size': 12, 'levy_status': 'Non Levy'}},
                                        expected_revision=1)
            self.assertEqual(saved.draft_answers['organisation']['size'], 12)
            self.assertEqual(saved.draft_answers['organisation']['levy_status'], 'Non Levy')
            self.assertNotIn('option', saved.draft_answers.get('funding', {}))
            self.assertIsNone(organisation.approx_no_of_employees)
            self.assertIsNone(organisation.levy_status)
            # A later verified master value is still protected by the correction workflow.
            contract.draft_source['fields']['organisation.size'] = {'value': 20, 'source_entity': 'organisation'}
            with self.assertRaises(ContractConflict):
                services.save_draft('fictional', {'organisation': {'size': 22}}, expected_revision=2)

    def test_section_confirmation_is_single_revisioned_action(self):
        learner, organisation, _, _ = self.records()
        prepared = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact)
        contract = SimpleNamespace(status='draft', revision=1, draft_answers=prepared['answers'],
            draft_source=prepared['source'], save=Mock())
        manager = Mock()
        manager.using.return_value.select_for_update.return_value.get.return_value = contract
        with patch.object(services.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(services.Contract, 'objects', manager):
            services.confirm_section('id', 'employer', expected_revision=1)
            self.assertIn('employer', contract.draft_source['section_confirmations'])
            self.assertEqual(contract.revision, 2)
            services.save_draft('id', {'organisation': {'agreement_type': 'fixed'}}, expected_revision=2)
            self.assertNotIn('employer', contract.draft_source['section_confirmations'])
            services.confirm_section('id', 'employer', expected_revision=3)
            services.save_draft('id', {'representative': {'authority_declared': True}}, expected_revision=4)
            self.assertIn('employer', contract.draft_source['section_confirmations'])

    def test_issuance_requires_relevant_sections_without_field_level_confirmations(self):
        learner, organisation, _, _ = self.records()
        prepared = build_prefill(learner=learner, organisation=organisation, contact=organisation.contact)
        contract = SimpleNamespace(draft_source=prepared['source'])
        self.assertEqual(services._missing_section_confirmations(contract),
            ['employer_section_confirmation', 'learner_section_confirmation', 'programme_section_confirmation'])
        contract.draft_source['section_confirmations'] = {'employer': {'confirmed_at': 'fixture'},
            'learner': {'confirmed_at': 'fixture'}, 'programme': {'confirmed_at': 'fixture'}}
        self.assertEqual(services._missing_section_confirmations(contract), [])

    def test_correction_resolver_rechecks_original_source_reference(self):
        original = {'value': '1 Example Street', 'source_entity': 'organisation',
            'source_field': 'address_1', 'source_record_id': '20'}
        contract = SimpleNamespace(draft_source={'fields': {'organisation.address_1': original}})
        correction = SimpleNamespace(target_kind='organisation', field_key='address_1',
            contract_id='contract', scope_id='scope')
        contracts, scopes = Mock(), Mock()
        contracts.using.return_value.get.return_value = contract
        scopes.using.return_value.get.return_value = SimpleNamespace(learner_id=10)
        with patch.object(services.Contract, 'objects', contracts), \
             patch.object(services.ContractScope, 'objects', scopes), \
             patch('enrolment_api.contracts.prefill.prepare_prefill', return_value={'source': {'fields': {
                 'organisation.address_1': dict(original)}}}):
            self.assertEqual(services._current_master_value(correction), '1 Example Street')

    def test_manager_change_review_invalidates_on_revision(self):
        contract = SimpleNamespace(pk='contract', revision=3,
            draft_source={'existing_manager': {'id': '30'},
                'fields': {'line_manager.email': {'value': 'old@example.test'}}},
            draft_answers={'line_manager': {'email': 'new@example.test'}, 'representative': {'email': 'rep@example.test'}})
        self.assertTrue(services._manager_change_required(contract))
        contract.draft_source['fields']['line_manager.email'] = {
            'initial_value': 'old@example.test', 'value': 'new@example.test'}
        self.assertTrue(services._manager_change_required(contract))
        events = Mock()
        events.using.return_value.filter.return_value.exists.return_value = True
        with patch.object(services.ContractEvent, 'objects', events):
            self.assertTrue(services._manager_change_reviewed(contract))
            events.using.return_value.filter.assert_called_with(contract=contract,
                event_type='manager_change_approved', details__revision=3,
                details__proposed_email='new@example.test')

    def test_draft_creation_does_not_provision_representative_account(self):
        prepared = {'answers': {'programme': {'programme_ref': 'ME_L4'}},
            'source': {'organisation': {'id': '20'}, 'fields': {'programme.programme_ref': {'source_entity': 'eligibility_application'}}}}
        with patch('enrolment_api.contracts.prefill.prepare_prefill', return_value=prepared), \
             patch.object(services, 'create_draft', return_value=('contract', 'scope')) as create, \
             patch.object(services, '_account') as account:
            self.assertEqual(services.create_prefilled_draft(learner_id=10,
                template_version_id='template', provider_signature_required=True), ('contract', 'scope'))
        account.assert_not_called()
        self.assertEqual(create.call_args.kwargs['organisation_id'], 20)

    def test_approved_company_registration_correction_stays_on_contract(self):
        correction = SimpleNamespace(pk='correction', status='approved', target_kind='organisation',
            target_id='20', field_key='company_registration_number', contract_id='contract', scope_id=None,
            original_value=None, proposed_value='12345678', applied_at=None, save=Mock())
        contract = SimpleNamespace(status='correction_pending', draft_answers={'organisation': {'name': 'Example Ltd'}},
            draft_source={'fields': {}}, revision=1, save=Mock())
        corrections, contracts, accounts = Mock(), Mock(), Mock()
        corrections.using.return_value.select_for_update.return_value.get.return_value = correction
        contracts.using.return_value.select_for_update.return_value.get.return_value = contract
        accounts.using.return_value.filter.return_value.exists.return_value = True
        with patch.object(services.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(services.ContractCorrection, 'objects', corrections), \
             patch.object(services.Contract, 'objects', contracts), \
             patch.object(services.LoginAccount, 'objects', accounts), \
             patch.object(services.ContractEvent, 'objects'), \
             patch.object(services, '_current_master_value', return_value=None) as master:
            result = services.confirm_correction_applied('correction', approver_account_id=1)
        self.assertEqual(result.status, 'applied')
        self.assertEqual(contract.draft_answers['organisation']['company_registration_number'], '12345678')
        self.assertEqual(contract.draft_source['fields']['organisation.company_registration_number']['initial_value'], None)
        self.assertEqual(contract.revision, 2)
        master.assert_called_once_with(correction)
        contract.save.assert_called_once()

    def test_applied_source_correction_retains_original_provenance_and_reopens_section(self):
        correction = SimpleNamespace(pk='correction', status='approved', target_kind='organisation',
            target_id='20', field_key='address_1', contract_id='contract', scope_id=None,
            original_value='Old Street', proposed_value='New Street', applied_at=None, save=Mock())
        contract = SimpleNamespace(status='draft', draft_answers={'organisation': {'address_1': 'Old Street'}},
            draft_source={'fields': {'organisation.address_1': {'value': 'Old Street',
                'source_entity': 'organisation', 'source_field': 'address_1', 'source_record_id': '20'}},
                'section_confirmations': {'employer': {'confirmed_at': 'fixture'}}}, revision=1, save=Mock())
        corrections, contracts, accounts = Mock(), Mock(), Mock()
        corrections.using.return_value.select_for_update.return_value.get.return_value = correction
        contracts.using.return_value.select_for_update.return_value.get.return_value = contract
        accounts.using.return_value.filter.return_value.exists.return_value = True
        with patch.object(services.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(services.ContractCorrection, 'objects', corrections), \
             patch.object(services.Contract, 'objects', contracts), \
             patch.object(services.LoginAccount, 'objects', accounts), \
             patch.object(services.ContractEvent, 'objects'), \
             patch.object(services, '_current_master_value', return_value='New Street'):
            services.confirm_correction_applied('correction', approver_account_id=1)
        source = contract.draft_source['fields']['organisation.address_1']
        self.assertEqual(source['original_source'], {'source_entity': 'organisation',
            'source_field': 'address_1', 'source_record_id': '20'})
        self.assertEqual(source['initial_value'], 'Old Street')
        self.assertEqual(source['value'], 'New Street')
        self.assertNotIn('employer', contract.draft_source['section_confirmations'])

    def test_scoped_programme_change_requires_replacement_draft(self):
        correction = SimpleNamespace(status='approved', target_kind='programme', field_key='programme_ref')
        corrections = Mock()
        corrections.using.return_value.select_for_update.return_value.get.return_value = correction
        with patch.object(services.transaction, 'atomic', return_value=nullcontext()), \
             patch.object(services.ContractCorrection, 'objects', corrections):
            with self.assertRaisesRegex(ContractConflict, 'replacement draft'):
                services.confirm_correction_applied('correction', approver_account_id=1)


class ProgrammeCatalogueLookupTests(SimpleTestCase):
    def test_every_supported_programme_resolves_from_stable_structure_identity(self):
        from programme_suitability.catalog_models import CatalogProgramme
        programme = SimpleNamespace(pk=91, name='', total_cost='6250.00')
        with patch('enrolment_api.contracts.prefill.connections') as connections, \
             patch('enrolment_api.contracts.prefill.router.db_for_read', return_value='enrolment'), \
             patch.object(CatalogProgramme, 'objects') as manager:
            connections.__getitem__.return_value.introspection.table_names.return_value = [CatalogProgramme._meta.db_table]
            records = MagicMock()
            records.filter.return_value = records
            records.__getitem__.return_value = [programme]
            manager.using.return_value.filter.return_value = records
            for code in ('ME_L4', 'MM_L6', 'APM_L4', 'PCP_L6'):
                programme.name = PROGRAMMES[code]
                self.assertIs(_catalogue_programme(code, {'id': code, 'title': programme.name}), programme)
                records.filter.assert_any_call(code__in=(code, 'PROG-' + code.replace('_', '-')))
            self.assertIsNone(_catalogue_programme('ME_L4', {'id': 'MM_L6'}))

    def test_wrong_catalogue_identity_and_non_month_epa_are_not_mixed_into_contract(self):
        catalogue = SimpleNamespace(name='Unrelated Programme')
        self.assertFalse(_catalogue_identity_matches({'title': 'Marketing Executive Level 4'}, catalogue))
        catalogue.name = 'Marketing Manager Level 6'
        self.assertTrue(_catalogue_identity_matches({'title': 'Marketing Manager — Level 6'}, catalogue))
        self.assertFalse(_catalogue_identity_matches({'title': 'Marketing Manager Level 4'}, catalogue))
        cohort = SimpleNamespace(apprenticeship_duration_months=19, epa_unit='weeks')
        self.assertIsNone(_cohort_duration_months(cohort))
        cohort.epa_unit = 'months'
        self.assertEqual(_cohort_duration_months(cohort), 19)
