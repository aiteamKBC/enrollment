import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import ContractAdminPage from './ContractAdminFixturePage';

describe('isolated contract admin preview', () => {
  it('shows fictional contracts, filters them and keeps actions disabled', () => {
    window.history.replaceState(null, '', '/contract-admin-preview');
    render(<MemoryRouter><ContractAdminPage /></MemoryRouter>);
    expect(screen.getAllByRole('tab')).toHaveLength(2);
    expect(screen.getByText(/Fictional contract records · original incomplete Terms source/)).toBeTruthy();
    expect(screen.getByRole('row', { name: /Avery Morgan/ })).toBeTruthy();
    expect(screen.queryByText(/BKSB Initial Assessment/)).toBeNull();
    fireEvent.change(screen.getByLabelText('Search contracts'), { target: { value: 'Riverside' } });
    expect(screen.getByRole('row', { name: /Jordan Ellis/ })).toBeTruthy();
    expect(screen.queryByRole('row', { name: /Avery Morgan/ })).toBeNull();
    fireEvent.change(screen.getByLabelText('Search contracts'), { target: { value: '' } });
    expect((screen.getByRole('button', { name: /^Approve$/ }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('shows correction evidence and the incomplete legal gate', () => {
    window.history.replaceState(null, '', '/contract-admin-preview');
    render(<MemoryRouter><ContractAdminPage /></MemoryRouter>);
    expect(screen.getByText('Our registered office moved.')).toBeTruthy();
    expect(screen.getByText('Before')).toBeTruthy();
    expect(screen.getByText('After')).toBeTruthy();
    expect(screen.getByText('14 Market Street')).toBeTruthy();
    expect(screen.getByText('16 Market Street')).toBeTruthy();
    expect(screen.getByText('Outstanding Requirements').closest('details')?.open).toBe(false);
    expect(screen.getByText('Previous Correction Requests').closest('details')?.open).toBe(false);
    expect(screen.getByText('Audit History').closest('details')?.open).toBe(false);
    expect(screen.getByText(/Postal correction\./).closest('details')?.open).toBe(false);
    expect(screen.getByText(/Incorrect number\./).closest('details')?.open).toBe(false);
    fireEvent.click(screen.getByRole('tab', { name: 'Contract Builder' }));
    expect(screen.getByText('Templates & Versions')).toBeTruthy();
    expect(screen.getByText('Live PDF Preview')).toBeTruthy();
    expect(screen.getByText(/Legal approval is required. Original clauses are incomplete/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Add wording section' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Add question' })).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Publish Version' }) as HTMLButtonElement).disabled).toBe(true);
  });
});
