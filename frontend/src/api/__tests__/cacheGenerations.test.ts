import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { clearAllCachedResources, clearCachedResourcesContaining, createCachedResource, invalidateCachedResource, startCacheMeasurement } from '../cachedRequest';
import { fetchWizardBootstrap, invalidateWizardCache, peekExtendedIlr, saveExtendedIlr, type ExtendedIlrResponse, type WizardBootstrapResponse } from '../extendedIlr';
import { peekKsbProfile } from '../curriculum';
import { invalidateEnrolmentBoard } from '../enrolmentUsers';
import { fetchSharedJsonGet } from '@/lib/sharedGetJson';
import { getAssessment, peekAssessment, primeAssessment, saveAssessment, saveReview } from '@/features/programme-suitability/api';
import type { AssessmentState } from '@/features/programme-suitability/types';
import type { IlrForm } from '@/pages/users/types';

const reads = vi.hoisted(() => vi.fn());
vi.mock('../learnerRead', () => ({ readLearnerJson: reads }));
function deferred<T>() {
  let resolve!: (data: T) => void;
  const promise = new Promise<T>(done => { resolve = done; });
  return { promise, resolve };
}
const response = (data: unknown) => new Response(JSON.stringify(data), { headers: { 'Content-Type': 'application/json' } });
const saved = { answers: {}, draft: {}, meta: {} } as ExtendedIlrResponse;
const bootstrap = { ilr: saved, board: { programme: { name: 'Synthetic' } }, ksbProfile: { standard: null, results: [] } } as unknown as WizardBootstrapResponse;
beforeEach(() => { clearAllCachedResources(); reads.mockReset(); });
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

describe('account and resource generations', () => {
  it('retains read deduplication, warm hits, and TTL expiry', async () => {
    vi.useFakeTimers();
    const pending = deferred<number>();
    const fetcher = vi.fn().mockReturnValueOnce(pending.promise).mockResolvedValue(2);
    const resource = createCachedResource('test', fetcher, 100, 1);
    const finish = startCacheMeasurement();
    const first = resource.read('x');
    expect(resource.read('x')).toBe(first);
    pending.resolve(1);
    expect(await first).toBe(1);
    for (let i = 0; i < 10; i++) expect(await resource.read('x')).toBe(1);
    expect(fetcher).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(101);
    expect(await resource.read('x')).toBe(2);
    expect(fetcher).toHaveBeenCalledTimes(2);
    await resource.read('y');
    resource.invalidate('y');
    expect(finish()).toEqual({ hits: 10, misses: 3, expired: 1, coalesced: 1, invalidations: 1, evictions: 1 });
  });

  it('coalesces live reads without retaining the completed payload', async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(1).mockResolvedValueOnce(2);
    const resource = createCachedResource('test-live', fetcher, 0);
    const first = resource.read('x');
    expect(resource.read('x')).toBe(first);
    expect(await first).toBe(1);
    expect(resource.peek('x', 30_000)).toBeUndefined();
    expect(await resource.read('x')).toBe(2);
  });

  it.each(['key', 'resource', 'registry', 'fragment'] as const)('rejects stale priming after %s invalidation', invalidation => {
    const resource = createCachedResource('test', async () => 1);
    const generation = resource.capture('learner/41');
    if (invalidation === 'key') resource.invalidate('learner/41');
    if (invalidation === 'resource') resource.invalidate();
    if (invalidation === 'registry') invalidateCachedResource('test');
    if (invalidation === 'fragment') clearCachedResourcesContaining('41');
    expect(resource.prime('learner/41', 1, generation)).toBe(false);
    expect(resource.peek('learner/41')).toBeUndefined();
  });

  it('does not repopulate on a delayed same-account read, or erase a newer pending read', async () => {
    const old = deferred<number>(); const next = deferred<number>();
    const fetcher = vi.fn().mockReturnValueOnce(old.promise).mockReturnValueOnce(next.promise);
    const resource = createCachedResource('test', fetcher);
    const first = resource.read('x');
    resource.invalidate('x');
    const second = resource.read('x');
    old.resolve(1); await first;
    expect(resource.peek('x')).toBeUndefined();
    expect(resource.read('x')).toBe(second);
    next.resolve(2); await second;
    expect(resource.peek('x')).toBe(2);
  });

  it('starts a fresh read after a Board save without discarding another learner’s board', async () => {
    const old = deferred<number>();
    const resource = createCachedResource('synthetic-board', vi.fn().mockResolvedValueOnce(3)
      .mockReturnValueOnce(old.promise).mockResolvedValueOnce(2));
    const target = '/learner_api/enrolment-users/41/';
    const unrelated = '/learner_api/enrolment-users/42/';
    await resource.read(unrelated);
    const pending = resource.read(target);
    invalidateEnrolmentBoard('41');
    expect(await resource.read(target)).toBe(2);
    old.resolve(1);
    await pending;
    expect(resource.peek(target)).toBe(2);
    expect(resource.peek(unrelated)).toBe(3);
  });

  it('isolates account switching and rejects the old account response', async () => {
    const old = deferred<number>();
    const fetcher = vi.fn().mockReturnValueOnce(old.promise).mockResolvedValue(2);
    const resource = createCachedResource('test', fetcher);
    const first = resource.read('x');
    const rejected = expect(first).rejects.toMatchObject({ name: 'AbortError' });
    clearAllCachedResources();
    expect(await resource.read('x')).toBe(2);
    old.resolve(1); await rejected;
    expect(resource.peek('x')).toBe(2);
  });

  it('rejects even a warm hit if logout happens before its microtask runs', async () => {
    const resource = createCachedResource('test', async () => 1);
    await resource.read('x');
    const hit = resource.read('x'); clearAllCachedResources();
    await expect(hit).rejects.toMatchObject({ name: 'AbortError' });
  });

  it('bounds primed entries and scopes key invalidation to the affected learner', () => {
    const resource = createCachedResource('test', async () => 1, 1000, 2);
    const unrelated = resource.capture('other');
    resource.invalidate('learner/41');
    expect(resource.prime('other', 1, unrelated)).toBe(true);
    for (const key of ['a', 'b']) resource.prime(key, 2, resource.capture(key));
    expect(resource.peek('other')).toBeUndefined();
    expect(resource.peek('a')).toBe(2);
    expect(resource.peek('b')).toBe(2);
  });

  it.each(['logout', 'save', 'invalidate'] as const)('prevents delayed bootstrap hydration after %s', async action => {
    const pending = deferred<WizardBootstrapResponse>(); reads.mockReturnValue(pending.promise);
    const first = fetchWizardBootstrap('apprenticeship', '41');
    const rejected = expect(first).rejects.toMatchObject({ name: 'AbortError' });
    if (action === 'logout') clearAllCachedResources();
    else if (action === 'save') {
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(saved)));
      await saveExtendedIlr('apprenticeship', '41', {} as IlrForm);
    } else invalidateWizardCache('apprenticeship', '41');
    pending.resolve(bootstrap); await rejected;
    expect(peekExtendedIlr('apprenticeship', '41')).toEqual(action === 'save' ? saved : undefined);
    expect(peekKsbProfile('Synthetic')).toBeUndefined();
  });

  it('hydrates a current bootstrap without a second GET', async () => {
    reads.mockResolvedValue(bootstrap);
    await fetchWizardBootstrap('apprenticeship', '41');
    expect(peekExtendedIlr('apprenticeship', '41')).toBe(saved);
    expect(peekKsbProfile('Synthetic')).toEqual(bootstrap.ksbProfile);
    expect(reads).toHaveBeenCalledTimes(1);
  });

  it('lets both deduplicated bootstrap consumers hydrate the same response', async () => {
    const pending = deferred<WizardBootstrapResponse>(); reads.mockReturnValue(pending.promise);
    const first = fetchWizardBootstrap('apprenticeship', '41');
    const second = fetchWizardBootstrap('apprenticeship', '41');
    pending.resolve(bootstrap);
    expect(await Promise.all([first, second])).toEqual([bootstrap, bootstrap]);
    expect(reads).toHaveBeenCalledTimes(1);
    expect(peekExtendedIlr('apprenticeship', '41')).toBe(saved);
  });

  it.each(['logout', 'invalidate', 'newer-write'] as const)('does not prime delayed write responses after %s', async action => {
    const pending = deferred<Response>();
    vi.stubGlobal('fetch', vi.fn().mockReturnValueOnce(pending.promise).mockResolvedValue(response({ ...saved, draft: { new: true } })));
    const first = saveExtendedIlr('apprenticeship', '41', {} as IlrForm);
    const rejected = expect(first).rejects.toMatchObject({ name: 'AbortError' });
    if (action === 'logout') clearAllCachedResources();
    else if (action === 'invalidate') invalidateWizardCache('apprenticeship', '41');
    else await saveExtendedIlr('apprenticeship', '41', {} as IlrForm);
    pending.resolve(response(saved)); await rejected;
    // An ambiguous same-account completion invalidates conservatively; it never
    // overwrites a newer response with the old request's snapshot.
    expect(peekExtendedIlr('apprenticeship', '41')).toBeUndefined();
  });

  it('sends the answer revision and mutation ID and leaves the cache empty on conflict', async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(
      JSON.stringify({ error: 'Answers changed elsewhere.', code: 'answers_revision_conflict', answersRevision: '2' }),
      { status: 409, headers: { 'Content-Type': 'application/json' } },
    ));
    vi.stubGlobal('fetch', fetcher);
    const versioning = { expectedAnswersRevision: '1', mutationId: '8c1d7c67-daa1-4e5e-83f1-84906f391cf0' };
    await expect(saveExtendedIlr('apprenticeship', '41', {} as IlrForm, undefined, versioning))
      .rejects.toMatchObject({ name: 'WizardAnswerConflict', message: 'Answers changed elsewhere.' });
    expect(JSON.parse(fetcher.mock.calls[0][1].body)).toMatchObject(versioning);
    expect(fetcher).toHaveBeenCalledOnce();
    expect(peekExtendedIlr('apprenticeship', '41')).toBeUndefined();
  });

  it('protects unknown-destination hydration against simultaneous invalidation', () => {
    const resource = createCachedResource('test', async () => 1);
    const unknownDestination = resource.capture();
    resource.invalidate('x'); resource.invalidate('y');
    expect(resource.prime('x', 1, unknownDestination)).toBe(false);
  });

  it('does not share an in-flight raw GET with a different account', async () => {
    const pending = deferred<Response>();
    const fetcher = vi.fn().mockReturnValueOnce(pending.promise).mockResolvedValue(response({ account: 'B' }));
    vi.stubGlobal('fetch', fetcher);
    const first = fetchSharedJsonGet('/synthetic');
    const rejected = expect(first).rejects.toMatchObject({ name: 'AbortError' });
    clearAllCachedResources();
    expect(await fetchSharedJsonGet('/synthetic')).toEqual({ account: 'B' });
    pending.resolve(response({ account: 'A' })); await rejected;
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it('rejects delayed assessment acceptance after logout', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response({ revision: 1 })));
    const assessment = await getAssessment('apprenticeship', '41');
    clearAllCachedResources();
    expect(primeAssessment('apprenticeship', '41', undefined, assessment)).toBe(false);
  });

  it('keeps normal assessment save and subsequent UI acceptance cacheable', async () => {
    vi.stubGlobal('fetch', vi.fn().mockImplementation((url: string) => Promise.resolve(response(
      url.includes('csrf') ? { csrfToken: 'synthetic' } : { revision: 2 }))));
    const assessment = await saveAssessment('apprenticeship', '41', { revision: 1 } as AssessmentState, {});
    expect(primeAssessment('apprenticeship', '42', undefined, assessment)).toBe(false);
    expect(primeAssessment('apprenticeship', '41', undefined, assessment)).toBe(true);
    expect(await getAssessment('apprenticeship', '41')).toBe(assessment);
  });

  it.each(['save', 'review'] as const)('does not invalidate the new account between request parsing and %s acceptance', async operation => {
    const accountB = { revision: 99 } as AssessmentState;
    const cache = createCachedResource<AssessmentState>('programme-suitability', async () => accountB);
    const key = JSON.stringify(['apprenticeship', '41', 'current']);
    vi.stubGlobal('fetch', vi.fn().mockImplementation((url: string) => {
      if (url.includes('csrf')) return Promise.resolve(response({ csrfToken: 'synthetic' }));
      return Promise.resolve({ ok: true, status: 200, text: () => ({
        then: (resolve: (text: string) => void) => {
          resolve(JSON.stringify({ revision: 2 }));
          // Parsing's continuation runs first; the outer save resumes after
          // this account switch. Both async boundaries must be protected.
          queueMicrotask(() => {
            clearAllCachedResources();
            cache.prime(key, accountB, cache.capture(key));
          });
        },
      }) } as unknown as Response);
    }));
    const pending = operation === 'save'
      ? saveAssessment('apprenticeship', '41', { revision: 1 } as AssessmentState, {})
      : saveReview('apprenticeship', '41', 1, 'reviewed', '', 'Synthetic');
    await expect(pending).rejects.toMatchObject({ name: 'AbortError' });
    expect(peekAssessment('apprenticeship', '41')).toBe(accountB);
  });
});
