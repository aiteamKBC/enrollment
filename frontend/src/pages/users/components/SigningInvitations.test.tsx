import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { SigningInvitations } from './SigningInvitations';

const api = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock('@/features/compliance-documents/api', () => ({ request: api.request }));

const channel = (ready: boolean, status = 'ready') => ({
  ready, reason: ready ? '' : 'Issue the remaining items.', status, sentAt: null,
  attempts: 0, recipientEmail: 'person@example.test',
});
const state = (count: number) => ({
  reportReady: true, documentsIssued: Math.min(count, 4), reviewsIssued: Math.max(0, count - 4),
  missing: Array.from({ length: 8 - count }, (_, index) => `Missing ${index + 1}`),
  packageFingerprint: count === 8 ? 'current' : null, previousPackageSentAt: null,
  learner: channel(count === 8), manager: channel(count === 8),
});

afterEach(() => { cleanup(); api.request.mockReset(); });

describe('Signing Invitations', () => {
  it.each([0, 7])('keeps both actions disabled at %i of 8 issued', async count => {
    api.request.mockResolvedValue(state(count));
    render(<SigningInvitations learnerId="42" />);
    await screen.findByText(`Documents: ${Math.min(count, 4)}/4 issued`);
    expect(screen.getByRole('button', { name: 'Send to Learner' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Send to Manager' })).toBeDisabled();
    expect(screen.getAllByText('Pending issuance')).toHaveLength(2);
    expect(screen.getByText(new RegExp(`${count} of 8 required items issued`))).toBeInTheDocument();
  });

  it('enables the independent send actions and uses an explicit request', async () => {
    api.request.mockResolvedValue(state(8));
    render(<SigningInvitations learnerId="42" />);
    fireEvent.click(await screen.findByRole('button', { name: 'Send to Manager' }));
    await waitFor(() => expect(api.request).toHaveBeenCalledWith(
      '/enrolment_api/document-templates/learners/42/signing-invitations/manager/send/',
      'POST', expect.objectContaining({ resend: false, requestKey: expect.any(String) }),
    ));
  });
});
