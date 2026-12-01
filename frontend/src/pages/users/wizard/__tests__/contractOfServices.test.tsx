import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ContractOfServices from '../steps/ContractOfServices';

const mock = vi.hoisted(() => ({
  fetch: vi.fn(), action: vi.fn(), setSection: vi.fn(),
}));
vi.mock('../WizardContext.helpers', () => ({ useWizard: () => ({
  userId: '41', isCommercial: false, setSection: mock.setSection,
}) }));
vi.mock('@/api/contractOnboarding', () => ({
  fetchContractOnboarding: mock.fetch,
  contractInvitationAction: mock.action,
  completedContractUrl: (id: string) => `/enrolment_api/contracts/learner/apprenticeship/${id}/pdf/`,
}));

const pending = { required: true, complete: false, state: 'not_sent',
  contractId: 'fictional', organisationName: 'Fictional Employer Ltd',
  representativeName: 'Morgan Example', representativeEmail: 'morgan@example.test',
  programmeName: 'Marketing Executive Level 4', invitationExpiresAt: null,
  deliveryStatus: null };

describe('learner Contract of Services step', () => {
  beforeEach(() => {
    mock.fetch.mockReset().mockResolvedValue(pending);
    mock.action.mockReset();
    mock.setSection.mockClear();
  });

  it('states when approved legal terms are unavailable and offers no invitation', async () => {
    mock.fetch.mockResolvedValue({ required: true, complete: false,
      state: 'legal_unavailable', legalAvailable: false,
      message: 'Approved complete contract terms are not available.' });
    render(<ContractOfServices />);
    expect(await screen.findByRole('heading', { name: 'Contract temporarily unavailable' })).toBeInTheDocument();
    expect(screen.getByText('Approved complete contract terms are not available.')).toBeInTheDocument();
    expect(screen.getByText(/agreement cannot be sent until Kent Business College approves/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Send to Employer' })).not.toBeInTheDocument();
    expect(mock.setSection).toHaveBeenCalledWith('contractOfServices', { complete: false });
  });

  it('shows backend prefill and keeps assessment incomplete until the contract completes', async () => {
    render(<ContractOfServices />);
    expect(await screen.findByRole('heading', { name: 'Not sent' })).toBeInTheDocument();
    expect(screen.getByText('Fictional Employer Ltd')).toBeInTheDocument();
    expect(screen.getByText('Marketing Executive Level 4')).toBeInTheDocument();
    expect(screen.getByText('morgan@example.test')).toBeInTheDocument();
    expect(mock.setSection).toHaveBeenCalledWith('contractOfServices', { complete: false });
    expect(screen.queryByRole('button', { name: /sign/i })).not.toBeInTheDocument();
  });

  it('uses the invitation API and refreshes the signed PDF state', async () => {
    mock.action.mockResolvedValueOnce({ ...pending, state: 'awaiting_employer',
      invitationExpiresAt: '2026-12-06T12:00:00Z', shareLink: 'https://example.test/fictional' });
    render(<ContractOfServices />);
    await screen.findByRole('heading', { name: 'Not sent' });
    fireEvent.click(screen.getByRole('button', { name: 'Send to Employer' }));
    expect(await screen.findByRole('heading', { name: 'Awaiting Employer' })).toBeInTheDocument();
    expect(mock.action).toHaveBeenCalledWith('41', 'send');
    mock.fetch.mockResolvedValue({ ...pending, state: 'completed', complete: true,
      fullyExecuted: true, completedPdfAvailable: true });
    fireEvent.click(screen.getByRole('button', { name: 'Refresh status' }));
    await waitFor(() => expect(mock.setSection).toHaveBeenCalledWith('contractOfServices', { complete: true }));
    expect(screen.getByRole('link', { name: 'View fully signed contract PDF' })).toHaveAttribute('href',
      '/enrolment_api/contracts/learner/apprenticeship/41/pdf/');
  });

  it('marks onboarding complete while the provider countersignature is pending', async () => {
    mock.fetch.mockResolvedValue({ ...pending, state: 'awaiting_provider_signature',
      complete: true, onboardingRequirementSatisfied: true, fullyExecuted: false,
      providerApprovalPending: true, employerSignedPdfAvailable: true,
      completedPdfAvailable: false });
    render(<ContractOfServices />);
    expect(await screen.findByRole('heading', { name: 'Awaiting Provider Signature' })).toBeInTheDocument();
    expect(mock.setSection).toHaveBeenCalledWith('contractOfServices', { complete: true });
    expect(screen.getByText(/Initial Assessment is available/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'View employer-signed contract PDF' })).toHaveAttribute('href',
      '/enrolment_api/contracts/learner/apprenticeship/41/pdf/');
    expect(screen.queryByText('Contract fully executed.')).not.toBeInTheDocument();
  });

  it('permits assessment navigation under an admin exception without calling the contract complete', async () => {
    mock.fetch.mockResolvedValue({ ...pending, assessmentAccess: true,
      assessmentLaunchAllowed: true, prerequisiteReason: 'admin_assessment_exception' });
    render(<ContractOfServices />);
    expect(await screen.findByText(/administrator has allowed Initial Assessment/)).toBeInTheDocument();
    expect(mock.setSection).toHaveBeenCalledWith('contractOfServices', { complete: true });
    expect(screen.queryByText('Contract fully executed.')).not.toBeInTheDocument();
  });

  it('preserves navigation to existing assessment evidence after revocation', async () => {
    mock.fetch.mockResolvedValue({ ...pending, assessmentAccess: true, assessmentLaunchAllowed: false });
    render(<ContractOfServices />);
    expect(await screen.findByText(/review an assessment already in progress or completed/)).toBeInTheDocument();
    expect(mock.setSection).toHaveBeenCalledWith('contractOfServices', { complete: true });
  });
});
