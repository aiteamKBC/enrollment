import { useContext, useEffect, useId, useRef, useState } from 'react';
import type { CalendarData, PreferenceDraft, RecurringPreferences, RecurringPreview, RecurringSpec } from './types';
import { longDate, ukTime } from './dates';
import { WizardContext } from '@/pages/users/wizard/WizardContext.helpers';

export function SupportPreferences({ data, readOnly, busy, onSave, onPreview, onAcknowledge, error, reservationMode=false,submitLabel, availability, progressOnly=false }: {
  data: CalendarData; readOnly: boolean; busy: boolean; error: string;
  onSave: (draft: PreferenceDraft, revision: number, contextKey: string) => Promise<void>;
  onPreview?: (recurring: RecurringPreferences, revision: number, contextKey: string) => Promise<RecurringPreview>;
  onAcknowledge?: () => Promise<void>;
  reservationMode?: boolean;submitLabel?:string;
  progressOnly?:boolean;
  availability?:{loading:boolean;error:string;ready:boolean;issues:{requirementId:string;message:string}[];retry:()=>void;interact:()=>void};
}) {
  const id = useId();
  const wizard = useContext(WizardContext);
  const uiKey = `calendar.preferences.${data.contextKey}`;
  const previous = wizard?.getStepState<{ recurring: RecurringPreferences; base: { revision: number; contextKey: string }; dirty: boolean; outstandingOnly: boolean }>(uiKey);
  const support = useRef<HTMLElement>(null);
  const requestNumber = useRef(0);
  const [recurring, setRecurring] = useState<RecurringPreferences>(() => previous?.recurring ?? data.recurringPreferences ?? {});
  const [base, setBase] = useState(() => previous?.base ?? { revision: data.revision, contextKey: data.contextKey });
  const [dirty, setDirty] = useState(() => previous?.dirty ?? false);
  const [outstandingOnly, setOutstandingOnly] = useState(() => previous?.outstandingOnly ?? false);
  const [preview, setPreview] = useState<RecurringPreview>();
  const [calculating, setCalculating] = useState(false);
  const [localError, setLocalError] = useState('');
  const [saved, setSaved] = useState(false);
  const stale = base.contextKey !== data.contextKey || base.revision !== data.revision;
  const setStepState = wizard?.setStepState;
  const registerStepLeaveGuard = wizard?.registerStepLeaveGuard;
  useEffect(() => {
    setStepState?.(uiKey, { recurring, base, dirty, outstandingOnly });
  }, [setStepState, uiKey, recurring, base, dirty, outstandingOnly]);
  useEffect(() => {
    if (!dirty) return;
    return registerStepLeaveGuard?.('Save or reset your meeting preferences before leaving this step.');
  }, [dirty, registerStepLeaveGuard]);
  useEffect(() => {
    if (!dirty || !wizard) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty, wizard]);
  useEffect(() => {
    ++requestNumber.current; setCalculating(false); setPreview(undefined);
    if (!dirty) { setRecurring(data.recurringPreferences ?? {}); setBase({ revision: data.revision, contextKey: data.contextKey }); }
  }, [data.revision, data.contextKey, data.recurringPreferences, dirty]);
  const monthly = data.requirements.filter(item => item.type === 'coaching');
  const reviews = data.requirements.filter(item => item.type === 'progress');
  const notice = data.scheduleNotification;
  const category = data.schedulingRules?.category;
  const permittedWeekdays = (data.schedulingRules?.weekdays ?? []).map(day =>
    new Intl.DateTimeFormat('en-GB', { weekday: 'long', timeZone: 'UTC' }).format(new Date(Date.UTC(2024, 0, 1 + day)))).join(', ');
  const visibleReviews = reviews.filter(item => !outstandingOnly || data.pendingRequirementIds.includes(item.id));
  function update(kind: 'coaching' | 'progress', changes: Partial<RecurringSpec>) {
    ++requestNumber.current; setCalculating(false);
    setRecurring(current => ({ ...current, [kind]: { key: '', time: '', exceptions: {}, ...current[kind], ...changes } }));
    setPreview(undefined); setDirty(true); setSaved(false); setLocalError('');
  }
  const selected = Object.fromEntries(Object.entries(recurring).filter(([kind, spec]) => (!progressOnly||kind==='progress')&&spec?.key && spec.time)) as RecurringPreferences;
  const incomplete = Object.entries(recurring).some(([kind,spec]) => (!progressOnly||kind==='progress')&&spec && (!spec.key || !spec.time));
  async function calculate() {
    if (!onPreview) return;
    const seq = ++requestNumber.current;
    setCalculating(true); setLocalError('');
    try { const result = await onPreview(selected, base.revision, base.contextKey); if (seq === requestNumber.current) setPreview(result); }
    catch (reason) { if (seq === requestNumber.current) setLocalError(reason instanceof Error ? reason.message : 'Could not calculate the recurring schedule.'); }
    finally { if (seq === requestNumber.current) setCalculating(false); }
  }
  function controls(kind: 'coaching' | 'progress') {
    const spec = recurring[kind];
    const choices = data.recurringOptions?.[kind] ?? [];
    const chosen = choices.find(option => option.key === spec?.key);
    const label = kind === 'progress' ? 'Preferred review weekday' : category === 'project' ? 'Preferred recurring weekday pattern' : 'Preferred recurring day';
    return <div className="plc-two-columns">
      <label className="plc-label">{label}<select value={spec?.key ?? ''} onChange={event => update(kind, { key: event.target.value, exceptions: {} })}>
        <option value="">Choose {kind === 'progress' ? 'weekday' : 'day pattern'}</option>
        {spec?.key && !chosen && <option value={spec.key} disabled>Previous preference - review required</option>}
        {choices.map(option => <option key={option.key} value={option.key} disabled={option.disabled}>{option.label}{option.disabled ? ' - not eligible for every meeting' : ' - provisional'}</option>)}
      </select></label>
      <label className="plc-label">{kind === 'progress' ? 'Preferred review time (UK)' : 'Preferred MCM time (UK)'}<select value={spec?.time ?? ''} disabled={!chosen || chosen.disabled}
        onChange={event => update(kind, { time: event.target.value, exceptions: {} })}>
        <option value="">Choose time</option>{spec?.time && !chosen?.times.some(t => t.time === spec.time) && <option value={spec.time}>{spec.time} - previous preference</option>}
        {chosen?.times.filter(t => t.coverage > 0).map(t => <option key={t.time} value={t.time}>{t.time} UK - {t.coverage}/{t.total} windows eligible - {data.availabilityCheckedAt?'staff free/busy checked':'unverified'}</option>)}
      </select></label>
    </div>;
  }
  function entries(kind: 'coaching' | 'progress') {
    return (kind === 'coaching' ? monthly : visibleReviews).map(item => {
      const pref = preview?.preferences[item.id] ?? data.preferences[item.id];
      const issue = preview?.issues.find(i => i.id === item.id);
      const minutes = pref?.start && pref.end ? Math.round((Date.parse(pref.end) - Date.parse(pref.start)) / 60000) : item.minutes;
      return <div key={item.id} data-requirement-id={item.id} className={`plc-review-row ${issue || pref?.status === 'needs_rescheduling' ? 'plc-needs-attention' : ''}`}>
        <strong>{item.title}</strong>
        {item.month && <p>Coaching month: {item.month}</p>}
        {item.windowStart && item.windowEnd && <p>Review window: {longDate(item.windowStart)} - {longDate(item.windowEnd)}</p>}
        <p>{pref?.date ? longDate(pref.date) : 'Date pending'} - {pref?.time || 'Time pending'}{pref?.end ? `-${ukTime(pref.end)}` : ''} UK - {minutes} minutes</p>
        {pref?.ownership && <p>{pref.ownership.status === 'resolved'
          ? `Responsible ${pref.ownership.role === 'tutor' ? 'Tutor' : 'Skills Coach'}: ${pref.ownership.name}. ${data.availabilityCheckedAt?'Staff free/busy was checked; this meeting is not booked.':'Calendar availability is unverified.'}`
          : `Responsible staff unresolved: ${pref.ownership.message ?? 'A local staff assignment requires review.'}`}</p>}
        {data.ownershipIssues?.filter(issue => issue.requirementId === item.id).map(issue => <p role="status" key={issue.code}>{issue.message}</p>)}
        <p>{pref?.status === 'confirmed' || pref?.externalEventId ? 'Existing confirmed meeting - unchanged.' : pref?.status === 'historical' ? 'Historical preference - unchanged.' : pref?.status === 'needs_rescheduling' ? 'Previous preference needs review; its history is retained.' : preview?.preferences[item.id] ? 'Eligible provisional preference - not saved or booked.' : 'Unverified preference - not booked.'}</p>
        {item.equivalencePending && <p>Provisional review - academic equivalence pending assessor review. Not booked.</p>}
        {!preview && pref && pref.status !== 'needs_rescheduling' && <p>Saved preference retained.</p>}
        {recurring[kind]?.exceptions[item.id] && <p>Explicit time exception: {recurring[kind]!.exceptions[item.id]} UK</p>}
        {issue && <div className="plc-exception"><p role="alert">{issue.reason}</p>
          {issue.alternativeTimes.length > 0 ? <label className="plc-label">{item.title}: approve an alternative time on the same weekday<select
            value={recurring[kind]?.exceptions[item.id] ?? ''} onChange={event => update(kind, { exceptions: { ...recurring[kind]?.exceptions, [item.id]: event.target.value } })}>
            <option value="">Choose an explicit time exception</option>{issue.alternativeTimes.map(clock => <option key={clock} value={clock}>{clock} UK - unverified</option>)}
          </select></label> : <p>Choose a different recurring preference or ask the enrolment team to review the scheduling boundaries.</p>}
        </div>}
      </div>;
    });
  }
  return <section ref={support} className="plc-support" aria-label="Schedule your support meetings">
    <h3>{progressOnly?'Reschedule Progress Reviews':'Schedule your support meetings'}</h3>
    <p className="plc-notice">{data.reservation?.outlookInvitations?'Meetings use your signed schedule. Teams and Outlook attendee synchronisation is reported separately; email delivery is unverified. Manager availability is not checked.':data.reservation?.outlookHolds?'Staff availability is checked again when the complete schedule is reserved. Temporary calendar holds are verified separately; no invitations or Teams meetings are created. Manager availability is not checked.':availability?'Staff free/busy is retrieved on demand. Manager availability is not checked. These are meeting preferences; no Outlook booking, invitation or Teams link is created.':reservationMode||data.reservation?.enabled?'This is an internal schedule reservation. Coach, Tutor and Manager calendar availability is unverified; no Outlook booking, invitation or Teams link is created.':'Live calendar availability is not connected. You can save unverified preferences; no calendar slots, bookings, invitations or Teams links are created. Coach and Manager availability has not been verified.'}</p>
    {data.scheduleUpdated && <div className="plc-update" role="status" aria-label="Learning schedule update"><strong>Your learning schedule has been updated</strong>
      {notice?.durationChanged && <p>MCM and Progress Review preferences now use {data.policy?.meeting_minutes} minutes. Future provisional times have been rechecked; historical records and confirmed meetings are unchanged. Review any affected preferences below.</p>}
      <p>{data.academic.status === 'approved' ? 'The calendar reflects the final assignments applied by the existing academic workflow.' : 'Your proposed delivery schedule has changed. Academic approval is still pending.'}</p>
      {notice?.changedModules.map(module => <p key={module.moduleId}>{module.name}: {module.kind === 'restored' ? 'added or restored' : module.kind === 'removed' ? 'removed from this schedule' : 'delivery changed'}</p>)}
      <p>Additional reviews: {notice?.additionalReviews.length ?? 0} · Appointments requiring rescheduling: {notice?.rescheduling.length ?? data.changeSummary.affected.length} · Preserved preferences: {data.changeSummary.preserved.length}</p>
      {notice && (notice.additionalReviews.length > 0 || notice.rescheduling.length > 0) && <details>
        <summary>Appointments affected by this update</summary>
        <ul>{notice.additionalReviews.map(item => <li key={`new-${item.id}`}>New review: {item.title}</li>)}
          {notice.rescheduling.map(item => <li key={`reschedule-${item.id}`}>Needs rescheduling: {item.title}</li>)}</ul>
      </details>}
      <button type="button" onClick={() => {
        setOutstandingOnly(true);
        requestAnimationFrame(() => {
          const pending = [...(support.current?.querySelectorAll<HTMLElement>('[data-requirement-id]') ?? [])]
            .find(element => data.pendingRequirementIds.includes(element.dataset.requirementId ?? ''));
          const target = data.pendingRequirementIds.some(key => key.startsWith('coaching:')) ? support.current?.querySelector<HTMLElement>('.plc-coaching-card') : pending ?? document.getElementById(`${id}-reviews`);
          target?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
          target?.querySelector<HTMLSelectElement>('select:not(:disabled)')?.focus({ preventScroll: true });
        });
      }}>Review updated schedule</button>
      {!readOnly && onAcknowledge && <button type="button" disabled={busy || dirty || stale} onClick={() => void onAcknowledge()}>Mark update reviewed</button>}
    </div>}
    {stale && dirty && <div role="alert" className="plc-notice">The schedule changed while you were editing. Your draft is retained.
      <button type="button" onClick={() => { setDirty(false); setRecurring(data.recurringPreferences ?? {}); setBase({ revision: data.revision, contextKey: data.contextKey }); setPreview(undefined); }}>Reload latest schedule</button>
    </div>}
    {!!data.recurringIssues?.length && <div className="plc-notice">Your recurring schedule needs review.<ul>{data.recurringIssues.map(issue => <li key={issue.id}>{issue.title}: {issue.reason}</li>)}</ul></div>}
    {Object.keys(data.preferences).length > 0 && !Object.keys(data.recurringPreferences ?? {}).length && <p className="plc-notice">Your individually saved preferences are retained. Choose a recurring schedule to adopt the new rules; no day or time has been inferred from your history.</p>}
    {availability && <div className="plc-notice" role="status">
      {availability.loading?'Checking staff calendar availability…':availability.error||(!availability.ready?'Staff availability is not ready.':'Staff free/busy checked. Manager availability is not checked. No meeting has been booked.')}
      {(availability.error||availability.issues.length>0)&&<button type="button" onClick={availability.retry}>Retry staff availability</button>}
      {availability.issues.length>0&&<details><summary>Availability requires attention ({availability.issues.length})</summary><ul>{availability.issues.map((issue,index)=><li key={index}>{issue.message}</li>)}</ul></details>}
    </div>}
    {data.managerScheduleNotification&&<p role="status" className="plc-notice">{data.managerScheduleNotification.message}</p>}
    <fieldset hidden={!!availability&&!availability.ready} onFocusCapture={availability?.interact} onPointerDown={availability?.interact} disabled={busy || readOnly || calculating} className="plc-support-fields">
      {!progressOnly&&<section className="plc-card plc-coaching-card"><h4>Monthly Coaching Meetings</h4>
        <p>{monthly.length} applicable future months · provisional duration {data.policy?.meeting_minutes ?? monthly[0]?.minutes ?? data.policy?.coaching_minutes} minutes</p>
        <p>{category === 'project' ? `${permittedWeekdays} in the final seven days of the coaching month or the first seven days of the next month. The original coaching month is retained.` : 'Choose one calendar day in the final seven days of every month. Shorter months and the programme end date may make a day ineligible; dates are never moved automatically.'}</p>
        <p>Required attendees: Learner and {category === 'project' ? 'Tutor' : 'Skills Coach'}. {data.availabilityCheckedAt?'Staff free/busy was checked; the meeting is not booked.':'Calendar availability is unverified.'}</p>
        {controls('coaching')}
        {!monthly.length && <p>No future monthly meeting requirements are available in the authoritative learning period.</p>}
        <details open={!!preview}><summary>Preview all monthly preferences</summary>{entries('coaching')}</details>
      </section>}
      <section className="plc-card plc-progress-card" id={`${id}-reviews`}><h4>Your Progress Review Schedule</h4>
        <p role="status">{reviews.length} {data.academic.status === 'approved' ? 'required' : 'provisional'} Progress Reviews · Showing {visibleReviews.length} of {reviews.length}</p>
        <p>Days 1–14 of module months 2 and 4, within the actual delivery and learning period. Meeting preferences remain unverified.</p>
        <p>Required attendees: Learner, {category === 'project' ? 'Tutor' : 'Skills Coach'} and Manager. Manager availability and acceptance are unverified.</p>
        {controls('progress')}
        <label className="plc-inline"><input type="checkbox" checked={outstandingOnly} onChange={event => setOutstandingOnly(event.target.checked)} />Show outstanding preferences only</label>
        {entries('progress')}
        {outstandingOnly && !visibleReviews.length && <p>No outstanding Progress Review preferences. Clear the filter to see your saved reviews.</p>}
        {data.contingentRequirements.length > 0 && <details><summary>Contingent reviews for provisionally omitted modules ({data.contingentRequirements.length})</summary>
          <p>These are not mandatory preferences in the proposed schedule. The existing academic workflow decides whether the modules remain required.</p>
          <ul>{data.contingentRequirements.map(item => <li key={item.id}>{item.title}</li>)}</ul>
        </details>}
      </section>
    </fieldset>
    {(error || localError) && <p role="alert" className="plc-error">{error || localError}</p>}
    {!readOnly && <div className="plc-controls">
      <button type="button" disabled={busy || calculating || stale || incomplete || !Object.keys(selected).length || !onPreview} onClick={() => void calculate()}>{calculating ? 'Calculating...' : 'Calculate recurring schedule'}</button>
      <button type="button" className="plc-primary" disabled={busy || calculating || (!dirty&&!reservationMode) || stale || !preview?.complete || !!((reservationMode||data.reservation?.enabled)&&preview?.ownershipReady===false)} onClick={() => {
        void onSave({ monthlyDay: data.monthlyDay, monthlyTime: data.monthlyTime, preferences: {}, recurring: selected }, base.revision, base.contextKey)
          .then(() => { setDirty(false); setSaved(true); setPreview(undefined); }).catch(() => {});
      }}>{busy ? 'Saving preferences...' : submitLabel??(data.reservation?.enabled?'Reserve complete schedule (48 hours)':'Save meeting preferences')}</button>
    </div>}
    {saved && <p role="status">{progressOnly?'The replacement request is saved. Your current schedule changes only after all replacement holds are verified.':'Your preferred meeting schedule has been saved. Coach availability has not yet been verified.'}</p>}
    {preview && !preview.complete && <p role="alert">A complete eligible schedule could not be calculated. Review the affected meetings and explicitly select exceptions or change the recurring preference.</p>}
    <p>{data.pendingRequirementIds.length} support preferences pending. {reservationMode?data.reservation?.outlookHolds?'A successful complete reservation starts one new 48-hour period. Staff availability is checked again when saving.':'A successful complete reservation starts one new 48-hour period. Live staff availability remains unverified.':'Unverified meeting preferences never block the enrolment wizard.'}</p>
  </section>;
}
