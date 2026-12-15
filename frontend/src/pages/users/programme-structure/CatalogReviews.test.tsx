import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import { CatalogReviews, type ProgrammeReview, type ReviewsResult } from './CatalogReviews';
import { catalogueSearch, catalogueView, sections } from './catalogNavigation';
import type { Programme } from './catalogApi';

vi.mock('@/features/programme-suitability/api', () => ({ prefetchAssessmentSecurity: async () => ({ csrfToken: 'fixture' }) }));
const programme = { id: 'fixture-programme', name: 'Fixture programme' } as Programme;
const result: ReviewsResult = {
  state: 'ready', programme_id: programme.id, source_programme_id: 'verified-source', source_branch: 'lms-ideal-architecture', last_synced_at: '2026-12-03T10:00:00Z',
  reviews: [{ id: 'r1', name: 'Fixture review', enabled: true, review_type_id: 't1', review_type: { id: 't1', name: 'Fixture type', code: 'FIXTURE' },
    recurrence_interval: 7, recurrence_unit: 'weeks', applicable_statuses: ['Active'], schedule_anchor_date: '2027-01-01', occurrence_count: 3,
    applicability: { condition: 'fixture' }, signature_participant: true, section_count: 1, actual_field_count: 1, field_count: 1,
    sections: [{ id: 's1', title: 'Fixture section', enabled: true, display_order: 1, estimated_minutes: 5,
      fields: [{ id: 'f1', title: 'Fixture question', field_type: 'list_item', required: true, display_order: 1, configuration: { options: ['Alpha', 'Beta'], validation: { minimum: 1 } }, parent_field_id: null, condition_value: null }] }],
  } as ProgrammeReview, { id: 'r2', name: 'Disabled review', enabled: false, review_type: null, recurrence_interval: 1, recurrence_unit: 'months', applicable_statuses: [], section_count: 0, actual_field_count: 0, field_count: 0, sections: [] } as unknown as ProgrammeReview],
};
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
afterEach(() => vi.unstubAllGlobals());

it('keeps the remaining programme sections in order and preserves navigation state', () => {
  expect(sections.map(s => s[1])).toEqual(['Overview', 'ILR Settings', 'Pricing breakdown', 'Cohorts', 'Curriculum', 'Reviews']);
  expect(catalogueView(catalogueSearch({ programmeId: 'stable-id', section: 'reviews' }))).toMatchObject({ programmeId: 'stable-id', section: 'reviews' });
  expect(catalogueView('?programme=stable-id&tab=ilr')).toMatchObject({ programmeId: 'stable-id', section: 'overview' });
});

it('loads only the selected programme and displays source statuses, counts and complete details', async () => {
  const fetch = vi.fn(async (_url: RequestInfo | URL, _options?: RequestInit) => json(result)); vi.stubGlobal('fetch', fetch);
  const user = userEvent.setup(); render(<CatalogReviews programme={programme} />);
  expect(screen.getByRole('status')).toHaveTextContent('Loading review information');
  await screen.findByText('Fixture review');
  expect(fetch.mock.calls[0][0]).toContain(`/programmes/${programme.id}/reviews/`);
  expect(screen.getByText('Every 7 weeks')).toBeVisible();
  expect(screen.getByText('Disabled', { exact: true })).toBeVisible();
  expect(screen.getByText(/Total reviews: 2/)).toHaveTextContent('Enabled reviews: 1 · Disabled reviews: 1');
  await user.click(screen.getByRole('button', { name: 'View details for Fixture review' }));
  const dialog = screen.getByRole('dialog');
  expect(within(dialog).getByText('Scheduling & Recurrence')).toBeVisible();
  await user.click(within(dialog).getByText('Fixture section · 1 fields'));
  expect(within(dialog).getByText('Required', { exact: true, selector: 'span' })).toBeVisible();
  expect(within(dialog).getByText(/"Alpha"/)).toHaveTextContent('Beta');
  expect(within(dialog).getByText('FIXTURE')).toBeVisible();
  expect(within(dialog).queryByRole('button', { name: /Edit|Delete|Publish/ })).not.toBeInTheDocument();
});

it('retains the successful cards and timestamp when syncing fails', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(json(result)).mockResolvedValueOnce(json({ error: 'Source connection unavailable', code: 'reviews_connection_unavailable' }, 503));
  vi.stubGlobal('fetch', fetch); const user = userEvent.setup(); render(<CatalogReviews programme={programme} />);
  await screen.findByText('Fixture review'); await user.click(screen.getByRole('button', { name: 'Sync Reviews' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('Source connection unavailable');
  expect(screen.getByText('Fixture review')).toBeVisible();
  expect(screen.getByText(/Last successful synchronisation/)).toBeVisible();
  expect(fetch.mock.calls[1][1].method).toBe('POST');
});

it('distinguishes a verified empty result from missing mapping and unavailable source', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ ...result, reviews: [] })));
  const instance = render(<CatalogReviews programme={programme} />);
  expect(await screen.findByText('No review templates available for this programme.')).toBeVisible(); instance.unmount();
  for (const message of ['This programme has no verified LMS programme mapping for Reviews.', 'LMS source table curriculum.review_fields is unavailable.']) {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ error: message }, 503)));
    const view = render(<CatalogReviews programme={programme} />);
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(screen.queryByText('No review templates available for this programme.')).not.toBeInTheDocument(); view.unmount();
  }
});

it('offers explicit initial synchronisation and keeps preview disconnected', async () => {
  const fetch = vi.fn().mockResolvedValue(json({ ...result, state: 'not_synced', reviews: [], last_synced_at: null })); vi.stubGlobal('fetch', fetch);
  const view = render(<CatalogReviews programme={programme} />);
  expect(await screen.findByText(/Review templates have not been imported/)).toBeVisible();
  expect(screen.getByRole('button', { name: 'Sync Reviews' })).toBeEnabled(); view.unmount(); fetch.mockClear();
  render(<CatalogReviews programme={programme} preview />);
  expect(screen.getByText(/Preview does not connect to LMS/)).toBeVisible(); expect(fetch).not.toHaveBeenCalled();
});
