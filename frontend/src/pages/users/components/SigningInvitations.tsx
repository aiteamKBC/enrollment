import { useCallback, useEffect, useRef, useState } from 'react';
import { request } from '@/features/compliance-documents/api';
import { PENDING_SIGNATURES_CHANGED } from '@/features/pending-signatures/events';

type Channel = { ready: boolean; reason: string; status: 'ready' | 'sending' | 'sent' | 'failed' | 'unknown'; sentAt: string | null; attempts: number; recipientEmail: string | null };
type State = { reportReady: boolean; documentsIssued: number; reviewsIssued: number; missing: string[]; packageFingerprint: string | null; previousPackageSentAt: string | null; learner: Channel; manager: Channel };
type Role = 'learner' | 'manager';

const root = (learnerId: string) => `/enrolment_api/document-templates/learners/${encodeURIComponent(learnerId)}/signing-invitations/`;
const when = (value: string) => new Date(value).toLocaleString();

export function SigningInvitations({ learnerId }: { learnerId: string }) {
  const [state, setState] = useState<State | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<Role | null>(null);
  const [error, setError] = useState('');
  const inFlight = useRef(false);
  const load = useCallback(async () => {
    try {
      const next = await request<State>(root(learnerId));
      setState(next); setError('');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not check signing invitation readiness.');
    } finally { setLoading(false); }
  }, [learnerId]);
  useEffect(() => {
    setState(null); setLoading(true); void load();
    const refresh = () => { void load(); };
    window.addEventListener(PENDING_SIGNATURES_CHANGED, refresh);
    window.addEventListener('focus', refresh);
    return () => { window.removeEventListener(PENDING_SIGNATURES_CHANGED, refresh); window.removeEventListener('focus', refresh); };
  }, [load]);
  const send = async (role: Role) => {
    const channel = state?.[role];
    if (inFlight.current || !channel?.ready || channel.status === 'sending') return;
    inFlight.current = true; setBusy(role); setError('');
    try {
      const result = await request<{ state: State }>(`${root(learnerId)}${role}/send/`, 'POST', {
        requestKey: crypto.randomUUID(), resend: ['sent', 'failed', 'unknown'].includes(channel.status),
      });
      setState(result.state);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The invitation could not be sent.');
      await load();
    } finally { setBusy(null); inFlight.current = false; }
  };
  const button = (role: Role, label: string) => {
    const channel = state?.[role];
    const action = channel?.status === 'sent' || channel?.status === 'unknown' ? `Resend to ${label}` : channel?.status === 'failed' ? `Retry ${label}` : `Send to ${label}`;
    return <div className="min-w-0 flex-1 rounded-lg border border-primary-100 bg-white p-3">
      <p className="text-xs font-semibold text-foreground-800">{label} invitation</p>
      <p className="mt-1 text-xs text-foreground-600" role="status">
        {busy === role || channel?.status === 'sending' ? 'Sending…' : channel?.status === 'sent' && channel.sentAt ? `Sent — ${when(channel.sentAt)}` : channel?.status === 'failed' ? 'Failed — retry available' : channel?.status === 'unknown' ? 'Delivery status unknown. Check the sender’s Sent Items before resending.' : channel?.ready ? 'Ready to send' : 'Pending issuance'}
      </p>
      {channel?.reason && <p className="mt-1 text-xs text-foreground-500">{channel.reason}</p>}
      <button type="button" onClick={() => { void send(role); }} disabled={!channel?.ready || !!busy || channel.status === 'sending'}
        className="mt-3 rounded-lg bg-primary-700 px-3 py-2 text-xs font-semibold text-white hover:bg-primary-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-700 disabled:cursor-not-allowed disabled:opacity-45">
        {busy === role ? 'Sending…' : action}
      </button>
    </div>;
  };
  return <section aria-label="Signing Invitations" className="rounded-xl border border-primary-200 bg-primary-50/60 p-4">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div><h3 className="text-sm font-heading font-semibold text-primary-900">Signing Invitations</h3>
        <p className="mt-1 text-xs text-foreground-600">Send each invitation after the current documents and reviews are issued.</p></div>
      <button type="button" className="text-xs font-semibold text-primary-700 underline underline-offset-2" onClick={() => { void load(); }}>Refresh readiness</button>
    </div>
    {loading && <p className="mt-3 text-xs text-foreground-500">Checking readiness…</p>}
    {error && <p role="alert" className="mt-3 text-xs text-red-700">{error}</p>}
    {state && <>
      <div className="mt-3 flex flex-wrap gap-2 text-xs font-semibold text-primary-800">
        <span className="rounded-full bg-white px-2.5 py-1">Documents: {state.documentsIssued}/4 issued</span>
        <span className="rounded-full bg-white px-2.5 py-1">Reviews: {state.reviewsIssued}/4 issued</span>
      </div>
      {state.missing.length > 0 && <p className="mt-2 text-xs text-foreground-600">{state.documentsIssued + state.reviewsIssued} of 8 required items issued — {state.missing.length} remaining: {state.missing.join(', ')}.</p>}
      {!state.reportReady && <p className="mt-2 text-xs text-foreground-600">Finalise a suitable Suitability &amp; RPL Report first.</p>}
      {state.previousPackageSentAt && <p className="mt-2 text-xs text-foreground-600">An earlier issued package was invited on {when(state.previousPackageSentAt)}. Check this package before sending again.</p>}
      <div className="mt-3 flex flex-col gap-3 sm:flex-row">{button('learner', 'Learner')}{button('manager', 'Manager')}</div>
    </>}
  </section>;
}
