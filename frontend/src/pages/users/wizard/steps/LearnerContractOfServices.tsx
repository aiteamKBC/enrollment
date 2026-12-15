import { Building2, Check, Copy, FilePenLine, FileText, Info, LoaderCircle, LockKeyhole, Mail, RefreshCw, Send } from 'lucide-react';
import { completedContractUrl, type ContractOnboardingStatus } from '@/api/contractOnboarding';
import { btnPrimary, btnSecondary } from '../../components/ui';
import { StepHeading } from './fields';
import styles from './learnerContract.module.css';

interface Props {
  userId: string;
  status: ContractOnboardingStatus | null;
  loading: boolean;
  busy: boolean;
  sending: boolean;
  error: string;
  copied: boolean;
  canCopy: boolean;
  onSend: () => void;
  onCopy: () => void;
  onRefresh: () => void;
}

export function LearnerContractOfServices({ userId, status, loading, busy, sending, error, copied, canCopy, onSend, onCopy, onRefresh }: Props) {
  const lifecycle = status?.lifecycleStatus;
  const invitation = status?.invitationDelivery;
  const employerSigned = status?.signatureProgress?.employer === 'signed';
  const completed = lifecycle === 'fully_signed';
  const assessmentAvailable = status?.assessmentLaunchAllowed === true || status?.assessmentStatus === 'completed';
  const notRequired = status?.required === false;
  const preparing = !status || ['setup_incomplete', 'awaiting_legal_approval', 'correction_requested', 'cancelled'].includes(lifecycle ?? '') || !status.contractId && !notRequired;
  const sent = invitation?.delivery === 'sent';
  const queued = invitation?.delivery === 'queued';
  const unconfirmed = invitation?.delivery === 'unconfirmed';
  const failed = ['failed', 'retry_available'].includes(invitation?.delivery ?? '');
  const opened = ['opened', 'verified'].includes(invitation?.invitation ?? '');
  const sendDisabled = !status?.canInvite || preparing || loading || busy || !!error || sent || queued || unconfirmed || employerSigned;
  const prepared = !!status?.contractId && !preparing;
  const progress = [
    { label: 'Agreement prepared', done: prepared },
    { label: opened && !sent ? 'Invitation opened by employer' : 'Invitation sent to employer', done: sent || opened },
    { label: 'Employer signature completed', done: employerSigned },
    { label: 'Initial Assessments available', done: assessmentAvailable },
  ];
  const heading = !status ? loading ? 'Loading your agreement' : 'Your agreement is currently unavailable'
    : notRequired ? 'No employer agreement required' : preparing ? 'Your agreement is being prepared'
    : employerSigned ? 'Your employer agreement' : 'Send your employer agreement';
  const badge = completed ? 'Agreement complete' : employerSigned ? 'Employer signed' : failed ? 'Not sent'
    : unconfirmed ? 'Delivery not confirmed' : queued ? 'Sending invitation' : sent ? 'Invitation sent' : opened ? 'Employer reviewing'
    : lifecycle === 'expired' ? 'Invitation expired' : lifecycle === 'ready_to_send' ? 'Ready to send' : 'Awaiting employer';

  return <div className={styles.content} aria-busy={loading || busy}>
    <StepHeading title="Contract of Services" />
    {error && <div role="alert" className={styles.error}>{error}
      <button type="button" className={btnSecondary} onClick={onRefresh} disabled={loading || busy}>Refresh status</button>
    </div>}
    <section className={styles.agreement} aria-label="Employer agreement">
      <div className={styles.heading}>
        <span className={styles.icon} aria-hidden="true">{preparing ? <Info size={22} /> : <FilePenLine size={24} />}</span>
        <div><h3>{heading}</h3>
          {!preparing && !notRequired && <span className={styles.badge} data-tone={failed ? 'warning' : undefined}>{badge}</span>}
        </div>
      </div>
      <p className={styles.description}>{!status ? loading ? 'Loading your agreement…' : 'Please refresh status or contact your enrolment team.' : notRequired
        ? 'You can continue with your enrolment.' : preparing
        ? 'Our enrolment team is preparing your employer agreement. You will be able to send it once it is ready.'
        : employerSigned ? assessmentAvailable ? 'Your employer has signed the agreement. You can continue to your Initial Assessments.'
          : 'Your employer has signed the agreement. Our enrolment team is completing the remaining enrolment checks.'
        : 'Your Employer Representative needs to review and sign the Contract of Services before you can proceed to your Initial Assessments.'}</p>
      {!notRequired && <>
        {!preparing && (status?.representativeName || status?.organisationName || status?.representativeEmail) && <div className={styles.recipient}>
          <p className={styles.label}>Employer Representative</p>
          <p className={styles.name}>{status.representativeName || 'Details will be available when your agreement is ready.'}</p>
          {status.organisationName && <p><Building2 size={15} aria-hidden="true" />{status.organisationName}</p>}
          {status.representativeEmail && <p><Mail size={15} aria-hidden="true" />{status.representativeEmail}</p>}
        </div>}
        <div className={styles.actions}>
          <button type="button" className={btnSecondary} disabled={!canCopy || preparing || loading || busy || employerSigned} onClick={onCopy}><Copy size={16} aria-hidden="true" />{copied ? 'Link copied' : 'Copy link'}</button>
          <button type="button" className={btnPrimary} disabled={sendDisabled} onClick={onSend}>
            {sending ? <LoaderCircle size={16} className={styles.spinner} aria-hidden="true" /> : <Send size={16} aria-hidden="true" />}
            {sending ? 'Sending…' : sent ? 'Sent to employer' : 'Send to employer'}
          </button>
        </div>
        <div className={styles.feedback} aria-live="polite">
          {copied ? <p>Secure link copied. Share it only with your Employer Representative.</p>
            : failed ? <p role="alert">The invitation could not be sent. Try Send to employer again or use Copy link to share it securely.</p>
            : unconfirmed ? <p role="alert">Email delivery could not be confirmed. Use Copy link or contact your enrolment team before sending again.</p>
            : queued ? <p>Your invitation is being sent. Refresh status to check its progress.</p>
            : sent ? <p>The invitation was sent to your Employer Representative’s registered email address.</p>
            : !preparing && !employerSigned ? <p>Your employer will receive a secure link to complete and sign the agreement.</p> : null}
        </div>
      </>}
      {(status?.employerSignedPdfAvailable || status?.completedPdfAvailable) && <a className={`${btnSecondary} ${styles.pdf}`} href={completedContractUrl(userId)} target="_blank" rel="noreferrer"><FileText size={16} aria-hidden="true" />View {status.completedPdfAvailable ? 'fully signed' : 'employer-signed'} agreement</a>}
    </section>
    {status && !notRequired && !preparing && <section className={styles.progress} aria-label="Agreement progress">
      <div className={styles.progressHeading}><h3>Agreement progress</h3>
        <button type="button" className={styles.refresh} onClick={onRefresh} disabled={loading || busy}><RefreshCw size={14} aria-hidden="true" />{loading ? 'Refreshing…' : 'Refresh status'}</button>
      </div>
      <ol>{progress.map((item, index) => <li key={index} data-complete={item.done ? 'true' : undefined}>
        <span className={styles.marker} aria-hidden="true">{item.done ? <Check size={13} /> : index === 3 ? <LockKeyhole size={13} /> : null}</span>
        <span>{item.label}<span className="sr-only"> — {item.done ? 'Complete' : 'Pending'}</span></span>
      </li>)}</ol>
      {employerSigned && status.signatureProgress?.kbc && <p className={styles.countersignature}>KBC countersignature: {status.signatureProgress.kbc === 'signed' ? 'Completed' : status.signatureProgress.kbc === 'not_required' ? 'Not required' : 'Pending'}. No action is needed from you.</p>}
      {status.assessmentAccess && !assessmentAvailable && <p className={styles.countersignature}>You can review existing assessment work. New assessments will be available once the remaining enrolment checks are complete.</p>}
    </section>}
  </div>;
}
