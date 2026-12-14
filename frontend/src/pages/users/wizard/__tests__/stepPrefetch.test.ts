import { afterEach, expect, it, vi } from 'vitest';
import { mayPrefetchWizardStep, nextWizardStepSlug } from '../stepPrefetch';

afterEach(() => vi.restoreAllMocks());

it('selects only the next published step', () => {
  const visible = [{ slug: 'introduction' }, { slug: 'plr' }, { slug: 'next-steps' }];
  expect(nextWizardStepSlug(visible, 0)).toBe('plr');
  expect(nextWizardStepSlug(visible, 1)).toBe('next-steps');
  expect(nextWizardStepSlug(visible, 2)).toBeNull();
});

it('defers work when the document, network or device is constrained', () => {
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
  const client = navigator as Navigator & { connection?: { saveData?: boolean; effectiveType?: string }; deviceMemory?: number };
  Object.defineProperty(client, 'connection', { configurable: true, value: { saveData: true } });
  expect(mayPrefetchWizardStep()).toBe(false);
  Object.defineProperty(client, 'connection', { configurable: true, value: { effectiveType: '2g' } });
  expect(mayPrefetchWizardStep()).toBe(false);
  Object.defineProperty(client, 'connection', { configurable: true, value: { effectiveType: '4g' } });
  Object.defineProperty(client, 'deviceMemory', { configurable: true, value: 2 });
  expect(mayPrefetchWizardStep()).toBe(false);
  Object.defineProperty(client, 'deviceMemory', { configurable: true, value: 4 });
  expect(mayPrefetchWizardStep()).toBe(true);
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
  expect(mayPrefetchWizardStep()).toBe(false);
  Reflect.deleteProperty(client, 'connection');
  Reflect.deleteProperty(client, 'deviceMemory');
});
