import { readLearnerJson } from '@/api/learnerRead';
import { prefetchAssessmentSecurity } from '@/features/programme-suitability/api';

export type IlrReferenceField =
  | 'aim_type' | 'funding_model' | 'programme_type' | 'completion_status'
  | 'outcome' | 'outcome_grade' | 'withdrawal_reason' | 'fam_type' | 'fam_code'
  | 'financial_type' | 'financial_code' | 'hours_type' | 'hours_code'
  | 'provider_monitoring_occurrence';

export interface IlrReferenceContext {
  year: string;
  start_date?: string;
  funding_model?: string;
  programme_type?: string;
  aim_type?: string;
  completion_status?: string;
  outcome?: string;
  learn_aim_ref?: string;
  financial_type?: string;
  hours_type?: string;
  fam_type?: string;
  prescribed_he?: boolean;
  existing_code?: string;
  standard_code?: string;
  template_default?: boolean;
  learner_child_record?: boolean;
  english_maths_component?: boolean;
}

export interface IlrReferenceOption {
  code: string;
  label: string;
  valid_from: string | null;
  valid_to: string | null;
  source: string | null;
  parent?: string | null;
  selectable: boolean;
  reason: string | null;
}

export interface IlrReferenceResponse {
  year: string;
  field: IlrReferenceField;
  schema_release: string;
  validation_release: string;
  lars_release: string;
  options: IlrReferenceOption[];
}

export function fetchIlrReleases(signal?: AbortSignal) {
  return readLearnerJson<{ releases: { year: string; schema_release: string; validation_release: string; lars_release: string }[] }>(
    '/enrolment_api/ilr-reference/releases/', { signal },
  );
}

export interface LarsAimOption {
  code: string;
  label: string;
  type_code: string;
  prescribed_he: string;
  source: string;
}

export interface IlrValidationIssue {
  path: string;
  code: string;
  message: string;
  severity: 'warning' | 'error';
}

export interface IlrValidationResult {
  collection_year: string;
  stage: 'draft' | 'submission';
  requiredness: Record<string, 'required' | 'not_applicable'>;
  issues: IlrValidationIssue[];
  phase_2a_preflight_passed: boolean;
  submission_ready: boolean;
  rule_coverage: 'phase_2a_subset';
}

export function issueForField(validation: IlrValidationResult | null, path: string): string | undefined {
  return validation?.issues.find(issue => issue.path === path && issue.severity === 'error')?.message;
}

function queryString(values: Record<string, string | boolean | undefined>): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== '') query.set(key, String(value));
  }
  return query.toString();
}

export function fetchIlrOptions(field: IlrReferenceField, context: IlrReferenceContext, signal?: AbortSignal) {
  return readLearnerJson<IlrReferenceResponse>(
    `/enrolment_api/ilr-reference/options/?${queryString({ field, ...context })}`,
    { signal },
  );
}

export function searchLarsAims(query: string, context: IlrReferenceContext, signal?: AbortSignal) {
  return readLearnerJson<{ year: string; lars_release: string; options: LarsAimOption[] }>(
    `/enrolment_api/ilr-reference/learning-aims/?${queryString({
      q: query, year: context.year, funding_model: context.funding_model,
      start_date: context.start_date, standard_code: context.standard_code, programme_type: context.programme_type,
    })}`,
    { signal },
  );
}

export async function validateIlrAim(record: Record<string, unknown>, stage: 'draft' | 'submission') {
  const csrfToken = (await prefetchAssessmentSecurity()).csrfToken;
  const response = await fetch('/enrolment_api/ilr-reference/validate-aim/', {
    method: 'POST', credentials: 'include', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken, 'X-Requested-With': 'XMLHttpRequest' },
    body: JSON.stringify({ record, stage }),
  });
  const body = await response.json().catch(() => null) as IlrValidationResult | { error?: string } | null;
  if (!response.ok) throw new Error((body && 'error' in body && body.error) || 'Could not validate this ILR aim.');
  return body as IlrValidationResult;
}
