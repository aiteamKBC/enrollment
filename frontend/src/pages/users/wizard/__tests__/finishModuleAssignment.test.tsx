import { afterAll, beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router-dom';

const mock = vi.hoisted(() => ({ update: vi.fn(), save: vi.fn(), success: vi.fn(), error: vi.fn(),
  mark: vi.fn(), gaps: [] as any[], wizard: {} as any }));
vi.mock('@/components/feature/WorkspaceShell', () => ({ WorkspaceShell: ({ children }: any) => <>{children}</> }));
vi.mock('@/hooks/useToast.helpers', () => ({ useToast: () => ({ success: mock.success, error: mock.error }) }));
vi.mock('@/hooks/useMyLearner', () => ({ useMyLearner: () => ({ id: '41', kind: 'apprenticeship' }) }));
vi.mock('@/hooks/useResetWorkspaceScroll', () => ({ useResetWorkspaceScroll: () => ({ current: null }) }));
vi.mock('@/hooks/useLearnerNavGate', () => ({ syncLearnerStatus: vi.fn(), markEnrolmentSubmitted: mock.mark }));
vi.mock('@/api/enrolmentUsers', () => ({ fetchEnrolmentBoard: async () => mock.wizard.board, updateEnrolmentUser: mock.update }));
vi.mock('@/api/commercialUsers', () => ({ fetchCommercialBoard: vi.fn(), updateCommercialBoard: vi.fn() }));
vi.mock('@/api/extendedIlr', () => ({ fetchWizardBootstrap: async () => ({ board: mock.wizard.board }) }));
vi.mock('../WizardContext', () => ({ WizardProvider: ({ children }: any) => <>{children}</> }));
vi.mock('../WizardContext.helpers', () => ({ useWizard: () => mock.wizard }));
vi.mock('../WizardShell', () => ({ WizardShell: ({ onFinish }: any) => <button onClick={onFinish}>Finish test wizard</button> }));
vi.mock('../validation', () => ({ maxReachableStep: () => 0, missingAcrossWizard: () => mock.gaps }));

import WizardPage from '../WizardPage';
import LearnerOnboardingPage from '@/pages/learner/onboarding/page';

beforeEach(() => {
  vi.stubGlobal('AppIcon', () => null);
  vi.clearAllMocks(); mock.gaps = [];
  mock.save.mockResolvedValue(undefined); mock.update.mockResolvedValue({});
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
  const finish = await screen.findByRole('button', { name: 'Finish test wizard' });
  expect(mock.update).not.toHaveBeenCalled();
  fireEvent.click(finish);
  await waitFor(() => expect(mock.update).toHaveBeenCalledWith('41', expect.objectContaining({
    onboardingStatus: mode === 'learner' ? 'Submitted' : 'Completed', assignHomeCohortModules: true,
  })));
  expect(mock.save.mock.invocationCallOrder[0]).toBeLessThan(mock.update.mock.invocationCallOrder[0]);
  expect(mock.update.mock.calls[0][1]).not.toHaveProperty('group');
  expect(mock.update.mock.calls[0][1]).not.toHaveProperty('learningPlan');
  await screen.findByText('Left wizard');
});

it('keeps full wizard completion validation before sending a module assignment request', async () => {
  mock.gaps = [{ stepIndex: 0, label: 'A saved answer' }];
  open('learner');
  fireEvent.click(await screen.findByRole('button', { name: 'Finish test wizard' }));
  expect(mock.update).not.toHaveBeenCalled(); expect(mock.save).not.toHaveBeenCalled();
  expect(mock.error).toHaveBeenCalledWith('Your enrolment isn’t complete', expect.any(String));
});

it('does not acknowledge completion when assignment fails on the server', async () => {
  mock.update.mockRejectedValueOnce(new Error('Home-cohort modules unavailable'));
  open('learner');
  fireEvent.click(await screen.findByRole('button', { name: 'Finish test wizard' }));
  await waitFor(() => expect(mock.error).toHaveBeenCalledWith('Could not submit your enrolment', 'Home-cohort modules unavailable'));
  expect(mock.mark).not.toHaveBeenCalled(); expect(mock.success).not.toHaveBeenCalled();
  expect(mock.save).not.toHaveBeenCalledWith(expect.objectContaining({ submitted: true }));
  expect(screen.queryByText('Left wizard')).not.toBeInTheDocument();
});
