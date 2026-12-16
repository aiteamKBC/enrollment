"""No database or LMS access: proposal screening and chronology invariants."""
from copy import deepcopy
from unittest.mock import patch

from django.test import SimpleTestCase

from .your_modules_proposal import ProposalError, context, options, validate


def module(identifier, potential=False):
    return {'catalogueModuleId': identifier, 'status': 'ready', 'revisionId': 'revision-' + identifier,
            'ksbs': [{'id': identifier + '-' + str(index), 'code': 'K' + str(index),
                      'standard': 'ST0596', 'standardVersion': '1.0',
                      'weight': {'hard_count': 1 if potential else 0, 'mapping_count': 1,
                                 'hard_weight': '1' if potential else '0', 'total_weight': '1'}}
                     for index in (1, 2)]}


def offering(identifier, academic, start, end, *, home=True, mapped=None):
    return {'id': identifier, 'moduleId': identifier.split('-')[0] if not home else academic,
            'academicModuleId': academic if mapped is None else mapped,
            'start': start, 'end': end, 'home': home, 'cohortId': 'home' if home else 'other'}


class ProposalTests(SimpleTestCase):
    def setUp(self):
        self.data = {'status': 'ready', 'selectedProgramme': 'ME_L4', 'programmeId': 'programme',
                     'homeCohort': {'id': 'home', 'start': '2027-01-01', 'end': '2028-12-31'},
                     'evaluatedOn': '2026-12-01',
                     'modules': [{'id': key, 'name': key} for key in 'ABC'],
                     'offerings': [offering('A-home', 'A', '2027-02-01', '2027-05-31'),
                                   offering('B-home', 'B', '2027-06-01', '2027-09-30'),
                                   offering('C-home', 'C', '2027-10-01', '2028-01-31'),
                                    offering('C-alt', 'C', '2027-06-15', '2027-09-30', home=False)]}
        self.impact = {'status': 'ready', 'programmeId': 'ME_L4',
                       'savedLevels': {'st0596-v1-0-K1': 'mastery', 'st0596-v1-0-K2': 'consistently'},
                       'modules': [module(key, key == 'B') for key in 'ABC']}
        self.rule = {'minimumQualifyingRating': 5, 'maximumQualifyingRating': 9,
                     'minimumHighRatedHardKsbs': 2}
        self.impact_patch = patch('programme_suitability.your_modules_proposal.learner_module_impact',
                                  return_value=self.impact)
        self.setting_patch = patch('programme_suitability.your_modules_proposal.read_setting',
                                   return_value=self.rule)
        self.impact_patch.start()
        self.setting_patch.start()
        self.addCleanup(self.impact_patch.stop)
        self.addCleanup(self.setting_patch.stop)

    def state(self):
        return context('apprenticeship', 1, self.data)

    def proposal(self, state, selections):
        return {'contextKey': state['contextKey'], 'selections': selections,
                'complete': len(selections) == len(state['selectableModuleIds'])}

    def test_middle_exclusion_keeps_first_fixed_and_hides_home_later_option(self):
        state = self.state()
        self.assertEqual(state['excludedModuleIds'], ['B'])
        self.assertEqual(state['fixedModuleIds'], ['A'])
        self.assertEqual(state['selectableModuleIds'], ['C'])
        self.assertEqual([item['id'] for item in options(self.data, state, [])], ['C-alt'])
        choice = [{'moduleId': 'C', 'deliveryId': 'C-alt'}]
        self.assertEqual(validate(self.data, state, self.proposal(state, choice))['selections'], choice)

    def test_first_exclusion_allows_either_order_and_revalidates_following_slot(self):
        self.impact['modules'] = [module('A', True), module('B'), module('C')]
        self.data['offerings'].append(offering('B-later', 'B', '2028-02-01', '2028-05-31'))
        self.data['offerings'].append(offering('B-alt', 'B', '2027-10-01', '2027-12-31', home=False))
        state = self.state()
        self.assertEqual(state['fixedModuleIds'], [])
        self.assertEqual(state['selectableModuleIds'], ['B', 'C'])
        self.assertNotIn('B-home', [item['id'] for item in options(self.data, state, [])])
        self.assertNotIn('C-home', [item['id'] for item in options(self.data, state, [])])
        reverse = [{'moduleId': 'B', 'deliveryId': 'B-alt'}, {'moduleId': 'C', 'deliveryId': 'C-alt'}]
        self.assertEqual(validate(self.data, state, self.proposal(state, reverse))['selections'], list(reversed(reverse)))
        with self.assertRaises(ProposalError):
            validate(self.data, state, self.proposal(state, [
                {'moduleId': 'C', 'deliveryId': 'C-home'}, {'moduleId': 'B', 'deliveryId': 'B-home'}]))

    def test_multiple_exclusions_and_zero_exclusions(self):
        self.data['modules'] = [{'id': key, 'name': key} for key in 'ABCDEF']
        self.data['offerings'] = [offering(key + '-home', key, '2027-%02d-01' % month,
                                          '2027-%02d-28' % month) for month, key in enumerate('ABCDEF', 1)]
        self.impact['modules'] = [module(key, key in 'CE') for key in 'ABCDEF']
        state = self.state()
        self.assertEqual(state['fixedModuleIds'], ['A', 'B'])
        self.assertEqual(state['excludedModuleIds'], ['C', 'E'])
        self.assertEqual(state['selectableModuleIds'], ['D', 'F'])
        self.impact['modules'] = [module(key) for key in 'ABCDEF']
        state = self.state()
        self.assertEqual(state['fixedModuleIds'], list('ABCDEF'))
        self.assertEqual(state['selectableModuleIds'], [])

    def test_last_ppl_keeps_every_preceding_module_fixed(self):
        self.impact['modules'] = [module(key, key == 'C') for key in 'ABC']
        state = self.state()
        self.assertEqual(state['excludedModuleIds'], ['C'])
        self.assertEqual(state['fixedModuleIds'], ['A', 'B'])
        self.assertEqual(state['selectableModuleIds'], [])
        self.assertEqual(options(self.data, state, []), [])

    def test_unavailable_coverage_never_becomes_a_verified_negative(self):
        self.impact.update(status='unavailable', modules=[])
        state = self.state()
        self.assertEqual(set(state['screening'].values()), {'unavailable'})
        self.assertFalse(state['selectionKnown'])
        self.assertFalse(state['screeningReady'])
        self.assertEqual(state['excludedModuleIds'], [])

    def test_verified_catalogue_aliases_bind_without_module_title_matching(self):
        for item in self.impact['modules']:
            mid = item['catalogueModuleId']
            item.update(catalogueModuleId='another-group-' + mid, catalogueModuleIds=[mid, 'another-group-' + mid])
        state = self.state()
        self.assertTrue(state['selectionKnown'])
        self.assertEqual(state['excludedModuleIds'], ['B'])

    def test_rejects_duplicate_overlap_unmapped_stale_and_changed_radar(self):
        state = self.state()
        self.data['offerings'].append(offering('C-unmapped', 'C', '2027-11-01', '2028-02-01',
                                               home=False, mapped=None))
        self.data['offerings'][-1]['academicModuleId'] = None
        self.assertNotIn('C-unmapped', [item['id'] for item in options(self.data, state, [])])
        for selections in (
            [{'moduleId': 'C', 'deliveryId': 'B-home'}],
            [{'moduleId': 'C', 'deliveryId': 'C-home'}, {'moduleId': 'C', 'deliveryId': 'C-home'}],
        ):
            with self.assertRaises(ProposalError):
                validate(self.data, state, self.proposal(state, selections))
        complete = self.proposal(state, [{'moduleId': 'C', 'deliveryId': 'C-home'}])
        self.impact['savedLevels'] = {'st0596-v1-0-K1': 'never', 'st0596-v1-0-K2': 'never'}
        with self.assertRaises(ProposalError):
            validate(self.data, self.state(), complete)

    def test_unavailable_mapping_is_not_a_negative_screening_result(self):
        third = deepcopy(self.impact['modules'][1]['ksbs'][1])
        third['id'] = 'B-3'
        third['code'] = 'K3'
        self.impact['modules'][1]['ksbs'].append(third)
        self.impact['savedLevels']['st0596-v1-0-K3'] = 'mastery'
        self.impact['modules'][1]['ksbs'][0]['weight'] = None
        self.assertEqual(self.state()['screening']['B'], 'potential')
        self.impact['modules'][1]['ksbs'][1]['weight'] = None
        self.assertEqual(self.state()['screening']['B'], 'unavailable')

    def test_partial_answers_match_skills_radar_with_two_high_hard_ratings(self):
        third = deepcopy(self.impact['modules'][1]['ksbs'][1])
        third.update(id='B-3', code='K3')
        self.impact['modules'][1]['ksbs'].append(third)
        state = self.state()
        self.assertEqual(state['screening']['B'], 'potential')
        self.assertEqual(state['excludedModuleIds'], ['B'])

    def test_calendar_overlap_boundaries_and_month_end_clamping(self):
        from .your_modules_proposal import overlap_allowed
        for start, end, allowed in [
            ('2027-06-10', '2027-06-20', True),
            ('2027-01-01', '2027-02-28', True),
            ('2027-01-01', '2027-03-01', False),
            ('2028-01-01', '2028-02-29', True),
            ('2028-01-01', '2028-03-01', False),
            ('2027-12-31', '2028-02-28', True),
            ('2027-12-31', '2028-02-29', False),
        ]:
            with self.subTest(start=start, end=end):
                interval = {'start': start, 'end': end}
                self.assertEqual(overlap_allowed(interval, interval), allowed)
        self.assertTrue(overlap_allowed({'start':'2027-01-01','end':'2027-03-01'},
                                        {'start':'2027-03-02','end':'2027-08-01'}))

    def test_unverified_candidate_preserves_exact_identity_and_exclusive_requirement(self):
        alternate = self.data['offerings'][-1]
        alternate.update(moduleId='different-catalogue-id', academicModuleId=None,
                         requiredModuleId='C', equivalence='unverified', revisionId='different-revision',
                         start='2027-05-20', end='2027-08-01')
        state = self.state()
        choice = [{'moduleId':'C','deliveryId':'C-alt'}]
        self.assertIn(alternate, options(self.data,state,[]))
        self.assertEqual(validate(self.data,state,self.proposal(state,choice))['selections'],choice)
        self.assertEqual(options(self.data,state,choice),[])
        self.assertEqual(alternate['moduleId'],'different-catalogue-id')
        self.assertEqual(alternate['revisionId'],'different-revision')
        alternate['requiredModuleId']='B'
        self.assertNotIn(alternate,options(self.data,state,[]))  # excluded across all cohorts

    def test_overlap_is_checked_against_every_fixed_and_selected_module(self):
        state = {'fixedModuleIds':['A','B'],'selectableModuleIds':['C']}
        self.data['offerings'][0].update(start='2027-01-01',end='2027-10-31')
        self.data['offerings'][1].update(start='2027-05-01',end='2027-05-31')
        self.data['offerings'][-1].update(start='2027-05-20',end='2027-08-31')
        self.assertNotIn('C-alt',[item['id'] for item in options(self.data,state,[])])
        state = {'fixedModuleIds':['A'],'selectableModuleIds':['B','C']}
        self.assertNotIn('C-alt',[item['id'] for item in options(self.data,state,[{'moduleId':'B','deliveryId':'B-home'}])])

    def test_finish_revalidates_unverified_saved_delivery_without_applying_it(self):
        from .your_modules_proposal import for_finish
        alternate=self.data['offerings'][-1]
        alternate.update(moduleId='separate-source-module',requiredModuleId='C',academicModuleId=None,
            equivalence='unverified',revisionId='pinned-other-revision',start='2027-05-20',end='2027-08-01')
        state=self.state()
        saved=self.proposal(state,[{'moduleId':'C','deliveryId':alternate['id']}])
        with patch('programme_suitability.your_modules.learner_data',return_value=self.data), \
             patch('enrolment_api.models.ExtendedIlr.objects.filter') as rows:
            rows.return_value.values_list.return_value.first.return_value=saved
            resolved=for_finish(1)
            self.assertEqual(resolved['saved'],saved)
            actual=next(o for o in resolved['data']['offerings'] if o['id']==alternate['id'])
            self.assertEqual(actual['moduleId'],'separate-source-module')
            self.assertEqual(actual['revisionId'],'pinned-other-revision')
            self.assertEqual(actual['equivalence'],'unverified')
            alternate.update(start='2027-02-01',end='2027-05-31')
            saved['contextKey']=self.state()['contextKey']
            with self.assertRaises(ProposalError):for_finish(1)
