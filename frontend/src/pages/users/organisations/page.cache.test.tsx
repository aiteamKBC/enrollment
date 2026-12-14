import type { ReactNode } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { clearAllCachedResources, setCachedResourceScope } from '@/api/cachedRequest';
import { listOrganisations } from '@/api/employers';
import OrganisationsPage from './page';

vi.mock('@/components/feature/WorkspaceShell', () => ({ WorkspaceShell: ({ children }: { children: ReactNode }) => children }));
vi.mock('@/hooks/useToast.helpers', () => ({ useToast: () => ({ error: vi.fn() }) }));
vi.mock('../components/CreateOrganisationModal', () => ({ CreateOrganisationModal: () => null }));

beforeEach(() => { setCachedResourceScope('synthetic-staff'); clearAllCachedResources(); });
afterEach(() => { cleanup(); setCachedResourceScope(''); clearAllCachedResources(); vi.unstubAllGlobals(); });

it('shows a warm organisation page immediately and hides it when a different filter is applied', async () => {
  let finishFiltered!: (response: Response) => void;
  const filtered = new Promise<Response>(resolve => { finishFiltered = resolve; });
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url.includes('/employers/options/')) return new Response(JSON.stringify({ category: [], status: [], type: [], levyStatus: [] }), { status: 200 });
    if (url.includes('search=Different')) return filtered;
    return new Response(JSON.stringify({ count: 1, page: 1, pageSize: 5, results: [{ id: '1', name: 'Cached Organisation', type: 'Employer' }] }), { status: 200 });
  }));
  await listOrganisations({ page: 1, pageSize: 5 });
  render(<MemoryRouter><OrganisationsPage /></MemoryRouter>);
  expect(screen.getByRole('link', { name: 'Cached Organisation' })).toBeInTheDocument();
  fireEvent.change(screen.getByRole('searchbox', { name: 'Organisation name' }), { target: { value: 'Different' } });
  fireEvent.click(screen.getByRole('button', { name: 'Search' }));
  expect(screen.queryByRole('link', { name: 'Cached Organisation' })).not.toBeInTheDocument();
  finishFiltered(new Response(JSON.stringify({ count: 0, page: 1, pageSize: 5, results: [] }), { status: 200 }));
  expect(await screen.findByText(/No organisations/)).toBeInTheDocument();
});
