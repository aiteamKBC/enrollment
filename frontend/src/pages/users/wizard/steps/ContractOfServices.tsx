import { useCallback, useEffect, useRef, useState } from 'react';
import { CheckCircle2, Copy, FileText, RefreshCw, Send } from 'lucide-react';
import { useWizard } from '../WizardContext.helpers';
import { StepHeading } from './fields';
import { btnPrimary, btnSecondary } from '../../components/ui';
import { completedContractUrl, contractInvitationAction, fetchContractOnboarding,
  type ContractOnboardingState, type ContractOnboardingStatus } from '@/api/contractOnboarding';

const LABELS: Record<ContractOnboardingState, string> = {
  not_required: 'Not required',
  legal_unavailable: 'Contract temporarily unavailable',
  not_sent: 'Not sent',
  awaiting_employer: 'Awaiting Employer',
  employer_completing: 'Employer completing the agreement',
  correction_pending: 'Correction Pending',
  awaiting_employer_signature: 'Awaiting Employer Signature',
  awaiting_provider_signature: 'Awaiting Provider Signature',
  completed: 'Completed',
  invitation_expired: 'Invitation expired or cancelled',
};

export default function ContractOfServices() {
  const { userId, isCommercial, setSection } = useWizard();
  const setSectionRef = useRef(setSection);
  useEffect(() => { setSectionRef.current = setSection; }, [setSection]);
  const [status, setStatus] = useState<ContractOnboardingStatus | null>(null);
  const [link, setLink] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const refresh = useCallback(async () => {
    if (isCommercial) return;
    try {
      const next = await fetchContractOnboarding(userId);
      setStatus(next);
      setSectionRef.current('contractOfServices', { complete: !next.required || next.complete || next.assessmentAccess === true });
      setError('');
    } catch (caught) {
      setSectionRef.current('contractOfServices', { complete: false,
        error: caught instanceof Error ? caught.message : 'Could not load contract status.' });
      setError(caught instanceof Error ? caught.message : 'Could not load contract status.');
    }
  }, [isCommercial, userId]);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    const onReturn = () => { if (document.visibilityState === 'visible') void refresh(); };
    document.addEventListener('visibilitychange', onReturn);
    return () => document.removeEventListener('visibilitychange', onReturn);
  }, [refresh]);

  const act = async (action: 'send' | 'resend' | 'copy') => {
    setBusy(true);
    setError('');
    try {
      const next = await contractInvitationAction(userId, action);
      setStatus(next);
      setSection('contractOfServices', { complete: !next.required || next.complete || next.assessmentAccess === true });
      if (next.shareLink) {
        setLink(next.shareLink);
        if (action === 'copy') await navigator.clipboard.writeText(next.shareLink);
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The invitation could not be updated.');
    } finally {
      setBusy(false);
    }
  };

  const copy = async () => {
    if (!link) return void act('copy');
    try { await navigator.clipboard.writeText(link); setError(''); }
    catch { setError('The browser could not copy the link. Please use Resend Invitation.'); }
  };
  const date = (value?: string | null) => value ? new Date(value).toLocaleString('en-GB', {
    day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit',
  }) : 'Not issued';

  return <div className="max-w-3xl space-y-5">
    <StepHeading title="Contract of Services" />
    <p className="text-sm text-foreground-600">{status?.state === 'legal_unavailable'
      ? 'The agreement cannot be sent until Kent Business College approves the complete contractual terms.'
      : 'Your employer representative reviews and signs this agreement. You can send the secure invitation and follow its progress here.'}</p>
    {error && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">{error}</div>}
    {!status ? <p className="text-sm text-foreground-500">Loading contract status…</p> : <>
      <section className="rounded-2xl border border-foreground-200 bg-white p-5 shadow-sm" aria-label="Employer contract status">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-purple-700">Contract status</p>
            <h3 className="mt-1 text-lg font-semibold text-foreground-900">{LABELS[status.state]}</h3>
          </div>
          <button type="button" className={btnSecondary} onClick={() => void refresh()}><RefreshCw size={16} /> Refresh status</button>
        </div>
        <dl className="mt-5 grid gap-4 text-sm sm:grid-cols-2">
          <div><dt className="font-medium text-foreground-500">Organisation</dt><dd>{status.organisationName || 'Awaiting verified organisation'}</dd></div>
          <div><dt className="font-medium text-foreground-500">Apprenticeship programme</dt><dd>{status.programmeName || status.programmeRef || 'Awaiting verified programme'}</dd></div>
          <div><dt className="font-medium text-foreground-500">Employer Representative</dt><dd>{status.representativeName || 'Not yet available'}</dd></div>
          <div><dt className="font-medium text-foreground-500">Designated email</dt><dd>{status.representativeEmail || 'Not yet available'}</dd></div>
          <div><dt className="font-medium text-foreground-500">Invitation expiry</dt><dd>{date(status.invitationExpiresAt)}</dd></div>
          <div><dt className="font-medium text-foreground-500">Delivery</dt><dd>{status.deliveryStatus === 'suppressed_in_isolated_development' ? 'Local review only — no email sent' : status.deliveryStatus || 'Not sent'}</dd></div>
        </dl>
      </section>
      {status.message && <p className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">{status.message}</p>}
      {status.correctionPending && <p className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">A correction or approval is pending with the enrolment team.</p>}
      {status.providerApprovalPending && <p className="rounded-xl border border-purple-200 bg-purple-50 p-4 text-sm text-purple-800">The employer has signed. Kent Business College will countersign later. You can continue to Initial Assessment now.</p>}
      {status.required && !status.complete && status.prerequisiteReason === 'admin_assessment_exception' && <p className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">An administrator has allowed Initial Assessment before contract completion. Your employer contract still needs to be completed and signed.</p>}
      {status.required && !status.complete && status.assessmentAccess && !status.assessmentLaunchAllowed && <p className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">You can review an assessment already in progress or completed. New assessment launches require the employer contract to be completed.</p>}
      {status.complete ? <div className="flex items-center gap-2 rounded-xl border border-green-200 bg-green-50 p-4 text-sm text-green-800"><CheckCircle2 size={18} /> {status.fullyExecuted ? 'Contract fully executed.' : 'Onboarding contract requirement satisfied.'} Initial Assessment is available.</div> : null}
      {status.required && !status.complete && status.contractId ? <div className="flex flex-wrap gap-2">
        <button type="button" className={btnPrimary} disabled={busy} onClick={() => void act('send')}><Send size={16} /> Send to Employer</button>
        <button type="button" className={btnSecondary} disabled={busy} onClick={() => void copy()}><Copy size={16} /> Copy Secure Link</button>
        <button type="button" className={btnSecondary} disabled={busy} onClick={() => void act('resend')}><RefreshCw size={16} /> Resend Invitation</button>
      </div> : null}
      {link && <p className="text-xs text-foreground-500">The secure link is shown only when issued. Keep it private and share it with the designated representative.</p>}
      {(status.employerSignedPdfAvailable || status.completedPdfAvailable) && <a className={btnSecondary} href={completedContractUrl(userId)} target="_blank" rel="noreferrer"><FileText size={16} /> {status.completedPdfAvailable ? 'View fully signed contract PDF' : 'View employer-signed contract PDF'}</a>}
    </>}
  </div>;
}
