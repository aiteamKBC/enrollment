import { useState } from 'react';
import { readFileSync } from 'node:fs';
import { beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { AccessGate, LearnerOnboardingGate, LearnerStart, WelcomeEntry } from './enrollmentGuards';

const state = vi.hoisted(() => ({ kind: 'apprenticeship', account: { id: 1, role: 'learner', permissions: [] as string[] }, initialized: true, error: null as string | null, retry: vi.fn(), board: vi.fn(), session: vi.fn(), welcome: vi.fn() }));
vi.mock('@/hooks/useMyLearner', () => ({ useMyLearner: () => ({ kind: state.kind, id: '41' }) }));
vi.mock('@/api/enrolmentUsers', () => ({ fetchEnrolmentBoard: state.board }));
vi.mock('@/api/extendedIlr', () => ({ fetchWizardBootstrap: async () => ({ board: await state.board() }) }));
vi.mock('@/api/wizardLayout', () => ({ fetchWizardLayout: async () => ({ version: null }) }));
vi.mock('@/features/programme-suitability/api', () => ({ getAssessment: async () => null }));
vi.mock('@/api/learnerCalendar', () => ({ fetchLearnerFirstSession: state.session }));
vi.mock('@/api/firstLoginDetails', () => ({ fetchFirstLoginDetails: state.welcome }));
vi.mock('@/hooks/useAuth.helpers', () => ({ useAuth: () => ({ auth: { account: state.account }, isInitialized: state.initialized, initializationError: state.error, retryInitialization: state.retry }) }));
vi.mock('@/features/personal-calendar/MeetingReservationGate', () => ({ MeetingReservationGate: () => null }));
vi.mock('@/features/personal-calendar/ManagerScheduleGate', () => ({ ManagerScheduleGate: () => null }));

beforeEach(() => {
  vi.clearAllMocks(); state.kind = 'apprenticeship'; state.account = { id: 1, role: 'learner', permissions: [] }; state.initialized = true; state.error = null;
  state.board.mockResolvedValue({ programme: { status: 'Fresh user' } });
  state.session.mockResolvedValue({ access: 'open' });
});

function open(welcome = false) {
  render(<MemoryRouter><Routes>
    <Route path="/" element={welcome ? <WelcomeEntry><h1>Existing commercial entry</h1></WelcomeEntry> : <LearnerStart />} />
    <Route path="/learner/onboarding" element={<h1>Wizard entry</h1>} />
    <Route path="/learner/pending" element={<h1>Waiting for onboarding</h1>} />
    <Route path="/lms" element={<h1>Learning</h1>} />
  </Routes></MemoryRouter>);
}

it('sends Fresh apprentices to the waiting page without starting the wizard', async () => {
  state.board.mockResolvedValue({ programme: { status: 'Fresh user' } }); open();
  expect(await screen.findByRole('heading', { name: 'Waiting for onboarding' })).toBeInTheDocument();
  expect(state.welcome).not.toHaveBeenCalled(); expect(state.session).not.toHaveBeenCalled();
});
it('lets an activated Fresh apprentice start the wizard', async () => {
  state.board.mockResolvedValue({ programme: { status: 'Fresh user', onboardingAuthorized: true } }); open();
  expect(await screen.findByRole('heading', { name: 'Wizard entry' })).toBeInTheDocument();
});
it('sends Onboarding apprentices to the wizard without a Welcome API gate', async () => {
  state.board.mockResolvedValue({ programme: { status: 'Onboarding' } }); open();
  expect(await screen.findByRole('heading', { name: 'Wizard entry' })).toBeInTheDocument();
  expect(state.welcome).not.toHaveBeenCalled(); expect(state.session).not.toHaveBeenCalled();
});
it('keeps a submitted Ready to enrol apprentice in the original onboarding route even when first-session access is open', async () => {
  state.board.mockResolvedValue({ programme: { status: 'Ready to enrol', onboardingStatus: 'Submitted' } });
  open();
  expect(await screen.findByRole('heading', { name: 'Wizard entry' })).toBeInTheDocument();
  expect(state.session).not.toHaveBeenCalled();
});
it('keeps a Delivery apprentice in onboarding while first-session booking is outstanding', async () => {
  state.board.mockResolvedValue({ programme: { status: 'Delivery', onboardingStatus: 'Submitted' } });
  state.session.mockResolvedValue({ access: 'book' });
  open();
  expect(await screen.findByRole('heading', { name: 'Wizard entry' })).toBeInTheDocument();
});
it('preserves LMS entry for a Delivery apprentice whose first-session access is open', async () => {
  state.board.mockResolvedValue({ programme: { status: 'Delivery', onboardingStatus: 'Submitted' } });
  open();
  expect(await screen.findByRole('heading', { name: 'Learning' })).toBeInTheDocument();
});
it('allows a submitted Ready to enrol apprentice to open a saved step URL directly', async () => {
  state.board.mockResolvedValue({ programme: { status: 'Ready to enrol', onboardingStatus: 'Submitted' } });
  render(<MemoryRouter initialEntries={['/learner/onboarding/your-modules']}><Routes>
    <Route path="/learner/onboarding/:step" element={<LearnerOnboardingGate><h1>Wizard entry</h1></LearnerOnboardingGate>} />
  </Routes></MemoryRouter>);
  expect(await screen.findByRole('heading', { name: 'Wizard entry' })).toBeInTheDocument();
});
it('blocks a direct wizard URL while the apprentice is Fresh', async () => {
  render(<MemoryRouter initialEntries={['/learner/onboarding']}><Routes>
    <Route path="/learner/onboarding" element={<LearnerOnboardingGate><h1>Wizard entry</h1></LearnerOnboardingGate>} />
    <Route path="/learner/pending" element={<h1>Waiting for onboarding</h1>} />
  </Routes></MemoryRouter>);
  expect(await screen.findByRole('heading', { name: 'Waiting for onboarding' })).toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: 'Wizard entry' })).not.toBeInTheDocument();
});
it('allows an activated Fresh apprentice to open the wizard directly', async () => {
  state.board.mockResolvedValue({ programme: { status: 'Fresh user', onboardingAuthorized: true } });
  render(<MemoryRouter initialEntries={['/learner/onboarding']}><Routes>
    <Route path="/learner/onboarding" element={<LearnerOnboardingGate><h1>Wizard entry</h1></LearnerOnboardingGate>} />
  </Routes></MemoryRouter>);
  expect(await screen.findByRole('heading', { name: 'Wizard entry' })).toBeInTheDocument();
});
it('sends an apprentice to the waiting page when the bootstrap rejects unreleased onboarding', async () => {
  state.board.mockRejectedValue(Object.assign(new Error('Onboarding is not available yet.'), { code: 'onboarding_not_available' }));
  render(<MemoryRouter initialEntries={['/learner/onboarding/plr']}><Routes>
    <Route path="/learner/onboarding/:step" element={<LearnerOnboardingGate><h1>Wizard entry</h1></LearnerOnboardingGate>} />
    <Route path="/learner/pending" element={<h1>Waiting for onboarding</h1>} />
  </Routes></MemoryRouter>);
  expect(await screen.findByRole('heading', { name: 'Waiting for onboarding' })).toBeVisible();
});
it('redirects an old apprenticeship Welcome bookmark without rendering either step', async () => {
  state.board.mockResolvedValue({ programme: { status: 'Onboarding' } });
  open(true);
  expect(await screen.findByRole('heading', { name: 'Wizard entry' })).toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: 'Existing commercial entry' })).not.toBeInTheDocument();
  expect(state.welcome).not.toHaveBeenCalled();
});
it('preserves later-stage learner routing', async () => {
  state.board.mockResolvedValue({ programme: { status: 'Active' } }); open();
  expect(await screen.findByRole('heading', { name: 'Learning' })).toBeInTheDocument();
});
it('preserves commercial routing and its existing entry component', async () => {
  state.kind = 'commercial'; open(true);
  expect(screen.getByRole('heading', { name: 'Existing commercial entry' })).toBeInTheDocument();
  expect(state.board).not.toHaveBeenCalled();
});
it('does not fetch apprenticeship gates for commercial first login', async () => {
  state.kind = 'commercial'; open();
  expect(await screen.findByRole('heading', { name: 'Learning' })).toBeInTheDocument();
  expect(state.board).not.toHaveBeenCalled(); expect(state.welcome).not.toHaveBeenCalled();
});

it('remounts protected page state when the account changes', () => {
  function ProtectedPage() {
    const [value, setValue] = useState(0);
    return <button onClick={() => setValue(value + 1)}>Local state {value}</button>;
  }
  const app = () => <MemoryRouter><Routes><Route element={<AccessGate />}><Route path="/" element={<ProtectedPage />} /></Route></Routes></MemoryRouter>;
  const view = render(app());
  fireEvent.click(screen.getByRole('button', { name: 'Local state 0' }));
  expect(screen.getByRole('button', { name: 'Local state 1' })).toBeInTheDocument();
  state.account = { id: 2, role: 'learner', permissions: [] };
  view.rerender(app());
  expect(screen.getByRole('button', { name: 'Local state 0' })).toBeInTheDocument();
});

it('shows only a neutral startup state until session authorization completes', () => {
  state.initialized = false;
  const app = () => <MemoryRouter><Routes><Route element={<AccessGate />}><Route path="/" element={<h1>Protected content</h1>} /></Route></Routes></MemoryRouter>;
  const view = render(app());
  expect(screen.getByRole('status')).toHaveTextContent('Checking your session');
  expect(screen.getByRole('img', { name: 'Kent Business College' })).toHaveAttribute('src', '/assets/document-branding/kbc-logo.webp');
  expect(screen.queryByText('KBC')).not.toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: 'Protected content' })).not.toBeInTheDocument();
  state.initialized = true;
  view.rerender(app());
  expect(screen.getByRole('heading', { name: 'Protected content' })).toBeInTheDocument();
});

it('uses the same official logo in the pre-React startup markup', () => {
  const startupHtml = readFileSync('index.html', 'utf8');
  expect(startupHtml).toContain('class="app-startup-logo" src="/assets/document-branding/kbc-logo.webp" alt="Kent Business College"');
  expect(startupHtml).not.toContain('class="app-startup-mark"');
  expect(startupHtml).toContain('prefers-reduced-motion: reduce');
});
