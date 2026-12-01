import { useEffect, useState } from 'react';
import { contractRequest } from '../httpClient';

type Event = { revision: number; previousState: boolean; enabled: boolean;
  reason: string; actorEmail: string; at: string };
type State = { applicable: boolean; enabled: boolean; revision: number;
  grantedBy?: string | null; grantedAt?: string | null; reason?: string | null; history: Event[] };

export function AssessmentOverrideControl({ learnerId, onChange }: {
  learnerId: string | number; onChange?: () => void | Promise<void>;
}) {
  const [state, setState] = useState<State | null>(null);
  const [pending, setPending] = useState<boolean | null>(null);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const url = `/admin/learners/${encodeURIComponent(learnerId)}/assessment-override/`;
  useEffect(() => {
    let active = true;
    setState(null); setError('');
    void contractRequest<State>(url).then(result => { if (active) setState(result); })
      .catch(cause => { if (active) setError(cause instanceof Error ? cause.message : 'Could not load assessment access.'); });
    return () => { active = false; };
  }, [url]);

  const save = async () => {
    if (pending === null || !state || !reason.trim()) return;
    setBusy(true); setError('');
    try {
      const result = await contractRequest<State>(url, { method: 'PUT',
        body: JSON.stringify({ enabled: pending, reason: reason.trim(), expectedRevision: state.revision }) });
      setState(result); setPending(null); setReason(''); await onChange?.();
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Could not save the assessment exception.';
      setError(message);
      // A concurrent admin decision must be shown before the next attempt.
      try { setState(await contractRequest<State>(url)); } catch { /* retain the explicit error */ }
    } finally { setBusy(false); }
  };
  if (!state?.applicable) return error ? <p className="mt-4 text-sm text-red-700" role="alert">{error}</p> : null;
  const date = (value: string) => new Date(value).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' });
  return <section className="mt-2 text-[11px]" aria-label="Assessment access exception">
    <div className="flex flex-wrap items-center gap-2">
      <span className="font-semibold text-foreground-900">Allow early Initial Assessment</span>
      <button type="button" role="switch" aria-label="Allow early Initial Assessment" aria-checked={state.enabled} disabled={busy}
        onClick={() => { setPending(!state.enabled); setReason(''); setError(''); }}
        className={`relative h-5 w-9 rounded-full transition-colors ${state.enabled ? 'bg-primary-700' : 'bg-foreground-300'}`}>
        <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform ${state.enabled ? 'left-[18px]' : 'left-0.5'}`} />
      </button><span className="font-semibold">{state.enabled ? 'ON' : 'OFF'}</span>
      {state.enabled && <span className="text-foreground-500">Granted by {state.grantedBy} on {state.grantedAt ? date(state.grantedAt) : 'unknown date'}</span>}
    </div>
    {state.enabled && <p className="mt-1 text-foreground-600"><strong>Reason:</strong> {state.reason}</p>}
    {error && <p className="mt-2 text-red-700" role="alert">{error}</p>}
    {state.history.length > 0 && <details className="mt-1"><summary className="cursor-pointer font-semibold">Exception audit history ({state.history.length})</summary>
      <ol className="mt-2 space-y-2">{state.history.map(event => <li key={event.revision} className="rounded-lg border border-amber-200 bg-white p-2">
        <strong>{event.enabled ? 'Enabled' : 'Disabled'}</strong> by {event.actorEmail} on {date(event.at)}<br />
        <span>Previous: {event.previousState ? 'On' : 'Off'}; new: {event.enabled ? 'On' : 'Off'}. Reason: {event.reason}</span>
      </li>)}</ol></details>}
    {pending !== null && <div className="fixed inset-0 z-[2100] flex items-center justify-center bg-black/60 p-4" role="dialog" aria-modal="true" aria-label={pending ? 'Confirm assessment access exception' : 'Confirm exception revocation'}>
      <div className="w-full max-w-lg rounded-xl bg-white p-6 shadow-xl">
        <h3 className="text-lg font-semibold">{pending ? 'Allow Initial Assessment early?' : 'Revoke early assessment access?'}</h3>
        <p className="mt-2 text-sm text-foreground-600">{pending
          ? 'The employer contract will remain incomplete. This decision permits Initial Assessment only and does not sign the contract or create a Line Manager account.'
          : 'The normal contract prerequisite will apply to future assessment launches. An attempt already in progress and completed results remain available.'}</p>
        <label className="mt-4 block text-sm font-semibold">Reason for this decision
          <textarea className="mt-2 min-h-24 w-full rounded-lg border border-foreground-300 p-2" value={reason}
            onChange={event => setReason(event.target.value)} maxLength={1000} required /></label>
        {error && <p className="mt-2 text-sm text-red-700" role="alert">{error}</p>}
        <div className="mt-4 flex justify-end gap-2"><button type="button" className="rounded-lg border px-4 py-2" disabled={busy}
          onClick={() => { setPending(null); setReason(''); setError(''); }}>Cancel</button>
          <button type="button" className="rounded-lg bg-primary-700 px-4 py-2 font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50" disabled={busy || !reason.trim()}
            onClick={() => void save()}>{busy ? 'Saving…' : pending ? 'Grant exception' : 'Revoke exception'}</button></div>
      </div>
    </div>}
  </section>;
}
