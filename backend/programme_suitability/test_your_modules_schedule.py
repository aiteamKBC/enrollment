"""Shared golden cases also executed by the real TypeScript proposal engine."""
import json
from pathlib import Path
from django.test import SimpleTestCase
from .your_modules_proposal import overlap_allowed, required_module, options, validate, ProposalError
from .your_modules_schedule import POLICY, Schedule, gaps


def fixture(case, programme='MM_L6'):
    fixed = [dict(id=f'fixed-{i}', moduleId=f'fixed-{i}', home=True, start=start, end=end)
             for i, (start, end) in enumerate(case['fixed'])]
    alternatives = [dict(id=f'{mid}-{i}', moduleId=f'catalogue-{mid}-{i}', requiredModuleId=mid,
                        home=False, programmeId=programme, start=start, end=end)
                    for mid, items in case['domains'].items() for i, (start, end) in enumerate(items)]
    data = dict(programmeId=programme, homeCohort=dict(start='2027-01-01', end='2028-12-31'),
                evaluatedOn='2026-12-01', offerings=fixed + alternatives)
    state = dict(proposalPolicy=POLICY, fixedModuleIds=[o['id'] for o in fixed],
                 selectableModuleIds=list(case['domains']), selectionKnown=True, scheduleReady=True, contextKey='synthetic')
    selections = [dict(moduleId=mid, deliveryId=f'{mid}-{i}') for mid, i in case['choose']]
    return data, state, selections


class ScheduleTests(SimpleTestCase):
    def test_shared_cases_across_every_programme(self):
        cases = json.loads((Path(__file__).parent / 'fixtures/your_modules_schedule.json').read_text())
        for programme in ('ME_L4', 'MM_L6', 'APM_L4', 'PCP_L6'):
            for case in cases:
                with self.subTest(programme=programme, case=case['name']):
                    data, state, choices = fixture(case, programme)
                    engine = Schedule(data, state, overlap_allowed, required_module)
                    chosen = engine.selected(choices)
                    possible = chosen is not None and engine.possible(chosen)
                    self.assertEqual(possible, case['expected'])
                    proposal = dict(contextKey='synthetic', selections=choices,
                                    complete=len(choices) == len(state['selectableModuleIds']))
                    if possible:
                        accepted = validate(data, state, proposal)
                        self.assertEqual(set(c['deliveryId'] for c in accepted['selections']), set(c['deliveryId'] for c in choices))
                    else:
                        with self.assertRaises(ProposalError):
                            validate(data, state, proposal)
                    if 'days' in case:
                        self.assertEqual(gaps(engine.fixed + [engine.offers[c['deliveryId']] for c in choices])[0]['days'], case['days'])

    def test_duplicates_rejected_and_home_never_restored_as_fallback(self):
        case = dict(fixed=[], domains={'B': [('2027-06-01', '2027-07-01')]}, choose=[('B', 0)])
        data, state, choices = fixture(case)
        self.assertEqual(options(data, state, choices), [])
        with self.assertRaises(ProposalError):
            validate(data, state, dict(contextKey='synthetic', selections=choices * 2, complete=True))
        data['offerings'][0]['home'] = True
        self.assertEqual(options(data, state, []), [])

    def test_ineligible_dates_programme_and_identity_cannot_be_posted(self):
        for change in ({'start': '2026-12-31'}, {'end': '2029-01-01'}, {'programmeId': 'foreign'},
                       {'requiredModuleId': None}, {'home': True}):
            case = dict(fixed=[], domains={'B': [('2027-06-01', '2027-07-01')]}, choose=[('B', 0)])
            data, state, choices = fixture(case)
            data['offerings'][0].update(change)
            with self.subTest(change=change), self.assertRaises(ProposalError):
                validate(data, state, dict(contextKey='synthetic', selections=choices, complete=True))

    def test_legacy_snapshot_retains_original_contract(self):
        data, state, _ = fixture(dict(fixed=[], domains={'B': [('2027-06-01', '2027-07-01')]}, choose=[]))
        state.pop('proposalPolicy')
        data['offerings'][0].update(home=True, moduleId='B')
        self.assertEqual(len(options(data, state, [])), 1)
