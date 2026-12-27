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
  expect(screen.getByText('Tell us about your support needs.')).toBeInTheDocument();
  expect(screen.queryByText('Complete the inclusion assessment, then check again before finishing enrolment.')).not.toBeInTheDocument();
  expect(document.querySelector('[aria-invalid="true"]')).toBeNull();
  if (error) {
    expect(screen.getByText('We cannot check your assessment status right now. You can continue your enrolment and check again later.')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  }
  expect(screen.getByRole('link', { name: 'Start inclusion assessment' })).toHaveAttribute('href', 'https://safeguarding.example.test/');
  fireEvent.click(screen.getByRole('button', { name: 'Check assessment status' }));
  expect(fixture.refresh).toHaveBeenCalledOnce();
  expect(fixture.wizard.draft.inclusion.completed).toBe(false);
});

it('still displays verified external completion when it is received', () => {
  fixture.wizard.draft.inclusion = { applicable: true, completed: true, respondedAt: '2026-12-15T10:00:00Z' };
  render(<Inclusion />);
  expect(screen.getByText('Assessment received')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: "I'll do this later" })).not.toBeInTheDocument();
  expect(screen.queryByRole('link', { name: 'Start inclusion assessment' })).not.toBeInTheDocument();
});

it('skips through the normal Next path without changing the Inclusion status', async () => {
  const layout = defaultLayout();
  layout.steps = layout.steps.filter(step => ['inclusion', 'next-steps'].includes(step.slug));
  const onNavigateStep = vi.fn();
  fixture.wizard = { ...fixture.wizard, ready: true, hydrated: true, layoutReady: true, layout,
    steps: layout.steps, isCommercial: false, setSection: vi.fn(), saveIlr: vi.fn().mockResolvedValue(undefined),
    board: { programme: { name: '', cohort: '' } }, stepLeaveMessage: () => null,
    draft: { ...fixture.wizard.draft, completedContentSteps: {} } };
  render(<WizardShell currentIndex={0} mode="learner" onNavigateStep={onNavigateStep} onFinish={vi.fn()} />);
  await waitFor(() => expect(screen.getByRole('button', { name: "I'll do this later" })).toBeEnabled());
  fireEvent.click(screen.getByRole('button', { name: "I'll do this later" }));
  await waitFor(() => expect(onNavigateStep).toHaveBeenCalledWith(1));
  expect(fixture.wizard.saveIlr).toHaveBeenCalledWith(expect.objectContaining({ completedStep: undefined }));
  expect(fixture.wizard.draft.inclusion.completed).toBe(false);
  expect(within(screen.getByRole('tab', { name: 'Inclusion, optional' })).getByText('Not completed')).toBeInTheDocument();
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
  const shell = <WizardShell currentIndex={1} mode="learner" onNavigateStep={vi.fn()} onFinish={onFinish} finishLabel="Submit & Book First Learning Session" />;
  const { rerender } = render(shell);
  await waitFor(() => expect(setSection).toHaveBeenCalledWith('completedContentSteps', { 'next-steps': true }));
  rerender(<WizardShell {...shell.props} />);
  await waitFor(() => expect(screen.getByRole('button', { name: 'Submit & Book First Learning Session' })).toBeEnabled(), { timeout: 5000 });
  expect(within(screen.getByRole('tab', { name: 'Inclusion, optional' })).queryByText('Complete')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Submit & Book First Learning Session' }));
  await waitFor(() => expect(onFinish).toHaveBeenCalledOnce());
  expect(fixture.wizard.draft.inclusion.completed).toBe(false);
});

it('replaces Submit with a booking action after authoritative submission', async () => {
  const layout = defaultLayout();
  layout.steps = layout.steps.filter(step => step.slug === 'next-steps');
  fixture.wizard = { ...fixture.wizard, ready: true, hydrated: true, layoutReady: true, layout,
    steps: layout.steps, isCommercial: false, setSection: vi.fn(), saveIlr: vi.fn(),
    board: { programme: { name: '', cohort: '' } }, stepLeaveMessage: () => null,
    draft: { ...fixture.wizard.draft, completedContentSteps: { 'next-steps': true } } };
  const onFinish = vi.fn();
  render(<WizardShell currentIndex={0} mode="learner" onNavigateStep={vi.fn()} onFinish={onFinish}
    enrolmentSubmitted firstSessionBookable />);
  expect(await screen.findByRole('button', { name: 'Book First Learning Session' })).toBeEnabled();
  expect(screen.queryByRole('button', { name: 'Submit enrolment' })).not.toBeInTheDocument();
  expect(onFinish).not.toHaveBeenCalled();
});

it('keeps the submitted booking action inside the onboarding step', async () => {
  const layout = defaultLayout();
  layout.steps = layout.steps.filter(step => step.slug === 'next-steps');
  fixture.wizard = { ...fixture.wizard, ready: true, hydrated: true, layoutReady: true, layout,
    steps: layout.steps, isCommercial: false, setSection: vi.fn(), saveIlr: vi.fn(),
    board: { programme: { name: '', cohort: '' } }, stepLeaveMessage: () => null,
    draft: { ...fixture.wizard.draft, completedContentSteps: { 'next-steps': true } } };
  render(<WizardShell currentIndex={0} mode="learner" onNavigateStep={vi.fn()} onFinish={vi.fn()}
    enrolmentSubmitted firstSessionBookable />);
  const book = await screen.findByRole('button', { name: 'Book First Learning Session' });
  expect(book).toBeEnabled();
  expect(screen.queryByRole('link', { name: 'Book First Learning Session' })).not.toBeInTheDocument();
  const bookingSection = document.createElement('section');
  bookingSection.id = 'first-session-booking';
  bookingSection.scrollIntoView = vi.fn();
  document.body.appendChild(bookingSection);
  fireEvent.click(book);
  expect(bookingSection.scrollIntoView).toHaveBeenCalledWith({ behavior: 'smooth', block: 'start' });
  bookingSection.remove();
  expect(screen.queryByRole('button', { name: 'Submit enrolment' })).not.toBeInTheDocument();
});

it('labels the bottom action for pending and confirmed Microsoft bookings', async () => {
  const layout = defaultLayout();
  layout.steps = layout.steps.filter(step => step.slug === 'next-steps');
  fixture.wizard = { ...fixture.wizard, ready: true, hydrated: true, layoutReady: true, layout,
    steps: layout.steps, isCommercial: false, setSection: vi.fn(), saveIlr: vi.fn(),
    board: { programme: { name: '', cohort: '' } }, stepLeaveMessage: () => null,
    draft: { ...fixture.wizard.draft, completedContentSteps: { 'next-steps': true } } };
  const props = { currentIndex: 0, mode: 'learner' as const, onNavigateStep: vi.fn(), onFinish: vi.fn() };
  const { rerender } = render(<WizardShell {...props} enrolmentSubmitted firstSessionBookable
    firstSessionBookingStatus="pending" />);
  expect(await screen.findByRole('button', { name: 'Checking your booking…' })).toBeEnabled();
  expect(screen.queryByRole('button', { name: 'Book First Learning Session' })).not.toBeInTheDocument();
  rerender(<WizardShell {...props} enrolmentSubmitted firstSessionBooked
    firstSessionBookingStatus="confirmed" />);
  expect(screen.getByRole('button', { name: 'Booking confirmed' })).toBeEnabled();
  expect(screen.queryByRole('button', { name: 'Book First Learning Session' })).not.toBeInTheDocument();
});

it('does not invoke Finish twice while the submission request is pending', async () => {
  const layout = defaultLayout();
  layout.steps = layout.steps.filter(step => step.slug === 'next-steps');
  fixture.wizard = { ...fixture.wizard, ready: true, hydrated: true, layoutReady: true, layout,
    steps: layout.steps, isCommercial: false, setSection: vi.fn(), saveIlr: vi.fn(),
    board: { programme: { name: '', cohort: '' } }, stepLeaveMessage: () => null,
    draft: { ...fixture.wizard.draft, completedContentSteps: { 'next-steps': true } } };
  let release!: () => void;
  const onFinish = vi.fn(() => new Promise<void>(resolve => { release = resolve; }));
  render(<WizardShell currentIndex={0} mode="learner" onNavigateStep={vi.fn()} onFinish={onFinish}
    finishLabel="Submit & Book First Learning Session" />);
  const submit = await screen.findByRole('button', { name: 'Submit & Book First Learning Session' });
  await waitFor(() => expect(submit).toBeEnabled());
  fireEvent.click(submit); fireEvent.click(submit);
  expect(onFinish).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole('button', { name: 'Book First Learning Session' })).not.toBeInTheDocument();
  release();
  await waitFor(() => expect(submit).toBeEnabled());
});
