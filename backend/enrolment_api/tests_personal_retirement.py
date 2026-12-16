"""The retirement command cannot write without an explicit, exact target."""
from io import StringIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.management.base import CommandError
from django.test import SimpleTestCase

from .management.commands import retire_personal_details as command


class RetirementCommandTests(SimpleTestCase):
    def run_command(self, target=None, **options):
        connection = MagicMock()
        connection.settings_dict = target or {'HOST': '127.0.0.1', 'PORT': '55439', 'NAME': 'identity_retirement_test'}
        output = StringIO()
        cmd = command.Command(stdout=output)
        with patch.object(command, 'connections', {'enrolment': connection}), \
                patch.object(command, 'inspect', return_value={'rows': 33}) as inspect, \
                patch.object(command, 'archive_and_retire', return_value={'archived': 33}) as archive:
            cmd.handle(**{'apply': False, 'drop': False, 'expected_host': None, 'expected_database': None, **options})
            return SimpleNamespace(connection=connection, output=output.getvalue(), inspect=inspect, archive=archive)

    def test_default_is_read_only_and_never_archives(self):
        result = self.run_command()
        self.assertEqual([call.args[0] for call in result.connection.cursor.return_value.__enter__.return_value.execute.call_args_list],
                         ['BEGIN READ ONLY', 'ROLLBACK'])
        result.inspect.assert_called_once_with()
        result.archive.assert_not_called()
        self.assertEqual(result.output.strip(), '{"rows": 33}')

    def test_drop_without_apply_is_rejected(self):
        with self.assertRaisesRegex(CommandError, '--drop requires --apply'):
            self.run_command(drop=True)

    def test_apply_requires_explicit_expected_target(self):
        with self.assertRaisesRegex(CommandError, 'Explicit expected host/database'):
            self.run_command(apply=True)

    def test_incorrect_expected_database_is_rejected(self):
        with self.assertRaisesRegex(CommandError, 'Explicit expected host/database'):
            self.run_command(apply=True, expected_host='127.0.0.1', expected_database='wrong')

    def test_unrelated_database_is_rejected_even_when_expected_target_matches(self):
        target = {'HOST': '127.0.0.1', 'PORT': '55439', 'NAME': 'unrelated_database'}
        with self.assertRaisesRegex(CommandError, 'Only the verified Enrolment target'):
            self.run_command(target, apply=True, expected_host=target['HOST'], expected_database=target['NAME'])

    def test_verified_local_apply_calls_only_the_retirement_operation(self):
        result = self.run_command(apply=True, drop=True, expected_host='127.0.0.1', expected_database='identity_retirement_test')
        result.archive.assert_called_once_with(drop=True)
        result.inspect.assert_not_called()
        result.connection.cursor.assert_not_called()
