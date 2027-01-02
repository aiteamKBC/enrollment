import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import ContractAdminPage from './ContractAdminFixturePage';

describe('isolated contract admin preview', () => {
  it('shows fictional contracts, filters them and keeps actions disabled', () => {
    window.history.replaceState(null, '', '/contract-admin-preview');
    render(<MemoryRouter><ContractAdminPage /></MemoryRouter>);
    expect(screen.getAllByRole('tab')).toHaveLength(2);
    expect(screen.getByText(/Fictional contract records · original incomplete Terms source/)).toBeTruthy();
    expect(screen.getByRole('rowheader', { name: 'Avery Morgan' })).toBeVisible();
    const contracts = within(screen.getByRole('region', { name: 'All Contracts' }));
    expect(within(contracts.getAllByRole('row')[0]).getAllByRole('columnheader').map(header => header.textContent)).toEqual([
      'Learner', 'Organisation', 'Programme', 'Latest version status', 'Last updated', 'Versions',
    ]);
    expect(screen.getByRole('checkbox', { name: 'Awaiting our signature' })).toBeInTheDocument();
    expect(screen.queryByText(/BKSB Initial Assessment/)).toBeNull();
    fireEvent.change(screen.getByLabelText('Search contracts'), { target: { value: 'Riverside' } });
    expect(contracts.getByRole('rowheader', { name: 'Jordan Ellis' })).toBeVisible();
    expect(contracts.queryByRole('rowheader', { name: 'Avery Morgan' })).toBeNull();
    fireEvent.change(screen.getByLabelText('Search contracts'), { target: { value: 'BUS_ADMIN_L3' } });
    expect(contracts.getByRole('rowheader', { name: 'Jordan Ellis' })).toBeVisible();
    expect(contracts.queryByRole('rowheader', { name: 'Avery Morgan' })).toBeNull();
    fireEvent.change(screen.getByLabelText('Search contracts'), { target: { value: '' } });
    expect(screen.getByRole('button', { name: 'Send Invitation' })).toBeDisabled();
  });

  it('shows dated learner versions and the incomplete legal gate', () => {
    window.history.replaceState(null, '', '/contract-admin-preview');
    render(<MemoryRouter><ContractAdminPage /></MemoryRouter>);
    expect(screen.queryByRole('columnheader', { name: 'Contract Status' })).toBeNull();
    const history = screen.getByRole('table', { name: 'Contract versions for Avery Morgan' });
    expect(within(history).getByRole('columnheader', { name: 'Programme' })).toBeVisible();
    expect(within(history).getByRole('button', { name: /Version 1/ })).toBeTruthy();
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

  it('uses the highest version number for the row and shows older versions inline and on hover', () => {
    window.history.replaceState(null, '', '/contract-admin-preview');
    render(<MemoryRouter><ContractAdminPage /></MemoryRouter>);
    const row = within(screen.getByRole('row', { name: /^Avery Morgan/ }));
    expect(row.getByText('Draft')).toBeVisible();
    expect(row.queryByText('Completed')).not.toBeInTheDocument();
    const toggle = row.getByRole('button', { name: 'Versions (2) for Avery Morgan' });
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('table', { name: 'Contract versions for Avery Morgan' })).not.toBeInTheDocument();
    fireEvent.pointerOver(toggle, { pointerType: 'mouse' });
    expect(within(screen.getByRole('tooltip')).getByText('Completed')).toBeVisible();
    fireEvent.keyDown(toggle, { key: 'Escape' });
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    const history = within(screen.getByRole('table', { name: 'Contract versions for Avery Morgan' }));
    expect(history.getAllByRole('row')[1]).toHaveTextContent(/Version 2.*Draft/);
    expect(history.getAllByRole('row')[2]).toHaveTextContent(/Version 1.*Completed/);
    fireEvent.click(history.getByRole('button', { name: /Version 1/ }));
    expect(screen.getByRole('heading', { name: 'Contract Overview' })).toBeVisible();
    expect(history.getByRole('button', { name: /Version 1/ })).toHaveAttribute('aria-pressed', 'true');
  });
});
