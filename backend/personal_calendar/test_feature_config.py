from django.test import SimpleTestCase
from django.core.exceptions import ImproperlyConfigured
from .feature_config import feature_flags,NAMES


class FeatureConfigurationTests(SimpleTestCase):
    def test_default_off_and_explicit_complete_development_configuration(self):
        self.assertFalse(any(feature_flags({}).values()))
        self.assertTrue(all(feature_flags(dict.fromkeys(NAMES,'true')).values()))

    def test_invalid_values_and_incoherent_dependencies_fail_closed(self):
        with self.assertRaises(ImproperlyConfigured):
            feature_flags({NAMES[0]:'enabled'})
        for name in NAMES[1:]:
            with self.subTest(flag=name),self.assertRaises(ImproperlyConfigured):
                feature_flags({name:'true'})

    def test_writes_can_be_paused_without_losing_other_workflow_configuration(self):
        env=dict.fromkeys(NAMES,'true');env['PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED']='false'
        flags=feature_flags(env)
        self.assertFalse(flags['PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED'])
        self.assertTrue(flags['PERSONAL_CALENDAR_MANAGER_REVIEW_ENABLED'])
