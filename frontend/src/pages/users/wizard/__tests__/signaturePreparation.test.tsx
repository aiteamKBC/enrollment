import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { SignatureField } from '../steps/fields';

vi.mock('../steps/SignaturePad', () => ({
  SignaturePad: ({ onCommit }: { onCommit: (value: string) => void }) =>
    <button onClick={() => onCommit('data:image/png;base64,NEW')}>Save new test signature</button>,
}));

describe('ILR signature preparation', () => {
  it('waits for the archived revision before opening re-sign, then forwards the fresh signature once', async () => {
    let release!: () => void;
    const prepare = vi.fn(() => new Promise<void>(resolve => { release = resolve; }));
    const onChange = vi.fn();
    render(<SignatureField value="data:image/png;base64,OLD" beforeSign={prepare} onChange={onChange} />);
    fireEvent.click(screen.getByRole('button', { name: 'Re-sign' }));
    expect(prepare).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: 'Re-sign' })).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Save new test signature' })).not.toBeInTheDocument();
    await act(async () => release());
    fireEvent.click(screen.getByRole('button', { name: 'Save new test signature' }));
    expect(onChange).toHaveBeenCalledExactlyOnceWith('data:image/png;base64,NEW');
  });

  it('keeps the retained mark and does not accept a new signature when preparation fails', async () => {
    const onChange = vi.fn();
    render(<SignatureField value="data:image/png;base64,OLD"
      beforeSign={vi.fn().mockRejectedValue(new Error('Synthetic unavailable server'))} onChange={onChange} />);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Re-sign' })); });
    expect(screen.getByRole('alert')).toHaveTextContent('Could not prepare your signature');
    expect(screen.queryByRole('button', { name: 'Save new test signature' })).not.toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
  });

  it('clears a previous preparation error after a field edit has prepared the revision successfully', async () => {
    const onChange = vi.fn();
    const { rerender } = render(<SignatureField value="data:image/png;base64,OLD"
      beforeSign={vi.fn().mockRejectedValue(new Error('Synthetic failure'))} onChange={onChange} />);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Re-sign' })); });
    expect(screen.getByRole('alert')).toBeInTheDocument();
    rerender(<SignatureField value="" onChange={onChange} />);
    fireEvent.click(screen.getByRole('button', { name: 'Click to sign' }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save new test signature' })).toBeInTheDocument();
  });
});
