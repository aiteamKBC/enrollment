import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { clearAllCachedResources, invalidateCachedResource } from '../cachedRequest';
import { dashboardTraining, peekTrainingModule, type DashboardTrainingPayload } from '../dashboardTraining';
import { captureWeeklyLearningWeek, invalidateWeeklyLearning, peekWeeklyLearningWeek, primeWeeklyLearningWeek, type WeeklyLearningDetail } from '../weeklyLearning';
import { peekWizardLayout, publishWizardLayout } from '../wizardLayout';
import type { WizardLayout } from '@/pages/users/wizard/layout/types';
const read = vi.hoisted(() => vi.fn());
const peek = vi.hoisted(() => vi.fn());
vi.mock('../learnerRead', () => ({ readLearnerJson: read, peekLearnerJson: peek,
  subscribeLearnerReadInvalidation: vi.fn(), withCallerSignal: (promise: Promise<unknown>) => promise,
  invalidateLearnerReads: vi.fn(), LearnerReadError: Error }));
function deferred<T>() {
  let resolve!: (data: T) => void;
  const promise = new Promise<T>(done => { resolve = done; });
  return { promise, resolve };
}
const response = (data: unknown) => new Response(JSON.stringify(data), { headers: { 'Content-Type': 'application/json' } });
beforeEach(() => { clearAllCachedResources(); read.mockReset(); peek.mockReset(); });
afterEach(() => vi.unstubAllGlobals());

it.each(['logout', 'invalidate'] as const)('guards delayed dashboard detail hydration after %s', async action => {
  const pending = deferred<DashboardTrainingPayload>();
  const data = { timeline: { modules: [], reviews: [] }, selectedModuleId: 'm', selectedModule: { id: 'm', detail: {}, activities: [] } } as unknown as DashboardTrainingPayload;
  read.mockReturnValue(pending.promise); peek.mockReturnValue(data);
  const loading = dashboardTraining.read('apprenticeship', '41');
  const rejected = action === 'logout' ? expect(loading).rejects.toMatchObject({ name: 'AbortError' }) : undefined;
  if (action === 'logout') clearAllCachedResources();
  else invalidateCachedResource('dashboard-training-modules');
  pending.resolve(data);
  if (rejected) await rejected; else await loading;
  expect(peekTrainingModule('apprenticeship', '41', 'm')).toBeUndefined();
});

it('retains current dashboard detail hydration', async () => {
  const data = { timeline: { modules: [], reviews: [] }, selectedModuleId: 'm', selectedModule: { id: 'm', detail: {}, activities: [] } } as unknown as DashboardTrainingPayload;
  read.mockResolvedValue(data); peek.mockReturnValue(data);
  await dashboardTraining.read('apprenticeship', '41');
  expect(peekTrainingModule('apprenticeship', '41', 'm')).toBe(data.selectedModule);
});

it.each(['logout', 'invalidate'] as const)('guards weekly priming after %s before any week was loaded', action => {
  const token = captureWeeklyLearningWeek('apprenticeship', '41', 'm', 'slot:m:1');
  if (action === 'logout') clearAllCachedResources();
  else invalidateWeeklyLearning('apprenticeship:41');
  const data = { id: '41', modules: [], weeks: [{ id: 'w', kind: 'live-session', moduleId: 'm', slotNumber: 1 }], selectedWeek: { weekId: 'w' } } as WeeklyLearningDetail;
  primeWeeklyLearningWeek('apprenticeship', '41', data, token);
  expect(peekWeeklyLearningWeek('apprenticeship', '41', 'm', 'slot:m:1')).toBeUndefined();
});

it.each(['logout', 'invalidate'] as const)('guards delayed layout publish after %s', async action => {
  const pending = deferred<Response>(); vi.stubGlobal('fetch', vi.fn().mockReturnValue(pending.promise));
  const publishing = publishWizardLayout({} as WizardLayout, 1);
  const rejected = expect(publishing).rejects.toMatchObject({ name: 'AbortError' });
  if (action === 'logout') clearAllCachedResources();
  else invalidateCachedResource('wizard-layout');
  pending.resolve(response({ version: 2 })); await rejected;
  expect(peekWizardLayout()).toBeUndefined();
  expect(peekWizardLayout({ kind: 'apprenticeship' })).toBeUndefined();
});

it('primes both current layout aliases after a successful publish', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response({ version: 2 })));
  const saved = await publishWizardLayout({} as WizardLayout, 1);
  expect(peekWizardLayout()).toBe(saved);
  expect(peekWizardLayout({ kind: 'apprenticeship' })).toBe(saved);
});
