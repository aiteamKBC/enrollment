import { beforeEach, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { defaultLayout, visibleSteps } from '../layout/resolve';
import { samePersistedWizardDraft } from '../persistedDraft';
import { useContext, useLayoutEffect, useState } from 'react';
import { RadarNavigationContext } from '../RadarNavigation';
import type { WizardDraft } from '../../types';
const state = vi.hoisted(() => ({ wizard: {} as any, error: vi.fn(), flushRadar: undefined as undefined | (() => Promise<void>) }));
vi.mock('../WizardContext.helpers', () => ({ useWizard: () => state.wizard }));
vi.mock('@/hooks/useToast.helpers', () => ({ useToast: () => ({ error: state.error, success: vi.fn() }) }));
vi.mock('../layout/StepItems', () => ({ StepItems: ({ slug }: { slug: string }) => {
  const register = useContext(RadarNavigationContext);
  const [pending, setPending] = useState(slug === 'skills-radar' && Boolean(state.flushRadar));
  useLayoutEffect(() => {
    if (pending) return register?.(async () => { await state.flushRadar?.(); setPending(false); });
  }, [pending, register]);
  return <p>Module step contents</p>;
} }));
vi.mock('@/features/programme-suitability/ProgrammeSuitabilityStep', () => ({ default: () => <p>Pathway choices</p> }));
import { WizardShell } from '../WizardShell';

beforeEach(() => {
  vi.clearAllMocks();
  state.flushRadar = undefined;
  vi.stubGlobal('AppIcon', () => <i />);
  const layout = defaultLayout();
  layout.steps = ['introduction', 'skills-radar', 'your-modules', 'inclusion'].map(slug => ({ ...layout.steps.find(step => step.slug === slug)!, hidden: false, items: [] }));
  layout.programmeSuitability = { ...layout.programmeSuitability, enabled: false };
  state.wizard = { draft: { plr: {}, skillsRadar: { assessments: {} },
      completedContentSteps: { introduction: true, 'skills-radar': true, 'your-modules': true },
      yourModulesReady: true, yourModulesSelectionRequired: true, yourModulesProposal: { complete: true } },
    hydrated: true, ready: true, layoutReady: true, layout, steps: visibleSteps(layout), saveIlr: vi.fn().mockResolvedValue(undefined), setSection: vi.fn(), ilrSaving: false,
    stepLeaveMessage: () => null, canPrefetchLearningStep: false, board: { programme: { name: 'ME_L4', cohort: 'home' } } };
});

function page(currentIndex = 2) {
  const navigate = vi.fn();
  render(<WizardShell currentIndex={currentIndex} mode="learner" onNavigateStep={navigate} onFinish={vi.fn()} />);
  return navigate;
}

it.each(['Back', 'Welcome'])('allows %s while the background module save is still pending', async action => {
  let reject!: (reason: Error) => void;
  state.wizard.saveIlr.mockReturnValue(new Promise((_, failed) => { reject = failed; }));
  const navigate = page();
  fireEvent.click(action === 'Back' ? screen.getByRole('button', { name: action }) : screen.getByRole('tab', { name: action }));
  await waitFor(() => expect(navigate).toHaveBeenCalledWith(action === 'Back' ? 1 : 0));
  expect(state.wizard.saveIlr).toHaveBeenCalledWith(expect.objectContaining({ skillsRadarCheckpoint: false }));
  await act(async () => reject(new Error('Temporary save failure')));
  expect(state.error).toHaveBeenCalledWith('Could not save your answers', 'Temporary save failure');
});

it.each(['Next', 'Inclusion'])('waits for validated module changes before %s navigation', async action => {
  let finish!: () => void;
  state.wizard.saveIlr.mockReturnValue(new Promise<void>(done => { finish = done; }));
  const navigate = page();
  if (action === 'Next') await waitFor(() => expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled());
  fireEvent.click(action === 'Next' ? screen.getByRole('button', { name: action }) : screen.getByRole('tab', { name: 'Inclusion, optional' }));
  expect(navigate).not.toHaveBeenCalled();
  await act(async () => finish());
  expect(navigate).toHaveBeenCalledWith(3);
});

it.each(['Next', 'Your Modules'])('flushes Skills Radar once and automatically advances from %s', async action => {
  let complete!: () => void;
  state.flushRadar = vi.fn(() => new Promise<void>(resolve => { complete = resolve; }));
  state.wizard.canPrefetchLearningStep = true;
  state.wizard.draft.skillsRadar = { programmeKsbIds: ['k1'], assessments: { k1: { ksbId: 'k1', level: 'never' } } };
  const navigate = page(1);
  const control = action === 'Next' ? screen.getByRole('button', { name: action }) : screen.getByRole('tab', { name: action });
  await waitFor(() => expect(control).toBeEnabled());
  fireEvent.click(control);
  fireEvent.click(control);
  expect(control).toHaveAttribute('aria-busy', 'true');
  expect(navigate).not.toHaveBeenCalled();
  await act(async () => complete());
  await waitFor(() => expect(navigate).toHaveBeenCalledExactlyOnceWith(2));
  expect(state.flushRadar).toHaveBeenCalledOnce();
  expect(state.wizard.saveIlr).not.toHaveBeenCalled();
  expect(state.error).not.toHaveBeenCalled();
});

it('stays on Skills Radar after a failed flush without a second validation alert', async () => {
  state.flushRadar = vi.fn().mockRejectedValue(new Error('Retry rating save'));
  const navigate = page(1);
  const next = screen.getByRole('button', { name: 'Next' });
  await waitFor(() => expect(next).toBeEnabled());
  fireEvent.click(next);
  await waitFor(() => expect(next).toBeEnabled());
  expect(state.flushRadar).toHaveBeenCalledOnce();
  expect(navigate).not.toHaveBeenCalled();
  expect(state.error).not.toHaveBeenCalled();
});

it('waits for the confirmed rating before submitting a wizard that ends with Skills Radar', async () => {
  let complete!: () => void;
  state.flushRadar = vi.fn(() => new Promise<void>(resolve => { complete = resolve; }));
  state.wizard.layout.steps = state.wizard.layout.steps.slice(0, 2);
  state.wizard.steps = visibleSteps(state.wizard.layout);
  const finish = vi.fn().mockResolvedValue(undefined);
  render(<WizardShell currentIndex={1} mode="learner" onNavigateStep={vi.fn()} onFinish={finish} />);
  const control = screen.getByRole('button', { name: 'Finish' });
  await waitFor(() => expect(control).toBeEnabled());
  fireEvent.click(control);
  expect(control).toHaveAttribute('aria-busy', 'true');
  expect(finish).not.toHaveBeenCalled();
  await act(async () => complete());
  expect(state.flushRadar).toHaveBeenCalledOnce();
  expect(finish).toHaveBeenCalledOnce();
});

it('retains the step and reports an actual failed forward save', async () => {
  state.wizard.saveIlr.mockRejectedValue(new Error('Choose a valid saved delivery'));
  const navigate = page();
  await waitFor(() => expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled());
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  await waitFor(() => expect(state.error).toHaveBeenCalledWith('Could not save Your Modules', 'Choose a valid saved delivery'));
  expect(navigate).not.toHaveBeenCalled();
});

it('does not bypass an incomplete delivery selection', () => {
  state.wizard.draft.yourModulesProposal.complete = false;
  const navigate = page();
  expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled();
  fireEvent.click(screen.getByRole('tab', { name: 'Inclusion, optional' }));
  expect(navigate).not.toHaveBeenCalled();
  expect(state.wizard.saveIlr).not.toHaveBeenCalled();
});

it('lets an already submitted learner open booking despite a stale module selection', () => {
  const layout = defaultLayout();
  layout.steps = ['introduction', 'programme-suitability', 'your-modules', 'next-steps'].map(slug => ({
    ...layout.steps.find(step => step.slug === slug)!, hidden: false, items: [],
  }));
  layout.programmeSuitability = { ...layout.programmeSuitability, enabled: true };
  state.wizard = { ...state.wizard, layout, steps: visibleSteps(layout),
    draft: { ...state.wizard.draft, yourModulesProposal: null,
      programmeModulesCompletion: { required: true, complete: false },
      programmeSuitability: { required: true, status: 'PENDING' } } };
  const navigate = vi.fn();
  const finish = vi.fn();
  const { unmount } = render(<WizardShell currentIndex={2} mode="learner" enrolmentSubmitted
    onNavigateStep={navigate} onFinish={finish} />);
  expect(screen.getByRole('tab', { name: 'What Happens Now?' })).not.toHaveAttribute('aria-disabled');
  fireEvent.click(screen.getByRole('button', { name: 'Go to What Happens Now?' }));
  expect(navigate).toHaveBeenCalledWith(3);
  expect(state.wizard.saveIlr).not.toHaveBeenCalled();
  expect(finish).not.toHaveBeenCalled();
  unmount();
  render(<WizardShell currentIndex={3} mode="learner" enrolmentSubmitted firstSessionBookable
    onNavigateStep={navigate} onFinish={finish} />);
  expect(screen.getByRole('button', { name: 'Book First Learning Session' })).toBeInTheDocument();
  expect(screen.queryByText(/Return to Programme Suitability/)).not.toBeInTheDocument();
});

it('keeps every submitted step navigable without rewriting the submitted wizard', () => {
  const layout = defaultLayout();
  layout.steps = ['introduction', 'programme-suitability', 'your-modules', 'next-steps'].map(slug => ({
    ...layout.steps.find(step => step.slug === slug)!, hidden: false, items: [],
  }));
  layout.programmeSuitability = { ...layout.programmeSuitability, enabled: true };
  state.wizard = { ...state.wizard, layout, steps: visibleSteps(layout),
    draft: { ...state.wizard.draft, programmeSuitability: { required: true, status: 'PENDING' },
      programmeModulesCompletion: { required: true, complete: false } } };
  const navigate = vi.fn();
  const finish = vi.fn();
  const { rerender } = render(<WizardShell currentIndex={0} mode="learner" enrolmentSubmitted
    onNavigateStep={navigate} onFinish={finish} />);
  for (const name of ['Welcome', 'Programme Suitability & Modules', 'Your Modules', 'What Happens Now?']) {
    expect(screen.getByRole('tab', { name })).not.toHaveAttribute('aria-disabled');
  }
  fireEvent.click(screen.getByRole('tab', { name: 'Your Modules' }));
  expect(navigate).toHaveBeenCalledWith(2);
  expect(state.wizard.saveIlr).not.toHaveBeenCalled();
  expect(finish).not.toHaveBeenCalled();
  expect(screen.queryByRole('button', { name: 'Submit & Book First Learning Session' })).not.toBeInTheDocument();
  rerender(<WizardShell currentIndex={2} mode="learner" enrolmentSubmitted
    onNavigateStep={navigate} onFinish={finish} />);
  expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled();
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  expect(navigate).toHaveBeenCalledWith(3);
  expect(state.wizard.saveIlr).not.toHaveBeenCalled();
});

it('waits for a pending Skills Radar save before a submitted learner returns to booking', async () => {
  let complete!: () => void;
  state.flushRadar = vi.fn(() => new Promise<void>(resolve => { complete = resolve; }));
  const layout = defaultLayout();
  layout.steps = ['introduction', 'skills-radar', 'next-steps'].map(slug => ({
    ...layout.steps.find(step => step.slug === slug)!, hidden: false, items: [],
  }));
  state.wizard = { ...state.wizard, layout, steps: visibleSteps(layout) };
  const navigate = vi.fn();
  render(<WizardShell currentIndex={1} mode="learner" enrolmentSubmitted
    onNavigateStep={navigate} onFinish={vi.fn()} />);
  fireEvent.click(screen.getByRole('tab', { name: 'What Happens Now?' }));
  expect(navigate).not.toHaveBeenCalled();
  expect(state.flushRadar).toHaveBeenCalledOnce();
  await act(async () => complete());
  await waitFor(() => expect(navigate).toHaveBeenCalledExactlyOnceWith(2));
});

it('submits only once on rapid clicks and offers booking after the submitted state arrives', async () => {
  const layout = defaultLayout();
  layout.steps = ['introduction', 'next-steps'].map(slug => ({
    ...layout.steps.find(step => step.slug === slug)!, hidden: false, items: [],
  }));
  state.wizard = { ...state.wizard, layout, steps: visibleSteps(layout) };
  let complete!: () => void;
  const finish = vi.fn(() => new Promise<void>(resolve => { complete = resolve; }));
  const navigate = vi.fn();
  const { rerender } = render(<WizardShell currentIndex={1} mode="learner" firstSessionBookable
    finishLabel="Submit & Book First Learning Session" onNavigateStep={navigate} onFinish={finish} />);
  const submit = await screen.findByRole('button', { name: 'Submit & Book First Learning Session' });
  await waitFor(() => expect(submit).toBeEnabled());
  fireEvent.click(submit);
  fireEvent.click(submit);
  expect(finish).toHaveBeenCalledOnce();
  await act(async () => complete());
  rerender(<WizardShell currentIndex={1} mode="learner" enrolmentSubmitted firstSessionBookable
    finishLabel="Submit & Book First Learning Session" onNavigateStep={navigate} onFinish={finish} />);
  expect(screen.getByRole('button', { name: 'Book First Learning Session' })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Submit & Book First Learning Session' })).not.toBeInTheDocument();
  expect(finish).toHaveBeenCalledOnce();
});

it('preserves the required checkpoint when entering Skills Radar forwards', async () => {
  const navigate = page(0);
  fireEvent.click(screen.getByRole('tab', { name: 'Skills Radar' }));
  expect(state.wizard.saveIlr).toHaveBeenCalledWith(expect.objectContaining({ skillsRadarCheckpoint: true }));
  await waitFor(() => expect(navigate).toHaveBeenCalledWith(1));
});

it('compares persisted values rather than object references, key order or derived service state', () => {
  const saved = { ilr: { contact: { byEmail: true } }, plr: { uln: '1234567890', records: [] },
    yourModulesProposal: { contextKey: 'valid', selections: [{ moduleId: 'm', deliveryId: 'd' }], complete: true } } as unknown as WizardDraft;
  const refreshed = { ...structuredClone(saved), inclusion: { completed: false }, programmeSuitability: { status: 'SUBMITTED' },
    yourModulesProposal: { complete: true, selections: [{ deliveryId: 'd', moduleId: 'm' }], contextKey: 'valid' } } as unknown as WizardDraft;
  expect(samePersistedWizardDraft(saved, refreshed)).toBe(true);
  refreshed.yourModulesProposal!.selections[0].deliveryId = 'new-choice';
  expect(samePersistedWizardDraft(saved, refreshed)).toBe(false);
  expect(samePersistedWizardDraft(saved, { ...saved, plr: { ...saved.plr, uln: '9999999999' } })).toBe(false);
});

it('ignores locked ILR fields only when the existing signature lock is active', () => {
  const saved = { personalDetails: { firstName: 'Original' }, ilrDetails: {}, ilr: {} } as WizardDraft;
  const refreshed = { ...saved, personalDetails: { ...saved.personalDetails, firstName: 'Changed' } };
  expect(samePersistedWizardDraft(saved, refreshed)).toBe(false);
  expect(samePersistedWizardDraft(saved, refreshed, true)).toBe(true);
});

it('does not save on a catalogue refresh but still saves changed Skills Radar answers', () => {
  const saved = { skillsRadar: { assessments: { k1: { level: 'occasionally' } }, catalogueToken: 'old', programmeKsbIds: [] } } as unknown as WizardDraft;
  const refreshed = { skillsRadar: { assessments: { k1: { level: 'occasionally' } }, catalogueToken: 'fresh', programmeKsbIds: ['k1'], configurationError: '' } } as unknown as WizardDraft;
  expect(samePersistedWizardDraft(saved, refreshed)).toBe(true);
  expect(samePersistedWizardDraft(saved, { ...refreshed, skillsRadar: { ...refreshed.skillsRadar,
    assessments: { ...refreshed.skillsRadar.assessments, k1: { ...refreshed.skillsRadar.assessments.k1, level: 'frequently' } } } })).toBe(false);
});

function pathwayPage(complete = false) {
  const layout = defaultLayout();
  layout.steps = ['introduction', 'programme-suitability', 'skills-radar', 'your-modules'].map(slug => ({
    ...(layout.steps.find(s => s.slug === slug) || { slug, label: 'Programme Suitability', builtin: true }), hidden: false, items: [],
  }));
  layout.programmeSuitability = { ...layout.programmeSuitability, enabled: true };
  state.wizard = { ...state.wizard, layout, steps: visibleSteps(layout), readOnly: false,
    draft: { plr: {}, skillsRadar: { assessments: {} }, completedContentSteps: { introduction: true },
      programmeSuitability: { status: 'SUBMITTED', selectionConfirmed: true, required: true },
      programmeModulesCompletion: { required: true, complete } },
    suitability: { state: { selectedProgramme: 'PCP_L6', programmeSource: 'catalogue' }, selectionConfirmed: true },
    preparePathwayNavigation: vi.fn().mockResolvedValue(true),
  };
  return page(1);
}

it('Next saves the current pathway before the saved-choice completeness gate', async () => {
  const navigate = pathwayPage();
  await waitFor(() => expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled());
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  await waitFor(() => expect(state.wizard.preparePathwayNavigation).toHaveBeenCalledExactlyOnceWith('skills-radar'));
  expect(state.error).not.toHaveBeenCalled();
  expect(navigate).not.toHaveBeenCalled(); // Fresh page is loaded by the pathway save.
  expect(state.wizard.saveIlr).not.toHaveBeenCalled();
});

it('failed pathway validation blocks Next without changing saved evidence', async () => {
  const navigate = pathwayPage();
  state.wizard.preparePathwayNavigation.mockRejectedValue(new Error('Choose six credits'));
  await waitFor(() => expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled());
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  await waitFor(() => expect(state.error).toHaveBeenCalledWith('Could not save pathway choices', 'Choose six credits'));
  expect(navigate).not.toHaveBeenCalled(); expect(state.wizard.saveIlr).not.toHaveBeenCalled();
});

it('keeps Back available without requiring an incomplete pathway to save', () => {
  const navigate = pathwayPage();
  fireEvent.click(screen.getByRole('button', { name: 'Back' }));
  expect(navigate).toHaveBeenCalledWith(0);
  expect(state.wizard.preparePathwayNavigation).not.toHaveBeenCalled();
});

it('continues normally for a complete unchanged saved pathway', async () => {
  const navigate = pathwayPage(true);
  state.wizard.preparePathwayNavigation.mockResolvedValue(false);
  await waitFor(() => expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled());
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  await waitFor(() => expect(navigate).toHaveBeenCalledWith(2));
  expect(state.wizard.saveIlr).toHaveBeenCalledWith({ skillsRadarCheckpoint: true });
});

it('coalesces repeated Next clicks while saving a pathway', async () => {
  pathwayPage();
  let finish!: (value: boolean) => void;
  state.wizard.preparePathwayNavigation.mockReturnValue(new Promise(resolve => { finish = resolve; }));
  await waitFor(() => expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled());
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  expect(state.wizard.preparePathwayNavigation).toHaveBeenCalledOnce();
  await act(async () => finish(true));
});

it('a changed pathway cannot jump past Skills Radar using the old completed answers', async () => {
  const navigate = pathwayPage(true);
  fireEvent.click(screen.getByRole('tab', { name: 'Your Modules' }));
  await waitFor(() => expect(state.wizard.preparePathwayNavigation).toHaveBeenCalledExactlyOnceWith('skills-radar'));
  expect(navigate).not.toHaveBeenCalled();
});
