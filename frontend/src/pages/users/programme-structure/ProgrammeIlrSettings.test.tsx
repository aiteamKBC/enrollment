import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { readLearnerJson } from '@/api/learnerRead';
import { ProgrammeIlrSettings } from './ProgrammeIlrSettings';

vi.mock('@/api/learnerRead', () => ({ readLearnerJson: vi.fn() }));
vi.mock('@/features/programme-suitability/api', () => ({ prefetchAssessmentSecurity: async () => ({ csrfToken: 'test' }) }));
vi.mock('@/features/ilr-reference/api', () => ({ searchLarsAims: vi.fn() }));
afterEach(() => { vi.unstubAllGlobals(); vi.clearAllMocks(); });

it('keeps a legacy HTTP 200 response local to the tab and recovers on retry', async () => {
  vi.mocked(readLearnerJson).mockResolvedValueOnce({ draft: null, versions: [] })
    .mockResolvedValueOnce({ revision: 0, component: 'Z0001976', titles: { ZPROG001: 'Programme aim' } });
  render(<ProgrammeIlrSettings programmeId="apm" />);
  expect(await screen.findByRole('alert')).toHaveTextContent('server did not return ILR settings');
  expect(screen.queryByText('Save ILR settings')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
  expect(await screen.findByDisplayValue('Z0001976')).toBeVisible();
  expect(screen.queryByRole('alert')).toBeNull();
  expect(readLearnerJson).toHaveBeenCalledTimes(2);
});

it('renders an incomplete configuration without inventing a component or enabling an empty save', async () => {
  vi.mocked(readLearnerJson).mockResolvedValueOnce({ revision: 1, component: null, mapping: null, warnings: null });
  render(<ProgrammeIlrSettings programmeId="partial" />);
  expect(await screen.findByText('Component Learning Aim')).toBeVisible();
  expect(screen.getAllByText('Not recorded')).toHaveLength(3);
  expect(screen.getByText('Save ILR settings')).toBeDisabled();
});

it('uses matching aim cards, preserves the mapping and saves only the component and revision', async () => {
  const data = { revision: 2, component: 'Z0002040', mapping: {
    standard_code: '651', organisation: 'Assessment body', registration: 'EPA0051',
  }, titles: { ZPROG001: 'Programme title', Z0002040: 'Component title' }, warnings: ['Check LARS applicability'] };
  vi.mocked(readLearnerJson).mockResolvedValueOnce(data);
  const save = vi.fn().mockResolvedValueOnce(Response.json(data)).mockResolvedValueOnce(Response.json({ draft: null, versions: [] }));
  vi.stubGlobal('fetch', save);
  render(<ProgrammeIlrSettings programmeId="pcp" />);
  await screen.findByText('Programme Learning Aim');
  const cards = screen.getAllByRole('heading', { name: /Learning Aim/ }).map(h => h.closest('section')!);
  expect(cards).toHaveLength(2);
  for (const card of cards) {
    expect(Array.from(card.querySelectorAll('label'), l => l.firstChild?.textContent)).toEqual([
      'Aim type', 'Learning aim reference', 'Learning aim title', 'Programme type', 'Funding model',
      'Source of funding', 'Default completion status',
    ]);
  }
  expect(screen.getByDisplayValue('Component title')).toHaveAttribute('readonly');
  expect(screen.getByDisplayValue('Programme title')).toHaveAttribute('readonly');
  expect(screen.getByText('651')).toBeVisible();
  expect(screen.getByText('EPA0051')).toBeVisible();
  expect(screen.getByText(/Check LARS applicability/)).toBeVisible();
  const code = screen.getByDisplayValue('Z0002040');
  fireEvent.change(code, { target: { value: '' } });
  fireEvent.click(screen.getByText('Cancel'));
  expect(code).toHaveValue('Z0002040');
  fireEvent.click(screen.getByText('Save ILR settings'));
  const url = '/enrolment_api/programme-structure/catalog/programmes/pcp/ilr-template/?year=2026-27&settings=1';
  expect(readLearnerJson).toHaveBeenCalledWith(url, expect.objectContaining({ signal: expect.any(AbortSignal) }));
  await waitFor(() => expect(save).toHaveBeenCalledWith(url, expect.objectContaining({
    method: 'PUT', headers: expect.objectContaining({ 'If-Match': '"2"' }), body: JSON.stringify({ component: 'Z0002040' }),
  })));
  expect(await screen.findByText('ILR settings saved.')).toBeVisible();
  fireEvent.click(screen.getByText('Save ILR settings'));
  expect(await screen.findByRole('alert')).toHaveTextContent('server did not return ILR settings');
  expect(code).toHaveValue('Z0002040');
});
