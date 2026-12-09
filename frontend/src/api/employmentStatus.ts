import { readLearnerJson } from './learnerRead';
import { prefetchAssessmentSecurity } from '@/features/programme-suitability/api';
import type { LearnerKind } from './learnerDetail';

export interface EmploymentStatusRecord {
  employmentStatus: string;
  statusCode: string;
  dateStatusApplies: string;
  current: boolean;
  source?: 'onboarding';
  pendingReview?: boolean;
  employmentStartDate?: string;
  jobTitle?: string;
  selfEmployed?: boolean | null;
  fullTimeEducation?: boolean | null;
  workingHoursPerWeek?: string;
  lengthOfUnemployment?: string;
  volunteers?: boolean | null;
  stateBenefits?: string;
  benefitClaimBasis?: string;
  agreementIdentifier?: string;
}

export interface EmploymentStatusResponse { records: EmploymentStatusRecord[]; canEdit: boolean }

const url = (kind: LearnerKind, id: string) => `/enrolment_api/employment-status/${kind}/${encodeURIComponent(id)}/`;

export const fetchEmploymentStatuses = (kind: LearnerKind, id: string) =>
  readLearnerJson<EmploymentStatusResponse>(url(kind, id));

export async function saveEmploymentStatus(kind: LearnerKind, id: string, record: Partial<EmploymentStatusRecord>, previousDate?: string) {
  const csrfToken = (await prefetchAssessmentSecurity()).csrfToken;
  const response = await fetch(url(kind, id), {
    method: previousDate === undefined ? 'POST' : 'PATCH', credentials: 'include', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken, 'X-Requested-With': 'XMLHttpRequest' },
    body: JSON.stringify({ record, ...(previousDate === undefined ? {} : { previousDate }) }),
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(data?.error || 'Could not save employment status.');
  return data as EmploymentStatusResponse;
}
