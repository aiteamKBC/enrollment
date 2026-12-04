import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import { CatalogLmsPanel } from '../programme-structure/CatalogLmsPanel';
import { CatalogModuleCountsEditor } from '../programme-structure/CatalogModuleCountsEditor';
import { CatalogKsbMapping } from '../programme-structure/CatalogKsbMapping';
import { CurriculumContent } from '../programme-structure/CatalogCurriculumContent';
import { catalogRequest, type CurriculumModule, type KsbMappingWeight, type Programme } from '../programme-structure/catalogApi';

vi.mock('../programme-structure/catalogApi', async importOriginal => {
  const actual = await importOriginal<typeof import('../programme-structure/catalogApi')>();
  return { ...actual, catalogRequest: vi.fn() };
});

const request = vi.mocked(catalogRequest);
const metrics = { query_count: 10, data_query_count: 8, rows_returned: 10500, payload_bytes: 2200000, payload_kb: 2148.44, execution_ms: 2180 };
const weight: KsbMappingWeight = {
  total_weight: '1060.00', mapping_count: 27, hard_count: 26, soft_count: 1, possible_count: 0,
  hard_weight: '1040.00', soft_weight: '20.00', possible_weight: '0',
  main_count: 26, secondary_count: 1, main_weight: '1040.00', secondary_weight: '20.00',
};
const preview = {
  snapshot: {
    programme: { id: 'PROG-ME-L4', name: 'Marketing Executive Level 4', code: 'PROG-ME-L4', level: 4,
      standard: 'ST0596', standard_version: '1.0', standard_resolution_required: false, standard_options: [], import_status: 'new' },
    cohorts: [{ id: 'c1', name: 'Feb 2027', start_date: '2027-01-01', training_end_date: '2028-01-31', source_status: 'active', import_status: 'new' }],
    groups: [{ id: 'g1', name: 'Group 1', import_status: 'new' }],
    modules: [{ id: 'm1', name: 'Social Media', sessions: 14, weekly_topics: Array(14), ksb_ids: Array(22),
      ksb_weights: {}, start_date: '2027-06-21', end_date: '2027-09-26', source_status: 'active',
      relationship: 'group_scheduled', source_curriculum: { hours_state: 'available', planned_otj_hours: '109.99', week_count: 14, weeks: [] },
      import_status: 'new' }],
    ksbs: [{ id: '130', code: 'B1', description: 'Behaviour', import_status: 'new' }],
    counts: { programmes: 1, cohorts: 1, groups: 1, modules: 1, scheduled_modules: 1, unassigned_modules: 0,
      weekly_topics: 14, components: 3, active_components: 2, ksbs: 33 },
  },
  preview_fingerprint: 'a'.repeat(64), can_import: false, link_schema_ready: false,
  existing_programme: null,
  conflicts: [], missing_fields: ['Apply migration 0019 before approving persistent LMS imports.'],
  metrics, performance_warnings: [],
};

afterEach(() => vi.clearAllMocks());

it('never requests LMS data on render or when merely opening the import panel', async () => {
  const user = userEvent.setup();
  render(<CatalogLmsPanel onImported={vi.fn()} onUpdated={vi.fn()} />);
  expect(request).not.toHaveBeenCalled();
  await user.click(screen.getByRole('button', { name: 'Import from LMS' }));
  expect(request).not.toHaveBeenCalled();
  expect(screen.getByText(/LMS access is read-only/)).toBeVisible();
});

it('shows bounded query metrics and blocks persistence until link migration is ready', async () => {
  request.mockResolvedValueOnce(preview);
  const user = userEvent.setup();
  render(<CatalogLmsPanel onImported={vi.fn()} onUpdated={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Import from LMS' }));
  await user.click(screen.getByRole('button', { name: 'Preview Import' }));
  expect(await screen.findByText('10 (8 data)')).toBeVisible();
  expect(screen.getByText('10500')).toBeVisible();
  expect(screen.getByText(/Apply migration 0019/)).toBeVisible();
  expect(screen.getByRole('button', { name: 'Approve & Import' })).toBeDisabled();
  expect(request).toHaveBeenCalledTimes(1);
  expect(request).toHaveBeenCalledWith('lms/preview/', { method: 'POST', data: { programme_id: 'PROG-ME-L4' } });
});

it('shows the preserved module schedule and planned OTJ total in import preview', async () => {
  request.mockResolvedValueOnce(preview);
  const user = userEvent.setup();
  render(<CatalogLmsPanel onImported={vi.fn()} onUpdated={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Import from LMS' }));
  await user.click(screen.getByRole('button', { name: 'Preview Import' }));
  const summary = await screen.findByText('Review module schedules and planned OTJ hours');
  await user.click(summary);
  expect(screen.getAllByText('2027-06-21').length).toBeGreaterThan(0);
  expect(screen.getAllByText('2027-09-26').length).toBeGreaterThan(0);
  expect(screen.getAllByText('109.99 hours').length).toBeGreaterThan(0);
});

it('explains duplicate weeks in preview while allowing the rest of the import', async () => {
  request.mockResolvedValueOnce({ ...preview, can_import: true, link_schema_ready: true, performance_warnings: [],
    missing_fields: ['Duplicate active week numbers 2, 5. Source data is preserved; this module is not scheduled.'],
    snapshot: { ...preview.snapshot, modules: [{ ...preview.snapshot.modules[0], source_curriculum: {
      ...preview.snapshot.modules[0].source_curriculum, scheduling_state: 'blocked_duplicate_weeks', duplicate_week_numbers: [2, 5],
    } }] } });
  const user = userEvent.setup();
  render(<CatalogLmsPanel onImported={vi.fn()} onUpdated={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Import from LMS' }));
  await user.click(screen.getByRole('button', { name: 'Preview Import' }));
  expect(await screen.findByText(/Duplicate active week numbers 2, 5/)).toBeVisible();
  await user.click(screen.getByText('Review module schedules and planned OTJ hours'));
  expect(screen.getByText('Scheduling paused: duplicate weeks')).toBeVisible();
});

it('shows both preserved source records with the same week number in a blocked curriculum', async () => {
  render(<CurriculumContent topics={[]} ksbs={[]} sourceCurriculum={{ scheduling_state: 'blocked_duplicate_weeks', duplicate_week_numbers: [2],
    weeks: [
      { id: 'original', week: 2, content: 'Original topic', source_status: 'active', planned_otj_hours: '1', hours_state: 'available', components: [] },
      { id: 'duplicate', week: 2, content: 'Other topic', source_status: 'active', planned_otj_hours: '2', hours_state: 'available', components: [] },
    ],
  }} />);
  expect(screen.getByRole('status')).toHaveTextContent('Scheduling paused: duplicate active week numbers 2');
  await userEvent.setup().click(screen.getByText('View preserved source weeks'));
  expect(screen.getByText(/Original topic/)).toBeVisible();
  expect(screen.getByText(/Other topic/)).toBeVisible();
});

it('shows source mapping totals in import preview without treating them as percentages', async () => {
  request.mockResolvedValueOnce({ ...preview, snapshot: {
    ...preview.snapshot, modules: [{ ...preview.snapshot.modules[0], ksb_weights: { '130': weight } }],
  } });
  const user = userEvent.setup();
  render(<CatalogLmsPanel onImported={vi.fn()} onUpdated={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Import from LMS' }));
  await user.click(screen.getByRole('button', { name: 'Preview Import' }));
  const summary = await screen.findByText('Review module KSB mapping weights');
  await user.click(summary);
  expect(screen.getByText(/Total Mapping Weight 1060\.00/)).toBeVisible();
  expect(screen.getByText(/Hard 26 \(1040\.00\)/)).toBeVisible();
  expect(screen.getByText(/Main 26 \(1040\.00\)/)).toBeVisible();
  expect(screen.getByText(/not percentages/)).toBeVisible();
});

it('shows zero, missing historical weight, and pinned weight distinctly in the module views', () => {
  const ksb = { id: 'ksb', code: 'K5', description: 'Knowledge', revision: 1,
    source_system: 'lms', external_id: '130', archived_at: null };
  const module = { id: 'module', name: 'Social Media', revision: 1, source_system: 'lms', external_id: 'm1',
    archived_at: null, weeks: 1, lectures: 1, reviews: 1, books: 1, ksb_ids: ['ksb'], weekly_topics: [],
    current_revision: { id: 'revision', number: 1 }, ksb_weights: { ksb: { ...weight, total_weight: '0.00',
      hard_weight: '0.00', soft_weight: '0.00', main_weight: '0.00', secondary_weight: '0.00' } },
  } as CurriculumModule;
  render(<CatalogKsbMapping programmeCode="TEST" modules={[module, { ...module, id: 'older', name: 'Older module', ksb_weights: {} }]}
    ksbs={[ksb]} allKsbs={[ksb]} editable={false} onEdit={vi.fn()} />);
  const matrix = within(screen.getByRole('region', { name: 'Scrollable KSB mapping matrix' }));
  expect(matrix.getByText('0.00')).toBeVisible();
  expect(matrix.getByText('Weight not recorded')).toBeVisible();
  expect(matrix.getByText(/Hard 26/)).toBeVisible();
  render(<CurriculumContent topics={[]} ksbs={[{ id: 'ksb', code: 'K5', description: 'Knowledge', mapping_weight: weight }]} />);
  expect(screen.getByText(/Total Mapping Weight:/)).toBeVisible();
});

it('imports programmes without the retired module-count inputs', async () => {
  request.mockResolvedValueOnce({ ...preview, can_import: true, link_schema_ready: true, missing_fields: [] });
  request.mockResolvedValueOnce({ programme_id: 'saved-programme' });
  const imported = vi.fn();
  const user = userEvent.setup();
  render(<CatalogLmsPanel onImported={imported} onUpdated={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Import from LMS' }));
  await user.click(screen.getByRole('button', { name: 'Preview Import' }));
  const approve = await screen.findByRole('button', { name: 'Approve & Import' });
  expect(screen.queryByText('Enrolment-owned module counts')).not.toBeInTheDocument();
  expect(screen.queryByLabelText('Progress Reviews')).not.toBeInTheDocument();
  expect(screen.queryByLabelText('Books')).not.toBeInTheDocument();
  await user.type(screen.getByLabelText(/Total per apprentice/), '6000');
  await user.type(screen.getByLabelText(/EPA cost/), '1000');
  expect(approve).toBeEnabled();
  await user.click(approve);
  expect(request).toHaveBeenLastCalledWith('lms/import/', expect.objectContaining({
    method: 'POST', data: expect.objectContaining({ programme_id: 'PROG-ME-L4' }),
  }));
  expect(request.mock.calls.at(-1)?.[1]?.data).not.toHaveProperty('module_counts');
  expect(request.mock.calls.at(-1)?.[1]?.data).not.toHaveProperty('cohort_start_date');
  expect(imported).toHaveBeenCalledWith('saved-programme');
});

it('reuses linked pricing without showing or submitting legacy module counts', async () => {
  const linkedPreview = {
    ...preview, can_import: true, link_schema_ready: true, missing_fields: [],
    snapshot: {
      ...preview.snapshot,
      programme: { ...preview.snapshot.programme, import_status: 'linked' },
      cohorts: preview.snapshot.cohorts.map(row => ({ ...row, import_status: 'linked' })),
      groups: preview.snapshot.groups.map(row => ({ ...row, import_status: 'linked' })),
      modules: preview.snapshot.modules.map(row => ({ ...row, import_status: 'linked' })),
    },
    existing_programme: {
      programme_id: 'saved-programme', pricing_complete: true, missing_pricing_fields: [],
      pricing: { total_cost: '6000.00', epa_cost: '1000.00', funding_band_maximum: '7000.00', epao: 'EPA Org' },
      module_counts: { m1: { reviews: 0, books: null } },
    },
  };
  request.mockResolvedValueOnce(linkedPreview).mockResolvedValueOnce({ programme_id: 'saved-programme' });
  const user = userEvent.setup();
  render(<CatalogLmsPanel onImported={vi.fn()} onUpdated={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Import from LMS' }));
  await user.click(screen.getByRole('button', { name: 'Preview Import' }));
  expect(await screen.findByText('Existing Enrolment pricing')).toBeVisible();
  expect(screen.getByText('£6000.00')).toBeVisible();
  expect(screen.getByText('EPA Org')).toBeVisible();
  expect(screen.queryByLabelText(/Total per apprentice/)).not.toBeInTheDocument();
  expect(screen.queryByRole('spinbutton', { name: 'Progress Reviews' })).not.toBeInTheDocument();
  await user.click(screen.getByRole('button', { name: 'Approve & Import' }));
  const data = request.mock.calls.at(-1)?.[1]?.data;
  expect(data).not.toHaveProperty('pricing');
  expect(data).not.toHaveProperty('module_counts');
});

it('edits existing LMS module counts without turning a missing value into zero', async () => {
  const module = { id: 'module', name: 'Existing LMS module', revision: 1, source_system: 'lms',
    external_id: 'm1', archived_at: null, weeks: 2, lectures: 2, reviews: null, books: 0,
    ksb_ids: [], weekly_topics: [], current_revision: { id: 'revision', number: 1 },
  } as CurriculumModule;
  const save = vi.fn();
  const user = userEvent.setup();
  render(<CatalogModuleCountsEditor module={module} busy={false} error="" onSave={save} onCancel={vi.fn()} />);
  const reviews = screen.getByRole('spinbutton', { name: 'Progress Reviews' });
  expect(reviews).toHaveValue(null);
  expect(screen.getByRole('spinbutton', { name: 'Books' })).toHaveValue(0);
  expect(screen.getByRole('button', { name: 'Save counts' })).toBeDisabled();
  await user.type(reviews, '3');
  await user.click(screen.getByRole('button', { name: 'Save counts' }));
  expect(save).toHaveBeenCalledWith({ reviews: 3, books: 0 });
});

it('checks a linked programme only after Sync Now is clicked', async () => {
  const programme: Programme = {
    id: '11111111-1111-1111-1111-111111111111', revision: 2, archived_at: null,
    source_system: 'lms', external_id: 'PROG-ME-L4', name: 'Marketing Executive Level 4',
    code: 'PROG-ME-L4', level: 4, description: '', status: 'draft', total_cost: '6000',
    epa_cost: '1000', epao: '', funding_band_maximum: null, lecture_hours: '2.5',
  };
  request.mockResolvedValueOnce({ preview_fingerprint: 'b'.repeat(64), has_changes: false, changes: [],
    record_counts: { new: 0, modified: 0, unchanged: 120, removed: 0, conflict: 0 },
    metrics, performance_warnings: [] });
  const user = userEvent.setup();
  render(<CatalogLmsPanel programme={programme} onImported={vi.fn()} onUpdated={vi.fn()} />);
  expect(request).not.toHaveBeenCalled();
  await user.click(screen.getByRole('button', { name: 'Sync Now' }));
  expect(await screen.findByText(/No changes detected/)).toBeVisible();
  expect(screen.getByText('120')).toBeVisible();
  expect(request).toHaveBeenCalledWith(`programmes/${programme.id}/lms/check/`, { method: 'POST', data: {} });
});

it('shows persistent automatic sync settings and saves an interval change', async () => {
  const programme: Programme = {
    id: '11111111-1111-1111-1111-111111111111', revision: 2, archived_at: null,
    source_system: 'lms', external_id: 'PROG-ME-L4', name: 'Marketing Executive Level 4',
    code: 'PROG-ME-L4', level: 4, description: '', status: 'draft', total_cost: '6000',
    epa_cost: '1000', epao: '', funding_band_maximum: null, lecture_hours: '2.5',
  };
  const settings = { enabled: false, interval_value: 1, interval_unit: 'days', mode: 'approval',
    last_success_at: null, next_sync_at: null, status: 'idle', pending_changes: 0, last_error: '', history: [] };
  request.mockResolvedValueOnce(settings).mockResolvedValueOnce({ ...settings, enabled: true, interval_value: 2 });
  const user = userEvent.setup();
  render(<CatalogLmsPanel programme={programme} onImported={vi.fn()} onUpdated={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'LMS link & updates' }));
  await user.click(screen.getByRole('button', { name: 'View schedule' }));
  expect(await screen.findAllByText('Never')).toHaveLength(2);
  await user.click(screen.getByRole('checkbox', { name: 'Enable automatic sync' }));
  const interval = screen.getByRole('spinbutton', { name: 'Sync interval' });
  await user.clear(interval);
  await user.type(interval, '2');
  await user.click(screen.getByRole('button', { name: 'Save sync settings' }));
  expect(request).toHaveBeenCalledWith(`programmes/${programme.id}/lms/sync-settings/`, {
    method: 'PATCH', data: { enabled: true, interval_value: 2, interval_unit: 'days', mode: 'approval' },
  });
});

it('shows named changes together and Select All leaves removals for explicit review', async () => {
  const programme: Programme = {
    id: '11111111-1111-1111-1111-111111111111', revision: 2, archived_at: null,
    source_system: 'lms', external_id: 'PROG-ME-L4', name: 'Marketing Executive Level 4',
    code: 'PROG-ME-L4', level: 4, description: '', status: 'draft', total_cost: '6000',
    epa_cost: '1000', epao: '', funding_band_maximum: null, lecture_hours: '2.5',
  };
  const changes = [
    { key: 'cohort:c1:cohort', state: 'modified', entity_type: 'cohort', source_id: 'c1', display_name: 'February 2027',
      fields: [{ field: 'epa_period', before: null, after: 5 }] },
    { key: 'cohort:c2:cohort', state: 'new', entity_type: 'cohort', source_id: 'c2', display_name: 'September 2027',
      existing_values: null, incoming_values: { name: 'September 2027', epa_period: null }, fields: [] },
    { key: 'group:g2:group', state: 'new', entity_type: 'group', source_id: 'g2', display_name: 'Evening group',
      existing_values: null, incoming_values: { name: 'Evening group' }, fields: [] },
    { key: 'ksb:k2:ksb', state: 'new', entity_type: 'ksb', source_id: 'k2', display_name: 'B2', fields: [] },
    { key: 'module_template:m2:module_template', state: 'new', entity_type: 'module_template', source_id: 'm2',
      display_name: 'New module', fields: [] },
    { key: 'module_delivery:m2:module_delivery', state: 'new', entity_type: 'module_delivery', source_id: 'm2',
      display_name: 'New module', fields: [] },
    { key: 'group:old:group', state: 'missing_source', entity_type: 'group', source_id: 'old',
      display_name: 'Retired group', existing_values: { name: 'Retired group' }, incoming_values: null, fields: [] },
  ];
  request.mockResolvedValueOnce({ preview_fingerprint: 'b'.repeat(64), has_changes: true, changes, metrics,
    performance_warnings: [], snapshot: { cohorts: [{ id: 'c2', name: 'September 2027' }],
      groups: [{ id: 'g2', cohort_id: 'c2', name: 'Evening group' }],
      modules: [{ ...preview.snapshot.modules[0], id: 'm2', name: 'New module', cohort_id: 'c2', group_id: 'g2', ksb_ids: ['k2'] }],
      ksbs: [{ id: 'k2', code: 'B2' }] },
  });
  const user = userEvent.setup();
  render(<CatalogLmsPanel programme={programme} onImported={vi.fn()} onUpdated={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Sync Now' }));
  expect(await screen.findByText('Module: New module')).toBeVisible();
  expect(screen.getByText('Module template: New module')).toBeVisible();
  expect(screen.getByText('Scheduled module: New module')).toBeVisible();
  expect(screen.getByText('Cohort: February 2027')).toBeVisible();
  expect(screen.getByText('Group: Evening group')).toBeVisible();
  expect(screen.getAllByText('Not configured').length).toBeGreaterThan(0);
  expect(screen.getAllByText('Existing').length).toBeGreaterThan(0);
  expect(screen.getAllByText('Incoming from LMS').length).toBeGreaterThan(0);
  const delivery = screen.getByRole('checkbox', { name: 'Select Scheduled module New module' });
  await user.click(delivery);
  for (const name of ['Select Module template New module', 'Select Group Evening group',
    'Select Cohort September 2027', 'Select KSB B2']) {
    expect(screen.getByRole('checkbox', { name })).toBeChecked();
  }
  await user.click(screen.getByRole('checkbox', { name: 'Select Cohort September 2027' }));
  expect(delivery).not.toBeChecked();
  expect(screen.getByRole('checkbox', { name: 'Select Group Evening group' })).not.toBeChecked();
  await user.click(screen.getByRole('checkbox', { name: 'Select all eligible changes' }));
  expect(screen.getByRole('checkbox', { name: 'Select all eligible changes' })).toBeChecked();
  expect(screen.getByRole('checkbox', { name: 'Archive missing Group Retired group' })).not.toBeChecked();
});

it('labels a pending check separately from an applied update', async () => {
  const programme: Programme = {
    id: '11111111-1111-1111-1111-111111111111', revision: 2, archived_at: null,
    source_system: 'lms', external_id: 'PROG-ME-L4', name: 'Marketing Executive Level 4',
    code: 'PROG-ME-L4', level: 4, description: '', status: 'draft', total_cost: '6000',
    epa_cost: '1000', epao: '', funding_band_maximum: null, lecture_hours: '2.5',
  };
  request.mockResolvedValueOnce({ enabled: false, interval_value: 1, interval_unit: 'days', mode: 'approval',
    last_success_at: '2026-12-02T13:00:00Z', last_applied_at: '2026-12-01T12:00:00Z', next_sync_at: null,
    status: 'pending_approval', pending_changes: 5, last_error: '', history: [] });
  const user = userEvent.setup();
  render(<CatalogLmsPanel programme={programme} onImported={vi.fn()} onUpdated={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'LMS link & updates' }));
  await user.click(screen.getByRole('button', { name: 'View schedule' }));
  expect(await screen.findByText('Pending approval')).toBeVisible();
  expect(screen.queryByText('pending_approval')).not.toBeInTheDocument();
  expect(screen.getByText('Last successful source check')).toBeVisible();
  expect(screen.getByText('Last successfully applied update')).toBeVisible();
  expect(screen.getByText('Last successful source check').parentElement?.textContent)
    .not.toEqual(screen.getByText('Last successfully applied update').parentElement?.textContent);
});

it('shows per-KSB weight changes for review before any sync', async () => {
  const programme: Programme = {
    id: '11111111-1111-1111-1111-111111111111', revision: 2, archived_at: null,
    source_system: 'lms', external_id: 'PROG-ME-L4', name: 'Marketing Executive Level 4',
    code: 'PROG-ME-L4', level: 4, description: '', status: 'draft', total_cost: '6000',
    epa_cost: '1000', epao: '', funding_band_maximum: null, lecture_hours: '2.5',
  };
  request.mockResolvedValueOnce({ preview_fingerprint: 'b'.repeat(64), has_changes: true, metrics,
    performance_warnings: [], changes: [{ key: 'module_template:m1:module_template', state: 'modified',
      entity_type: 'module_template', source_id: 'm1',
      fields: [{ field: 'KSB 130 mapping weight', before: null, after: weight }],
    }],
  });
  const user = userEvent.setup();
  render(<CatalogLmsPanel programme={programme} onImported={vi.fn()} onUpdated={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'LMS link & updates' }));
  await user.click(screen.getByRole('button', { name: 'Sync Now' }));
  expect(await screen.findByText(/KSB 130 mapping weight/)).toBeVisible();
  expect(screen.getByText(/Total Mapping Weight 1060\.00/)).toBeVisible();
  expect(screen.getByText(/Not recorded/)).toBeVisible();
  expect(request).toHaveBeenCalledTimes(1);
});

it('requires explicit selection and keeps a separate group change out of a new-module approval', async () => {
  const programme: Programme = {
    id: '11111111-1111-1111-1111-111111111111', revision: 2, archived_at: null,
    source_system: 'lms', external_id: 'PROG-ME-L4', name: 'Marketing Executive Level 4',
    code: 'PROG-ME-L4', level: 4, description: '', status: 'draft', total_cost: '6000',
    epa_cost: '1000', epao: '', funding_band_maximum: null, lecture_hours: '2.5',
  };
  const newWeight = { ...weight, total_weight: '19170.00', hard_count: 274, hard_weight: '10960.00',
    soft_count: 274, soft_weight: '5480.00', possible_count: 273, possible_weight: '2730.00',
    mapping_count: 821, main_count: 274, main_weight: '10960.00', secondary_count: 274,
    secondary_weight: '5480.00', possible_classification_count: 273, possible_classification_weight: '2730.00' };
  request.mockResolvedValueOnce({ preview_fingerprint: 'b'.repeat(64), has_changes: true, metrics,
    performance_warnings: [], snapshot: { ...preview.snapshot,
      modules: [{ ...preview.snapshot.modules[0], id: 'm2', name: 'New module', ksb_weights: { '130': newWeight } }],
    }, changes: [
      { key: 'group:g1:group', state: 'modified', entity_type: 'group', source_id: 'g1',
        fields: [{ field: 'weekday', before: 5, after: 1 }] },
      { key: 'module_template:m2:module_template', state: 'new', entity_type: 'module_template', source_id: 'm2', fields: [] },
      { key: 'module_delivery:m2:module_delivery', state: 'new', entity_type: 'module_delivery', source_id: 'm2', fields: [] },
    ] }).mockResolvedValueOnce({ applied: 2 });
  const user = userEvent.setup();
  const updated = vi.fn();
  render(<CatalogLmsPanel programme={programme} onImported={vi.fn()} onUpdated={updated} />);
  await user.click(screen.getByRole('button', { name: 'LMS link & updates' }));
  await user.click(screen.getByRole('button', { name: 'Sync Now' }));
  expect(await screen.findByText(/New module Hard weights/)).toBeVisible();
  expect(screen.getByText(/Hard 10960\.00 \(274 mappings\)/)).toBeVisible();
  const boxes = screen.getAllByRole('checkbox');
  expect(boxes).toHaveLength(4);
  boxes.forEach(box => expect(box).not.toBeChecked());
  const apply = screen.getByRole('button', { name: 'Approve & Apply Changes' });
  expect(apply).toBeDisabled();
  await user.click(boxes[2]);
  await user.click(boxes[3]);
  expect(boxes[1]).not.toBeChecked();
  await user.click(apply);
  expect(request).toHaveBeenLastCalledWith(`programmes/${programme.id}/lms/apply/`, expect.objectContaining({
    method: 'POST', data: expect.objectContaining({
      selected_keys: ['module_template:m2:module_template', 'module_delivery:m2:module_delivery'],
      archive_keys: [],
    }),
  }));
  expect(updated).toHaveBeenCalledOnce();
});

it('identifies Soft-only changes as source audit without claiming a Hard readiness change', async () => {
  const programme: Programme = {
    id: '11111111-1111-1111-1111-111111111111', revision: 2, archived_at: null,
    source_system: 'lms', external_id: 'PROG-ME-L4', name: 'Marketing Executive Level 4',
    code: 'PROG-ME-L4', level: 4, description: '', status: 'draft', total_cost: '6000',
    epa_cost: '1000', epao: '', funding_band_maximum: null, lecture_hours: '2.5',
  };
  request.mockResolvedValueOnce({ preview_fingerprint: 'b'.repeat(64), has_changes: true, metrics,
    performance_warnings: [], changes: [{ key: 'module_template:m1:module_template', state: 'modified',
      entity_type: 'module_template', source_id: 'm1', fields: [{ field: 'KSB 130 source mapping details',
        impact: 'source_audit_only', before: weight, after: { ...weight, soft_weight: '30.00', total_weight: '1070.00' } }],
    }],
  });
  const user = userEvent.setup();
  render(<CatalogLmsPanel programme={programme} onImported={vi.fn()} onUpdated={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'LMS link & updates' }));
  await user.click(screen.getByRole('button', { name: 'Sync Now' }));
  expect(await screen.findByText(/KSB 130 source mapping details/)).toBeVisible();
  expect(screen.getByText(/Source audit only: Soft\/Possible changes/)).toBeVisible();
  expect(screen.getByRole('button', { name: 'Approve & Apply Changes' })).toBeDisabled();
});
