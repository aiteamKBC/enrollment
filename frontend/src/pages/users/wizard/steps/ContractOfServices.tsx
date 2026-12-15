import { useCallback, useContext, useEffect, useRef, useState } from 'react';
import { CircleAlert, Copy, FileText, RefreshCw, Send } from 'lucide-react';
import { PanelSkeleton } from '@/components/feature/Skeletons';
import { AuthContext } from '@/hooks/useAuth.helpers';
import { useWizard } from '../WizardContext.helpers';
import { StepHeading } from './fields';
import { btnPrimary, btnSecondary } from '../../components/ui';
import { completedContractUrl, contractInvitationAction, fetchContractOnboarding, peekContractOnboarding,
  type ContractOnboardingStatus } from '@/api/contractOnboarding';

type Lifecycle = NonNullable<ContractOnboardingStatus['lifecycleStatus']>;
type ReadinessItem = NonNullable<ContractOnboardingStatus['readiness']>[number];

const lifecycleLabels: Record<Lifecycle, string> = {
  not_required: 'Not Required', setup_incomplete: 'Setup Incomplete',
  awaiting_legal_approval: 'Awaiting Legal Approval', ready_to_send: 'Ready to Send',
  awaiting_employer: 'Awaiting Employer', employer_completing: 'Employer Completing',
  correction_requested: 'Correction Requested',
  awaiting_employer_signature: 'Awaiting Employer Signature',
  employer_signed_awaiting_kbc: 'Employer Signed',
  fully_signed: 'Fully Signed', expired: 'Expired', cancelled: 'Cancelled',
};
const explanations: Record<Lifecycle, string> = {
  not_required: 'A Contract of Services is not required for this learner.',
  setup_incomplete: 'Some details need to be completed before the agreement can be sent.',
  awaiting_legal_approval: 'Kent Business College is approving the contract terms.',
  ready_to_send: 'The agreement is ready for the Employer Representative.',
  awaiting_employer: 'The invitation has been created. The Employer Representative has not started the agreement.',
  employer_completing: 'The Employer Representative is completing the agreement.',
  correction_requested: 'The enrolment team is reviewing a requested correction.',
  awaiting_employer_signature: 'The agreement is ready for the Employer Representative to sign.',
  employer_signed_awaiting_kbc: 'The employer has signed. Kent Business College has not yet countersigned.',
  fully_signed: 'Both signing steps are complete.',
  expired: 'The invitation has expired.',
  cancelled: 'This contract has been cancelled.',
};
const nextSteps: Record<Lifecycle, string> = {
  not_required: 'You can continue with your enrolment.',
  setup_incomplete: 'The enrolment team will help complete the outstanding details.',
  awaiting_legal_approval: 'The enrolment team can send an invitation after the terms are approved.',
  ready_to_send: 'The enrolment team can send the secure invitation.',
  awaiting_employer: 'The Employer Representative can open the secure invitation.',
  employer_completing: 'The Employer Representative will finish the agreement and sign it.',
  correction_requested: 'The enrolment team will address the correction before signing continues.',
  awaiting_employer_signature: 'The Employer Representative can sign the agreement.',
  employer_signed_awaiting_kbc: 'Kent Business College will complete its signature.',
  fully_signed: 'The signed agreement is available below.',
  expired: 'The enrolment team can issue a new invitation.',
  cancelled: 'Contact the enrolment team if a new agreement is needed.',
};
const invitationLabels: Record<string, string> = {
  not_issued: 'Not issued', created: 'Created', queued: 'Queued', sent: 'Sent',
  failed: 'Failed', retry_available: 'Retry available', opened: 'Opened',
  verified: 'Verified', expired: 'Expired', revoked: 'Revoked',
};
const readinessLabels: Record<string, string> = {
  organisation: 'Organisation details', representative: 'Employer Representative',
  learner: 'Learner information', programme: 'Programme information',
  legal: 'Approved Contract Terms', corrections: 'Outstanding corrections',
  declarations: 'Required declarations',
};
const actionLabels: Record<string, string> = {
  '/users': 'Open Learner Profile', '/users/organisations': 'Open Organisations',
  '/users/programme-structure': 'Open Programme Structure', '/users/contracts': 'Open Contracts',
};
const displayDate = (value: string) => new Date(value).toLocaleString('en-GB', {
  day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit',
});

function applicableMissing(status: ContractOnboardingStatus): ReadinessItem[] {
  if (!status.required) return [];
  const employerCompleting = ['awaiting_employer', 'employer_completing',
    'correction_requested', 'awaiting_employer_signature'].includes(status.lifecycleStatus ?? '') &&
    !['not_issued', 'expired', 'revoked'].includes(status.invitationDelivery?.invitation ?? 'not_issued');
  return (status.readiness ?? []).filter(item => !item.complete &&
    (item.key !== 'declarations' || employerCompleting));
}

export default function ContractOfServices() {
  const { userId, isCommercial, setSection } = useWizard();
  const auth = useContext(AuthContext);
  const isStaff = ['admin', 'staff'].includes(auth?.auth.account?.role ?? '');
  const setSectionRef = useRef(setSection);
  useEffect(() => { setSectionRef.current = setSection; }, [setSection]);
  const [status, setStatus] = useState<ContractOnboardingStatus | null>(() => peekContractOnboarding(userId) ?? null);
  const [loading, setLoading] = useState(true);
  const requestNumber = useRef(0);
  const [link, setLink] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const refresh = useCallback(async () => {
    if (isCommercial) return;
    const request = ++requestNumber.current;
    setLoading(true);
    setError('');
    try {
      const next = await fetchContractOnboarding(userId);
      if (request !== requestNumber.current) return;
      setStatus(next);
      setSectionRef.current('contractOfServices', { complete: !next.required || next.complete });
    } catch {
      if (request !== requestNumber.current) return;
      setSectionRef.current('contractOfServices', { complete: false,
        error: 'Contract details could not be refreshed.' });
      setError('Contract details could not be refreshed. Please try again.');
    } finally {
      if (request === requestNumber.current) setLoading(false);
    }
  }, [isCommercial, userId]);
  useEffect(() => { void refresh(); }, [refresh]);
  const act = async (action: 'send' | 'resend' | 'copy') => {
    setBusy(true);
    setError('');
    try {
      const next = await contractInvitationAction(userId, action);
      setStatus(next);
      setSection('contractOfServices', { complete: !next.required || next.complete });
      if (next.shareLink) {
        setLink(next.shareLink);
        if (action === 'copy') await navigator.clipboard.writeText(next.shareLink);
      }
    } catch {
      setError('The invitation could not be updated. Refresh Contract Details and try again.');
    } finally { setBusy(false); }
  };
  const copy = async () => {
    if (!link) return void act('copy');
    try { await navigator.clipboard.writeText(link); setError(''); }
    catch { setError('The browser could not copy the link. Please use Resend Invitation.'); }
  };
  const lifecycle = status?.lifecycleStatus ?? 'setup_incomplete';
  const invitation = status?.invitationDelivery;
  const signature = status?.signatureProgress;
  const missing = status ? applicableMissing(status) : [];
  const employerRequirementsComplete = signature?.employer === 'signed' && status?.complete === true;
  const adminAssessmentException = status?.assessmentLaunchAllowed &&
    (status?.prerequisiteReason === 'admin_assessment_exception' || status?.assessmentStatus === 'available_admin_exception');
  const invitationDisabled = busy || loading || Boolean(error) || !status?.canInvite;

  return <div className="max-w-3xl space-y-5">
    <StepHeading title="Contract of Services" />
    <p className="text-sm text-foreground-600">The Employer Representative reviews and signs this agreement. Follow its progress here.</p>
    {error && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
      {error} <button type="button" className={`${btnSecondary} ml-3`} onClick={() => void refresh()} disabled={loading}>Retry</button>
    </div>}
    {!status && loading ? <PanelSkeleton lines={5} /> : status ? <>
      <section className="rounded-2xl border border-foreground-200 bg-white p-5 shadow-sm" aria-label="Contract status">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div><h3 className="text-base font-semibold text-foreground-900">Contract Status</h3>
            <p className="mt-3 text-lg font-semibold text-foreground-900">{lifecycleLabels[lifecycle]}</p>
            <p className="mt-1 text-sm text-foreground-600">{explanations[lifecycle]}</p></div>
          <button type="button" className={btnSecondary} onClick={() => void refresh()} disabled={loading}>
            <RefreshCw size={16} /> {loading ? 'Refreshing…' : 'Refresh Contract Details'}</button>
        </div>
        {missing.length > 0 ? <div className="mt-5">
          <h4 className="text-sm font-semibold text-foreground-900">Missing Information</h4>
          <ul className="mt-3 space-y-3">{missing.map(item => <li key={item.key} className="flex gap-3 rounded-xl border border-foreground-100 p-3">
            <CircleAlert className="mt-0.5 shrink-0 text-amber-600" size={18} />
            <div className="min-w-0 flex-1"><p className="font-medium text-foreground-900">{readinessLabels[item.key] ?? 'Contract information'}</p>
              <p className="mt-1 text-sm text-foreground-600">{item.detail}</p>
              {!isStaff && ['organisation', 'representative'].includes(item.key) &&
                <p className="mt-1 text-sm text-foreground-600">The enrolment team will help complete this.</p>}
              {isStaff && item.action && actionLabels[item.action] &&
                <a className="mt-2 inline-block text-sm font-medium text-purple-700 underline" href={item.action === '/users' ? `/users/${userId}` : item.action}>{actionLabels[item.action]}</a>}
            </div>
          </li>)}</ul>
        </div> : <p className="mt-5 text-sm font-medium text-green-700">All required information is ready.</p>}
        <p className="mt-4 text-sm text-foreground-600"><span className="font-medium">Next:</span> {nextSteps[lifecycle]}</p>
        {employerRequirementsComplete &&
          <p className="mt-3 text-sm font-medium text-green-700">Employer requirements are complete. Initial Assessment is available.</p>}
        {adminAssessmentException && <p className="mt-3 text-sm text-foreground-600">{isStaff
          ? 'An individual Admin Assessment Override allows Initial Assessment while the contract remains outstanding.'
          : 'Initial Assessment is available for you.'}</p>}
        {status.assessmentAccess && !status.assessmentLaunchAllowed &&
          <p className="mt-3 text-sm text-foreground-600">Existing assessment work can be reviewed. New assessment work will be available when the remaining requirements are met.</p>}
      </section>
      <section className="rounded-2xl border border-foreground-200 bg-white p-5 shadow-sm" aria-label="Signatures progress">
        <h3 className="text-base font-semibold text-foreground-900">Signatures Progress</h3>
        <dl className="mt-3 grid gap-3 text-sm sm:grid-cols-2">
          <div><dt className="text-foreground-500">Employer Representative</dt><dd className="font-medium">{signature?.employer === 'signed' ? 'Signed' : signature?.employer === 'awaiting' ? 'Awaiting signature' : 'Not started'}</dd></div>
          <div><dt className="text-foreground-500">Kent Business College</dt><dd className="font-medium">{signature?.kbc === 'signed' ? 'Signed' : signature?.kbc === 'not_required' ? 'Not required' : signature?.kbc === 'awaiting' ? 'Awaiting KBC countersignature' : 'Not started'}</dd></div>
        </dl>
        {(status.employerSignedPdfAvailable || status.completedPdfAvailable) &&
          <a className={`${btnSecondary} mt-4`} href={completedContractUrl(userId)} target="_blank" rel="noreferrer"><FileText size={16} /> {status.completedPdfAvailable ? 'View fully signed contract PDF' : 'View employer-signed contract PDF'}</a>}
      </section>
      <section className="rounded-2xl border border-foreground-200 bg-white p-5 shadow-sm" aria-label="Invitation and delivery">
        <h3 className="text-base font-semibold text-foreground-900">Invitation &amp; Delivery</h3>
        <dl className="mt-3 grid gap-3 text-sm sm:grid-cols-2">
          <div><dt className="text-foreground-500">Invitation</dt><dd className="font-medium">{invitationLabels[invitation?.invitation ?? 'not_issued'] ?? 'Not issued'}</dd></div>
          <div><dt className="text-foreground-500">Delivery</dt><dd className="font-medium">{invitationLabels[invitation?.delivery ?? 'not_issued'] ?? 'Not issued'}</dd></div>
          {invitation?.invitation !== 'not_issued' && invitation?.expiresAt &&
            <div><dt className="text-foreground-500">Invitation expires</dt><dd>{displayDate(invitation.expiresAt)}</dd></div>}
        </dl>
        {isStaff && status.required && !status.complete && status.contractId && <div className="mt-4 flex flex-wrap gap-2">
          <button type="button" className={btnPrimary} disabled={invitationDisabled} onClick={() => void act('send')}><Send size={16} /> Send to Employer</button>
          <button type="button" className={btnSecondary} disabled={invitationDisabled} onClick={() => void copy()}><Copy size={16} /> Copy Secure Link</button>
          <button type="button" className={btnSecondary} disabled={invitationDisabled} onClick={() => void act('resend')}><RefreshCw size={16} /> Resend Invitation</button>
        </div>}
      </section>
    </> : null}
  </div>;
}
