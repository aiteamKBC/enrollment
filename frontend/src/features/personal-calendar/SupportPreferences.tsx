import { useContext, useEffect, useId, useRef, useState } from 'react';
import { WizardContext, type WizardContextValue } from '@/pages/users/wizard/WizardContext.helpers';
import type { AppointmentSelections, CalendarData, Preference, PreferenceDraft, RecurringPreferences, RecurringPreview, RecurringSpec, Requirement } from './types';
import { longDate, monthLabel, parseDate, ukTime } from './dates';
import {proposedMonthlyDate,recurringChoice} from './marketingRecurrence';
import {reviewPattern,reviewDate,availableAppointmentTimes} from './reviewRecurrence';
import {ReviewAppointmentEditor} from './ReviewAppointmentEditor';
import { UserRound, UsersRound, CircleAlert } from 'lucide-react';
import {activeReservation,reservationPhase} from './reservationState';

function learnerError(message: string) {
  if (/conflicts with (a )?teaching session/i.test(message)) return 'A selected meeting conflicts with a teaching session.';
  if (/ownership/i.test(message)) return 'Your enrolment team needs to confirm the staff member for these meetings.';
  if (/expired|availability.*changed/i.test(message)) return 'Meeting times have changed or expired. Refresh availability and try again.';
  return 'Your schedule could not be saved. Please try again or contact your enrolment team.';
}

type SupportPreferencesProps = {
  data: CalendarData; readOnly: boolean; busy: boolean; error: string;
  onSave: (draft: PreferenceDraft, revision: number, contextKey: string) => Promise<void>;
  onPreview?: (recurring: RecurringPreferences, revision: number, contextKey: string, preferences?:AppointmentSelections) => Promise<RecurringPreview>;
  reservationMode?: boolean;submitLabel?:string;
  progressOnly?:boolean;
  staff?:boolean;
  verifyingOutcome?:boolean;outcomeUnverified?:boolean;onVerifyOutcome?:()=>void;
  availability?:{loading:boolean;error:string;ready:boolean;usable?:boolean;issues:{requirementId:string;message:string}[];retry:()=>void;interact:()=>void};
};

type PreferenceEditorDraft = {
  base: { revision: number; contextKey: string };
  recurring: RecurringPreferences;
  retained?: AppointmentSelections;
  staged: Record<string, Preference>;
  editing?: string;
  generated: boolean;
  globalDirty: boolean;
  reviewDirty: boolean;
  reviewWeek: string;
};

export function SupportPreferences(props: SupportPreferencesProps) {
  const wizard = useContext(WizardContext);
  const mode = props.progressOnly ? 'manager-review' : props.reservationMode ? 'rebooking' : props.staff ? 'staff' : 'learner';
  const scope = JSON.stringify([wizard?.userId, wizard?.isCommercial, mode]);
  return <SupportPreferencesEditor key={scope} {...props} wizard={wizard} scope={scope} />;
}

function SupportPreferencesEditor({
  data, readOnly, busy, onSave, onPreview, error, reservationMode = false, submitLabel, availability,
  progressOnly = false, staff = false, verifyingOutcome = false, outcomeUnverified = false, onVerifyOutcome, wizard, scope,
}: SupportPreferencesProps & { wizard: WizardContextValue | null; scope: string }) {
  const id = useId();
  const reserved = !progressOnly && activeReservation(data.reservation);
  const currentDraftKey = `calendar.preferences.${scope}.${data.contextKey}`;
  const filterKey = `${currentDraftKey}.outstandingOnly`;
  const [previous] = useState(() => reserved ? undefined : wizard?.getStepState<PreferenceEditorDraft>(currentDraftKey));
  const support = useRef<HTMLElement>(null);
  const requestNumber = useRef(0);
  const [recurring, setRecurring] = useState<RecurringPreferences>(() => previous?.recurring ?? data.recurringPreferences ?? {});
  const [base, setBase] = useState(() => previous?.base ?? { revision: data.revision, contextKey: data.contextKey });
  const [dirty, setDirty] = useState(() => Boolean(previous));
  const [outstandingOnly, setOutstandingOnly] = useState(() => wizard?.getStepState<boolean>(filterKey) ?? false);
  const [preview, setPreview] = useState<RecurringPreview>();
  const [calculating, setCalculating] = useState(false);
  const [localError, setLocalError] = useState('');
  const [saved, setSaved] = useState(false);
  const [submitting,setSubmitting]=useState(false);
  const submission=useRef(false);
  const [generated, setGenerated] = useState(() => previous?.generated ?? false);
  const [retained, setRetained] = useState(() => previous?.retained);
  const [staged, setStaged] = useState<Record<string, Preference>>(() => previous?.staged ?? {});
  const [editing, setEditing] = useState(() => previous?.editing);
  const [globalDirty, setGlobalDirty] = useState(() => previous?.globalDirty ?? false);
  const [reviewDirty, setReviewDirty] = useState(() => previous?.reviewDirty ?? false);
  const [reviewWeek, setReviewWeek] = useState(() => previous?.reviewWeek ?? '');
  const [autoPreview, setAutoPreview] = useState(0);
  const appliedAutoPreview = useRef(0);
  const savedRecurrenceKey=JSON.stringify(data.recurringPreferences??{});
  const stale = base.contextKey !== data.contextKey || base.revision !== data.revision;
  // A new schedule must never inherit a draft based on the earlier context.
  const draftKey = `calendar.preferences.${scope}.${base.contextKey}`;
  const unsaved = dirty && !reserved;
  const setStepState = wizard?.setStepState;
  const clearStepState = wizard?.clearStepState;
  const registerStepLeaveGuard = wizard?.registerStepLeaveGuard;
  useEffect(() => {
    if (!unsaved) return;
    const draft: PreferenceEditorDraft = { recurring, base, retained, staged, editing, generated, globalDirty, reviewDirty, reviewWeek };
    setStepState?.(draftKey, draft);
  }, [setStepState, draftKey, unsaved, recurring, base, retained, staged, editing, generated, globalDirty, reviewDirty, reviewWeek]);
  useEffect(() => {
    if (outstandingOnly) setStepState?.(filterKey, true);
    else clearStepState?.(filterKey);
  }, [setStepState, clearStepState, filterKey, outstandingOnly]);
  useEffect(() => {
    if (!unsaved) return;
    return registerStepLeaveGuard?.('Save or reset your meeting preferences before leaving this step.');
  }, [unsaved, registerStepLeaveGuard]);
  useEffect(() => {
    if (!unsaved || !wizard) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [unsaved, wizard]);
  useEffect(() => {
    ++requestNumber.current; setCalculating(false); setPreview(undefined);
    if (!dirty) { setRecurring(data.recurringPreferences ?? {}); setBase({ revision: data.revision, contextKey: data.contextKey }); setRetained(undefined); setStaged({}); setEditing(undefined); setGlobalDirty(false);setReviewDirty(false);setReviewWeek(''); }
  }, [data.revision, data.contextKey, savedRecurrenceKey, dirty]);
  const monthly = data.requirements.filter(item => item.type === 'coaching');
  const reviews = data.requirements.filter(item => item.type === 'progress');
  const notice = data.scheduleNotification;
  const persistedStatus=reserved?(reservationPhase(data.reservation)==='reserved'?'Temporary Outlook hold verified.':reservationPhase(data.reservation)==='confirmed'?'Confirmed internally.':reservationPhase(data.reservation)==='attention'?'Saved internally — calendar synchronisation needs review.':'Saved internally — hold verification pending.'):undefined;
  useEffect(() => {
    if (!reserved) return;
    clearStepState?.(draftKey);
    if (currentDraftKey !== draftKey) clearStepState?.(currentDraftKey);
    setLocalError(''); setSaved(false); setPreview(undefined); setDirty(false);
  }, [reserved, data.reservation?.id, data.reservation?.version, clearStepState, currentDraftKey, draftKey]);
  const category = data.schedulingRules?.category;
  const marketingMonthly = category === 'marketing' && !progressOnly;
  const enhancedReviews=data.schedulingRules?.reviewPreferenceMode==='week_weekday';
  const activeReviewHold=enhancedReviews&&!progressOnly&&!reservationMode&&!!data.reservation?.id&&['temporarily_reserved','confirmed_internally'].includes(data.reservation.status);
  const weekdayMarketing=marketingMonthly&&data.schedulingRules?.coachingRecurrence==='weekday';
  const referenceMonth=data.recurringOptions?.coaching[0]?.referenceDate?.slice(0,7);
  const legacyMarketing=weekdayMarketing&&!!recurring.coaching?.key&&!recurring.coaching.key.startsWith('weekday:');
  const activeMarketingHold = marketingMonthly && !reservationMode && !!data.reservation?.id && ['temporarily_reserved','confirmed_internally'].includes(data.reservation.status);
  const permittedWeekdays = (data.schedulingRules?.weekdays ?? []).map(day =>
    new Intl.DateTimeFormat('en-GB', { weekday: 'long', timeZone: 'UTC' }).format(new Date(Date.UTC(2024, 0, 1 + day)))).join(', ');
  const visibleReviews = reviews.filter(item => !outstandingOnly || data.pendingRequirementIds.includes(item.id));
  const unavailable = !!availability && !(availability.usable??availability.ready);
  const minutes = data.policy?.meeting_minutes ?? monthly[0]?.minutes ?? reviews[0]?.minutes ?? 50;
  const mutableMonthly = monthly.some(item=>!data.preferences[item.id]?.externalEventId && !['confirmed','historical'].includes(data.preferences[item.id]?.status??''));
  function noRecurringDay(kind: 'coaching' | 'progress') {
    if (marketingMonthly && kind === 'coaching') return false;
    return !!(availability?.usable??availability?.ready) && data.requirements.some(item => item.type === kind &&
      data.preferences[item.id]?.status !== 'confirmed' && !data.preferences[item.id]?.externalEventId) &&
      !(data.recurringOptions?.[kind] ?? []).some(option => !option.disabled);
  }
  const visiblePreferences = reserved ? data.preferences : { ...data.preferences, ...staged, ...preview?.preferences };
  if (!reserved) {
    for (const [key, pref] of Object.entries(data.preferences)) {
      if (pref.externalEventId || pref.status === 'confirmed' || pref.status === 'historical') visiblePreferences[key] = pref;
    }
  }
  function selections(values:Record<string,Preference>, omit?:string, omitKind?:string):AppointmentSelections {
    return Object.fromEntries(Object.entries(values).filter(([key,pref])=>key!==omit && pref.date && pref.time &&
      !pref.externalEventId && !['confirmed','historical','cancelled','superseded','needs_rescheduling'].includes(pref.status??'') &&
      !preview?.issues.some(issue=>issue.id===key) && data.requirements.some(item=>item.id===key && item.type!==omitKind &&
        recurring[item.type]?.key && recurring[item.type]?.time)).map(([key,pref])=>[key,{date:pref.date,time:pref.time}]));
  }
  function update(kind: 'coaching' | 'progress', changes: Partial<RecurringSpec>) {
    ++requestNumber.current; setCalculating(false);
    if (marketingMonthly||enhancedReviews) {setRetained(selections(visiblePreferences,undefined,kind));setStaged(visiblePreferences);}
    else {setRetained(undefined);setStaged({});}
    setEditing(undefined);setGlobalDirty(marketingMonthly && kind==='coaching');
    setReviewDirty(enhancedReviews&&kind==='progress');
    setRecurring(current => ({ ...current, [kind]: { key: '', time: '', exceptions: {}, ...current[kind], ...changes } }));
    setPreview(undefined); setDirty(true); setSaved(false); setLocalError('');
    // Manager replacement retains its established preview flow. Learner
    // selectors only change a local draft; Reserve performs the calculation.
    if (progressOnly) setAutoPreview(value => value + 1);
  }
  const selected = Object.fromEntries(Object.entries(recurring).filter(([kind, spec]) => (!progressOnly||kind==='progress')&&spec?.key && spec.time)) as RecurringPreferences;
  const incomplete = Object.entries(recurring).some(([kind,spec]) => (!progressOnly||kind==='progress')&&spec && (!spec.key || !spec.time));
  const monthlyAttention=monthly.filter(item=>preview?.issues.some(issue=>issue.id===item.id)).length;
  const reviewAttention=reviews.filter(item=>preview?.issues.some(issue=>issue.id===item.id)).length;
  function showResult(result:RecurringPreview){
    setPreview(result);setGenerated(true);setStaged({...result.preferences,...Object.fromEntries(result.issues.map(issue=>{
      const item=data.requirements.find(item=>item.id===issue.id);
      const requested=marketingMonthly&&item?.type==='coaching'?monthlyChoice(item):enhancedReviews&&item?.type==='progress'?reviewChoice(item):visiblePreferences[issue.id];
      return [issue.id,{date:requested?.date??'',time:requested?.time??'',status:'needs_rescheduling'}];
    }))});setGlobalDirty(false);setReviewDirty(false);
  }
  async function calculate() {
    if (!onPreview) return;
    appliedAutoPreview.current = autoPreview;
    const seq = ++requestNumber.current;
    setCalculating(true); setLocalError('');
    try { const result = retained === undefined ? await onPreview(selected, base.revision, base.contextKey)
      : await onPreview(selected, base.revision, base.contextKey, retained);
      if (seq === requestNumber.current)showResult(result);
      return result; }
    catch (reason) { if (seq === requestNumber.current) setLocalError(reason instanceof Error ? reason.message : 'Could not calculate the recurring schedule.'); }
    finally { if (seq === requestNumber.current) setCalculating(false); }
  }
  const calculateLatest = useRef(calculate);
  calculateLatest.current = calculate;
  // Manager replacement retains its established debounced preview. Learner
  // calculations are explicit Reserve actions, with no idle timer or polling.
  useEffect(() => {
    const canPreviewMonthly=marketingMonthly&&mutableMonthly&&recurring.coaching?.key&&recurring.coaching.time;
    const canPreviewReviews=enhancedReviews&&reviewPattern(recurring.progress?.key)&&recurring.progress?.time;
    if (!progressOnly || !(canPreviewMonthly||canPreviewReviews) || !autoPreview || readOnly || busy || unavailable || stale || activeMarketingHold || activeReviewHold || !onPreview) return;
    const timer=window.setTimeout(()=>{
      if (appliedAutoPreview.current!==autoPreview) void calculateLatest.current();
    },200);
    return ()=>window.clearTimeout(timer);
  },[progressOnly,autoPreview,marketingMonthly,enhancedReviews,readOnly,busy,unavailable,stale,activeMarketingHold,activeReviewHold,mutableMonthly,recurring.coaching?.key,recurring.coaching?.time,recurring.progress?.key,recurring.progress?.time,!!onPreview]);
  useEffect(()=>()=>{++requestNumber.current;},[]);
  const requiredKinds=[...new Set(data.requirements.filter(item=>!progressOnly||item.type==='progress').map(item=>item.type))];
  const choicesIncomplete=requiredKinds.some(kind=>!selected[kind]?.key||!selected[kind]?.time);
  async function submit(){
    if(submission.current)return;
    submission.current=true;setSubmitting(true);setLocalError('');
    try{
      let plan=preview;
      if(!progressOnly&&!plan?.complete){
        // Reserve calculates once and opens the actual appointment review.
        // Confirmation remains explicit, so every generated meeting can still
        // be inspected/edited before the 48-hour reservation begins.
        await calculate();return;
      }
      await onSave({monthlyDay:data.monthlyDay,monthlyTime:data.monthlyTime,
        preferences:marketingMonthly||enhancedReviews?selections(plan?.preferences??retained??{}):{},recurring:selected},base.revision,base.contextKey);
      clearStepState?.(draftKey);
      setDirty(false);setSaved(true);setPreview(undefined);
    }catch(reason){
      const failure=reason as {preview?:RecurringPreview};
      if(failure.preview)showResult(failure.preview);
      else setLocalError(reason instanceof Error?reason.message:'Could not reserve your complete schedule.');
    }finally{submission.current=false;setSubmitting(false);}
  }
  function resetDraft() {
    clearStepState?.(draftKey);
    ++requestNumber.current;
    appliedAutoPreview.current = autoPreview;
    setDirty(false);
    setPreview(undefined);
    setCalculating(false);
    setGenerated(false);
    setSaved(false);
    setLocalError('');
  }
  function monthlyChoice(item:Requirement) {
    const spec=recurring.coaching, exception=spec?.exceptions[item.id];
    const nominal=spec?.key?proposedMonthlyDate(item,spec.key):'';
    return {date:typeof exception==='object'&&exception.date?exception.date:nominal,
      time:(typeof exception==='string'?exception:exception?.time)??spec?.time??''};
  }
  function reviewChoice(item:Requirement,pref?:Preference) {
    const spec=recurring.progress,exception=spec?.exceptions[item.id];
    return {date:(typeof exception==='object'?exception.date:undefined)??(pref?.date||reviewDate(item,spec?.key??'')),
      time:(typeof exception==='string'?exception:exception?.time)??(pref?.time||spec?.time||'')};
  }
  function reviewEditor(item:Requirement,pref?:Preference) {
    if (!enhancedReviews||!data.appointmentOptions||pref?.externalEventId||['confirmed','historical'].includes(pref?.status??''))return null;
    const spec=recurring.progress,choice=reviewChoice(item,pref);
    const weekday=choice.date?(parseDate(choice.date).getUTCDay()+6)%7:reviewPattern(spec?.key)?.weekday??-1;
    function change(changes:{date?:string;time?:string}) {
      appliedAutoPreview.current=autoPreview;++requestNumber.current;setCalculating(false);
      const preserved=selections(visiblePreferences,item.id);
      setRetained(preserved);setStaged(visiblePreferences);
      // Pin other PR selections in the existing exception contract too. The
      // Manager replacement API consumes recurrence JSON, not the learner draft.
      const otherReviews=Object.fromEntries(Object.entries(preserved).filter(([key])=>reviews.some(r=>r.id===key)));
      const existing=Object.fromEntries(Object.entries(spec?.exceptions??{}).filter(([key])=>reviews.some(r=>r.id===key)));
      setRecurring(current=>({...current,progress:{...current.progress!,exceptions:{...existing,...otherReviews,[item.id]:{...choice,...changes}}}}));
      setPreview(undefined);setDirty(true);setSaved(false);setLocalError('');
    }
    return <ReviewAppointmentEditor item={item} date={choice.date} time={choice.time} weekday={weekday}
      options={availableAppointmentTimes(item,data.appointmentOptions[item.id]??{},visiblePreferences)}
      blocked={activeReviewHold||reviewDirty||!spec?.key||!spec.time} expanded={editing===item.id}
      hasIssue={!!preview?.issues.some(issue=>issue.id===item.id)}
      onToggle={()=>setEditing(editing===item.id?undefined:item.id)} onChange={change} onRetry={availability?.retry}/>;
  }
  function controls(kind: 'coaching' | 'progress') {
    const spec = recurring[kind];
    const reviewSelection=reviewPattern(spec?.key);
    const selectedWeek=reviewSelection?.week.toString()||reviewWeek;
    const choices = (data.recurringOptions?.[kind] ?? []).filter(option=>!(enhancedReviews&&kind==='progress')||option.week===Number(selectedWeek));
    const chosen = kind==='coaching'&&weekdayMarketing?recurringChoice(choices,spec?.key):choices.find(option => option.key === spec?.key);
    const label = kind === 'progress' ? 'Preferred review weekday' : category === 'project' ? 'Preferred recurring weekday pattern' : weekdayMarketing?'Preferred recurring weekday':'Preferred recurring day';
    return <div className={kind==='progress'&&enhancedReviews?'plc-three-columns':'plc-two-columns'}>
      {kind==='progress'&&enhancedReviews&&<label className="plc-label">Preferred review week<select aria-label="Preferred review week" value={selectedWeek} disabled={activeReviewHold||!reviews.some(item=>!data.preferences[item.id]?.externalEventId&&!['confirmed','historical'].includes(data.preferences[item.id]?.status??''))}
        onChange={event=>{setReviewWeek(event.target.value);update('progress',{key:event.target.value&&reviewSelection?`week:${event.target.value}:${reviewSelection.weekday}`:'',exceptions:{}});}}>
        <option value="">Choose week</option><option value="1">First week (1st–7th)</option><option value="2">Second week (8th–14th)</option>
      </select></label>}
      <label className="plc-label">{label}<select aria-label={label} disabled={noRecurringDay(kind)||kind==='coaching'&&marketingMonthly&&(activeMarketingHold||!mutableMonthly)||kind==='progress'&&enhancedReviews&&(activeReviewHold||!selectedWeek)} value={chosen?.key??spec?.key??''} onChange={event => update(kind, { key: event.target.value, exceptions: {} })}>
        <option value="">Choose {kind === 'progress' ? 'weekday' : 'day'}</option>
        {spec?.key && !chosen && <option value={spec.key} disabled>{legacyMarketing&&kind==='coaching'?`Saved calendar-day preference — Day ${spec.key}`:enhancedReviews&&kind==='progress'&&!reviewSelection?'Saved 1–14 review preference — choose a week':'Previous preference - review required'}</option>}
        {choices.map(option => <option key={option.key} value={option.key} disabled={kind==='coaching'&&marketingMonthly ? !mutableMonthly||weekdayMarketing&&option.disabled : option.disabled}>{option.label}{(weekdayMarketing&&kind==='coaching'||enhancedReviews&&kind==='progress')&&(option.weekday===5||option.weekday===6)?' — Weekend':enhancedReviews&&kind==='progress'&&option.disabled?' — Not eligible':option.disabled && !(kind==='coaching'&&marketingMonthly) ? ' — unavailable for the complete schedule' : ''}</option>)}
      </select></label>
      <label className="plc-label">{kind === 'progress' ? 'Preferred review time (UK)' : 'Preferred MCM time (UK)'}<select aria-label={kind === 'progress' ? 'Preferred review time (UK)' : 'Preferred MCM time (UK)'} value={spec?.time ?? ''} disabled={!chosen || (kind==='coaching'&&marketingMonthly ? activeMarketingHold||!mutableMonthly : chosen.disabled||kind==='progress'&&activeReviewHold)}
        onChange={event => update(kind, { time: event.target.value, exceptions: {} })}>
        <option value="">Choose time</option>{spec?.time && !chosen?.times.some(t => t.time === spec.time) && <option value={spec.time} disabled={kind==='coaching'&&marketingMonthly||kind==='progress'&&enhancedReviews}>{spec.time} - previous preference</option>}
        {chosen?.times.filter(t => kind==='coaching'&&marketingMonthly || kind==='progress'&&enhancedReviews || t.coverage > 0).map(t => <option key={t.time} value={t.time} disabled={(kind==='coaching'&&marketingMonthly||kind==='progress'&&enhancedReviews)&&t.coverage===0}>{t.time}{!(kind==='coaching'&&marketingMonthly||kind==='progress'&&enhancedReviews)&&t.coverage < t.total ? ' — some meetings need another date or time' : ''}</option>)}
      </select></label>
      {kind==='coaching'&&marketingMonthly&&chosen&&!chosen.times.some(t=>t.coverage>0)&&<p role="status">No recurring time is available for this day. Choose another recurring day.</p>}
    </div>;
  }
  function availabilityStatus(kind:'coaching'|'progress'){
    if(!availability)return null;
    if(availability.loading)return <p className="plc-rule" role="status">Checking {kind==='coaching'?'monthly meeting':'review'} times…</p>;
    const verified=(data.recurringOptions?.[kind]??[]).some(option=>option.times.some(slot=>slot.coverage>0));
    if(!verified)return <p className="plc-rule" role="status">{kind==='coaching'?'Monthly meeting':'Review'} times need checking. <button type="button" onClick={availability.retry}>Retry {kind==='coaching'?'monthly meeting':'review'} times</button> or contact your enrolment team.</p>;
    return null;
  }
  function monthEditor(item:Requirement, pref?:Preference) {
    if (!marketingMonthly || !data.appointmentOptions) return null;
    const spec=recurring.coaching, exception=spec?.exceptions[item.id];
    const month=item.month ? monthLabel(parseDate(item.month+'-01')) : item.title;
    const nominal=spec?.key?proposedMonthlyDate(item,spec.key):'';
    const day=(typeof exception==='object'?exception.date:undefined) ?? (pref?.date || (item.dates.includes(nominal)?nominal:''));
    const clock=(typeof exception==='string'?exception:exception?.time) ?? (pref?.time || spec?.time || '');
    const protectedMeeting=!!pref?.externalEventId||['confirmed','historical'].includes(pref?.status??'');
    const blocked=protectedMeeting||activeMarketingHold||!spec?.key||!spec.time||globalDirty;
    const available=availableAppointmentTimes(item,data.appointmentOptions[item.id]??{},visiblePreferences);
    function change(changes:{date?:string;time?:string}) {
      appliedAutoPreview.current=autoPreview;
      ++requestNumber.current;setCalculating(false);setRetained(selections(visiblePreferences,item.id));setStaged(visiblePreferences);
      const next={date:day,time:clock,...changes};
      setRecurring(current=>({...current,coaching:{...current.coaching!,exceptions:{...current.coaching?.exceptions,[item.id]:next}}}));
      setPreview(undefined);setDirty(true);setSaved(false);setLocalError('');
    }
    return <div className="plc-month-editor">
      {!protectedMeeting && <button type="button" aria-expanded={editing===item.id} disabled={blocked}
        onClick={()=>setEditing(editing===item.id?undefined:item.id)}>Change {month} meeting</button>}
      {editing===item.id && !protectedMeeting && <div className="plc-two-columns">
        <label className="plc-label">Meeting date for {month}<select aria-label={`Meeting date for ${month}`} value={day} disabled={blocked} onChange={event=>change({date:event.target.value})}>
          <option value="">Choose date</option>{day&&!item.dates.includes(day)&&<option value={day} disabled>{longDate(day)} — unavailable</option>}
          {item.dates.map(date=>{
            const parsed=parseDate(date),weekend=[0,6].includes(parsed.getUTCDay());
            const weekday=new Intl.DateTimeFormat('en-GB',{weekday:'long',timeZone:'UTC'}).format(parsed);
            const label=new Intl.DateTimeFormat('en-GB',{day:'numeric',month:'long',year:'numeric',timeZone:'UTC'}).format(parsed);
            return <option key={date} value={date} disabled={weekend||!available[date]?.length}>{label} — {weekday}{weekend?' — Weekend':!available[date]?.length?' — Unavailable':''}</option>;
          })}
        </select></label>
        <label className="plc-label">Meeting time (UK) for {month}<select aria-label={`Meeting time (UK) for ${month}`} value={available[day]?.includes(clock)?clock:''} disabled={blocked||!day||[0,6].includes(parseDate(day).getUTCDay())||!available[day]?.length} onChange={event=>change({time:event.target.value})}>
          <option value="">Choose time</option>
          {(available[day]??[]).map(time=><option key={time} value={time}>{time}</option>)}
        </select></label>
        {day&&clock&&!available[day]?.includes(clock)&&<p className="plc-rule">{clock} is unavailable on this date. Choose another time or date.</p>}
        {!Object.keys(available).length&&<p role="status">No available appointment was found for this month. <button type="button" disabled={!availability?.retry} onClick={availability?.retry}>Retry meeting times</button> or contact your enrolment team.</p>}
      </div>}
    </div>;
  }
  function entries(kind: 'coaching' | 'progress') {
    return (kind === 'coaching' ? monthly : visibleReviews).map(item => {
      const pref = visiblePreferences[item.id];
      const issue = preview?.issues.find(i => i.id === item.id);
      const monthlyResult=marketingMonthly&&kind==='coaching';
      const reviewResult=enhancedReviews&&kind==='progress';
      const responsible=pref?.ownership?.status==='resolved'?pref.ownership:reviewResult&&!pref?.externalEventId&&!['confirmed','historical'].includes(pref?.status??'')?item.organiser:undefined;
      const needsChange=!!issue||pref?.status==='needs_rescheduling';
      const requested=monthlyResult?monthlyChoice(item):undefined;
      const weekend=!!requested?.date&&[0,6].includes(parseDate(requested.date).getUTCDay());
      const minutes = pref?.start && pref.end ? Math.round((Date.parse(pref.end) - Date.parse(pref.start)) / 60000) : item.minutes;
      return <div key={item.id} data-requirement-id={item.id} className={`plc-review-row ${issue || pref?.status === 'needs_rescheduling' ? 'plc-needs-attention' : ''}`}>
        <strong>{monthlyResult&&item.month?monthLabel(parseDate(item.month+'-01')):reviewResult&&item.moduleName?`${item.moduleName} — PR${item.reviewNumber}`:item.title}</strong>
        {item.month&&!monthlyResult && <p>Coaching month: {item.month}</p>}
        {item.windowStart && item.windowEnd && <p>{monthlyResult?'Allowed dates':'Review window'}: {longDate(item.windowStart)} - {longDate(item.windowEnd)}</p>}
        <p>{pref?.date ? longDate(pref.date) : 'Date pending'} - {pref?.time || 'Time pending'}{pref?.end ? `-${ukTime(pref.end)}` : ''} UK - {minutes} minutes</p>
        {responsible?.name&&!monthlyResult && <p>{responsible.role==='tutor'?'Tutor':responsible.role==='coach'?'Skills Coach':'Responsible staff'}: {responsible.name}</p>}
        {pref?.ownership?.status === 'unresolved' && <p>Your enrolment team needs to confirm the staff member for this meeting.</p>}
        {data.ownershipIssues?.filter(issue => issue.requirementId === item.id).map(issue => <p role="status" key={issue.code}>{staff ? issue.message : 'Your enrolment team needs to review the staff assignment for this meeting.'}</p>)}
        <p className={monthlyResult||reviewResult?`plc-appointment-status ${needsChange?'plc-appointment-attention':preview?.preferences[item.id]?'plc-appointment-available':''}`:undefined}>{pref?.status === 'confirmed' || pref?.externalEventId ? 'Existing confirmed meeting - unchanged.' : pref?.status === 'historical' ? 'Historical preference - unchanged.' : persistedStatus??(monthlyResult||reviewResult?(needsChange?'Needs a change':preview?.preferences[item.id]?'Available':'Not checked yet'):pref?.status === 'needs_rescheduling' ? 'Previous preference needs review; its history is retained.' : preview?.preferences[item.id] ? 'Eligible provisional preference - not saved or booked.' : 'Unverified preference - not booked.')}</p>
        {item.equivalencePending && <p>{reserved?'Academic equivalence pending assessor review.':'Provisional review - academic equivalence pending assessor review. Not booked.'}</p>}
        {!preview && pref && pref.status !== 'needs_rescheduling'&&!monthlyResult&&!reviewResult && <p>Saved preference retained.</p>}
        {typeof recurring[kind]?.exceptions[item.id]==='string' && <p>Explicit time exception: {String(recurring[kind]!.exceptions[item.id])} UK</p>}
        {kind==='coaching'&&monthEditor(item,pref)}
        {kind==='progress'&&reviewEditor(item,pref)}
        {issue && <div className="plc-exception"><p role="alert">{reviewResult?'Choose another eligible date or available time for this review.':monthlyResult&&data.appointmentOptions?(weekend?'This date falls on a weekend. Choose another date.':!requested?.date?'The preferred day is outside this month’s available dates. Choose another date.':'Choose another available date or time for this month.'):issue.reason}</p>
          {!(marketingMonthly&&kind==='coaching'&&data.appointmentOptions||reviewResult&&data.appointmentOptions) && <>
          {issue.alternativeTimes.length > 0 ? <label className="plc-label">{item.title}: approve an alternative time on the same weekday<select
            value={typeof recurring[kind]?.exceptions[item.id]==='string'?String(recurring[kind]?.exceptions[item.id]):''} onChange={event => update(kind, { exceptions: { ...recurring[kind]?.exceptions, [item.id]: event.target.value } })}>
            <option value="">Choose another time</option>{issue.alternativeTimes.map(clock => <option key={clock} value={clock}>{clock} UK</option>)}
          </select></label> : <p>Choose a different recurring preference or ask the enrolment team to review the scheduling boundaries.</p>}</>}
        </div>}
      </div>;
    });
  }
  if (data.supportPeriod?.status==='unavailable') return <section className="plc-support" aria-label="Schedule your support meetings">
    <h3>Schedule your support meetings</h3><p role="status">{data.supportPeriod.issues[0]?.message}</p>
  </section>;
  if (data.supportPeriod?.noMeetingsRequired) return <section className="plc-support" aria-label="Schedule your support meetings">
    <h3>Schedule your support meetings</h3><p>No support meetings are required under your approved learning plan.</p>
  </section>;
  const learning=data.supportPeriod?.learningPeriod;
  return <section ref={support} className="plc-support" aria-label="Schedule your support meetings">
    {learning&&<div className="plc-learning-period">
      <h3>{data.supportPeriod?.mode==='proposed'?'Your proposed learning period':'Your learning period'}</h3>
      <p><strong>{longDate(learning.start)} – {longDate(learning.end)}</strong></p>
      {data.supportPeriod?.mode==='proposed'&&<p className="plc-muted">Based on your selected modules.</p>}
      {data.supportPeriod?.mcmExtended&&<p className="plc-muted">Monthly coaching can be scheduled until {longDate(data.supportPeriod.mcmPeriod!.end)}. Your learning end date stays the same.</p>}
    </div>}
    <h3>{progressOnly?'Reschedule Progress Reviews':'Schedule your support meetings'}</h3>
    {category === 'marketing' && <div className="plc-owner">
      <span className="plc-owner-icon"><UserRound aria-hidden="true" size={25}/></span>
      <div><p>Your Skills Coach</p>{data.supportOwnership?.status === 'resolved'
        ? <strong>{data.supportOwnership.name}</strong>
        : <p>Your enrolment team will confirm your Skills Coach.</p>}</div>
    </div>}
    {category === 'project' && <p>Your meetings are with the Tutor responsible for the applicable module.</p>}
    {staff && <details className="plc-notice"><summary>Staff scheduling diagnostics</summary>
      <p>Availability: {availability?.ready ? 'verified' : 'unverified'}. Manager availability is not checked.</p>
      {availability?.error && <p>{availability.error}</p>}
      <ul>{availability?.issues.map((issue,index)=><li key={index}>{issue.requirementId}: {issue.message}</li>)}</ul>
      {notice && <p>Additional reviews: {notice.additionalReviews.length} · Rescheduling: {notice.rescheduling.length} · Preserved: {data.changeSummary.preserved.length}</p>}
    </details>}
    {stale && dirty && <div role="alert" className="plc-notice">The schedule changed while you were editing. Your draft is retained.
      <button type="button" onClick={resetDraft} disabled={busy || submitting || outcomeUnverified}>Reload latest schedule</button>
    </div>}
    {!!data.recurringIssues?.length && <div className="plc-notice">Your recurring schedule needs review.<ul>{data.recurringIssues.map(issue => <li key={issue.id}>{issue.title}: {issue.reason}</li>)}</ul></div>}
    {Object.keys(data.preferences).length > 0 && !Object.keys(data.recurringPreferences ?? {}).length && <p className="plc-notice">Your individually saved preferences are retained. Choose a recurring schedule to adopt the new rules; no day or time has been inferred from your history.</p>}
    {unavailable && !reserved && <div className="plc-availability" role="status">
      {availability.loading ? <p>Loading meeting times…</p> : <><CircleAlert aria-hidden="true" size={24}/>
        <div><strong>Meeting times are currently unavailable</strong><p>Please try again or contact your enrolment team.</p></div>
        <button type="button" onClick={availability.retry}>Retry</button></>}
    </div>}
    {data.managerScheduleNotification&&<p role="status" className="plc-notice">{data.managerScheduleNotification.message}</p>}
    <fieldset onFocusCapture={reserved?undefined:availability?.interact} onPointerDown={reserved?undefined:availability?.interact} disabled={busy || submitting || readOnly || calculating || unavailable || reserved || outcomeUnverified} className="plc-support-fields">
      {!progressOnly&&<section className="plc-card plc-coaching-card"><h4>Monthly Coaching Meetings</h4>
        {!reserved&&availabilityStatus('coaching')}
        <p className="plc-muted">{monthly.length} monthly meetings · {minutes} minutes each</p>
        {!reserved&&<p>Choose your preferred recurring {weekdayMarketing?'weekday':'day'} and time.</p>}
        <p className="plc-rule">{category === 'project' ? `${permittedWeekdays}, in the final seven days of the coaching month or the first seven days of the next month.` : weekdayMarketing?`Choose a weekday between the ${data.schedulingRules?.coachingWindowStartDay??20}th and the end of the reference month. Later months use the first occurrence of that weekday within the allowed dates.`:`Choose a calendar day from ${data.schedulingRules?.coachingWindowStartDay??20} to the end of the month. You can choose a different date or time for any individual month below.`}</p>
        {weekdayMarketing&&referenceMonth&&<p className="plc-rule">Reference month: <strong>{monthLabel(parseDate(referenceMonth+'-01'))}</strong></p>}
        {weekdayMarketing&&!unavailable&&mutableMonthly&&!(data.recurringOptions?.coaching??[]).some(option=>!option.disabled)&&
          <p role="status" className="plc-notice">No eligible weekday is available in the reference month. Please contact your enrolment team.</p>}
        {legacyMarketing&&<p className="plc-notice">Your saved calendar-day schedule is preserved. Choose a weekday to create a new proposal.</p>}
        {!reserved&&marketingMonthly && <p className="plc-rule">Changes to the recurring day or time apply to all unconfirmed monthly meetings when you reserve. Individual changes affect that month only.</p>}
        {activeMarketingHold && <p className="plc-rule">These saved meeting preferences are locked. Contact your enrolment team if changes are needed.</p>}
        {noRecurringDay('coaching') && <p className="plc-notice" role="status">No recurring day fits all your monthly meetings. Please contact your enrolment team to review the schedule. <button type="button" onClick={availability?.retry}>Retry</button></p>}
        {controls('coaching')}
        <p className="plc-attendees"><UsersRound size={18} aria-hidden="true"/>Learner and {category === 'project' ? 'Tutor' : 'Skills Coach'}</p>
        {!monthly.length && <p>No future monthly meeting requirements are available in the authoritative learning period.</p>}
        <details open={generated || !!preview || !!editing}><summary>Review monthly meeting dates</summary>
          {marketingMonthly&&preview&&<p role="status">{monthlyAttention?`${monthlyAttention} monthly ${monthlyAttention===1?'meeting needs':'meetings need'} a change. Other available meetings are kept.`:'No monthly meetings need a change.'}</p>}
          {entries('coaching')}</details>
      </section>}
      <section className="plc-card plc-progress-card" id={`${id}-reviews`}><h4>Progress Reviews</h4>
        {!reserved&&availabilityStatus('progress')}
        <p className="plc-muted">{reviews.length} reviews · {minutes} minutes per review</p>
        {!reserved&&<p>{enhancedReviews?'Choose your preferred review week, weekday and time.':'Choose your preferred review day and time.'}</p>}
        <p className="plc-rule">Reviews take place in days 1–14 of module months 2 and 4, within your learning period.</p>
        {enhancedReviews&&data.recurringOptions?.progress[0]?.referenceDate&&<p className="plc-rule">Review reference: {reviews.find(item=>item.calendarDates?.includes(data.recurringOptions!.progress[0].referenceDate!))?.title} · {monthLabel(parseDate(data.recurringOptions.progress[0].referenceDate))}</p>}
        {enhancedReviews&&recurring.progress?.key&&!reviewPattern(recurring.progress.key)&&<p className="plc-notice">Your saved review dates are preserved. Choose a review week and weekday to create a new proposal.</p>}
        {activeReviewHold&&<p className="plc-rule">These saved review preferences are locked. Use the existing review or rebooking workflow for changes.</p>}
        {noRecurringDay('progress') && <p className="plc-notice" role="status">No recurring weekday fits all your reviews. Please contact your enrolment team to review the schedule. <button type="button" onClick={availability?.retry}>Retry</button></p>}
        {controls('progress')}
        <p className="plc-attendees"><UsersRound size={18} aria-hidden="true"/>Learner, {category === 'project' ? 'Tutor' : 'Skills Coach'} and Line Manager</p>
        <details open={generated || !!preview || outstandingOnly||!!editing?.startsWith('progress:')}><summary>Review Progress Review dates</summary>
          {enhancedReviews&&preview&&<p role="status">{reviewAttention?`${reviewAttention} ${reviewAttention===1?'review needs':'reviews need'} a change. Other available appointments are kept.`:'No reviews need a change.'}</p>}
          <label className="plc-inline"><input type="checkbox" checked={outstandingOnly} onChange={event => setOutstandingOnly(event.target.checked)} />Show outstanding preferences only</label>
          {entries('progress')}
          {outstandingOnly && !visibleReviews.length && <p>No outstanding Progress Review preferences. Clear the filter to see your saved reviews.</p>}
        </details>
        {staff && data.contingentRequirements.length > 0 && <details><summary>Contingent reviews for provisionally omitted modules ({data.contingentRequirements.length})</summary>
          <p>These are not mandatory preferences in the proposed schedule. The existing academic workflow decides whether the modules remain required.</p>
          <ul>{data.contingentRequirements.map(item => <li key={item.id}>{item.title}</li>)}</ul>
        </details>}
      </section>
    </fieldset>
    {(error || localError) && <p role="alert" className="plc-error">{outcomeUnverified ? error||localError : reserved ? 'Your saved reservation remains in place. Another page update failed. Refresh the schedule or contact your enrolment team.' : staff ? error || localError : learnerError(error || localError)}</p>}
    {outcomeUnverified&&<button type="button" disabled={busy} onClick={onVerifyOutcome}>{verifyingOutcome?'Verifying reservation outcome…':'Check reservation status'}</button>}
    {unsaved && !stale && !outcomeUnverified && <button type="button" disabled={busy || submitting} onClick={resetDraft}>Reset meeting preferences</button>}
    {!readOnly && !reserved && !outcomeUnverified && <div className="plc-controls">
      {progressOnly&&<button type="button" disabled={busy || calculating || unavailable || stale || incomplete || !Object.keys(selected).length || !onPreview} onClick={() => void calculate()}>{calculating ? 'Calculating...' : 'Calculate recurring schedule'}</button>}
      <button type="button" className="plc-primary" disabled={busy || submitting || calculating || unavailable || activeMarketingHold || activeReviewHold || (!dirty&&!reservationMode) || stale || choicesIncomplete || !onPreview || preview?.complete&&preview.ownershipReady===false || progressOnly&&!preview?.complete}
        onClick={() => void submit()}>{busy||submitting ? (verifyingOutcome?'Verifying reservation outcome…':calculating?'Calculating your meeting schedule…':data.reservation?.enabled||reservationMode?'Reserving your complete schedule…':'Saving your preferences…') : !progressOnly&&preview?.complete&&(data.reservation?.enabled||reservationMode)?'Confirm reservation (48 hours)':submitLabel??(data.reservation?.enabled?'Reserve complete schedule (48 hours)':'Save meeting preferences')}</button>
    </div>}
    {saved && !reserved && <p role="status">{progressOnly?'The replacement request is saved. Your current schedule changes only after all replacement holds are verified.':data.reservation?.enabled ? 'Your schedule was submitted. Check its reservation status above.' : 'Your meeting preferences have been saved. They are not confirmed bookings.'}</p>}
    {!progressOnly&&preview?.complete&&(data.reservation?.enabled||reservationMode)&&<p role="status">Review your meeting dates below, then confirm your reservation. You can edit any appointment before confirming.</p>}
    {preview && !preview.complete && <p role="alert">{marketingMonthly?'Choose alternatives for the highlighted appointments before saving.':'A complete eligible schedule could not be calculated. Review the affected meetings and explicitly select exceptions or change the recurring preference.'}</p>}
    {!readOnly && !reserved && !outcomeUnverified && <p className="plc-muted">{data.reservation?.enabled || reservationMode
      ? 'Your meetings will be temporarily reserved when you save your complete schedule.'
      : 'Save your complete meeting schedule before continuing. Preferences are not confirmed bookings.'}</p>}
  </section>;
}
