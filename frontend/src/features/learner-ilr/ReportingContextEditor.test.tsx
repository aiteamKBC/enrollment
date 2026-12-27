import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeAll, describe, expect, it, vi } from 'vitest';
import { ReportingContextEditor } from './ReportingContextEditor';
import type { ReportingProfile } from './reportingAdminApi';
import { fetchIlrReleases } from '@/features/ilr-reference/api';

const api = vi.hoisted(() => ({
  openReportingCorrection: vi.fn(), saveReportingCorrection: vi.fn(), fetchReportingSources: vi.fn(),
  reconcileReportingSources: vi.fn(), sealReportingCorrection: vi.fn(),
  fetchReportingBatchPreview: vi.fn(), fetchReportingUlnSource: vi.fn(),
  saveReportingBatchDecision: vi.fn(), saveReportingUlnSource: vi.fn(),
  saveIdentityVerification: vi.fn(),
}));
vi.mock('./reportingAdminApi', () => api);
vi.mock('@/features/ilr-reference/api', async importOriginal => ({
  ...await importOriginal<typeof import('@/features/ilr-reference/api')>(),
  fetchIlrReleases: vi.fn().mockResolvedValue({ releases: [{ year: '2026-27' }] }),
}));

beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); };
});

const snapshot = { collection_year: '2026-27', episodes: [{ episode_id: 'episode', aims: [{
  logical_aim_id: 'aim', aim_type: '1', learn_aim_ref: 'ZPROG001', start_date: '2026-09-10',
  funding_model: '36', programme_type: '25', financial_records: [{ id: 'price', type: 'TNP', code: '1',
    amount: 10000, evidence: 'Approved price' }], hours_records: [], fam_records: [], provider_monitoring_records: [],
}] }] };
const profile = { id: 'profile', provider_id: 'provider', learner_id: 1, collection_year: '2026-27',
  reference: 'KBC7M4X9Q2RD', revision: 1, history_state: 'new', source_digest: 'digest',
  fam_records: [], provider_monitoring: [], candidate: { id: 'revision', number: 1, sha256: 'hash', created_at: '2026-12-12' },
  effective_snapshot: snapshot, open_draft: null } satisfies ReportingProfile;

describe('contextual reporting correction', () => {
  it('saves and reopens an administrator ID decision, then clears it without inferring from files', async () => {
    vi.clearAllMocks();
    const identityProfile = structuredClone(profile) as ReportingProfile;
    (identityProfile.effective_snapshot as Record<string, unknown>).learner = { uln: '1000000000' };
    ((identityProfile.effective_snapshot as Record<string, unknown>).episodes as { aims: Record<string, unknown>[] }[])[0]
      .aims[0].delivery_postcode = 'SW1A 1AA';
    identityProfile.provider_ukprn = 25246753;
    identityProfile.can_edit_identity_verification = true;
    identityProfile.identity_verification = { verified: false, verification_date: null, details: '',
      changed_by: null, changed_at: null };
    api.fetchReportingBatchPreview.mockResolvedValue({ items: [{ decision: 'include' }], blocked: false });
    api.fetchReportingUlnSource.mockResolvedValue({ draft: { plr: { uln: '1000000000', records: [] } }, meta: { canEditUln: true } });
    api.saveIdentityVerification.mockResolvedValue({ identity_verification: { verified: true,
      verification_date: '2026-09-10', details: 'Synthetic passport checked' } });
    const onReload = vi.fn().mockResolvedValue(undefined);
    const onClose = vi.fn();
    const props = { target: 'learner', profile: identityProfile, learnerId: '1', year: '2026-27', onReload, onClose };
    const { unmount } = render(<ReportingContextEditor {...props} />);
    let dialog = screen.getByRole('dialog', { name: 'Edit Learner Admin identity' });
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /ID verified/ }));
    fireEvent.change(within(dialog).getByLabelText('ID verification date'), { target: { value: '2026-09-10' } });
    fireEvent.change(within(dialog).getByLabelText('ID verification details'), { target: { value: 'Synthetic passport checked' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    fireEvent.change(within(dialog).getByLabelText(/Reason and supporting evidence/),
      { target: { value: 'Staff checked synthetic identity evidence' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(api.saveIdentityVerification).toHaveBeenCalledWith('1', '2026-27',
      { verified: true, verification_date: '2026-09-10', details: 'Synthetic passport checked' },
      'Staff checked synthetic identity evidence'));
    expect(onReload).toHaveBeenCalled();
    unmount();

    identityProfile.identity_verification = { verified: true, verification_date: '2026-09-10',
      details: 'Synthetic passport checked', changed_by: 'platform:1', changed_at: '2026-09-10T10:00:00Z' };
    render(<ReportingContextEditor {...props} />);
    dialog = screen.getByRole('dialog', { name: 'Edit Learner Admin identity' });
    expect(within(dialog).getByRole('checkbox', { name: /ID verified/ })).toBeChecked();
    expect(within(dialog).getByLabelText('ID verification date')).toHaveValue('2026-09-10');
    expect(within(dialog).getByLabelText('ID verification details')).toHaveValue('Synthetic passport checked');
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /ID verified/ }));
    expect(within(dialog).getByLabelText('ID verification date')).toHaveValue('');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    fireEvent.change(within(dialog).getByLabelText(/Reason and supporting evidence/),
      { target: { value: 'Revoke synthetic verification after review' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(api.saveIdentityVerification).toHaveBeenLastCalledWith('1', '2026-27',
      { verified: false, verification_date: null, details: 'Synthetic passport checked' },
      'Revoke synthetic verification after review'));
  });
  it('shows only the approved identity fields and audits a learner-wide batch decision', async () => {
    vi.clearAllMocks();
    const identityProfile = structuredClone(profile) as ReportingProfile;
    const effective = identityProfile.effective_snapshot as Record<string, unknown>;
    effective.learner = { uln: '1000000000' };
    const aim = (effective.episodes as { aims: Record<string, unknown>[] }[])[0].aims[0];
    aim.delivery_postcode = 'SW1A 1AA';
    identityProfile.provider_ukprn = 25246753;
    api.fetchReportingBatchPreview.mockResolvedValue({ items: [{ episode_id: 'episode', aim_id: 'aim', decision: 'include' }], blocked: false });
    api.fetchReportingUlnSource.mockResolvedValue({ draft: { plr: { uln: '1000000000', records: [] } }, meta: { canEditUln: true } });
    api.saveReportingBatchDecision.mockResolvedValue({ id: 'decision', decision: 'exclude' });
    const onClose = vi.fn();
    render(<ReportingContextEditor target="learner" profile={identityProfile} learnerId="1" year="2026-27"
      onReload={vi.fn().mockResolvedValue(undefined)} onClose={onClose} />);
    const dialog = screen.getByRole('dialog', { name: 'Edit Learner Admin identity' });
    expect(within(dialog).getByLabelText(/Learner reference number/)).toHaveAttribute('readonly');
    expect(within(dialog).getByLabelText(/UKPRN/)).toHaveAttribute('readonly');
    expect(within(dialog).getByLabelText(/Qualification delivery location postcode/)).toHaveValue('SW1A 1AA');
    expect(within(dialog).queryByText(/Previous-year learner reference/)).not.toBeInTheDocument();
    expect(within(dialog).getByRole('heading', { name: 'ID verification' })).toBeInTheDocument();
    const exclusion = await within(dialog).findByRole('radio', { name: /Exclude from Batch/ });
    await waitFor(() => expect(exclusion).toBeEnabled());
    expect(within(dialog).getByRole('heading', { name: 'ILR Reporting & Batch Settings' })).toBeInTheDocument();
    expect(within(dialog).getByText('Schema Year:')).toHaveTextContent('2026–27');
    expect(within(dialog).queryByRole('combobox', { name: 'Schema Year' })).not.toBeInTheDocument();
    fireEvent.click(exclusion);
    expect(within(dialog).getByText('Schema Year:')).toHaveTextContent('2026–27');
    expect(within(dialog).getByRole('radio', { name: /Force Include in Batch/ })).not.toBeChecked();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    fireEvent.change(within(dialog).getByLabelText(/Reason and supporting evidence/),
      { target: { value: 'Synthetic exclusion reviewed by staff' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(api.saveReportingBatchDecision).toHaveBeenCalledWith(
      '1', '2026-27', 'exclude', 'Synthetic exclusion reviewed by staff'));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(api.openReportingCorrection).not.toHaveBeenCalled();
  });

  it('saves collection-year Force Include and restores Default as distinct audited decisions', async () => {
    vi.clearAllMocks();
    const identityProfile = structuredClone(profile) as ReportingProfile;
    const effective = identityProfile.effective_snapshot as Record<string, unknown>;
    effective.learner = { uln: '1000000000' };
    (effective.episodes as { aims: Record<string, unknown>[] }[])[0].aims[0].delivery_postcode = 'SW1A 1AA';
    api.fetchReportingBatchPreview.mockResolvedValue({
      items: [{ episode_id: 'episode', aim_id: 'aim', decision: 'include' }],
      blocked: false, collection_year: '2026-27', learner_intent: 'default',
    });
    api.fetchReportingUlnSource.mockResolvedValue({ draft: { plr: { uln: '1000000000' } },
      meta: { canEditUln: true } });
    api.saveReportingBatchDecision.mockResolvedValue({ id: 'decision', decision: 'force' });
    const props = { target: 'learner', profile: identityProfile, learnerId: '1', year: '2026-27',
      onReload: vi.fn().mockResolvedValue(undefined), onClose: vi.fn() };
    const { unmount } = render(<ReportingContextEditor {...props} />);
    let dialog = screen.getByRole('dialog', { name: 'Edit Learner Admin identity' });
    const force = await within(dialog).findByRole('radio', { name: /Force Include in Batch/ });
    await waitFor(() => expect(force).toBeEnabled());
    fireEvent.click(force);
    expect(within(dialog).getByRole('radio', { name: /Exclude from Batch/ })).not.toBeChecked();
    expect(within(dialog).getByRole('combobox', { name: 'Schema Year' })).toHaveValue('2026-27');
    expect(within(dialog).getByRole('combobox', { name: 'Schema Year' })).toBeEnabled();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    fireEvent.change(within(dialog).getByLabelText(/Reason and supporting evidence/),
      { target: { value: 'Synthetic year-wide inclusion reviewed' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(api.saveReportingBatchDecision).toHaveBeenCalledWith(
      '1', '2026-27', 'force', 'Synthetic year-wide inclusion reviewed'));
    unmount();

    api.fetchReportingBatchPreview.mockResolvedValue({
      items: [{ episode_id: 'episode', aim_id: 'aim', decision: 'include' }],
      blocked: false, collection_year: '2026-27', learner_intent: 'force',
    });
    render(<ReportingContextEditor {...props} />);
    dialog = screen.getByRole('dialog', { name: 'Edit Learner Admin identity' });
    expect(await within(dialog).findByRole('radio', { name: /Force Include in Batch/ })).toBeChecked();
    expect(within(dialog).getByRole('combobox', { name: 'Schema Year' })).toHaveValue('2026-27');
    fireEvent.click(within(dialog).getByRole('radio', { name: /Normal Batch/ }));
    expect(within(dialog).queryByRole('combobox', { name: 'Schema Year' })).not.toBeInTheDocument();
    expect(within(dialog).getByText('Schema Year:')).toHaveTextContent('2026–27');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    fireEvent.change(within(dialog).getByLabelText(/Reason and supporting evidence/),
      { target: { value: 'Restore normal eligibility' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(api.saveReportingBatchDecision).toHaveBeenLastCalledWith(
      '1', '2026-27', 'include', 'Restore normal eligibility'));
  });

  it('saves a batch choice before a candidate is sealed', async () => {
    vi.clearAllMocks();
    const unsealed = structuredClone(profile) as ReportingProfile;
    unsealed.candidate = null;
    (unsealed.effective_snapshot as Record<string, unknown>).learner = { uln: '1000000000' };
    ((unsealed.effective_snapshot as Record<string, unknown>).episodes as { aims: Record<string, unknown>[] }[])[0]
      .aims[0].delivery_postcode = 'SW1A 1AA';
    api.fetchReportingBatchPreview.mockResolvedValue({ items: [], blocked: false, learner_intent: 'default' });
    api.fetchReportingUlnSource.mockResolvedValue({ draft: { plr: { uln: '1000000000' } }, meta: { canEditUln: true } });
    api.saveReportingBatchDecision.mockResolvedValue({ id: 'decision', decision: 'force' });
    const onClose = vi.fn();
    render(<ReportingContextEditor target="learner" profile={unsealed} learnerId="1" year="2026-27"
      onReload={vi.fn().mockResolvedValue(undefined)} onClose={onClose} />);
    const dialog = screen.getByRole('dialog', { name: 'Edit Learner Admin identity' });
    expect(within(dialog).getByText('Schema Year:')).toHaveTextContent('2026–27');
    const force = within(dialog).getByRole('radio', { name: /Force Include in Batch/ });
    await waitFor(() => expect(force).toBeEnabled());
    fireEvent.click(force);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    fireEvent.change(within(dialog).getByLabelText(/Reason and supporting evidence/),
      { target: { value: 'Synthetic inclusion choice' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(api.saveReportingBatchDecision).toHaveBeenCalledWith(
      '1', '2026-27', 'force', 'Synthetic inclusion choice'));
    expect(onClose).toHaveBeenCalled();
  });

  it('saves Exclude from the populated base draft without creating a manual revision', async () => {
    vi.clearAllMocks();
    api.fetchReportingBatchPreview.mockResolvedValue({ items: [], blocked: false, learner_intent: 'default' });
    api.saveReportingBatchDecision.mockResolvedValue({ id: 'decision', decision: 'exclude' });
    const onClose = vi.fn();
    render(<ReportingContextEditor target="learner" profile={null} learnerId="1" year="2026-27"
      entry={{ id: 'episode', status: 'draft', revision: 1, collection_year: '2026-27',
        learning_start_date: '', aims: [{ id: 'aim', delivery_postcode: 'SW1A 1AA' }] } as never}
      adminPreview={{ identity: { reference: 'KBC7M4X9Q2RD' }, reporting: { ukprn: 25246753 },
        learner_fields: { uln: '1000000000' }, can_edit_uln: true } as never}
      onReload={vi.fn().mockResolvedValue(undefined)} onClose={onClose} />);
    const dialog = screen.getByRole('dialog', { name: 'Edit Learner Admin identity' });
    const exclude = within(dialog).getByRole('radio', { name: /Exclude from Batch/ });
    await waitFor(() => expect(exclude).toBeEnabled());
    fireEvent.click(exclude);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    fireEvent.change(within(dialog).getByLabelText(/Reason and supporting evidence/),
      { target: { value: 'Synthetic batch exclusion' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(api.saveReportingBatchDecision).toHaveBeenCalledWith(
      '1', '2026-27', 'exclude', 'Synthetic batch exclusion'));
    expect(api.openReportingCorrection).not.toHaveBeenCalled();
    expect(onClose).toHaveBeenCalled();
  });

  it('offers configured collection years for Force Include and sends the selected year', async () => {
    vi.clearAllMocks();
    vi.mocked(fetchIlrReleases).mockResolvedValueOnce({ releases: [
      { year: '2026-27', schema_release: '', validation_release: '', lars_release: '' },
      { year: '2027-28', schema_release: '', validation_release: '', lars_release: '' },
    ] });
    const identityProfile = structuredClone(profile) as ReportingProfile;
    (identityProfile.effective_snapshot as Record<string, unknown>).learner = { uln: '1000000000' };
    ((identityProfile.effective_snapshot as Record<string, unknown>).episodes as { aims: Record<string, unknown>[] }[])[0]
      .aims[0].delivery_postcode = 'SW1A 1AA';
    api.fetchReportingBatchPreview.mockResolvedValue({ items: [{ episode_id: 'episode', aim_id: 'aim', decision: 'include' }],
      blocked: false, collection_year: '2026-27', learner_intent: 'default' });
    api.fetchReportingUlnSource.mockResolvedValue({ draft: { plr: { uln: '1000000000' } }, meta: { canEditUln: true } });
    render(<ReportingContextEditor target="learner" profile={identityProfile} learnerId="1" year="2026-27"
      onReload={vi.fn().mockResolvedValue(undefined)} onClose={vi.fn()} />);
    const dialog = screen.getByRole('dialog', { name: 'Edit Learner Admin identity' });
    fireEvent.click(await within(dialog).findByRole('radio', { name: /Force Include in Batch/ }));
    const years = within(dialog).getByRole('combobox', { name: 'Schema Year' });
    expect(await within(years).findByRole('option', { name: '2027–28' })).toBeInTheDocument();
    expect(within(years).getByRole('option', { name: '2026–27' })).toBeInTheDocument();
    expect(years).toHaveValue('2026-27');
    expect(years).toBeEnabled();
    fireEvent.change(years, { target: { value: '2027-28' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    fireEvent.change(within(dialog).getByLabelText(/Reason and supporting evidence/),
      { target: { value: 'Synthetic future-year inclusion' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(api.saveReportingBatchDecision).toHaveBeenCalledWith(
      '1', '2027-28', 'force', 'Synthetic future-year inclusion'));
  });

  it('restores the saved Force Include year when reopening the editor', async () => {
    vi.clearAllMocks();
    vi.mocked(fetchIlrReleases).mockResolvedValueOnce({ releases: [
      { year: '2026-27', schema_release: '', validation_release: '', lars_release: '' },
      { year: '2027-28', schema_release: '', validation_release: '', lars_release: '' },
    ] });
    const identityProfile = structuredClone(profile) as ReportingProfile;
    (identityProfile.effective_snapshot as Record<string, unknown>).learner = { uln: '1000000000' };
    ((identityProfile.effective_snapshot as Record<string, unknown>).episodes as { aims: Record<string, unknown>[] }[])[0]
      .aims[0].delivery_postcode = 'SW1A 1AA';
    api.fetchReportingBatchPreview.mockResolvedValue({ items: [], blocked: false,
      collection_year: '2026-27', learner_intent: 'force', force_collection_year: '2027-28' });
    api.fetchReportingUlnSource.mockResolvedValue({ draft: { plr: { uln: '1000000000' } },
      meta: { canEditUln: true } });
    render(<ReportingContextEditor target="learner" profile={identityProfile} learnerId="1" year="2026-27"
      onReload={vi.fn().mockResolvedValue(undefined)} onClose={vi.fn()} />);
    const dialog = screen.getByRole('dialog', { name: 'Edit Learner Admin identity' });
    expect(await within(dialog).findByRole('radio', { name: /Force Include in Batch/ })).toBeChecked();
    expect(within(dialog).getByRole('combobox', { name: 'Schema Year' })).toHaveValue('2027-28');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    expect(api.saveReportingBatchDecision).not.toHaveBeenCalled();
  });

  it('saves a delivery postcode correction without a second review', async () => {
    vi.clearAllMocks();
    const identityProfile = structuredClone(profile) as ReportingProfile;
    const effective = identityProfile.effective_snapshot as Record<string, unknown>;
    effective.learner = { uln: '1000000000' };
    const aim = (effective.episodes as { aims: Record<string, unknown>[] }[])[0].aims[0];
    aim.delivery_postcode = 'SW1A 1AA';
    api.fetchReportingBatchPreview.mockResolvedValue({ items: [{ episode_id: 'episode', aim_id: 'aim', decision: 'include' }], blocked: false });
    api.fetchReportingUlnSource.mockResolvedValue({ draft: { plr: { uln: '1000000000', records: [] } }, meta: { canEditUln: true } });
    api.openReportingCorrection.mockResolvedValue({ draft_id: 'draft', revision: 1, snapshot: effective });
    api.saveReportingCorrection.mockResolvedValue({ revision: 2, snapshot: effective });
    api.fetchReportingSources.mockResolvedValue({ source_digest: 'digest', proposals: [] });
    const onClose = vi.fn();
    render(<ReportingContextEditor target="learner" profile={identityProfile} learnerId="1" year="2026-27"
      onReload={vi.fn().mockResolvedValue(undefined)} onClose={onClose} />);
    const dialog = screen.getByRole('dialog', { name: 'Edit Learner Admin identity' });
    await waitFor(() => expect(within(dialog).getByRole('radio', { name: /Exclude from Batch/ })).toBeEnabled());
    fireEvent.change(within(dialog).getByLabelText(/Qualification delivery location postcode/),
      { target: { value: 'SW1A 2AA' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    fireEvent.change(within(dialog).getByLabelText(/Reason and supporting evidence/),
      { target: { value: 'Corrected against synthetic delivery location evidence' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(api.saveReportingCorrection).toHaveBeenCalledWith('1', '2026-27', 'draft', 1,
      expect.objectContaining({ kind: 'aim_fields', aim_id: 'aim', field: 'all_aim_fields',
        value: { fields: { delivery_postcode: 'SW1A 2AA' }, basis: null } }),
      'Corrected against synthetic delivery location evidence'));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(api.fetchReportingSources).not.toHaveBeenCalled();
    expect(api.saveReportingBatchDecision).not.toHaveBeenCalled();
    expect(api.saveReportingUlnSource).not.toHaveBeenCalled();
  });
  it('saves a reasoned record removal as a draft without sealing', async () => {
    vi.clearAllMocks();
    api.openReportingCorrection.mockResolvedValue({ draft_id: 'draft', revision: 1, snapshot, source_digest: 'digest' });
    api.saveReportingCorrection.mockResolvedValue({ draft_id: 'draft', revision: 2,
      snapshot: { ...snapshot, episodes: [{ episode_id: 'episode', aims: [{ ...snapshot.episodes[0].aims[0], financial_records: [] }] }] } });
    api.fetchReportingSources.mockResolvedValue({ draft_id: 'draft', draft_revision: 2, source_digest: 'digest',
      previous_source_digest: 'digest', proposals: [{ field: 'learner.uln', current: '1000000000',
        source: '1000000000', changed: false }] });
    api.reconcileReportingSources.mockResolvedValue({ revision: 3, snapshot });
    api.sealReportingCorrection.mockResolvedValue({ candidate: { id: 'next', number: 2 } });
    const onClose = vi.fn();
    render(<ReportingContextEditor target="record:price:remove" profile={profile} learnerId="1" year="2026-27"
      onReload={vi.fn().mockResolvedValue(undefined)} onClose={onClose} />);
    const removal = screen.getByRole('dialog', { name: 'Remove reporting record' });
    fireEvent.change(within(removal).getByLabelText('Reason and supporting evidence'), { target: { value: 'Duplicate price record confirmed against contract' } });
    fireEvent.click(within(removal).getByRole('button', { name: 'Save correction' }));
    expect(api.openReportingCorrection).toHaveBeenCalledWith('1', '2026-27', profile, 'Duplicate price record confirmed against contract');
    await waitFor(() => expect(api.saveReportingCorrection).toHaveBeenCalledWith('1', '2026-27', 'draft', 1,
      expect.objectContaining({ kind: 'child_remove', record_id: 'price', aim_id: 'aim' }),
      'Duplicate price record confirmed against contract'));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(api.fetchReportingSources).not.toHaveBeenCalled();
    expect(api.sealReportingCorrection).not.toHaveBeenCalled();
  });

  it('starts a linked restart episode from Add aim without a page-level restart control', async () => {
    api.openReportingCorrection.mockResolvedValue({ draft_id: 'restart-draft', revision: 1, snapshot });
    const withEpisode = { ...snapshot, episodes: [...snapshot.episodes, {
      episode_id: 'temp:restart', episode_number: 2, restart_of_id: 'episode', transfer_of_id: null,
      fields: { learning_start_date: '2026-11-01' }, aims: [],
    }] };
    api.saveReportingCorrection
      .mockResolvedValueOnce({ draft_id: 'restart-draft', revision: 2, snapshot: withEpisode })
      .mockResolvedValueOnce({ draft_id: 'restart-draft', revision: 3, snapshot: {
        ...withEpisode, episodes: [withEpisode.episodes[0], { ...withEpisode.episodes[1],
          aims: [{ logical_aim_id: 'temp:aim', aim_type: '1', learn_aim_ref: 'ZPROG001' }] }],
      } });
    api.fetchReportingSources.mockResolvedValue({ draft_id: 'restart-draft', draft_revision: 2,
      source_digest: 'digest', previous_source_digest: 'digest', proposals: [] });
    const onClose = vi.fn();
    render(<ReportingContextEditor target="aims" profile={profile} learnerId="1" year="2026-27"
      onReload={vi.fn().mockResolvedValue(undefined)} onClose={onClose} />);
    const dialog = screen.getByRole('dialog', { name: 'Add Learning Aim' });
    fireEvent.change(within(dialog).getByLabelText('Programme episode'), { target: { value: '__new__' } });
    fireEvent.change(within(dialog).getByLabelText('New episode start date'), { target: { value: '2026-11-01' } });
    fireEvent.change(within(dialog).getByLabelText('Learning planned end date'), { target: { value: '2027-11-01' } });
    fireEvent.change(within(dialog).getByLabelText('Reason and supporting evidence'),
      { target: { value: 'Agreed break and restart confirmed against placement records' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add Aim' }));
    await waitFor(() => expect(api.saveReportingCorrection).toHaveBeenCalledWith('1', '2026-27', 'restart-draft', 1,
      expect.objectContaining({ kind: 'episode_add', field: 'episodes', value: {
        mode: 'restart', predecessor_id: 'episode', learning_start_date: '2026-11-01',
      } }), 'Agreed break and restart confirmed against placement records'));
    await waitFor(() => expect(api.saveReportingCorrection).toHaveBeenCalledWith('1', '2026-27', 'restart-draft', 2,
      expect.objectContaining({ kind: 'aim_add', episode_id: 'temp:restart', field: 'aims',
        value: expect.objectContaining({ aim_type: '1', learn_aim_ref: 'ZPROG001',
          start_date: '2026-11-01', planned_end_date: '2027-11-01' }) }),
      'Agreed break and restart confirmed against placement records'));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(api.fetchReportingSources).not.toHaveBeenCalled();
  });

  it('keeps transfer continuation selection inside the contextual Add aim dialog', async () => {
    const transferSnapshot = { ...snapshot, episodes: [
      { ...snapshot.episodes[0], aims: [...snapshot.episodes[0].aims, {
        logical_aim_id: 'component', aim_type: '3', learn_aim_ref: 'Z0001946',
      }] },
      { episode_id: 'transfer', episode_number: 2, transfer_of_id: 'episode',
        continuing_component_ids: [], aims: [] },
    ] };
    api.openReportingCorrection.mockResolvedValue({ draft_id: 'transfer-draft', revision: 1,
      snapshot: transferSnapshot });
    api.saveReportingCorrection
      .mockResolvedValueOnce({ draft_id: 'transfer-draft', revision: 2,
        snapshot: transferSnapshot })
      .mockResolvedValueOnce({ draft_id: 'transfer-draft', revision: 3,
        snapshot: transferSnapshot });
    api.fetchReportingSources.mockResolvedValue({ draft_id: 'transfer-draft', draft_revision: 2,
      source_digest: 'digest', previous_source_digest: 'digest', proposals: [] });
    render(<ReportingContextEditor target="aims" profile={{ ...profile, effective_snapshot: transferSnapshot }}
      learnerId="1" year="2026-27" onReload={vi.fn().mockResolvedValue(undefined)} onClose={vi.fn()} />);
    const dialog = screen.getByRole('dialog', { name: 'Add Learning Aim' });
    fireEvent.change(within(dialog).getByLabelText('Programme episode'), { target: { value: 'transfer' } });
    fireEvent.change(within(dialog).getByLabelText('Learning start date'), { target: { value: '2027-01-01' } });
    fireEvent.change(within(dialog).getByLabelText('Learning planned end date'), { target: { value: '2028-01-01' } });
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Z0001946' }));
    fireEvent.change(within(dialog).getByLabelText('Reason and supporting evidence'),
      { target: { value: 'Continuing component confirmed against transfer evidence' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add Aim' }));
    await waitFor(() => expect(api.saveReportingCorrection).toHaveBeenCalledWith('1', '2026-27', 'transfer-draft', 2,
      expect.objectContaining({ kind: 'episode_continuing', episode_id: 'transfer',
        field: 'continuing_component_ids', value: ['component'] }),
      'Continuing component confirmed against transfer evidence'));
  });
});
