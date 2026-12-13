import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeAll, describe, expect, it, vi } from 'vitest';
import { ReportingAimEditDialog } from './ReportingAimEditDialog';

vi.mock('@/features/ilr-reference', () => ({
  IlrReferenceFieldControl: ({ label, value, onChange, disabled, helper, optionRestrictions }: {
    label: string; value: string; onChange: (value: string) => void; disabled?: boolean;
    helper?: string; optionRestrictions?: Record<string, string> }) =>
    <div><label>{label}<input value={value} disabled={disabled} onChange={event => onChange(event.target.value)} /></label>
      {helper && <p>{helper}</p>}{optionRestrictions && <p data-testid="aim-type-restrictions">{JSON.stringify(optionRestrictions)}</p>}</div>,
  LarsAimField: ({ value, onChange }: { value: string; onChange: (value: string) => void }) =>
    <label>Learning aim reference<input value={value} onChange={event => onChange(event.target.value)} /></label>,
  fetchIlrOptions: vi.fn().mockResolvedValue({ options: [{ code: '105', label: 'Adult skills funded' }] }),
  searchLarsAims: vi.fn().mockResolvedValue({ options: [{ code: 'Z0001946', label: 'Synthetic component aim' }] }),
  searchLarsStandards: vi.fn().mockResolvedValue({ options: [{ code: '1', label: 'Network Engineer' }] }),
}));

beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); };
});

const programme = { logical_aim_id: 'programme', aim_type: '1', learn_aim_ref: 'ZPROG001',
  funding_model: '36', programme_type: '25', standard_code: '1', delivery_postcode: 'SW1A 1AA',
  start_date: '2026-09-10', planned_end_date: '2027-09-10', completion_status: '1',
  fam_records: [{ type: 'SOF', code: '105', code_label: 'Adult skills funded' }] };

describe('wide contextual aim editor', () => {
  it('uses the same three-column modal for a component with episode dates and one Add Aim action', async () => {
    const onAdd = vi.fn().mockResolvedValue(undefined);
    render(<ReportingAimEditDialog aim={{}} year="2026-27" busy={false} error="" onClose={vi.fn()}
      creation={{ episodes: [{ episode_id: 'episode', episode_number: 1,
        fields: { learning_start_date: '2026-10-01' }, aims: [programme] }], learner: { postcode: 'SW1A 1AA' },
      onAdd }} />);
    const dialog = screen.getByRole('dialog', { name: 'Add Learning Aim' });
    expect(within(dialog).getByText('Learning start information')).toBeInTheDocument();
    expect(within(dialog).getByText('Learning delivery funding and monitoring')).toBeInTheDocument();
    expect(within(dialog).getByText('Learning end information')).toBeInTheDocument();
    expect(within(dialog).getByLabelText('Aim type')).toHaveValue('3');
    expect(within(dialog).getByLabelText('Learning start date')).toHaveValue('2026-10-01');
    expect(within(dialog).getByLabelText('Learning planned end date')).toHaveValue('');
    fireEvent.change(within(dialog).getByLabelText('Learning aim reference'), { target: { value: 'Z0001946' } });
    await within(dialog).findByRole('option', { name: /Z0001946.*Synthetic component aim/ });
    fireEvent.keyDown(within(dialog).getByLabelText('Learning aim reference'), { key: 'Enter' });
    fireEvent.change(within(dialog).getByLabelText('Learning planned end date'), { target: { value: '2027-08-31' } });
    fireEvent.change(within(dialog).getByLabelText('Reason and supporting evidence'),
      { target: { value: 'Synthetic component evidence' } });
    expect(within(dialog).queryByRole('button', { name: 'Save Changes' })).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add Aim' }));
    await waitFor(() => expect(onAdd).toHaveBeenCalledWith(expect.objectContaining({
      aim_type: '3', learn_aim_ref: 'Z0001946', start_date: '2026-10-01',
      planned_end_date: '2027-08-31', delivery_postcode: 'SW1A 1AA',
    }), 'Synthetic component evidence', 'episode', undefined, []));
  });

  it('shows all three columns and saves changed aim fields in one correction', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(<ReportingAimEditDialog aim={programme} year="2026-27" busy={false} error=""
      onClose={vi.fn()} onSave={onSave} />);
    const dialog = screen.getByRole('dialog', { name: 'Edit Programme Aim' });
    expect(within(dialog).getByText('Learning start information')).toBeInTheDocument();
    expect(within(dialog).getByText('Learning delivery funding and monitoring')).toBeInTheDocument();
    expect(within(dialog).getByText('Learning end information')).toBeInTheDocument();
    expect(within(dialog).queryByLabelText('Section')).not.toBeInTheDocument();
    expect(within(dialog).getByLabelText('Aim type')).toHaveValue('1');
    expect(within(dialog).getByLabelText('Outcome')).toBeDisabled();
    expect(within(dialog).getByLabelText('Withdrawal reason')).toBeDisabled();
    expect(within(dialog).getByLabelText('Outcome grade')).toBeDisabled();
    await waitFor(() => expect(within(dialog).getByText('105 — Adult skills funded')).toBeInTheDocument());
    await waitFor(() => expect(within(dialog).getByText(/Selected: 1 — Network Engineer/)).toBeInTheDocument());
    fireEvent.change(within(dialog).getByLabelText('Delivery location postcode'), { target: { value: 'SW1A 2AA' } });
    fireEvent.change(within(dialog).getByLabelText('Completion status'), { target: { value: '2' } });
    expect(within(dialog).getByLabelText('Outcome')).toBeEnabled();
    fireEvent.change(within(dialog).getByLabelText('Outcome'), { target: { value: '1' } });
    expect(within(dialog).getByLabelText('Outcome grade')).toBeEnabled();
    fireEvent.change(within(dialog).getByLabelText('Reason and supporting evidence'),
      { target: { value: 'Corrected against confirmed placement and assessment records' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save Changes' }));
    await waitFor(() => expect(onSave).toHaveBeenCalledWith({ delivery_postcode: 'SW1A 2AA', completion_status: '2', outcome: '1' },
      'Corrected against confirmed placement and assessment records', false));
  });

  it('routes a reported component reference correction through review and protects its original start date', () => {
    render(<ReportingAimEditDialog aim={{ ...programme, aim_type: '3', learn_aim_ref: 'Z0001946',
      previously_reported: true, original_start_date: '2026-09-10' }} year="2026-27"
      busy={false} error="" onClose={vi.fn()} onSave={vi.fn()} />);
    const dialog = screen.getByRole('dialog', { name: 'Edit Component Aim' });
    expect(within(dialog).getByLabelText('Learning aim reference')).toHaveValue('Z0001946');
    expect(within(dialog).getByLabelText('Original learning start date')).toBeDisabled();
    expect(within(dialog).getByTestId('aim-type-restrictions')).toHaveTextContent('permanent reporting identity');
  });

  it('changes applicable end fields as status moves through withdrawn and agreed break', () => {
    render(<ReportingAimEditDialog aim={programme} year="2026-27" busy={false} error=""
      onClose={vi.fn()} onSave={vi.fn()} />);
    const dialog = screen.getByRole('dialog', { name: 'Edit Programme Aim' });
    fireEvent.change(within(dialog).getByLabelText('Completion status'), { target: { value: '2' } });
    fireEvent.change(within(dialog).getByLabelText('Outcome'), { target: { value: '1' } });
    fireEvent.change(within(dialog).getByLabelText('Outcome grade'), { target: { value: 'A' } });
    fireEvent.change(within(dialog).getByLabelText('Completion status'), { target: { value: '3' } });
    expect(within(dialog).getByLabelText('Outcome')).toBeEnabled();
    expect(within(dialog).getByLabelText('Withdrawal reason')).toBeEnabled();
    expect(within(dialog).getByLabelText('Outcome')).toHaveValue('');
    expect(within(dialog).getByLabelText('Outcome grade')).toHaveValue('');
    fireEvent.change(within(dialog).getByLabelText('Outcome'), { target: { value: '3' } });
    expect(within(dialog).getByLabelText('Outcome grade')).toBeEnabled();
    fireEvent.change(within(dialog).getByLabelText('Withdrawal reason'), { target: { value: '44' } });
    fireEvent.change(within(dialog).getByLabelText('Completion status'), { target: { value: '6' } });
    expect(within(dialog).getByLabelText('Withdrawal reason')).toBeDisabled();
    expect(within(dialog).getByLabelText('Withdrawal reason')).toHaveValue('');
    expect(within(dialog).getByText(/No longer applicable: withdrawal reason/)).toBeInTheDocument();
  });

  it('passes a permitted provisional type correction through the existing save workflow', async () => {
    const draftProgramme = { ...programme, logical_aim_id: 'temp:aim' };
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(<ReportingAimEditDialog aim={draftProgramme} episodeAims={[
      draftProgramme, { logical_aim_id: 'existing-programme', aim_type: '1' },
    ]} year="2026-27" busy={false} error="" onClose={vi.fn()} onSave={onSave} />);
    const dialog = screen.getByRole('dialog', { name: 'Edit Programme Aim' });
    expect(within(dialog).getByTestId('aim-type-restrictions')).not.toHaveTextContent('"3":');
    fireEvent.change(within(dialog).getByLabelText('Aim type'), { target: { value: '3' } });
    fireEvent.change(within(dialog).getByLabelText('Learning aim reference'), { target: { value: 'Z0001946' } });
    fireEvent.click(await within(dialog).findByRole('option', { name: /Z0001946.*Synthetic component aim/ }));
    fireEvent.change(within(dialog).getByLabelText('Reason and supporting evidence'),
      { target: { value: 'Synthetic draft classification correction' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save Changes' }));
    await waitFor(() => expect(onSave).toHaveBeenCalledWith({ aim_type: '3', learn_aim_ref: 'Z0001946' },
      'Synthetic draft classification correction', false));
  });
});
