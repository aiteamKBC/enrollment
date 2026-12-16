import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { StrictMode } from 'react';
import type { ContractOnboardingStatus } from '@/api/contractOnboarding';
import { setCachedResourceScope } from '@/api/cachedRequest';
import { AuthContext, type RbacContextValue } from '@/hooks/useAuth.helpers';
import ContractOfServices from '../steps/ContractOfServices';

const mock = vi.hoisted(() => ({ fetch: vi.fn(), action: vi.fn(), peek: vi.fn(), setSection: vi.fn(), write: vi.fn(), userId: 'fictional-41' }));
vi.mock('../WizardContext.helpers', () => ({ useWizard: () => ({ userId: mock.userId, isCommercial: false, setSection: mock.setSection }) }));
vi.mock('@/api/contractOnboarding', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/contractOnboarding')>(),
  fetchContractOnboarding: mock.fetch, contractInvitationAction: mock.action, peekContractOnboarding: mock.peek,
}));

const ready: ContractOnboardingStatus = {
  required: true, complete: false, state: 'not_sent', lifecycleStatus: 'ready_to_send', contractId: 'fictional-contract',
  canInvite: true, canCopyInvitation: true, invitationId: null,
  representativeName: 'James Smith', organisationName: 'Example Company Ltd', representativeEmail: 'james@example.test',
  signatureProgress: { employer: 'not_started', kbc: 'not_started' },
  invitationDelivery: { invitation: 'not_issued', delivery: 'not_issued', expiresAt: null, note: null },
  assessmentLaunchAllowed: false, assessmentStatus: 'locked_contract_outstanding',
};
const expiry = '2099-01-01T12:00:00Z';
const invitation = (delivery = 'sent', id = 'fictional-invitation'): ContractOnboardingStatus => ({ ...ready,
  lifecycleStatus: 'awaiting_employer', state: 'awaiting_employer', invitationId: id, invitationExpiresAt: expiry, canCopyInvitation: false,
  invitationDelivery: { invitation: delivery === 'sent' ? 'sent' : 'created', delivery, expiresAt: expiry, note: null },
});
const link = 'https://enrolment.example.test/contract-invitation/fictional-invitation#t=fictional-secret';
const learnerView = () => <AuthContext.Provider value={{ auth: { account: { role: 'learner' } } } as RbacContextValue}><ContractOfServices /></AuthContext.Provider>;
const view = () => render(learnerView());
const stage = (label: string) => screen.getByText(label, { exact: true }).closest('li')!;

beforeEach(() => {
  mock.userId = 'fictional-41'; mock.fetch.mockReset().mockResolvedValue(ready);
  mock.action.mockReset(); mock.peek.mockReset(); mock.setSection.mockClear(); mock.write.mockReset().mockResolvedValue(undefined);
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: mock.write } });
});
afterEach(() => setCachedResourceScope(''));

describe('learner employer agreement', () => {
  it('keeps a snapshot visible while a fresh read verifies invitation actions and assessment eligibility', async () => {
    let finish!: (value: ContractOnboardingStatus) => void;
    mock.peek.mockReturnValue({ ...ready, assessmentLaunchAllowed: true, complete: true });
    mock.fetch.mockReturnValue(new Promise(resolve => { finish = resolve; }));
    view();
    expect(screen.getByText('Ready to send')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send to employer' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Copy link' })).toBeDisabled();
    expect(stage('Initial Assessments available')).not.toHaveAttribute('data-complete');
    expect(mock.setSection).not.toHaveBeenCalled();
    await act(async () => finish(ready));
    expect(screen.getByRole('button', { name: 'Send to employer' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Copy link' })).toBeEnabled();
    expect(mock.setSection).toHaveBeenLastCalledWith('contractOfServices', { complete: false });
  });

  it.each(['learner', 'session'])('discards a delayed copy result after a %s change', async context => {
    let finish!: (value: ContractOnboardingStatus) => void;
    mock.action.mockReturnValue(new Promise(resolve => { finish = resolve; }));
    const mounted = view();
    await screen.findByText('Ready to send');
    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));
    mock.fetch.mockResolvedValue({ ...ready, canInvite: false, representativeName: 'New representative' });
    if (context === 'learner') {
      mock.userId = 'fictional-42';
      mounted.rerender(learnerView());
    } else {
      act(() => { setCachedResourceScope('different-session'); });
    }
    await screen.findByText('New representative');
    await act(async () => finish({ ...invitation('created'), shareLink: link }));
    expect(screen.getByText('New representative')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Copy link' })).toBeDisabled();
    expect(mock.write).not.toHaveBeenCalled();
  });

  it('reuses the initial in-flight request through StrictMode without caching completed status', async () => {
    let resolve!: (value: ContractOnboardingStatus) => void;
    mock.fetch.mockReturnValue(new Promise(done => { resolve = done; }));
    const mounted=render(<StrictMode><AuthContext.Provider value={{ auth: { account: { role: 'learner' } } } as RbacContextValue}><ContractOfServices /></AuthContext.Provider></StrictMode>);
    expect(mock.fetch).toHaveBeenCalledTimes(1);
    await act(async () => resolve(ready));
    expect(screen.getByText('Ready to send')).toBeInTheDocument();
    mounted.unmount(); mock.fetch.mockResolvedValue(ready);
    view(); await screen.findByText('Ready to send');
    expect(mock.fetch).toHaveBeenCalledTimes(2);
  });

  it('acknowledges queued mail without blocking Copy and stops progress reads when persisted delivery completes', async () => {
    vi.useFakeTimers();
    try {
      view(); await act(async () => undefined);
      const queued={...invitation('queued'),canCopyInvitation:true,deliveryJob:{id:'501',state:'queued' as const,updatedAt:expiry}};
      mock.action.mockResolvedValue(queued);
      await act(async () => fireEvent.click(screen.getByRole('button',{name:'Send to employer'})));
      expect(screen.getByRole('button',{name:'Copy link'})).toBeEnabled();
      expect(stage('Invitation sent to employer')).not.toHaveAttribute('data-complete');
      mock.fetch.mockResolvedValue({...invitation(),deliveryJob:{...queued.deliveryJob,state:'sent'}});
      await act(async () => vi.advanceTimersByTimeAsync(1000));
      expect(screen.getByRole('button',{name:'Sent to employer'})).toBeDisabled();
      await act(async () => vi.advanceTimersByTimeAsync(120000));
      expect(mock.fetch).toHaveBeenCalledTimes(2);
      expect(mock.action).toHaveBeenCalledTimes(1);
      expect(mock.setSection).toHaveBeenCalledTimes(1);
    } finally { vi.useRealTimers(); }
  });

  it('bounds progress requests for a stalled explicit delivery and cancels them on unmount', async () => {
    vi.useFakeTimers();
    try {
      const queued={...invitation('queued'),canCopyInvitation:true,deliveryJob:{id:'501',state:'queued' as const,updatedAt:expiry}};
      mock.fetch.mockResolvedValue(queued);
      const mounted=view(); await act(async () => undefined);
      await act(async () => vi.advanceTimersByTimeAsync(120000));
      expect(mock.fetch).toHaveBeenCalledTimes(6); // initial + five bounded progress reads
      await act(async () => vi.advanceTimersByTimeAsync(120000));
      expect(mock.fetch).toHaveBeenCalledTimes(6);
      mounted.unmount();
      await act(async () => vi.advanceTimersByTimeAsync(120000));
      expect(mock.fetch).toHaveBeenCalledTimes(6);
    } finally { vi.useRealTimers(); }
  });
  it('shows the registered representative and concise ready state without staff diagnostics or learner signing', async () => {
    mock.fetch.mockResolvedValue({ ...ready, message: 'Missing levy status', readiness: [
      { key: 'organisation', complete: false, detail: 'Missing organisation size', source: 'private configuration', owner: 'administrator', action: '/users/contracts' },
    ] });
    view(); await screen.findByText('Ready to send');
    for (const text of ['James Smith', 'Example Company Ltd', 'james@example.test']) expect(screen.getByText(text)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send to employer' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Copy link' })).toBeEnabled();
    expect(screen.queryByText(/Missing levy|Missing organisation|private configuration/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /sign|resend/i })).not.toBeInTheDocument();
    expect(stage('Agreement prepared')).toHaveAttribute('data-complete', 'true');
    expect(stage('Invitation sent to employer')).not.toHaveAttribute('data-complete');
    expect(mock.action).not.toHaveBeenCalled();
    expect(mock.setSection).toHaveBeenCalledWith('contractOfServices', { complete: false });
  });

  it.each(['setup_incomplete', 'awaiting_legal_approval', 'correction_requested'] as const)('shows only the preparation explanation with disabled actions for %s', async lifecycleStatus => {
    mock.fetch.mockResolvedValue({ ...ready, canInvite: false, canCopyInvitation: false, lifecycleStatus,
      message: 'Unapproved legal terms and missing organisation size', missingInformation: ['legal_unavailable'],
      readiness: [{ key: 'legal', complete: false, detail: 'Internal template not published', source: 'private', owner: 'administrator', action: '/users/contracts' }] });
    view(); await screen.findByText('Your agreement is being prepared');
    expect(screen.getByText('Our enrolment team is preparing your employer agreement. You will be able to send it once it is ready.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send to employer' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Copy link' })).toBeDisabled();
    expect(screen.queryByText(/Unapproved legal|Internal template|Missing Information/)).not.toBeInTheDocument();
    expect(mock.action).not.toHaveBeenCalled();
  });

  it('sends once on explicit action and waits for persisted delivery state before marking invitation sent', async () => {
    let resolve!: (value: ContractOnboardingStatus) => void;
    mock.action.mockReturnValue(new Promise(done => { resolve = done; }));
    view(); await screen.findByText('Ready to send');
    const send = screen.getByRole('button', { name: 'Send to employer' });
    fireEvent.click(send); fireEvent.click(send);
    expect(mock.action).toHaveBeenCalledExactlyOnceWith('fictional-41', 'send');
    expect(screen.getByRole('button', { name: 'Sending…' })).toBeDisabled();
    expect(stage('Invitation sent to employer')).not.toHaveAttribute('data-complete');
    await act(async () => { resolve(invitation()); });
    expect(screen.getByRole('button', { name: 'Sent to employer' })).toBeDisabled();
    expect(stage('Invitation sent to employer')).toHaveAttribute('data-complete', 'true');
    expect(mock.setSection).toHaveBeenLastCalledWith('contractOfServices', { complete: false });
    expect(mock.write).not.toHaveBeenCalled();
  });

  it('does not claim a created or failed invitation was delivered, and allows an explicit delivery retry', async () => {
    mock.action.mockResolvedValueOnce(invitation('retry_available')).mockResolvedValueOnce(invitation());
    view(); await screen.findByText('Ready to send');
    fireEvent.click(screen.getByRole('button', { name: 'Send to employer' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('The invitation could not be sent.');
    expect(stage('Invitation sent to employer')).not.toHaveAttribute('data-complete');
    expect(screen.getByRole('button', { name: 'Send to employer' })).toBeEnabled();
    fireEvent.click(screen.getByRole('button', { name: 'Send to employer' }));
    await screen.findByRole('button', { name: 'Sent to employer' });
    expect(mock.action.mock.calls.map(call => call[1])).toEqual(['send', 'send']);
  });

  it('refreshes an uncertain send outcome before allowing another action and never leaks raw errors', async () => {
    mock.action.mockRejectedValue(new Error('Private database and provider diagnostics'));
    view(); await screen.findByText('Ready to send');
    fireEvent.click(screen.getByRole('button', { name: 'Send to employer' }));
    await screen.findByRole('alert');
    expect(screen.queryByText(/Private database/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send to employer' })).toBeDisabled();
    mock.fetch.mockResolvedValue(invitation());
    fireEvent.click(within(screen.getByRole('alert')).getByRole('button', { name: 'Refresh status' }));
    await screen.findByRole('button', { name: 'Sent to employer' });
    expect(mock.action).toHaveBeenCalledTimes(1);
  });

  it('creates a secure copy link only on click, writes it to the clipboard, and reuses the current in-memory link', async () => {
    const copied = { ...invitation('created'), canCopyInvitation: true, shareLink: link };
    mock.action.mockResolvedValue(copied);
    view(); await screen.findByText('Ready to send');
    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));
    await screen.findByRole('button', { name: 'Link copied' });
    expect(mock.action).toHaveBeenCalledExactlyOnceWith('fictional-41', 'copy');
    expect(mock.write).toHaveBeenCalledExactlyOnceWith(link);
    fireEvent.click(screen.getByRole('button', { name: 'Link copied' }));
    await waitFor(() => expect(mock.write).toHaveBeenCalledTimes(2));
    expect(mock.action).toHaveBeenCalledTimes(1);
    expect(stage('Invitation sent to employer')).not.toHaveAttribute('data-complete');
    expect(screen.queryByText(link)).not.toBeInTheDocument();
  });

  it('discards an old copy link when sending rotates the invitation identity', async () => {
    mock.action.mockResolvedValueOnce({ ...invitation('created'), canCopyInvitation: true, shareLink: link })
      .mockResolvedValueOnce(invitation('sent', 'replacement-invitation'));
    view(); await screen.findByText('Ready to send');
    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));
    await screen.findByRole('button', { name: 'Link copied' });
    fireEvent.click(screen.getByRole('button', { name: 'Send to employer' }));
    await screen.findByRole('button', { name: 'Sent to employer' });
    expect(screen.getByRole('button', { name: 'Copy link' })).toBeDisabled();
    expect(mock.write).toHaveBeenCalledTimes(1);
  });

  it('does not mint a replacement token just to copy an already-issued, unretrievable link', async () => {
    mock.fetch.mockResolvedValue(invitation()); view();
    await screen.findByRole('button', { name: 'Sent to employer' });
    expect(screen.getByRole('button', { name: 'Copy link' })).toBeDisabled();
    expect(mock.action).not.toHaveBeenCalled();
  });

  it('reports clipboard failures safely without sending or generating another invitation', async () => {
    mock.action.mockResolvedValue({ ...invitation('created'), canCopyInvitation: true, shareLink: link });
    mock.write.mockRejectedValue(new Error('Clipboard denied'));
    view(); await screen.findByText('Ready to send');
    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('The browser could not copy');
    expect(mock.action).toHaveBeenCalledExactlyOnceWith('fictional-41', 'copy');
    expect(screen.queryByRole('button', { name: 'Link copied' })).not.toBeInTheDocument();
  });

  it.each(['2000-01-01T12:00:00Z', 'invalid-date'])('never copies a returned link with an unusable expiry %s', async invitationExpiresAt => {
    mock.action.mockResolvedValue({ ...invitation('created'), canCopyInvitation: true, shareLink: link, invitationExpiresAt });
    view(); await screen.findByText('Ready to send');
    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));
    await screen.findByRole('alert');
    expect(mock.write).not.toHaveBeenCalled();
    expect(mock.action).toHaveBeenCalledExactlyOnceWith('fictional-41', 'copy');
  });

  it.each([false, true])('uses actual assessment eligibility %s independently of the pending KBC countersignature', async allowed => {
    mock.fetch.mockResolvedValue({ ...invitation(), lifecycleStatus: 'employer_signed_awaiting_kbc', state: 'awaiting_provider_signature',
      canInvite: false, complete: allowed, assessmentLaunchAllowed: allowed,
      signatureProgress: { employer: 'signed', kbc: 'awaiting' }, employerSignedPdfAvailable: true });
    view(); await screen.findByText('Employer signed');
    expect(stage('Employer signature completed')).toHaveAttribute('data-complete', 'true');
    expect(stage('Initial Assessments available').hasAttribute('data-complete')).toBe(allowed);
    expect(screen.getByText(/KBC countersignature: Pending/)).toBeInTheDocument();
    expect(mock.setSection).toHaveBeenLastCalledWith('contractOfServices', { complete: allowed });
    expect(screen.getByRole('link', { name: 'View employer-signed agreement' })).toHaveAttribute('href', '/enrolment_api/contracts/learner/apprenticeship/fictional-41/pdf/');
  });

  it('shows completed persisted signatures and the immutable fully signed PDF', async () => {
    mock.fetch.mockResolvedValue({ ...invitation(), state: 'completed', lifecycleStatus: 'fully_signed', canInvite: false,
      complete: true, assessmentLaunchAllowed: true, assessmentStatus: 'completed', completedPdfAvailable: true,
      signatureProgress: { employer: 'signed', kbc: 'signed' } });
    view(); await screen.findByText('Agreement complete');
    expect(screen.getByRole('link', { name: 'View fully signed agreement' })).toHaveAttribute('target', '_blank');
    expect(screen.getByText(/KBC countersignature: Completed/)).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Agreement progress' }).querySelectorAll('li[data-complete]')).toHaveLength(4);
    expect(mock.action).not.toHaveBeenCalled();
  });

  it('copies the existing invitation independently after a known email failure', async () => {
    const failed = { ...invitation('retry_available'), canCopyInvitation: true };
    mock.action.mockResolvedValueOnce(failed).mockResolvedValueOnce({ ...failed, shareLink: link });
    view(); await screen.findByText('Ready to send');
    fireEvent.click(screen.getByRole('button', { name: 'Send to employer' }));
    await screen.findByText(/The invitation could not be sent/);
    expect(screen.getByRole('button', { name: 'Copy link' })).toBeEnabled();
    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));
    await screen.findByRole('button', { name: 'Link copied' });
    expect(mock.action.mock.calls).toEqual([['fictional-41', 'send'], ['fictional-41', 'copy']]);
    expect(mock.write).toHaveBeenCalledExactlyOnceWith(link);
    expect(stage('Invitation sent to employer')).not.toHaveAttribute('data-complete');
  });

  it('retrieves a link after reload when a failed invitation already exists', async () => {
    const failed = { ...invitation('retry_available'), canCopyInvitation: true };
    mock.fetch.mockResolvedValue(failed); mock.action.mockResolvedValue({ ...failed, shareLink: link });
    view(); await screen.findByText('Not sent');
    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));
    await screen.findByRole('button', { name: 'Link copied' });
    expect(mock.action).toHaveBeenCalledExactlyOnceWith('fictional-41', 'copy');
    expect(mock.write).toHaveBeenCalledExactlyOnceWith(link);
  });

  it('keeps secure Copy available after a send request error and verifies its fresh API result', async () => {
    mock.action.mockRejectedValueOnce(new Error('Send request interrupted'))
      .mockResolvedValueOnce({ ...invitation('created'), canCopyInvitation: true, shareLink: link });
    view(); await screen.findByText('Ready to send');
    fireEvent.click(screen.getByRole('button', { name: 'Send to employer' }));
    await screen.findByText(/The invitation could not be confirmed/);
    expect(screen.getByRole('button', { name: 'Copy link' })).toBeEnabled();
    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));
    await screen.findByRole('button', { name: 'Link copied' });
    expect(mock.write).toHaveBeenCalledExactlyOnceWith(link);
    expect(mock.action).toHaveBeenCalledTimes(2);
  });

  it('does not retry an unconfirmed delivery and still permits secure sharing', async () => {
    mock.fetch.mockResolvedValue({ ...invitation('unconfirmed'), canCopyInvitation: true });
    view(); await screen.findByText('Delivery not confirmed');
    expect(screen.getByRole('button', { name: 'Send to employer' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Copy link' })).toBeEnabled();
    expect(screen.getByRole('alert').textContent).toContain('before sending again');
    expect(stage('Invitation sent to employer')).not.toHaveAttribute('data-complete');
    expect(mock.action).not.toHaveBeenCalled();
  });
});
