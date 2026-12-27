import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type {
  SuitabilityRplEvidence,
  SuitabilityRplIssuedDocument,
  SuitabilityRplReport,
  SuitabilityRplState,
} from '@/api/suitabilityRplReport';
import { SuitabilityRplRequestError } from '@/api/suitabilityRplReport';

const api = vi.hoisted(() => ({
  fetchReport: vi.fn(),
  fetchIssued: vi.fn(),
  save: vi.fn(),
  sign: vi.fn(),
  generate: vi.fn(),
  stream: vi.fn(),
  preview: vi.fn(),
  issue: vi.fn(),
}));

vi.mock('@/api/suitabilityRplReport', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/suitabilityRplReport')>()),
  fetchSuitabilityRplReport: api.fetchReport,
  fetchSuitabilityRplIssuedDocuments: api.fetchIssued,
  saveSuitabilityRplReport: api.save,
  signSuitabilityRplReport: api.sign,
  generateSuitabilityRplJustification: api.generate,
  streamSuitabilityRplAi: api.stream,
  previewSuitabilityRplReport: api.preview,
  issueSuitabilityRplReport: api.issue,
}));

vi.mock('@/pages/users/wizard/steps/SignaturePad', () => ({
  SignaturePad: ({ onCommit, onCancel }: { onCommit: (value: string) => void; onCancel: () => void }) => <div>
    <button type="button" onClick={() => onCommit('data:image/png;base64,assessor-signature')}>Complete drawn signature</button>
    <button type="button" onClick={onCancel}>Cancel signature</button>
  </div>,
}));

import { SuitabilityRplReportTab } from './SuitabilityRplReportTab';

const evidence: SuitabilityRplEvidence = {
  learner: { id: '20', name: 'Sam Example', reference: 'SYN-20', employer: 'Example Ltd', jobTitle: 'Assistant', responsibilities: [] },
  programme: { id: 'ME-L4', name: 'Marketing Executive Level 4', level: '4', startDate: '2026-09-01' },
  programmeUnderstanding: [],
  programmeSuitability: { status: 'available', responses: [] },
  skillsRadar: { status: 'available', scaleMaximum: 9, catalogueVersion: '1', items: [] },
  evidence: {
    cv: { status: 'provided', experience: 'Marketing experience', documents: [] },
    qualifications: { status: 'not_provided', items: [], documents: [] },
    plr: { status: 'not_available', message: 'Not available' },
  },
  trainingPlan: { available: true, source: 'authoritative_training_plan', plannedHours: 100, modules: [], message: '' },
  limitations: [],
  capturedAt: '2026-11-15T12:00:00Z',
};

const report: SuitabilityRplReport = {
  id: 'report-2', status: 'finalised', reportReference: 'RPL-20-2', reportVersion: 2, revision: 3,
  parentReportId: 'report-1', amendmentReason: 'Updated assessment', learnerKind: 'apprenticeship', learnerId: '20',
  contextKey: 'synthetic', programmeId: 'ME-L4', programmeName: 'Marketing Executive Level 4', enrolmentReference: 'SYN-20', practicalStartDate: '2026-09-01',
  relevantPriorLearning: false, reductionJustified: false, assessorEvidenceReview: 'Reviewed', noReductionReason: 'No verified prior learning',
  suitabilityOutcome: 'suitable', finalSummary: '', suitabilityJustification: 'Suitable for the programme.', suitabilityReviewed: true,
  suitabilityReviewedAt: '2026-11-15T10:00:00Z', suitabilityReviewedBy: 'Assessor', rplJustification: 'No relevant prior learning.', rplReviewed: true,
  rplReviewedAt: '2026-11-15T10:00:00Z', rplReviewedBy: 'Assessor', cvExtractionAcknowledged: false, cvExtractionAcknowledgedBy: null,
  cvExtractionAcknowledgedAt: null, cvEvidenceVersion: { documentId: '', container: '', blobName: '', sha256: '', extractorVersion: '' },
  sourceSnapshot: evidence, sourceVersions: {}, sourceSnapshotHash: 'snapshot-2',
  trainingHours: { originalHours: 100, reductionHours: 0, remainingHours: 100 },
  reductions: [], createdAt: '2026-11-15T09:00:00Z',
  updatedAt: '2026-11-15T10:00:00Z', finalisedAt: '2026-11-15T10:00:00Z',
};

const issued: SuitabilityRplIssuedDocument = {
  issueId: 'issue-2', title: 'Suitability & RPL Report', issuedAt: '2026-11-15T11:00:00Z', reportId: report.id,
  reportVersion: report.reportVersion, reportRevision: report.revision, pdfSha256: 'trusted-sha256', pdfUrl: '/issued/issue-2/pdf/',
  requiredRoles: ['admin', 'learner', 'employer'],
  signatures: {
    admin: { signed: false, name: '', signedAt: null, method: '' },
    learner: { signed: false, name: '', signedAt: null, method: '' },
    employer: { signed: false, name: '', signedAt: null, method: '' },
  },
  fullySigned: false, signingEnabled: true, signingStatus: 'awaiting_signatures',
};

const state: SuitabilityRplState = {
  report, evidence, sourceVersions: {},
  context: { key: report.contextKey, programmeId: report.programmeId, programmeName: report.programmeName, enrolmentReference: report.enrolmentReference, practicalStartDate: report.practicalStartDate },
  history: [{ id: report.id, reportReference: report.reportReference, programmeName: report.programmeName, status: report.status, reportVersion: report.reportVersion, amendmentReason: report.amendmentReason || '', parentReportId: report.parentReportId || null, finalisedAt: report.finalisedAt }],
  aiEnabled: false,
};

describe('Suitability & RPL assessor signing consent', () => {
  beforeEach(() => {
    api.fetchReport.mockResolvedValue(state);
    api.fetchIssued.mockResolvedValue({ documents: [issued] });
    api.sign.mockResolvedValue({ status: { issueId: issued.issueId } });
    api.preview.mockResolvedValue(new Blob(['%PDF-test'], { type: 'application/pdf' }));
    api.issue.mockResolvedValue({ alreadyIssued: false });
    vi.spyOn(window, 'open').mockReturnValue({ opener: null, closed: false, location: { replace: vi.fn() }, close: vi.fn() } as unknown as Window);
    vi.stubGlobal('URL', Object.assign(class extends URL {}, { createObjectURL: vi.fn(() => 'blob:issued-preview'), revokeObjectURL: vi.fn() }));
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('shows the exact unsupported CV and marks the RPL narrative preliminary', async () => {
    const draft: SuitabilityRplReport = { ...report, status: 'draft',
      cvExtractionCurrent: { status: 'unsupported', errorCode: 'unsupported_type', filename: 'kbc-logo.png' },
      rplAiMetadata: { preliminary: true } };
    api.fetchReport.mockResolvedValue({ ...state, report: draft, aiEnabled: true });
    api.fetchIssued.mockResolvedValue({ documents: [] });
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    expect(await screen.findByRole('heading', { name: 'CV needs attention' })).toBeVisible();
    expect(screen.queryByText('Learner-specific agreement price')).not.toBeInTheDocument();
    expect(screen.getByText("The uploaded CV couldn't be reviewed. AI can continue using the available evidence.")).toBeVisible();
    expect(screen.getByText('Preliminary — CV not reviewed')).toBeVisible();
    expect(screen.getAllByRole('button', { name: 'Generate AI draft' })).toHaveLength(2);
    expect(screen.getByRole('button', { name: 'Analyse RPL Evidence with AI' })).toBeEnabled();
    expect(screen.queryByText(/kbc-logo\.png/)).not.toBeVisible();
    expect(screen.queryByLabelText('Assessor acknowledgement reason')).not.toBeInTheDocument();
    fireEvent.click(screen.getByText('View details'));
    expect(screen.getByText(/kbc-logo\.png/)).toBeVisible();
    expect(screen.getByText(/unsupported_type/)).toBeVisible();
    const acknowledge = screen.getByRole('checkbox', { name: /I acknowledge the approved CV could not be examined/ });
    expect(acknowledge).not.toBeChecked();
    fireEvent.click(acknowledge);
    expect(acknowledge).toBeChecked();
    expect(screen.queryByLabelText('Assessor acknowledgement reason')).not.toBeInTheDocument();
    api.save.mockResolvedValue({ ...state, report: { ...draft, revision: 4, cvExtractionAcknowledged: true } });
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await waitFor(() => expect(api.save).toHaveBeenCalled());
    const payload = api.save.mock.calls[0][2];
    expect(payload.cvExtractionAcknowledged).toBe(true);
    expect(payload).not.toHaveProperty('cvExtractionAcknowledgementReason');
  });

  it('editing an approved RPL justification clears its review confirmation', async () => {
    api.fetchReport.mockResolvedValue({ ...state, report: { ...report, status: 'draft' } });
    api.fetchIssued.mockResolvedValue({ documents: [] });
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    const review = await screen.findByRole('checkbox', { name: /I accept this RPL justification and approve it/ });
    expect(review).toBeChecked();
    fireEvent.change(screen.getByRole('textbox', { name: 'RPL justification' }), { target: { value: 'Revised evidence-grounded explanation.' } });
    expect(review).not.toBeChecked();
  });

  it('keeps an earlier preliminary draft labelled after CV extraction becomes ready', async () => {
    const draft: SuitabilityRplReport = { ...report, status: 'draft',
      cvExtractionCurrent: { status: 'ready', errorCode: '', filename: 'cv.pdf' },
      rplAiMetadata: { preliminary: true } };
    api.fetchReport.mockResolvedValue({ ...state, report: draft, aiEnabled: true });
    api.fetchIssued.mockResolvedValue({ documents: [] });
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    expect(await screen.findByRole('heading', { name: 'CV needs attention' })).toBeVisible();
    expect(screen.getByText('Preliminary \u2014 CV not reviewed')).toBeVisible();
    expect(screen.getByText(/existing AI draft was generated without reviewing it/)).toBeVisible();
    fireEvent.click(screen.getByText('View details'));
    expect(screen.queryByRole('checkbox', { name: /I acknowledge the approved CV/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Analyse RPL Evidence with AI' })).toBeEnabled();
  });

  it('requires the exact issued PDF preview before consent and completes signing afterwards', async () => {
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);

    fireEvent.click(await screen.findByRole('button', { name: 'Sign as assessor' }));
    const consent = screen.getByRole('checkbox', { name: /I have reviewed this exact report version/ });
    expect(consent).toBeDisabled();
    expect(consent).not.toBeChecked();
    expect(screen.getByText('Open the exact issued PDF above to enable consent.')).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Complete drawn signature' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Preview exact issued PDF' }));
    expect(window.open).toHaveBeenCalledWith('about:blank', '_blank');
    await waitFor(() => expect(consent).toBeEnabled());
    expect(api.preview).toHaveBeenCalledWith('apprenticeship', '20', expect.any(Object), {
      id: report.id, version: report.reportVersion, revision: report.revision, issueId: issued.issueId,
    });
    expect(vi.mocked(window.open).mock.results[0].value.location.replace).toHaveBeenCalledWith('blob:issued-preview');
    expect(screen.getByText('The exact issued PDF has been opened. You can now confirm consent.')).toBeVisible();

    fireEvent.click(consent);
    expect(consent).toBeChecked();
    fireEvent.click(screen.getByRole('button', { name: 'Complete drawn signature' }));

    await waitFor(() => expect(api.sign).toHaveBeenCalledWith('apprenticeship', '20', issued.issueId, {
      role: 'admin',
      name: 'Assessor',
      signature: 'data:image/png;base64,assessor-signature',
      consent: true,
      consentText: 'I have reviewed the exact issued Suitability & RPL Report PDF and consent to signing this immutable version.',
    }));
    await waitFor(() => expect(api.fetchIssued).toHaveBeenCalledTimes(2));
  });

  it('recognises a preview from the overview only for the current issued document', async () => {
    const replace = vi.fn();
    vi.mocked(window.open).mockReturnValue({ opener: null, closed: false, location: { replace }, close: vi.fn() } as unknown as Window);
    vi.stubGlobal('URL', Object.assign(class extends URL {}, { createObjectURL: vi.fn(() => 'blob:issued-preview'), revokeObjectURL: vi.fn() }));
    api.preview.mockResolvedValue(new Blob(['%PDF-test'], { type: 'application/pdf' }));
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);

    fireEvent.click(await screen.findByRole('button', { name: 'Preview PDF' }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith('blob:issued-preview'));
    fireEvent.click(screen.getByRole('button', { name: 'Sign as assessor' }));

    expect(screen.getByRole('checkbox', { name: /I have reviewed this exact report version/ })).toBeEnabled();
    expect(screen.getByText('The exact issued PDF has been opened. You can now confirm consent.')).toBeVisible();
  });

  it('keeps signature consent disabled when the exact issued PDF cannot be loaded', async () => {
    api.preview.mockRejectedValue(new Error('This exact saved PDF is unavailable.'));
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    fireEvent.click(await screen.findByRole('button', { name: 'Sign as assessor' }));
    fireEvent.click(screen.getByRole('button', { name: 'Preview exact issued PDF' }));
    await screen.findByText('This exact saved PDF is unavailable.');
    expect(screen.getByRole('checkbox', { name: /I have reviewed this exact report version/ })).toBeDisabled();
    expect(api.sign).not.toHaveBeenCalled();
  });

  it('keeps exact historical PDFs visible without selecting a report in an ambiguous context', async () => {
    const contextError = 'Multiple saved enrolment contexts match this learner. Confirm the learner reference.';
    const older = { ...state.history[0], id: 'other-report', amendmentReason: 'Earlier enrolment' };
    const unissued = { ...state.history[0], id: 'unissued-report', amendmentReason: 'Unissued enrolment' };
    const mismatched = { ...state.history[0], id: 'different-version', amendmentReason: 'Wrong issued version' };
    api.fetchReport.mockResolvedValue({ ...state, report: null, contextError, history: [older, state.history[0], unissued, mismatched] });
    api.fetchIssued.mockResolvedValue({ documents: [
      issued,
      { ...issued, reportId: older.id, issueId: 'older-issue', pdfUrl: '/issued/older-issue/pdf/', signingEnabled: false },
      { ...issued, reportId: mismatched.id, reportVersion: 3, issueId: 'wrong-version', pdfUrl: '/issued/wrong-version/pdf/' },
    ] });

    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);

    expect(await screen.findByRole('alert')).toHaveTextContent(contextError);
    const [olderRow, currentRow, unissuedRow, mismatchedRow] = within(screen.getByRole('region', { name: 'Version history' })).getAllByRole('article');
    expect(within(olderRow).getByRole('link', { name: 'View PDF' })).toHaveAttribute('href', '/issued/older-issue/pdf/');
    expect(within(olderRow).getByText('Electronic signing unavailable')).toBeVisible();
    expect(within(currentRow).getByRole('link', { name: 'View PDF' })).toHaveAttribute('href', issued.pdfUrl);
    expect(within(unissuedRow).queryByRole('link', { name: 'View PDF' })).not.toBeInTheDocument();
    expect(within(mismatchedRow).queryByRole('link', { name: 'View PDF' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Preview PDF' })).not.toBeInTheDocument();
  });

  it('blocks an unmatched finalised report from appearing as an editable unsaved draft', async () => {
    api.fetchReport.mockResolvedValue({ ...state, report: null });
    api.fetchIssued.mockResolvedValue({ documents: [] });
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    expect(await screen.findByRole('alert')).toHaveTextContent('A finalised report exists for this programme');
    expect(screen.queryByText('Unsaved draft')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save draft' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Finalise report' })).not.toBeInTheDocument();
    expect(api.save).not.toHaveBeenCalled();
  });

  it('updates version history after saving a new draft and after finalising it', async () => {
    const draft = { ...report, status: 'draft' as const, finalisedAt: null };
    const draftHistory = [{ ...state.history[0], status: 'draft', finalisedAt: null }];
    api.fetchReport.mockResolvedValue({ ...state, report: null, history: [] });
    api.fetchIssued.mockResolvedValue({ documents: [] });
    api.save.mockResolvedValueOnce({ report: draft, aiEnabled: false, history: draftHistory })
      .mockResolvedValueOnce({ report, aiEnabled: false, history: state.history });
    vi.spyOn(window, 'confirm').mockReturnValue(true);

    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    fireEvent.click(await screen.findByRole('button', { name: 'Save draft' }));

    const history = screen.getByRole('region', { name: 'Version history' });
    const row = await within(history).findByRole('article');
    expect(row).toHaveAttribute('aria-current', 'true');
    expect(within(row).getByText('Draft')).toBeVisible();
    expect(within(row).queryByRole('link', { name: 'View PDF' })).not.toBeInTheDocument();

    const finalise = screen.getByRole('button', { name: 'Finalise report' });
    await waitFor(() => expect(finalise).toBeEnabled());
    fireEvent.click(finalise);
    expect(await within(history).findByText('Finalised')).toBeVisible();
  });

  it('uses the returned finalised revision for immediate preview and issue', async () => {
    const draft = { ...report, status: 'draft' as const, revision: 12, finalisedAt: null };
    const final = { ...report, revision: 13 };
    api.fetchReport.mockResolvedValue({ ...state, report: draft });
    api.fetchIssued.mockResolvedValue({ documents: [] });
    api.save.mockResolvedValue({ ...state, report: final });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);

    fireEvent.click(await screen.findByRole('button', { name: 'Finalise report' }));
    expect((await screen.findAllByText('Finalised & locked')).length).toBeGreaterThan(0);
    expect(screen.queryByText('Unsaved draft')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Preview PDF' }));
    await waitFor(() => expect(api.preview).toHaveBeenCalledWith('apprenticeship', '20',
      expect.any(Object), { id: final.id, version: final.reportVersion, revision: 13, issueId: undefined }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Issue finalised report' })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: 'Issue finalised report' }));
    await waitFor(() => expect(api.issue).toHaveBeenCalledWith('apprenticeship', '20', {
      reportId: final.id, reportVersion: final.reportVersion, reportRevision: 13,
    }));
  });

  it('rehydrates the finalised report after returning to the tab', async () => {
    api.fetchReport.mockResolvedValue({ ...state, report });
    api.fetchIssued.mockResolvedValue({ documents: [] });
    const first = render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    expect((await screen.findAllByText('Finalised & locked')).length).toBeGreaterThan(0);
    first.unmount();
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    expect((await screen.findAllByText('Finalised & locked')).length).toBeGreaterThan(0);
    expect(screen.getByText('Version 2', { selector: 'span' })).toBeVisible();
    expect(screen.queryByText('Unsaved draft')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Finalise report' })).not.toBeInTheDocument();
    expect(api.fetchReport).toHaveBeenCalledTimes(2);
  });

  it('keeps the exact historical PDF and refreshes its signing status after creating an amended version', async () => {
    const amended = { ...report, id: 'report-3', reportVersion: 3, revision: 1, parentReportId: report.id,
      status: 'draft' as const, amendmentReason: 'New evidence', finalisedAt: null };
    const amendedHistory = { ...state.history[0], id: amended.id, reportVersion: 3, status: 'draft',
      parentReportId: report.id, amendmentReason: 'New evidence', finalisedAt: null };
    api.save.mockResolvedValue({ report: amended, aiEnabled: false, history: [amendedHistory, ...state.history] });
    api.fetchIssued.mockResolvedValueOnce({ documents: [issued] })
      .mockResolvedValueOnce({ documents: [{ ...issued, fullySigned: true, signingStatus: 'signed' }] });
    vi.spyOn(window, 'prompt').mockReturnValue('New evidence');

    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    fireEvent.click(await screen.findByRole('button', { name: 'Create amended version' }));

    const history = screen.getByRole('region', { name: 'Version history' });
    expect(await within(history).findByText('Fully signed')).toBeVisible();
    const [draftRow, signedRow] = within(history).getAllByRole('article');
    expect(draftRow).toHaveAttribute('aria-current', 'true');
    expect(within(draftRow).getByText(/Version 3/)).toBeVisible();
    expect(within(draftRow).queryByRole('link', { name: 'View PDF' })).not.toBeInTheDocument();
    expect(within(signedRow).getByRole('link', { name: 'View PDF' })).toHaveAttribute('href', issued.pdfUrl);
    expect(api.save).toHaveBeenCalledWith('apprenticeship', '20', expect.objectContaining({
      newVersion: true, amendmentReason: 'New evidence', finalise: false,
    }));
  });

  it('displays programme totals calculated by the server for recorded reductions', async () => {
    const reduced = {
      ...report,
      relevantPriorLearning: true,
      reductionJustified: true,
      sourceSnapshot: { ...evidence, trainingPlan: { ...evidence.trainingPlan, plannedHours: 200.35 } },
      trainingHours: { originalHours: 200.35, reductionHours: 0.3, remainingHours: 200.05 },
      reductions: [
        { moduleId: 'a', reducedHours: 0.1, ksbCodes: [], evidence: '', assessorComments: '' },
        { moduleId: 'b', reducedHours: 0.2, ksbCodes: [], evidence: '', assessorComments: '' },
      ],
    };
    api.fetchReport.mockResolvedValue({ ...state, report: reduced });

    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    const summary = await screen.findByRole('region', { name: 'Module reductions' });
    for (const hours of ['200.35', '0.3', '200.05']) {
      expect(within(summary).getByText(`${hours} hours`)).toBeVisible();
    }
  });
});


describe('RPL generation and PDF preview', () => {
  beforeEach(() => {
    api.fetchReport.mockResolvedValue({ ...state, report: { ...report, status: 'draft', relevantPriorLearning: null, reductionJustified: null }, aiEnabled: true });
    api.fetchIssued.mockResolvedValue({ documents: [] });
    vi.spyOn(window, 'open').mockReturnValue({ opener: null, closed: false, location: { replace: vi.fn() }, close: vi.fn() } as unknown as Window);
    vi.stubGlobal('URL', Object.assign(class extends URL {}, { createObjectURL: vi.fn(() => 'blob:report-preview'), revokeObjectURL: vi.fn() }));
  });
  afterEach(() => { cleanup(); vi.clearAllMocks(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

  it('shows only justification and explicit suitable confirmation, which editing clears', async () => {
    const draft = { ...report, status: 'draft' as const, suitabilityOutcome: 'suitable' as const };
    api.fetchReport.mockResolvedValue({ ...state, report: draft, aiEnabled: true });
    api.save.mockResolvedValue({ ...state, report: { ...draft, revision: 4, suitabilityOutcome: 'not_assessed', suitabilityReviewed: false } });
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    const card = (await screen.findByRole('heading', { name: 'Suitability assessment' })).closest('section')!;
    expect(within(card).queryByRole('combobox', { name: 'Suitability outcome' })).not.toBeInTheDocument();
    expect(within(card).queryByRole('textbox', { name: 'Decision summary' })).not.toBeInTheDocument();
    const confirmation = within(card).getByRole('checkbox', { name: 'I have reviewed the assessment evidence and confirm that the learner is suitable for this programme.' });
    expect(confirmation).toBeChecked();
    fireEvent.change(within(card).getByRole('textbox', { name: 'Assessment justification' }), { target: { value: 'A revised learner-specific assessment needs another human review.' } });
    expect(confirmation).not.toBeChecked();
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await waitFor(() => expect(api.save).toHaveBeenCalledWith('apprenticeship', '20', expect.objectContaining({
      suitabilityOutcome: 'not_assessed', suitabilityReviewed: false,
    })));
  });

  it('streams provisional text and cancels without approving a partial draft', async () => {
    api.stream.mockImplementation(async (_kind, _id, _type, onDelta: (text: string) => void, signal: AbortSignal) => {
      onDelta('A partial draft.');
      await new Promise((_resolve, reject) => signal.addEventListener('abort', () => reject(new DOMException('Cancelled', 'AbortError'))));
    });
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    const card = (await screen.findByRole('heading', { name: 'Suitability assessment' })).closest('section')!;
    fireEvent.click(within(card).getByRole('button', { name: 'Generate AI draft' }));
    expect(await within(card).findByRole('textbox', { name: 'Assessment justification' })).toHaveValue('A partial draft.');
    expect(within(card).getByRole('checkbox')).not.toBeChecked();
    fireEvent.click(within(card).getByRole('button', { name: 'Cancel generation' }));
    expect(await screen.findByText(/Generation cancelled/)).toBeInTheDocument();
    expect(within(card).getByRole('textbox', { name: 'Assessment justification' })).toHaveValue(report.suitabilityJustification);
    expect(api.save).not.toHaveBeenCalled();
  });

  it('recovers a committed AI draft after stream failure and keeps unsaved RPL selections', async () => {
    const draft = { ...report, status: 'draft' as const, suitabilityOutcome: 'not_assessed' as const,
      relevantPriorLearning: null, reductionJustified: null };
    const latest = { ...draft, revision: 4, suitabilityJustification: 'Saved generated assessment.' };
    api.fetchReport.mockResolvedValueOnce({ ...state, report: draft, aiEnabled: true })
      .mockResolvedValueOnce({ ...state, report: latest, aiEnabled: true });
    api.stream.mockRejectedValue(new Error('The AI stream exceeded the safe response limit.'));
    api.save.mockResolvedValue({ ...state, report: { ...latest, revision: 5 } });
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    fireEvent.click(await screen.findByLabelText('No relevant prior learning'));
    const card = screen.getByRole('heading', { name: 'Suitability assessment' }).closest('section')!;
    fireEvent.click(within(card).getByRole('button', { name: 'Generate AI draft' }));
    expect(await screen.findByText(/report revision were synchronised/)).toBeInTheDocument();
    expect(screen.getByLabelText('No relevant prior learning')).toBeChecked();
    expect(within(card).getByRole('textbox', { name: 'Assessment justification' })).toHaveValue('Saved generated assessment.');
    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await waitFor(() => expect(api.save).toHaveBeenCalledWith('apprenticeship', '20',
      expect.objectContaining({ revision: 4, relevantPriorLearning: false })));
  });

  it('does not reconcile a genuine concurrent decision change or discard local selections', async () => {
    const draft = { ...report, status: 'draft' as const, suitabilityOutcome: 'not_assessed' as const,
      relevantPriorLearning: null, reductionJustified: null };
    const changedElsewhere = { ...draft, revision: 4, relevantPriorLearning: true, reductionJustified: true };
    api.fetchReport.mockResolvedValueOnce({ ...state, report: draft, aiEnabled: true })
      .mockResolvedValueOnce({ ...state, report: changedElsewhere, aiEnabled: true });
    api.stream.mockRejectedValue(new Error('The AI stream exceeded the safe response limit.'));
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    fireEvent.click(await screen.findByLabelText('No relevant prior learning'));
    const card = screen.getByRole('heading', { name: 'Suitability assessment' }).closest('section')!;
    fireEvent.click(within(card).getByRole('button', { name: 'Generate AI draft' }));
    expect(await screen.findByText(/saved assessment changed elsewhere/)).toBeInTheDocument();
    expect(screen.getByLabelText('No relevant prior learning')).toBeChecked();
    expect(screen.getByRole('button', { name: 'Load latest saved report' })).toBeInTheDocument();
  });

  it('keeps selections entered while an AI stream later fails', async () => {
    let fail!: (error: Error) => void;
    api.stream.mockImplementation(() => new Promise((_resolve, reject) => { fail = reject; }));
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    const card = (await screen.findByRole('heading', { name: 'Suitability assessment' })).closest('section')!;
    fireEvent.click(within(card).getByRole('button', { name: 'Generate AI draft' }));
    await waitFor(() => expect(api.stream).toHaveBeenCalled());
    fireEvent.click(screen.getByLabelText('No relevant prior learning'));
    fail(new Error('The AI connection ended before a complete response.'));
    expect(await screen.findByText(/AI connection ended/)).toBeInTheDocument();
    expect(screen.getByLabelText('No relevant prior learning')).toBeChecked();
  });

  it.each([false, true])('saves the current RPL outcome before generating, preserving manual approval (%s)', async reducing => {
    const updated = { ...report, status: 'draft', revision: 4, relevantPriorLearning: reducing, reductionJustified: reducing, rplReviewed: false };
    api.save.mockResolvedValue({ ...state, report: updated });
    api.stream.mockResolvedValue({ reportPatch: { id: updated.id, revision: 5,
      sourceSnapshotHash: updated.sourceSnapshotHash, updatedAt: updated.updatedAt,
      rplJustification: 'Generated narrative for human review.', rplReviewed: false } });
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    fireEvent.click(await screen.findByLabelText(reducing ? 'Relevant prior learning \u2014 training reduction required' : 'No relevant prior learning'));
    const section = screen.getByRole('heading', { name: 'RPL justification' }).closest('section')!;
    fireEvent.click(within(section).getByRole('button', { name: 'Generate AI draft' }));
    await waitFor(() => expect(api.stream).toHaveBeenCalled());
    expect(api.save).toHaveBeenCalledWith('apprenticeship', '20', expect.objectContaining({ revision: 3, finalise: false, relevantPriorLearning: reducing, reductionJustified: reducing }));
    expect(api.save.mock.invocationCallOrder.at(-1)).toBeLessThan(api.stream.mock.invocationCallOrder.at(-1)!);
    expect(within(section).getByRole('checkbox')).not.toBeChecked();
  });

  it('does not generate if saving the current decisions fails validation', async () => {
    api.save.mockRejectedValue(new Error('Financial confirmation is stale'));
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    fireEvent.click(await screen.findByLabelText('No relevant prior learning'));
    fireEvent.click(within(screen.getByRole('heading', { name: 'RPL justification' }).closest('section')!).getByRole('button', { name: 'Generate AI draft' }));
    await screen.findByText('Financial confirmation is stale');
    expect(api.stream).not.toHaveBeenCalled();
  });

  it('opens the PDF tab synchronously, before awaiting the real PDF response', async () => {
    let finish!: (blob: Blob) => void;
    api.preview.mockReturnValue(new Promise<Blob>(resolve => { finish = resolve; }));
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    fireEvent.click(await screen.findByRole('button', { name: /^Preview PDF$/ }));
    expect(window.open).toHaveBeenCalledWith('about:blank', '_blank');
    const tab = vi.mocked(window.open).mock.results[0].value;
    expect(tab.opener).toBeNull();
    expect(tab.location.replace).not.toHaveBeenCalled();
    finish(new Blob(['%PDF-test'], { type: 'application/pdf' }));
    await waitFor(() => expect(tab.location.replace).toHaveBeenCalledWith('blob:report-preview'));
  });

  it('reports popup blocking without pretending a PDF opened', async () => {
    vi.mocked(window.open).mockReturnValue(null);
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    fireEvent.click(await screen.findByRole('button', { name: /^Preview PDF$/ }));
    await screen.findByText('Allow pop-ups to preview the PDF, or use Download PDF.');
    expect(api.preview).not.toHaveBeenCalled();
  });

  it('checks authoritative status after HTTP 500 and recognises a committed finalisation', async () => {
    const draft = { ...report, status: 'draft' as const, revision: 7, finalisedAt: null };
    const finalised = { ...draft, status: 'finalised' as const, revision: 8,
      finalisedAt: '2026-11-15T12:00:00Z' };
    api.fetchReport.mockResolvedValueOnce({ ...state, report: draft })
      .mockResolvedValueOnce({ ...state, report: finalised });
    api.fetchIssued.mockResolvedValue({ documents: [] });
    api.save.mockRejectedValue(new SuitabilityRplRequestError('The report request failed (500).', 500));
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    const onFinalised = vi.fn();
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" onFinalised={onFinalised} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Finalise report' }));
    await waitFor(() => expect(onFinalised).toHaveBeenCalledTimes(1));
    expect(api.save).toHaveBeenCalledTimes(1);
    expect(screen.getAllByText('Finalised & locked').length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: 'Finalise report' })).not.toBeInTheDocument();
  });

  it('blocks another finalisation when a network failure leaves the outcome unknown', async () => {
    const draft = { ...report, status: 'draft' as const, revision: 7, finalisedAt: null };
    const finalised = { ...draft, status: 'finalised' as const, revision: 8,
      finalisedAt: '2026-11-15T12:00:00Z' };
    api.fetchReport.mockResolvedValueOnce({ ...state, report: draft })
      .mockRejectedValueOnce(new Error('Status read unavailable'));
    api.fetchIssued.mockResolvedValue({ documents: [] });
    api.save.mockRejectedValue(new TypeError('Failed to fetch'));
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    fireEvent.click(await screen.findByRole('button', { name: 'Finalise report' }));
    expect(await screen.findByRole('button', { name: 'Check report status' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Finalise report' })).toBeDisabled();
    expect(api.save).toHaveBeenCalledTimes(1);
    api.fetchReport.mockResolvedValueOnce({ ...state, report: finalised });
    fireEvent.click(screen.getByRole('button', { name: 'Check report status' }));
    expect((await screen.findAllByText('Finalised & locked')).length).toBeGreaterThan(0);
    expect(api.save).toHaveBeenCalledTimes(1);
  });

  it('prevents duplicate Finalise clicks while the first request is pending', async () => {
    const draft = { ...report, status: 'draft' as const, revision: 7, finalisedAt: null };
    const finalised = { ...draft, status: 'finalised' as const, revision: 8,
      finalisedAt: '2026-11-15T12:00:00Z' };
    api.fetchReport.mockResolvedValueOnce({ ...state, report: draft });
    api.fetchIssued.mockResolvedValue({ documents: [] });
    let finish!: (value: SuitabilityRplState) => void;
    api.save.mockImplementation(() => new Promise<SuitabilityRplState>(resolve => { finish = resolve; }));
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    render(<SuitabilityRplReportTab kind="apprenticeship" learnerId="20" learnerName="Sam Example" />);
    const button = await screen.findByRole('button', { name: 'Finalise report' });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(api.save).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: 'Finalising…' })).toBeDisabled();
    finish({ ...state, report: finalised });
    expect((await screen.findAllByText('Finalised & locked')).length).toBeGreaterThan(0);
  });
});
