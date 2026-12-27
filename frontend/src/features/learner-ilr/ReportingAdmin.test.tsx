import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { LearnerReadError, readLearnerJson } from '@/api/learnerRead';
import { fetchDiagnosticStatus, fetchReportingBatchPreview, fetchQaState, createReportingProfile, fetchReportingProfile, fetchReportingProviders, openReportingCorrection,
  fetchReportingSources, reconcileReportingSources, sealReportingCorrection, runReportingValidation } from './reportingAdminApi';
import { createLearnerEpisode, fetchLearnerEpisodes } from './api';
import { ReportingAdmin } from './ReportingAdmin';

vi.mock('@/api/learnerRead', () => ({
  readLearnerJson: vi.fn(),
  LearnerReadError: class extends Error {
    status: number;
    constructor(message: string, status: number) { super(message); this.status = status; }
  },
}));
vi.mock('./reportingAdminApi', () => ({
  fetchReportingProfile: vi.fn(), fetchReportingProviders: vi.fn(),
  fetchDiagnosticStatus: vi.fn(), fetchReportingBatchPreview: vi.fn(), fetchQaState: vi.fn(),
  createReportingProfile: vi.fn(), openReportingCorrection: vi.fn(),
  fetchReportingSources: vi.fn(), reconcileReportingSources: vi.fn(), sealReportingCorrection: vi.fn(), runReportingValidation: vi.fn(),
}));
vi.mock('./api', () => ({ fetchLearnerEpisodes: vi.fn(), createLearnerEpisode: vi.fn() }));
vi.mock('./ReportingAdminOverview', () => ({ ReportingAdminOverview: () => null }));
vi.mock('./ReportingContextEditor', () => ({ ReportingContextEditor: () => null }));

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(readLearnerJson).mockResolvedValue({ results: [] } as never);
  vi.mocked(fetchLearnerEpisodes).mockResolvedValue({ episodes: [] } as never);
  vi.mocked(fetchReportingBatchPreview).mockResolvedValue({ items: [], blocked: false, learner_intent: 'default' } as never);
});
afterEach(cleanup);

it('checks readiness on demand, separates failures and reads saved changes on reopening', async () => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
  vi.mocked(fetchReportingProfile).mockResolvedValue({ profile: null });
  vi.mocked(fetchReportingProviders).mockResolvedValue({ providers: [] });
  render(<ReportingAdmin learnerId="42" />);
  const trigger = await screen.findByRole('button', { name: 'Not ready' });
  const reads = vi.mocked(readLearnerJson);
  expect(reads.mock.calls.some(([url]) => url.includes('/readiness/'))).toBe(false);
  reads.mockRejectedValueOnce(new Error('Network error'));
  fireEvent.click(trigger);
  expect(await screen.findByText(/Readiness could not be verified/)).toBeTruthy();
  const issue = { section: 'Learner reporting identity', field: 'ULN', status: 'Invalid', reason: 'Checksum failed.' };
  reads.mockResolvedValueOnce({ ready: false, issues: [issue,
    { section: 'Hours records', field: 'Planned hours', reason: 'Enter planned hours.', status: 'Missing' }] });
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
  expect(await screen.findByText(/2 outstanding issues/)).toBeTruthy();
  expect(screen.getByText('Hours records (1)')).toBeTruthy();
  expect(screen.getByText('Checksum failed.')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Close readiness details' }));
  reads.mockResolvedValueOnce({ ready: false, issues: [issue] });
  fireEvent.click(trigger);
  expect(await screen.findByText(/1 outstanding issue/)).toBeTruthy();
  expect(screen.queryByText('Planned hours')).toBeNull();
  expect(reads.mock.calls.at(-1)?.[0]).toBe('/enrolment_api/learners/42/ilr/readiness/?year=2026-27');
});

it('keeps current ILR Admin available without creating a reporting profile', async () => {
  vi.mocked(fetchReportingProfile).mockResolvedValue({ profile: null });
  vi.mocked(fetchReportingProviders).mockResolvedValue({ providers: [] });
  render(<ReportingAdmin learnerId="42" supplementary={<p>Base episode history</p>} />);
  expect(await screen.findByText(/An approved reporting identity is required for official reporting/)).toBeTruthy();
  expect(screen.getByText('Reporting setup issues')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Start reporting' })).toBeNull();
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
  fireEvent.click(screen.getByRole('button', { name: 'Show History' }));
  expect(screen.getByText('Base episode history')).toBeTruthy();
});

it('retains an actual start-date conflict without the reconciliation banner', async () => {
  vi.mocked(fetchReportingProfile).mockResolvedValue({ profile: null });
  vi.mocked(fetchReportingProviders).mockResolvedValue({ providers: [
    { id: 'provider', legal_name: 'Synthetic Provider', ukprn: 12345678, status: 'approved' },
  ] });
  const mismatch = 'The recorded ILR learning start differs from the learner-specific programme Start Date.';
  render(<ReportingAdmin learnerId="42" baseEpisodes={[]} episodesLoaded
    preview={{ warnings: [mismatch], missing: [] } as never} />);
  expect(await screen.findByText(mismatch)).toBeInTheDocument();
  expect(screen.queryByText('Programme and ILR reconciliation')).not.toBeInTheDocument();
});

it('shows the administrator access state for a denied learner', async () => {
  vi.mocked(fetchReportingProfile).mockRejectedValue(new LearnerReadError('ILR administrator permission required', 403));
  render(<ReportingAdmin learnerId="42" />);
  expect(await screen.findByText('ILR administration requires an administrator account.')).toBeTruthy();
  expect(screen.queryByText('Reporting persistence is awaiting deployment approval.')).toBeNull();
});

it('does not silently choose between two approved reporting identities', async () => {
  vi.mocked(fetchReportingProfile).mockResolvedValue({ profile: null });
  vi.mocked(fetchReportingProviders).mockResolvedValue({ providers: [
    { id: 'first', legal_name: 'First', ukprn: 12345678, status: 'approved' },
    { id: 'second', legal_name: 'Second', ukprn: 87654321, status: 'approved' },
  ] });
  render(<ReportingAdmin learnerId="42" />);
  expect(await screen.findByText(/More than one reporting identity is approved/)).toBeTruthy();
  expect((screen.getByRole('button', { name: 'Prepare export snapshot' }) as HTMLButtonElement).disabled).toBe(true);
});

it('keeps an existing reporting profile available when provider setup cannot load', async () => {
  vi.mocked(fetchReportingProfile).mockResolvedValue({ profile: {
    id: 'existing', provider_id: 'pinned', candidate: null, open_draft: null,
  } as never });
  vi.mocked(fetchLearnerEpisodes).mockResolvedValue({ episodes: [] } as never);
  vi.mocked(fetchReportingProviders).mockRejectedValue(new Error('Setup unavailable'));
  render(<ReportingAdmin learnerId="42" />);
  expect(await screen.findByRole('heading', { name: 'Reporting actions' })).toBeTruthy();
  expect(screen.queryByText(/Seal a reporting candidate/)).toBeNull();
  expect(screen.getByRole('button', { name: 'Prepare export snapshot' })).toBeTruthy();
  expect(fetchReportingProviders).not.toHaveBeenCalled();
});

it('waits for the episode request when the reporting profile arrives first', async () => {
  vi.mocked(fetchReportingProfile).mockResolvedValue({ profile: null });
  vi.mocked(fetchReportingProviders).mockResolvedValue({ providers: [] });
  const view = render(<ReportingAdmin learnerId="42" baseEpisodes={[]} episodesLoading />);
  await waitFor(() => expect(readLearnerJson).toHaveBeenCalled());
  expect(screen.getByLabelText('Loading learner reporting records')).toBeTruthy();
  expect(screen.queryByText('Reporting setup issues')).toBeNull();
  view.rerender(<ReportingAdmin learnerId="42" baseEpisodes={[]} episodesLoaded />);
  expect(await screen.findByText('Reporting setup issues')).toBeTruthy();
  expect(fetchReportingProfile).toHaveBeenCalledTimes(1);
});

it('reuses the Admin tab episode read instead of fetching it twice', async () => {
  vi.mocked(fetchReportingProfile).mockResolvedValue({ profile: null });
  vi.mocked(fetchReportingProviders).mockResolvedValue({ providers: [] });
  render(<ReportingAdmin learnerId="42" baseEpisodes={[]} episodesLoaded />);
  expect(await screen.findByText('Reporting setup issues')).toBeTruthy();
  expect(fetchLearnerEpisodes).not.toHaveBeenCalled();
});

it('creates the episode and profile only after confirmed review, then opens a correction draft', async () => {
  const profile = { id: 'profile-1', provider_id: 'kbc', candidate: null, open_draft: null } as never;
  vi.mocked(fetchReportingProfile).mockResolvedValueOnce({ profile: null }).mockResolvedValue({ profile });
  vi.mocked(fetchReportingProviders).mockResolvedValue({ providers: [
    { id: 'kbc', legal_name: 'Kent Business College Ltd', ukprn: 10093689, status: 'approved' },
  ] });
  vi.mocked(createLearnerEpisode).mockResolvedValue({ learning_start_date: '2026-09-01' } as never);
  vi.mocked(createReportingProfile).mockResolvedValue(profile);
  vi.mocked(openReportingCorrection).mockResolvedValue({} as never);
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };

  render(<ReportingAdmin learnerId="42" />);
  const action = await screen.findByRole('button', { name: 'Prepare export snapshot' });
  await waitFor(() => expect((action as HTMLButtonElement).disabled).toBe(false));
  expect(createReportingProfile).not.toHaveBeenCalled();
  expect(createLearnerEpisode).not.toHaveBeenCalled();
  fireEvent.click(action);
  fireEvent.change(screen.getByLabelText('Confirmed learning start date'), { target: { value: '2026-09-01' } });
  fireEvent.click(screen.getByLabelText(/I checked prior ILR returns/));
  fireEvent.click(screen.getByLabelText(/I confirmed from the learner's evidence/));
  fireEvent.change(screen.getByLabelText('Reason and evidence of source review'), { target: { value: 'Evidence reviewed' } });
  fireEvent.click(screen.getByRole('button', { name: 'Continue to review' }));
  await waitFor(() => expect(openReportingCorrection).toHaveBeenCalled());
  expect(createLearnerEpisode).toHaveBeenCalledWith('42', expect.objectContaining({
    learning_start_date: '2026-09-01', actual_commencement_confirmed: true,
    history_basis: 'no_prior_return_confirmed',
  }));
  expect(createReportingProfile).toHaveBeenCalledWith('42', '2026-27', 'kbc', '2026-09-01', 'Evidence reviewed');
});

it('only displays Ready for a verified current candidate, then clears it after an unavailable refresh', async () => {
  const candidate = { id: 'r1', sha256: 'sha', number: 1 };
  vi.mocked(fetchReportingProfile).mockResolvedValue({ profile: { candidate, open_draft: null } } as never);
  vi.mocked(fetchReportingBatchPreview).mockResolvedValue(null as never);
  vi.mocked(fetchDiagnosticStatus).mockResolvedValueOnce({ candidate, status: 'qa_verified', diagnostic_export_eligible: true } as never)
    .mockRejectedValueOnce(new Error('Unavailable'));
  vi.mocked(fetchQaState).mockRejectedValue(new Error('Unavailable'));
  const view = render(<ReportingAdmin learnerId="42" baseEpisodes={[]} episodesLoaded />);
  expect(await screen.findByText('Ready')).toBeTruthy();
  expect(fetchQaState).not.toHaveBeenCalled();
  view.rerender(<ReportingAdmin learnerId="42" baseEpisodes={[]} episodesLoaded refreshKey={1} />);
  await waitFor(() => expect(fetchQaState).toHaveBeenCalledTimes(1));
  expect(screen.getByText('Readiness unavailable')).toBeTruthy();
  expect(screen.queryByText('Ready')).toBeNull();
});

it('creates an immutable candidate only when validation is requested after draft edits', async () => {
  const candidate = { id: 'old', sha256: 'old-hash', number: 1 };
  const profile = { id: 'profile', candidate, source_digest: 'old-source',
    open_draft: { id: 'draft', revision: 2, reason: 'Synthetic Admin correction' } };
  vi.mocked(fetchReportingProfile).mockResolvedValue({ profile } as never);
  vi.mocked(fetchDiagnosticStatus).mockResolvedValue({ candidate, status: 'qa_verified',
    diagnostic_export_eligible: true } as never);
  vi.mocked(fetchReportingSources).mockResolvedValue({ source_digest: 'current-source',
    proposals: ['employment_records', 'health_records', 'prior_attainment', 'learner.uln', 'learner.fields']
      .map(field => ({ field, changed: false })) } as never);
  vi.mocked(reconcileReportingSources).mockResolvedValue({ revision: 3 } as never);
  vi.mocked(sealReportingCorrection).mockResolvedValue({ candidate: { id: 'new' } } as never);
  vi.mocked(runReportingValidation).mockResolvedValue({} as never);
  render(<ReportingAdmin learnerId="42" baseEpisodes={[]} episodesLoaded />);
  const validate = await screen.findByRole('button', { name: 'Run Validation' });
  expect(screen.getByRole('button', { name: 'Export to XML' })).toBeDisabled();
  expect(sealReportingCorrection).not.toHaveBeenCalled();
  fireEvent.click(validate);
  await waitFor(() => expect(runReportingValidation).toHaveBeenCalledWith('42', '2026-27'));
  expect(reconcileReportingSources).toHaveBeenCalledWith('42', '2026-27', 'draft', 2,
    expect.objectContaining({ source_digest: 'current-source' }),
    expect.objectContaining({ 'learner.uln': 'keep_correction' }), 'Synthetic Admin correction');
  expect(sealReportingCorrection).toHaveBeenCalledWith('42', '2026-27',
    expect.objectContaining({ source_digest: 'current-source' }),
    'draft', 3, 'Synthetic Admin correction');
});

it('does not seal an export snapshot when authoritative sources changed', async () => {
  const candidate = { id: 'old', sha256: 'old-hash', number: 1 };
  vi.mocked(fetchReportingProfile).mockResolvedValue({ profile: { id: 'profile', candidate,
    open_draft: { id: 'draft', revision: 2, reason: 'Synthetic Admin correction' } } } as never);
  vi.mocked(fetchDiagnosticStatus).mockResolvedValue(null as never);
  vi.mocked(fetchQaState).mockResolvedValue(null as never);
  vi.mocked(fetchReportingSources).mockResolvedValue({ source_digest: 'changed-source',
    proposals: [{ field: 'learner.uln', changed: true }] } as never);
  render(<ReportingAdmin learnerId="42" baseEpisodes={[]} episodesLoaded />);
  fireEvent.click(await screen.findByRole('button', { name: 'Run Validation' }));
  expect(await screen.findByText(/Authoritative learner sources changed/)).toBeInTheDocument();
  expect(reconcileReportingSources).not.toHaveBeenCalled();
  expect(sealReportingCorrection).not.toHaveBeenCalled();
  expect(runReportingValidation).not.toHaveBeenCalled();
});
