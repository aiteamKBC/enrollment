import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeAll, describe, expect, it, vi } from 'vitest';
import { RecordDialog } from './ReportingCorrectionEditor';

beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); };
});

describe('routine ILR record dialogs', () => {
  it('adds a financial record without typed evidence or a reason', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(<RecordDialog group="financial_records" row={null} onClose={vi.fn()} onSave={onSave} requireReason />);
    const dialog = screen.getByRole('dialog', { name: 'Add Financial Record' });
    expect(within(dialog).queryByLabelText('Source evidence or document reference')).not.toBeInTheDocument();
    expect(within(dialog).queryByLabelText('Reason for change')).not.toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText('Type'), { target: { value: 'TNP' } });
    fireEvent.change(within(dialog).getByLabelText('Code'), { target: { value: '1' } });
    fireEvent.change(within(dialog).getByLabelText('Effective date'), { target: { value: '2026-09-10' } });
    fireEvent.change(within(dialog).getByLabelText('Amount (£)'), { target: { value: '10000' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSave).toHaveBeenCalledWith({ type: 'TNP', code: '1',
      date: '2026-09-10', amount: 10000, evidence: '', source: 'staff_confirmed' }, ''));
  });

  it.each([
    ['hours_records', undefined, 'Add Hours Record'],
    ['fam_records', 'ACT', 'Add Apprenticeship Contract Type'],
  ])('keeps Add %s focused on applicable ILR fields', (group, initialType, title) => {
    render(<RecordDialog group={group as string} row={null} initialType={initialType}
      onClose={vi.fn()} onSave={vi.fn()} requireReason />);
    const dialog = screen.getByRole('dialog', { name: title as string });
    expect(within(dialog).queryByLabelText('Source evidence or document reference')).not.toBeInTheDocument();
    expect(within(dialog).queryByLabelText('Reason for change')).not.toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Save' })).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Cancel' })).toBeInTheDocument();
    expect(within(dialog).getByLabelText('Code')).toBeInTheDocument();
  });

  it('requests fresh evidence and a specific reason only after a reported financial correction is attempted', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(<RecordDialog group="financial_records" row={{ type: 'TNP', code: '1',
      date: '2026-09-10', amount: 10000, evidence: 'Original contract', source: 'staff_confirmed' }}
      reportedFinancial requireReason onClose={vi.fn()} onSave={onSave} />);
    const dialog = screen.getByRole('dialog', { name: 'Edit Financial Record' });
    expect(within(dialog).queryByLabelText('Source evidence or document reference')).not.toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText('Amount (£)'), { target: { value: '11000' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    expect(onSave).not.toHaveBeenCalled();
    fireEvent.change(within(dialog).getByLabelText('Source evidence or document reference'),
      { target: { value: 'Amended contract' } });
    fireEvent.change(within(dialog).getByLabelText('Reason for change'),
      { target: { value: 'Correct reported price using amended contract' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSave).toHaveBeenCalledWith(expect.objectContaining({
      amount: 11000, evidence: 'Amended contract',
    }), 'Correct reported price using amended contract'));
  });

  it.each([
    ['hours_records', { type: 'HRS', code: '1', amount: 200, evidence: 'Approved training plan', source: 'staff_confirmed' }, 'Edit Hours Record'],
    ['fam_records', { type: 'ACT', code: '1', date_from: '2026-09-10', date_to: '',
      evidence: 'Signed agreement', source: 'staff_confirmed' }, 'Edit Apprenticeship Contract Type'],
  ])('preserves stored evidence when editing %s without displaying it', async (group, row, title) => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(<RecordDialog group={group as string} row={row} initialType={group === 'fam_records' ? 'ACT' : undefined}
      onClose={vi.fn()} onSave={onSave} requireReason />);
    const dialog = screen.getByRole('dialog', { name: title as string });
    expect(within(dialog).queryByLabelText('Source evidence or document reference')).not.toBeInTheDocument();
    expect(within(dialog).queryByLabelText('Reason for change')).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onSave).toHaveBeenCalledWith(expect.objectContaining({
      evidence: row.evidence, source: row.source,
    }), ''));
  });
});
