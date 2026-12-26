import { canPreviewIlrStep } from '@/lib/localIlrPreview';

export function shouldRedirectLearnerWizardStep({
  ready,
  currentIndex,
  reachable,
  stepSlug,
  submitted = false,
}: {
  ready: boolean;
  currentIndex: number;
  reachable: number;
  stepSlug?: string;
  submitted?: boolean;
}): boolean {
  // Once the enrolment has been handed in, every published step remains part
  // of the learner's record. Fresh prerequisite checks must not hide it.
  if (submitted) return false;
  return ready && currentIndex > reachable && !canPreviewIlrStep(stepSlug);
}
