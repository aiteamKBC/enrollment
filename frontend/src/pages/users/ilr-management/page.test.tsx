import type { ReactNode } from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { readLearnerJson } from '@/api/learnerRead';
import IlrManagementPage from './page';

vi.mock('@/components/feature/WorkspaceShell', () => ({
  WorkspaceShell: ({ children }: { children: ReactNode }) => <>{children}</>,
}));
vi.mock('@/api/learnerRead', () => ({ readLearnerJson: vi.fn() }));
vi.mock('@/features/programme-suitability/api', () => ({
  prefetchAssessmentSecurity: vi.fn(async () => ({ csrfToken: 'synthetic' })),
}));

const providerId = '11111111-1111-4111-8111-111111111111';
const candidate = { id: '22222222-2222-4222-8222-222222222222', number: 2, sha256: 'synthetic' };

function listing(name: string, id: number, page = 1) {
  const summary = { total: 2, locally_eligible: 1, validation_errors: 0,
    incomplete: 0, status_counts: { qa_verified: 1, historical_reconciliation_required: 1 } };
  return { learners: [{ id, username: name, reference_number: `SYN-${id}`,
    programme: 'Programme A', cohort: 'Autumn', profile_id: providerId,
    status: 'qa_verified', candidate, validation: { error: 0, review_required: 0 }, issues: [] }],
    page, pages: 2, total: 2, counts: summary.status_counts,
    providers: { id: providerId, name: 'Synthetic Provider', ukprn: 12345678 },
    history: [], summary: { provider: summary, filtered: summary },
    options: { programmes: ['Programme A'], cohorts: ['Autumn'] },
    full_return: { eligible: false, blockers: ['Historical return unverified.'] } };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

beforeEach(() => vi.clearAllMocks());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function renderPage() {
  render(<MemoryRouter><IlrManagementPage /></MemoryRouter>);
}

it('shows region skeletons on cold load and for page changes without stale rows or extra reads', async () => {
  const first = deferred<ReturnType<typeof listing>>();
  const second = deferred<ReturnType<typeof listing>>();
  const urls: string[] = [];
  vi.mocked(readLearnerJson).mockImplementation((url) => {
    urls.push(url);
    if (url.includes('/providers/')) return Promise.resolve({ providers: [
      { id: providerId, legal_name: 'Synthetic Provider', ukprn: 12345678, status: 'approved' },
    ] }) as never;
    return (urls.filter(value => value.includes('/management/')).length === 1 ? first.promise : second.promise) as never;
  });
  renderPage();
  await waitFor(() => expect(urls.filter(value => value.includes('/management/'))).toHaveLength(1));
  expect(screen.getByText('Loading page…')).toBeTruthy();
  expect(screen.getAllByRole('status', { name: 'Loading learner ledger' }).length).toBeGreaterThan(0);
  await act(async () => first.resolve(listing('Synthetic One', 1)));
  expect(within(screen.getByRole('table')).getByText('Synthetic One')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  expect(within(screen.getByRole('table')).queryByText('Synthetic One')).toBeNull();
  expect(screen.getByText('Loading page…')).toBeTruthy();
  await waitFor(() => expect(urls.filter(value => value.includes('/management/'))).toHaveLength(2));
  expect(urls.filter(value => value.includes('/management/'))[1]).toContain('page=2');
  await act(async () => second.resolve(listing('Synthetic Two', 2, 2)));
  expect(within(screen.getByRole('table')).getByText('Synthetic Two')).toBeTruthy();
  expect(urls).toHaveLength(3);
});

it('does not present prior filtered results while a new status filter loads', async () => {
  const filtered = deferred<ReturnType<typeof listing>>();
  let managementReads = 0;
  vi.mocked(readLearnerJson).mockImplementation((url) => {
    if (url.includes('/providers/')) return Promise.resolve({ providers: [
      { id: providerId, legal_name: 'Synthetic Provider', ukprn: 12345678, status: 'approved' },
    ] }) as never;
    managementReads += 1;
    return (managementReads === 1 ? Promise.resolve(listing('Synthetic One', 1)) : filtered.promise) as never;
  });
  renderPage();
  await screen.findAllByText('Synthetic One');
  fireEvent.change(screen.getByLabelText('Reporting status'), { target: { value: 'qa_verified' } });
  fireEvent.click(screen.getByRole('button', { name: 'Apply filters' }));
  expect(within(screen.getByRole('table')).queryByText('Synthetic One')).toBeNull();
  expect(screen.getByText('Loading page…')).toBeTruthy();
  await act(async () => filtered.resolve(listing('Synthetic Filtered', 3)));
  expect(within(screen.getByRole('table')).getByText('Synthetic Filtered')).toBeTruthy();
  expect(managementReads).toBe(2);
});

it('keeps settled content during a same-query refresh and offers retry after a read error', async () => {
  const refreshing = deferred<ReturnType<typeof listing>>();
  const afterRetry = deferred<ReturnType<typeof listing>>();
  let managementReads = 0;
  vi.mocked(readLearnerJson).mockImplementation((url) => {
    if (url.includes('/providers/')) return Promise.resolve({ providers: [
      { id: providerId, legal_name: 'Synthetic Provider', ukprn: 12345678, status: 'approved' },
    ] }) as never;
    managementReads += 1;
    return (managementReads === 1 ? Promise.resolve(listing('Synthetic One', 1))
      : managementReads === 2 ? refreshing.promise
      : managementReads === 3 ? Promise.reject(new Error('Filtered failure'))
      : afterRetry.promise) as never;
  });
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({}) })));
  vi.stubGlobal('prompt', vi.fn(() => 'Synthetic reason'));
  renderPage();
  await screen.findAllByText('Synthetic One');
  fireEvent.click(screen.getAllByRole('button', { name: 'Request exclusion' })[0]);
  await waitFor(() => expect(managementReads).toBe(2));
  expect(within(screen.getByRole('table')).getByText('Synthetic One')).toBeTruthy();
  expect(screen.getByText('Refreshing ledger…')).toBeTruthy();
  await act(async () => refreshing.reject(new Error('Mocked failure')));
  expect(screen.getByRole('alert').textContent).toContain('Mocked failure');
  expect(within(screen.getByRole('table')).getByText('Synthetic One')).toBeTruthy();
  // Changing the filter makes the old row unavailable. Retry is then scoped to that query.
  fireEvent.change(screen.getByLabelText('Reporting status'), { target: { value: 'qa_verified' } });
  fireEvent.click(screen.getByRole('button', { name: 'Apply filters' }));
  await waitFor(() => expect(managementReads).toBe(3));
  expect(within(screen.getByRole('table')).queryByText('Synthetic One')).toBeNull();
  await screen.findByRole('button', { name: 'Retry' });
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
  await waitFor(() => expect(managementReads).toBe(4));
  await act(async () => afterRetry.resolve(listing('Synthetic Recovered', 4)));
  expect(within(screen.getByRole('table')).getByText('Synthetic Recovered')).toBeTruthy();
});
