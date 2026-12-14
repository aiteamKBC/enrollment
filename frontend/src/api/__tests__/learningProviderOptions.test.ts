import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { clearAllCachedResources, setCachedResourceScope } from '../cachedRequest';
import {
  fetchDefaultLearningProvider, fetchOrganisation, listLearningProviders, updateOrganisation,
} from '../employers';

const calls = vi.fn(async (url: string, init?: RequestInit) => {
  const body = init?.method === 'PATCH'
    ? { id: '12', name: 'Renamed Provider', type: 'Training Provider' }
    : url.includes('providerView=default')
      ? { provider: { id: '12', name: 'Default Provider', ukprn: '', isDefault: true } }
      : url.includes('providerView=eligible')
        ? { count: 1, page: 1, pageSize: 10, results: [{ id: '12', name: 'Default Provider', ukprn: '', isDefault: true }] }
        : { id: '12', name: 'Saved Provider', ukprn: '' };
  return new Response(JSON.stringify(body), { status: 200 });
});

beforeEach(() => {
  clearAllCachedResources();
  setCachedResourceScope('staff-one');
  vi.stubGlobal('fetch', calls);
  calls.mockClear();
});
afterEach(() => { clearAllCachedResources(); vi.unstubAllGlobals(); });

it('shares default, page and saved-by-id reads independently within one identity', async () => {
  await Promise.all([fetchDefaultLearningProvider(), fetchDefaultLearningProvider()]);
  await Promise.all([listLearningProviders('', 1), listLearningProviders('', 1)]);
  await Promise.all([fetchOrganisation('12'), fetchOrganisation('12')]);
  expect(calls).toHaveBeenCalledTimes(3);
  expect(calls.mock.calls.map(([url]) => url)).toEqual([
    '/learner_api/organisations/?providerView=default',
    '/learner_api/organisations/?providerView=eligible&page=1',
    '/learner_api/organisations/12/',
  ]);
});

it('invalidates provider options and saved-by-id reads after an organisation update', async () => {
  await fetchDefaultLearningProvider();
  await listLearningProviders();
  await fetchOrganisation('12');
  await updateOrganisation('12', { name: 'Renamed Provider' });
  await fetchDefaultLearningProvider();
  await listLearningProviders();
  await fetchOrganisation('12');
  expect(calls).toHaveBeenCalledTimes(7);
});

it('does not share provider results across authenticated identities', async () => {
  await fetchDefaultLearningProvider();
  setCachedResourceScope('staff-two');
  await fetchDefaultLearningProvider();
  expect(calls).toHaveBeenCalledTimes(2);
});
