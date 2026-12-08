import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { clearAllCachedResources } from '@/api/cachedRequest';
import type { WizardContextValue } from '../WizardContext.helpers';

const wizard = vi.hoisted(() => ({
  userId: '1601', isCommercial: false,
  board: undefined as WizardContextValue['board'] | undefined,
  onFunctionalSkillsStatusSaved: undefined as WizardContextValue['onFunctionalSkillsStatusSaved'],
}));

const { fetchInitialAssessments, autoLoginBksbAccount, launchInitialAssessment } = vi.hoisted(() => ({
  fetchInitialAssessments: vi.fn(),
  autoLoginBksbAccount: vi.fn(),
  launchInitialAssessment: vi.fn(),
}));

vi.mock('@/api/bksb', () => ({
  fetchInitialAssessments,
  autoLoginBksbAccount,
  launchInitialAssessment,
}));
vi.mock('../WizardContext.helpers', () => ({
  useWizard: () => wizard,
}));
vi.mock('@/api/evidence', () => ({ fetchEvidence: vi.fn(async () => []) }));
vi.mock('../layout/textsContext', () => ({
  useText: () => (key: string) => ({
    'block.initialAssessments.title': 'Initial Assessments',
    'block.initialAssessments.what': 'What is an Initial Assessment?',
    'block.initialAssessments.whatBody': 'Assessment information',
    'block.initialAssessments.why': 'Why Is This Important?',
    'block.initialAssessments.whyBody': 'Results information',
    'block.initialAssessments.completing': 'Completing Your Initial Assessment',
    'block.initialAssessments.completingBody': 'BKSB information',
  }[key] || key),
}));

import InitialAssessments from '../steps/InitialAssessments';
import { LearnerEnrolmentVisualContext } from '@/features/learner-enrolment/enrolmentPresentation';

function response() {
  return {
    enabled: true,
    assessments: [
      { subject: 'english', status: 'error', error: 'BKSB returned HTTP 404.', directLaunchEnabled: false },
      { subject: 'maths', status: 'not_started', directLaunchEnabled: true },
    ],
  };
}

describe.each([false, true])('Initial Assessments Auto-login fallback (learner visuals: %s)', learner => {
  const renderStep = () => render(<LearnerEnrolmentVisualContext.Provider value={learner}><InitialAssessments /></LearnerEnrolmentVisualContext.Provider>);
  it('keeps the unavailable warning, both retry actions and incomplete states', async () => {
    fetchInitialAssessments.mockResolvedValueOnce({ enabled: false, assessments: [
      { subject: 'english', status: 'error', error: 'BKSB is unavailable.' },
      { subject: 'maths', status: 'error', error: 'BKSB is unavailable.' },
    ] });
    renderStep();
    expect(await screen.findByRole('alert')).toHaveTextContent('BKSB is currently unavailable. You can continue onboarding and try again later.');
    expect(screen.getAllByText('Error / Unavailable')).toHaveLength(2);
    expect(screen.getByRole('button', { name: 'Retry English Assessment' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Retry Maths Assessment' })).toBeEnabled();
    expect(screen.queryByText('Completed')).not.toBeInTheDocument();
  });
  beforeEach(() => {
    clearAllCachedResources();
    vi.clearAllMocks();
    wizard.board = undefined;
    wizard.onFunctionalSkillsStatusSaved = undefined;
    fetchInitialAssessments.mockResolvedValue(response());
    vi.spyOn(window, 'open').mockReturnValue({
      closed: false,
      opener: null,
      close: vi.fn(),
      location: { replace: vi.fn(), href: '' },
    } as unknown as Window);
  });

  it('shows the account action and keeps ENG_NEW direct launch hidden', async () => {
    renderStep();
    expect(await screen.findByRole('button', { name: 'Start English Assessment' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Open BKSB Account' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Start Maths Assessment' })).toBeInTheDocument();
    expect(screen.getByText('Open BKSB to access your English course and complete your Initial Assessment.')).toBeInTheDocument();
    expect(screen.getByText('Open BKSB to access your Maths course and complete your Initial Assessment.')).toBeInTheDocument();
    expect(screen.queryByText(/BKSB access:/)).not.toBeInTheDocument();
  });

  it('shows completed evidence while blocking new BKSB access after exception revocation', async () => {
    fetchInitialAssessments.mockResolvedValueOnce({ enabled: true, assessments: [
      { subject: 'english', status: 'completed', result: 'Fictional Level 2', level: 'Level 2', contractLaunchAllowed: false },
      { subject: 'maths', status: 'not_started', contractLaunchAllowed: false },
    ] });
    renderStep();
    expect(await screen.findByText('Level 2')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Contract required for new access' })).toHaveLength(2);
    expect(screen.getAllByRole('button', { name: 'Contract required for new access' })[0]).toBeDisabled();
    expect(autoLoginBksbAccount).not.toHaveBeenCalled();
  });

  it('navigates the reserved tab on a successful Auto-login response', async () => {
    const tab = { closed: false, opener: null, close: vi.fn(), location: { replace: vi.fn(), href: '' } };
    vi.mocked(window.open).mockReturnValue(tab as unknown as Window);
    autoLoginBksbAccount.mockResolvedValue({ url: 'https://login.example.test/one-time', expiresAt: 'soon' });
    renderStep();
    fireEvent.click(await screen.findByRole('button', { name: 'Start English Assessment' }));
    await waitFor(() => expect(autoLoginBksbAccount).toHaveBeenCalledWith('apprenticeship', '1601', 'english'));
    expect(tab.location.replace).toHaveBeenCalledWith('https://login.example.test/one-time');
    expect(tab.close).not.toHaveBeenCalled();
  });

  it('shows an opening placeholder instead of a blank about:blank tab', async () => {
    let resolveLogin!: (value: { url: string; expiresAt: string }) => void;
    const pendingLogin = new Promise<{ url: string; expiresAt: string }>((resolve) => {
      resolveLogin = resolve;
    });
    const tab = {
      closed: false,
      opener: null,
      close: vi.fn(),
      document: { title: '', body: { innerHTML: '' } },
      location: { replace: vi.fn(), href: '' },
    };
    vi.mocked(window.open).mockReturnValue(tab as unknown as Window);
    autoLoginBksbAccount.mockReturnValue(pendingLogin);
    renderStep();
    fireEvent.click(await screen.findByRole('button', { name: 'Start English Assessment' }));
    await waitFor(() => {
      expect(tab.document.title).toBe('Opening BKSB');
      expect(tab.document.body.innerHTML).toContain('Opening BKSB');
    });
    resolveLogin({ url: 'https://login.example.test/one-time', expiresAt: 'soon' });
    await waitFor(() => expect(tab.location.replace).toHaveBeenCalled());
  });

  it('closes the reserved tab when Auto-login fails', async () => {
    const tab = { closed: false, opener: null, close: vi.fn(), location: { replace: vi.fn(), href: '' } };
    vi.mocked(window.open).mockReturnValue(tab as unknown as Window);
    autoLoginBksbAccount.mockRejectedValue(new Error('BKSB is temporarily unavailable.'));
    renderStep();
    fireEvent.click(await screen.findByRole('button', { name: 'Start English Assessment' }));
    await waitFor(() => expect(tab.close).toHaveBeenCalled());
    expect(screen.getByRole('alert')).toHaveTextContent('BKSB is temporarily unavailable.');
  });

  it('keeps an unstarted assessment as Start even when the BKSB account is ready', async () => {
    fetchInitialAssessments.mockResolvedValueOnce({
      enabled: true,
      assessments: [
        { subject: 'english', status: 'not_started', bksbAccountReady: true, accessStatus: 'ready', directLaunchEnabled: false },
        { subject: 'maths', status: 'not_started', directLaunchEnabled: true },
      ],
    });
    renderStep();
    expect(await screen.findByRole('button', { name: 'Start English Assessment' })).toBeInTheDocument();
    expect(screen.queryByText('Completed')).not.toBeInTheDocument();
  });

  it('opens an unstarted Maths assessment through Auto-login with the Maths subject', async () => {
    autoLoginBksbAccount.mockResolvedValue({ url: 'https://login.example.test/maths', expiresAt: 'soon' });
    renderStep();
    fireEvent.click(await screen.findByRole('button', { name: 'Start Maths Assessment' }));
    await waitFor(() => expect(autoLoginBksbAccount).toHaveBeenCalledWith('apprenticeship', '1601', 'maths'));
    expect(launchInitialAssessment).not.toHaveBeenCalled();
  });

  it('shows Continue for an in-progress assessment', async () => {
    fetchInitialAssessments.mockResolvedValueOnce({
      enabled: true,
      assessments: [
        { subject: 'english', status: 'in_progress', bksbAccountReady: true, accessStatus: 'ready', directLaunchEnabled: false },
        { subject: 'maths', status: 'not_started', directLaunchEnabled: true },
      ],
    });
    renderStep();
    expect(await screen.findByRole('button', { name: 'Continue English Assessment' })).toBeInTheDocument();
  });

  it('shows Review and only a verified categorical level for a completed assessment', async () => {
    fetchInitialAssessments.mockResolvedValueOnce({
      enabled: true,
      assessments: [
        { subject: 'english', status: 'completed', result: '2.6', level: 'Level 2', assessmentDate: '2026-11-01T10:00:00Z', bksbAccountReady: true, accessStatus: 'ready', directLaunchEnabled: false },
        { subject: 'maths', status: 'not_started', directLaunchEnabled: true },
      ],
    });
    autoLoginBksbAccount.mockResolvedValue({ url: 'https://login.example.test/review', expiresAt: 'soon' });
    renderStep();
    expect(await screen.findByRole('button', { name: 'Review English Assessment' })).toBeInTheDocument();
    expect(screen.getByText('Review your completed assessment results and access your English course in BKSB.')).toBeInTheDocument();
    expect(screen.getByText('Level 2')).toBeInTheDocument();
    expect(screen.queryByText('2.6')).not.toBeInTheDocument();
    expect(screen.queryByText('Result')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Review English Assessment' })).toHaveClass('primary-action');
    fireEvent.click(screen.getByRole('button', { name: 'Review English Assessment' }));
    await waitFor(() => expect(autoLoginBksbAccount).toHaveBeenCalledWith('apprenticeship', '1601', 'english'));
    expect(screen.queryByRole('button', { name: 'Continue English Assessment' })).not.toBeInTheDocument();
  });

  it('uses dashboard Auto-login for a completed Maths review instead of starting another attempt', async () => {
    fetchInitialAssessments.mockResolvedValueOnce({
      enabled: true,
      assessments: [
        { subject: 'english', status: 'not_started', directLaunchEnabled: false },
        { subject: 'maths', status: 'completed', level: 'Entry 3', bksbAccountReady: true, accessStatus: 'ready', directLaunchEnabled: true },
      ],
    });
    autoLoginBksbAccount.mockResolvedValue({ url: 'https://login.example.test/review', expiresAt: 'soon' });
    renderStep();
    fireEvent.click(await screen.findByRole('button', { name: 'Review Maths Assessment' }));
    expect(screen.getByText('Review your completed assessment results and access your Maths course in BKSB.')).toBeInTheDocument();
    await waitFor(() => expect(autoLoginBksbAccount).toHaveBeenCalledWith('apprenticeship', '1601', 'maths'));
    expect(launchInitialAssessment).not.toHaveBeenCalled();
  });

  it('does not classify an unrecognised provider measurement', async () => {
    fetchInitialAssessments.mockResolvedValueOnce({
      enabled: true,
      assessments: [
        { subject: 'english', status: 'completed', result: '2.6', level: '2.6', bksbAccountReady: true, accessStatus: 'ready', directLaunchEnabled: false },
        { subject: 'maths', status: 'not_started', directLaunchEnabled: true },
      ],
    });
    renderStep();
    expect(await screen.findByText('Level pending verification')).toBeInTheDocument();
    expect(screen.queryByText('2.6')).not.toBeInTheDocument();
  });

  it('does not present the legacy English deep-link 404 as an assessment failure', async () => {
    renderStep();
    expect(await screen.findAllByText('Not Started')).toHaveLength(2);
    expect(screen.getByText('Open BKSB to access your English course and complete your Initial Assessment.')).toBeInTheDocument();
    expect(screen.queryByText('BKSB returned HTTP 404.')).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByText('Not Started')).toHaveLength(2));
  });

  it('does not refresh on window return and supports explicit status checks', async () => {
    const saved = { enabled: true, assessments: [
      { subject: 'english', status: 'completed', level: 'Level 2' },
      { subject: 'maths', status: 'not_started' },
    ] };
    let finishRefresh!: (data: typeof saved) => void;
    fetchInitialAssessments
      .mockResolvedValueOnce(saved)
      .mockReturnValueOnce(new Promise<typeof saved>((resolve) => { finishRefresh = resolve; }));
    renderStep();
    expect(await screen.findByText('Level 2')).toBeInTheDocument();
    expect(fetchInitialAssessments).toHaveBeenCalledWith('apprenticeship', '1601', expect.objectContaining({ source: 'saved' }));
    Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'visible' });
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
    fireEvent(window, new Event('focus'));
    fireEvent(window, new Event('pageshow'));
    expect(fetchInitialAssessments).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'Refresh assessment status' }));
    await waitFor(() => expect(fetchInitialAssessments).toHaveBeenCalledTimes(2));
    expect(screen.getByRole('status')).toHaveTextContent('Checking for updated results in BKSB');
    expect(screen.getByText('Level 2')).toBeInTheDocument();
    await act(async () => { finishRefresh(saved); });
    expect(screen.getByRole('button', { name: 'Start Maths Assessment' })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});

it('shows the recorded assessment and exemption together in the staff profile wizard', async () => {
  clearAllCachedResources();
  const block = { assessments: [], evidence: [], exempt: false };
  wizard.board = {
    user: { id: '1601' },
    functionalSkills: { english: { ...block, status: 'EXEMPT', exempt: true }, maths: block, ict: block },
  } as WizardContextValue['board'];
  wizard.onFunctionalSkillsStatusSaved = vi.fn();
  fetchInitialAssessments.mockResolvedValueOnce({ enabled: true, assessments: [
    { subject: 'english', status: 'completed', level: 'Level 2', assessmentDate: '2026-11-01' },
    { subject: 'maths', status: 'not_started' },
  ] });
  render(<LearnerEnrolmentVisualContext.Provider value={false}><InitialAssessments /></LearnerEnrolmentVisualContext.Provider>);
  const english = within(screen.getByRole('region', { name: 'English' }));
  expect(await english.findByText('Level 2')).toBeInTheDocument();
  expect(english.getByText('Completed')).toBeInTheDocument();
  expect(english.getByText('1 Nov 2026')).toBeInTheDocument();
  expect(english.getByRole('combobox', { name: 'Exemption status' })).toHaveValue('EXEMPT');
});
