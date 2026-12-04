import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import { ProgrammeDetails } from './ProgrammeDetails';
import type { Programme } from './catalogApi';

vi.mock('@/features/programme-suitability/api', () => ({ prefetchAssessmentSecurity: async () => ({ csrfToken: 'fixture' }) }));
const programme = { id: 'p1', revision: 4, source_system: 'lms', archived_at: null, description: 'Existing description', epao: 'Existing EPA' } as Programme;
afterEach(() => vi.unstubAllGlobals());

it('edits and saves every details field for an imported programme using its revision', async () => {
  const fetch = vi.fn(async (_url: RequestInfo | URL, _options?: RequestInit) => new Response(JSON.stringify({ ...programme, revision: 5, epao: 'Updated EPA' }), { status: 200 }));
  vi.stubGlobal('fetch', fetch);
  const saved = vi.fn(); const dirty = vi.fn(); const busy = vi.fn();
  const user = userEvent.setup();
  render(<ProgrammeDetails programme={programme} onSaved={saved} onDirtyChange={dirty} onBusyChange={busy} />);
  expect(screen.getByText('Registration number')).toBeVisible();
  await user.click(screen.getByRole('button', { name: 'Edit programme details' }));
  const fields = { Description: 'Updated description', Standard: 'ST0596 v1.0', 'End-point assessment organisation': 'Updated EPA',
    'Registration number': 'REG-42', Address: 'Street address', Telephone: '+44 1234', Website: 'https://example.org' };
  for (const [label, value] of Object.entries(fields)) {
    await user.clear(screen.getByLabelText(label)); await user.type(screen.getByLabelText(label), value);
  }
  await user.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(saved).toHaveBeenCalledOnce());
  expect(fetch.mock.calls[0][0]).toContain('/programmes/p1/details/');
  const options = fetch.mock.calls[0][1]!;
  expect(options.method).toBe('PATCH'); expect(new Headers(options.headers).get('If-Match')).toBe('"4"');
  expect(JSON.parse(String(options.body))).toEqual({ description: 'Updated description', epao: 'Updated EPA', epao_registration_number: 'REG-42',
    epao_address: 'Street address', epao_telephone: '+44 1234', epao_website: 'https://example.org', standard: 'ST0596 v1.0', custom_fields: [] });
  expect(dirty).toHaveBeenLastCalledWith(false); expect(busy).toHaveBeenLastCalledWith(false);
});

it('adds named fields, shows saved values, edits and removes them, and discards unsaved additions', async () => {
  const fetch = vi.fn(async (_url: RequestInfo | URL, options?: RequestInit) => new Response(JSON.stringify({
    ...programme, ...JSON.parse(String(options?.body)), revision: 5,
  }), { status: 200 }));
  vi.stubGlobal('fetch', fetch);
  const user = userEvent.setup(); const onSaved = vi.fn(); const onDirtyChange = vi.fn(); const onBusyChange = vi.fn();
  const { rerender } = render(<ProgrammeDetails programme={programme} {...{ onSaved, onDirtyChange, onBusyChange }} />);
  await user.click(screen.getByRole('button', { name: 'Edit programme details' }));
  for (const [index, label, value] of [[1, 'Awarding body', 'Example body'], [2, 'Reference', 'REF-42']] as const) {
    await user.click(screen.getByRole('button', { name: 'Add field' }));
    await user.type(screen.getByLabelText(`Field name ${index}`), label);
    await user.type(screen.getByLabelText(`Field value ${index}`), value);
  }
  await user.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
  const saved = onSaved.mock.calls[0][0] as Programme;
  expect(saved.custom_fields).toEqual([{ label: 'Awarding body', value: 'Example body' }, { label: 'Reference', value: 'REF-42' }]);
  rerender(<ProgrammeDetails programme={saved} {...{ onSaved, onDirtyChange, onBusyChange }} />);
  expect(screen.getByText('Awarding body')).toBeVisible(); expect(screen.getByText('REF-42')).toBeVisible();
  await user.click(screen.getByRole('button', { name: 'Edit programme details' }));
  await user.click(screen.getByRole('button', { name: 'Remove custom field 1' }));
  expect(screen.getByLabelText('Field name 1')).toHaveValue('Reference');
  await user.clear(screen.getByLabelText('Field value 1')); await user.type(screen.getByLabelText('Field value 1'), 'Updated');
  await user.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(2));
  expect(onSaved.mock.calls[1][0].custom_fields).toEqual([{ label: 'Reference', value: 'Updated' }]);
  await user.click(screen.getByRole('button', { name: 'Edit programme details' }));
  await user.click(screen.getByRole('button', { name: 'Add field' }));
  await user.click(screen.getByRole('button', { name: 'Cancel' }));
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(saved.custom_fields).toHaveLength(2);
});

it('cancels without saving and retains entered details when saving fails', async () => {
  const fetch = vi.fn(async () => new Response(JSON.stringify({ error: 'Another change was saved. Reload and try again.' }), { status: 409 }));
  vi.stubGlobal('fetch', fetch); const user = userEvent.setup(); const saved = vi.fn();
  render(<ProgrammeDetails programme={programme} onSaved={saved} onDirtyChange={vi.fn()} onBusyChange={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Edit programme details' }));
  await user.type(screen.getByLabelText('Registration number'), 'discarded');
  await user.click(screen.getByRole('button', { name: 'Cancel' }));
  expect(fetch).not.toHaveBeenCalled();
  await user.click(screen.getByRole('button', { name: 'Edit programme details' }));
  expect(screen.getByLabelText('Registration number')).toHaveValue('');
  await user.type(screen.getByLabelText('Registration number'), 'retained');
  await user.click(screen.getByRole('button', { name: 'Save changes' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('Another change was saved');
  expect(screen.getByLabelText('Registration number')).toHaveValue('retained');
  expect(saved).not.toHaveBeenCalled();
});
