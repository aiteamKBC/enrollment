from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from programme_suitability.test_runner import SuitabilityRunner


class CalendarRunner(SuitabilityRunner):
    def setup_databases(self, **kwargs):
        result = super().setup_databases(**kwargs)
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes('personal_calendar'))
        executor.migrate(executor.loader.graph.leaf_nodes('programme_delivery_sessions'))
        return result
