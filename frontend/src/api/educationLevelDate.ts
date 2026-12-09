import { readLearnerJson } from './learnerRead';
import { prefetchAssessmentSecurity } from '@/features/programme-suitability/api';
import type { LearnerKind } from './learnerDetail';

export interface EducationLevelDate {
  educationLevel: string;
  dateLevelAppliesFrom: string;
  firstSavedAt: string | null;
}

const url = (kind: LearnerKind, id: string) => `/enrolment_api/education-level-date/${kind}/${encodeURIComponent(id)}/`;

export const fetchEducationLevelDate = (kind: LearnerKind, id: string) =>
  readLearnerJson<EducationLevelDate>(url(kind, id));

export async function saveEducationLevelDate(kind: LearnerKind, id: string, dateLevelAppliesFrom: string): Promise<EducationLevelDate> {
  const csrfToken = (await prefetchAssessmentSecurity()).csrfToken;
  const response = await fetch(url(kind, id), {
    method: 'PATCH', credentials: 'include', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken, 'X-Requested-With': 'XMLHttpRequest' },
    body: JSON.stringify({ dateLevelAppliesFrom }),
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(data?.error || 'Could not save Date Level Applies From.');
  return data as EducationLevelDate;
}
