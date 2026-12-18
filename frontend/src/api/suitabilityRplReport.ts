import type { LearnerKind } from '@/api/learnerDetail';
import type { ProgrammeDateDecision } from '@/api/programmeDates';
import { invalidateWizardLearningReads, prefetchAssessmentSecurity } from '@/features/programme-suitability/api';
import type { YourModulesData, YourModulesProposal, ProposalContext, Offering } from '@/features/programme-suitability/your-modules/model';

export interface RplCalculation {
  contextKey: string;
  originalHours: string | null; reductionHours: string; remainingHours: string | null;
  reductionPercentage: string | null; deliveryHoursDifference: string; projectedDeliveryHours: string | null;
  originalPrice: string | null; epaCost: string | null; trainingCost: string | null;
  suggestedDiscount: string | null; suggestedAdjustedPrice: string | null;
  confirmedDiscount: string | null; adjustedPrice: string | null; financialReason: string;
  draftEstimate?: boolean; draftHoursOverrides?: Record<string, string>;
  deliverySelections: Array<{ moduleId: string; deliveryId: string }>;
  financialReviewedBy?: string | null; financialReviewedAt?: string | null;
}
export interface RplDelivery extends Offering { plannedHours: string | null; durationWeeks: number }

export interface SuitabilityRplSkill {
  id: string;
  code: string;
  kind: string;
  description: string;
  level: string;
  score: number | null;
  moduleKey: string;
}

export interface SuitabilityRplSkillSummary {
  label: string;
  score: number | null;
  answered: number;
  total: number;
}

export interface SuitabilityRplTrainingModule {
  moduleId: string;
  title: string;
  plannedHours: number | string | null;
  ksbCodes: string[];
  durationWeeks?: number | null;
  revisionId?: string;
  deliveryId?: string;
  start?: string; end?: string;
}

export interface SuitabilityRplEvidence {
  learner: {
    id: string;
    name: string;
    reference: string;
    employer: string;
    jobTitle: string;
    responsibilities: string[];
  };
  programme: { id: string; name: string; level: string; startDate: string };
  programmeUnderstanding: Array<{ question: string; answer: string }>;
  programmeSuitability: {
    status: string;
    pathway?: string;
    selectedProgramme?: string;
    recommendedProgramme?: string;
    selectedProgrammeSpecification?: {
      id?: string;
      title?: string;
      summary?: string;
      description?: string;
      pathway?: string;
      level?: number;
      responsibilities?: string[];
    };
    outcome?: string;
    responses?: Array<{
      questionId: string;
      group?: string;
      question: string;
      answers: string[];
      selectedOptions?: Array<{ id: string; label: string }>;
      saved?: boolean;
    }>;
  };
  skillsRadar: { status: string; scaleMaximum: number; catalogueVersion: string; cataloguePinned?: boolean; summary?: SuitabilityRplSkillSummary[]; items: SuitabilityRplSkill[] };
  evidence: {
    cv: { status: string; extractionStatus?: string; experience: string; documents: Array<{ id: string; filename: string }> };
    qualifications: { status: string; items: Array<{ label: string; value: string; source?: string }>; documents: Array<{ id: string; filename: string }> };
    plr: { status: 'not_available'; message: string };
  };
  trainingPlan: {
    available: boolean;
    source: 'authoritative_training_plan' | 'programme_structure';
    plannedHours: number | string | null;
    modules: SuitabilityRplTrainingModule[];
    message: string;
    programmeId?: string;
    deliveries?: RplDelivery[];
    homeCohort?: { id: string; name: string };
    pricing?: { originalPrice: string | null; epaCost: string | null; currency: string };
  };
  proposedPlan?: { data: YourModulesData; state: ProposalContext; saved: YourModulesProposal; status?: string; submittedAt?: string } | null;
  limitations: string[];
  capturedAt: string;
}

export interface SuitabilityRplReduction {
  id?: string;
  moduleId: string;
  moduleTitle?: string;
  plannedHours?: number;
  reducedHours: number | '';
  ksbCodes: string[];
  evidence: string;
  assessorComments: string;
}

export interface SuitabilityRplReport {
  id: string;
  planApplicationStatus?: 'applied' | 'not_applied';
  status: 'draft' | 'finalised';
  reportReference: string;
  reportVersion: number;
  revision: number;
  parentReportId?: string | null;
  amendmentReason?: string;
  learnerKind: LearnerKind;
  learnerId: string;
  contextKey: string;
  programmeId: string;
  programmeName: string;
  enrolmentReference: string;
  practicalStartDate: string;
  relevantPriorLearning: boolean | null;
  reductionJustified: boolean | null;
  assessorEvidenceReview: string;
  noReductionReason: string;
  suitabilityOutcome: 'not_assessed' | 'suitable' | 'further_assessment' | 'unsuitable';
  finalSummary: string;
  suitabilityJustification: string;
  suitabilityAiMetadata?: Record<string, unknown>;
  suitabilityReviewed: boolean;
  suitabilityReviewedAt: string | null;
  suitabilityReviewedBy: string;
  rplJustification: string;
  rplAiMetadata?: Record<string, unknown>;
  rplReviewed: boolean;
  rplReviewedAt: string | null;
  rplReviewedBy: string;
  cvExtractionAcknowledged: boolean;
  cvExtractionAcknowledgedBy: string | null;
  cvExtractionAcknowledgedAt: string | null;
  cvEvidenceVersion: { documentId: string; container: string; blobName: string; sha256: string; extractorVersion: string };
  cvExtractionCurrent?: { status: string; errorCode: string; filename: string };
  sourceSnapshot: SuitabilityRplEvidence;
  sourceVersions: Record<string, unknown>;
  sourceSnapshotHash: string;
  trainingHours: { originalHours: number | null; reductionHours: number; remainingHours: number | null };
  assessmentReview?: RplCalculation | null;
  evidenceRefreshHistory?: Array<{ at: string; actor: string; reason: string; previousHash: string }>;
  reductions: SuitabilityRplReduction[];
  createdAt: string;
  updatedAt: string;
  finalisedAt: string | null;
}

export interface SuitabilityRplState {
  report: SuitabilityRplReport | null;
  evidence: SuitabilityRplEvidence;
  sourceVersions: Record<string, unknown>;
  context: { key: string; programmeId: string; programmeName: string; enrolmentReference: string; practicalStartDate: string };
  contextError?: string | null;
  history: Array<{ id: string; reportReference: string; programmeName: string; status: string; reportVersion: number; amendmentReason: string; parentReportId: string | null; finalisedAt: string | null }>;
  aiEnabled: boolean;
}

export interface SuitabilityRplSavePayload {
  confirmReviewedPlan?: boolean;
  revision: number;
  newVersion?: boolean;
  amendmentReason?: string;
  relevantPriorLearning: boolean | null;
  reductionJustified: boolean | null;
  assessorEvidenceReview: string;
  noReductionReason: string;
  suitabilityOutcome: SuitabilityRplReport['suitabilityOutcome'];
  finalSummary: string;
  suitabilityJustification: string;
  suitabilityReviewed: boolean;
  rplJustification: string;
  rplReviewed: boolean;
  cvExtractionAcknowledged?: boolean;
  cvExtractionAcknowledgementReason?: string;
  reductions: SuitabilityRplReduction[];
  finalise: boolean;
  programmeDates?: ProgrammeDateDecision;
  deliverySelections?: Array<{ moduleId: string; deliveryId: string }>;
  financialReduction?: string;
  financialReason?: string;
  financialContext?: string;
  baselineHash?: string;
}

export async function calculateRplReview(kind: LearnerKind, learnerId: string, payload: SuitabilityRplSavePayload & { draftHoursOverrides?: Record<string, string> }) {
  const { csrfToken } = await prefetchAssessmentSecurity();
  return readJson<{ calculation: RplCalculation | null }>(await fetch(`${base(kind, learnerId)}calculations/`, {
    method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
    body: JSON.stringify(payload),
  }));
}

export async function refreshRplEvidence(kind: LearnerKind, learnerId: string, revision: number, reason: string) {
  const { csrfToken } = await prefetchAssessmentSecurity();
  return readJson<{ report: SuitabilityRplReport } & Pick<SuitabilityRplState, 'history' | 'aiEnabled'>>(await fetch(`${base(kind, learnerId)}refresh-evidence/`, {
    method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
    body: JSON.stringify({ revision, reason, resetDecisions: true }),
  }));
}

export type RplAnalysisOutcome =
  | 'no-relevant-prior-learning'
  | 'potential-whole-module-reduction'
  | 'relevant-partial-no-exemption'
  | 'insufficient-evidence';

export interface RplAnalysisModuleRecommendation {
  moduleId: string;
  moduleName: string;
  plannedHours: number | null;
  wholeModuleReductionRecommended: boolean;
  evidenceSufficiency: 'sufficient' | 'partial' | 'insufficient' | 'needs-review';
  supportingEvidence: Array<{ evidenceId: string; detail: string }>;
  authoritativeKsbMappings: Array<{ code: string; description: string; source: string }>;
  missingEvidence: string[];
  explanation: string;
}

export interface RplAnalysisRecommendation {
  overallOutcome: RplAnalysisOutcome;
  reasoning: string;
  modules: RplAnalysisModuleRecommendation[];
  evidenceGaps: string[];
  warnings: string[];
}

export interface RplAnalysisMetadata {
  provider: string;
  model: string;
  generatedAt: string;
  sourceSnapshotHash: string;
  cvEvidenceVersion: { documentId: string; container: string; blobName: string; sha256: string; extractorVersion: string };
  preliminary?: boolean;
  cvExtractionStatus?: string;
  usage?: Record<string, unknown> | null;
  finishReason?: string | null;
}

export interface SuitabilityRplSignatureStatus {
  issueId: string;
  reportId: string;
  reportVersion: number;
  reportRevision: number;
  pdfSha256: string;
  requiredRoles: Array<'admin' | 'learner' | 'employer'>;
  signatures: Record<'admin' | 'learner' | 'employer', {
    signed: boolean;
    name: string;
    signedAt: string | null;
    method: string;
  }>;
  fullySigned: boolean;
  pdfUrl: string;
  signingEnabled: boolean;
  signingStatus: string;
}

export interface SuitabilityRplIssuedDocument {
  issueId: string;
  title: string;
  issuedAt: string | null;
  reportId: string;
  reportVersion: number;
  reportRevision: number;
  pdfSha256: string;
  pdfUrl: string;
  requiredRoles: Array<'admin' | 'learner' | 'employer'>;
  signatures: SuitabilityRplSignatureStatus['signatures'];
  fullySigned: boolean;
  signingEnabled: boolean;
  signingStatus: string;
}

const base = (kind: LearnerKind, learnerId: string) =>
  `/enrolment_api/programme-suitability/${kind}/${learnerId}/suitability-rpl/`;

export class SuitabilityRplRequestError extends Error {
  readonly status: number;
  readonly code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.name = 'SuitabilityRplRequestError';
    this.status = status;
    this.code = code;
  }
}

async function readJson<T>(response: Response): Promise<T> {
  const text = await response.text();
  let data: { error?: string; code?: string } | null = null;
  try { data = JSON.parse(text) as { error?: string; code?: string }; } catch { data = null; }
  if (!response.ok) throw new SuitabilityRplRequestError(data?.error || `The report request failed (${response.status}).`, response.status, data?.code);
  if (!data || typeof data !== 'object') throw new Error('The report service returned an invalid response.');
  return data as T;
}

async function readPdf(response: Response): Promise<Blob> {
  if (!response.ok) {
    const text = await response.text();
    let message = `The report PDF request failed (${response.status}).`;
    try { message = (JSON.parse(text) as { error?: string }).error || message; } catch { /* use status message */ }
    throw new SuitabilityRplRequestError(message, response.status);
  }
  let bytes: Uint8Array<ArrayBuffer>;
  let expectedHash: string | undefined;
  if (response.headers.get('Content-Type')?.includes('application/json')) {
    const data = await response.json();
    if (data?.kind !== 'suitability-rpl-preview-pdf-v1' || typeof data.pdf !== 'string'
      || data.pdf.length > 24 * 1024 * 1024 || !Number.isInteger(data.byteLength)
      || typeof data.sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(data.sha256))
      throw new Error('The report service returned an invalid PDF envelope.');
    try { bytes = Uint8Array.from(atob(data.pdf), char => char.charCodeAt(0)); }
    catch { throw new Error('The report service returned invalid PDF encoding.'); }
    if (bytes.length !== data.byteLength) throw new Error('The report PDF was incomplete. Please retry.');
    expectedHash = data.sha256;
  } else {
    bytes = new Uint8Array(await response.arrayBuffer());
  }
  if (new TextDecoder().decode(bytes.subarray(0, 5)) !== '%PDF-'
    || !new TextDecoder().decode(bytes.subarray(Math.max(0, bytes.length - 2048))).includes('%%EOF'))
    throw new Error(`The report service returned an invalid PDF (HTTP ${response.status}, ${bytes.length} bytes).`);
  if (expectedHash) {
    const hash = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)), n => n.toString(16).padStart(2, '0')).join('');
    if (hash !== expectedHash) throw new Error('The report PDF integrity check failed. Please retry.');
  }
  return new Blob([bytes], { type: 'application/pdf' });
}

export async function fetchSuitabilityRplReport(kind: LearnerKind, learnerId: string, signal?: AbortSignal) {
  return readJson<SuitabilityRplState>(await fetch(base(kind, learnerId), {
    credentials: 'include', cache: 'no-store', signal,
  }));
}

export async function saveSuitabilityRplReport(kind: LearnerKind, learnerId: string, payload: SuitabilityRplSavePayload) {
  const { csrfToken } = await prefetchAssessmentSecurity();
  const result = await readJson<{ report: SuitabilityRplReport } & Pick<SuitabilityRplState, 'history' | 'aiEnabled'>>(await fetch(base(kind, learnerId), {
    method: 'PUT', credentials: 'include', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
    body: JSON.stringify(payload),
  }));
  invalidateWizardLearningReads(kind, learnerId);
  return result;
}

export async function previewSuitabilityRplReport(
  kind: LearnerKind,
  learnerId: string,
  payload: SuitabilityRplSavePayload,
  previewReport?: { id: string; version: number; revision: number; issueId?: string },
) {
  const { csrfToken } = await prefetchAssessmentSecurity();
  return readPdf(await fetch(`${base(kind, learnerId)}preview-pdf/`, {
    method: 'POST', credentials: 'include', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-CSRFToken': csrfToken },
    body: JSON.stringify({ ...payload, previewReport }),
  }));
}

export async function generateSuitabilityRplJustification(
  kind: LearnerKind,
  learnerId: string,
  type: 'suitability' | 'rpl',
) {
  const { csrfToken } = await prefetchAssessmentSecurity();
  return readJson<{ report: SuitabilityRplReport }>(await fetch(`${base(kind, learnerId)}ai/${type}/`, {
    method: 'POST', credentials: 'include', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
    body: '{}',
  }));
}

export async function analyseSuitabilityRplEvidence(kind: LearnerKind, learnerId: string) {
  const { csrfToken } = await prefetchAssessmentSecurity();
  return readJson<{ recommendation: RplAnalysisRecommendation; metadata: RplAnalysisMetadata }>(await fetch(`${base(kind, learnerId)}ai/rpl-analysis/`, {
    method: 'POST', credentials: 'include', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
    body: '{}',
  }));
}

/** A completed SSE event is the only result that may replace a saved draft. */
export async function streamSuitabilityRplAi<T>(
  kind: LearnerKind, learnerId: string, type: 'suitability' | 'rpl' | 'rpl-analysis',
  onDelta: (text: string) => void, signal: AbortSignal,
): Promise<T> {
  const { csrfToken } = await prefetchAssessmentSecurity();
  if (signal.aborted) throw new DOMException('Generation cancelled.', 'AbortError');
  const timeout = AbortSignal.timeout(135_000);
  const combined = AbortSignal.any([signal, timeout]);
  const response = await fetch(`${base(kind, learnerId)}ai/stream/${type}/`, {
    method: 'POST', credentials: 'include', cache: 'no-store', signal: combined,
    headers: { Accept: 'text/event-stream', 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
    body: '{}',
  });
  if (!response.ok) return readJson<T>(response);
  if (!response.body || !response.headers.get('Content-Type')?.includes('text/event-stream'))
    throw new Error('The AI service did not start a streaming response.');
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let completed: T | undefined;
  try {
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      buffer = buffer.replace(/\r\n/g, '\n');
      let boundary = buffer.indexOf('\n\n');
      while (boundary >= 0) {
        if (boundary > 250_000) throw new Error('The AI stream exceeded the safe response limit.');
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const event = frame.match(/^event: ([^\n]+)/m)?.[1];
        const raw = frame.match(/^data: (.*)$/m)?.[1];
        if (event && raw) {
          let data: { text?: string; error?: string } & Partial<T>;
          try { data = JSON.parse(raw); } catch { throw new Error('The AI service returned an invalid stream event.'); }
          if (event === 'delta' && typeof data.text === 'string') onDelta(data.text);
          if (event === 'error') throw new Error(data.error || 'The AI stream failed. No partial draft was saved.');
          if (event === 'complete') completed = data as T;
        }
        boundary = buffer.indexOf('\n\n');
      }
      // Bound only an incomplete frame. A network read may contain many small,
      // valid events; its total size is not the size of an SSE event.
      if (buffer.length > 250_000) throw new Error('The AI stream exceeded the safe response limit.');
      if (done) break;
    }
  } catch (cause) {
    if (timeout.aborted) throw new Error('The AI response timed out. Check the saved report before retrying.');
    throw cause;
  } finally {
    reader.releaseLock();
  }
  if (signal.aborted) throw new DOMException('Generation cancelled.', 'AbortError');
  if (!completed) throw new Error('The AI connection ended before a complete response. Check the saved report before retrying.');
  return completed;
}

export async function issueSuitabilityRplReport(
  kind: LearnerKind,
  learnerId: string,
  payload: { reportId: string; reportVersion: number; reportRevision: number },
) {
  const { csrfToken } = await prefetchAssessmentSecurity();
  const result = await readJson<{ issued: boolean; issueId: string; sha256: string; alreadyIssued: boolean; signingEnabled: boolean }>(await fetch(`${base(kind, learnerId)}issue/`, {
    method: 'POST', credentials: 'include', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
    body: JSON.stringify(payload),
  }));
  invalidateWizardLearningReads(kind, learnerId);
  return result;
}

export async function fetchSuitabilityRplSignatures(
  kind: LearnerKind,
  learnerId: string,
  issueId: string,
) {
  return readJson<{ status: SuitabilityRplSignatureStatus }>(await fetch(
    `${base(kind, learnerId)}issued/${issueId}/signatures/`,
    { credentials: 'include', cache: 'no-store' },
  ));
}

export async function fetchSuitabilityRplIssuedDocuments(kind: LearnerKind, learnerId: string) {
  return readJson<{ documents: SuitabilityRplIssuedDocument[] }>(await fetch(
    `${base(kind, learnerId)}issued/`,
    { credentials: 'include', cache: 'no-store' },
  ));
}

export async function signSuitabilityRplReport(
  kind: LearnerKind,
  learnerId: string,
  issueId: string,
  payload: { role: 'admin' | 'learner' | 'employer'; name: string; signature: string; consent: true; consentText: string },
) {
  const { csrfToken } = await prefetchAssessmentSecurity();
  return readJson<{ status: SuitabilityRplSignatureStatus }>(await fetch(
    `${base(kind, learnerId)}issued/${issueId}/signatures/`,
    {
      method: 'POST', credentials: 'include', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
      body: JSON.stringify(payload),
    },
  ));
}
