import { fetchInitialAssessments, type InitialAssessmentsResponse } from './bksb';
import { createCachedResource } from './cachedRequest';
import type { LearnerKind } from './extendedIlr';

const resource = createCachedResource<InitialAssessmentsResponse>(
  'bksb-saved-initial-assessments',
  (key) => {
    const [kind, learnerId] = key.split('/') as [LearnerKind, string];
    return fetchInitialAssessments(kind, learnerId, { source: 'saved' });
  },
);

export function readSavedInitialAssessments(kind: LearnerKind, learnerId: string) {
  return resource.read(`${kind}/${learnerId}`);
}

export function prefetchSavedInitialAssessments(kind: LearnerKind, learnerId: string) {
  if (!learnerId) return;
  // The wizard can open while this read is pending. A failed preload is retried on the step.
  void readSavedInitialAssessments(kind, learnerId).catch(() => {});
}

export function peekSavedInitialAssessments(kind: LearnerKind, learnerId: string) {
  // Keep the scores available during a longer wizard visit while a fresh read
  // checks for updates. The cache's normal freshness window still applies to read().
  return resource.peek(`${kind}/${learnerId}`, 30 * 60_000);
}

export function invalidateSavedInitialAssessments(kind: LearnerKind, learnerId: string) {
  resource.invalidate(`${kind}/${learnerId}`);
}

export function cacheRefreshedInitialAssessments(
  kind: LearnerKind, learnerId: string, response: InitialAssessmentsResponse,
) {
  if (response.enabled && response.assessments.every((assessment) => !assessment.syncError)) {
    resource.prime(`${kind}/${learnerId}`, response);
  }
}
