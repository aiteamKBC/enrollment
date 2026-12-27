import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ReportingAdminOverview } from './ReportingAdminOverview';
import type { ReportingBatchPreview, ReportingProfile } from './reportingAdminApi';
import type { LearnerAdminPreview, LearnerEpisode } from './api';

const { fetchIlrOptions, searchLarsStandards } = vi.hoisted(() => ({
  fetchIlrOptions: vi.fn(), searchLarsStandards: vi.fn(),
}));
vi.mock('@/features/ilr-reference', () => ({ fetchIlrOptions, searchLarsStandards }));

const profile = {
  id: 'profile', provider_id: 'provider', learner_id: 7, collection_year: '2026-27',
  reference: 'KBC7M4X9Q2RD', revision: 1, history_state: 'new', source_digest: 'digest',
  fam_records: [], provider_monitoring: [],
  candidate: { id: 'revision', number: 2, sha256: 'hash', created_at: '2026-12-12' },
  open_draft: null,
  effective_snapshot: { learner: { uln: '1000000019' }, episodes: [{ episode_id: 'episode', episode_number: 1,
    aims: [{ logical_aim_id: 'aim', aim_type: '1', aim_seq_number: 1, learn_aim_ref: 'ZPROG001',
      funding_model: '36', programme_type: '25', standard_code: '1', completion_status: '1',
      source_of_funding: '105', start_date: '2026-09-10', delivery_postcode: 'SW1A 1AA',
      financial_records: [{ id: 'price', type: 'TNP', code: '1', amount: 12345, date: '2026-09-10', evidence: 'Approved price' }],
      hours_records: [{ id: 'hours', type: 'HRS', code: '1', amount: 250, evidence: 'Approved plan' }],
      fam_records: [{ id: 'act', type: 'ACT', code: '1', date_from: '2026-09-10', evidence: 'Signed contract' },
        { id: 'sof', type: 'SOF', code: '105', evidence: 'Funding confirmation' }],
      provider_monitoring_records: [{ id: 'monitoring', occurrence: 'A', value: 'Local value',
        evidence: '', source: 'staff_confirmed' }] }] }] },
} satisfies ReportingProfile;
const batchPreview = { items: [{ episode_id: 'episode', aim_id: 'aim', decision: 'include' }],
  blocked: false } satisfies ReportingBatchPreview;

describe('reporting Admin overview', () => {
  fetchIlrOptions.mockImplementation(async (field: string, context: { existing_code: string; financial_type?: string; hours_type?: string; fam_type?: string }) => {
    const labels: Record<string, string> = {
      'funding_model:36': 'Apprenticeships', 'programme_type:25': 'Apprenticeship standard',
      'completion_status:1': 'The learner is continuing or intending to continue the learning activities leading to the learning aim',
      'aim_type:1': 'Programme aim',
      'fam_code:SOF:105': 'Adult skills funded', 'financial_type:TNP': 'Total negotiated price',
      'financial_code:TNP:1': 'Total training price', 'hours_type:HRS': 'Apprenticeship hours',
      'hours_code:HRS:1': 'Planned hours', 'fam_type:ACT': 'Apprenticeship contract type',
      'fam_code:ACT:1': 'Apprenticeship contract', 'fam_type:SOF': 'Source of funding',
      'provider_monitoring_occurrence:A': 'Provider monitoring occurrence A',
    };
    const key = [field, context.financial_type || context.hours_type || context.fam_type, context.existing_code]
      .filter(Boolean).join(':');
    return { options: [{ code: context.existing_code, label: labels[key] || 'Description unavailable', source: labels[key] ? 'official' : null }] };
  });
  searchLarsStandards.mockResolvedValue({ options: [{ code: '1', label: 'Network Engineer', source: 'LARS v12' }] });

  it('does not infer ID verification from supporting files', () => {
    const withEvidence = structuredClone(profile) as ReportingProfile;
    withEvidence.identity_verification = { verified: false, verification_date: null,
      details: 'Evidence review pending', changed_by: null, changed_at: null };
    const onEdit = vi.fn();
    render(<ReportingAdminOverview profile={withEvidence} ukprn={25246753} batchPreview={batchPreview}
      identityEvidenceCount={2} onViewEvidence={vi.fn()} onEdit={onEdit} />);
    const card = within(screen.getByRole('heading', { name: 'ID verification' }).closest('section') as HTMLElement);
    expect(card.getByRole('heading', { name: 'Learner reporting identity' })).toBeInTheDocument();
    expect(card.getByText('Not verified')).toBeInTheDocument();
    expect(card.getByText(/Verification details: Evidence review pending/)).toBeInTheDocument();
    expect(card.getByText(/2 eligibility evidence files on record/)).toBeInTheDocument();
    expect(card.getAllByRole('button', { name: 'Edit' })).toHaveLength(1);
    fireEvent.click(card.getByRole('button', { name: 'Edit' }));
    expect(onEdit).toHaveBeenCalledWith('learner');
  });

  it('omits the instructional reconciliation banner while retaining editable ILR facts', () => {
    render(<ReportingAdminOverview profile={profile} preview={{ warnings: ['Synthetic source warning'] } as LearnerAdminPreview}
      ukprn={25246753} batchPreview={batchPreview} identityEvidenceCount={0}
      onViewEvidence={vi.fn()} onEdit={vi.fn()} />);
    expect(screen.queryByRole('region', { name: 'Programme and ILR reconciliation' })).not.toBeInTheDocument();
    expect(screen.queryByText('Synthetic source warning')).not.toBeInTheDocument();
    expect(screen.getByText('Schema Year')).toBeInTheDocument();
  });

  it('shows saved Admin corrections from the open draft when reopened', () => {
    const corrected = structuredClone(profile) as ReportingProfile;
    const draft = structuredClone(corrected.effective_snapshot) as Record<string, unknown>;
    ((draft.episodes as { aims: Record<string, unknown>[] }[])[0].aims[0]).delivery_postcode = 'SW1A 2AA';
    corrected.open_draft = { id: 'draft', revision: 2, reason: 'Synthetic Admin correction',
      snapshot: draft, before_snapshot: corrected.effective_snapshot! };
    render(<ReportingAdminOverview profile={corrected} ukprn={25246753} batchPreview={batchPreview}
      identityEvidenceCount={0} onViewEvidence={vi.fn()} onEdit={vi.fn()} />);
    expect(screen.getByText('SW1A 2AA')).toBeInTheDocument();
    expect(screen.queryByText('SW1A 1AA')).not.toBeInTheDocument();
  });

  it('renders actual sealed values and routes record actions to editing without restart or transfer buttons', () => {
    const onEdit = vi.fn();
    render(<ReportingAdminOverview profile={profile} ukprn={25246753} batchPreview={batchPreview} identityEvidenceCount={0}
      onViewEvidence={vi.fn()} onEdit={onEdit} />);
    const identity = within(screen.getByRole('heading', { name: 'Learner reporting identity' }).closest('section') as HTMLElement);
    expect(identity.getAllByRole('term')).toHaveLength(7);
    expect(identity.getByText('Qualification delivery location postcode')).toBeInTheDocument();
    expect(identity.getByText('SW1A 1AA')).toBeInTheDocument();
    expect(identity.getByText('Force Include in Batch')).toBeInTheDocument();
    expect(identity.getByText('Exclude from Batch')).toBeInTheDocument();
    expect(identity.queryByText('Cohort reference')).not.toBeInTheDocument();
    expect(identity.getByText('Schema Year')).toBeInTheDocument();
    expect(identity.getByText('2026–27')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Learner funding and monitoring' })).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Funding & monitoring' })).toBeInTheDocument();
    expect(screen.getByText('KBC7M4X9Q2RD')).toBeInTheDocument();
    expect(screen.getByText('1000000019')).toBeInTheDocument();
    expect(screen.getByText('25246753')).toBeInTheDocument();
    expect(screen.getByText('£12,345.00')).toBeInTheDocument();
    expect(screen.getByText('Approved price')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Restart' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Transfer' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Edit Financial records record 1' }));
    expect(onEdit).toHaveBeenCalledWith('record:price:edit');
    fireEvent.click(screen.getByRole('button', { name: 'Remove Financial records record 1' }));
    expect(onEdit).toHaveBeenCalledWith('record:price:remove');
    fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
    expect(onEdit).toHaveBeenCalledWith('aim-remove:aim');
  });

  it('resolves the sealed standard, completion badge and record descriptions independently of evidence', async () => {
    render(<ReportingAdminOverview profile={profile} ukprn={25246753} batchPreview={batchPreview} identityEvidenceCount={0}
      onViewEvidence={vi.fn()} onEdit={vi.fn()} />);
    expect(await screen.findByText('1 — Network Engineer')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Programme Aim.*1 — Continuing/ })).toBeInTheDocument();
    expect(screen.getByText(/1 — The learner is continuing/)).toBeInTheDocument();
    expect(await screen.findByText(/Total training price/)).toBeInTheDocument();
    expect(screen.getByText('Approved price')).toBeInTheDocument();
    expect(fetchIlrOptions).toHaveBeenCalledWith('financial_code', expect.objectContaining({
      existing_code: '1', financial_type: 'TNP', year: '2026-27', start_date: '2026-09-10',
    }), expect.any(AbortSignal));
    fireEvent.click(screen.getByRole('tab', { name: /Hours records/ }));
    expect(await screen.findByText(/Planned hours/)).toBeInTheDocument();
    expect(screen.getByText('Approved plan')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: /ACT records/ }));
    expect(await screen.findByText(/Apprenticeship contract/)).toBeInTheDocument();
    expect(screen.getByText('Signed contract')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: /Delivery monitoring/ }));
    expect(await screen.findByText(/Provider monitoring occurrence A/)).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Evidence' })).toBeInTheDocument();
    expect(screen.queryByText('staff_confirmed')).not.toBeInTheDocument();
    expect(screen.getByText('Funding confirmation')).toBeInTheDocument();
  });

  it('keeps the ACT tab visible but does not offer a programme-only ACT add on a component', () => {
    const withComponent = structuredClone(profile) as ReportingProfile;
    const episode = (withComponent.effective_snapshot?.episodes as { aims: Record<string, unknown>[] }[])[0];
    episode.aims.push({ ...episode.aims[0], logical_aim_id: 'component', aim_type: '3',
      aim_seq_number: 2, learn_aim_ref: 'Z0001946', fam_records: [] });
    render(<ReportingAdminOverview profile={withComponent} ukprn={25246753} batchPreview={batchPreview} identityEvidenceCount={0}
      onViewEvidence={vi.fn()} onEdit={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: /Component Aim/ }));
    fireEvent.click(screen.getAllByRole('tab', { name: /ACT records/ })[1]);
    expect(screen.queryByRole('button', { name: 'Add apprenticeship contract type' })).not.toBeInTheDocument();
  });

  it.each([
    ['new learner', null, null, null],
    ['incomplete onboarding', null, null, { programme_aim: { aim_type: '1', learn_aim_ref: 'ZPROG001', title: 'Programme aim' }, component_aims: [], source: 'lars_v12', preview_date: '2026-12-15' }],
    ['unpublished template', null, null, { programme_aim: { aim_type: '1', learn_aim_ref: 'ZPROG001', title: 'Programme aim' }, component_aims: [], source: 'lars_v12', preview_date: '2026-12-15' }],
    ['provisional placement', { version: 1, effective_from: '2026-08-01', effective_to: null,
      preview_date: '2026-12-15', snapshot: { funding_model: '36', programme_type: '25', standard_code: '1',
        source_of_funding: '105', programme_aim: { learn_aim_ref: 'ZPROG001' },
        component_aims: [{ learn_aim_ref: 'Z0001946', english_maths_component: false }] } }, null, null],
  ] as const)('keeps the approved workspace for %s', (_scenario, template, _unused, proposed_aims) => {
    const preview = { collection_year: '2026-27', identity: { reference: 'KBC123', programme: null, cohort: null,
      learner_start_date: null, learner_end_date: null, cohort_start_date: null, cohort_end_date: null },
    learner_fields: { uln: null, postcode_prior: null, ethnicity: null, highest_qualification: null,
      employment_status: null, health_condition_codes: null }, placement: null, template,
    proposed_aims, rpl: null, reporting: null, missing: [] } as LearnerAdminPreview;
    render(<ReportingAdminOverview profile={null} preview={preview} ukprn={null} batchPreview={null}
      identityEvidenceCount={0} onViewEvidence={vi.fn()} onEdit={vi.fn()} />);
    expect(screen.getByRole('heading', { name: 'Learner reporting identity' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Learning aims' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add Aim' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Expand all' })).toBeInTheDocument();
    if (template) expect(screen.getByRole('button', { name: /Component Aim/ })).toBeInTheDocument();
  });

  it('allows day-one editing before commencement or a reporting candidate', () => {
    const onEdit = vi.fn();
    const episode = { status: 'draft', learning_start_date: null, collection_year: '2026-27', id: 'episode', episode_number: 1,
      aims: [{ id: 'base-aim', aim_type: '1', learn_aim_ref: 'ZPROG001', start_date: null,
        funding_model: '36', fam_records: [], financial_records: [], hours_records: [],
        provider_monitoring_records: [] }] } as LearnerEpisode;
    render(<ReportingAdminOverview profile={null} preview={{ collection_year: '2026-27',
      identity: { reference: 'KBC123' }, learner_fields: { uln: null }, missing: [] } as LearnerAdminPreview}
      baseEpisodes={[episode]} ukprn={null} batchPreview={null} identityEvidenceCount={0}
      onViewEvidence={vi.fn()} onEdit={onEdit} />);
    expect(screen.getByText('Recorded base episode')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Add Aim' }));
    expect(onEdit).toHaveBeenCalledWith('aims');
  });
});
