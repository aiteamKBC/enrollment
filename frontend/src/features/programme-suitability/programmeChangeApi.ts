import { request } from './api';
import { clearAllCachedResources } from '@/api/cachedRequest';
import type { AssessmentState, ProgrammeId } from './types';

export interface ProgrammeChangePreview {
  allowed: boolean; reasons: string[]; message: string; revision: number; token: string;
  currentProgramme: ProgrammeId; recommendedProgramme: ProgrammeId | null;
  assessmentSubmittedAt: string | null; requiresReview: string[];
  options: { id: ProgrammeId; name: string; level: number; available: boolean;
    cohort: { id: string; name: string } | null; targetIntake: string | null; cohortPending: boolean }[];
}
export const getProgrammeChange = (id: string) => request<ProgrammeChangePreview>(`/enrolment_api/programme-suitability/apprenticeship/${id}/programme-change/`);
export async function changeProgramme(id: string, preview: ProgrammeChangePreview, selected: ProgrammeId, requestId: string, alternativeSelectionReason?: string) {
  const result = await request<{ assessment: AssessmentState; changed: boolean; message: string }>(`/enrolment_api/programme-suitability/apprenticeship/${id}/programme-change/`, {
    revision: preview.revision, currentProgramme: preview.currentProgramme, selectedProgramme: selected,
    acknowledged: true, token: preview.token, requestId, ...(alternativeSelectionReason ? { alternativeSelectionReason } : {}),
  });
  clearAllCachedResources();
  return result;
}
export function reloadProgrammeWizard(step = 'programme-suitability') {
  // A fresh document also tears down old draft save queues and in-flight views.
  // Server generation validation rejects any stale request from another tab.
  clearAllCachedResources();
  window.location.assign(`/learner/onboarding/${encodeURIComponent(step)}`);
}
