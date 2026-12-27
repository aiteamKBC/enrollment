"""Run invitation integration tests on isolated in-memory SQLite only."""
from django.db import connection, connections
from programme_suitability.test_runner import SuitabilityRunner


class InvitationRunner(SuitabilityRunner):
    def setup_databases(self, **kwargs):
        connection.close()
        connection.settings_dict['NAME'] = ':memory:'
        connections['enrolment'].close()
        connections['enrolment'].settings_dict['NAME'] = ':memory:'
        result = super().setup_databases(**kwargs)
        from programme_suitability.models import SigningInvitation, SigningInvitationAttempt
        with connection.schema_editor() as editor:
            editor.create_model(SigningInvitation)
            editor.create_model(SigningInvitationAttempt)
        return result
