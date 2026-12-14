import { afterEach, expect, it, vi } from 'vitest';
import { exportOrganisationsInBackground } from '../employers';

vi.mock('@/features/programme-suitability/api', () => ({
  prefetchAssessmentSecurity: vi.fn(async () => ({ csrfToken: 'synthetic-csrf' })),
}));

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const json = (body: object, status: number) => new Response(JSON.stringify(body), {
  status, headers: { 'Content-Type': 'application/json' },
});

it.each([
  [409, 'background_exports_disabled'],
  [503, 'job_ledger_missing'],
] as const)('falls back only after explicit pre-acceptance %i (%s)', async (status, code) => {
  const fetcher = vi.fn(async (url: string) => url.includes('/jobs/organisations-export/')
    ? json({ code, fallbackAllowed: true }, status)
    : new Response('synthetic-workbook', { status: 200 }));
  vi.stubGlobal('fetch', fetcher);
  const states: string[] = [];
  const blob = await exportOrganisationsInBackground({}, value => states.push(value));
  expect(await blob.text()).toBe('synthetic-workbook');
  expect(fetcher).toHaveBeenCalledTimes(2);
  expect(String(fetcher.mock.calls[1][0])).toContain('/organisations/export/');
  expect(states).toEqual([]);
});

it('does not fall back after an ambiguous queue error', async () => {
  const fetcher = vi.fn(async () => json({ code: 'job_acceptance_uncertain' }, 503));
  vi.stubGlobal('fetch', fetcher);
  await expect(exportOrganisationsInBackground({}, vi.fn())).rejects.toThrow('Could not confirm');
  expect(fetcher).toHaveBeenCalledOnce();
});

it('does not repeat an accepted export when its worker or ledger becomes unavailable', async () => {
  const fetcher = vi.fn(async (url: string) => url.includes('/jobs/organisations-export/')
    ? json({ id: 'synthetic-job', status: 'queued' }, 202)
    : json({ code: 'job_ledger_unavailable' }, 503));
  vi.stubGlobal('fetch', fetcher);
  vi.spyOn(window, 'setTimeout').mockImplementation((callback) => {
    queueMicrotask(() => (callback as () => void)());
    return 1;
  });
  const states: string[] = [];
  await expect(exportOrganisationsInBackground({}, state => states.push(state))).rejects.toThrow('was accepted');
  expect(states).toEqual(['queued']);
  expect(fetcher).toHaveBeenCalledTimes(2);
  expect(fetcher.mock.calls.some(([url]) => String(url).includes('/organisations/export/'))).toBe(false);
});

it('leaves an accepted job pending when the worker does not claim it', async () => {
  const fetcher = vi.fn(async (url: string) => url.includes('/jobs/organisations-export/')
    ? json({ id: 'synthetic-job', status: 'queued' }, 202)
    : json({ status: 'queued', resultReady: false }, 200));
  vi.stubGlobal('fetch', fetcher);
  vi.spyOn(window, 'setTimeout').mockImplementation((callback) => {
    queueMicrotask(() => (callback as () => void)());
    return 1;
  });
  await expect(exportOrganisationsInBackground({}, vi.fn())).rejects.toThrow('still pending');
  expect(fetcher).toHaveBeenCalledTimes(241);
  expect(fetcher.mock.calls.some(([url]) => String(url).includes('/organisations/export/'))).toBe(false);
});
