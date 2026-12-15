import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeAll, describe, expect, it, vi } from 'vitest';
import { ReportingCorrectionEditor } from './ReportingCorrectionEditor';
import { ReportingValidationPanel } from './ReportingValidationPanel';
import type { QaState } from './reportingAdminApi';

beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); };
});

const episode = { episode_id: 'episode-1', episode_number: 1, aims: [{
  logical_aim_id: 'aim-1', aim_seq_number: 1, aim_type: '1', learn_aim_ref: 'ZPROG001',
  funding_model: '36', programme_type: '25', standard_code: '1', start_date: '2026-09-10',
  planned_end_date: '2027-09-01', completion_status: '1',
  fam_records: [], financial_records: [], hours_records: [], provider_monitoring_records: [],
}] };
const snapshot = { collection_year: '2026-27', prior_attainment: { highest_qualification: 'Level 2' },
  learner_fam_records: [], provider_learner_monitoring_records: [], employment_records: [],
  health_records: [], episodes: [episode] };

describe('structured reporting corrections', () => {
  it('shows concrete before and after values without a raw JSON textarea', () => {
    const before = { ...snapshot, prior_attainment: { highest_qualification: 'Level 1' } };
    render(<ReportingCorrectionEditor snapshot={snapshot} beforeSnapshot={before} onChange={vi.fn()} busy={false} />);
    expect(screen.getByText('Review changes before sealing')).toBeInTheDocument();
    const review = screen.getByRole('table');
    expect(within(review).getByText('Level 1')).toBeInTheDocument();
    expect(within(review).getByText('Level 2')).toBeInTheDocument();
    expect(screen.queryByText(/candidate JSON/i)).not.toBeInTheDocument();
  });

  it('sends an allowlisted field change from a normal control', async () => {
    const onChange = vi.fn().mockResolvedValue(undefined);
    render(<ReportingCorrectionEditor snapshot={snapshot} beforeSnapshot={snapshot} onChange={onChange} busy={false} />);
    fireEvent.click(screen.getByRole('button', { name: 'Edit learning start' }));
    const dialog = screen.getByRole('dialog', { name: 'Edit Learning start' });
    fireEvent.change(within(dialog).getByLabelText('Planned end'), { target: { value: '2027-10-01' } });
    fireEvent.click(within(dialog).getByRole('checkbox'));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save section' }));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ kind: 'aim_fields',
      field: 'learning_start', value: { fields: { planned_end_date: '2027-10-01' }, basis: 'administrative_error' }, aim_id: 'aim-1' }));
  });
});

describe('reporting validation panel', () => {
  it('shows counts, rule ID, affected aim and separate QA status', () => {
    const state: QaState = { status: 'validation_failed', can_review: false, government_submission_ready: false,
      candidate: { id: 'revision-1', number: 2, sha256: 'hash' }, qa: null,
      validation: { counts: { error: 1, warning: 0, review_required: 0 }, ready_for_qa: false,
        rule_release: 'v5-2026-10-22', issues: [{ severity: 'error', code: 'R_07',
          message: 'Aim sequence is repeated.', path: 'aim_seq_number', official_rule: 'R_07',
          episode_id: 'episode-1', aim_id: 'aim-1', aim_label: 'Programme aim 1: ZPROG001', record_id: null }] } };
    render(<ReportingValidationPanel state={state} busy={false} onRun={vi.fn()} onDecision={vi.fn()} />);
    expect(screen.getByText('1 errors')).toBeInTheDocument();
    expect(screen.getByText(/R_07/)).toBeInTheDocument();
    expect(screen.getByText(/Programme aim 1: ZPROG001/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Verify candidate' })).not.toBeInTheDocument();
  });
});
