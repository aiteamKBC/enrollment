import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { clearAllCachedResources, setCachedResourceScope } from '../cachedRequest';
import { fetchDirectorySupport } from '../directorySupport';
import { notifyStaffDirectoryChanged } from '../staffDirectoryEvents';
import { clearSharedGetJsonState } from '@/lib/sharedGetJson';

const query = { limit: 0, offset: 0, search: 'alpha', summary: 'all', statuses: ['Invited'] };
const answer = { count: 2, totalCount: 3, staffCount: 1, employerCount: 1, types: ['Tutor'], caseOwners: [], results: [] };

beforeEach(() => { setCachedResourceScope('staff:one'); clearAllCachedResources(); clearSharedGetJsonState(); });
afterEach(() => { setCachedResourceScope(''); clearAllCachedResources(); clearSharedGetJsonState(); vi.unstubAllGlobals(); });

it('shares a summary, separates filters, and refreshes after a staff change', async () => {
  const fetcher = vi.fn(async () => new Response(JSON.stringify(answer), { status: 200 }));
  vi.stubGlobal('fetch', fetcher);
  await Promise.all([fetchDirectorySupport(query), fetchDirectorySupport(query)]);
  await fetchDirectorySupport(query);
  expect(fetcher).toHaveBeenCalledTimes(1);
  await fetchDirectorySupport({ ...query, search: 'beta' });
  expect(fetcher).toHaveBeenCalledTimes(2);
  notifyStaffDirectoryChanged();
  await fetchDirectorySupport(query);
  expect(fetcher).toHaveBeenCalledTimes(3);
});

it('lets one caller leave a shared read and isolates the next account', async () => {
  let complete!: (response: Response) => void;
  const first = new Promise<Response>(resolve => { complete = resolve; });
  const fetcher = vi.fn()
    .mockImplementationOnce(() => first)
    .mockResolvedValueOnce(new Response(JSON.stringify({ ...answer, totalCount: 9 }), { status: 200 }));
  vi.stubGlobal('fetch', fetcher);
  const controller = new AbortController();
  const stopped = fetchDirectorySupport(query, controller.signal);
  const active = fetchDirectorySupport(query);
  controller.abort();
  await expect(stopped).rejects.toMatchObject({ name: 'AbortError' });
  complete(new Response(JSON.stringify(answer), { status: 200 }));
  await expect(active).resolves.toMatchObject({ totalCount: 3 });
  setCachedResourceScope('staff:two');
  await expect(fetchDirectorySupport(query)).resolves.toMatchObject({ totalCount: 9 });
  expect(fetcher).toHaveBeenCalledTimes(2);
});

it('reuses a full summary for the same matches and can refresh metadata explicitly', async () => {
  const fetcher = vi.fn(async () => new Response(JSON.stringify(answer), { status: 200 }));
  vi.stubGlobal('fetch', fetcher);
  await fetchDirectorySupport(query);
  await expect(fetchDirectorySupport({ ...query, includeMetadata: false })).resolves.toMatchObject({ count: 2 });
  expect(fetcher).toHaveBeenCalledTimes(1);

  await fetchDirectorySupport({ ...query, search: 'beta', includeMetadata: false });
  expect(fetcher).toHaveBeenLastCalledWith(expect.stringContaining('includeMetadata=false'), expect.anything());
  await fetchDirectorySupport(query, undefined, { revalidate: true });
  expect(fetcher).toHaveBeenCalledTimes(3);
});
