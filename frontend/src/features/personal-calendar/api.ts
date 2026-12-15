import { invalidateWizardLearningReads, prefetchAssessmentSecurity } from '@/features/programme-suitability/api';
import {invalidateLearnerReads,subscribeLearnerReadInvalidation,withCallerSignal} from '@/api/learnerRead';
import {createCachedResource} from '@/api/cachedRequest';
import type { CalendarData, PreferenceDraft, RecurringPreferences, RecurringPreview, MeetingReservation, MeetingAvailability } from './types';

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
  if (!response.ok) throw Object.assign(new Error(data.error || 'The learning calendar request failed. Please retry.'), { status: response.status });
  return data as T;
}
const reads=createCachedResource<unknown>('personal-calendar-reads',key=>request(key));
subscribeLearnerReadInvalidation(()=>reads.invalidate());
const availabilityReads=createCachedResource<MeetingAvailability>('personal-calendar-availability',key=>request(key),60_000,4);
subscribeLearnerReadInvalidation(()=>availabilityReads.invalidate());
export async function getMeetingAvailability(kind:string,id:string,contextKey:string,retry=false){
 const target=`${base}/${encodeURIComponent(kind)}/${encodeURIComponent(id)}/meeting-availability/?context=${encodeURIComponent(contextKey)}`;
 const value=await availabilityReads.read(target,{revalidate:retry});
 return Date.parse(value.expiresAt)>Date.now()?value:availabilityReads.read(target,{revalidate:true});
}
const url = (kind: string, id: string) => `${base}/${encodeURIComponent(kind)}/${encodeURIComponent(id)}/personal-learning-calendar/?projection=recurring`;
export const peekCalendar = (kind: string, id: string) => reads.peek(url(kind, id), 5 * 60_000) as CalendarData | undefined;
export const getCalendar = (kind: string, id: string, signal?: AbortSignal, revalidate = false) =>
  withCallerSignal(reads.read(url(kind,id), { revalidate }) as Promise<CalendarData>,signal);
export const reconcileCalendar = async (kind: string, id: string, data: CalendarData) => {
  const result = await request<CalendarData>(url(kind, id), {
  action: 'reconcile', revision: data.revision, contextKey: data.contextKey,
});
  reads.prime(url(kind, id), result);
  invalidateWizardLearningReads(kind as 'apprenticeship' | 'commercial', id);
  return result;
};
export const acknowledgeCalendarUpdate = async (kind: string, id: string, data: CalendarData) => {
  const result = await request<CalendarData>(url(kind, id), {
  action: 'acknowledge_update', revision: data.revision, contextKey: data.contextKey,
});
  reads.prime(url(kind, id), result);
  invalidateWizardLearningReads(kind as 'apprenticeship' | 'commercial', id);
  return result;
};
export const savePreferences = async (kind: string, id: string, draft: PreferenceDraft, revision: number, contextKey: string, availabilityToken?:string) => {
  const result = await request<CalendarData>(url(kind, id), {
  ...(draft.recurring ? { action: 'save_recurring', recurring: draft.recurring } : { action: 'save', ...draft }), revision, contextKey,...(availabilityToken?{availabilityToken}:{}),
});
  reads.prime(url(kind, id), result);
  invalidateWizardLearningReads(kind as 'apprenticeship' | 'commercial', id);
  return result;
};
export const previewRecurring = (kind: string, id: string, recurring: RecurringPreferences, revision: number, contextKey: string, availabilityToken?:string) => request<RecurringPreview>(url(kind, id), {
  action: 'preview_recurring', recurring, revision, contextKey,...(availabilityToken?{availabilityToken}:{}),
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
export async function reserveMeetings(kind:string,id:string,recurring:RecurringPreferences,data:CalendarData,requestId:string){
  const result=await request<{reservation:MeetingReservation;calendar:CalendarData}>(reservationUrl(kind,id),{
    recurring,revision:data.revision,contextKey:data.contextKey,requestId,reservationId:data.reservation?.id??null,
  });
  invalidateLearnerReads();invalidateWizardLearningReads(kind as 'apprenticeship' | 'commercial',id);window.dispatchEvent(new CustomEvent<MeetingScheduleChange>(MEETING_SCHEDULE_CHANGED,{detail:{kind,learnerId:id,...result}}));return result;
}
