import { afterEach, expect, it, vi } from 'vitest';
import { clearSharedGetJsonState, fetchSharedJsonGet } from './sharedGetJson';

afterEach(() => { clearSharedGetJsonState(); vi.unstubAllGlobals(); });

it('lets one caller abort without cancelling an identical request needed by another', async () => {
  let resolve!: (response: Response) => void;
  const pending = new Promise<Response>(yes => { resolve = yes; });
  const fetcher = vi.fn(() => pending);
  vi.stubGlobal('fetch', fetcher);
  const controller = new AbortController();
  const stopped = fetchSharedJsonGet('/synthetic/reference/', { signal: controller.signal });
  const active = fetchSharedJsonGet('/synthetic/reference/');
  controller.abort();
  await expect(stopped).rejects.toMatchObject({ name: 'AbortError' });
  resolve(new Response(JSON.stringify({ value: 'current' }), { status: 200 }));
  await expect(active).resolves.toEqual({ value: 'current' });
  expect(fetcher).toHaveBeenCalledTimes(1);
});

it('does not share a prior account request after session state is cleared', async () => {
  let resolve!: (response: Response) => void;
  const old = new Promise<Response>(yes => { resolve = yes; });
  const fetcher = vi.fn()
    .mockImplementationOnce(() => old)
    .mockResolvedValueOnce(new Response(JSON.stringify({ account: 2 }), { status: 200 }));
  vi.stubGlobal('fetch', fetcher);
  const prior = fetchSharedJsonGet('/synthetic/reference/');
  clearSharedGetJsonState();
  await expect(fetchSharedJsonGet('/synthetic/reference/')).resolves.toEqual({ account: 2 });
  resolve(new Response(JSON.stringify({ account: 1 }), { status: 200 }));
  await expect(prior).resolves.toEqual({ account: 1 });
  expect(fetcher).toHaveBeenCalledTimes(2);
});

it.each([401, 403, 502])('retains HTTP status %s on a failed shared read', async status => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ detail: 'Unavailable' }), { status })));
  await expect(fetchSharedJsonGet('/synthetic/reference/')).rejects.toMatchObject({
    message: 'Unavailable', status,
  });
});
