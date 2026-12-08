import { beforeEach, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import rules from './pcp-rules-defaults.json';
import { selectableModules } from '../modules/configuration';
import { wholePathwayFixture } from './wholePathwayFixture';

const state = vi.hoisted(() => ({ request: vi.fn(), reload: vi.fn(), saveIlr: vi.fn(), retry: vi.fn(), handler: undefined as undefined | ((slug: string, afterSave?: () => Promise<void>) => Promise<boolean>), readOnly: false }));
vi.mock('../api', () => ({ request: state.request }));
vi.mock('../programmeChangeApi', () => ({ reloadProgrammeWizard: state.reload }));
const register = (handler: (slug: string, afterSave?: () => Promise<void>) => Promise<boolean>) => { state.handler = handler; return () => { state.handler = undefined; }; };
vi.mock('@/pages/users/wizard/WizardContext.helpers', () => ({ useWizard: () => ({ userId: '41', readOnly: state.readOnly,
  suitability: { selectionConfirmed: true, state: { selectedProgramme: 'PCP_L6', programmeSource: 'catalogue' } },
  saveIlr: state.saveIlr, registerPathwayNavigation: register, modules: { retry: state.retry } }) }));
import { ProgrammeChangeModules } from '../ProgrammeChangeModules';

const path = rules.programmes.find(p => p.id === 'PCP_L6')!.pathways[0];
const selected = { programme: 'PCP_L6', pathway: path.id, configurationVersion: 91, modulesByPathway: {
  [path.id]: selectableModules(path.modules).filter(m => m.isMandatory || ['planning-control', 'earned-value'].includes(m.id)).map(m => m.id),
} };
const choices = { configuration: rules, configurationVersion: 91, selectionRevision: 2, programmeChangeRevision: 3,
  savedSelection: null, selectionComplete: false, editable: true, available: true, reasons: [] };
beforeEach(() => {
  vi.clearAllMocks(); state.handler = undefined; state.readOnly = false;
  state.saveIlr.mockResolvedValue(undefined);
  state.request.mockImplementation(async (_url, data) => data ? { selection: data, selectionRevision: 3, changed: true } : structuredClone(choices));
});
async function choose() {
  fireEvent.click(await screen.findByRole('radio', { name: path.title }));
  const card = within(screen.getByRole('region', { name: path.title }));
  for (const name of ['Project Planning and Control (APMG Qualification)', 'Earned Value Management (EVM)']) {
    fireEvent.click(card.getByRole('checkbox', { name }));
  }
}
it('saves a complete choice through Next before loading the next step and fresh KSBs', async () => {
  render(<ProgrammeChangeModules />); await choose();
  let finish!: () => void;
  state.saveIlr.mockReturnValue(new Promise<void>(resolve => { finish = resolve; }));
  let result!: Promise<boolean>;
  act(() => { result = state.handler!('skills-radar'); });
  expect(state.request.mock.calls.filter(c => c.length > 1)).toHaveLength(0);
  await act(async () => { finish(); await result; });
  expect(await result).toBe(true);
  expect(state.request).toHaveBeenLastCalledWith(expect.stringContaining('/pathway-choices/'), expect.objectContaining({
    pathway: path.id, expectedRevision: 2, programmeChangeRevision: 3, configurationVersion: 91,
  }));
  expect(state.reload).toHaveBeenCalledExactlyOnceWith('skills-radar');
});
it('rejects incomplete optional choices without saving or leaving the page', async () => {
  render(<ProgrammeChangeModules />);
  fireEvent.click(await screen.findByRole('radio', { name: path.title }));
  await expect(state.handler!('skills-radar')).rejects.toThrow('six credits');
  expect(state.saveIlr).not.toHaveBeenCalled(); expect(state.reload).not.toHaveBeenCalled();
});
it('keeps the learner on their choices when an exact cohort module cannot be resolved', async () => {
  render(<ProgrammeChangeModules />); await choose();
  state.request.mockRejectedValue(new Error('No matching module in your home cohort.'));
  await act(async () => { await expect(state.handler!('skills-radar')).rejects.toThrow('No matching module'); });
  expect(screen.getByRole('radio', { name: path.title })).toBeChecked();
  expect(screen.getByText('No matching module in your home cohort.')).toBeVisible();
  expect(state.reload).not.toHaveBeenCalled();
});
it('does not reset an unchanged complete saved choice or write locked evidence', async () => {
  state.request.mockResolvedValue({ ...choices, savedSelection: selected, selectionComplete: true, editable: false, reasons: ['Finalised report'] });
  render(<ProgrammeChangeModules />); await screen.findByRole('radio', { name: path.title });
  await act(async () => {});
  await expect(state.handler!('skills-radar')).resolves.toBe(false);
  expect(state.saveIlr).not.toHaveBeenCalled(); expect(state.reload).not.toHaveBeenCalled();
});
it('retains the explicit publication gate and reports it on Next', async () => {
  state.request.mockResolvedValue({ ...choices, editable: false, available: false, reasons: ['The updated pathway names are awaiting publication.'] });
  render(<ProgrammeChangeModules />);
  expect(await screen.findByRole('radio', { name: path.title })).toBeDisabled();
  await expect(state.handler!('skills-radar')).rejects.toThrow('awaiting publication');
  expect(state.saveIlr).not.toHaveBeenCalled();
});

it('records Next only after pathway saving and can retry a failed progress save without re-sending old answers', async () => {
  render(<ProgrammeChangeModules />); await choose();
  const confirmed = vi.fn().mockRejectedValueOnce(new Error('Progress save unavailable')).mockResolvedValue(undefined);
  await act(async () => { await expect(state.handler!('skills-radar', confirmed)).rejects.toThrow('Progress save unavailable'); });
  expect(state.reload).not.toHaveBeenCalled();
  const requests = state.request.mock.calls.length;
  const saves = state.saveIlr.mock.calls.length;
  await act(async () => { await state.handler!('skills-radar', confirmed); });
  expect(confirmed).toHaveBeenCalledTimes(2);
  expect(state.request.mock.calls).toHaveLength(requests);
  expect(state.saveIlr.mock.calls).toHaveLength(saves);
  expect(state.reload).toHaveBeenCalledExactlyOnceWith('skills-radar');
});

it.each(['operational', 'strategic', 'chartered'])('saves all %s modules on Next after a single path selection', async id => {
  const configuration = wholePathwayFixture();
  const whole = configuration.programmes.find(p => p.id === 'PCP_L6')!.pathways.find(p => p.id === id)!;
  state.request.mockImplementation(async (_url, data) => data ? { selection: data, selectionRevision: 3, changed: true } : { ...choices, configuration });
  render(<ProgrammeChangeModules />);
  fireEvent.click(await screen.findByRole('radio', { name: whole.title }));
  expect(screen.queryByRole('checkbox')).toBeNull();
  await act(async () => { await state.handler!('skills-radar'); });
  expect(state.request).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ modulesByPathway: {
    [id]: selectableModules(whole.modules).map(m => m.id),
  } }));
  expect(state.reload).toHaveBeenCalledExactlyOnceWith('skills-radar');
});
