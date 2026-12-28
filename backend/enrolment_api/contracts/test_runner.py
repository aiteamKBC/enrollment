"""Contract-only, network-blocked SQLite fixture for unmanaged template tables.

Use --testrunner=enrolment_api.contracts.test_runner.ContractRunner with
enrollment_service.settings_test. PostgreSQL constraints are rehearsed separately.
"""
from django.db import connections
from programme_suitability.test_runner import SuitabilityRunner


class ContractRunner(SuitabilityRunner):
    def setup_databases(self, **kwargs):
        state = super().setup_databases(**kwargs)
        from learner_api.models import EnrolmentUser, Organisation, OrganisationContact
        from enrolment_api.document_templates.models import TemplateVersion, TemplateDraft, TemplateDraftRevision
        from enrolment_api.contracts.models import Contract, ContractScope, ContractInvitation, ContractEvent, ContractSignature
        connection = connections['enrolment']
        if connection.vendor != 'sqlite' or connection.settings_dict['NAME'] != ':memory:':
            raise RuntimeError('Contract tests require isolated in-memory SQLite.')
        # SQLite cannot express schema-qualified FK targets. Only this isolated
        # test process uses unqualified model mappings; application mappings stay unchanged.
        models = (TemplateVersion, TemplateDraft, TemplateDraftRevision,
                  EnrolmentUser, Organisation, OrganisationContact, Contract, ContractScope,
                  ContractInvitation, ContractEvent, ContractSignature)
        for model in models:
            model._meta.db_table = model._meta.db_table.split('"."')[-1]
        with connection.schema_editor() as editor:
            for model in models:
                editor.create_model(model)
        return state
