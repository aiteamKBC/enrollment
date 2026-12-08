import { beforeEach, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, within, waitFor } from '@testing-library/react';
import { useState } from 'react';
import { defaultLayout, visibleSteps } from '../layout/resolve';
import { hasStepConfirmation } from '../progress';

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
  state.wizard = { layout, steps: visibleSteps(layout), ready: true, hydrated: true, layoutReady: true,
    draft: { plr: {}, programmeChangeRevision: 1 }, saveIlr: vi.fn().mockResolvedValue(undefined),
    confirmStep: vi.fn(async (slug: string) => { state.wizard.draft = { ...state.wizard.draft,
      wizardStepProgress: { ...state.wizard.draft.wizardStepProgress, [slug]: { completedAt: '2026-12-05T12:00:00Z', programmeChangeRevision: 1 } } }; }) };
});
function Journey({ start = 0, mode = 'learner' as 'learner' | 'staff' }) {
  const [index, setIndex] = useState(start);
  return <WizardShell currentIndex={index} mode={mode} onNavigateStep={setIndex} onFinish={vi.fn()} />;
}
const tab = (name: string) => within(screen.getByRole('tab', { name }));

it('does not tick prefilled, informational, unopened or locked steps', () => {
  state.wizard.draft.plr = { loadError: 'PLR unavailable' };
  state.wizard.layout.steps[1].items = [{ key: 'block.plr', builtin: true }];
  render(<Journey />);
  expect(screen.getByText('0 of 4 steps complete')).toBeVisible();
  expect(tab('Your Modules').getByText('Locked')).toBeVisible();
  expect(screen.queryByText('Complete')).toBeNull();
});

it.each(['Next', 'Next step'])('only confirms the current step after %s saves, then retains it on Back and reload', async name => {
  const page = render(<Journey />);
  let save!: () => void;
  state.wizard.saveIlr.mockReturnValue(new Promise<void>(resolve => { save = resolve; }));
  fireEvent.click(screen.getByRole('button', { name }));
  expect(state.wizard.confirmStep).not.toHaveBeenCalled();
  expect(tab('Welcome').queryByText('Complete')).toBeNull();
  await act(async () => save());
  expect(tab('Welcome').getByText('Complete')).toBeVisible();
  expect(tab('Personal Learning Record').getByText('In progress')).toBeVisible();
  expect(screen.getByText('1 of 4 steps complete')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: 'Back' }));
  await waitFor(() => expect(tab('Welcome').getByText('Complete')).toBeVisible());
  page.unmount(); render(<Journey />);
  expect(screen.getByText('1 of 4 steps complete')).toBeVisible();
  expect(state.wizard.confirmStep).toHaveBeenCalledExactlyOnceWith('introduction');
});

it('does not confirm on tab clicks, Back, or merely visiting the final step', async () => {
  render(<Journey />);
  fireEvent.click(screen.getByRole('tab', { name: 'Personal Learning Record' }));
  fireEvent.click(screen.getByRole('button', { name: 'Back' }));
  fireEvent.click(screen.getByRole('tab', { name: 'What Happens Now?' }));
  expect(screen.getByText('0 of 4 steps complete')).toBeVisible();
  expect(state.wizard.confirmStep).not.toHaveBeenCalled();
});

it('does not tick or advance if required inputs are incomplete', () => {
  state.wizard.draft.yourModulesSelectionRequired = true;
  state.wizard.draft.yourModulesProposal = { complete: false };
  render(<Journey start={2} />);
  expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled();
  expect(state.wizard.confirmStep).not.toHaveBeenCalled();
  expect(tab('Your Modules').queryByText('Complete')).toBeNull();
});

it.each(['save', 'confirmation'])('a failed %s keeps the step incomplete and retryable', async failure => {
  const request = failure === 'save' ? state.wizard.saveIlr : state.wizard.confirmStep;
  request.mockRejectedValueOnce(new Error('Temporary failure'));
  render(<Journey />);
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  await waitFor(() => expect(state.error).toHaveBeenCalled());
  expect(tab('Welcome').getByText('In progress')).toBeVisible();
  expect(screen.getByText('0 of 4 steps complete')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  await waitFor(() => expect(tab('Welcome').getByText('Complete')).toBeVisible());
});

it('requires a new review after a programme change and still validates saved receipts', () => {
  const receipt = { completedAt: 'saved', programmeChangeRevision: 1 };
  state.wizard.draft.wizardStepProgress = { introduction: receipt, 'your-modules': receipt };
  state.wizard.draft.programmeChangeRevision = 2;
  expect(hasStepConfirmation(state.wizard.draft, 'introduction')).toBe(true);
  expect(hasStepConfirmation(state.wizard.draft, 'your-modules')).toBe(false);
  state.wizard.draft.yourModulesSelectionRequired = true;
  state.wizard.draft.yourModulesProposal = { complete: false };
  render(<Journey start={2} />);
  expect(screen.getByText('1 of 4 steps complete')).toBeVisible();
});

it('staff display the learner receipts but cannot create them with Next', async () => {
  render(<Journey mode="staff" />);
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  expect(state.wizard.confirmStep).not.toHaveBeenCalled();
  expect(screen.getByText('0 of 4 steps complete')).toBeVisible();
});
