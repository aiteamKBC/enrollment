import { afterEach, expect, it, vi } from 'vitest';
import { clearAllCachedResources, createCachedResource, setCachedResourceScope } from '../cachedRequest';

afterEach(() => { setCachedResourceScope(''); clearAllCachedResources(); });

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

it('shares concurrent reads but does not let an invalidated response refill the cache', async () => {
  const first = deferred<string>();
  const second = deferred<string>();
  const fetcher = vi.fn()
    .mockImplementationOnce(() => first.promise)
    .mockImplementationOnce(() => second.promise);
  const resource = createCachedResource('phase4-inflight', fetcher);
  setCachedResourceScope('account:one');
  const oldA = resource.read('learner:41');
  const oldB = resource.read('learner:41');
  expect(fetcher).toHaveBeenCalledTimes(1);
  resource.invalidate('learner:41');
  const current = resource.read('learner:41');
  first.resolve('old');
  await expect(oldA).resolves.toBe('old');
  await expect(oldB).resolves.toBe('old');
  expect(resource.peek('learner:41')).toBeUndefined();
  second.resolve('current');
  await expect(current).resolves.toBe('current');
  expect(resource.peek('learner:41')).toBe('current');
});

it('isolates same-key reads between accounts and rejects failed responses without caching them', async () => {
  const prior = deferred<string>();
  const fetcher = vi.fn()
    .mockImplementationOnce(() => prior.promise)
    .mockResolvedValueOnce('account two')
    .mockRejectedValueOnce(new Error('temporary failure'))
    .mockResolvedValueOnce('recovered');
  const resource = createCachedResource('phase4-identity', fetcher);
  setCachedResourceScope('account:one');
  const old = resource.read('same-url');
  setCachedResourceScope('account:two');
  expect(await resource.read('same-url')).toBe('account two');
  prior.resolve('account one');
  await old;
  expect(resource.peek('same-url')).toBe('account two');
  resource.invalidate('same-url');
  await expect(resource.read('same-url')).rejects.toThrow('temporary failure');
  expect(resource.peek('same-url')).toBeUndefined();
  expect(await resource.read('same-url')).toBe('recovered');
});
