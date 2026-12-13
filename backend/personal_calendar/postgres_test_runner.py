from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test.runner import DiscoverRunner
from django.db import connections
from uuid import uuid4
import psycopg
from psycopg import sql


def prepare():
    config=connection.settings_dict
    if config['HOST'] != '127.0.0.1' or str(config['PORT']) != '55439' or not (config['NAME'] == 'occurrence_isolated' or config['NAME'].startswith('occurrence_suite_')):
        raise RuntimeError('Occurrence tests require the dedicated isolated loopback database.')
    with connection.cursor() as cursor:
        cursor.execute('CREATE SCHEMA IF NOT EXISTS enrolment')
        cursor.execute('CREATE SCHEMA IF NOT EXISTS curriculum')
        cursor.execute('CREATE SCHEMA IF NOT EXISTS login')
        cursor.execute('CREATE SCHEMA IF NOT EXISTS "Learner"')
    from learner_api.models import EnrolmentUser, StaffUser, TrainingPlanDocument, LearnerProfile
    from login.models import LoginAccount
    for model in (EnrolmentUser,StaffUser,LoginAccount,TrainingPlanDocument,LearnerProfile):
        with connection.cursor() as cursor:
            cursor.execute('SELECT to_regclass(%s)',[connection.ops.quote_name(model._meta.db_table)])
            exists=cursor.fetchone()[0]
        if not exists:
            with connection.schema_editor() as editor:
                editor.create_model(model)
    executor=MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes('personal_calendar') +
                     executor.loader.graph.leaf_nodes('programme_delivery_sessions') +
                     executor.loader.graph.leaf_nodes('programme_suitability'))


class OccurrenceRunner(DiscoverRunner):
    def setup_databases(self, **kwargs):
        # Test suites get a fresh database; restart-proof evidence stays in the
        # separate occurrence_isolated database and cannot pollute assertions.
        self.database_name='occurrence_suite_'+uuid4().hex
        config=connections['default'].settings_dict
        self.admin_credentials={'user':config['USER'],'password':config.get('PASSWORD','')}
        with psycopg.connect(host='127.0.0.1',port=55439,dbname='postgres',**self.admin_credentials,autocommit=True) as admin:
            admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(self.database_name)))
        for alias in ('default','enrolment'):
            connections[alias].close()
            connections[alias].settings_dict['NAME']=self.database_name
        prepare()
        return []

    def teardown_databases(self, old_config, **kwargs):
        connections.close_all()
        if not self.database_name.startswith('occurrence_suite_'):
            raise RuntimeError('Refusing to remove a non-test database.')
        with psycopg.connect(host='127.0.0.1',port=55439,dbname='postgres',**self.admin_credentials,autocommit=True) as admin:
            admin.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(self.database_name)))
