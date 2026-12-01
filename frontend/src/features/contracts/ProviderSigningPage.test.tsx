import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ProviderSigningPage from './ProviderSigningPage';

const mocks = vi.hoisted(() => ({
  contractPdf: vi.fn(), contractRequest: vi.fn(),
}));
vi.mock('react-router-dom', () => ({ useParams: () => ({ contractId: 'fictional-contract' }) }));
vi.mock('@/hooks/useAuth.helpers', () => ({ useAuth: () => ({ auth: { user: { fullName: 'Fictional Provider' } } }) }));
vi.mock('@/pages/users/wizard/steps/SignaturePad', () => ({
  SignaturePad: ({ onCommit }: { onCommit: (value: string) => void }) =>
    <button type="button" onClick={() => onCommit('data:image/png;base64,fictional')}>Confirm drawn signature</button>,
}));
vi.mock('./httpClient', () => mocks);

beforeEach(() => {
  mocks.contractPdf.mockReset().mockResolvedValue({ url: 'blob:fictional',
    sha256: 'a'.repeat(64), issueId: 'fictional-issue', termsVersion: 'FICTIONAL-V1' });
  mocks.contractRequest.mockReset().mockResolvedValue({ reviewed: true, status: 'completed' });
  URL.revokeObjectURL = vi.fn();
});

describe('provider countersignature page', () => {
  it('requires PDF review and acceptance before submitting the provider mark', async () => {
    render(<ProviderSigningPage />);
    expect(screen.queryByText('Continue to countersignature')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Open issued PDF' }));
    await screen.findByTitle('Issued Contract of Services PDF for provider review');
    fireEvent.click(screen.getByLabelText('I reviewed this exact issued PDF.'));
    await waitFor(() => expect(mocks.contractRequest).toHaveBeenCalledWith(
      '/provider/fictional-contract/review/', expect.objectContaining({ method: 'POST' })));
    const continueButton = await screen.findByRole('button', { name: 'Continue to countersignature' });
    expect(continueButton).toBeDisabled();
    fireEvent.click(screen.getByLabelText(/I accept the provider obligations/));
    fireEvent.click(continueButton);
    fireEvent.click(screen.getByRole('button', { name: 'Confirm drawn signature' }));
    await waitFor(() => expect(mocks.contractRequest).toHaveBeenCalledWith(
      '/provider/fictional-contract/sign/', expect.objectContaining({ method: 'POST' })));
    const signCall = mocks.contractRequest.mock.calls.find(([path]) => String(path).endsWith('/sign/'));
    const payload = JSON.parse(signCall?.[1]?.body as string);
    expect(payload).toMatchObject({ issueId: 'fictional-issue', sha256: 'a'.repeat(64),
      reviewedHash: 'a'.repeat(64), termsVersion: 'FICTIONAL-V1',
      acceptedTerms: true, authorityDeclared: true });
    expect(await screen.findByText(/completed PDF were recorded/)).toBeInTheDocument();
  });
});
