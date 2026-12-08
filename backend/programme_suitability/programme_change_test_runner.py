"""Additional unmanaged protection fixtures, strictly in-memory and offline."""
from django.db import connection
from personal_calendar.test_runner import CalendarRunner


class ProgrammeChangeRunner(CalendarRunner):
    def setup_databases(self, **kwargs):
        result = super().setup_databases(**kwargs)
        from enrolment_api.document_templates.models import TemplateVersion, IssuedTemplate
        from enrolment_api.contracts.models import Contract, ContractScope
        from learner_api.models import ApprenticeshipAgreement, TrainingPlanDocument, WrittenAgreement, IlrDocument, LearnerKsbAssignment
        # SQLite cannot reference schema-qualified FK targets. Only the isolated
        # fixture mappings change; production model/schema definitions do not.
        for model in (TemplateVersion, IssuedTemplate, Contract, ContractScope):
            model._meta.db_table = 'change_test_' + model._meta.model_name
        with connection.schema_editor() as editor:
            for model in (TemplateVersion, IssuedTemplate, Contract, ContractScope,
                          ApprenticeshipAgreement, TrainingPlanDocument, WrittenAgreement, IlrDocument):
                editor.create_model(model)
        LearnerKsbAssignment._meta.db_table = 'change_test_ksb_assignment'
        with connection.cursor() as cursor:
            cursor.execute('CREATE TABLE change_test_ksb_assignment (id INTEGER PRIMARY KEY, learner_id INTEGER NOT NULL)')
        connection.connection.create_function('to_regclass', 1, lambda name: name)
        with connection.cursor() as cursor:
            cursor.execute("CREATE VIEW pg_attribute AS SELECT 'enrolment.\"Wizard_Form_Layouts\"' AS attrelid, name AS attname, 0 AS attisdropped FROM pragma_table_info('Wizard_Form_Layouts', 'enrolment')")
        return result
