import { prefetchAssessmentSecurity } from '@/features/programme-suitability/api';
import {invalidateLearnerReads,subscribeLearnerReadInvalidation,withCallerSignal} from '@/api/learnerRead';
import {createCachedResource} from '@/api/cachedRequest';
import type { CalendarData, PreferenceDraft, RecurringPreferences, RecurringPreview, MeetingReservation, MeetingAvailability, AppointmentSelections } from './types';

const base = '/enrolment_api/programme-suitability';
async function request<T>(url: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    headers['X-CSRFToken'] = (await prefetchAssessmentSecurity()).csrfToken;
  }
  const response = await fetch(url, { credentials: 'include', cache: 'no-store', signal, headers,
    ...(body !== undefined ? { method: 'POST', body: JSON.stringify(body) } : {}) });
  const data = await response.json();
  if (!response.ok) throw Object.assign(new Error(data.error || 'The learning calendar request failed. Please retry.'),
    { status: response.status,code:data.code,preview:data.preview,availability:data.availability });
  return data as T;
}
const reads=createCachedResource<unknown>('personal-calendar-reads',key=>request(key),0);
subscribeLearnerReadInvalidation(()=>reads.invalidate());
const availabilityReads=createCachedResource<MeetingAvailability>('personal-calendar-availability',key=>request(key),60_000,4);
subscribeLearnerReadInvalidation(()=>availabilityReads.invalidate());
export async function getMeetingAvailability(kind:string,id:string,contextKey:string,retry=false){
 const target=`${base}/${encodeURIComponent(kind)}/${encodeURIComponent(id)}/meeting-availability/?context=${encodeURIComponent(contextKey)}`;
 const value=await availabilityReads.read(target,{revalidate:retry});
 return Date.parse(value.expiresAt)>Date.now()?value:availabilityReads.read(target,{revalidate:true});
}
const url = (kind: string, id: string) => `${base}/${encodeURIComponent(kind)}/${encodeURIComponent(id)}/personal-learning-calendar/?projection=recurring`;
export const getCalendar = (kind: string, id: string, signal?: AbortSignal) => withCallerSignal(reads.read(url(kind,id)) as Promise<CalendarData>,signal);
export const reconcileCalendar = (kind: string, id: string, data: CalendarData) => request<CalendarData>(url(kind, id), {
  action: 'reconcile', revision: data.revision, contextKey: data.contextKey,
});
export const savePreferences = (kind: string, id: string, draft: PreferenceDraft, revision: number, contextKey: string, availabilityToken?:string) => request<CalendarData>(url(kind, id), {
  ...(draft.recurring ? { action: 'save_recurring', recurring: draft.recurring, ...(Object.keys(draft.preferences).length?{preferences:draft.preferences}:{}) } : { action: 'save', ...draft }), revision, contextKey,...(availabilityToken?{availabilityToken}:{}),
});
export const previewRecurring = (kind: string, id: string, recurring: RecurringPreferences, revision: number, contextKey: string, availabilityToken?:string, preferences?:AppointmentSelections) => request<RecurringPreview>(url(kind, id), {
  action: 'preview_recurring', recurring, revision, contextKey,...(availabilityToken?{availabilityToken}:{}),...(preferences?{preferences}:{}),
});
export const syncSessions = (programmeId: string) => request<{ count: number }>(`${base}/calendar/programmes/${encodeURIComponent(programmeId)}/sync-sessions/`, {});
export const MEETING_SCHEDULE_CHANGED='enrolment:meeting-schedule-changed';
const reservationUrl=(kind:string,id:string)=>`${base}/${encodeURIComponent(kind)}/${encodeURIComponent(id)}/meeting-reservation/?projection=recurring`;
export const getMeetingReservation=(kind:string,id:string)=>reads.read(reservationUrl(kind,id)) as Promise<MeetingReservation>;
export type MeetingScheduleChange={kind:string;learnerId:string;calendar:CalendarData;reservation:MeetingReservation};
export function savedMeetingCalendar(event:Event,kind:string,id:string):CalendarData|undefined{
  const value=(event as CustomEvent<MeetingScheduleChange>).detail;
  return value?.kind===kind&&value.learnerId===id?value.calendar:undefined;
}
function publishReservation(kind:string,id:string,result:{reservation:MeetingReservation;calendar:CalendarData}){
 invalidateLearnerReads();window.dispatchEvent(new CustomEvent<MeetingScheduleChange>(MEETING_SCHEDULE_CHANGED,{detail:{kind,learnerId:id,...result}}));return result;
}
export async function verifyReservationOutcome(kind:string,id:string,requestId:string,observed?:MeetingReservation){
 let reservation=observed;
 const controller=new AbortController(),timeout=window.setTimeout(()=>controller.abort(),60_000);
 try{
  // An uncertain write needs a new authoritative observation, not a response
  // from a read that may have started before the write committed.
  reservation=reservation??await request<MeetingReservation>(reservationUrl(kind,id),undefined,controller.signal);
  if(!reservation.id||reservation.requestId!==requestId)throw new Error('Outcome not established');
  const calendar=await request<CalendarData>(url(kind,id),undefined,controller.signal);
  if(calendar.reservation?.id!==reservation.id||calendar.reservation.requestId!==requestId)throw new Error('Outcome changed');
  return publishReservation(kind,id,{reservation:calendar.reservation,calendar});
 }catch{
  throw Object.assign(new Error(reservation?.id
   ?'An internal reservation exists, but its complete details could not be verified. Check reservation status; do not reserve again.'
   :'The reservation outcome could not be verified. Check reservation status before trying again.'),
   {code:'reservation_outcome_unverified',reservation:reservation?.requestId===requestId?reservation:undefined});
 }finally{window.clearTimeout(timeout);}
}
export async function reserveMeetings(kind:string,id:string,recurring:RecurringPreferences,data:CalendarData,requestId:string,preferences?:AppointmentSelections,onVerifying?:()=>void){
 const controller=new AbortController();const timeout=window.setTimeout(()=>controller.abort(),120_000);
 let result:{reservation:MeetingReservation;calendar:CalendarData|null};
 try{
  result=await request(reservationUrl(kind,id),{recurring,revision:data.revision,contextKey:data.contextKey,requestId,
    reservationId:data.reservation?.id??null,...(preferences?{preferences}:{})},controller.signal);
 }catch(reason){
  const failure=reason as {status?:number;code?:string};
  if(['schedule_needs_changes','reservation_not_saved'].includes(failure.code??'')||failure.status&&[400,401,403,404].includes(failure.status))throw reason;
  onVerifying?.();return verifyReservationOutcome(kind,id,requestId);
 }finally{window.clearTimeout(timeout);}
 if(!result.calendar){onVerifying?.();return verifyReservationOutcome(kind,id,requestId,result.reservation);}
 return publishReservation(kind,id,{reservation:result.reservation,calendar:result.calendar});
}
