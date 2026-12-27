import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ContractOfServices from '../steps/ContractOfServices';
import { AuthContext, type RbacContextValue } from '@/hooks/useAuth.helpers';

const mock = vi.hoisted(() => ({ fetch: vi.fn(), action: vi.fn(), setSection: vi.fn() }));
vi.mock('../WizardContext.helpers', () => ({ useWizard: () => ({
  userId: '41', isCommercial: false, setSection: mock.setSection,
}) }));
vi.mock('@/api/contractOnboarding', () => ({
  fetchContractOnboarding: mock.fetch, contractInvitationAction: mock.action,
  peekContractOnboarding: () => undefined,
  getContractOnboardingSession: () => 0,
  completedContractUrl: (id: string) => `/enrolment_api/contracts/learner/apprenticeship/${id}/pdf/`,
}));

const ready = { required: true, complete: false, state: 'not_sent', lifecycleStatus: 'ready_to_send',
  contractId: 'fictional', canInvite: true,
  readiness: [
    { key: 'organisation', complete: true, detail: 'Organisation details are ready.', source: 'Organisation record', action: '/users/organisations', owner: 'administrator' },
    { key: 'representative', complete: true, detail: 'Representative is ready.', source: 'Organisation contact', action: '/users/organisations', owner: 'administrator' },
    { key: 'learner', complete: true, detail: 'Learner is ready.', source: 'Learner record', action: '/users', owner: 'administrator' },
    { key: 'programme', complete: true, detail: 'Programme is ready.', source: 'Programme Structure', action: '/users/programme-structure', owner: 'administrator' },
    { key: 'legal', complete: true, detail: 'Terms are ready.', source: 'KBC legal template', action: '/users/contracts', owner: 'administrator' },
    { key: 'corrections', complete: true, detail: 'No corrections.', source: 'Correction requests', action: '/users/contracts', owner: 'administrator' },
    { key: 'declarations', complete: false, detail: 'Employer must declare.', source: 'Employer workflow', action: null, owner: 'employer' },
  ],
  invitationDelivery: { invitation: 'not_issued', delivery: 'not_issued', expiresAt: null, note: null },
  signatureProgress: { employer: 'not_started', kbc: 'not_started' },
  assessmentStatus: 'locked_contract_outstanding',
};

function view(role: 'staff' | 'learner' = 'learner') {
  const value = { auth: { account: { role } } } as unknown as RbacContextValue;
  return render(<AuthContext.Provider value={value}><ContractOfServices /></AuthContext.Provider>);
}
function missing(key: string, detail: string) {
  return ready.readiness.map(item => item.key === key ? { ...item, complete: false, detail } : item);
}

describe('Contract of Services simplified status', () => {
  beforeEach(() => {
    mock.fetch.mockReset().mockResolvedValue(ready);
    mock.action.mockReset();
    mock.setSection.mockClear();
  });

  it('renders exactly the three approved sections, hides completed and premature items', async () => {
    view('staff');
    expect(await screen.findByText('Ready to Send')).toBeInTheDocument();
    expect(screen.getAllByRole('region').map(region => region.getAttribute('aria-label'))).toEqual([
      'Contract status', 'Signatures progress', 'Invitation and delivery',
    ]);
    const status = screen.getByRole('region', { name: 'Contract status' });
    expect(within(status).getByText('All required information is ready.')).toBeInTheDocument();
    expect(within(status).queryByText('Missing Information')).not.toBeInTheDocument();
    expect(screen.queryByText(/Source:/)).not.toBeInTheDocument();
    expect(screen.queryByText('Employer must declare.')).not.toBeInTheDocument();
    expect(screen.queryByText('Invitation expires')).not.toBeInTheDocument();
    expect(screen.queryByText('Initial Assessment Access')).not.toBeInTheDocument();
    expect(mock.setSection).toHaveBeenCalledWith('contractOfServices', { complete: false });
  });

  it('shows only applicable missing information with admin links', async () => {
    mock.fetch.mockResolvedValue({ ...ready, lifecycleStatus: 'setup_incomplete', canInvite: false,
      readiness: missing('organisation', 'Complete address, city and postcode.').map(item =>
        item.key === 'representative' ? { ...item, complete: false, detail: 'Add a designated name and work email.' } : item) });
    view('staff');
    const status = await screen.findByRole('region', { name: 'Contract status' });
    expect(within(status).getAllByRole('listitem')).toHaveLength(2);
    expect(within(status).getByText('Complete address, city and postcode.')).toBeInTheDocument();
    expect(within(status).getByText('Add a designated name and work email.')).toBeInTheDocument();
    expect(within(status).getAllByRole('link', { name: 'Open Organisations' })).toHaveLength(2);
    expect(screen.getByRole('button', { name: 'Send to Employer' })).toBeDisabled();
  });

  it('replaces missing diagnostics with the preparation message for learners', async () => {
    mock.fetch.mockResolvedValue({ ...ready, lifecycleStatus: 'setup_incomplete',
      readiness: missing('representative', 'Add a designated name and work email.') });
    view('learner');
    const status = await screen.findByRole('region', { name: 'Employer agreement' });
    expect(within(status).getByText('Your agreement is being prepared')).toBeInTheDocument();
    expect(screen.queryByText('Add a designated name and work email.')).not.toBeInTheDocument();
    expect(within(status).queryByRole('link')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send to employer' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Copy link' })).toBeDisabled();
    expect(screen.queryByText(/Source:/)).not.toBeInTheDocument();
  });

  it('shows legal approval only when missing and keeps invitation disabled', async () => {
    mock.fetch.mockResolvedValue({ ...ready, lifecycleStatus: 'awaiting_legal_approval', canInvite: false,
      readiness: missing('legal', 'KBC must approve the complete terms.') });
    view('staff');
    expect(await screen.findByText('Awaiting Legal Approval')).toBeInTheDocument();
    expect(screen.getByText('Approved Contract Terms')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open Contracts' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send to Employer' })).toBeDisabled();
  });

  it.each([
    ['awaiting_employer', 'Awaiting Employer'],
    ['employer_completing', 'Employer Completing'],
    ['employer_signed_awaiting_kbc', 'Employer Signed'],
    ['fully_signed', 'Fully Signed'],
  ])('shows the independent %s lifecycle and signature state', async (lifecycleStatus, label) => {
    const signed = lifecycleStatus === 'employer_signed_awaiting_kbc' || lifecycleStatus === 'fully_signed';
    mock.fetch.mockResolvedValue({ ...ready, lifecycleStatus, complete: signed,
      signatureProgress: { employer: signed ? 'signed' : 'not_started',
        kbc: lifecycleStatus === 'fully_signed' ? 'signed' : signed ? 'awaiting' : 'not_started' } });
    view('staff');
    const status = await screen.findByRole('region', { name: 'Contract status' });
    expect(within(status).getByText(label)).toBeInTheDocument();
    const signatures = screen.getByRole('region', { name: 'Signatures progress' });
    expect(within(signatures).getAllByText(signed ? 'Signed' : 'Not started')).toHaveLength(signed && lifecycleStatus === 'fully_signed' || !signed ? 2 : 1);
    if (lifecycleStatus === 'employer_signed_awaiting_kbc') {
      expect(within(signatures).getByText('Awaiting KBC countersignature')).toBeInTheDocument();
      expect(within(status).getByText(/Employer contract requirements are complete/)).toBeInTheDocument();
    }
  });

  it('does not claim assessment access when the employer signed but provisioning is incomplete', async () => {
    mock.fetch.mockResolvedValue({ ...ready, lifecycleStatus: 'employer_signed_awaiting_kbc',
      signatureProgress: { employer: 'signed', kbc: 'awaiting' }, complete: false });
    view();
    expect(await screen.findByText('Employer signed')).toBeInTheDocument();
    expect(screen.queryByText(/Initial Assessment is available/)).not.toBeInTheDocument();
    expect(mock.setSection).toHaveBeenCalledWith('contractOfServices', { complete: false });
  });

  it('lets the learner continue to Initial Assessments while the contract remains unsigned', async () => {
    mock.fetch.mockResolvedValue({ ...ready, assessmentLaunchAllowed: true,
      assessmentStatus: 'available_independent_of_contract' });
    view('learner');
    expect(await screen.findByText('Ready to send')).toBeInTheDocument();
    expect(screen.getByText(/You can continue to Initial Assessments while this is in progress/)).toBeInTheDocument();
    expect(screen.getByText('Employer signature completed').closest('li')).not.toHaveAttribute('data-complete');
  });

  it('keeps invitation and delivery independent, showing expiry only after issue', async () => {
    mock.action.mockResolvedValue({ ...ready, lifecycleStatus: 'awaiting_employer',
      invitationDelivery: { invitation: 'created', delivery: 'failed',
        expiresAt: '2027-01-01T12:00:00Z', note: 'No email was sent.' } });
    view('staff');
    await screen.findByText('Ready to Send');
    fireEvent.click(screen.getByRole('button', { name: 'Send to Employer' }));
    expect(await screen.findByText('Awaiting Employer')).toBeInTheDocument();
    const delivery = screen.getByRole('region', { name: 'Invitation and delivery' });
    expect(within(delivery).getByText('Created')).toBeInTheDocument();
    expect(within(delivery).getByText('Failed')).toBeInTheDocument();
    expect(within(delivery).getByText('Invitation expires')).toBeInTheDocument();
    expect(mock.action).toHaveBeenCalledWith('41', 'send');
  });

  it('shows employer declarations only once an invitation exists', async () => {
    mock.fetch.mockResolvedValue({ ...ready, lifecycleStatus: 'awaiting_employer',
      invitationDelivery: { ...ready.invitationDelivery, invitation: 'created' } });
    view('staff');
    expect(await screen.findByText('Awaiting Employer')).toBeInTheDocument();
    expect(screen.getByText('Required declarations')).toBeInTheDocument();
    expect(screen.getByText('Employer must declare.')).toBeInTheDocument();
  });

  it('hides employer declarations after invitation expiry', async () => {
    mock.fetch.mockResolvedValue({ ...ready, lifecycleStatus: 'expired',
      invitationDelivery: { ...ready.invitationDelivery, invitation: 'expired' } });
    view('staff');
    const status = await screen.findByRole('region', { name: 'Contract status' });
    expect(within(status).getByText('Expired')).toBeInTheDocument();
    expect(screen.queryByText('Required declarations')).not.toBeInTheDocument();
    expect(screen.getByText('All required information is ready.')).toBeInTheDocument();
  });

  it('retries failed status reads and preserves the prior status on refresh failure', async () => {
    mock.fetch.mockRejectedValueOnce(new Error('Raw database exception'));
    view('staff');
    expect(await screen.findByRole('alert')).toHaveTextContent('Contract details could not be refreshed.');
    expect(screen.queryByText('Raw database exception')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('Ready to Send')).toBeInTheDocument();
    mock.fetch.mockRejectedValueOnce(new Error('Again'));
    fireEvent.click(screen.getByRole('button', { name: 'Refresh Contract Details' }));
    await waitFor(() => expect(screen.getByRole('alert')).toBeInTheDocument());
    expect(screen.getByText('Ready to Send')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send to Employer' })).toBeDisabled();
  });
});
