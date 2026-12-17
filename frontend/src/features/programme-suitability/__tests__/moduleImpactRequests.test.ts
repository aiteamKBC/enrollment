import { beforeEach, expect, it, vi } from 'vitest';
import { clearAllCachedResources, invalidateCachedResource } from '@/api/cachedRequest';
import { getLearnerCatalogue, getModuleImpact } from '../skills-radar/catalogue/api';
import { getModules } from '../modules/api';

const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock('../api', () => ({ request: api.request, prefetchAssessmentSecurity: vi.fn() }));
beforeEach(() => { clearAllCachedResources(); api.request.mockReset(); });

it.each([getModules, getLearnerCatalogue])('reuses prefetched selection/catalogue data and shares a revalidation', async read => {
  let finish!: (value: unknown) => void;
  api.request.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
  const pending = [read('apprenticeship', 'synthetic'), read('apprenticeship', 'synthetic')];
  expect(api.request).toHaveBeenCalledTimes(1);
  finish({});
  await Promise.all(pending);
  api.request.mockResolvedValue({});
  await read('apprenticeship', 'synthetic');
  expect(api.request).toHaveBeenCalledTimes(1);
  await Promise.all([read('apprenticeship', 'synthetic', true), read('apprenticeship', 'synthetic', true)]);
  expect(api.request).toHaveBeenCalledTimes(2);
});

it('deduplicates simultaneous module reads without caching later visits or polling', async () => {
  let finish!: (data: unknown) => void;
  api.request.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
  const reads = Array.from({ length: 20 }, () => getModuleImpact('apprenticeship', '1631'));
  expect(api.request).toHaveBeenCalledTimes(1);
  expect(api.request).toHaveBeenCalledWith('/enrolment_api/skills-radar/apprenticeship/1631/module-impact/');
  const data = { status: 'ready', programmeId: 'MM_L6', modules: [] };
  finish(data);
  expect(await Promise.all(reads)).toEqual(Array(20).fill(data));
  api.request.mockResolvedValueOnce(data);
  await getModuleImpact('apprenticeship', '1631');
  expect(api.request).toHaveBeenCalledTimes(2);
});

it('separates learners and invalidates an in-flight previous programme read', async () => {
  let finish!: (data: unknown) => void;
  api.request.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
  const old = getModuleImpact('apprenticeship', '1631');
  invalidateCachedResource('skills-radar-module-impact', 'apprenticeship/1631');
  const current = { status: 'ready', programmeId: 'APM_L4', modules: [] };
  api.request.mockResolvedValue(current);
  expect(await getModuleImpact('apprenticeship', '1631')).toBe(current);
  expect(await getModuleImpact('apprenticeship', '1605')).toBe(current);
  expect(api.request).toHaveBeenCalledTimes(3);
  finish({ status: 'ready', programmeId: 'MM_L6', modules: [] });
  await old;
  expect(await getModuleImpact('apprenticeship', '1631')).toBe(current);
  expect(api.request).toHaveBeenCalledTimes(4);
});
