import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { getCalendar, reconcileCalendar, savePreferences, syncSessions, previewRecurring, reserveMeetings, verifyReservationOutcome, MEETING_SCHEDULE_CHANGED,savedMeetingCalendar } from './api';
import { LearningCalendarGrid } from './LearningCalendarGrid';
import { SupportPreferences } from './SupportPreferences';
import { ReservationSummary } from './ReservationSummary';
import type { CalendarData, MeetingReservation } from './types';
import './personalCalendar.css';
import {useMeetingAvailability} from './useMeetingAvailability';
import {STAFF_ASSIGNMENT_CHANGED, STAFF_DIRECTORY_CHANGED} from '@/api/staffDirectoryEvents';
import { CalendarSkeleton } from '@/components/feature/Skeletons';

const EMPTY_ACTION_STATE = { error: '', busy: false, verifyingOutcome: false, outcomeUnverified: false };

export function CalendarContent({ data, readOnly = false, busy = false, error = '', onSave, onPreview, availability, staff = false,verifyingOutcome=false,outcomeUnverified=false,onVerifyOutcome }: {
  data: CalendarData; readOnly?: boolean; busy?: boolean; error?: string; staff?: boolean;
  onSave: Parameters<typeof SupportPreferences>[0]['onSave'];
  onPreview?: Parameters<typeof SupportPreferences>[0]['onPreview'];
  availability?:Parameters<typeof SupportPreferences>[0]['availability'];
  verifyingOutcome?:boolean;outcomeUnverified?:boolean;onVerifyOutcome?:()=>void;
}) {
  if (data.status !== 'ready') return <section className="plc-notice" aria-label="Personal Learning Calendar"><h3>Your Personal Learning Calendar</h3>
    <p>{data.message || data.academic?.issues?.[0]?.message || 'Your academic schedule is not available yet.'}</p></section>;
  return <div className="plc-root">
    <ReservationSummary data={data}/>
    {staff && <div className="plc-status" role="status"><strong>{data.academic.status === 'approved' ? 'Approved learning schedule' : 'Proposed schedule awaiting the academic decision'}</strong>
      {data.academic.pendingReason && <p>{data.academic.pendingReason}</p>}
      {data.academic.pendingReason && <p>RPL reconciliation pending in the existing academic workflow.</p>}
      {data.academic.report && <p>Applied RPL report {data.academic.report.id} · version {data.academic.report.version}. Report signatures and issuance remain in the existing report workflow.</p>}
      <p>{data.preferencesComplete ? 'Appointment preferences completed' : 'Learner scheduling changes required'} · {data.availabilityMode==='on_demand'?'Staff availability checked on demand; meetings are not booked':'Calendar integration not connected'}</p>
    </div>}
    {staff && !data.sessionCoverageComplete && <p className="plc-notice" role="status">Teaching schedule incomplete: some dates or start/end times are unavailable. Conflict validation is incomplete. Meeting choices are unverified preferences, not bookings.</p>}
    {data.issues.some(issue => ['proposal_pending', 'proposal_incomplete', 'delivery_changed'].includes(issue.code)) && <p className="plc-notice" role="status">Some module delivery selections still need validation or saving in Your Modules. Their review requirements are pending; the verified fixed and selected deliveries are shown below.</p>}
    {staff && data.issues.length > 0 && <details className="plc-notice"><summary>Schedule information and pending checks ({data.issues.length})</summary>
      <ul>{data.issues.map((issue, i) => <li key={`${issue.code}-${i}`}>{issue.message}</li>)}</ul></details>}
    {data.academic.period && <LearningCalendarGrid events={data.events} period={data.coachingPeriod ?? data.academic.period} />}
    <SupportPreferences data={data} readOnly={readOnly} busy={busy} onSave={onSave} onPreview={onPreview} error={error} availability={availability} staff={staff} verifyingOutcome={verifyingOutcome} outcomeUnverified={outcomeUnverified} onVerifyOutcome={onVerifyOutcome}/>
  </div>;
}

/** Calendar-only requests; never writes wizard evidence, assignments or reports. */
export function PersonalLearningCalendar({ kind, learnerId, refreshKey = '', paused = false, readOnly = false, staff = false }: {
  kind: string; learnerId: string; refreshKey?: string; paused?: boolean; readOnly?: boolean; staff?: boolean;
}) {
  const key = `${kind}:${learnerId}`;
  const [loaded, setLoaded] = useState<{ key: string; data: CalendarData }>();
  const data = loaded?.key === key ? loaded.data : undefined;
  // A new context also distinguishes A -> B -> A from an earlier request for A.
  const context = useMemo(() => ({ key, requestId: crypto.randomUUID(), pending: false, uncertain: false }), [key]);
  const currentContext = useRef<typeof context | null>(null);
  useLayoutEffect(() => {
    currentContext.current = context;
    return () => { if (currentContext.current === context) currentContext.current = null; };
  }, [context]);
  const isCurrent = useCallback(() => currentContext.current === context, [context]);
  const [actionState, setActionState] = useState<typeof EMPTY_ACTION_STATE & { context: typeof context }>();
  const { error, busy, verifyingOutcome, outcomeUnverified } = actionState?.context === context ? actionState : EMPTY_ACTION_STATE;
  const updateAction = useCallback((patch: Partial<typeof EMPTY_ACTION_STATE>) => {
    setActionState(previous => isCurrent()
      ? { ...EMPTY_ACTION_STATE, ...(previous?.context === context ? previous : {}), ...patch, context }
      : previous);
  }, [context, isCurrent]);
  const storeCalendar = useCallback((value: CalendarData | ((previous: CalendarData | undefined) => CalendarData | undefined)) => {
    setLoaded(previous => {
      if (!isCurrent()) return previous;
      const next = typeof value === 'function' ? value(previous?.key === key ? previous.data : undefined) : value;
      return next ? { key, data: next } : previous;
    });
  }, [key, isCurrent]);
  const sequence = useRef(0);
  const refresh = useCallback(async (signal?: AbortSignal) => {
    if (!isCurrent()) return;
    const current = ++sequence.current;
    try {
      const result = await getCalendar(kind, learnerId, signal);
      if (current === sequence.current && !signal?.aborted && isCurrent()) { storeCalendar(result); updateAction({ error: '' }); }
    } catch (reason) {
      if (current === sequence.current && !signal?.aborted && isCurrent()) {
        updateAction({ error: reason instanceof Error ? reason.message : 'Could not load the learning calendar.' });
      }
    }
  }, [kind, learnerId, isCurrent, storeCalendar, updateAction]);
  const availability=useMeetingAvailability(kind,learnerId,data,readOnly||paused,refresh);
  useEffect(() => {
    if (paused) return;
    const controller = new AbortController();
    const sequenceRef = sequence;
    void refresh(controller.signal);
    const focus = (event:Event) => {
      if (!isCurrent()) return;
      const saved=savedMeetingCalendar(event,kind,learnerId);
      if(saved){++sequence.current;storeCalendar(saved);updateAction({ error: '' });}
      else if(event.type===MEETING_SCHEDULE_CHANGED&&(event as CustomEvent).detail)return;
      else if (document.visibilityState === 'visible') void refresh(controller.signal);
    };
    window.addEventListener('focus', focus);
    window.addEventListener(MEETING_SCHEDULE_CHANGED,focus);
    window.addEventListener(STAFF_ASSIGNMENT_CHANGED,focus);
    window.addEventListener(STAFF_DIRECTORY_CHANGED,focus);
    return () => { controller.abort(); ++sequenceRef.current; window.removeEventListener('focus', focus); window.removeEventListener(MEETING_SCHEDULE_CHANGED,focus); window.removeEventListener(STAFF_ASSIGNMENT_CHANGED,focus); window.removeEventListener(STAFF_DIRECTORY_CHANGED,focus); };
  }, [refresh, refreshKey, paused, key, kind, learnerId, isCurrent, storeCalendar, updateAction]);
  // Applying the academic decision belongs entirely to the existing workflow.
  // This idempotent request persists changes to our support preferences only.
  useEffect(() => {
    if (!data?.reconciliationRequired || data.reservation?.id || readOnly || paused) return;
    let active = true;
    void reconcileCalendar(kind, learnerId, data).then(result => { if (active && isCurrent()) storeCalendar(result); }).catch(reason => {
      if (active && isCurrent()) updateAction({ error: reason instanceof Error ? reason.message : 'Reload to review the updated schedule.' });
    });
    return () => { active = false; };
  // Reconcile once per server revision/context; a same-revision object refresh must not repeat the write.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, learnerId, data?.revision, data?.contextKey, data?.reconciliationRequired, readOnly, paused, key, isCurrent, storeCalendar, updateAction]);
  if (!data) return error ? <div className="plc-notice" role="status">{error}
    <button type="button" onClick={() => void refresh()}>Retry calendar</button></div> : <CalendarSkeleton />;
  return <>
    {staff && data.status === 'ready' && data.academic.programmeId && <div className="plc-staff-actions">
      <button type="button" disabled={busy} onClick={async () => {
        if (!isCurrent() || context.pending) return;
        context.pending = true; updateAction({ busy: true, error: '' });
        try { await syncSessions(data.academic.programmeId!); if (isCurrent()) await refresh(); }
        catch (reason) { updateAction({ error: reason instanceof Error ? reason.message : 'Actual sessions are unavailable.' }); }
        finally { context.pending = false; updateAction({ busy: false }); }
      }}>Refresh actual teaching sessions</button>
    </div>}
    <CalendarContent key={key} data={availability.data??data} availability={availability.controls} readOnly={readOnly || paused} busy={busy} error={error} staff={staff}
      verifyingOutcome={verifyingOutcome} outcomeUnverified={outcomeUnverified} onVerifyOutcome={()=>{
        if (!isCurrent() || context.pending) return;
        context.pending = true; updateAction({ busy: true, verifyingOutcome: true });
        void verifyReservationOutcome(kind,learnerId,context.requestId).then(result=>{
          if (!isCurrent()) return;
          storeCalendar(result.calendar); context.uncertain = false; context.requestId = crypto.randomUUID();
          updateAction({ error: '', outcomeUnverified: false });
        }).catch(reason=>updateAction({ error: reason.message })).finally(()=>{
          context.pending = false; updateAction({ busy: false, verifyingOutcome: false });
        });
      }}
      onPreview={async(recurring, revision, contextKey, preferences) => {
        const fresh=await availability.refresh();
        if (!isCurrent()) throw new Error('The learner changed. Reload the current schedule.');
        const result = await previewRecurring(kind, learnerId, recurring, revision, contextKey,fresh?.token,...(preferences?[preferences]:[]));
        if (!isCurrent()) throw new Error('The learner changed. Reload the current schedule.');
        return result;
      }} onSave={async (draft, revision, contextKey) => {
      if (!isCurrent() || context.pending || context.uncertain) return;
      ++sequence.current; context.pending = true; updateAction({ busy: true, error: '' });
      try {
        if(data.reservation?.enabled&&draft.recurring?.coaching&&draft.recurring.progress){
          const result = await reserveMeetings(kind,learnerId,draft.recurring,data,context.requestId,
            Object.keys(draft.preferences).length?draft.preferences:undefined,()=>updateAction({ verifyingOutcome: true }));
          if (!isCurrent()) return;
          storeCalendar(result.calendar); context.uncertain = false; context.requestId = crypto.randomUUID();
          updateAction({ outcomeUnverified: false });
        }else {
          const fresh=await availability.refresh();
          if (!isCurrent()) return;
          storeCalendar(await savePreferences(kind, learnerId, draft, revision, contextKey,fresh?.token));
        }
      }
      catch (reason) {
        if (!isCurrent()) throw reason;
        const failure=reason as {preview?:unknown;availability?:Parameters<typeof availability.accept>[0];status?:number;code?:string;reservation?:MeetingReservation};
        if(failure.code==='reservation_outcome_unverified'){
          context.uncertain = true;
          if(failure.reservation?.id)storeCalendar(current=>current?{...current,reservation:failure.reservation}:current);
          updateAction({ outcomeUnverified: true, error: reason instanceof Error?reason.message:'Check reservation status before trying again.' });
        }else if(failure.preview){availability.accept(failure.availability);updateAction({ error: '' });}
        else {
          if(failure.status===409)await refresh();
          updateAction({ error: reason instanceof Error ? reason.message : 'Could not save preferences.' });
        }
        throw reason;
      } finally { context.pending = false; updateAction({ busy: false, verifyingOutcome: false }); }
    }} />
    {readOnly && error && <p role="alert" className="plc-error">{error}</p>}
  </>;
}
