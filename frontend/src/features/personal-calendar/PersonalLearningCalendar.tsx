import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { getCalendar, peekCalendar, reconcileCalendar, savePreferences, syncSessions, previewRecurring, reserveMeetings, verifyReservationOutcome, MEETING_SCHEDULE_CHANGED, savedMeetingCalendar } from './api';
import { LearningCalendarGrid } from './LearningCalendarGrid';
import { SupportPreferences } from './SupportPreferences';
import { ReservationSummary } from './ReservationSummary';
import type { CalendarData, MeetingReservation } from './types';
import './personalCalendar.css';
import {useMeetingAvailability} from './useMeetingAvailability';
import { invalidateCachedResource } from '@/api/cachedRequest';
import {STAFF_ASSIGNMENT_CHANGED, STAFF_DIRECTORY_CHANGED} from '@/api/staffDirectoryEvents';
import { CalendarSkeleton } from '@/components/feature/Skeletons';

const EMPTY_ACTION_STATE = { error: '', loadError: '', busy: false, verifyingOutcome: false, outcomeUnverified: false };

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
  // A new context also distinguishes A -> B -> A from an earlier request for A.
  const context = useMemo(() => ({
    snapshot: peekCalendar(kind, learnerId), requestId: crypto.randomUUID(), pending: false, uncertain: false,
  }), [kind, learnerId]);
  const [loaded, setLoaded] = useState<{ context: typeof context; data: CalendarData }>();
  const data = loaded?.context === context ? loaded.data : context.snapshot;
  const view = useMemo(() => ({ context, refreshKey, paused }), [context, refreshKey, paused]);
  const currentView = useRef<typeof view | null>(null);
  useLayoutEffect(() => {
    currentView.current = view;
    return () => { if (currentView.current === view) currentView.current = null; };
  }, [view]);
  const isCurrent = useCallback(() => currentView.current?.context === context, [context]);
  const [verifiedView, setVerifiedView] = useState<typeof view>();
  const verified = verifiedView === view;
  const [actionState, setActionState] = useState<typeof EMPTY_ACTION_STATE & { context: typeof context }>();
  const { error, loadError, busy, verifyingOutcome, outcomeUnverified } = actionState?.context === context ? actionState : EMPTY_ACTION_STATE;
  const updateAction = useCallback((patch: Partial<typeof EMPTY_ACTION_STATE>) => {
    setActionState(previous => isCurrent()
      ? { ...EMPTY_ACTION_STATE, ...(previous?.context === context ? previous : {}), ...patch, context }
      : previous);
  }, [context, isCurrent]);
  const storeCalendar = useCallback((value: CalendarData | ((previous: CalendarData | undefined) => CalendarData | undefined)) => {
    setLoaded(previous => {
      if (!isCurrent()) return previous;
      const next = typeof value === 'function' ? value(previous?.context === context ? previous.data : context.snapshot) : value;
      return next ? { context, data: next } : previous;
    });
  }, [context, isCurrent]);
  const sequence = useRef(0);
  const lastReadView = useRef<typeof view | undefined>(undefined);
  const acceptCalendar = useCallback((result: CalendarData) => {
    if (currentView.current !== view) return;
    ++sequence.current;
    storeCalendar(result);
    setVerifiedView(view);
    updateAction({ loadError: '' });
  }, [view, storeCalendar, updateAction]);
  const refresh = useCallback(async (signal?: AbortSignal, replacePending = false) => {
    if (currentView.current !== view || view.paused || signal?.aborted) return;
    if (lastReadView.current !== view || replacePending) {
      // Revalidation shares an in-flight GET. A new view or an assignment
      // change must not verify itself with an earlier view's pending request.
      const url = `/enrolment_api/programme-suitability/${encodeURIComponent(kind)}/${encodeURIComponent(learnerId)}/personal-learning-calendar/?projection=recurring`;
      invalidateCachedResource('personal-calendar-reads', url);
      lastReadView.current = view;
      setVerifiedView(undefined);
    }
    const current = ++sequence.current;
    try {
      const result = await getCalendar(kind, learnerId, signal, true);
      if (current === sequence.current && !signal?.aborted) acceptCalendar(result);
    } catch (reason) {
      if (current === sequence.current && !signal?.aborted && currentView.current === view) {
        setVerifiedView(undefined);
        updateAction({ loadError: reason instanceof Error ? reason.message : 'Could not load the learning calendar.' });
      }
    }
  }, [kind, learnerId, view, acceptCalendar, updateAction]);
  const availability = useMeetingAvailability(kind, learnerId, data, readOnly || paused || !verified || outcomeUnverified, refresh);
  useEffect(() => {
    if (paused) return;
    const controller = new AbortController();
    void refresh(controller.signal);
    const focus = (event: Event) => {
      if (currentView.current !== view) return;
      const saved = savedMeetingCalendar(event, kind, learnerId);
      if (saved) {
        const savedRequest = saved.reservation?.requestId;
        if (!savedRequest || savedRequest === context.requestId) acceptCalendar(saved);
        else if (!context.pending) void refresh(controller.signal, true);
        return;
      }
      if (event.type === MEETING_SCHEDULE_CHANGED && (event as CustomEvent).detail) return;
      const staffChanged = event.type === STAFF_ASSIGNMENT_CHANGED || event.type === STAFF_DIRECTORY_CHANGED;
      if (staffChanged) {
        ++sequence.current;
        lastReadView.current = undefined;
        setVerifiedView(undefined);
      }
      if (document.visibilityState === 'visible' && (!context.pending || staffChanged)) void refresh(controller.signal, staffChanged);
    };
    window.addEventListener('focus', focus);
    window.addEventListener(MEETING_SCHEDULE_CHANGED,focus);
    window.addEventListener(STAFF_ASSIGNMENT_CHANGED,focus);
    window.addEventListener(STAFF_DIRECTORY_CHANGED,focus);
    return () => {
      controller.abort();
      ++sequence.current;
      window.removeEventListener('focus', focus);
      window.removeEventListener(MEETING_SCHEDULE_CHANGED, focus);
      window.removeEventListener(STAFF_ASSIGNMENT_CHANGED, focus);
      window.removeEventListener(STAFF_DIRECTORY_CHANGED, focus);
    };
  }, [refresh, paused, kind, learnerId, view, context, acceptCalendar]);
  // Applying the academic decision belongs entirely to the existing workflow.
  // This idempotent request persists changes to our support preferences only.
  useEffect(() => {
    if (!data?.reconciliationRequired || data.reservation?.id || readOnly || paused || !verified || context.pending || context.uncertain) return;
    let active = true;
    const current = sequence.current;
    void reconcileCalendar(kind, learnerId, data).then(result => {
      if (active && current === sequence.current) acceptCalendar(result);
    }).catch(reason => {
      if (active && current === sequence.current && currentView.current === view) {
        updateAction({ error: reason instanceof Error ? reason.message : 'Reload to review the updated schedule.' });
      }
    });
    return () => { active = false; };
  // Reconcile once per server revision/context; a same-revision object refresh must not repeat the write.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, learnerId, data?.revision, data?.contextKey, data?.reconciliationRequired, readOnly, paused, verified, view, context, acceptCalendar, updateAction]);
  if (!data) return loadError ? <div className="plc-notice" role="status">{loadError}
    <button type="button" onClick={() => void refresh()}>Retry calendar</button></div> : <CalendarSkeleton />;
  const canEdit = verified && !readOnly && !paused;
  return <>
    {staff && data.status === 'ready' && data.academic.programmeId && <div className="plc-staff-actions">
      <button type="button" disabled={!verified || paused || busy} onClick={async () => {
        if (currentView.current !== view || !verified || paused || context.pending) return;
        context.pending = true; updateAction({ busy: true, error: '' });
        try { await syncSessions(data.academic.programmeId!); if (isCurrent()) await refresh(undefined, true); }
        catch (reason) { updateAction({ error: reason instanceof Error ? reason.message : 'Actual sessions are unavailable.' }); }
        finally { context.pending = false; updateAction({ busy: false }); }
      }}>Refresh actual teaching sessions</button>
    </div>}
    {loadError && <div className="plc-notice" role="status">{staff ? loadError : 'Could not refresh the learning calendar.'}
      <button type="button" onClick={() => void refresh()}>Retry calendar</button></div>}
    <CalendarContent key={key} data={availability.data??data} availability={availability.controls} readOnly={!canEdit} busy={busy} error={error} staff={staff}
      verifyingOutcome={verifyingOutcome} outcomeUnverified={outcomeUnverified} onVerifyOutcome={()=>{
        if (!isCurrent() || !context.uncertain || context.pending) return;
        context.pending = true; updateAction({ busy: true, verifyingOutcome: true });
        void verifyReservationOutcome(kind,learnerId,context.requestId).then(result=>{
          if (!isCurrent()) return;
          acceptCalendar(result.calendar); context.uncertain = false; context.requestId = crypto.randomUUID();
          updateAction({ error: '', outcomeUnverified: false });
        }).catch(reason=>updateAction({ error: reason.message })).finally(()=>{
          context.pending = false; updateAction({ busy: false, verifyingOutcome: false });
        });
      }}
      onPreview={async(recurring, revision, contextKey, preferences) => {
        if (currentView.current !== view || !canEdit || context.uncertain) throw new Error('Reload the current schedule before editing meetings.');
        const current = sequence.current;
        const fresh=await availability.refresh();
        if (currentView.current !== view || current !== sequence.current) throw new Error('The schedule changed. Reload it before editing meetings.');
        const result = await previewRecurring(kind, learnerId, recurring, revision, contextKey,fresh?.token,...(preferences?[preferences]:[]));
        if (currentView.current !== view || current !== sequence.current) throw new Error('The schedule changed. Reload it before editing meetings.');
        return result;
      }} onSave={async (draft, revision, contextKey) => {
      if (currentView.current !== view || !canEdit || context.pending || context.uncertain) return;
      const current = ++sequence.current;
      context.pending = true; updateAction({ busy: true, error: '' });
      try {
        if(data.reservation?.enabled&&draft.recurring?.coaching&&draft.recurring.progress){
          const result = await reserveMeetings(kind,learnerId,draft.recurring,data,context.requestId,
            Object.keys(draft.preferences).length?draft.preferences:undefined,()=>updateAction({ verifyingOutcome: true }));
          if (!isCurrent()) return;
          acceptCalendar(result.calendar); context.uncertain = false; context.requestId = crypto.randomUUID();
          updateAction({ outcomeUnverified: false });
        }else {
          const fresh=await availability.refresh();
          if (currentView.current !== view || current !== sequence.current) throw new Error('The schedule changed. Reload it before saving preferences.');
          acceptCalendar(await savePreferences(kind, learnerId, draft, revision, contextKey,fresh?.token));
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
          if(failure.status===409)await refresh(undefined, true);
          updateAction({ error: reason instanceof Error ? reason.message : 'Could not save preferences.' });
        }
        throw reason;
      } finally { context.pending = false; updateAction({ busy: false, verifyingOutcome: false }); }
    }} />
    {readOnly && error && <p role="alert" className="plc-error">{error}</p>}
  </>;
}
