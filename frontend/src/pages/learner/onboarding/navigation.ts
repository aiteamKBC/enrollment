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
  if (submitted && (stepSlug === 'inclusion' || stepSlug === 'next-steps')) return false;
  return ready && currentIndex > reachable && !canPreviewIlrStep(stepSlug);
}
