import { readLearnerJson } from '@/api/learnerRead';
import { prefetchAssessmentSecurity } from '@/features/programme-suitability/api';

export interface AimChildRecord {
  id: string; type?: string; code?: string; date?: string; date_from?: string | null;
  date_to?: string | null; amount?: number; occurrence?: string; value?: string;
  type_label?: string; code_label?: string;
  state: string; source: string; evidence: string; revision: number;
}

export type AimChildKind = 'financial' | 'hours' | 'fam' | 'provider_monitoring';

export interface LearnerAim {
  id: string; swsup_aim_id: string; episode_id: string; parent_aim_id: string | null;
  source_template_aim_id: string | null; learn_aim_ref: string; aim_type: '1' | '3';
  learn_aim_title?: string; requiredness?: Record<string, string>;
  aim_seq_number: number; funding_model: string; programme_type: string; standard_code: string;
  english_maths_component: boolean;
  start_date: string; original_start_date: string | null; planned_end_date: string | null;
  delivery_postcode: string; assessment_organisation: string; completion_status: string;
  actual_end_date: string | null; outcome: string; outcome_grade: string;
  withdrawal_reason: string; achievement_date: string | null; source_of_funding: string;
  restart_indicator: boolean; monitoring: { code: string; evidence: string }[];
  fam_records: AimChildRecord[]; financial_records: AimChildRecord[];
  hours_records: AimChildRecord[]; provider_monitoring_records: AimChildRecord[];
  previously_reported: boolean; reported_at: string | null; revision: number;
  field_provenance?: Record<string, { source?: string; [key: string]: unknown } | string[] | unknown>;
}

export interface LearnerEpisode {
  id: string; learner_id: number; catalogue_programme_id: string; confirmed_cohort_id: string;
  template_version_id: string; template_version_number?: number;
  template_version_published_at?: string; collection_year: string; learning_start_date: string;
  episode_number: number; status: string; revision: number; aims: LearnerAim[];
  history: { event_type: string; actor: string; reason: string; occurred_at: string;
    episode_revision: number; aim_revision: number | null }[];
}

export interface LearnerAdminPreview {
  collection_year: string;
  validation?: string[];
  identity_verification?: import('./reportingAdminApi').ReportingProfile['identity_verification'];
  can_edit_uln?: boolean;
  can_edit_identity_verification?: boolean;
  identity: { reference: string | null; programme: string | null; cohort: string | null;
    learner_start_date: string | null; learner_end_date: string | null;
    cohort_start_date: string | null; cohort_end_date: string | null };
  learner_fields: { uln: string | null; postcode_prior: string | null;
    ethnicity: string | null; highest_qualification: string | null;
    employment_status: string | null; health_condition_codes: string[] | null;
    national_insurance_number?: string | null; ni_number_applied?: boolean | null;
    years_at_address?: number | null; at_address_since_birth?: boolean | null;
    legal_sex?: string | null; pronouns?: string | null; long_term_disability?: boolean | null;
    employment_start_date?: string | null; job_title?: string | null;
    self_employed?: boolean | null; full_time_education?: boolean | null;
    working_hours_per_week?: string | null; expected_leaving_date?: string | null;
    length_of_unemployment?: string | null; volunteers?: boolean | null;
    state_benefits?: string | null; benefit_claim_basis?: string | null;
    primary_health_condition_code?: string | null; additional_support_details?: string | null;
    declaration_signed_date?: string | null; ilr_finalised_at?: string | null };
  placement: { programme_id: string; programme: string; cohort: string | null; confirmed: boolean;
    catalogue_standard?: string | null } | null;
  template: { version: number; effective_from: string; effective_to: string | null;
    preview_date: string; snapshot: { funding_model: string; programme_type: string;
      standard_code: string; source_of_funding: string;
      programme_aim: { learn_aim_ref: string };
      component_aims: { learn_aim_ref: string; english_maths_component: boolean }[] } } | null;
  proposed_aims?: { source: 'lars_v12'; preview_date: string;
    programme_aim: { aim_type: '1'; learn_aim_ref: string; title: string };
    component_aims: [] } | null;
  rpl?: { reviewed_at: string; relevant_prior_learning: boolean | null;
    reduction_justified: boolean | null; projected_delivery_hours: number | string | null } | null;
  reporting: { legal_name: string; ukprn: number | null;
    configuration: { version: number; effective_from: string; effective_to: string | null;
      reporting_scope: Record<string, unknown>; he_applicability: string } | null } | null;
  missing: string[];
  warnings?: string[];
}

export interface ReconciliationCandidate {
  kind: 'hours'; type: 'HRS'; code: string; proposed: number; current: number | null;
  current_state?: string | null;
  source: string; source_id: string; source_revision: string;
  status: 'missing' | 'unchanged' | 'discrepancy' | 'invalid' | 'review_required' | 'protected'; explanation: string;
}
export interface ReconciliationPreview {
  episode_revision: number; aim_revision: number; review_hash: string;
  candidates: ReconciliationCandidate[]; issues: string[];
}

const episodesUrl = (learnerId: string) => `/enrolment_api/learners/${encodeURIComponent(learnerId)}/ilr/episodes/`;
const episodeUrl = (learnerId: string, episodeId: string) => `${episodesUrl(learnerId)}${encodeURIComponent(episodeId)}/`;

export function fetchLearnerEpisodes(learnerId: string, signal?: AbortSignal, year = '2026-27', admin = false) {
  if (admin) return write<{ episodes: LearnerEpisode[]; preview: LearnerAdminPreview }>(
    episodesUrl(learnerId), 'POST', { admin_year: year }, undefined, signal);
  return readLearnerJson<{ episodes: LearnerEpisode[]; preview?: LearnerAdminPreview }>(
    `${episodesUrl(learnerId)}?year=${encodeURIComponent(year)}`, { signal });
}

async function write<T>(url: string, method: 'POST' | 'PATCH' | 'DELETE', body: object, revision?: number, signal?: AbortSignal): Promise<T> {
  const csrfToken = (await prefetchAssessmentSecurity()).csrfToken;
  signal?.throwIfAborted();
  const response = await fetch(url, {
    method, credentials: 'include', cache: 'no-store', signal,
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken,
      'X-Requested-With': 'XMLHttpRequest', ...(revision === undefined ? {} : { 'If-Match': `"${revision}"` }) },
    body: JSON.stringify(body),
  });
  const result = await response.json().catch(() => null) as T | { error?: string } | null;
  if (!response.ok) throw new Error((result && typeof result === 'object' && 'error' in result && result.error) || 'The ILR record could not be saved.');
  return result as T;
}

export function createLearnerEpisode(learnerId: string, input: {
  collection_year: string; learning_start_date: string; history_basis: 'no_prior_return_confirmed';
  history_note: string; idempotency_key: string; actual_commencement_confirmed: true;
}) {
  return write<LearnerEpisode>(episodesUrl(learnerId), 'POST', input);
}

export function saveLearnerAim(learnerId: string, episodeId: string, aim: LearnerAim,
  changes: Record<string, unknown>, reason: string) {
  return write<{ aim: LearnerAim }>(`${episodeUrl(learnerId, episodeId)}aims/${aim.id}/`,
    'PATCH', { changes, reason }, aim.revision);
}

export function addLearnerComponent(learnerId: string, episodeId: string,
  fields: Record<string, unknown>, reason: string) {
  return write<{ aim: LearnerAim }>(`${episodeUrl(learnerId, episodeId)}aims/`,
    'POST', { fields, reason });
}

export function removeLearnerComponent(learnerId: string, episodeId: string, aim: LearnerAim, reason: string) {
  return write<{ removed_aim_id: string }>(`${episodeUrl(learnerId, episodeId)}aims/${aim.id}/`,
    'DELETE', { reason }, aim.revision);
}

export function mutateAimChild(learnerId: string, aim: LearnerAim, kind: AimChildKind,
  operation: 'add' | 'edit' | 'delete', fields: Record<string, unknown> | null,
  reason: string, recordId?: string) {
  const base = `${episodeUrl(learnerId, aim.episode_id)}aims/${aim.id}/children/${kind}/`;
  return write<{ aim: LearnerAim }>(recordId ? `${base}${recordId}/` : base,
    operation === 'add' ? 'POST' : operation === 'edit' ? 'PATCH' : 'DELETE',
    operation === 'delete' ? { reason } : { fields, reason }, aim.revision);
}

const reconciliationUrl = (learnerId: string, aim: LearnerAim) =>
  `${episodeUrl(learnerId, aim.episode_id)}aims/${aim.id}/reconciliation/`;

export function fetchReconciliation(learnerId: string, aim: LearnerAim) {
  return readLearnerJson<ReconciliationPreview>(reconciliationUrl(learnerId, aim));
}

export function applyReconciliation(learnerId: string, aim: LearnerAim, preview: ReconciliationPreview,
  codes: string[], reason: string, requestKey: string) {
  return write<{ aim: LearnerAim }>(reconciliationUrl(learnerId, aim), 'POST', {
    review_hash: preview.review_hash, codes, reason, request_key: requestKey,
  }, preview.aim_revision);
}

export function saveAdminIdentity(learnerId: string, episode: LearnerEpisode, changes: object) {
  return write(episodesUrl(learnerId), 'POST', { identity: changes, episode_id: episode.id }, episode.revision);
}
