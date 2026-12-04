import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import { PricingWorkspace } from './CatalogPricing';
import { calculatePricing } from './catalogMath';
import type { Detail, Programme } from './catalogApi';

vi.mock('@/features/programme-suitability/api', () => ({ prefetchAssessmentSecurity: async () => ({ csrfToken: 'fixture' }) }));
const programme = { id: 'p1', revision: 4, source_system: 'lms', archived_at: null, total_cost: '27000.00', epa_cost: '1350.00',
  funding_band_maximum: '27000.00', lecture_hours: '2.50' } as Programme;
const detail: Detail = { programme, cohorts: [], groups: [], modules: [], deliveries: [], ksbs: [] };
afterEach(() => vi.unstubAllGlobals());

it('saves corrected EPA pricing using the current revision and returns the new programme', async () => {
  const fetch = vi.fn(async (_url: RequestInfo | URL, options?: RequestInit) => new Response(JSON.stringify(options?.method === 'PATCH'
    ? { ...programme, ...JSON.parse(String(options.body)), revision: 5 }
    : { pricing: calculatePricing(programme) }), { status: 200 }));
  vi.stubGlobal('fetch', fetch);
  const onSaved = vi.fn(); const onDirtyChange = vi.fn(); const onBusyChange = vi.fn();
  render(<PricingWorkspace {...{ detail, onSaved, onDirtyChange, onBusyChange }} preview={false} revision={0} />);
  expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled();
  const user = userEvent.setup();
  await user.clear(screen.getByLabelText('EPA cost (GBP)'));
  await user.type(screen.getByLabelText('EPA cost (GBP)'), '3400');
  expect(screen.getByText('Unsaved changes')).toBeVisible();
  expect(fetch.mock.calls.filter(([, options]) => options?.method === 'PATCH')).toHaveLength(0);
  await user.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
  const [url, options] = fetch.mock.calls.find(([, options]) => options?.method === 'PATCH')!;
  expect(url).toContain('/programmes/p1/pricing/');
  expect(new Headers(options?.headers).get('If-Match')).toBe('"4"');
  expect(JSON.parse(String(options?.body)).epa_cost).toBe('3400.00');
  expect(onSaved.mock.calls[0][0].epa_cost).toBe('3400.00');
  expect(onDirtyChange).toHaveBeenLastCalledWith(false); expect(onBusyChange).toHaveBeenLastCalledWith(false);
});

it('retains entered pricing after a failed save and resets without a write', async () => {
  const fetch = vi.fn(async (_url: RequestInfo | URL, options?: RequestInit) => new Response(JSON.stringify(options?.method === 'PATCH'
    ? { error: 'Another change was saved. Reload and try again.' } : { pricing: calculatePricing(programme) }), { status: options?.method === 'PATCH' ? 409 : 200 }));
  vi.stubGlobal('fetch', fetch); const onSaved = vi.fn();
  render(<PricingWorkspace detail={detail} onSaved={onSaved} onDirtyChange={vi.fn()} onBusyChange={vi.fn()} preview={false} revision={0} />);
  fireEvent.change(screen.getByLabelText('EPA cost (GBP)'), { target: { value: '3400' } });
  const user = userEvent.setup(); await user.click(screen.getByRole('button', { name: 'Save changes' }));
  expect(await screen.findByText('Another change was saved. Reload and try again.')).toBeVisible();
  expect(screen.getByLabelText('EPA cost (GBP)')).toHaveValue(3400);
  expect(onSaved).not.toHaveBeenCalled();
  await user.click(screen.getByRole('button', { name: 'Reset inputs' }));
  expect(screen.getByLabelText('EPA cost (GBP)')).toHaveValue(1350);
  expect(fetch.mock.calls.filter(([, options]) => options?.method === 'PATCH')).toHaveLength(1);
});
