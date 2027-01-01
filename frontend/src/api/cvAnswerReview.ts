import { prefetchAssessmentSecurity } from '@/features/programme-suitability/api';
import type { WizardDraft } from '@/pages/users/types';

export interface CvAnswerFeedback {
  level: 'error' | 'warning';
  message: string;
}

export interface CvAnswerReview {
  feedback: Record<string, CvAnswerFeedback>;
  aiUnavailable: boolean;
  reviewToken?: string;
  reviewTokens?: Record<string, string>;
}

export async function checkCvAnswers(
  kind: 'apprenticeship' | 'commercial', learnerId: string,
  draft: Pick<WizardDraft, 'cvJob' | 'custom'>, layoutVersion: number | null, layoutToken: string | null,
  options: { fieldKey?: string; reviewTokens?: Record<string, string> } = {},
): Promise<CvAnswerReview> {
  const { csrfToken } = await prefetchAssessmentSecurity();
  const response = await fetch(`/enrolment_api/wizard/${kind}/${encodeURIComponent(learnerId)}/cv-answers-check/`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken, 'X-Requested-With': 'XMLHttpRequest' },
    body: JSON.stringify({ cvJob: draft.cvJob, custom: draft.custom ?? {}, layoutVersion, layoutToken, ...options }),
  });
  const data = await response.json().catch(() => null);
  if (!response.ok || !data?.feedback) {
    throw new Error(data?.error || 'The CV answers could not be checked. Please try again.');
  }
  return data;
}
