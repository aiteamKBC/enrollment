import { readLearnerJson } from '@/api/learnerRead';
import { prefetchAssessmentSecurity } from '@/features/programme-suitability/api';
import type { CorrectionChange } from './ReportingCorrectionEditor';

export interface ReportingProfile {
  id: string; provider_id: string; provider_ukprn?: number | null; provider_name?: string;
  learner_id: number; collection_year: string;
  reference: string; revision: number; history_state: string; source_digest: string;
  identity_verification?: { verified: boolean; verification_date: string | null; details: string;
    changed_by: string | null; changed_at: string | null };
  can_edit_identity_verification?: boolean;
  prev_ukprn?: number | null; pm_ukprn?: number | null; previous_year_reference?: string | null;
  fam_records: { id: string; type: string; code: string; state: string; source: string; evidence: string }[];
  provider_monitoring: { id: string; occurrence: string; value: string; state: string; source: string; evidence: string }[];
  candidate: { id: string; number: number; sha256: string; created_at: string } | null;
  revisions?: { id: string; number: number; sha256: string; origin: string; reason: string;
    created_by: string; created_at: string }[];
  audit_events?: { id: string; event_type: string; actor: string; reason: string; occurred_at: string }[];
  effective_snapshot: Record<string, unknown> | null;
  open_draft: { id: string; revision: number; reason?: string; snapshot: Record<string, unknown>;
    before_snapshot: Record<string, unknown> } | null;
}

export interface SourcePreview {
  draft_id: string; draft_revision: number; source_digest: string; previous_source_digest: string;
  proposals: { field: string; current: unknown; source: unknown; changed: boolean }[];
}

export interface QaState {
  status: string; can_review: boolean; government_submission_ready: false;
  human_qa_required?: boolean; diagnostic_export_eligible?: boolean;
  diagnostic_export_blockers?: string[];
  candidate: { id: string; number: number; sha256: string } | null;
  validation: { counts: Record<string, number>; ready_for_qa: boolean; rule_release: string;
    issues: { severity: string; code: string; message: string; path: string;
      official_rule: string | null; episode_id: string | null; aim_id: string | null;
      aim_label?: string | null; record_id: string | null }[] } | null;
  qa: { decision: string; reviewer: string; at: string; reason: string } | null;
}

export interface DiagnosticStatus extends QaState {
  can_generate: boolean;
  diagnostic_xml: { artifact_sha256: string; candidate_id: string;
    event_id: string; filename: string | null; generated_at: string; current_candidate: boolean } | null;
}

export interface DiagnosticArtifact {
  xml: string; artifact_sha256: string; xsd_sha256: string; filename: string;
  candidate_id: string; candidate_number: number; snapshot_sha256: string;
  collection_year: string; event_id: string; diagnostic_only: true;
  government_submission_ready: false;
}

const url = (learnerId: string, year: string) =>
  `/enrolment_api/learners/${encodeURIComponent(learnerId)}/ilr/reporting-profile/${encodeURIComponent(year)}/`;

export function fetchReportingProfile(learnerId: string, year: string, signal?: AbortSignal) {
  return readLearnerJson<{ profile: ReportingProfile | null }>(url(learnerId, year), { signal });
}

export function fetchReportingProviders(signal?: AbortSignal) {
  return readLearnerJson<{ providers: { id: string; ukprn: number | null; legal_name: string; status: string }[] }>(
    '/enrolment_api/ilr/providers/', { signal });
}

async function write<T>(target: string, method: 'POST' | 'PATCH' | 'PUT', body: object, revision?: number): Promise<T> {
  const csrfToken = (await prefetchAssessmentSecurity()).csrfToken;
  const response = await fetch(target, { method, credentials: 'include', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken,
      'X-Requested-With': 'XMLHttpRequest', ...(revision === undefined ? {} : { 'If-Match': `"${revision}"` }) },
    body: JSON.stringify(body) });
  const result = await response.json().catch(() => null) as T | { error?: string } | null;
  if (!response.ok) throw new Error((result && typeof result === 'object' && 'error' in result && result.error) || 'Reporting changes could not be saved.');
  return result as T;
}

export function saveReportingAdmin(learnerId: string, year: string, profile: ReportingProfile,
  kind: 'fam' | 'monitoring', recordId: string | null, values: object, reason: string) {
  return write<{ id: string; revision: number }>(`${url(learnerId, year)}admin/${kind}/${recordId || 'new'}/`,
    'PUT', { values, reason }, profile.revision);
}

export function saveIdentityVerification(learnerId: string, year: string,
  values: { verified: boolean; verification_date: string | null; details: string }, reason: string) {
  return write<{ identity_verification: NonNullable<ReportingProfile['identity_verification']> }>(
    `${url(learnerId, year)}identity-verification/`, 'PUT', { values, reason });
}

export function createReportingProfile(learnerId: string, year: string, providerId: string,
  reportingDate: string, reason: string) {
  return write<ReportingProfile>(url(learnerId, year), 'POST', {
    provider_id: providerId, reporting_date: reportingDate, reason,
    request_key: crypto.randomUUID(),
  });
}

export function openReportingCorrection(learnerId: string, year: string, profile: ReportingProfile, reason: string) {
  return write<{ draft_id: string; revision: number; source_digest: string; snapshot: Record<string, unknown> }>(
    `${url(learnerId, year)}corrections/`, 'POST',
    { request_key: crypto.randomUUID(), candidate_id: profile.candidate?.id || null, reason });
}

export function saveReportingCorrection(learnerId: string, year: string, draftId: string,
  draftRevision: number, change: CorrectionChange, reason: string) {
  return write<{ draft_id: string; revision: number; source_digest: string; snapshot: Record<string, unknown> }>(
    `${url(learnerId, year)}corrections/${draftId}/`, 'PATCH', { change, reason }, draftRevision);
}

export function sealReportingCorrection(learnerId: string, year: string, profile: ReportingProfile,
  draftId: string, draftRevision: number, reason: string) {
  return write<{ candidate: NonNullable<ReportingProfile['candidate']> }>(
    `${url(learnerId, year)}corrections/${draftId}/seal/`, 'POST',
    { request_key: crypto.randomUUID(), candidate_id: profile.candidate?.id || null,
      source_digest: profile.source_digest, reason }, draftRevision);
}

export function fetchReportingSources(learnerId: string, year: string, draftId: string) {
  return readLearnerJson<SourcePreview>(`${url(learnerId, year)}corrections/${draftId}/sources/`);
}

export interface ReportingBatchPreview {
  items: { episode_id: string; aim_id: string; decision: 'include' | 'exclude';
    decision_scope?: 'aim' | 'episode' | 'learner' | null }[];
  blocked: boolean;
  collection_year?: string;
  learner_intent?: 'default' | 'force' | 'exclude';
  force_collection_year?: string | null;
}

export function fetchReportingBatchPreview(learnerId: string, year: string) {
  return readLearnerJson<ReportingBatchPreview>(`${url(learnerId, year)}batch-decisions/`);
}

export function saveReportingBatchDecision(learnerId: string, year: string,
  decision: 'include' | 'exclude' | 'force', reason: string) {
  return write<{ id: string; decision: string }>(`${url(learnerId, year)}batch-decisions/`, 'POST', {
    request_key: crypto.randomUUID(), episode_id: null, aim_id: null, decision, reason,
  });
}

export function fetchReportingUlnSource(learnerId: string) {
  return readLearnerJson<{ draft: { plr?: { uln?: string; records?: unknown[]; loadError?: string } } | null;
    meta: { canEditUln?: boolean } }>(`/enrolment_api/extended-ilr/apprenticeship/${encodeURIComponent(learnerId)}/`);
}

export async function saveReportingUlnSource(learnerId: string, expected: string, value: string) {
  const source = await fetchReportingUlnSource(learnerId);
  if (!source.meta?.canEditUln) throw new Error('Enrolment Admin access is required to edit the ULN.');
  const plr = source.draft?.plr;
  if (!plr || plr.loadError || !Array.isArray(plr.records)) throw new Error('The authoritative PLR is unavailable. No ULN was changed.');
  if ((plr.uln || '') !== expected) throw new Error('The source ULN has changed. Reload and review it before saving.');
  return write(`/enrolment_api/extended-ilr/apprenticeship/${encodeURIComponent(learnerId)}/`, 'PUT', {
    draft: { plr: { ...plr, uln: value, records: plr.records.filter(record =>
      typeof record === 'object' && record !== null &&
      (record as { recordType?: string }).recordType !== 'Imported') } },
    ulnUpdate: { value, expected },
  });
}

export function reconcileReportingSources(learnerId: string, year: string, draftId: string,
  draftRevision: number, preview: SourcePreview, decisions: Record<string, string>, reason: string) {
  return write<{ draft_id: string; revision: number; source_digest: string; snapshot: Record<string, unknown> }>(
    `${url(learnerId, year)}corrections/${draftId}/sources/`, 'POST',
    { source_digest: preview.source_digest, decisions, reason }, draftRevision);
}

export function fetchQaState(learnerId: string, year: string) {
  return readLearnerJson<QaState>(`${url(learnerId, year)}validation/`);
}

export function runReportingValidation(learnerId: string, year: string) {
  return write<QaState>(`${url(learnerId, year)}validation/`, 'POST', {});
}

export function submitQaDecision(learnerId: string, year: string, candidate: NonNullable<QaState['candidate']>,
  decision: 'verified' | 'rejected', reason: string) {
  return write<{ status: string }>(`${url(learnerId, year)}qa-decision/`, 'POST', {
    candidate_id: candidate.id, candidate_sha256: candidate.sha256,
    decision, reason, request_key: crypto.randomUUID(),
  });
}

export function fetchDiagnosticStatus(learnerId: string, year: string) {
  return readLearnerJson<DiagnosticStatus>(`${url(learnerId, year)}diagnostic-xml/`);
}

export function generateDiagnosticXml(learnerId: string, year: string,
  candidate: NonNullable<QaState['candidate']>, reason: string) {
  return write<DiagnosticArtifact>(`${url(learnerId, year)}diagnostic-xml/`, 'POST', {
    candidate_id: candidate.id, candidate_sha256: candidate.sha256,
    reason, request_key: crypto.randomUUID(),
  });
}
