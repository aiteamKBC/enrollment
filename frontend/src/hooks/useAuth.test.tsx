import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { apiMe, type AuthUser } from '@/api/auth';
import { createCachedResource } from '@/api/cachedRequest';
import { reportSessionExpired, resetSessionExpiryNotice } from '@/lib/sessionExpiry';
import { AuthProvider } from './useAuth';
import { useAuth } from './useAuth.helpers';

vi.mock('@/api/auth', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/auth')>(), apiMe: vi.fn(),
}));

const account = (id: number): AuthUser => ({
  id, email: `${id}@example.invalid`, displayName: `Account ${id}`, role: 'admin',
  subjectType: 'staff', subjectId: id, hasPassword: true, lastLoginAt: null, permissions: [],
});

function Session() {
  const { auth, isInitialized } = useAuth();
  return <p>{isInitialized ? auth.account?.displayName ?? 'Signed out' : 'Checking session'}</p>;
}

const sessionSignal = (newValue: string | null) =>
  window.dispatchEvent(new StorageEvent('storage', { key: 'kbc_auth_email', newValue }));

afterEach(() => { cleanup(); vi.clearAllMocks(); resetSessionExpiryNotice(); });

it('retires cached reads on another tab’s account change and ignores a delayed check after logout', async () => {
  let resolveAccount!: (value: AuthUser) => void;
  const delayed = new Promise<AuthUser>(resolve => { resolveAccount = resolve; });
  vi.mocked(apiMe).mockResolvedValueOnce(account(1)).mockReturnValueOnce(delayed);
  render(<MemoryRouter><AuthProvider><Session /></AuthProvider></MemoryRouter>);
  expect(await screen.findByText('Account 1')).toBeInTheDocument();
  const resource = createCachedResource('cross-tab-test', async () => 'old account data');
  await resource.read('private');

  act(() => { sessionSignal('new@example.invalid'); });
  expect(screen.getByText('Checking session')).toBeInTheDocument();
  expect(resource.peek('private')).toBeUndefined();
  act(() => { sessionSignal(null); });
  await act(async () => { resolveAccount(account(2)); await delayed; });
  expect(screen.getByText('Signed out')).toBeInTheDocument();
  expect(screen.queryByText('Account 2')).not.toBeInTheDocument();
});

it('drops cached authorization-dependent reads if a session recheck returns changed grants', async () => {
  vi.mocked(apiMe).mockResolvedValueOnce({ ...account(1), permissions: ['synthetic.read'] })
    .mockResolvedValueOnce({ ...account(1), permissions: [] });
  render(<MemoryRouter><AuthProvider><Session /></AuthProvider></MemoryRouter>);
  expect(await screen.findByText('Account 1')).toBeInTheDocument();
  const resource = createCachedResource('permission-change-test', async () => 'previous grant data');
  await resource.read('private');
  act(() => { reportSessionExpired(); });
  await waitFor(() => expect(resource.peek('private')).toBeUndefined());
  expect(apiMe).toHaveBeenCalledTimes(2);
  expect(screen.getByText('Account 1')).toBeInTheDocument();
});
