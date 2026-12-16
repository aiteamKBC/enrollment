import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { StepErrorsContext } from '../stepErrors.helpers';
import Inclusion from '../steps/Inclusion';
import { WizardShell } from '../WizardShell';
import { defaultLayout } from '../layout/resolve';

const fixture = vi.hoisted(() => ({ wizard: {} as any, refresh: vi.fn() }));
vi.mock('../WizardContext.helpers', () => ({ useWizard: () => fixture.wizard }));
vi.mock('@/hooks/useToast.helpers', () => ({ useToast: () => ({ success: vi.fn(), error: vi.fn() }) }));
vi.mock('@/api/wizardInclusion', () => ({ SAFEGUARDING_URL: 'https://safeguarding.example.test/' }));
vi.mock('../layout/textsContext', () => ({ useText: () => (key: string) => ({
  'block.inclusion.title': 'Inclusion', 'block.inclusion.body': 'Tell us about your support needs.',
  'block.inclusion.start': 'Start inclusion assessment', 'block.inclusion.done': 'Assessment received',
} as Record<string, string>)[key] ?? key }));

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal('AppIcon', () => null);
  fixture.wizard = { readOnly: false, draft: { inclusion: { applicable: true, completed: false, respondedAt: null } },
    inclusionCheck: { checking: false, error: null, refresh: fixture.refresh } };
});

afterEach(() => vi.unstubAllGlobals());

it.each([null, 'We could not check the inclusion assessment just now.'])('keeps deferred Inclusion non-blocking with status error %s', error => {
  fixture.wizard.inclusionCheck.error = error;
  render(<StepErrorsContext.Provider value={{ show: true, missing: [], attempt: 1 }}><Inclusion /></StepErrorsContext.Provider>);
  expect(screen.getByText('You can submit your enrolment without completing the inclusion assessment.')).toBeInTheDocument();
  expect(screen.queryByText('Complete the inclusion assessment, then check again before finishing enrolment.')).not.toBeInTheDocument();
  expect(document.querySelector('[aria-invalid="true"]')).toBeNull();
  if (error) expect(screen.getByText(error)).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Start inclusion assessment' })).toHaveAttribute('href', 'https://safeguarding.example.test/');
  fireEvent.click(screen.getByRole('button', { name: 'I have finished — check again' }));
  expect(fixture.refresh).toHaveBeenCalledOnce();
  expect(fixture.wizard.draft.inclusion.completed).toBe(false);
});

it('still displays verified external completion when it is received', () => {
  fixture.wizard.draft.inclusion = { applicable: true, completed: true, respondedAt: '2026-12-15T10:00:00Z' };
  render(<Inclusion />);
  expect(screen.getByText('Assessment received')).toBeInTheDocument();
  expect(screen.queryByText('You can submit your enrolment without completing the inclusion assessment.')).not.toBeInTheDocument();
  expect(screen.queryByRole('link', { name: 'Start inclusion assessment' })).not.toBeInTheDocument();
});

it('records the final page review and allows Submit while the Inclusion rail stays incomplete', async () => {
  const layout = defaultLayout();
  layout.steps = layout.steps.filter(step => ['inclusion', 'next-steps'].includes(step.slug));
  const setSection = vi.fn((key: string, value: unknown) => {
    fixture.wizard = { ...fixture.wizard, draft: { ...fixture.wizard.draft, [key]: value } };
  });
  fixture.wizard = { ...fixture.wizard, ready: true, hydrated: true, layoutReady: true, layout,
    steps: layout.steps, isCommercial: false, setSection, saveIlr: vi.fn(),
    board: { programme: { name: '', cohort: '' } }, stepLeaveMessage: () => null,
    draft: { ...fixture.wizard.draft, completedContentSteps: {} } };
  const onFinish = vi.fn(async () => {});
  const shell = <WizardShell currentIndex={1} mode="learner" onNavigateStep={vi.fn()} onFinish={onFinish} finishLabel="Submit enrolment" />;
  const { rerender } = render(shell);
  await waitFor(() => expect(setSection).toHaveBeenCalledWith('completedContentSteps', { 'next-steps': true }));
  rerender(<WizardShell {...shell.props} />);
  await waitFor(() => expect(screen.getByRole('button', { name: 'Submit enrolment' })).toBeEnabled(), { timeout: 5000 });
  expect(within(screen.getByRole('tab', { name: 'Inclusion' })).queryByText('Complete')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Submit enrolment' }));
  await waitFor(() => expect(onFinish).toHaveBeenCalledOnce());
  expect(fixture.wizard.draft.inclusion.completed).toBe(false);
});
