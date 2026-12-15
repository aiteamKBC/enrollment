import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { clearAllCachedResources, setCachedResourceScope } from '@/api/cachedRequest';
import { getYourModules, invalidateWizardLearningReads, peekYourModules } from '../api';

const response = (value: unknown) => new Response(JSON.stringify(value), {
  headers: { 'Content-Type': 'application/json' },
});
const fetcher = vi.fn();

beforeEach(() => {
  clearAllCachedResources();
  setCachedResourceScope('wizard-test-account-a');
  fetcher.mockReset().mockImplementation(async () => response({ status: 'ready', version: 1 }));
  vi.stubGlobal('fetch', fetcher);
});
afterEach(() => {
  setCachedResourceScope('');
  clearAllCachedResources();
  vi.unstubAllGlobals();
});

it('shares first-entry reads and restores an immediate revisit without another request', async () => {
  const args = ['apprenticeship', '41', 'programme-a:cohort-a'] as const;
  await Promise.all([getYourModules(...args), getYourModules(...args)]);
  expect(fetcher).toHaveBeenCalledTimes(1);
  expect(peekYourModules(...args)).toMatchObject({ status: 'ready' });
  await getYourModules(...args);
  expect(fetcher).toHaveBeenCalledTimes(1);
});

it('does not reuse another pathway, learner or authenticated account', async () => {
  await getYourModules('apprenticeship', '41', 'programme-a');
  await getYourModules('apprenticeship', '41', 'programme-b');
  await getYourModules('apprenticeship', '42', 'programme-a');
  expect(fetcher).toHaveBeenCalledTimes(3);
  setCachedResourceScope('wizard-test-account-b');
  expect(peekYourModules('apprenticeship', '41', 'programme-a')).toBeUndefined();
  await getYourModules('apprenticeship', '41', 'programme-a');
  expect(fetcher).toHaveBeenCalledTimes(4);
});

it('invalidates only the affected learner after a relevant successful change', async () => {
  await getYourModules('apprenticeship', '41', 'programme-a');
  await getYourModules('apprenticeship', '42', 'programme-a');
  invalidateWizardLearningReads('apprenticeship', '41');
  await getYourModules('apprenticeship', '42', 'programme-a');
  expect(fetcher).toHaveBeenCalledTimes(2);
  await getYourModules('apprenticeship', '41', 'programme-a');
  expect(fetcher).toHaveBeenCalledTimes(3);
});
