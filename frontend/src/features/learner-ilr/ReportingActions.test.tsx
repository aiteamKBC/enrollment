import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeAll, describe, expect, it, vi } from 'vitest';
import { ReportingActions } from './ReportingActions';
import type { DiagnosticStatus, QaState, ReportingProfile } from './reportingAdminApi';

beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); };
});

const profile = {
  id: 'profile', provider_id: 'provider', learner_id: 1, collection_year: '2026-27', reference: 'KBC7M4X9Q2RD',
  revision: 1, history_state: 'new', source_digest: 'digest', fam_records: [], provider_monitoring: [],
  candidate: { id: 'revision', number: 2, sha256: 'hash', created_at: '2026-12-12T10:00:00Z' },
  effective_snapshot: {}, open_draft: null,
  revisions: [{ id: 'revision', number: 2, sha256: 'hash', origin: 'correction', reason: 'Reviewed source',
    created_by: 'staff', created_at: '2026-12-12T10:00:00Z' }], audit_events: [],
} satisfies ReportingProfile;
const state: QaState = {
  status: 'validation_failed', can_review: false, government_submission_ready: false, candidate: profile.candidate,
  human_qa_required: false, qa: null,
  validation: { counts: { error: 1, warning: 0, review_required: 0 }, ready_for_qa: false, rule_release: 'v5',
    issues: [{ severity: 'error', code: 'R_07', message: 'Aim sequence is repeated.', path: 'aim_seq_number',
      official_rule: 'R_07', episode_id: 'episode', aim_id: 'aim', record_id: null }] },
};
const diagnostic = { ...state, can_generate: false, diagnostic_xml: null,
  diagnostic_export_blockers: ['Resolve local validation errors.'] } as DiagnosticStatus;

describe('compact reporting actions', () => {
  it('keeps validation, history and export behind contextual dialogs without optional QA', () => {
    const onResolve = vi.fn();
    render(<ReportingActions profile={profile} state={state} diagnostic={diagnostic} busy={false}
      learnerId="1" year="2026-27" history={<p>Frozen base episode records</p>} onRun={vi.fn()}
      onDecision={vi.fn()} onGenerate={vi.fn()} onResolve={onResolve} onContinueDraft={vi.fn()} />);
    expect(screen.getByRole('heading', { name: 'Reporting actions' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Run Validation' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Show History' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Export to XML' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Human QA' })).not.toBeInTheDocument();
    expect(screen.queryByText('Frozen base episode records')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'View validation findings' }));
    const findings = screen.getByRole('dialog', { name: 'Validation findings' });
    expect(within(findings).getByText('Aim sequence is repeated.')).toBeInTheDocument();
    fireEvent.click(within(findings).getByRole('button', { name: 'Resolve' }));
    expect(onResolve).toHaveBeenCalledWith(state.validation?.issues[0]);
    fireEvent.click(screen.getByRole('button', { name: 'Show History' }));
    const history = screen.getByRole('dialog', { name: 'Reporting history' });
    expect(within(history).getByText('Frozen base episode records')).toBeInTheDocument();
    expect(within(history).getByText('Reviewed source')).toBeInTheDocument();
    fireEvent.click(within(history).getByRole('button', { name: 'Close' }));
    fireEvent.click(screen.getByRole('button', { name: 'Export to XML' }));
    expect(screen.getByText('Resolve local validation errors.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Generate XML preview' })).not.toBeInTheDocument();
  });

  it('retains provider-required QA and requires a reason before recording a decision', () => {
    const onDecision = vi.fn().mockResolvedValue(undefined);
    render(<ReportingActions profile={profile} state={{ ...state, status: 'ready_for_qa', can_review: true,
      human_qa_required: true,
      validation: { ...state.validation!, counts: { error: 0, warning: 0, review_required: 0 }, ready_for_qa: true,
        issues: [] } }} diagnostic={{ ...diagnostic, can_generate: true }} busy={false}
      learnerId="1" year="2026-27" onRun={vi.fn()} onDecision={onDecision} onGenerate={vi.fn()}
      onResolve={vi.fn()} onContinueDraft={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Human QA' }));
    const qa = screen.getByRole('dialog', { name: 'Human QA' });
    expect(within(qa).getByText(/Required by this provider/)).toBeInTheDocument();
    const verify = within(qa).getByRole('button', { name: 'Verify candidate' });
    expect(verify).toBeDisabled();
    fireEvent.change(within(qa).getByLabelText('Decision reason and evidence'),
      { target: { value: 'Synthetic evidence reviewed' } });
    fireEvent.click(verify);
    expect(onDecision).toHaveBeenCalledWith('verified', 'Synthetic evidence reviewed');
  });
});
