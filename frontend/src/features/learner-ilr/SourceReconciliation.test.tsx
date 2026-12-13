import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SourceReconciliation } from './SourceReconciliation';
import type { LearnerAim } from './api';

const fetchReconciliation = vi.fn();
const applyReconciliation = vi.fn();
vi.mock('./api', () => ({ fetchReconciliation: (...args: unknown[]) => fetchReconciliation(...args),
  applyReconciliation: (...args: unknown[]) => applyReconciliation(...args) }));

describe('learner source reconciliation', () => {
  beforeEach(() => { vi.clearAllMocks(); });

  it('shows provenance and only permits missing or draft discrepancies to be selected', async () => {
    fetchReconciliation.mockResolvedValue({ aim_revision: 3, episode_revision: 5, review_hash: 'reviewed', issues: ['No approved price.'], candidates: [
      { kind: 'hours', type: 'HRS', code: '1', proposed: 200, current: null, current_state: null,
        source: 'signed_training_plan', source_id: 'plan-1', source_revision: '2', status: 'missing', explanation: 'Signed plan.' },
      { kind: 'hours', type: 'HRS', code: '4', proposed: 10, current: 8, current_state: 'confirmed',
        source: 'approved_rpl_report', source_id: 'report-1', source_revision: '1', status: 'protected', explanation: 'Approved RPL.' },
    ] });
    applyReconciliation.mockResolvedValue({ aim: {} });
    const onSaved = vi.fn().mockResolvedValue(undefined);
    render(<SourceReconciliation aim={{ id: 'aim-1' } as LearnerAim} learnerId="123" onSaved={onSaved} />);
    fireEvent.click(screen.getByText('Review source suggestions'));
    fireEvent.click(screen.getByRole('button', { name: 'Refresh evidence' }));
    await waitFor(() => expect(screen.getByText('Signed Training Plan')).toBeInTheDocument());
    expect(screen.getAllByText('Current ILR')).toHaveLength(2);
    expect(screen.getAllByText('Proposed')).toHaveLength(2);
    expect(screen.getByText('Protected')).toBeInTheDocument();
    expect(screen.getByText(/Record plan-1/).closest('details')).not.toHaveAttribute('open');
    const boxes = screen.getAllByRole('checkbox');
    expect(boxes[0]).toBeEnabled();
    expect(boxes[1]).toBeDisabled();
    fireEvent.click(screen.getAllByText('Source evidence details')[0]);
    expect(boxes[0]).not.toBeChecked();
    fireEvent.click(boxes[0]);
    fireEvent.change(screen.getByLabelText(/Reason for applying selected values/), { target: { value: 'Reviewed signed evidence' } });
    fireEvent.click(screen.getByRole('button', { name: 'Review 1 selected suggestion' }));
    expect(screen.getByText('Ready to apply HRS 1')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Apply reviewed suggestions' }));
    await waitFor(() => expect(applyReconciliation).toHaveBeenCalledWith('123', expect.anything(), expect.anything(), ['1'], 'Reviewed signed evidence', expect.any(String)));
    expect(onSaved).toHaveBeenCalledOnce();
  });
});
