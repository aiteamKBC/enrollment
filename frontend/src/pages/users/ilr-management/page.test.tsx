import type { ReactNode } from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { readLearnerJson } from '@/api/learnerRead';
import IlrManagementPage from './page';

vi.mock('@/components/feature/WorkspaceShell', () => ({
  WorkspaceShell: ({ children }: { children: ReactNode }) => <>{children}</>,
}));
vi.mock('@/api/learnerRead', () => ({
  readLearnerJson: vi.fn(),
  LearnerReadError: class extends Error {
    status: number;
    constructor(message: string, status: number) { super(message); this.status = status; }
  },
}));
vi.mock('@/features/programme-suitability/api', () => ({
  prefetchAssessmentSecurity: vi.fn(async () => ({ csrfToken: 'synthetic' })),
}));

const providerId = '11111111-1111-4111-8111-111111111111';
const candidate = { id: '22222222-2222-4222-8222-222222222222', number: 2, sha256: 'synthetic' };

function listing(name: string, id: number, page = 1) {
  const summary = { total: 2, locally_eligible: 1, validation_errors: 0,
    incomplete: 0, status_counts: { qa_verified: 1, historical_reconciliation_required: 1 } };
  return { learners: [{ id, username: name, reference_number: `SYN-${id}`,
    programme: 'Programme A', cohort: 'Autumn', programme_status: 'Active', profile_id: providerId, ready: false,
    status: 'qa_verified', candidate, validation: { error: 0, review_required: 0 }, issues: [] }],
    page, pages: 2, total: 2, counts: summary.status_counts,
    providers: { id: providerId, name: 'Synthetic Provider', ukprn: 12345678 }, reporting_setup: null,
    history: [], summary: { provider: summary, filtered: summary },
    options: { programmes: ['Programme A', 'Programme B'], programme_statuses: ['Active', 'Withdrawn'], cohorts: ['Autumn'] },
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

it('opens the shared details from the ledger and previews server-side filters without exporting invalid learners', async () => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
  const data = listing('Test user', 1);
  vi.mocked(readLearnerJson).mockResolvedValueOnce(data).mockResolvedValue({
    ready: false, issues: [{ field: 'ULN', reason: 'Enter a ULN.', section: 'Learner reporting identity', status: 'Missing' }],
  });
  const fetcher = vi.fn().mockResolvedValue({ ok: true, json: async () => ({
    counts: { matching: 1, eligible: 0, excluded: 0, not_ready: 1, included: 0 }, preview_digest: 'digest',
    learners: [{ ...data.learners[0], included: false, blockers: [] }],
  }) });
  vi.stubGlobal('fetch', fetcher);
  renderPage();
  const table = within(screen.getByRole('table'));
  fireEvent.click(await table.findByRole('button', { name: 'Not ready' }));
  expect(await screen.findByText('Enter a ULN.')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Close readiness details' }));
  fireEvent.click(screen.getByRole('button', { name: 'Get ILR Batch' }));
  const modal = within(screen.getByRole('dialog', { name: 'Get ILR Batch' }));
  expect(fetcher).not.toHaveBeenCalled();
  fireEvent.change(modal.getByLabelText('Search programmes'), { target: { value: 'me A' } });
  expect(modal.queryByLabelText('Programme B')).toBeNull();
  fireEvent.click(modal.getByLabelText('Programme A'));
  fireEvent.click(modal.getByLabelText('Active'));
  fireEvent.change(modal.getByLabelText('Reporting Readiness'), { target: { value: 'not_ready' } });
  fireEvent.click(modal.getByRole('button', { name: 'Preview Batch' }));
  expect(await modal.findByText('Not included')).toBeTruthy();
  expect(fetcher.mock.calls[0][0]).toBe('/enrolment_api/ilr/batches/preview/');
  expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({ year: '2026-27', period: 'R01',
    export_type: 'diagnostic_filtered', filters: { programmes: ['Programme A'], programme_statuses: ['Active'], readiness: 'not_ready' } });
  expect((modal.getByRole('button', { name: 'Generate ILR Batch' }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(modal.getByRole('button', { name: 'Not ready' }));
  expect(await modal.findByText('Enter a ULN.')).toBeTruthy();
  fireEvent(screen.getByRole('dialog', { name: 'Reporting readiness details' }), new Event('cancel', { bubbles: true }));
  expect(screen.getByRole('dialog', { name: 'Batch preview' })).toBeTruthy();
  expect(screen.queryByRole('dialog', { name: 'Reporting readiness details' })).toBeNull();
  expect(fetcher).toHaveBeenCalledTimes(1);
});

it('shows region skeletons on cold load and for page changes without stale rows or extra reads', async () => {
  const first = deferred<ReturnType<typeof listing>>();
  const second = deferred<ReturnType<typeof listing>>();
  const urls: string[] = [];
  vi.mocked(readLearnerJson).mockImplementation((url) => {
    urls.push(url);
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
  expect(urls).toHaveLength(2);
  expect(screen.queryByLabelText('Provider')).toBeNull();
});

it('does not present prior filtered results while a new status filter loads', async () => {
  const filtered = deferred<ReturnType<typeof listing>>();
  let managementReads = 0;
  vi.mocked(readLearnerJson).mockImplementation(() => {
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

it('sends Programme Status and Reporting Status as independent ledger filters', async () => {
  const urls: string[] = [];
  vi.mocked(readLearnerJson).mockImplementation(async url => {
    urls.push(url);
    return listing('Synthetic One', 1) as never;
  });
  renderPage();
  await screen.findAllByText('Synthetic One');
  fireEvent.change(screen.getByLabelText('Programme Status'), { target: { value: 'Active' } });
  fireEvent.change(screen.getByLabelText('Reporting status'), { target: { value: 'qa_verified' } });
  fireEvent.click(screen.getByRole('button', { name: 'Apply filters' }));
  await waitFor(() => expect(urls).toHaveLength(2));
  const query = new URL(urls[1], 'http://localhost').searchParams;
  expect(query.get('programme_status')).toBe('Active');
  expect(query.get('status')).toBe('qa_verified');
  expect(screen.getByRole('button', { name: 'Preview batch' })).toBeTruthy();
});

it('keeps settled content during a same-query refresh and offers retry after a read error', async () => {
  const refreshing = deferred<ReturnType<typeof listing>>();
  const afterRetry = deferred<ReturnType<typeof listing>>();
  let managementReads = 0;
  vi.mocked(readLearnerJson).mockImplementation(() => {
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

it('shows the ledger and setup state without a configured provider', async () => {
  vi.mocked(readLearnerJson).mockResolvedValue({ ...listing('Unstarted Learner', 42),
    providers: null, reporting_setup: 'provider_missing',
    learners: [{ ...listing('Unstarted Learner', 42).learners[0], profile_id: null,
      candidate: null, status: 'reporting_not_started' }] } as never);
  renderPage();
  expect(await screen.findByText('Reporting setup required')).toBeTruthy();
  expect(screen.getByText(/No reporting identity has been approved/)).toBeTruthy();
  expect(within(screen.getByRole('table')).getByText('Unstarted Learner')).toBeTruthy();
  expect(screen.queryByLabelText('Provider')).toBeNull();
  expect(readLearnerJson).toHaveBeenCalledTimes(1);
  expect((screen.getByRole('button', { name: 'Preview batch' }) as HTMLButtonElement).disabled).toBe(true);
});

it('keeps existing reporting records visible when the current configuration is missing', async () => {
  vi.mocked(readLearnerJson).mockResolvedValue({ ...listing('Existing Learner', 17),
    reporting_setup: 'config_missing' } as never);
  renderPage();
  expect(await screen.findByText(/No approved reporting configuration currently covers/)).toBeTruthy();
  expect(within(screen.getByRole('table')).getByText('Existing Learner')).toBeTruthy();
  expect((screen.getByRole('button', { name: 'Preview batch' }) as HTMLButtonElement).disabled).toBe(true);
});

it('shows an administrator access state when management is denied', async () => {
  const { LearnerReadError } = await import('@/api/learnerRead');
  vi.mocked(readLearnerJson).mockRejectedValue(new LearnerReadError('Permission required', 403));
  renderPage();
  expect(await screen.findByText('ILR access required')).toBeTruthy();
  expect(readLearnerJson).toHaveBeenCalledTimes(1);
});

it('shows the empty state when no apprenticeship learners exist', async () => {
  vi.mocked(readLearnerJson).mockResolvedValue({ ...listing('', 0), learners: [],
    summary: { provider: { total: 0, locally_eligible: 0, validation_errors: 0,
      incomplete: 0, status_counts: {} }, filtered: { total: 0, locally_eligible: 0,
      validation_errors: 0, incomplete: 0, status_counts: {} } } } as never);
  renderPage();
  expect(await screen.findByText(/No apprenticeship learners are available/)).toBeTruthy();
});
