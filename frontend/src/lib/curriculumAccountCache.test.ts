import { afterEach, expect, it, vi } from 'vitest';
import { setCachedResourceScope } from '@/api/cachedRequest';
import { fetchProgrammes } from '@/api/curriculum';
import { clearCurriculumGetCache, fetchCurriculumJson } from './curriculumApi';

afterEach(() => {
  setCachedResourceScope('');
  clearCurriculumGetCache();
  vi.unstubAllGlobals();
});

it('drops curriculum snapshots when account access changes', async () => {
  let requestCount = 0;
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ results: [++requestCount] }), { status: 200 })));
  setCachedResourceScope('staff:one');
  const path = '/curriculum/groups/';
  expect(await fetchCurriculumJson<{ results: number[] }>(path)).toEqual({ results: [1] });
  expect(await fetchCurriculumJson<{ results: number[] }>(path)).toEqual({ results: [1] });
  setCachedResourceScope('staff:two');
  expect(await fetchCurriculumJson<{ results: number[] }>(path)).toEqual({ results: [2] });
});

it('does not repopulate curriculum cache with a prior account request', async () => {
  let finishOld!: (value: Response) => void;
  let calls = 0;
  vi.stubGlobal('fetch', vi.fn(() => {
    calls += 1;
    return calls === 1
      ? new Promise<Response>(resolve => { finishOld = resolve; })
      : Promise.resolve(new Response(JSON.stringify({ account: 'new' }), { status: 200 }));
  }));
  const path = '/curriculum/groups/';
  setCachedResourceScope('staff:one');
  const oldRequest = fetchCurriculumJson<{ account: string }>(path);
  setCachedResourceScope('staff:two');
  expect(await fetchCurriculumJson<{ account: string }>(path)).toEqual({ account: 'new' });
  finishOld(new Response(JSON.stringify({ account: 'old' }), { status: 200 }));
  await oldRequest;
  expect(await fetchCurriculumJson<{ account: string }>(path)).toEqual({ account: 'new' });
  expect(calls).toBe(2);
});

it('refreshes enrolment programme choices after a successful curriculum structure write', async () => {
  let programmeReads = 0;
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url === '/learner_api/curriculum/programmes/') {
      programmeReads += 1;
      return new Response(JSON.stringify({ results: [`Programme ${programmeReads}`] }), { status: 200 });
    }
    return new Response(JSON.stringify({ created: true }), { status: 200 });
  }));
  setCachedResourceScope('staff:one');
  expect(await fetchProgrammes()).toEqual(['Programme 1']);
  expect(await fetchProgrammes()).toEqual(['Programme 1']);
  await fetchCurriculumJson('/curriculum/programmes/', { method: 'POST', body: '{}' });
  expect(await fetchProgrammes()).toEqual(['Programme 2']);
});
