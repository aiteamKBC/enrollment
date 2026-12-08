import { useCallback, useEffect, useRef, useState } from 'react';
import { getCalendar, reconcileCalendar, savePreferences, syncSessions, acknowledgeCalendarUpdate, previewRecurring } from './api';
import { LearningCalendarGrid } from './LearningCalendarGrid';
import { SupportPreferences } from './SupportPreferences';
import type { CalendarData } from './types';
import './personalCalendar.css';

export function CalendarContent({ data, readOnly = false, busy = false, error = '', onSave, onPreview, onAcknowledge }: {
  data: CalendarData; readOnly?: boolean; busy?: boolean; error?: string;
  onSave: Parameters<typeof SupportPreferences>[0]['onSave'];
  onPreview?: Parameters<typeof SupportPreferences>[0]['onPreview'];
  onAcknowledge?: () => Promise<void>;
}) {
  if (data.status !== 'ready') return <section className="plc-notice" aria-label="Personal Learning Calendar"><h3>Your Personal Learning Calendar</h3>
    <p>{data.message || data.academic?.issues?.[0]?.message || 'Your academic schedule is not available yet.'}</p></section>;
  return <div className="plc-root">
    <div className="plc-status" role="status"><strong>{data.academic.status === 'approved' ? 'Approved learning schedule' : 'Proposed schedule awaiting the academic decision'}</strong>
      {data.academic.pendingReason && <p>{data.academic.pendingReason}</p>}
      {data.academic.pendingReason && <p>RPL reconciliation pending in the existing academic workflow.</p>}
      {data.academic.report && <p>Applied RPL report {data.academic.report.id} · version {data.academic.report.version}. Report signatures and issuance remain in the existing report workflow.</p>}
      <p>{data.preferencesComplete ? 'Appointment preferences completed' : 'Learner scheduling changes required'} · Calendar integration not connected</p>
    </div>
    {!data.sessionCoverageComplete && <p className="plc-notice" role="status">Teaching schedule incomplete: some dates or start/end times are unavailable. Conflict validation is incomplete. Meeting choices are unverified preferences, not bookings.</p>}
    {data.issues.some(issue => ['proposal_pending', 'proposal_incomplete', 'delivery_changed'].includes(issue.code)) && <p className="plc-notice" role="status">Some module delivery selections still need validation or saving in Your Modules. Their review requirements are pending; the verified fixed and selected deliveries are shown below.</p>}
    {data.issues.length > 0 && <details className="plc-notice"><summary>Schedule information and pending checks ({data.issues.length})</summary>
      <ul>{data.issues.map((issue, i) => <li key={`${issue.code}-${i}`}>{issue.message}</li>)}</ul></details>}
    {data.academic.period && <LearningCalendarGrid events={data.events} period={data.coachingPeriod ?? data.academic.period} />}
    <SupportPreferences data={data} readOnly={readOnly} busy={busy} onSave={onSave} onPreview={onPreview} onAcknowledge={onAcknowledge} error={error} />
  </div>;
}

/** Calendar-only requests; never writes wizard evidence, assignments or reports. */
export function PersonalLearningCalendar({ kind, learnerId, refreshKey = '', paused = false, readOnly = false, staff = false }: {
  kind: string; learnerId: string; refreshKey?: string; paused?: boolean; readOnly?: boolean; staff?: boolean;
}) {
  const [data, setData] = useState<CalendarData>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const sequence = useRef(0);
  const refresh = useCallback(async (signal?: AbortSignal) => {
    const current = ++sequence.current;
    try {
      const result = await getCalendar(kind, learnerId, signal);
      if (current === sequence.current) { setData(result); setError(''); }
    } catch (reason) {
      if (current === sequence.current && !signal?.aborted) setError(reason instanceof Error ? reason.message : 'Could not load the learning calendar.');
    }
  }, [kind, learnerId]);
  useEffect(() => {
    if (paused) return;
    const controller = new AbortController();
    void refresh(controller.signal);
    const focus = () => { if (document.visibilityState === 'visible') void refresh(controller.signal); };
    window.addEventListener('focus', focus);
    return () => { controller.abort(); ++sequence.current; window.removeEventListener('focus', focus); };
  }, [refresh, refreshKey, paused]);
  // Applying the academic decision belongs entirely to the existing workflow.
  // This idempotent request persists changes to our support preferences only.
  useEffect(() => {
    if (!data?.reconciliationRequired || readOnly || paused) return;
    let active = true;
    void reconcileCalendar(kind, learnerId, data).then(result => { if (active) setData(result); }).catch(reason => {
      if (active) setError(reason instanceof Error ? reason.message : 'Reload to review the updated schedule.');
    });
    return () => { active = false; };
  }, [kind, learnerId, data?.revision, data?.contextKey, data?.reconciliationRequired, readOnly, paused]);
  if (!data) return <div className="plc-notice" role="status">{error || 'Loading your Personal Learning Calendar…'}
    {error && <button type="button" onClick={() => void refresh()}>Retry calendar</button>}</div>;
  return <>
    {staff && data.status === 'ready' && data.academic.programmeId && <div className="plc-staff-actions">
      <button type="button" disabled={busy} onClick={async () => {
        setBusy(true); setError('');
        try { await syncSessions(data.academic.programmeId!); await refresh(); }
        catch (reason) { setError(reason instanceof Error ? reason.message : 'Actual sessions are unavailable.'); }
        finally { setBusy(false); }
      }}>Refresh actual teaching sessions</button>
    </div>}
    <CalendarContent data={data} readOnly={readOnly || paused} busy={busy} error={error}
      onPreview={(recurring, revision, contextKey) => previewRecurring(kind, learnerId, recurring, revision, contextKey)} onAcknowledge={async () => {
      ++sequence.current; setBusy(true); setError('');
      try { setData(await acknowledgeCalendarUpdate(kind, learnerId, data)); }
      catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not mark the update as reviewed.'); }
      finally { setBusy(false); }
    }} onSave={async (draft, revision, contextKey) => {
      ++sequence.current; setBusy(true); setError('');
      try { setData(await savePreferences(kind, learnerId, draft, revision, contextKey)); }
      catch (reason) {
        await refresh();
        setError(reason instanceof Error ? reason.message : 'Could not save preferences.');
        throw reason;
      } finally { setBusy(false); }
    }} />
    {readOnly && error && <p role="alert" className="plc-error">{error}</p>}
  </>;
}
