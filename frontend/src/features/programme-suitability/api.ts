import type { LearnerKind } from '@/api/extendedIlr';
import type { AssessmentChanges, AssessmentState, Configuration, Pathway, ProgrammeId, Responses, Result } from './types';
import { createCachedResource, invalidateCachedResource, onCachedResourceScopeChange } from '@/api/cachedRequest';
import { invalidateWizardCacheById } from '@/api/extendedIlr';
import { invalidateLearnerDetailCache } from '@/api/learnerDetail';
import { fieldValidationError } from '@/api/fieldValidation';
import type { YourModulesData } from './your-modules/model';

const BASE = '/enrolment_api/programme-suitability';

export interface CohortReview {
  reason?: string;
  status: 'none' | 'pending' | 'reviewed';
  current?: { cohortId: string; cohortName: string };
  previous?: { cohortId: string; cohortName: string };
  skillsRadarReviewed?: boolean;
  yourModulesReviewed?: boolean;
}

const cohortReviews = createCachedResource<CohortReview>('wizard-cohort-review', learnerId =>
  request<CohortReview>(`${BASE}/apprenticeship/${learnerId}/cohort-curriculum-review/`));
const yourModules = createCachedResource<YourModulesData>('wizard-your-modules', key => {
  const [kind, id] = JSON.parse(key) as [LearnerKind, string];
  return request<YourModulesData>(`${BASE}/${kind}/${id}/your-modules/`);
});
const moduleKeys = new Map<string, Set<string>>();
let sessionVersion = 0;
onCachedResourceScopeChange(() => {
  sessionVersion += 1;
  moduleKeys.clear();
});
function checkSession(version: number) {
  if (version !== sessionVersion) throw new DOMException('The assessment session changed.', 'AbortError');
}
const moduleKey = (kind: LearnerKind, id: string, dependency = '') => {
  const key = JSON.stringify([kind, id, dependency]);
  const learner = `${kind}/${id}`;
  const known = moduleKeys.get(learner) ?? new Set<string>();
  known.add(key);
  moduleKeys.set(learner, known);
  return key;
};
export const getCohortReview = (learnerId: string, revalidate = false) =>
  cohortReviews.read(learnerId, { revalidate });
export const peekCohortReview = (learnerId: string) => cohortReviews.peek(learnerId);
export const getYourModules = (kind: LearnerKind, id: string, dependency = '', revalidate = false) =>
  yourModules.read(moduleKey(kind, id, dependency), { revalidate });
export const peekYourModules = (kind: LearnerKind, id: string, dependency = '') =>
  yourModules.peek(moduleKey(kind, id, dependency), 5 * 60_000);
export const hasFreshYourModules = (kind: LearnerKind, id: string, dependency = '') =>
  Boolean(yourModules.peek(moduleKey(kind, id, dependency)));
export function invalidateYourModules(kind?: LearnerKind, id?: string) {
  if (kind && id) {
    const learner = `${kind}/${id}`;
    for (const key of moduleKeys.get(learner) ?? []) yourModules.invalidate(key);
    moduleKeys.delete(learner);
  }
  else { yourModules.invalidate(); moduleKeys.clear(); }
}
export function invalidateWizardLearningReads(kind?: LearnerKind, id?: string) {
  invalidateYourModules(kind, id);
  if (id) cohortReviews.invalidate(id);
  else cohortReviews.invalidate();
}
export async function acknowledgeCohortReview(learnerId: string, step: 'skillsRadar' | 'yourModules', cohortId: string) {
  const version = sessionVersion;
  const result = await request<CohortReview>(`${BASE}/apprenticeship/${learnerId}/cohort-curriculum-review/`, { step, cohortId });
  checkSession(version);
  assessments.invalidate();
  invalidateWizardLearningReads('apprenticeship', learnerId);
  cohortReviews.prime(learnerId, result);
  window.dispatchEvent(new CustomEvent('programme-curriculum-reviewed', { detail: learnerId }));
  return result;
}

const csrf = createCachedResource<{ csrfToken: string }>('suitability-csrf', async () => {
  const response = await fetch('/learner_api/enrollment-csrf/', { credentials: 'include' });
  if (!response.ok) throw new Error('Could not initialise the secure assessment request. Please retry.');
  return response.json();
});

export function prefetchAssessmentSecurity() { return csrf.read('current'); }

export async function request<T>(url: string, data?: unknown, retryCsrf = true): Promise<T> {
  const version = sessionVersion;
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (data !== undefined) {
    headers['X-CSRFToken'] = (await csrf.read('current')).csrfToken;
    checkSession(version);
  }
  const wizardRead = data === undefined && /^\/enrolment_api\/(?:programme-suitability|skills-radar)\/(?:apprenticeship|commercial)\/\d+\//.test(url);
  const signal = wizardRead ? AbortSignal.timeout(20_000) : undefined;
  let response: Response;
  let text: string;
  try {
    response = await fetch(url, { credentials: 'include', cache: 'no-store', headers, ...(signal ? { signal } : {}),
      ...(data !== undefined ? { method: url.endsWith('/preview/') ? 'POST' : 'PUT', body: JSON.stringify(data) } : {}) });
    text = await response.text();
  } catch (failure) {
    if (signal?.aborted) throw new Error('This enrolment request took too long. Please retry.');
    throw failure;
  }
  checkSession(version);
  let payload;
  try { payload = JSON.parse(text); } catch { payload = null; }
  const rejectedCsrf = response.status === 403 && /csrf|origin checking failed/i.test(text);
  if (rejectedCsrf && data !== undefined && retryCsrf) {
    csrf.invalidate();
    return request<T>(url, data, false);
  }
  if (!response.ok) throw Object.assign(fieldValidationError(payload?.error || (rejectedCsrf
    ? 'The security token or page origin was rejected. Retry the request; if it continues, check the development CSRF origin configuration.'
    : response.status === 401 ? 'Your session has expired. Sign in again to continue your assessment.'
    : `The assessment request failed (${response.status}). Please retry.`), payload), { status: response.status });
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
export const getAssessment = (kind: LearnerKind, learnerId: string, version?: number | null, force = false) =>
  assessments.read(cacheKey(kind, learnerId, version), { force });
export const peekAssessment = (kind: LearnerKind, learnerId: string, version?: number | null) => assessments.peek(cacheKey(kind, learnerId, version));
export const primeAssessment = (kind: LearnerKind, learnerId: string, version: number | null | undefined, state: AssessmentState) =>
  assessments.prime(cacheKey(kind, learnerId, version), state);
export async function saveAssessment(kind: LearnerKind, learnerId: string, state: AssessmentState,
  changes: AssessmentChanges) {
  const version = sessionVersion;
  const saved = await request<AssessmentState>(`${BASE}/${kind}/${learnerId}/`, { revision: state.revision,
    configurationVersion: state.configurationVersion, pathway: state.pathway, responses: state.responses,
    selectedProgramme: state.selectedProgramme, ...changes });
  checkSession(version);
  assessments.invalidate();
  invalidateWizardLearningReads(kind, learnerId);
  if ((changes.action === 'select' || changes.action === 'continue') && saved.selectionStatus === 'SELECTION_CONFIRMED') {
    invalidateCachedResource('skills-radar-module-impact', `${kind}/${learnerId}`);
    invalidateCachedResource('skills-radar-catalogue', `${kind}/${learnerId}`);
    invalidateCachedResource('programme-modules', `${kind}/${learnerId}`);
    invalidateWizardCacheById(learnerId);
    invalidateLearnerDetailCache();
  }
  return saved;
}
export const saveReview = (kind: LearnerKind, learnerId: string, revision: number, status: string,
  recommendedProgramme: ProgrammeId | '', reason: string) =>
  request<AssessmentState>(`${BASE}/${kind}/${learnerId}/review/`, { revision, status, recommendedProgramme, reason });
