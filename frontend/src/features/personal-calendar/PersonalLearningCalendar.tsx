import { useCallback, useEffect, useRef, useState } from 'react';
import { getCalendar, peekCalendar, reconcileCalendar, savePreferences, syncSessions, acknowledgeCalendarUpdate, previewRecurring, reserveMeetings, MEETING_SCHEDULE_CHANGED,savedMeetingCalendar } from './api';
import { LearningCalendarGrid } from './LearningCalendarGrid';
import { SupportPreferences } from './SupportPreferences';
import { ReservationHoldsStatus } from './ReservationHoldsStatus';
import type { CalendarData } from './types';
import './personalCalendar.css';
import {useMeetingAvailability} from './useMeetingAvailability';
import { CalendarSkeleton } from '@/components/feature/Skeletons';

export function CalendarContent({ data, readOnly = false, busy = false, error = '', onSave, onPreview, onAcknowledge, availability }: {
  data: CalendarData; readOnly?: boolean; busy?: boolean; error?: string;
  onSave: Parameters<typeof SupportPreferences>[0]['onSave'];
  onPreview?: Parameters<typeof SupportPreferences>[0]['onPreview'];
  onAcknowledge?: () => Promise<void>;
  availability?:Parameters<typeof SupportPreferences>[0]['availability'];
}) {
  if (data.status !== 'ready') return <section className="plc-notice" aria-label="Personal Learning Calendar"><h3>Your Personal Learning Calendar</h3>
    <p>{data.message || data.academic?.issues?.[0]?.message || 'Your academic schedule is not available yet.'}</p></section>;
  return <div className="plc-root">
    {data.reservation?.enabled&&<div className="plc-notice" role="status">
      <strong>{data.reservation.status==='confirmed_internally'?'Meeting schedule confirmed internally':data.reservation.rebookingRequired?'Meeting schedule requires rebooking':data.reservation.id?'Meeting schedule temporarily reserved':'Meeting selections remain drafts'}</strong>
      {data.reservation.expiresAt&&data.reservation.status==='temporarily_reserved'&&<p>Reservation expires: {new Intl.DateTimeFormat('en-GB',{dateStyle:'medium',timeStyle:'short',timeZone:'Europe/London'}).format(new Date(data.reservation.expiresAt))} UK. You and your Manager must sign the applicable Training Plan version before this time.</p>}
      <ReservationHoldsStatus reservation={data.reservation}/>
    </div>}
    <div className="plc-status" role="status"><strong>{data.academic.status === 'approved' ? 'Approved learning schedule' : 'Proposed schedule awaiting the academic decision'}</strong>
      {data.academic.pendingReason && <p>{data.academic.pendingReason}</p>}
      {data.academic.pendingReason && <p>RPL reconciliation pending in the existing academic workflow.</p>}
      {data.academic.report && <p>Applied RPL report {data.academic.report.id} · version {data.academic.report.version}. Report signatures and issuance remain in the existing report workflow.</p>}
      <p>{data.preferencesComplete ? 'Appointment preferences completed' : 'Learner scheduling changes required'} · {data.availabilityMode==='on_demand'?'Staff availability checked on demand; meetings are not booked':'Calendar integration not connected'}</p>
    </div>
    {!data.sessionCoverageComplete && <p className="plc-notice" role="status">Teaching schedule incomplete: some dates or start/end times are unavailable. Conflict validation is incomplete. Meeting choices are unverified preferences, not bookings.</p>}
    {data.issues.some(issue => ['proposal_pending', 'proposal_incomplete', 'delivery_changed'].includes(issue.code)) && <p className="plc-notice" role="status">Some module delivery selections still need validation or saving in Your Modules. Their review requirements are pending; the verified fixed and selected deliveries are shown below.</p>}
    {data.issues.length > 0 && <details className="plc-notice"><summary>Schedule information and pending checks ({data.issues.length})</summary>
      <ul>{data.issues.map((issue, i) => <li key={`${issue.code}-${i}`}>{issue.message}</li>)}</ul></details>}
    {data.academic.period && <LearningCalendarGrid events={data.events} period={data.coachingPeriod ?? data.academic.period} />}
    <SupportPreferences data={data} readOnly={readOnly} busy={busy} onSave={onSave} onPreview={onPreview} onAcknowledge={onAcknowledge} error={error} availability={availability} />
  </div>;
}

/** Calendar-only requests; never writes wizard evidence, assignments or reports. */
export function PersonalLearningCalendar({ kind, learnerId, refreshKey = '', paused = false, readOnly = false, staff = false }: {
  kind: string; learnerId: string; refreshKey?: string; paused?: boolean; readOnly?: boolean; staff?: boolean;
}) {
  const key = `${kind}:${learnerId}`;
  const [loaded, setLoaded] = useState<{ key: string; data: CalendarData } | undefined>(() => {
    const snapshot = peekCalendar(kind, learnerId);
    return snapshot ? { key, data: snapshot } : undefined;
  });
  const data = loaded?.key === key ? loaded.data : undefined;
  const [verifiedKey, setVerifiedKey] = useState('');
  const [error, setError] = useState('');
  const [errorIdentity, setErrorIdentity] = useState('');
  const [busy, setBusy] = useState(false);
  const sequence = useRef(0);
  const reservationRequest = useRef(crypto.randomUUID());
  const availability=useMeetingAvailability(kind,learnerId,data,readOnly||paused||verifiedKey!==key);
  const refresh = useCallback(async (signal?: AbortSignal, revalidate = false) => {
    const current = ++sequence.current;
    try {
      const result = await getCalendar(kind, learnerId, signal, revalidate);
      if (current === sequence.current) { setLoaded({ key, data: result }); setVerifiedKey(key); setError(''); setErrorIdentity(''); }
    } catch (reason) {
      if (current === sequence.current && !signal?.aborted) { setError(reason instanceof Error ? reason.message : 'Could not load the learning calendar.'); setErrorIdentity(key); }
    }
  }, [kind, learnerId, key]);
  useEffect(() => {
    if (paused) return;
    const controller = new AbortController();
    const sequenceRef = sequence;
    setVerifiedKey('');
    void refresh(controller.signal);
    const focus = (event:Event) => {
      const saved=savedMeetingCalendar(event,kind,learnerId);
      if(saved){++sequence.current;setLoaded({key,data:saved});setVerifiedKey(key);setError('');setErrorIdentity('');}
      else if(event.type===MEETING_SCHEDULE_CHANGED&&(event as CustomEvent).detail)return;
      else if (document.visibilityState === 'visible') void refresh(controller.signal, true);
    };
    window.addEventListener('focus', focus);
    window.addEventListener(MEETING_SCHEDULE_CHANGED,focus);
    return () => { controller.abort(); ++sequenceRef.current; window.removeEventListener('focus', focus); window.removeEventListener(MEETING_SCHEDULE_CHANGED,focus); };
  }, [refresh, refreshKey, paused, key, kind, learnerId]);
  // Applying the academic decision belongs entirely to the existing workflow.
  // This idempotent request persists changes to our support preferences only.
  useEffect(() => {
    if (!data?.reconciliationRequired || data.reservation?.id || readOnly || paused || verifiedKey !== key) return;
    let active = true;
    void reconcileCalendar(kind, learnerId, data).then(result => { if (active) setLoaded({ key, data: result }); }).catch(reason => {
      if (active) setError(reason instanceof Error ? reason.message : 'Reload to review the updated schedule.');
    });
    return () => { active = false; };
  // Reconcile once per server revision/context; a same-revision object refresh must not repeat the write.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, learnerId, data?.revision, data?.contextKey, data?.reconciliationRequired, readOnly, paused, key, verifiedKey]);
  if (!data) return error && errorIdentity === key ? <div className="plc-notice" role="status">{error}
    <button type="button" onClick={() => void refresh()}>Retry calendar</button></div> : <CalendarSkeleton />;
  return <>
    {staff && data.status === 'ready' && data.academic.programmeId && <div className="plc-staff-actions">
      <button type="button" disabled={busy} onClick={async () => {
        setBusy(true); setError('');
        try { await syncSessions(data.academic.programmeId!); await refresh(); }
        catch (reason) { setError(reason instanceof Error ? reason.message : 'Actual sessions are unavailable.'); }
        finally { setBusy(false); }
      }}>Refresh actual teaching sessions</button>
    </div>}
    <CalendarContent data={availability.data??data} availability={availability.controls} readOnly={readOnly || paused || verifiedKey !== key} busy={busy} error={error}
      onPreview={async(recurring, revision, contextKey) => {
        const fresh=await availability.refresh();
        return previewRecurring(kind, learnerId, recurring, revision, contextKey,fresh?.token);
      }} onAcknowledge={async () => {
      ++sequence.current; setBusy(true); setError('');
      try { setLoaded({ key, data: await acknowledgeCalendarUpdate(kind, learnerId, data) }); }
      catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not mark the update as reviewed.'); }
      finally { setBusy(false); }
    }} onSave={async (draft, revision, contextKey) => {
      ++sequence.current; setBusy(true); setError('');
      try {
        if(data.reservation?.enabled&&draft.recurring?.coaching&&draft.recurring.progress){
          setLoaded({ key, data: (await reserveMeetings(kind,learnerId,draft.recurring,data,reservationRequest.current)).calendar });
          reservationRequest.current=crypto.randomUUID();
        }else {const fresh=await availability.refresh();setLoaded({ key, data: await savePreferences(kind, learnerId, draft, revision, contextKey,fresh?.token) });}
      }
      catch (reason) {
        await refresh();
        setError(reason instanceof Error ? reason.message : 'Could not save preferences.');
        throw reason;
      } finally { setBusy(false); }
    }} />
    {readOnly && error && <p role="alert" className="plc-error">{error}</p>}
  </>;
}
