import { prefetchAssessmentSecurity } from '@/features/programme-suitability/api';
import type { CalendarData, PreferenceDraft, RecurringPreferences, RecurringPreview } from './types';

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
const url = (kind: string, id: string) => `${base}/${encodeURIComponent(kind)}/${encodeURIComponent(id)}/personal-learning-calendar/`;
export const getCalendar = (kind: string, id: string, signal?: AbortSignal) => request<CalendarData>(url(kind, id), undefined, signal);
export const reconcileCalendar = (kind: string, id: string, data: CalendarData) => request<CalendarData>(url(kind, id), {
  action: 'reconcile', revision: data.revision, contextKey: data.contextKey,
});
export const acknowledgeCalendarUpdate = (kind: string, id: string, data: CalendarData) => request<CalendarData>(url(kind, id), {
  action: 'acknowledge_update', revision: data.revision, contextKey: data.contextKey,
});
export const savePreferences = (kind: string, id: string, draft: PreferenceDraft, revision: number, contextKey: string) => request<CalendarData>(url(kind, id), {
  ...(draft.recurring ? { action: 'save_recurring', recurring: draft.recurring } : { action: 'save', ...draft }), revision, contextKey,
});
export const previewRecurring = (kind: string, id: string, recurring: RecurringPreferences, revision: number, contextKey: string) => request<RecurringPreview>(url(kind, id), {
  action: 'preview_recurring', recurring, revision, contextKey,
});
export const syncSessions = (programmeId: string) => request<{ count: number }>(`${base}/calendar/programmes/${encodeURIComponent(programmeId)}/sync-sessions/`, {});
