import { useCallback, useEffect, useRef, useState } from 'react';
import { getCalendar, reconcileCalendar, savePreferences, syncSessions, previewRecurring, reserveMeetings, verifyReservationOutcome, MEETING_SCHEDULE_CHANGED,savedMeetingCalendar } from './api';
import { LearningCalendarGrid } from './LearningCalendarGrid';
import { SupportPreferences } from './SupportPreferences';
import { ReservationSummary } from './ReservationSummary';
import type { CalendarData, MeetingReservation } from './types';
import './personalCalendar.css';
import {useMeetingAvailability} from './useMeetingAvailability';
import {STAFF_ASSIGNMENT_CHANGED, STAFF_DIRECTORY_CHANGED} from '@/api/staffDirectoryEvents';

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
  const [data, setData] = useState<CalendarData>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [verifyingOutcome,setVerifyingOutcome]=useState(false),[outcomeUnverified,setOutcomeUnverified]=useState(false);
  const sequence = useRef(0);
  const reservationRequest = useRef(crypto.randomUUID());
  const refresh = useCallback(async (signal?: AbortSignal) => {
    const current = ++sequence.current;
    try {
      const result = await getCalendar(kind, learnerId, signal);
      if (current === sequence.current) { setData(result); setError(''); }
    } catch (reason) {
      if (current === sequence.current && !signal?.aborted) setError(reason instanceof Error ? reason.message : 'Could not load the learning calendar.');
    }
  }, [kind, learnerId]);
  const availability=useMeetingAvailability(kind,learnerId,data,readOnly||paused,refresh);
  useEffect(() => {
    if (paused) return;
    const controller = new AbortController();
    void refresh(controller.signal);
    const focus = (event:Event) => {
      const saved=savedMeetingCalendar(event,kind,learnerId);
      if(saved){++sequence.current;setData(saved);setError('');}
      else if(event.type===MEETING_SCHEDULE_CHANGED&&(event as CustomEvent).detail)return;
      else if (document.visibilityState === 'visible') void refresh(controller.signal);
    };
    window.addEventListener('focus', focus);
    window.addEventListener(MEETING_SCHEDULE_CHANGED,focus);
    window.addEventListener(STAFF_ASSIGNMENT_CHANGED,focus);
    window.addEventListener(STAFF_DIRECTORY_CHANGED,focus);
    return () => { controller.abort(); ++sequence.current; window.removeEventListener('focus', focus); window.removeEventListener(MEETING_SCHEDULE_CHANGED,focus); window.removeEventListener(STAFF_ASSIGNMENT_CHANGED,focus); window.removeEventListener(STAFF_DIRECTORY_CHANGED,focus); };
  }, [refresh, refreshKey, paused]);
  // Applying the academic decision belongs entirely to the existing workflow.
  // This idempotent request persists changes to our support preferences only.
  useEffect(() => {
    if (!data?.reconciliationRequired || data.reservation?.id || readOnly || paused) return;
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
    <CalendarContent data={availability.data??data} availability={availability.controls} readOnly={readOnly || paused} busy={busy} error={error} staff={staff}
      verifyingOutcome={verifyingOutcome} outcomeUnverified={outcomeUnverified} onVerifyOutcome={()=>{
        setBusy(true);setVerifyingOutcome(true);
        void verifyReservationOutcome(kind,learnerId,reservationRequest.current).then(result=>{setData(result.calendar);setError('');setOutcomeUnverified(false);reservationRequest.current=crypto.randomUUID();})
          .catch(reason=>setError(reason.message)).finally(()=>{setBusy(false);setVerifyingOutcome(false);});
      }}
      onPreview={async(recurring, revision, contextKey, preferences) => {
        const fresh=await availability.refresh();
        return previewRecurring(kind, learnerId, recurring, revision, contextKey,fresh?.token,...(preferences?[preferences]:[]));
      }} onSave={async (draft, revision, contextKey) => {
      ++sequence.current; setBusy(true); setError('');
      try {
        if(data.reservation?.enabled&&draft.recurring?.coaching&&draft.recurring.progress){
          setData((await reserveMeetings(kind,learnerId,draft.recurring,data,reservationRequest.current,
            Object.keys(draft.preferences).length?draft.preferences:undefined,()=>setVerifyingOutcome(true))).calendar);
          setOutcomeUnverified(false);
          reservationRequest.current=crypto.randomUUID();
        }else {const fresh=await availability.refresh();setData(await savePreferences(kind, learnerId, draft, revision, contextKey,fresh?.token));}
      }
      catch (reason) {
        const failure=reason as {preview?:unknown;availability?:Parameters<typeof availability.accept>[0];status?:number;code?:string;reservation?:MeetingReservation};
        if(failure.code==='reservation_outcome_unverified'){
          setOutcomeUnverified(true);if(failure.reservation?.id)setData(current=>current?{...current,reservation:failure.reservation}:current);
          setError(reason instanceof Error?reason.message:'Check reservation status before trying again.');
        }else if(failure.preview){availability.accept(failure.availability);setError('');}
        else {
          if(failure.status===409)await refresh();
          setError(reason instanceof Error ? reason.message : 'Could not save preferences.');
        }
        throw reason;
      } finally { setBusy(false);setVerifyingOutcome(false); }
    }} />
    {readOnly && error && <p role="alert" className="plc-error">{error}</p>}
  </>;
}
