/**
 * Wizard completeness rules — required answers must be filled before the
 * enrolment can be submitted. The external Inclusion assessment may be deferred.
 *
 * "Required" here means *everything the learner can actually answer*. Purely
 * conditional follow-ups are skipped when their trigger answer wasn't given
 * (asking a UK national for a work permit is a dead end), and the provider
 * declaration is excluded because staff countersign it later — a learner cannot
 * sign it themselves, so requiring it would make submission impossible.
 *
 * The rules themselves live with each item in layout/registry.ts; which items
 * are asked, and whether each is required, comes from the published layout
 * (the wizard builder). With no layout given, the default layout applies — the
 * wizard exactly as it was before the builder existed.
 *
 * Steps are validated by index into the layout's visible steps (for the
 * default layout, the same order as WIZARD_STEPS).
 */
import { ILR_SIGNATURE_LABEL, INCLUSION_ASSESSMENT_LABEL } from './layout/registry';
import { DEFAULT_LAYOUT, missingForLayoutStep, visibleSteps } from './layout/resolve';
import type { WizardLayout } from './layout/types';
import type { WizardDraft } from '../types';
import type { Review } from '@/features/programme-suitability/types';
import type { YourModulesProposal } from '@/features/programme-suitability/your-modules/model';
import { ASSESSMENT_LABEL } from '@/features/programme-suitability/useSuitability';
import { SUITABILITY_STEP } from '@/features/programme-suitability/wizardStep';

const REVIEW_ON_NEXT = new Set(['introduction', 'before-you-begin', 'plr', 'your-modules', 'contract-of-services', 'initial-assessments']);

/** Use the validated proposal captured at submission for historical progress.
 * The editable draft can later be cleared by a curriculum refresh. */
export function submittedModuleProposal(status: string | null | undefined, review?: Review): YourModulesProposal | null {
  if (!['submitted', 'completed'].includes(String(status || '').toLowerCase()) ||
      !review?.learnerFinishCompleted || !review.yourModulesProposal?.saved?.complete) return null;
  const saved = review.yourModulesProposal.saved;
  return typeof saved.contextKey === 'string' && Array.isArray(saved.selections) ? saved : null;
}

function hasLaterEvidence(slug: string, draft: WizardDraft): boolean {
  const radarAnswered = Object.values(draft.skillsRadar?.assessments ?? {}).some(answer => answer.level != null);
  const afterModules = Object.values(draft.policies?.acknowledged ?? {}).some(Boolean);
  if (slug === 'your-modules') return afterModules;
  if (slug === 'skills-radar') return Boolean(draft.yourModulesProposal?.complete || afterModules);
  if (slug === 'plr') return Boolean(radarAnswered || draft.yourModulesProposal?.complete || afterModules);
  if (slug === 'introduction' || slug === 'before-you-begin') return Boolean(
    draft.personalDetails?.signature || draft.ilrDetails?.signature || draft.cvJob?.highestQualification ||
    radarAnswered || draft.yourModulesProposal?.complete || afterModules);
  return false;
}

function reviewed(slug: string, draft: WizardDraft): boolean {
  if (draft.programmeChangeRevision != null && (slug === 'skills-radar' || slug === 'your-modules'))
    return draft.completedContentSteps?.[slug] === true;
  return draft.completedContentSteps?.[slug] === true || hasLaterEvidence(slug, draft);
}

/** Next and Submit share the same requirements; Inclusion keeps its real completion state. */
export function isStepPassable(stepIndex: number, draft: WizardDraft, layout: WizardLayout = DEFAULT_LAYOUT): boolean {
  return missingForProgression(stepIndex, draft, layout).length === 0;
}

/** Only the external Inclusion response is non-blocking, even if its block was moved. */
export function missingForProgression(stepIndex: number, draft: WizardDraft, layout: WizardLayout = DEFAULT_LAYOUT): string[] {
  const missing = missingForStep(stepIndex, draft, layout);
  const hasInclusion = visibleSteps(layout)[stepIndex]?.items.some(item => item.builtin && item.key === 'block.inclusion');
  return hasInclusion ? missing.filter(label => label !== INCLUSION_ASSESSMENT_LABEL) : missing;
}

/** Content-only steps acquire their completion evidence when Next is pressed. */
export function canCompleteOnNext(stepIndex: number, draft: WizardDraft, layout: WizardLayout = DEFAULT_LAYOUT): boolean {
  const step = visibleSteps(layout)[stepIndex];
  if (!step || !REVIEW_ON_NEXT.has(step.slug) && step.slug !== 'skills-radar' && step.slug !== SUITABILITY_STEP.slug) return false;
  if (step.slug === 'plr' && draft.plr?.loadError) return false;
  if (step.slug === 'your-modules' && draft.yourModulesSelectionRequired && draft.yourModulesProposal?.complete !== true) return false;
  if (step.slug === 'your-modules' && !draft.yourModulesReady) return false;
  if (step.slug === 'skills-radar' && (draft.skillsRadar?.configurationError || (draft.skillsRadar?.programmeKsbIds?.length ?? Object.keys(draft.skillsRadar?.assessments ?? {}).length) > 0)) return false;
  if (step.slug === SUITABILITY_STEP.slug && (layout.programmeSuitability?.enabled || draft.programmeSuitability?.required || draft.programmeModulesCompletion?.required)) return false;
  return missingForLayoutStep(step, draft, layout).length === 0;
}

export { ILR_SIGNATURE_LABEL };

/** One unfilled field, named so the UI can point the learner straight at it. */
export interface MissingField {
  /** Index into the layout's visible steps. */
  stepIndex: number;
  /** Human label, as shown on the form. */
  label: string;
}

/** The ILR Learner Details step's outstanding answers. */
export function ilrDetailsMissing(d: WizardDraft, layout: WizardLayout = DEFAULT_LAYOUT): string[] {
  const step = layout.steps.find((s) => s.slug === 'ilr-details');
  return step ? missingForLayoutStep(step, d, layout) : [];
}

/** Historical incomplete ILRs can be completed; a successfully signed complete ILR is immutable. */
export function signedIlrComplete(draft: WizardDraft, layout: WizardLayout, finalisedAt?: string): boolean {
  return Boolean(finalisedAt) && ilrDetailsMissing(draft, layout).length === 0;
}

/**
 * Unfilled fields for one step, by index into the layout's visible steps.
 * Matched on the step's own items rather than its position, so reordering the
 * steps cannot shift which rules apply to which step. Steps of read-only
 * content needs saved review evidence; empty/default data is not completion.
 */
export function missingForStep(stepIndex: number, draft: WizardDraft, layout: WizardLayout = DEFAULT_LAYOUT): string[] {
  const step = visibleSteps(layout)[stepIndex];
  if (!step) return [];
  if (draft.plr?.loadError && step.items.some((item) => item.key === 'block.plr')) return [draft.plr.loadError];
  const missing = missingForLayoutStep(step, draft, layout);
  if (step.slug === 'your-modules' && draft.yourModulesProgrammeReviewRequired)
    missing.push('Review Your Modules for your new programme');
  if (REVIEW_ON_NEXT.has(step.slug) && !reviewed(step.slug, draft))
    missing.push(`Review ${step.label} and continue`);
  if (step.slug === 'skills-radar' && !reviewed(step.slug, draft) &&
      (draft.skillsRadar?.programmeKsbIds?.length ?? Object.keys(draft.skillsRadar?.assessments ?? {}).length) === 0)
    missing.push('Review Skills Radar and continue');
  if (step.slug === 'next-steps' && draft.completedContentSteps?.[step.slug] !== true)
    missing.push(`Review ${step.label}`);
  if (step.slug === SUITABILITY_STEP.slug && layout.programmeSuitability?.enabled == null &&
      !draft.programmeSuitability?.required && draft.programmeSuitability?.status !== 'SUBMITTED' && !reviewed(step.slug, draft))
    missing.push(`Review ${step.label} and continue`);
  if (step.slug === 'your-modules' && draft.yourModulesSelectionRequired && draft.yourModulesProposal?.complete !== true)
    missing.push('Choose and save the remaining modules and deliveries');
  if (step.slug === SUITABILITY_STEP.slug && draft.programmeModulesCompletion?.required && !draft.programmeModulesCompletion.complete) missing.push('PCP pathway and modules (complete and save your selection)');
  // A version-pinned wizard layout can predate suitability while the separate
  // assessment API still requires it for this learner.
  if (!layout.programmeSuitability?.enabled && !draft.programmeSuitability?.required) return missing;
  if (step.slug === 'cv-job') return missing.filter((label) => label !== 'Previous experience (or N/A)');
  if (step.slug === SUITABILITY_STEP.slug && draft.programmeSuitability?.required !== false && (draft.programmeSuitability?.status !== 'SUBMITTED' || !draft.programmeSuitability.selectionConfirmed)) missing.push(ASSESSMENT_LABEL);
  return missing;
}

export function isStepComplete(stepIndex: number, draft: WizardDraft, layout: WizardLayout = DEFAULT_LAYOUT): boolean {
  return missingForStep(stepIndex, draft, layout).length === 0;
}

/**
 * First step that cannot yet be passed, or -1 when navigation can reach the end.
 * Inclusion may remain outstanding during navigation and final submission.
 */
export function firstIncompleteStep(draft: WizardDraft, stepCount: number, layout: WizardLayout = DEFAULT_LAYOUT): number {
  for (let i = 0; i < stepCount; i++) {
    if (!isStepPassable(i, draft, layout)) return i;
  }
  return -1;
}

/**
 * Furthest step a learner is allowed to open: the first step that cannot be
 * passed, or the last step once navigation requirements are satisfied.
 */
export function maxReachableStep(draft: WizardDraft, stepCount: number, layout: WizardLayout = DEFAULT_LAYOUT, ilrFinalised = true): number {
  const gap = firstIncompleteStep(draft, stepCount, layout);
  const reachable = gap === -1 ? stepCount - 1 : gap;
  const ilrIndex = visibleSteps(layout).findIndex(step => step.slug === 'ilr-details');
  return !ilrFinalised && ilrIndex >= 0 ? Math.min(reachable, ilrIndex) : reachable;
}

/** Every blocking unfilled field across the whole wizard, in step order. */
export function missingAcrossWizard(draft: WizardDraft, stepCount: number, layout: WizardLayout = DEFAULT_LAYOUT): MissingField[] {
  const out: MissingField[] = [];
  for (let i = 0; i < stepCount; i++) {
    for (const label of missingForProgression(i, draft, layout)) out.push({ stepIndex: i, label });
  }
  return out;
}
