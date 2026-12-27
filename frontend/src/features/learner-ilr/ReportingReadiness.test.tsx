import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { readLearnerJson } from '@/api/learnerRead';
import { ReportingReadiness } from './ReportingReadiness';

vi.mock('@/api/learnerRead', () => ({ readLearnerJson: vi.fn() }));
afterEach(cleanup);

it('offers a direct employment editor link for missing Agreement ID readiness', async () => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
  vi.mocked(readLearnerJson).mockResolvedValueOnce({ ready: false, issues: [{
    section: 'Learner reporting identity', field: 'Employment records',
    reason: 'Enter the employer Agreement ID.', status: 'Not confirmed',
    action: 'employment_status',
  }] } as never);
  render(<ReportingReadiness ready={false} learnerId="1638" year="2026-27" />);
  fireEvent.click(screen.getByRole('button', { name: 'Not ready' }));
  expect(await screen.findByRole('link', { name: 'Edit employment status' }))
    .toHaveAttribute('href', '/users/1638?tab=ilr');
});
