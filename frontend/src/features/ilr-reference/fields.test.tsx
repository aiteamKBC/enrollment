import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { IlrDependentCodeField, IlrReferenceFieldControl } from './fields';

const fetchIlrOptions = vi.hoisted(() => vi.fn());
vi.mock('./api', () => ({ fetchIlrOptions, searchLarsAims: vi.fn() }));
vi.mock('@/components/feature/SelectField', () => ({
  SelectField: ({ label, value, options, helper }: {
    label: string;
    value: string;
    helper?: string;
    options: { value: string; label: string; disabled?: boolean }[];
  }) => <label>{label}<select aria-label={label} value={value} onChange={() => {}}>
    <option value="">Select</option>
    {options.map(option => <option key={option.value} value={option.value} disabled={option.disabled}>{option.label}</option>)}
  </select>{helper && <span>{helper}</span>}</label>,
}));

const context = { year: '2026-27', start_date: '2026-09-01', funding_model: '36' };

describe('ILR reference controls', () => {
  beforeEach(() => {
    fetchIlrOptions.mockReset();
    fetchIlrOptions.mockResolvedValue({ options: [
      { code: '1', label: 'Training price', selectable: true, reason: null },
      { code: '5', label: 'Historical code 5', selectable: false, reason: 'Not in the official catalogue' },
    ] });
  });

  it('displays an existing invalid code and explains why it cannot be selected anew', async () => {
    render(<IlrReferenceFieldControl field="financial_code" context={{ ...context, financial_type: 'TNP' }}
      label="Financial code" value="5" onChange={vi.fn()} />);
    expect(await screen.findByText(/Existing value retained for review/)).toHaveTextContent('Not in the official catalogue');
    expect(screen.getByRole('combobox', { name: 'Financial code' })).toHaveValue('5');
    expect(fetchIlrOptions).toHaveBeenCalledWith('financial_code', expect.objectContaining({
      financial_type: 'TNP', existing_code: '5',
    }), expect.any(AbortSignal));
  });

  it('keeps a sealed aim type visible while explaining a prohibited alternative', async () => {
    fetchIlrOptions.mockResolvedValue({ options: [
      { code: '1', label: 'Programme aim', selectable: true, reason: null },
      { code: '3', label: 'Component learning aim within a programme', selectable: true, reason: null },
    ] });
    render(<IlrReferenceFieldControl field="aim_type" context={{ ...context, programme_type: '25' }}
      label="Aim type" value="1" onChange={vi.fn()}
      helper="Sealed aim identity" optionRestrictions={{ '3': 'A sealed aim type cannot change.' }} />);
    expect(await screen.findByRole('option', { name: /3.*Component/ })).toBeDisabled();
    expect(screen.getByRole('combobox', { name: 'Aim type' })).toHaveValue('1');
    expect(screen.getByText('Sealed aim identity')).toBeInTheDocument();
  });

  it('clears a draft code when its parent type changes, even if both use code 1', async () => {
    const onChange = vi.fn();
    const props = { field: 'financial_code' as const, context, label: 'Financial code', value: '1', onChange };
    const rendered = render(<IlrDependentCodeField {...props} parentCode="TNP" recordStatus="draft" />);
    rendered.rerender(<IlrDependentCodeField {...props} parentCode="PMR" recordStatus="draft" />);
    await waitFor(() => expect(onChange).toHaveBeenCalledWith(''));
    expect(screen.getByText('Type changed. Select the corresponding code again.')).toBeInTheDocument();
  });

  it('keeps a reported code for an authorised correction', async () => {
    const onChange = vi.fn();
    const props = { field: 'financial_code' as const, context, label: 'Financial code', value: '1', onChange };
    const rendered = render(<IlrDependentCodeField {...props} parentCode="TNP" recordStatus="reported" />);
    rendered.rerender(<IlrDependentCodeField {...props} parentCode="PMR" recordStatus="reported" />);
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByText(/reported code needs an authorised correction/)).toBeInTheDocument();
  });
});
