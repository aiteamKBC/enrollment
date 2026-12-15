import { Suspense } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Link, MemoryRouter, useLocation, useParams, useRoutes } from 'react-router-dom';
import type { AuthUser } from '@/api/auth';
import { AuthProvider } from '@/hooks/useAuth';
import { useAuth } from '@/hooks/useAuth.helpers';
import { enrollmentRoutes } from './enrollmentRoutes';

const api = vi.hoisted(() => ({ me: vi.fn(), login: vi.fn(), logout: vi.fn() }));
vi.mock('@/api/auth', async original => ({
  ...await original<typeof import('@/api/auth')>(),
  apiMe: api.me, apiLogin: api.login, apiLogout: api.logout,
}));
vi.mock('@/api/chat', () => ({ clearChatSession: vi.fn() }));

function Console() {
  const { logout } = useAuth();
  const location = useLocation();
  return <><h1>Users console</h1><output>{location.pathname}{location.search}{location.hash}</output><button onClick={logout}>Sign out</button></>;
}
vi.mock('@/pages/users/page', () => ({ default: Console, UsersDirectoryContent: Console }));
vi.mock('@/pages/users/BoardPage', () => ({ default: Console }));
vi.mock('@/pages/users/organisations/page', () => ({
  default: () => <Link to="/users/organisations/8">Sample organisation</Link>,
}));
vi.mock('@/pages/users/organisations/OrganisationProfilePage', () => ({
  default: function OrganisationProfile() {
    const { organisationId } = useParams();
    return <h1>Organisation profile {organisationId}</h1>;
  },
}));
vi.mock('@/pages/continue-lms/page', () => ({ default: () => <h1>Continue your learning</h1> }));

const admin = { id: 9, role: 'admin', subjectType: 'staff', subjectId: 9,
  email: 'admin@example.invalid', displayName: 'Administrator', hasPassword: true,
  access: 'super-admin', accessHome: '/workspace/admin',
} as AuthUser;

beforeEach(() => {
  vi.clearAllMocks(); localStorage.clear(); sessionStorage.clear();
  api.me.mockResolvedValue(null); api.login.mockResolvedValue(admin); api.logout.mockResolvedValue(undefined);
});
afterEach(cleanup);

function open(path: string) {
  function Routes() { return useRoutes(enrollmentRoutes); }
  render(<MemoryRouter initialEntries={[path]}><AuthProvider><Suspense fallback={<p>Loading</p>}><Routes /></Suspense></AuthProvider></MemoryRouter>);
}
async function signIn() {
  fireEvent.change(await screen.findByLabelText('Email address', { exact: true }), { target: { value: admin.email } });
  fireEvent.change(screen.getByLabelText('Password', { exact: true }), { target: { value: 'Synthetic password 123!' } });
  fireEvent.click(screen.getByRole('button', { name: 'Sign in to Workspace' }));
  await screen.findByRole('heading', { name: 'Users console' });
}

it('lands on Users after sign-in, sign-out, and a second fresh sign-in', async () => {
  open('/login'); await signIn();
  expect(screen.getByRole('status')).toHaveTextContent('/users');
  fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));
  await waitFor(() => expect(api.logout).toHaveBeenCalledOnce());
  await signIn();
  expect(api.login).toHaveBeenCalledTimes(2);
  expect(screen.getByRole('status')).toHaveTextContent('/users');
  expect(screen.queryByText('Continue your learning')).not.toBeInTheDocument();
});

it.each(['/', '/workspace/admin', '/login'])('opens Users for an authenticated administrator at %s', async path => {
  api.me.mockResolvedValue(admin); open(path);
  await screen.findByRole('heading', { name: 'Users console' });
  expect(screen.getByRole('status')).toHaveTextContent('/users');
  expect(screen.queryByText('Continue your learning')).not.toBeInTheDocument();
});

it.each(['/users/1601?tab=suitability-rpl#evidence', '/login?next=%2Fusers%2F1601%3Ftab%3Dmodules'])('preserves an intentional admin deep link across sign-in: %s', async path => {
  open(path); await signIn();
  expect(screen.getByRole('status')).toHaveTextContent(path.startsWith('/login') ? '/users/1601?tab=modules' : path);
});

it('does not redirect an already authenticated admin away from a learner profile deep link', async () => {
  api.me.mockResolvedValue(admin); open('/users/1601?tab=suitability-rpl');
  await screen.findByRole('heading', { name: 'Users console' });
  expect(screen.getByRole('status')).toHaveTextContent('/users/1601?tab=suitability-rpl');
});

it('opens the organisation profile from the Super Admin directory', async () => {
  api.me.mockResolvedValue(admin);
  open('/users/organisations');
  fireEvent.click(await screen.findByRole('link', { name: 'Sample organisation' }));
  expect(await screen.findByRole('heading', { name: 'Organisation profile 8' })).toBeInTheDocument();
});

it('opens the Super Admin organisation profile from a direct link', async () => {
  api.me.mockResolvedValue(admin);
  open('/users/organisations/8');
  expect(await screen.findByRole('heading', { name: 'Organisation profile 8' })).toBeInTheDocument();
});

it('returns an unrecognised organisation URL to the directory', async () => {
  api.me.mockResolvedValue(admin);
  open('/users/organisations/8/missing');
  expect(await screen.findByRole('link', { name: 'Sample organisation' })).toBeInTheDocument();
});

it('keeps the old admin workspace inaccessible to learners', async () => {
  api.me.mockResolvedValue({ ...admin, role: 'learner', subjectType: 'learner', access: null });
  open('/workspace/admin');
  expect(await screen.findByRole('alert')).toHaveTextContent('does not have access');
  expect(screen.queryByText('Users console')).not.toBeInTheDocument();
});
