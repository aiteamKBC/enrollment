import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Programme } from './catalogApi';
import { catalogueSearch, catalogueView } from './catalogNavigation';
import { IlrConfiguration } from './IlrConfiguration';

const fetchIlrReleases = vi.hoisted(() => vi.fn());
const preflightProgrammeIlrTemplate = vi.hoisted(() => vi.fn());
const fetchProgrammeIlrTemplate = vi.hoisted(() => vi.fn());
const saveProgrammeIlrDraft = vi.hoisted(() => vi.fn());
const publishProgrammeIlrTemplate = vi.hoisted(() => vi.fn());
const fetchProgrammeIlrVersion = vi.hoisted(() => vi.fn());
vi.mock('@/features/ilr-reference', () => ({
  fetchIlrReleases,
  IlrReferenceFieldControl: ({ label }: { label: string }) => <label>{label}<input /></label>,
  LarsAimField: () => <p>LARS aim search</p>,
}));
vi.mock('@/features/ilr-reference/template', () => ({
  preflightProgrammeIlrTemplate, fetchProgrammeIlrTemplate, saveProgrammeIlrDraft,
  publishProgrammeIlrTemplate, fetchProgrammeIlrVersion,
  searchLarsStandards: vi.fn(async () => ({ options: [] })),
}));
vi.mock('@/components/feature/SelectField', () => ({
  SelectField: ({ label, value, options, onChange, disabled }: {
    label: string; value: string; disabled?: boolean;
    options: { value: string; label: string }[]; onChange: (value: string) => void;
  }) => <label>{label}<select value={value} disabled={disabled} onChange={event => onChange(event.target.value)}>
    <option value="">Select</option>{options.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
  </select></label>,
}));

const programme = { id: '00000000-0000-4000-8000-000000000001', name: 'Synthetic programme', archived_at: null } as Programme;

afterEach(() => {
  fetchIlrReleases.mockReset(); preflightProgrammeIlrTemplate.mockReset(); fetchProgrammeIlrTemplate.mockReset();
  saveProgrammeIlrDraft.mockReset(); publishProgrammeIlrTemplate.mockReset(); fetchProgrammeIlrVersion.mockReset();
});

describe('Programme ILR Configuration integration', () => {
  beforeEach(() => fetchProgrammeIlrTemplate.mockRejectedValue({ status: 503 }));
  it('has a stable route in existing Programme Structure navigation', () => {
    const search = catalogueSearch({ programmeId: programme.id, section: 'ilr' });
    expect(catalogueView(search)).toMatchObject({ programmeId: programme.id, section: 'ilr' });
  });

  it('shows the approved sections and makes persistence unavailable until migration approval', async () => {
    fetchIlrReleases.mockResolvedValue({ releases: [{ year: '2026-27' }] });
    render(<IlrConfiguration programme={programme} canEdit onDirtyChange={vi.fn()} />);
    expect(screen.getByRole('heading', { name: 'ILR Configuration' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Reporting defaults' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Programme Aim' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Component Aims' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Version history' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save draft' })).toBeDisabled();
    expect(screen.getByText(/unsaved working copy/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText('Collection year')).toHaveValue('2026-27'));
  });

  it('uses server preflight without claiming to publish a version', async () => {
    fetchIlrReleases.mockResolvedValue({ releases: [{ year: '2026-27' }] });
    preflightProgrammeIlrTemplate.mockResolvedValue({ stage: 'publish', collection_year: '2026-27',
      publishable: true, issues: [], rule_coverage: 'phase_2b_template_scope', snapshot_sha256: 'a'.repeat(64) });
    render(<IlrConfiguration programme={programme} canEdit onDirtyChange={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Review & publish' }));
    await waitFor(() => expect(preflightProgrammeIlrTemplate).toHaveBeenCalledWith(expect.any(Object), 'publish'));
    expect(await screen.findByText(/Publication remains unavailable/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save draft' })).toBeDisabled();
  });

  it('saves a reviewed draft and publishes through the guarded contracts', async () => {
    const template = { collection_year: '2026-27', funding_model: '36', programme_type: '25',
      standard_code: '1', source_of_funding: '105', effective_from: '2026-09-01', effective_to: '2027-06-30',
      programme_aim: { aim_type: '1', learn_aim_ref: 'ZPROG001', fam_defaults: [{ type: 'ACT', code: '1' }] },
      component_aims: [{ aim_type: '3', learn_aim_ref: 'Z0001946', fam_defaults: [] }],
      delivery_monitoring_defaults: [] };
    fetchIlrReleases.mockResolvedValue({ releases: [{ year: '2026-27' }] });
    fetchProgrammeIlrTemplate.mockResolvedValue({ draft: { revision: 1, template }, versions: [] });
    saveProgrammeIlrDraft.mockResolvedValue({ revision: 2, template: { ...template, effective_to: '2027-06-29' },
      validation: { stage: 'draft', issues: [], publishable: false } });
    preflightProgrammeIlrTemplate.mockResolvedValue({ stage: 'publish', collection_year: '2026-27',
      publishable: true, issues: [], snapshot_sha256: 'a'.repeat(64) });
    publishProgrammeIlrTemplate.mockResolvedValue({ id: 'version-1', number: 1, collection_year: '2026-27',
      effective_from: '2026-09-01', effective_to: '2027-06-29', sealed: true });
    render(<IlrConfiguration programme={programme} canEdit onDirtyChange={vi.fn()} />);
    await waitFor(() => expect(screen.getByLabelText('Effective to (optional)')).toHaveValue('2027-06-30'));
    fireEvent.change(screen.getByLabelText('Effective to (optional)'), { target: { value: '2027-06-29' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await waitFor(() => expect(saveProgrammeIlrDraft).toHaveBeenCalledWith(programme.id, '2026-27', 1,
      expect.objectContaining({ effective_to: '2027-06-29' })));
    await screen.findByText('Draft saved.');
    fireEvent.click(screen.getByRole('button', { name: 'Review & publish' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Publish version' }));
    await waitFor(() => expect(publishProgrammeIlrTemplate).toHaveBeenCalledWith(
      programme.id, '2026-27', 2, 'a'.repeat(64), expect.any(String)));
    expect(await screen.findByRole('button', { name: 'View version 1' })).toBeInTheDocument();
  });
});
