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
    expect(screen.getByRole('checkbox', { name: 'Awaiting our signature' })).toBeInTheDocument();
    expect(screen.queryByText(/BKSB Initial Assessment/)).toBeNull();
    fireEvent.change(screen.getByLabelText('Search contracts'), { target: { value: 'Riverside' } });
    expect(screen.getByRole('row', { name: /Jordan Ellis/ })).toBeTruthy();
    expect(screen.queryByRole('row', { name: /Avery Morgan/ })).toBeNull();
    fireEvent.change(screen.getByLabelText('Search contracts'), { target: { value: '' } });
    expect(screen.getByRole('button', { name: 'Send Invitation' })).toBeDisabled();
  });

  it('shows dated learner versions and the incomplete legal gate', () => {
    window.history.replaceState(null, '', '/contract-admin-preview');
    render(<MemoryRouter><ContractAdminPage /></MemoryRouter>);
    expect(screen.queryByRole('columnheader', { name: 'Contract Status' })).toBeNull();
    expect(screen.getByRole('heading', { name: 'Contract versions for Avery Morgan' })).toBeTruthy();
    expect(screen.getByRole('button', { name: /Version 1/ })).toBeTruthy();
    expect(screen.queryByText('Correction Review')).toBeNull();
    expect(screen.getByText('Outstanding Requirements').closest('details')?.open).toBe(false);
    fireEvent.click(screen.getByRole('tab', { name: 'Contract Builder' }));
    expect(screen.getByText('Templates & Versions')).toBeTruthy();
    expect(screen.queryByText('Live PDF Preview')).toBeNull();
    const programme = screen.getByRole('button', { name: /^Programme & Funding/ });
    expect(programme).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(programme);
    expect(screen.getByRole('button', { name: 'Add question' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Declarations & terms/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Edit terms' }));
    expect(screen.getByText('Terms and Conditions', { selector: 'strong' })).toBeVisible();
    expect(screen.getByRole('textbox', { name: 'Acceptance checkbox label' })).toBeVisible();
    fireEvent.click(screen.getByText('Agreement wording & signatures', { selector: 'summary' }));
    expect(screen.getByRole('button', { name: 'Add wording section' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Review & Publish' })).toBeDisabled();
  });
});
