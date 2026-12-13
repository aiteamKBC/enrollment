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
}

export interface LearnerEpisode {
  id: string; learner_id: number; catalogue_programme_id: string; confirmed_cohort_id: string;
  template_version_id: string; template_version_number?: number;
  template_version_published_at?: string; collection_year: string; learning_start_date: string;
  episode_number: number; status: string; revision: number; aims: LearnerAim[];
  history: { event_type: string; actor: string; reason: string; occurred_at: string;
    episode_revision: number; aim_revision: number | null }[];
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

export function fetchLearnerEpisodes(learnerId: string, signal?: AbortSignal) {
  return readLearnerJson<{ episodes: LearnerEpisode[] }>(episodesUrl(learnerId), { signal });
}

async function write<T>(url: string, method: 'POST' | 'PATCH' | 'DELETE', body: object, revision?: number): Promise<T> {
  const csrfToken = (await prefetchAssessmentSecurity()).csrfToken;
  const response = await fetch(url, {
    method, credentials: 'include', cache: 'no-store',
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
