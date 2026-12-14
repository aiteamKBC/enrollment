import type { ReactNode } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { clearAllCachedResources, setCachedResourceScope } from '@/api/cachedRequest';
import * as employers from '@/api/employers';
import OrganisationsPage from './page';

vi.mock('@/components/feature/WorkspaceShell', () => ({ WorkspaceShell: ({ children }: { children: ReactNode }) => children }));
vi.mock('@/hooks/useToast.helpers', () => ({ useToast: () => ({ error: vi.fn() }) }));
vi.mock('../components/CreateOrganisationModal', () => ({ CreateOrganisationModal: () => null }));

beforeEach(() => { setCachedResourceScope('phase8-synthetic-staff'); clearAllCachedResources(); });
afterEach(() => {
  cleanup(); setCachedResourceScope(''); clearAllCachedResources(); vi.unstubAllGlobals(); vi.restoreAllMocks();
});

it('queues a large export only when the server advertises the enabled feature', async () => {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url.includes('/employers/options/')) return new Response(JSON.stringify({ category: [] }), { status: 200 });
    return new Response(JSON.stringify({ count: 10000, page: 1, pageSize: 5, backgroundExportEnabled: true, results: [{ id: '1', name: 'Synthetic Organisation', type: 'Employer' }] }), { status: 200 });
  }));
  vi.stubGlobal('URL', { ...URL, createObjectURL: vi.fn(() => 'blob:phase8'), revokeObjectURL: vi.fn() });
  const immediate = vi.spyOn(employers, 'exportOrganisations').mockResolvedValue(new Blob(['small']));
  let finish!: (blob: Blob) => void;
  const background = vi.spyOn(employers, 'exportOrganisationsInBackground').mockImplementation(async (_filters, onStatus) => {
    onStatus('queued');
    await Promise.resolve();
    onStatus('running');
    return new Promise<Blob>(resolve => { finish = resolve; });
  });
  render(<MemoryRouter><OrganisationsPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole('button', { name: 'Export' }));
  expect(await screen.findByText('Preparing export…')).toBeInTheDocument();
  expect(background).toHaveBeenCalledOnce();
  expect(immediate).not.toHaveBeenCalled();
  finish(new Blob(['large']));
  expect(await screen.findByText('Export complete')).toBeInTheDocument();
});

it('keeps the synchronous export when the server feature is disabled', async () => {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url.includes('/employers/options/')) return new Response(JSON.stringify({ category: [] }), { status: 200 });
    return new Response(JSON.stringify({ count: 10000, page: 1, pageSize: 5,
      backgroundExportEnabled: false, results: [{ id: '1', name: 'Synthetic Organisation', type: 'Employer' }] }), { status: 200 });
  }));
  vi.stubGlobal('URL', { ...URL, createObjectURL: vi.fn(() => 'blob:phase8'), revokeObjectURL: vi.fn() });
  const immediate = vi.spyOn(employers, 'exportOrganisations').mockResolvedValue(new Blob(['large']));
  const background = vi.spyOn(employers, 'exportOrganisationsInBackground');
  render(<MemoryRouter><OrganisationsPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole('button', { name: 'Export' }));
  expect(await screen.findByText('Export complete')).toBeInTheDocument();
  expect(immediate).toHaveBeenCalledOnce();
  expect(background).not.toHaveBeenCalled();
});
