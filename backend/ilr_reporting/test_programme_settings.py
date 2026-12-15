"""Day-one defaults and reporting checks use the pinned catalogue, without a database."""
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from .administration import entry_issues, provisional_aim_issues
from .lars import search, standard_aims
from .rules import validate_aim
from .learner_child_repository import _prepared
from .learner_repository import LearnerIlrError
from .programme_settings import defaults, settings_data, standard_code
from .template_rules import validate_template


class ProgrammeSettingsTests(SimpleTestCase):
    def programme(self, code):
        return SimpleNamespace(standard='Programme name', epao='Assessment body',
                               epao_registration_number='EPA0051',
                               custom_fields=[{'label': 'Apprenticeship Reference', 'value': code}])

    def test_programme_mappings_and_lars_titles(self):
        for standard, component in [('651', 'Z0002040'), ('349', 'Z0001977'),
                                    ('348', 'Z0002077'), ('128', 'Z0001976')]:
            with self.subTest(standard=standard):
                programme = self.programme(standard)
                data = settings_data(programme, '2026-27', None)
                self.assertEqual(data['component'], component)
                self.assertEqual(data['mapping'], {'standard_code': standard, 'registration': 'EPA0051',
                                                   'organisation': 'Assessment body'})
                self.assertTrue(data['titles']['ZPROG001'])
                self.assertTrue(data['titles'][component])
                self.assertEqual(data['warnings'], [])
                template = defaults(programme, '2026-27')
                self.assertTrue(validate_template(template, stage='publish')['publishable'])
                aim = dict(collection_year='2026-27', funding_model='36', programme_type='25',
                           standard_code=standard, aim_type='3', learn_aim_ref=component,
                           completion_status='1', planned_end_date='2027-09-01',
                           fam_records=[{'type': 'SOF', 'code': '105'}])
                self.assertEqual(provisional_aim_issues(aim, '2026-27'), [])
                aim['start_date'] = '2026-09-10'
                result = validate_aim(aim, stage='submission')
                self.assertTrue(result['phase_2a_preflight_passed'], result['issues'])
                options = search(component, funding_model='36', start_date=aim['start_date'],
                                 programme_type='25', standard_code=standard)
                self.assertIn(component, [row['code'] for row in options])

    def test_generic_component_does_not_require_a_standard_aim_association(self):
        self.assertNotIn(('651', 'Z0002040'), standard_aims())
        template = defaults(self.programme('651'), '2026-27')
        self.assertEqual(validate_template(template, stage='publish')['issues'], [])
        template['component_aims'][0]['learn_aim_ref'] = 'ZPROG001'
        self.assertFalse(validate_template(template, stage='publish')['publishable'])

    def test_missing_any_blocks_even_the_agreed_mapping_in_draft_and_publication(self):
        template = defaults(self.programme('651'), '2026-27')
        with patch('ilr_reporting.lars.validity', return_value={'ZPROG001': [('2001-01-01', '', '')]}):
            for stage in ('draft', 'publish'):
                result = validate_template(template, stage=stage)
                self.assertTrue(any(issue['code'] == 'lars_applicability' and issue['severity'] == 'error'
                                    for issue in result['issues']))

    def test_partial_saved_settings_do_not_replace_a_missing_aim_with_a_default(self):
        for template in [None, {}, {'component_aims': None}, {'component_aims': [{'learn_aim_ref': None}]}]:
            with self.subTest(template=template):
                data = settings_data(self.programme('128'), '2026-27', {'revision': 3, 'template': template})
                self.assertEqual(data['component'], '')
                self.assertEqual(data['revision'], 3)
                self.assertTrue(data['titles']['ZPROG001'])
                self.assertTrue(data['warnings'])

    def test_invalid_component_shape_returns_a_controlled_validation_error(self):
        with self.assertRaisesRegex(ValueError, 'component aims need review'):
            settings_data(self.programme('128'), '2026-27', {'revision': 1, 'template': {'component_aims': [None]}})

    def test_unknown_and_conflicting_standards_do_not_invent_components(self):
        programme = self.programme('349')
        programme.custom_fields.append({'label': 'Apprenticeship Reference', 'value': '348'})
        self.assertEqual(standard_code(programme), '')
        self.assertEqual(defaults(programme, '2026-27')['component_aims'], [])
        self.assertEqual(defaults(None, '2026-27')['component_aims'], [])

    def test_uncommenced_empty_episode_is_not_reportable(self):
        issues = entry_issues([{'learning_start_date': None, 'aims': []}], '2026-27')
        self.assertIn('Confirm actual learning commencement before reporting.', issues)
        self.assertIn('Record the programme and component learning aims.', issues)

    def test_partial_children_keep_missing_facts_and_still_enforce_scope(self):
        episode = SimpleNamespace(source_placement={'administrative_entry': True}, collection_year='2026-27')
        aim = SimpleNamespace(episode=episode, start_date=None, funding_model='36', programme_type='25',
                              aim_type='1', english_maths_component=False, completion_status='1')
        price = _prepared('financial', {'type': 'TNP', 'code': '1'}, aim)
        self.assertIsNone(price['amount'])
        self.assertIsNone(price['record_date'])
        self.assertIsNone(_prepared('hours', {'type': 'HRS', 'code': '1'}, aim)['amount'])
        for kind in ('ACT', 'LSF'):
            self.assertIsNone(_prepared('fam', {'type': kind, 'code': '1'}, aim)['date_from'])
        self.assertEqual(_prepared('fam', {'type': 'LDM', 'code': '356'}, aim)['fam_code'], '356')
        self.assertEqual(_prepared('provider_monitoring', {'occurrence': 'A', 'value': ''}, aim)['value'], '')
        with self.assertRaises(LearnerIlrError):
            _prepared('financial', {'type': 'TNP', 'code': '1', 'amount': -1}, aim)
        aim.aim_type = '3'
        for kind, values in [('financial', {'type': 'TNP', 'code': '1'}),
                             ('hours', {'type': 'HRS', 'code': '1'}),
                             ('fam', {'type': 'ACT', 'code': '1'})]:
            with self.assertRaises(LearnerIlrError):
                _prepared(kind, values, aim)
