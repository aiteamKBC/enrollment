// ============================================================================
// Learner coach-contact API client.
// Keeps the enrolment case owner and linked learner coach contact in sync.
// The assignment is editable before and after activation.
// ============================================================================
import { invalidateLearnerDetailCache } from './learnerDetail';
import { invalidateWizardCacheById } from './extendedIlr';
import type { ReviewHandover } from './reviewHandover';

const BASE = '/learner_api/learners';

export interface CoachContact {
  coachName: string;
  coachEmail: string;
  source: 'inherit' | 'individual' | 'provisional' | 'unassigned' | 'legacy';
  staffUuid: string | null;
  groupDefault: { staffUuid: string; name: string; email: string } | null;
  groupName: string;
  selectionGroupName?: string;
  assignmentIssue?: string;
  groupCoachMismatch?: boolean;
  mappingStatus: string;
  bookingReviewRequired: boolean;
  booking: { status: 'ready' | 'incomplete' | 'disabled'; internalEnabled: boolean;
    mailbox: string; connectivity: 'not_verified'; externalUrl?: string };
  reviewHandover?: ReviewHandover;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, {
      // Writes here are gated by login.permissions.staff_only, which reads the
      // HttpOnly kbc_session cookie — without this the PATCH 401s even though
      // the GET (an open read path) succeeds.
      credentials: 'include',
      ...init,
      // Spread last so a caller passing headers cannot drop these two.
      headers: {
        'Content-Type': 'application/json',
        'X-Requested-With': 'XMLHttpRequest',
        ...(init?.headers || {}),
      },
    });
  } catch {
    throw new Error('Could not reach the server. Is the backend running on port 8000?');
  }
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    const err = new Error((data && data.error) || `Request failed (${res.status})`) as Error & { status?: number };
    err.status = res.status;
    throw err;
  }
  return data as T;
}

/** Current effective Skills Coach and assignment source. */
export function fetchLearnerCoach(id: string): Promise<CoachContact> {
  return request<CoachContact>(`${BASE}/${id}/coach/`);
}

/** Update coach contact. Pass only the field(s) you want to change. */
export async function updateLearnerCoach(id: string, patch: { mode: 'inherit' | 'individual' | 'unassigned'; staffUuid?: string | null }): Promise<CoachContact> {
  const contact = await request<CoachContact>(`${BASE}/${id}/coach/`, { method: 'PATCH', body: JSON.stringify(patch) });
  invalidateWizardCacheById(id);
  invalidateLearnerDetailCache();
  return contact;
}
