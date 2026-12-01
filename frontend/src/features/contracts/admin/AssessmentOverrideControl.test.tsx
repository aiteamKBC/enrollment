import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { contractRequest } from '../httpClient';
import { AssessmentOverrideControl } from './AssessmentOverrideControl';

vi.mock('../httpClient', () => ({ contractRequest: vi.fn() }));
const request = vi.mocked(contractRequest);
const off = { applicable: true, enabled: false, revision: 0, history: [] };

describe('learner assessment exception control', () => {
  beforeEach(() => request.mockReset());

  it('requires an explanation before granting and shows the audited decision', async () => {
    request.mockResolvedValueOnce(off).mockResolvedValueOnce({ applicable: true, enabled: true,
      revision: 1, grantedBy: 'admin@example.test', grantedAt: '2026-12-01T10:00:00Z',
      reason: 'Fictional scheduling exception', history: [{ revision: 1, previousState: false,
        enabled: true, reason: 'Fictional scheduling exception', actorEmail: 'admin@example.test', at: '2026-12-01T10:00:00Z' }] });
    render(<AssessmentOverrideControl learnerId={41} />);
    const toggle = await screen.findByRole('switch', { name: 'Allow early Initial Assessment' });
    expect(toggle).toHaveAttribute('aria-checked', 'false');
    fireEvent.click(toggle);
    expect(screen.getByRole('dialog')).toHaveTextContent('The employer contract will remain incomplete');
    const grant = screen.getByRole('button', { name: 'Grant exception' });
    expect(grant).toBeDisabled();
    fireEvent.change(screen.getByRole('textbox', { name: 'Reason for this decision' }),
      { target: { value: 'Fictional scheduling exception' } });
    fireEvent.click(grant);
    await waitFor(() => expect(toggle).toHaveAttribute('aria-checked', 'true'));
    expect(request).toHaveBeenLastCalledWith('/admin/learners/41/assessment-override/', {
      method: 'PUT', body: JSON.stringify({ enabled: true, reason: 'Fictional scheduling exception', expectedRevision: 0 }),
    });
    expect(screen.getByText(/Granted by admin@example.test/)).toBeInTheDocument();
    fireEvent.click(screen.getByText('Exception audit history (1)'));
    expect(screen.getByText(/Previous: Off; new: On/)).toHaveTextContent('Fictional scheduling exception');
  });

  it('refreshes after a concurrent edit and requires a reason to revoke', async () => {
    const on = { applicable: true, enabled: true, revision: 1, grantedBy: 'first@example.test',
      grantedAt: '2026-12-01T10:00:00Z', reason: 'First decision', history: [] };
    request.mockResolvedValueOnce(on)
      .mockRejectedValueOnce(new Error('This exception changed in another admin session.'))
      .mockResolvedValueOnce({ ...off, revision: 2 });
    render(<AssessmentOverrideControl learnerId={42} />);
    fireEvent.click(await screen.findByRole('switch'));
    expect(screen.getByRole('button', { name: 'Revoke exception' })).toBeDisabled();
    fireEvent.change(screen.getByRole('textbox', { name: 'Reason for this decision' }),
      { target: { value: 'Scheduling changed' } });
    fireEvent.click(screen.getByRole('button', { name: 'Revoke exception' }));
    await screen.findAllByText(/changed in another admin session/);
    expect(request).toHaveBeenLastCalledWith('/admin/learners/42/assessment-override/');
  });
});
