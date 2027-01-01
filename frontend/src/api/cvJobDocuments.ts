// ============================================================================
// CV/Job Description documents API client
// The CV, qualification transcript and GCSE evidence, stored in Azure through
// quarantine -> scan -> approved, each with its blob path recorded on the
// learner's enrolment."Wizard_Cv_Job" row (see cv_job_documents.py).
// ============================================================================
import { invalidateWizardCache, type LearnerKind } from './extendedIlr';
import type { PlrRecord } from '@/pages/users/types';
import { prefetchAssessmentSecurity } from '@/features/programme-suitability/api';

export type GcseSubject = 'gcse-english' | 'gcse-maths';
export type CvDocKind = 'cv' | 'transcript' | GcseSubject;

export interface DocumentNames { detectedName: string | null; learnerName: string }
export interface CvNameCheck {
  documentId: string;
  cvNameUnconfirmed: boolean;
  cvNameReview?: DocumentNames & { reviewId: string };
}

export interface GcseResult {
  status: 'accepted' | 'reported' | 'below_grade' | 'wrong_document' | 'review';
  grade?: string;
  level?: number | null;
  subject?: string;
  awardingBody?: string;
  year?: number;
  page?: number;
  method?: 'pdf' | 'ocr' | 'manual' | 'ai';
  reason?: string;
}

export interface CvDocument {
  id: string;
  docKind: CvDocKind;
  filename: string;
  contentType: string;
  sizeBytes: number | null;
  uploadedAt: string | null;
  approved?: boolean;
  gcseResults?: Partial<Record<GcseSubject, GcseResult>>;
  gcseCheckPending?: boolean;
  gcseNameReview?: DocumentNames;
  cvNameUnconfirmed?: boolean;
  cvNameReview?: CvNameCheck['cvNameReview'];
}

const base = (kind: LearnerKind, learnerId: string) => `/enrolment_api/wizard/${kind}/${learnerId}/cv-documents`;

async function send<T>(url: string, init?: Parameters<typeof fetch>[1]): Promise<T> {
  let res: Response;
  try {
    // credentials: 'include' sends the session cookie the enrolment API requires.
    res = await fetch(url, { credentials: 'include', ...init });
  } catch {
    throw new Error('Could not reach the server. Is the backend running on port 8000?');
  }
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    // Backend/proxy failures can return HTML. Never show that private body or
    // replace the useful HTTP status with a JSON parsing exception.
  }
  if (!res.ok) {
    const message = data && typeof data === 'object' && 'error' in data ? data.error : null;
    throw new Error(typeof message === 'string' && message.trim()
      ? message
      : `Request failed (${res.status}). Refresh the page and check your documents before trying again.`);
  }
  if (!data || typeof data !== 'object') {
    throw new Error('The server returned an unexpected response. Refresh the page and check your documents before trying again.');
  }
  return data as T;
}

export async function fetchCvDocuments(kind: LearnerKind, learnerId: string): Promise<CvDocument[]> {
  const data = await send<{ results: CvDocument[] }>(`${base(kind, learnerId)}/`);
  return data.results;
}

export type CvPlrImportStatus = 'ready' | 'empty' | 'unreadable' | 'failed' | 'pending' | 'skipped' | 'locked' | 'name_unconfirmed';
export interface CvPlrImportResult {
  status: CvPlrImportStatus;
  records: PlrRecord[];
  recordsCurrent?: boolean;
  current?: boolean;
  nameCheck?: CvNameCheck;
}

const plrCvBase = (kind: LearnerKind, learnerId: string) =>
  `/enrolment_api/wizard/${kind}/${encodeURIComponent(learnerId)}/plr-cv-import/`;

export async function importCvQualifications(kind: LearnerKind, learnerId: string, fileId?: string) {
  const { csrfToken } = await prefetchAssessmentSecurity();
  const query = fileId ? `?${new URLSearchParams({ document: fileId })}` : '';
  const result = await send<CvPlrImportResult>(
    `${plrCvBase(kind, learnerId)}${query}`,
    { method: 'POST', headers: { 'X-CSRFToken': csrfToken, 'X-Requested-With': 'XMLHttpRequest' } },
  );
  if (result.recordsCurrent || result.records.length) invalidateWizardCache(kind, learnerId);
  return result;
}

export async function confirmPlrCvName(kind: LearnerKind, learnerId: string, fileId: string, reviewId: string) {
  const { csrfToken } = await prefetchAssessmentSecurity();
  const result = await send<CvPlrImportResult>(`${plrCvBase(kind, learnerId)}${fileId}/confirm-name/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken, 'X-Requested-With': 'XMLHttpRequest' },
    body: JSON.stringify({ reviewId }),
  });
  if (result.recordsCurrent || result.records.length) invalidateWizardCache(kind, learnerId);
  return result;
}

/** Multipart, so no Content-Type header: the browser sets the boundary. */
export function uploadCvDocument(kind: LearnerKind, learnerId: string, docKind: CvDocKind, file: File): Promise<CvDocument> {
  const body = new FormData();
  body.append('doc_kind', docKind);
  body.append('file', file, file.name);
  return send<CvDocument>(`${base(kind, learnerId)}/`, { method: 'POST', body });
}

export async function deleteCvDocument(
  kind: LearnerKind, learnerId: string, fileId: string, subject?: GcseSubject,
): Promise<CvDocument | undefined> {
  const query = subject ? `?${new URLSearchParams({ subject })}` : '';
  const response = await send<{ deleted: boolean; document?: CvDocument }>(
    `${base(kind, learnerId)}/${fileId}/${query}`, { method: 'DELETE' },
  );
  return response.document;
}

export async function checkGcseDocument(kind: LearnerKind, learnerId: string, fileId: string): Promise<CvDocument> {
  const { csrfToken } = await prefetchAssessmentSecurity();
  return send<CvDocument>(`${base(kind, learnerId)}/${fileId}/gcse-check/`, {
    method: 'POST',
    headers: { 'X-CSRFToken': csrfToken, 'X-Requested-With': 'XMLHttpRequest' },
  });
}

export async function confirmGcseDocumentName(
  kind: LearnerKind, learnerId: string, fileId: string, grades: Partial<Record<GcseSubject, string>>,
): Promise<CvDocument> {
  const { csrfToken } = await prefetchAssessmentSecurity();
  return send<CvDocument>(`${base(kind, learnerId)}/${fileId}/gcse-confirm-name/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken, 'X-Requested-With': 'XMLHttpRequest' },
    body: JSON.stringify({ grades }),
  });
}

/** A short-lived SAS URL for one stored file. */
export async function getCvDocumentUrl(kind: LearnerKind, learnerId: string, fileId: string): Promise<string> {
  const data = await send<{ url: string }>(`${base(kind, learnerId)}/${fileId}/download/`);
  return data.url;
}
