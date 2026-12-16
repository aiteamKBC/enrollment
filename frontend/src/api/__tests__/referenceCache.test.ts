import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { clearAllCachedResources, setCachedResourceScope } from '../cachedRequest';
import { fetchCohorts, fetchGroups, fetchProgrammes, invalidateCurriculumLookups } from '../curriculum';
import { createOrganisation, listEmployers, listOrganisations, updateEmployer } from '../employers';

beforeEach(() => { setCachedResourceScope('account:one'); clearAllCachedResources(); });
afterEach(() => { setCachedResourceScope(''); clearAllCachedResources(); vi.unstubAllGlobals(); });

it('keys curriculum lists by programme and cohort and invalidates them after catalogue writes', async () => {
  const calls: string[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    calls.push(url);
    return new Response(JSON.stringify({ results: [url] }), { status: 200 });
  }));
  await Promise.all([fetchProgrammes(), fetchProgrammes()]);
  await fetchCohorts('Programme A');
  await fetchCohorts('Programme B');
  await fetchGroups('Programme A', 'Cohort 1');
  await fetchGroups('Programme A', 'Cohort 2');
  expect(calls).toHaveLength(5);
  await fetchProgrammes();
  expect(calls).toHaveLength(5);
  invalidateCurriculumLookups();
  await fetchProgrammes();
  expect(calls).toHaveLength(6);
});

it('rejects an invalid curriculum reference list before it reaches a page render', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({}), { status: 200 })));
  await expect(fetchProgrammes()).rejects.toThrow('curriculum reference response is invalid');
});

it('keeps search and page results separate and refreshes organisation/employer lists after writes', async () => {
  const gets: string[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method || 'GET';
    if (method === 'GET') {
      gets.push(url);
      return new Response(JSON.stringify(url.includes('/employers/')
        ? { count: 0, results: [] }
        : { count: 0, page: 1, pageSize: 20, results: [] }), { status: 200 });
    }
    if (url.includes('/employers/')) return new Response(JSON.stringify({ id: '9', employerGroupIds: ['1'] }), { status: 200 });
    return new Response(JSON.stringify({ id: '1', type: 'Other Organisation' }), { status: 200 });
  }));
  await Promise.all([listOrganisations({ search: 'alpha', page: 1 }), listOrganisations({ search: 'alpha', page: 1 })]);
  await listOrganisations({ search: 'beta', page: 1 });
  await listOrganisations({ search: 'alpha', page: 2 });
  await listEmployers();
  await listEmployers();
  expect(gets).toHaveLength(4);
  await createOrganisation({ name: 'Synthetic' });
  await listOrganisations({ search: 'alpha', page: 1 });
  expect(gets).toHaveLength(5);
  await updateEmployer('9', { firstName: 'Changed' });
  await listEmployers();
  expect(gets).toHaveLength(6);
  await listOrganisations({ search: 'alpha', page: 1 });
  expect(gets).toHaveLength(7);
  setCachedResourceScope('account:two');
  await listOrganisations({ search: 'alpha', page: 1 });
  expect(gets).toHaveLength(8);
});
