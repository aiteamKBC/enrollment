/** First Learning Session follows submitted enrolment and a ready Skills Coach. */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import type { LearnerFirstSession } from '@/api/learnerCalendar';
import { FIRST_SESSION_ROUTE, navItemsForStatus } from '@/hooks/useOnboardingRedirect';

vi.mock('@/components/feature/WorkspaceShell', () => ({ WorkspaceShell: ({ children }: { children: ReactNode }) => <>{children}</> }));
vi.mock('@/hooks/useMyLearner', () => ({ useMyLearner: () => ({ kind: 'apprenticeship', id: '670' }) }));
const api = vi.hoisted(() => ({ fetchLearnerFirstSession: vi.fn() }));
vi.mock('@/api/learnerCalendar', () => api);
vi.mock('@/components/feature/FirstSessionGate', () => ({
  Booking: () => <p>booking form</p>,
  Waiting: () => <p>booked session</p>,
}));

import LearnerFirstSessionPage from './page';

const tab = (items: { href?: string; locked?: boolean }[]) => items.find(item => item.href === FIRST_SESSION_ROUTE);
const session = (overrides: Partial<LearnerFirstSession>): LearnerFirstSession => ({
  caseOwner: null, skillsCoach: null, bookingIssue: '', booked: false, event: null,
  startsOn: null, provisionalStartDate: null, bookingStatus: 'not-booked',
  access: 'enrolling', canBook: false, ...overrides,
});

beforeEach(() => vi.clearAllMocks());

describe('the sidebar tab', () => {
  it('appears after submitted enrolment even while programme status remains Onboarding', () => {
    expect(tab(navItemsForStatus('Onboarding', [], 'apprenticeship', false, false, false))).toBeUndefined();
    expect(tab(navItemsForStatus('Onboarding', [], 'apprenticeship', false, false, true))?.locked).toBeUndefined();
  });

  it('remains available in Delivery regardless of compliance signatures', () => {
    expect(tab(navItemsForStatus('Delivery', [], 'apprenticeship', false, false, true, false))?.locked).toBeUndefined();
    expect(tab(navItemsForStatus('Delivery', [], 'commercial'))).toBeUndefined();
  });

  it.each(['Ready to enrol', 'Delivery'])('keeps the original enrolment destinations visible for %s', status => {
    const fullNav = [
      { id: 'learner-home', label: 'Home', icon: 'ri-home-line', href: '/workspace/learner' },
      { id: 'learner-overview', label: 'Dashboard', icon: 'ri-dashboard-line', href: '/workspace/learner/dashboard' },
      { id: 'learner-compliance-documents', label: 'Compliance documents', icon: 'ri-shield-check-line', href: '/learner/compliance-documents' },
    ];
    const items = navItemsForStatus(status, fullNav, 'apprenticeship', false, false, true);
    expect(items.map(item => item.href)).toEqual([
      '/learner/onboarding', '/learner/onboarding/reviews',
      '/learner/compliance-documents', FIRST_SESSION_ROUTE,
    ]);
  });
});

describe('the page', () => {
  const renderPage = () => render(<MemoryRouter><LearnerFirstSessionPage /></MemoryRouter>);

  it('sends an unsubmitted learner back to enrolment', async () => {
    api.fetchLearnerFirstSession.mockResolvedValue(session({}));
    renderPage();
    expect(await screen.findByText('Submit your enrolment to continue.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Return to enrolment' })).toHaveAttribute('href', '/learner/onboarding');
    expect(screen.queryByText('booking form')).not.toBeInTheDocument();
  });

  it('shows the coach configuration issue without implying documents are required', async () => {
    api.fetchLearnerFirstSession.mockResolvedValue(session({ access: 'book', bookingIssue: 'Assign an eligible Skills Coach before booking.' }));
    renderPage();
    expect(await screen.findByText('Assign an eligible Skills Coach before booking.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Contact support' })).toHaveAttribute('href', '/learner/support');
    expect(screen.queryByText(/Sign your compliance documents/)).not.toBeInTheDocument();
  });

  it('offers booking when the server confirms readiness', async () => {
    api.fetchLearnerFirstSession.mockResolvedValue(session({ access: 'book', canBook: true, skillsCoach: { name: 'Coach', email: 'coach@example.test' } }));
    renderPage();
    expect(await screen.findByText('booking form')).toBeInTheDocument();
    expect(api.fetchLearnerFirstSession).toHaveBeenCalledWith('apprenticeship', '670');
  });

  it('shows a saved booking even if the current assignment needs review', async () => {
    api.fetchLearnerFirstSession.mockResolvedValue(session({ access: 'waiting', booked: true, bookingStatus: 'awaiting-confirmation' }));
    renderPage();
    expect(await screen.findByText('booked session')).toBeInTheDocument();
  });
});
