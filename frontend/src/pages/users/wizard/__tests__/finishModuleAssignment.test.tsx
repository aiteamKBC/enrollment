import { afterAll, beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router-dom';

const mock = vi.hoisted(() => ({ update: vi.fn(), save: vi.fn(), success: vi.fn(), error: vi.fn(),
  mark: vi.fn(), firstSession: vi.fn(), gaps: [] as any[], wizard: {} as any, realValidation: false }));
vi.mock('@/components/feature/WorkspaceShell', () => ({ WorkspaceShell: ({ children }: any) => <>{children}</> }));
vi.mock('@/hooks/useToast.helpers', () => ({ useToast: () => ({ success: mock.success, error: mock.error }) }));
vi.mock('@/hooks/useMyLearner', () => ({ useMyLearner: () => ({ id: '41', kind: 'apprenticeship' }) }));
vi.mock('@/hooks/useResetWorkspaceScroll', () => ({ useResetWorkspaceScroll: () => ({ current: null }) }));
vi.mock('@/hooks/useLearnerNavGate', () => ({ syncLearnerStatus: vi.fn(), markEnrolmentSubmitted: mock.mark }));
vi.mock('@/api/enrolmentUsers', () => ({ fetchEnrolmentBoard: async () => mock.wizard.board, updateEnrolmentUser: mock.update }));
vi.mock('@/api/commercialUsers', () => ({ fetchCommercialBoard: vi.fn(), updateCommercialBoard: vi.fn() }));
vi.mock('@/api/extendedIlr', () => ({ fetchWizardBootstrap: async () => ({ board: mock.wizard.board }) }));
vi.mock('@/api/learnerCalendar', () => ({ fetchLearnerFirstSession: mock.firstSession, invalidateLearnerCalendarCache: vi.fn() }));
vi.mock('../WizardContext', () => ({ WizardProvider: ({ children }: any) => <>{children}</> }));
vi.mock('../WizardContext.helpers', () => ({ useWizard: () => mock.wizard }));
vi.mock('../WizardShell', () => ({ WizardShell: ({ onFinish, enrolmentSubmitted, finishLabel, mode, firstSessionBookable, firstSessionExternalUrl }: any) => enrolmentSubmitted
  ? firstSessionBookable && firstSessionExternalUrl
    ? <a href={firstSessionExternalUrl}>Book First Learning Session</a>
    : <button>Book First Learning Session</button>
  : <button onClick={onFinish}>{mode === 'learner' ? finishLabel : 'Finish test wizard'}</button> }));
vi.mock('../validation', async importOriginal => {
  const actual = await importOriginal<typeof import('../validation')>();
  return {
    maxReachableStep: (...args: Parameters<typeof actual.maxReachableStep>) => mock.realValidation ? actual.maxReachableStep(...args) : 0,
    missingAcrossWizard: (...args: Parameters<typeof actual.missingAcrossWizard>) => mock.realValidation ? actual.missingAcrossWizard(...args) : mock.gaps,
  };
});

import WizardPage from '../WizardPage';
import LearnerOnboardingPage from '@/pages/learner/onboarding/page';
import { defaultLayout } from '../layout/resolve';

beforeEach(() => {
  vi.stubGlobal('AppIcon', () => null);
  vi.clearAllMocks(); mock.gaps = []; mock.realValidation = false;
  mock.save.mockResolvedValue(undefined); mock.update.mockResolvedValue({ programme: { onboardingStatus: 'Submitted' } });
  mock.firstSession.mockResolvedValue({ skillsCoach: { name: 'Coach', email: 'coach@example.test' }, canBook: true, booked: false, access: 'book' });
  mock.wizard = { userId: '41', isCommercial: false, ready: true, saveIlr: mock.save,
    steps: [{ slug: 'next-steps', label: 'What Happens Now?' }], layout: {},
    board: { user: { name: 'Synthetic Learner' }, programme: { status: 'Onboarding' } },
    draft: { personalDetails: { firstName: 'Synthetic', lastName: 'Learner', email: '', phone: '' } } };
});
afterAll(() => vi.unstubAllGlobals());

function open(mode: 'learner' | 'staff') {
  render(<RouterProvider router={createMemoryRouter([
    { path: '/learner/onboarding/reviews', element: <p>Left wizard</p> },
    { path: '/learner/onboarding/:stepSlug', element: <LearnerOnboardingPage /> },
    { path: '/users/:userId/wizard/:stepSlug', element: <WizardPage /> },
    { path: '*', element: <p>Left wizard</p> },
  ], { initialEntries: [mode === 'learner' ? '/learner/onboarding/next-steps' : '/users/41/wizard/next-steps'] })} />);
}

it.each(['learner', 'staff'] as const)('requests module assignment only on %s Finish after saving the draft', async mode => {
  open(mode);
  const finish = await screen.findByRole('button', { name: mode === 'learner' ? 'Submit & Book First Learning Session' : 'Finish test wizard' });
  expect(mock.update).not.toHaveBeenCalled();
  fireEvent.click(finish);
  await waitFor(() => expect(mock.update).toHaveBeenCalledWith('41', expect.objectContaining({
    onboardingStatus: mode === 'learner' ? 'Submitted' : 'Completed', assignHomeCohortModules: true,
  })));
  expect(mock.save.mock.invocationCallOrder[0]).toBeLessThan(mock.update.mock.invocationCallOrder[0]);
  expect(mock.update.mock.calls[0][1]).not.toHaveProperty('group');
  expect(mock.update.mock.calls[0][1]).not.toHaveProperty('learningPlan');
  if (mode === 'learner') {
    expect(await screen.findByRole('button', { name: 'Book First Learning Session' })).toBeInTheDocument();
    expect(screen.queryByText('Left wizard')).not.toBeInTheDocument();
  } else {
    await screen.findByText('Left wizard');
  }
});

it('keeps full wizard completion validation before sending a module assignment request', async () => {
  mock.gaps = [{ stepIndex: 0, label: 'A saved answer' }];
  open('learner');
  fireEvent.click(await screen.findByRole('button', { name: 'Submit & Book First Learning Session' }));
  expect(mock.update).not.toHaveBeenCalled(); expect(mock.save).not.toHaveBeenCalled();
  expect(mock.error).toHaveBeenCalledWith('Your enrolment isn’t complete', expect.any(String));
});

it('does not acknowledge completion when assignment fails on the server', async () => {
  mock.update.mockRejectedValueOnce(new Error('Home-cohort modules unavailable'));
  open('learner');
  fireEvent.click(await screen.findByRole('button', { name: 'Submit & Book First Learning Session' }));
  await waitFor(() => expect(mock.error).toHaveBeenCalledWith('Could not submit your enrolment', 'Home-cohort modules unavailable'));
  expect(mock.mark).not.toHaveBeenCalled(); expect(mock.success).not.toHaveBeenCalled();
  expect(mock.save).not.toHaveBeenCalledWith(expect.objectContaining({ submitted: true }));
  expect(screen.queryByText('Left wizard')).not.toBeInTheDocument();
});

it('submits once on a double click and reveals booking only after Submitted is confirmed', async () => {
  let release!: (board: unknown) => void;
  mock.update.mockImplementationOnce(() => new Promise(resolve => { release = resolve; }));
  open('learner');
  const submit = await screen.findByRole('button', { name: 'Submit & Book First Learning Session' });
  fireEvent.click(submit); fireEvent.click(submit);
  await waitFor(() => expect(mock.update).toHaveBeenCalledTimes(1));
  expect(screen.queryByRole('button', { name: 'Book First Learning Session' })).not.toBeInTheDocument();
  release({ programme: { onboardingStatus: 'Submitted' } });
  expect(await screen.findByRole('button', { name: 'Book First Learning Session' })).toBeInTheDocument();
  expect(mock.mark).toHaveBeenCalledTimes(1);
  expect(mock.update).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('button', { name: 'Book First Learning Session' }));
  expect(mock.update).toHaveBeenCalledTimes(1);
});

it('uses the assigned coach link only after authoritative submission', async () => {
  mock.firstSession.mockResolvedValueOnce({ skillsCoach: { name: 'Coach' }, canBook: false, booked: false, access: 'enrolling' })
    .mockResolvedValueOnce({ skillsCoach: { name: 'Coach' }, canBook: true, booked: false, access: 'book',
      externalBookingUrl: 'https://outlook.office.com/book/assigned-coach' });
  open('learner');
  await waitFor(() => expect(mock.firstSession).toHaveBeenCalledTimes(1));
  expect(screen.queryByRole('link', { name: 'Book First Learning Session' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Submit & Book First Learning Session' }));
  expect(await screen.findByRole('link', { name: 'Book First Learning Session' })).toHaveAttribute('href', 'https://outlook.office.com/book/assigned-coach');
  expect(mock.update).toHaveBeenCalledTimes(1);
});

it('keeps Submit available after a failed attempt and never opens booking early', async () => {
  mock.update.mockRejectedValueOnce(new Error('Submission unavailable'));
  open('learner');
  fireEvent.click(await screen.findByRole('button', { name: 'Submit & Book First Learning Session' }));
  await waitFor(() => expect(mock.error).toHaveBeenCalledWith('Could not submit your enrolment', 'Submission unavailable'));
  expect(screen.queryByRole('button', { name: 'Book First Learning Session' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Submit & Book First Learning Session' }));
  expect(await screen.findByRole('button', { name: 'Book First Learning Session' })).toBeInTheDocument();
  expect(mock.update).toHaveBeenCalledTimes(2);
  expect(mock.mark).toHaveBeenCalledTimes(1);
});

it('requires an authoritative Submitted response before switching to booking', async () => {
  mock.update.mockResolvedValueOnce({ programme: { onboardingStatus: 'Not started' } });
  open('learner');
  fireEvent.click(await screen.findByRole('button', { name: 'Submit & Book First Learning Session' }));
  await waitFor(() => expect(mock.error).toHaveBeenCalledWith('Could not submit your enrolment', expect.stringContaining('did not confirm Submitted')));
  expect(mock.mark).not.toHaveBeenCalled();
  expect(screen.queryByRole('button', { name: 'Book First Learning Session' })).not.toBeInTheDocument();
});

it.each([false, undefined])('submits with deferred Inclusion (%s) using the real shared validation', async completed => {
  mock.realValidation = true;
  const layout = defaultLayout();
  layout.steps = layout.steps.filter(step => ['inclusion', 'next-steps'].includes(step.slug));
  mock.wizard.layout = layout;
  mock.wizard.steps = layout.steps;
  mock.wizard.draft.completedContentSteps = { 'next-steps': true };
  mock.wizard.draft.inclusion = completed === undefined ? undefined : { applicable: true, completed, respondedAt: null };
  const originalInclusion = structuredClone(mock.wizard.draft.inclusion);
  open('learner');
  fireEvent.click(await screen.findByRole('button', { name: 'Submit & Book First Learning Session' }));
  await waitFor(() => expect(mock.update).toHaveBeenCalledWith('41', {
    onboardingStatus: 'Submitted', assignHomeCohortModules: true,
  }));
  expect(mock.save).toHaveBeenLastCalledWith({ submitted: true });
  expect(mock.error).not.toHaveBeenCalled();
  expect(mock.wizard.draft.inclusion).toEqual(originalInclusion);
  expect(await screen.findByRole('button', { name: 'Book First Learning Session' })).toBeInTheDocument();
  expect(screen.queryByText('Left wizard')).not.toBeInTheDocument();
});
