"""Connection identity regressions: no database connections or external I/O."""
import os
from itertools import product
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from . import services
from .domain import ContractConflict


class DatabaseConsistencyTests(SimpleTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=False))
        for key in ('PGPORT', 'PGSERVICE'):
            os.environ.pop(key, None)
        self.config = {
            'ENGINE': 'django.db.backends.postgresql', 'HOST': 'db.example.test',
            'NAME': 'fictional_enrolment', 'PORT': '5432', 'OPTIONS': {},
        }

    def check(self, left, right):
        aliases = {name: SimpleNamespace(settings_dict=value)
                   for name, value in (('default', left), ('enrolment', right))}
        with patch.object(services, 'connections', aliases):
            services.assert_single_database()

    def test_standard_postgresql_port_representations_are_equivalent(self):
        for left, right in product((None, '', 5432, '5432'), repeat=2):
            with self.subTest(left=left, right=right):
                self.check({**self.config, 'PORT': left}, {**self.config, 'PORT': right})
        omitted = {key: value for key, value in self.config.items() if key != 'PORT'}
        self.check(omitted, self.config)
        self.check(self.config, omitted)

    def test_different_database_host_engine_and_port_remain_rejected(self):
        for change in ({'NAME': 'another_database'}, {'HOST': 'other.example.test'},
                       {'ENGINE': 'django.db.backends.mysql'}, {'PORT': '55439'}):
            with self.subTest(change=change), self.assertRaises(ContractConflict):
                self.check(self.config, {**self.config, **change})

    def test_identical_nonstandard_ports_remain_valid(self):
        self.check({**self.config, 'PORT': 55439}, {**self.config, 'PORT': '55439'})

    def test_environment_port_is_respected_when_port_is_omitted(self):
        os.environ['PGPORT'] = '55439'
        self.check({**self.config, 'PORT': ''}, {**self.config, 'PORT': '55439'})
        with self.assertRaises(ContractConflict):
            self.check(self.config, {**self.config, 'PORT': ''})

    def test_connection_option_port_is_respected(self):
        options = {**self.config, 'PORT': '', 'OPTIONS': {'port': 55439}}
        self.check(options, {**self.config, 'PORT': '55439'})
        with self.assertRaises(ContractConflict):
            self.check(self.config, options)
        # Django's explicit PORT takes precedence over OPTIONS['port'].
        self.check(self.config, {**options, 'PORT': '5432'})

    def test_unresolved_service_port_is_not_assumed_to_be_standard(self):
        for source in ('options', 'environment'):
            with self.subTest(source=source):
                options = {'service': 'fictional_service'} if source == 'options' else {}
                with patch.dict(os.environ, {'PGSERVICE': 'fictional_service'} if source == 'environment' else {}):
                    with self.assertRaises(ContractConflict):
                        self.check(self.config, {**self.config, 'PORT': '', 'OPTIONS': options})

    def test_non_postgresql_ports_are_not_given_postgresql_defaults(self):
        config = {**self.config, 'ENGINE': 'django.db.backends.mysql'}
        with self.assertRaises(ContractConflict):
            self.check(config, {**config, 'PORT': ''})

    def test_comparison_does_not_change_connection_settings(self):
        from copy import deepcopy
        other = {**self.config, 'PORT': None}
        originals = deepcopy((self.config, other))
        self.check(self.config, other)
        self.assertEqual((self.config, other), originals)
