import { invalidateWizardLearningReads, prefetchAssessmentSecurity } from '@/features/programme-suitability/api';
import { invalidateLearnerReads, subscribeLearnerReadInvalidation, withCallerSignal } from '@/api/learnerRead';
import { createCachedResource, onCachedResourceScopeChange } from '@/api/cachedRequest';
import type {
  AppointmentSelections, CalendarData, MeetingAvailability, MeetingReservation, PreferenceDraft, RecurringPreferences, RecurringPreview,
} from './types';

const base = '/enrolment_api/programme-suitability';
const displaySnapshotMs = 5 * 60_000;
let sessionVersion = 0;
onCachedResourceScopeChange(() => { sessionVersion += 1; });

function checkSession(version: number) {
  if (version !== sessionVersion) throw new DOMException('The calendar session changed.', 'AbortError');
}

async function request<T>(url: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const version = sessionVersion;
  const headers: Record<string, string> = {};
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    headers['X-CSRFToken'] = (await prefetchAssessmentSecurity()).csrfToken;
    checkSession(version);
  }
  const response = await fetch(url, { credentials: 'include', cache: 'no-store', signal, headers,
    ...(body !== undefined ? { method: 'POST', body: JSON.stringify(body) } : {}) });
  const data = await response.json();
  checkSession(version);
  if (!response.ok) throw Object.assign(new Error(data.error || 'The learning calendar request failed. Please retry.'),
    { status: response.status, code: data.code, preview: data.preview, availability: data.availability });
  return data as T;
}

const calendarReads = createCachedResource<CalendarData>('personal-calendar-reads', key => request(key));
const reservationReads = createCachedResource<MeetingReservation>('personal-calendar-reservation-status', key => request(key), 0);
const availabilityReads = createCachedResource<MeetingAvailability>('personal-calendar-availability', key => request(key), 60_000, 4);
subscribeLearnerReadInvalidation(() => {
  calendarReads.invalidate();
  reservationReads.invalidate();
  availabilityReads.invalidate();
});
const calendarUrl = (kind: string, id: string) =>
  `${base}/${encodeURIComponent(kind)}/${encodeURIComponent(id)}/personal-learning-calendar/?projection=recurring`;
const reservationUrl = (kind: string, id: string) =>
  `${base}/${encodeURIComponent(kind)}/${encodeURIComponent(id)}/meeting-reservation/?projection=recurring`;

function needsExpiryCheck(reservation?: MeetingReservation) {
  return reservation?.status === 'temporarily_reserved' && !!reservation.expiresAt && Date.parse(reservation.expiresAt) <= Date.now();
}

export function peekCalendar(kind: string, id: string) {
  const snapshot = calendarReads.peek(calendarUrl(kind, id), displaySnapshotMs);
  return needsExpiryCheck(snapshot?.reservation) ? undefined : snapshot;
}

export async function getCalendar(kind: string, id: string, signal?: AbortSignal, revalidate = false) {
  const version = sessionVersion;
  const key = calendarUrl(kind, id);
  const before = calendarReads.peek(key, displaySnapshotMs);
  const result = await withCallerSignal(calendarReads.read(key, { revalidate: revalidate || needsExpiryCheck(before?.reservation) }), signal);
  checkSession(version);
  // A save may have primed a newer response while this caller was awaiting a GET.
  const latest = calendarReads.peek(key, displaySnapshotMs);
  return latest && latest !== before && !needsExpiryCheck(latest.reservation) ? latest : result;
}

export async function getMeetingReservation(kind: string, id: string) {
  // A UI refresh must observe current expiry even if the display calendar is cached.
  const version = sessionVersion;
  const key = reservationUrl(kind, id);
  const status = await reservationReads.read(key);
  checkSession(version);
  return needsExpiryCheck(status) ? reservationReads.read(key) : status;
}

export async function getMeetingAvailability(kind: string, id: string, contextKey: string, retry = false) {
  const version = sessionVersion;
  const target = `${base}/${encodeURIComponent(kind)}/${encodeURIComponent(id)}/meeting-availability/?context=${encodeURIComponent(contextKey)}`;
  const value = await availabilityReads.read(target, { revalidate: retry });
  checkSession(version);
  return Date.parse(value.expiresAt) > Date.now() ? value : availabilityReads.read(target, { revalidate: true });
}

function beginCalendarChange(kind: string, id: string) {
  const key = calendarUrl(kind, id);
  const version = sessionVersion;
  const before = calendarReads.peek(key, displaySnapshotMs);
  return (result: CalendarData) => {
    checkSession(version);
    const latest = calendarReads.peek(key, displaySnapshotMs);
    const sameRevision = latest?.revision === result.revision;
    const latestReservationVersion = latest?.reservation?.version ?? 0;
    const resultReservationVersion = result.reservation?.version ?? 0;
    if (latest && !needsExpiryCheck(latest.reservation) && (latest.revision > result.revision ||
      sameRevision && (latestReservationVersion > resultReservationVersion ||
        latest !== before && latestReservationVersion === resultReservationVersion))) return latest;
    return result;
  };
}

function cacheCalendarChange(kind: string, id: string, calendar: CalendarData) {
  calendarReads.prime(calendarUrl(kind, id), calendar);
  reservationReads.invalidate(reservationUrl(kind, id));
  availabilityReads.invalidate();
  invalidateWizardLearningReads(kind as 'apprenticeship' | 'commercial', id);
  return calendar;
}

export async function reconcileCalendar(kind: string, id: string, data: CalendarData) {
  const preserveLatest = beginCalendarChange(kind, id);
  const result = await request<CalendarData>(calendarUrl(kind, id), {
    action: 'reconcile', revision: data.revision, contextKey: data.contextKey,
  });
  return cacheCalendarChange(kind, id, preserveLatest(result));
}

export async function savePreferences(
  kind: string, id: string, draft: PreferenceDraft, revision: number, contextKey: string, availabilityToken?: string,
) {
  const preserveLatest = beginCalendarChange(kind, id);
  const action = draft.recurring ? {
    action: 'save_recurring', recurring: draft.recurring,
    ...(Object.keys(draft.preferences).length ? { preferences: draft.preferences } : {}),
  } : { action: 'save', ...draft };
  const result = await request<CalendarData>(calendarUrl(kind, id), {
    ...action, revision, contextKey, ...(availabilityToken ? { availabilityToken } : {}),
  });
  return cacheCalendarChange(kind, id, preserveLatest(result));
}

export function previewRecurring(
  kind: string, id: string, recurring: RecurringPreferences, revision: number, contextKey: string,
  availabilityToken?: string, preferences?: AppointmentSelections,
) {
  return request<RecurringPreview>(calendarUrl(kind, id), {
    action: 'preview_recurring', recurring, revision, contextKey,
    ...(availabilityToken ? { availabilityToken } : {}), ...(preferences ? { preferences } : {}),
  });
}

export const syncSessions = (programmeId: string) =>
  request<{ count: number }>(`${base}/calendar/programmes/${encodeURIComponent(programmeId)}/sync-sessions/`, {});
export const MEETING_SCHEDULE_CHANGED = 'enrolment:meeting-schedule-changed';
type ReservationResult = { reservation: MeetingReservation; calendar: CalendarData };
type ReservationResponse = { reservation?: MeetingReservation | null; calendar?: CalendarData | null };
export type MeetingScheduleChange = ReservationResult & { kind: string; learnerId: string };
export function savedMeetingCalendar(event: Event, kind: string, id: string): CalendarData | undefined {
  const value = (event as CustomEvent<MeetingScheduleChange>).detail;
  return value?.kind === kind && value.learnerId === id ? value.calendar : undefined;
}

function unverifiedReservation(reservation?: MeetingReservation) {
  return Object.assign(new Error(reservation?.id
    ? 'An internal reservation exists, but its complete details could not be verified. Check reservation status; do not reserve again.'
    : 'The reservation outcome could not be verified. Check reservation status before trying again.'),
  { code: 'reservation_outcome_unverified', reservation });
}

function publishReservation(kind: string, id: string, result: ReservationResult, calendar: CalendarData) {
  if (calendar !== result.calendar && (calendar.reservation?.id !== result.reservation.id ||
    calendar.reservation?.requestId !== result.reservation.requestId)) throw unverifiedReservation(result.reservation);
  const saved = { calendar, reservation: calendar.reservation ?? result.reservation };
  invalidateLearnerReads();
  cacheCalendarChange(kind, id, saved.calendar);
  window.dispatchEvent(new CustomEvent<MeetingScheduleChange>(MEETING_SCHEDULE_CHANGED, {
    detail: { kind, learnerId: id, ...saved },
  }));
  return saved;
}

export async function verifyReservationOutcome(kind: string, id: string, requestId: string, observed?: MeetingReservation) {
  const version = sessionVersion;
  const preserveLatest = beginCalendarChange(kind, id);
  let reservation = observed?.id && observed.requestId === requestId ? observed : undefined;
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 60_000);
  try {
    // The POST may already have returned the reservation identity. The calendar
    // projection always comes from a fresh request outside the display cache.
    reservation = reservation ?? await request<MeetingReservation>(reservationUrl(kind, id), undefined, controller.signal);
    if (!reservation.id || reservation.requestId !== requestId) throw unverifiedReservation();
    const calendar = await request<CalendarData>(calendarUrl(kind, id), undefined, controller.signal);
    if (calendar.reservation?.id !== reservation.id || calendar.reservation.requestId !== requestId) throw unverifiedReservation(reservation);
    return publishReservation(kind, id, { reservation: calendar.reservation, calendar }, preserveLatest(calendar));
  } catch {
    checkSession(version);
    throw unverifiedReservation(reservation?.id && reservation.requestId === requestId ? reservation : undefined);
  } finally {
    window.clearTimeout(timeout);
  }
}

export async function reserveMeetings(
  kind: string, id: string, recurring: RecurringPreferences, data: CalendarData, requestId: string,
  preferences?: AppointmentSelections, onVerifying?: () => void,
) {
  const version = sessionVersion;
  const preserveLatest = beginCalendarChange(kind, id);
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 120_000);
  let result: ReservationResponse | null;
  try {
    result = await request(reservationUrl(kind, id), {
      recurring, revision: data.revision, contextKey: data.contextKey, requestId,
      reservationId: data.reservation?.id ?? null, ...(preferences ? { preferences } : {}),
    }, controller.signal);
  } catch (reason) {
    checkSession(version);
    const failure = reason as { status?: number; code?: string };
    if (['schedule_needs_changes', 'reservation_not_saved'].includes(failure.code ?? '') ||
      failure.status && [400, 401, 403, 404].includes(failure.status)) throw reason;
    onVerifying?.();
    return verifyReservationOutcome(kind, id, requestId);
  } finally {
    window.clearTimeout(timeout);
  }
  const reservation = result?.reservation;
  const calendar = result?.calendar;
  const identityChanged = (reservation?.requestId && reservation.requestId !== requestId) ||
    (reservation?.id && (calendar?.reservation?.id !== reservation.id || calendar?.reservation?.requestId !== requestId));
  if (!calendar || !reservation || identityChanged) {
    onVerifying?.();
    return verifyReservationOutcome(kind, id, requestId, reservation ?? undefined);
  }
  return publishReservation(kind, id, { calendar, reservation }, preserveLatest(calendar));
}
