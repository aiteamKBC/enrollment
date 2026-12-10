import type { WizardDraft } from '../types';

// These steps must be reviewed again following the existing controlled change.
// This is display metadata, never an input to academic or submission validation.
const programmeDependent = new Set(['programme-suitability', 'ilr', 'cv-job', 'skills-radar', 'your-modules']);

export function hasStepConfirmation(draft: WizardDraft, slug: string): boolean {
  const receipt = draft.wizardStepProgress?.[slug];
  return Boolean(receipt?.completedAt && (!programmeDependent.has(slug) ||
    (receipt.programmeChangeRevision ?? null) === (draft.programmeChangeRevision ?? null)));
}
