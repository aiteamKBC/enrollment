import type { ReactNode } from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { AppIcon } from '@/components/feature/AppIcon';
import { fetchDirectorySupport } from '@/api/directorySupport';
import { fetchEnrolmentUsersPage } from '@/api/enrolmentUsers';
import type { UserListRow } from './types';
import UsersListPage from './page';

vi.mock("@/hooks/useAuth.helpers", () => ({ useAuth: () => ({ isAdmin: true }) }));
vi.mock('@/components/feature/WorkspaceShell', () => ({ WorkspaceShell: ({ children }: { children: ReactNode }) => children }));
vi.mock('@/api/enrolmentUsers', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/enrolmentUsers')>(), fetchEnrolmentUsersPage: vi.fn(),
}));
vi.mock('@/api/directorySupport', () => ({ fetchDirectorySupport: vi.fn(async () => ({
  count: 0, totalCount: 0, staffCount: 0, employerCount: 0, types: [], caseOwners: [], results: [],
})) }));
vi.mock('@/api/staffUsers', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/staffUsers')>(), fetchStaffUsers: vi.fn(async () => []),
}));
vi.mock('@/api/employers', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/employers')>(), listEmployers: vi.fn(async () => ({ results: [] })),
}));
vi.mock('@/api/curriculum', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/curriculum')>(),
  fetchProgrammes: vi.fn(async () => []), fetchCohorts: vi.fn(async () => []), fetchGroups: vi.fn(async () => []),
}));

beforeEach(() => {
  vi.stubGlobal('AppIcon', AppIcon);
  // Any unexpected request stays offline, including invitation actions.
  vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('Unexpected request'); }));
});
afterEach(() => { cleanup(); vi.clearAllMocks(); vi.unstubAllGlobals(); });

function Destination() {
  const { pathname, search } = useLocation();
  return <p data-testid="destination">{pathname}{search}</p>;
}

it.each(['commercial', 'apprenticeship'] as const)('opens the %s learner record by name without a View button', async source => {
  const learner: UserListRow = {
    id: '132', uuid: null, name: 'Test learner', type: 'User', source,
    email: 'learner@example.test', group: '', subscriptionStatus: 'FullUser',
    subscriptionVerified: true, learningPlan: false, hasSignedIn: true, programmeStatus: 'Delivery',
  };
  vi.mocked(fetchEnrolmentUsersPage).mockResolvedValue({
    count: 1, results: [learner], totalCount: 1, activeCount: 1,
    facets: { programmes: [], caseOwners: [], types: [], cohorts: [], groups: [] },
  });
  render(<MemoryRouter initialEntries={['/users']}><Routes>
    <Route path="/users" element={<UsersListPage />} />
    <Route path="*" element={<Destination />} />
  </Routes></MemoryRouter>);
  const name = await screen.findByRole('button', { name: /Test learner/ });
  expect(screen.queryByRole('button', { name: 'View' })).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Edit' })).toBeInTheDocument();
  fireEvent.click(name);
  expect(await screen.findByTestId('destination')).toHaveTextContent(
    `/users/132${source === 'commercial' ? '?source=commercial' : ''}`,
  );
});

it('opens the employer record by name without a View button', async () => {
  const employer: UserListRow = {
    id: '23', uuid: null, name: 'Test employer', type: 'Employer', source: 'employer',
    email: 'employer@example.test', group: '', subscriptionStatus: '',
    subscriptionVerified: false, learningPlan: false, hasSignedIn: true,
  };
  vi.mocked(fetchEnrolmentUsersPage).mockResolvedValue({
    count: 0, results: [], totalCount: 0, activeCount: 0,
    facets: { programmes: [], caseOwners: [], types: [], cohorts: [], groups: [] },
  });
  const support = { count: 1, totalCount: 1, staffCount: 0, employerCount: 1, types: [], caseOwners: [] };
  vi.mocked(fetchDirectorySupport).mockResolvedValueOnce({ ...support, results: [] })
    .mockResolvedValueOnce({ ...support, results: [employer] });
  render(<MemoryRouter initialEntries={['/users']}><Routes>
    <Route path="/users" element={<UsersListPage />} />
    <Route path="*" element={<Destination />} />
  </Routes></MemoryRouter>);
  const name = await screen.findByRole('button', { name: /Test employer/ });
  expect(screen.queryByRole('button', { name: 'View' })).not.toBeInTheDocument();
  fireEvent.click(name);
  expect(await screen.findByTestId('destination')).toHaveTextContent('/employers/23');
});
