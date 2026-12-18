import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { vi, it, expect } from 'vitest';

const api = vi.hoisted(() => ({ fetchLearnerFirstSession: vi.fn() }));
vi.mock('@/api/learnerCalendar', () => api);
vi.mock('@/hooks/useAuth.helpers', () => ({
  useAuth: () => ({ auth: { account: { role: 'learner', subjectId: 1631,
    learnerType: 'apprenticeship' } }, logout: vi.fn() }),
}));

import { FirstSessionGate } from './FirstSessionGate';

it('keeps the submitted learner on What Happens Now after refreshing the page', async () => {
  api.fetchLearnerFirstSession.mockResolvedValue({ access: 'book', booked: false,
    canBook: true, skillsCoach: { name: 'Assigned Coach', email: 'coach@example.test' } });
  render(<MemoryRouter initialEntries={['/learner/onboarding/next-steps']}>
    <FirstSessionGate><p>What Happens Now content</p></FirstSessionGate>
  </MemoryRouter>);
  expect(await screen.findByText('What Happens Now content')).toBeInTheDocument();
  expect(api.fetchLearnerFirstSession).toHaveBeenCalledWith('apprenticeship', '1631', expect.any(AbortSignal));
});
