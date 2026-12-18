import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { clearAllCachedResources, setCachedResourceScope } from '../cachedRequest';
import { fetchEnrolmentUsersPage } from '../enrolmentUsers';

const query = { limit: 8, offset: 0 };
const page = {
  count: 1, totalCount: 1, activeCount: 0,
  facets: { programmes: [], caseOwners: [], types: ['User'], cohorts: [], groups: [] },
  results: [{ id: '1', source: 'apprenticeship', name: 'Synthetic learner' }],
};

beforeEach(() => { setCachedResourceScope('synthetic-admin'); clearAllCachedResources(); });
afterEach(() => { setCachedResourceScope(''); clearAllCachedResources(); vi.unstubAllGlobals(); });

it('accepts the current bounded learner-directory contract', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(page), { status: 200 })));
  await expect(fetchEnrolmentUsersPage(query)).resolves.toMatchObject({ count: 1, totalCount: 1 });
});

it('requests and accepts a bounded result without whole-directory metadata', async () => {
  const resultsOnly = { count: page.count, results: page.results };
  const fetcher = vi.fn(async () => new Response(JSON.stringify(resultsOnly), { status: 200 }));
  vi.stubGlobal('fetch', fetcher);
  await expect(fetchEnrolmentUsersPage({ ...query, includeMetadata: false })).resolves.toEqual(resultsOnly);
  expect(fetcher).toHaveBeenCalledWith(expect.stringContaining('includeMetadata=false'), expect.anything());
});

it('reports an incompatible legacy response before its unbounded rows reach the page', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ count: 100, results: page.results }), { status: 200 })));
  await expect(fetchEnrolmentUsersPage(query)).rejects.toThrow('incompatible with this application version');
});

it('rejects a response with more rows than the requested page size', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ ...page, count: 9, totalCount: 9,
    results: Array.from({ length: 9 }, (_, index) => ({ id: String(index), source: 'apprenticeship' })) }), { status: 200 })));
  await expect(fetchEnrolmentUsersPage(query)).rejects.toThrow('incompatible with this application version');
});
