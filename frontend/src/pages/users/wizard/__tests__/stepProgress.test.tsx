import { beforeEach, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, within, waitFor } from '@testing-library/react';
import { useState } from 'react';
import { defaultLayout, visibleSteps } from '../layout/resolve';

const state = vi.hoisted(() => ({ wizard: {} as any, error: vi.fn() }));
vi.mock('../WizardContext.helpers', () => ({ useWizard: () => state.wizard }));
vi.mock('@/hooks/useToast.helpers', () => ({ useToast: () => ({ error: state.error, success: vi.fn() }) }));
vi.mock('../layout/StepItems', () => ({ StepItems: () => <p>Isolated step content</p> }));
import { WizardShell } from '../WizardShell';

beforeEach(() => {
  vi.clearAllMocks(); vi.stubGlobal('AppIcon', () => <i />);
  const layout = defaultLayout();
  layout.steps = ['introduction', 'plr', 'your-modules', 'next-steps'].map(slug => ({
    ...layout.steps.find(s => s.slug === slug)!, items: [], hidden: false,
  }));
  layout.programmeSuitability = { ...layout.programmeSuitability, enabled: false };
  state.wizard = { stepLeaveMessage: () => null, board: { programme: { name: '', cohort: '' } }, layout, steps: visibleSteps(layout), ready: true, hydrated: true, layoutReady: true,
    draft: { plr: {}, skillsRadar: { assessments: {} }, programmeChangeRevision: 1 },
    setSection: vi.fn((key: string, value: unknown) => { state.wizard.draft = { ...state.wizard.draft, [key]: value }; }),
    saveIlr: vi.fn(async (options: { completedStep?: string } = {}) => {
      if (options.completedStep) state.wizard.draft = { ...state.wizard.draft,
        completedContentSteps: { ...state.wizard.draft.completedContentSteps, [options.completedStep]: true } };
    }) };
});
function Journey({ start = 0, mode = 'learner' as 'learner' | 'staff' }) {
  const [index, setIndex] = useState(start);
  return <WizardShell currentIndex={index} mode={mode} onNavigateStep={setIndex} onFinish={vi.fn()} />;
}
const tab = (name: string) => within(screen.getByRole('tab', { name }));

it('does not tick invalid or unopened content steps', () => {
  state.wizard.draft.plr = { loadError: 'PLR unavailable' };
  state.wizard.layout.steps[1].items = [{ key: 'block.plr', builtin: true }];
  render(<Journey />);
  expect(screen.getByText('0 of 4 steps complete')).toBeVisible();
  expect(tab('Your Modules').getByText('Locked')).toBeVisible();
  expect(screen.queryByText('Complete')).toBeNull();
});

it.each(['Next', 'Next step'])('records review after %s saves, then retains it on Back and reload', async name => {
  const page = render(<Journey />);
  let save!: () => void;
  state.wizard.saveIlr.mockImplementationOnce(async (options: { completedStep?: string } = {}) => {
    await new Promise<void>(resolve => { save = resolve; });
    if (options.completedStep) state.wizard.draft = { ...state.wizard.draft,
      completedContentSteps: { ...state.wizard.draft.completedContentSteps, [options.completedStep]: true } };
  });
  fireEvent.click(screen.getByRole('button', { name }));
  expect(state.wizard.draft.completedContentSteps?.introduction).not.toBe(true);
  expect(tab('Welcome').queryByText('Complete')).toBeNull();
  await act(async () => save());
  expect(tab('Welcome').getByText('Complete')).toBeVisible();
  expect(tab('Personal Learning Record').getByText('In progress')).toBeVisible();
  expect(screen.getByText('1 of 4 steps complete')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: 'Back' }));
  await waitFor(() => expect(tab('Welcome').getByText('Complete')).toBeVisible());
  page.unmount(); render(<Journey />);
  expect(screen.getByText('1 of 4 steps complete')).toBeVisible();
  expect(state.wizard.saveIlr).toHaveBeenCalledWith(expect.objectContaining({ completedStep: 'introduction' }));
});

it('does not mark review on locked tab clicks or merely opening the wizard', async () => {
  render(<Journey />);
  fireEvent.click(screen.getByRole('tab', { name: 'What Happens Now?' }));
  expect(screen.getByText('0 of 4 steps complete')).toBeVisible();
  expect(state.wizard.saveIlr).not.toHaveBeenCalledWith(expect.objectContaining({ completedStep: expect.any(String) }));
});

it('does not tick or advance if required inputs are incomplete', () => {
  state.wizard.draft.yourModulesSelectionRequired = true;
  state.wizard.draft.yourModulesProposal = { complete: false };
  render(<Journey start={2} />);
  expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled();
  expect(state.wizard.saveIlr).not.toHaveBeenCalledWith(expect.objectContaining({ completedStep: 'your-modules' }));
  expect(tab('Your Modules').queryByText('Complete')).toBeNull();
});

it.each(['network error', 'validation error'])('a failed %s keeps the step incomplete and retryable', async failure => {
  state.wizard.saveIlr.mockRejectedValueOnce(new Error(failure));
  render(<Journey />);
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  await waitFor(() => expect(state.error).toHaveBeenCalled());
  expect(tab('Welcome').getByText('In progress')).toBeVisible();
  expect(screen.getByText('0 of 4 steps complete')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  await waitFor(() => expect(tab('Welcome').getByText('Complete')).toBeVisible());
});

it('recalculates progress after programme-dependent review becomes outstanding', () => {
  state.wizard.draft.completedContentSteps = { introduction: true, 'your-modules': true };
  state.wizard.draft.yourModulesProgrammeReviewRequired = true;
  render(<Journey start={2} />);
  expect(screen.getByText('1 of 4 steps complete')).toBeVisible();
});

it('staff can navigate but cannot create learner review markers with Next', async () => {
  render(<Journey mode="staff" />);
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  expect(state.wizard.saveIlr).not.toHaveBeenCalledWith(expect.objectContaining({ completedStep: expect.any(String) }));
  expect(screen.getByText('0 of 4 steps complete')).toBeVisible();
});
