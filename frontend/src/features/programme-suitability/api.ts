import type { LearnerKind } from '@/api/extendedIlr';
import type { AssessmentChanges, AssessmentState, Configuration, Pathway, ProgrammeId, Responses, Result } from './types';
import { createCachedResource, currentCacheAccountGeneration, staleCacheResponse, type CacheGeneration } from '@/api/cachedRequest';
import { invalidateWizardCacheById } from '@/api/extendedIlr';
import { invalidateLearnerDetailCache } from '@/api/learnerDetail';

const BASE = '/enrolment_api/programme-suitability';

export interface CohortReview {
  status: 'none' | 'pending' | 'reviewed';
  current?: { cohortId: string; cohortName: string };
  previous?: { cohortId: string; cohortName: string };
  skillsRadarReviewed?: boolean;
  yourModulesReviewed?: boolean;
}

export const getCohortReview = (learnerId: string) =>
  request<CohortReview>(`${BASE}/apprenticeship/${learnerId}/cohort-curriculum-review/`);
export const acknowledgeCohortReview = (learnerId: string, step: 'skillsRadar' | 'yourModules', cohortId: string) =>
  request<CohortReview>(`${BASE}/apprenticeship/${learnerId}/cohort-curriculum-review/`, { step, cohortId });

const csrf = createCachedResource<{ csrfToken: string }>('suitability-csrf', async () => {
  const response = await fetch('/learner_api/enrollment-csrf/', { credentials: 'include' });
  if (!response.ok) throw new Error('Could not initialise the secure assessment request. Please retry.');
  return response.json();
});

export function prefetchAssessmentSecurity() { return csrf.read('current'); }

export async function request<T>(url: string, data?: unknown, retryCsrf = true): Promise<T> {
  const account = currentCacheAccountGeneration();
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (data !== undefined) {
    headers['X-CSRFToken'] = (await csrf.read('current')).csrfToken;
  }
  if (account !== currentCacheAccountGeneration()) throw staleCacheResponse();
  const response = await fetch(url, { credentials: 'include', cache: 'no-store', headers,
    ...(data !== undefined ? { method: url.endsWith('/preview/') ? 'POST' : 'PUT', body: JSON.stringify(data) } : {}) });
  const text = await response.text();
  if (account !== currentCacheAccountGeneration()) throw staleCacheResponse();
  let payload;
  try { payload = JSON.parse(text); } catch { payload = null; }
  const rejectedCsrf = response.status === 403 && /csrf|origin checking failed/i.test(text);
  if (rejectedCsrf && data !== undefined && retryCsrf) {
    csrf.invalidate();
    return request<T>(url, data, false);
  }
  if (!response.ok) throw Object.assign(new Error(payload?.error || (rejectedCsrf
    ? 'The security token or page origin was rejected. Retry the request; if it continues, check the development CSRF origin configuration.'
    : response.status === 401 ? 'Your session has expired. Sign in again to continue your assessment.'
    : `The assessment request failed (${response.status}). Please retry.`)), { status: response.status });
  if (!payload || typeof payload !== 'object') throw new Error('The server returned an invalid assessment response. Please retry.');
  return payload as T;
}

export const fetchDefaults = () => request<{ configuration: Configuration }>(`${BASE}/defaults/`);
export const previewAssessment = (configuration: Configuration, pathway: Pathway, responses: Responses) =>
  request<Result>(`${BASE}/preview/`, { configuration, pathway, responses });
const assessments = createCachedResource<AssessmentState>('programme-suitability', (key) => {
  const [kind, id] = JSON.parse(key) as string[];
  return request<AssessmentState>(`${BASE}/${kind}/${id}/`);
});
const cacheKey = (kind: LearnerKind, learnerId: string, version?: number | null) => JSON.stringify([kind, learnerId, version ?? 'current']);
const responseGenerations = new WeakMap<AssessmentState, { generation: CacheGeneration; kind: LearnerKind; learnerId: string }>();
export const getAssessment = async (kind: LearnerKind, learnerId: string, version?: number | null, force = false) => {
  const account = currentCacheAccountGeneration();
  const key = cacheKey(kind, learnerId, version);
  const pending = assessments.read(key, { force });
  const generation = assessments.capture(key);
  const saved = await pending;
  if (account !== currentCacheAccountGeneration()) throw staleCacheResponse();
  responseGenerations.set(saved, { generation, kind, learnerId });
  return saved;
};
export const peekAssessment = (kind: LearnerKind, learnerId: string, version?: number | null) => assessments.peek(cacheKey(kind, learnerId, version));
export const primeAssessment = (kind: LearnerKind, learnerId: string, version: number | null | undefined, state: AssessmentState) => {
  const origin = responseGenerations.get(state);
  const key = cacheKey(kind, learnerId, version);
  if (!origin || origin.kind !== kind || origin.learnerId !== learnerId || !assessments.prime(key, state, origin.generation)) return false;
  responseGenerations.set(state, { generation: assessments.capture(key), kind, learnerId });
  return true;
};
export async function saveAssessment(kind: LearnerKind, learnerId: string, state: AssessmentState,
  changes: AssessmentChanges) {
  const account = currentCacheAccountGeneration();
  assessments.invalidate();
  const generation = assessments.capture();
  const saved = await request<AssessmentState>(`${BASE}/${kind}/${learnerId}/`, { revision: state.revision,
    configurationVersion: state.configurationVersion, pathway: state.pathway, responses: state.responses,
    selectedProgramme: state.selectedProgramme, ...changes });
  if (account !== currentCacheAccountGeneration()) throw staleCacheResponse();
  if (generation.current()) {
    assessments.invalidate();
    responseGenerations.set(saved, { generation: assessments.capture(), kind, learnerId });
    if ((changes.action === 'select' || changes.action === 'continue') && saved.selectionStatus === 'SELECTION_CONFIRMED') {
      invalidateWizardCacheById(learnerId);
      invalidateLearnerDetailCache();
    }
  } else {
    assessments.invalidate();
    invalidateWizardCacheById(learnerId);
    invalidateLearnerDetailCache();
    throw staleCacheResponse();
  }
  return saved;
}
export const saveReview = async (kind: LearnerKind, learnerId: string, revision: number, status: string,
  recommendedProgramme: ProgrammeId | '', reason: string) => {
  const account = currentCacheAccountGeneration();
  assessments.invalidate();
  const generation = assessments.capture();
  const saved = await request<AssessmentState>(`${BASE}/${kind}/${learnerId}/review/`, { revision, status, recommendedProgramme, reason });
  if (account !== currentCacheAccountGeneration()) throw staleCacheResponse();
  if (generation.current()) {
    assessments.invalidate();
    responseGenerations.set(saved, { generation: assessments.capture(), kind, learnerId });
  } else {
    assessments.invalidate();
    throw staleCacheResponse();
  }
  return saved;
};
