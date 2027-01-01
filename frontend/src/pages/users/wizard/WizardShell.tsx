import { Suspense, useCallback, useEffect, useMemo, useRef, useState, type ComponentType, type ReactNode } from 'react';
import { useToast } from "@/hooks/useToast.helpers";
import { WIZARD_STEPS } from '../types';
import { btnDestructive, btnPrimary, btnSuccess, btnSecondary } from '../components/ui';
import { canCompleteOnNext, isStepComplete, isStepPassable, missingForProgression } from './validation';
import { InclusionNextContext } from './InclusionNavigation';
import { OptionalBadge } from './OptionalBadge';
import { useWizard } from "./WizardContext.helpers";
import { RadarNavigationContext } from './RadarNavigation';
import { StepErrorsContext } from "./stepErrors.helpers";
import { focusFirstInvalid } from './validationFocus';
import { activeServerEntries, serverFieldEntries, type ServerFieldEntry } from './backendValidation';
import { BLOCK_BODY_SLUGS, getWizardStepBody, hasWizardStepBody, preloadWizardStepBody } from './stepComponents';
import { mayPrefetchWizardStep, nextWizardStepSlug } from './stepPrefetch';
import { StepHeading } from './steps/fields';
import { StepItems } from './layout/StepItems';
import { indexItems, isShown } from './layout/resolve';
import { REQUIRED_MESSAGE } from '@/features/programme-suitability/useSuitability';
import { SUITABILITY_STEP } from '@/features/programme-suitability/wizardStep';
import { canPreviewIlrStep } from '@/lib/localIlrPreview';
import { EnrolmentStepIcon } from '@/features/learner-enrolment/EnrolmentVisuals';
import { CompactLearnerStepHeaderContext, LearnerEnrolmentVisualContext, enrolmentAsset } from '@/features/learner-enrolment/enrolmentPresentation';
import enrolmentStyles from '@/features/learner-enrolment/learnerEnrolment.module.css';
import { Check } from 'lucide-react';
import { LearnerStepContent } from '@/features/learner-enrolment/LearnerStepContent';
import { PlrLoadingContent, WizardLoadingContent } from '@/features/learner-enrolment/WizardLoadingContent';
import { EnrolmentSupportCard } from '@/features/learner-enrolment/EnrolmentSupportCard';
import { RowsSkeleton } from '@/components/feature/Skeletons';
import { getCohortReview, getYourModules } from '@/features/programme-suitability/api';
import { yourModulesCacheContext } from '@/features/programme-suitability/your-modules/cacheContext';
import { onCachedResourceScopeChange } from '@/api/cachedRequest';

/**
 * The step bodies are mode-agnostic — every one reads and writes only through
 * useWizard(), so the same components serve the staff wizard and the learner's
 * own onboarding form. Only the chrome around them differs (see WizardShell).
 */
/**
 * One body per WIZARD_STEPS entry, in its order. Matched on the slug rather
 * than written out positionally, so reordering the steps cannot put one step's
 * page under another step's name.
 */
export const STEP_BODIES: ComponentType[] = WIZARD_STEPS.map((step) => {
  return getWizardStepBody(step.slug);
});

/**
 * Steps whose built-in body is a single block (Welcome, PLR, Skills Radar,
 * Policies, …). Those blocks can be moved, so these steps render whatever the
 * layout now puts on them rather than their original component.
 */
const BLOCK_STEPS = new Set(['introduction', 'before-you-begin', 'plr', 'skills-radar', 'your-modules', 'inclusion', 'policies', 'contract-of-services', 'initial-assessments', 'next-steps']);

/** A step added in the wizard builder, or a block step: its items, in layout order. */
function LayoutStepBody({ slug, label, custom }: { slug: string; label: string; custom: boolean }) {
  const { layout } = useWizard();
  const hasPlr = layout.steps.find(step => step.slug === slug)?.items.some(item => item.builtin && item.key === 'block.plr');
  if (!custom) return <StepItems slug={slug} />;
  return (
    <div>
      <StepHeading title={label} />
      <div className={hasPlr ? undefined : 'max-w-3xl'}>
        <StepItems slug={slug} />
      </div>
    </div>
  );
}

function StepBodyReady({ slug, onReady, children }: {
  slug: string; onReady: (slug: string) => void; children: ReactNode;
}) {
  useEffect(() => { onReady(slug); }, [onReady, slug]);
  return <div className="contents" data-wizard-step-body={slug}>{children}</div>;
}

/**
 * Shared wizard chrome: step tabs, progress, body, prev/next and finish.
 *
 * `mode` only affects presentation and the finish action:
 *   'staff'   — "You are viewing: <learner>", Close-wizard, quick actions.
 *   'learner' — the learner filling in their own enrolment; no admin affordances.
 *
 * Both modes drive the same WizardContext, so both write the same Extended ILR
 * row — the learner's answers are what staff later review and countersign.
 */
export function WizardShell({
  currentIndex,
  mode,
  onNavigateStep,
  onValidationNavigate,
  onFinish,
  validationRequest,
  finishLabel = 'Finish',
  enrolmentSubmitted = false,
  firstSessionBookable = false,
  firstSessionBooked = false,
  firstSessionBookingStatus,
  header,
  sidebar,
}: {
  currentIndex: number;
  mode: 'staff' | 'learner';
  onNavigateStep: (index: number) => void;
  onValidationNavigate?: (index: number, entries?: ServerFieldEntry[]) => void;
  onFinish: () => Promise<void>;
  validationRequest?: { stepIndex: number; token: number; entries?: ServerFieldEntry[] } | null;
  finishLabel?: string;
  enrolmentSubmitted?: boolean;
  firstSessionBookable?: boolean;
  firstSessionBooked?: boolean;
  firstSessionBookingStatus?: 'not-booked' | 'awaiting-confirmation' | 'pending' | 'review_required' | 'confirmed';
  header?: ReactNode;
  sidebar?: ReactNode;
}) {
  const wizard = useWizard();
  const { userId, draft, hydrated, ready, layoutReady, saveIlr, setSection, ilrSaving, ilrFinalisedAt, ilrLegacyReadOnly, layout, steps, suitability, isCommercial, refreshLearningStep, canPrefetchLearningStep, preparePathwayNavigation, stepLeaveMessage, readOnly } = wizard;
  const inclusionStatusUnavailable = Boolean(wizard.inclusionCheck?.error);
  const inclusionPendingLabel = inclusionStatusUnavailable ? 'Status unavailable' : draft.inclusion ? 'Not completed' : 'Checking status';
  const learningStepSlug = steps[currentIndex]?.slug;
  const [renderedStepSlug, setRenderedStepSlug] = useState<string | null>(null);
  const bodyReady = renderedStepSlug === learningStepSlug;
  useEffect(() => {
    if (learningStepSlug === 'skills-radar' || learningStepSlug === 'your-modules') refreshLearningStep?.();
  }, [learningStepSlug, refreshLearningStep]);
  const previewIlr = mode === 'learner' && !isCommercial && canPreviewIlrStep(steps[currentIndex]?.slug);
  const assessmentIndex = steps.findIndex((step) => step.slug === SUITABILITY_STEP.slug);
  const assessmentMissing = Boolean((layout.programmeSuitability?.enabled || draft.programmeSuitability?.required) && draft.programmeSuitability?.required !== false && (draft.programmeSuitability?.status !== 'SUBMITTED' || !draft.programmeSuitability.selectionConfirmed));
  const modulesMissing = Boolean(draft.programmeModulesCompletion?.required && !draft.programmeModulesCompletion.complete);
  const moduleMessage = 'Please complete and save your PCP pathway and module choices before continuing.';
  const { success, error, warning } = useToast();
  // Learners save by moving on — Next writes the step as it advances, so a
  // separate Save progress button would only be a second name for the same
  // action. Staff keep it: they jump around the steps rather than walking them,
  // so they need a save that isn't tied to going forward.
  const showSaveButton = mode === 'staff';
  const tabScrollRef = useRef<HTMLDivElement>(null);
  const [submitting, setSubmitting] = useState(false);
  const finishInFlight = useRef(false);
  const [compactStepsOpen, setCompactStepsOpen] = useState(false);

  /**
   * Learners work through the steps in order: a step only opens once every step
   * before it is complete. Completeness is judged against the draft in hand;
   * Next waits for the save so server field errors can hold the learner here.
   * Staff are not gated — they dip into whichever step
   * they need to check or correct.
   *
   * Gating waits for `ready`; before the saved answers arrive every step looks
   * empty, and a returning learner would be shut out of their own work. It waits
   * for the seeded competencies too — an unseeded Skills Radar has nothing
   * unrated in it, so for that window the gate would wave the learner straight
   * past their own self-assessment.
   */
  const gated = mode === 'learner' && ready;
  const stepComplete = useMemo(
    () => steps.map((step, i) => (step.slug === 'inclusion' ? isStepComplete(i, draft, layout) : isStepPassable(i, draft, layout)) &&
      !(mode === 'learner' && !isCommercial && step.slug === 'ilr-details' && !ilrFinalisedAt)),
    [draft, steps, layout, mode, isCommercial, ilrFinalisedAt]
  );
  const stepPassable = useMemo(() => steps.map((step, i) => isStepPassable(i, draft, layout) &&
    !(mode === 'learner' && !isCommercial && step.slug === 'ilr-details' && !ilrFinalisedAt && i !== currentIndex)),
    [draft, steps, layout, mode, isCommercial, ilrFinalisedAt, currentIndex]);
  const nextSlug = nextWizardStepSlug(steps, currentIndex);
  const nextStep = steps[currentIndex + 1];
  const modulesPrefetchDependency = nextSlug === 'your-modules' && learningStepSlug !== 'skills-radar' && canPrefetchLearningStep
    ? yourModulesCacheContext(wizard).dependency : undefined;
  const nextBodySlugs = useMemo(() => {
    if (mode !== 'learner' || !nextStep) return [];
    const bodies = new Set<string>();
    if (nextStep.builtin && !BLOCK_STEPS.has(nextStep.slug) && hasWizardStepBody(nextStep.slug)) {
      bodies.add(nextStep.slug);
    }
    const published = layout.steps.find(step => step.slug === nextStep.slug);
    if (published) {
      const indexed = indexItems(layout);
      for (const item of published.items) {
        if (!item.builtin || !isShown(item, draft, indexed)) continue;
        const blockSlug = BLOCK_BODY_SLUGS[item.key];
        if (blockSlug) bodies.add(blockSlug);
      }
    }
    return [...bodies];
  }, [mode, nextStep, layout, draft]);
  const nextBodyKey = nextBodySlugs.join('|');
  useEffect(() => {
    if (mode !== 'learner' || !ready || !layoutReady || !bodyReady || !nextSlug || !nextBodyKey || !mayPrefetchWizardStep()) return;
    const prefetchSlugs = nextBodyKey.split('|');
    let asset: HTMLLinkElement | null = null;
    // The current body has committed before this effect runs. Prepare only its
    // successor, soon enough to overlap the learner's reading and confirmed save.
    const timer = window.setTimeout(() => {
      if (!mayPrefetchWizardStep()) return;
      for (const slug of prefetchSlugs) void preloadWizardStepBody(slug).catch(() => {});
      if (nextSlug === 'your-modules') {
        // Radar stays editable until departure. Its successor loads from the
        // committed ratings, avoiding a speculative calculation mid-assessment.
        if (!isCommercial) void getCohortReview(userId).catch(() => {});
        if (modulesPrefetchDependency) {
          void getYourModules(isCommercial ? 'commercial' : 'apprenticeship', userId, modulesPrefetchDependency).catch(() => {});
        }
      }
      // Do not preload Initial Assessments data: its status GET can update a
      // contract prerequisite while checking eligibility in active rollouts.
      if (prefetchSlugs.includes('next-steps')) {
        asset = document.createElement('link');
        asset.rel = 'prefetch';
        asset.as = 'image';
        asset.href = enrolmentAsset('coach-meetings-calendar.webp');
        document.head.appendChild(asset);
      }
    }, 0);
    const stopPrefetch = () => {
      window.clearTimeout(timer);
      asset?.remove();
    };
    const unsubscribe = onCachedResourceScopeChange(stopPrefetch);
    return () => {
      unsubscribe();
      stopPrefetch();
    };
  }, [mode, ready, layoutReady, bodyReady, learningStepSlug, nextSlug,
    nextBodyKey, modulesPrefetchDependency, isCommercial, userId]);
  /** First step before `target` that cannot yet be passed. */
  const blockingStep = (target: number) => stepPassable.slice(0, target).findIndex((c) => !c);
  const locked = (i: number) => gated && !enrolmentSubmitted && i > currentIndex && blockingStep(i) !== -1
    && !(previewIlr && canPreviewIlrStep(steps[i]?.slug));

  // Count Next Steps once its saved review marker and earlier requirements are
  // satisfied, including after returning to a different step or reloading.
  // A deferred Inclusion response keeps its own incomplete status.
  const lastIndex = steps.length - 1;
  const earlierStepsPassable = stepPassable.slice(0, lastIndex).every(Boolean);
  const shownComplete = stepComplete.map((complete, i) =>
    i === lastIndex ? complete && earlierStepsPassable
      : complete
  );
  useEffect(() => {
    if (mode !== 'learner' || !ready || currentIndex !== lastIndex || !earlierStepsPassable || draft.completedContentSteps?.['next-steps']) return;
    setSection('completedContentSteps', { ...draft.completedContentSteps, 'next-steps': true });
  }, [mode, ready, currentIndex, lastIndex, earlierStepsPassable, draft.completedContentSteps, setSection]);

  // What the current step is still missing, recomputed live so the list shrinks
  // as the learner fills it in. Only shown once they've tried to move on.
  const [showErrors, setShowErrors] = useState(false);
  const [serverEntries, setServerEntries] = useState<ServerFieldEntry[]>([]);
  const frontendMissing = useMemo(() => mode === 'learner'
    ? missingForProgression(currentIndex, draft, layout) : [],
  [mode, currentIndex, draft, layout]);
  const currentMissing = [...frontendMissing, ...activeServerEntries(serverEntries, draft, currentIndex)];
  useEffect(() => { setShowErrors(false); setServerEntries((entries) => entries.filter((entry) => entry.stepIndex === currentIndex)); }, [currentIndex]);
  // Each refused Next brings the first red box into view — it may be far above
  // the footer the learner just clicked.
  const [blockedAttempt, setBlockedAttempt] = useState(0);
  const [revealStep, setRevealStep] = useState<number | null>(null);
  useEffect(() => {
    if (validationRequest?.stepIndex !== currentIndex) return;
    if (validationRequest.entries) setServerEntries(validationRequest.entries);
    setShowErrors(true);
    setBlockedAttempt((n) => n + 1);
  }, [validationRequest, currentIndex]);
  useEffect(() => {
    if (revealStep !== currentIndex) return;
    setRevealStep(null);
    setShowErrors(true);
    setBlockedAttempt((n) => n + 1);
  }, [revealStep, currentIndex]);
  const bodyRef = useRef<HTMLDivElement>(null);
  const summaryRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!blockedAttempt) return;
    // The step can reveal a category or disclosure in its own effect. Wait for
    // that render before locating the first invalid control in DOM order.
    const timer = window.setTimeout(() => {
      if (!focusFirstInvalid(bodyRef.current)) {
        const summary = summaryRef.current;
        summary?.scrollIntoView?.({ block: 'center', behavior: 'smooth' });
        summary?.focus({ preventScroll: true });
      }
    }, 0);
    return () => window.clearTimeout(timer);
  }, [blockedAttempt]);

  const reportSaveError = useCallback((title: string, reason: unknown) => {
    const fields = serverFieldEntries(reason, draft, layout);
    if (fields.length || frontendMissing.length) {
      setServerEntries(fields);
      const earlier = fields.filter((entry) => entry.stepIndex !== null && entry.stepIndex < currentIndex)
        .sort((a, b) => a.stepIndex! - b.stepIndex!)[0]?.stepIndex;
      if (earlier !== undefined && earlier !== null) {
        if (onValidationNavigate) onValidationNavigate(earlier, fields);
        else { setRevealStep(earlier); onNavigateStep(earlier); }
      } else {
        setShowErrors(true);
        setBlockedAttempt((n) => n + 1);
      }
    }
    error(title, reason instanceof Error ? reason.message : 'Unexpected error');
  }, [draft, layout, frontendMissing, currentIndex, onNavigateStep, onValidationNavigate, error]);

  const save = async () => {
    try {
      await saveIlr();
      success('Progress saved', 'Every step of this wizard is stored against the learner.');
    } catch (e) {
      error('Could not save', e instanceof Error ? e.message : 'Unexpected error');
    }
  };

  /**
   * Step navigation.
   *
   * Moving between steps always saves, in both directions and both modes: it is
   * the only save the learner has, and on the staff side it means a step is
   * never left behind unwritten. Staff keep an unwritten Back, since they have
   * an explicit Save progress button.
   *
   * Forward learner navigation waits for persistence, including the ILR
   * signature. Back and staff navigation keep their background save behaviour.
   * The provider serializes writes to prevent older drafts overwriting it.
   */
  const navigatingSignature = useRef(false);
  const [advancing, setAdvancing] = useState(false);
  const radarPreparation = useRef<(() => Promise<void>) | null>(null);
  const registerRadarNavigation = useCallback((prepare: () => Promise<void>) => {
    radarPreparation.current = prepare;
    return () => { if (radarPreparation.current === prepare) radarPreparation.current = null; };
  }, []);
  type RadarDestination = { from: string; to: string; viaNext: boolean } | { from: string; finish: true };
  const radarNavigation = useRef<RadarDestination | null>(null);
  const [radarDestination, setRadarDestination] = useState<string>();
  const [resumeRadarNavigation, setResumeRadarNavigation] = useState<RadarDestination>();
  const waitForRadar = useCallback((request: RadarDestination) => {
    const prepare = radarPreparation.current;
    if (!prepare) return false;
    radarNavigation.current = request;
    setRadarDestination('to' in request ? request.to : request.from);
    void prepare().then(() => {
      if (radarNavigation.current === request) setResumeRadarNavigation(request);
    }).catch(() => {
      // Skills Radar owns the retry message for a failed rating or result update.
      if (radarNavigation.current !== request) return;
      radarNavigation.current = null;
      setRadarDestination(undefined);
    });
    return true;
  }, []);
  const navigateTo = useCallback(async (target: number, viaNext = false) => {
    if (target < 0 || target >= steps.length || radarNavigation.current || navigatingSignature.current) return;
    // A submitted learner can revisit every published step even if a later
    // catalogue refresh changes today's prerequisites. Step-specific actions
    // keep their own save and approval rules; viewing another step must not
    // rewrite the submitted wizard snapshot.
    if (mode === 'learner' && enrolmentSubmitted) {
      if (target !== currentIndex && waitForRadar({ from: steps[currentIndex].slug, to: steps[target].slug, viaNext })) return;
      onNavigateStep(target);
      return;
    }
    const unfinished = mode === 'learner' ? stepLeaveMessage(target > currentIndex) : null;
    if (unfinished) { error('Finish this step first', unfinished); return; }
    if (mode === 'learner' && target > currentIndex && !bodyReady) return;
    if (mode === 'learner' && viaNext && !ready) {
      error('Loading enrolment', 'Please wait for your saved enrolment information to finish loading.');
      return;
    }
    if (mode === 'learner' && target !== currentIndex && waitForRadar({ from: steps[currentIndex].slug, to: steps[target].slug, viaNext })) return;
    const leavingUnsignedIlr = mode === 'learner' && !isCommercial && !ilrFinalisedAt && !ilrLegacyReadOnly
      && steps[currentIndex]?.slug === 'ilr-details' && target > currentIndex;
    if (leavingUnsignedIlr && !viaNext) {
      error('Sign your ILR to continue', 'Review the ILR and use Next to sign and submit it.');
      return;
    }
    const completedStep = mode === 'learner' && viaNext && target === currentIndex + 1 &&
      canCompleteOnNext(currentIndex, draft, layout) ? steps[currentIndex]?.slug : undefined;
    const checkCv = mode === 'learner' && target > currentIndex && steps[currentIndex]?.slug === 'cv-job';
    const leaveStep = async () => {
      const learnerNext = mode === 'learner' && target > currentIndex && (viaNext || checkCv || steps[currentIndex]?.slug === 'skills-radar');
      if (learnerNext) { navigatingSignature.current = true; setAdvancing(true); }
      try {
      if (checkCv && wizard.reviewCvAnswers) {
        try {
          const review = await wizard.reviewCvAnswers();
          const feedback = Object.values(review.feedback);
          if (feedback.some(item => item.level === 'error')) {
            error('Check your CV answers', 'Update the highlighted answers before continuing.');
            setBlockedAttempt((n) => n + 1);
            return;
          }
          if (review.aiUnavailable) warning?.('Automatic answer review was unavailable', 'You can continue with your saved answers.');
          else {
            const advice = feedback.find(item => item.level === 'warning');
            if (advice) warning?.('You can add more detail', advice.message);
          }
        } catch (reason) {
          reportSaveError('Could not check your CV answers', reason);
          return;
        }
      }
      // A signature must reach storage before leaving ILR. The provider queues
      // full-draft writes so an older background save cannot overwrite it.
      if (mode === 'learner' && steps[currentIndex]?.slug === 'ilr-details') {
        if ((ilrFinalisedAt || ilrLegacyReadOnly) && !isCommercial) { onNavigateStep(target); return; }
        navigatingSignature.current = true;
        try { await saveIlr({ finalizeIlr: leavingUnsignedIlr }); onNavigateStep(target); }
        catch (reason) { reportSaveError('Could not save your answers', reason); }
        finally { navigatingSignature.current = false; }
      } else if (mode === 'learner' && steps[currentIndex]?.slug === 'skills-radar' &&
                 steps[target]?.slug === 'your-modules') {
        // The next page screens the saved answers. Wait for that write before
        // requesting its catalogue context, or it could show yesterday's result.
        try {
          if (completedStep || !canPrefetchLearningStep) await saveIlr({ completedStep });
          onNavigateStep(target);
        }
        catch (reason) { reportSaveError('Could not save Skills Radar', reason); }
      } else if (mode === 'learner' && steps[currentIndex]?.slug === 'your-modules' && target > currentIndex) {
        // Selection validation happens server-side; do not advance on a failed save.
        try { await saveIlr({ completedStep, yourModulesCheckpoint: true }); onNavigateStep(target); }
        catch (reason) { reportSaveError('Could not save Your Modules', reason); }
      } else {
        if (mode === 'learner' && target > currentIndex) {
          // A backend field rejection must keep the learner on the step whose
          // answer needs correction. Back remains an unrestricted save.
          try { await saveIlr({ completedStep, ...(steps[currentIndex]?.slug === 'ilr' ? { validateExtendedIlr: true } : {}), skillsRadarCheckpoint: steps[target]?.slug === 'skills-radar' }); onNavigateStep(target); }
          catch (reason) { reportSaveError('Could not save your answers', reason); }
        } else {
          saveInBackground();
          onNavigateStep(target);
        }
      }
      } finally {
        if (learnerNext) { navigatingSignature.current = false; setAdvancing(false); }
      }
    };
    /** Write this step behind the move; a failure is reported, never blocking. */
    const saveInBackground = () =>
      saveIlr({ completedStep, skillsRadarCheckpoint: mode === 'learner' && target > currentIndex && steps[target]?.slug === 'skills-radar' }).catch((e: unknown) =>
        error('Could not save your answers', e instanceof Error ? e.message : 'Unexpected error')
      );

    if (previewIlr && canPreviewIlrStep(steps[target]?.slug)) {
      await leaveStep();
      return;
    }

    if (target <= currentIndex) {
      if (mode === 'learner' && hydrated) await leaveStep();
      else onNavigateStep(target);
      return;
    }

    if (mode === 'learner' && currentIndex === assessmentIndex && !ready) {
      error('Loading enrolment', 'Please wait for your saved enrolment information to finish loading.');
      return;
    }

    if (mode === 'learner' && assessmentIndex >= 0 && target > assessmentIndex && assessmentMissing) {
      setShowErrors(true);
      setBlockedAttempt((n) => n + 1);
      error('Assessment required', REQUIRED_MESSAGE);
      if (currentIndex === assessmentIndex) suitability?.start();
      return;
    }
    if (mode === 'learner' && !readOnly && currentIndex === assessmentIndex && preparePathwayNavigation &&
        suitability?.state?.selectedProgramme === 'PCP_L6' && suitability.state.programmeSource === 'catalogue') {
      // Validate the rest of the wizard first. PCP completeness is checked by
      // its authoritative preference save, rather than by the old saved choice.
      const withoutPendingChoice = { ...draft, programmeModulesCompletion: { required: false, complete: false } };
      const radarIndex = steps.findIndex(step => step.slug === 'skills-radar');
      // A changed pathway must revisit Skills Radar before a later destination.
      // Check prerequisites up to that redirect, not the stale radar answers.
      const destination = radarIndex > assessmentIndex && target > radarIndex ? radarIndex : target;
      const blocking = gated ? stepPassable.slice(0, destination).findIndex((complete, index) =>
        !(index === assessmentIndex ? isStepPassable(index, withoutPendingChoice, layout) : complete) && !(index === currentIndex && completedStep)) : -1;
      if (blocking >= 0) {
        setShowErrors(true); setBlockedAttempt(n => n + 1);
        error('This step isn’t finished', `Please finish “${steps[blocking].label}” before continuing.`);
        return;
      }
      navigatingSignature.current = true;
      try {
        if (await preparePathwayNavigation(steps[destination].slug)) return;
      } catch (reason) {
        setShowErrors(true);
        error('Could not save pathway choices', reason instanceof Error ? reason.message : 'Please retry.');
        return;
      } finally { navigatingSignature.current = false; }
    }
    if (mode === 'learner' && assessmentIndex >= 0 && target > assessmentIndex && modulesMissing) {
      setShowErrors(true); setBlockedAttempt((n) => n + 1); error('Module choices required', moduleMessage); return;
    }

    if (gated) {
      const blocking = stepPassable.slice(0, target).findIndex((complete, i) => !complete && !(i === currentIndex && completedStep));
      if (blocking === currentIndex) {
        setShowErrors(true);
        setBlockedAttempt((n) => n + 1);
        error('This step isn’t finished', 'Please answer everything highlighted below before moving on.');
        return;
      }
      if (blocking !== -1) {
        // A step further back is unfinished — name it and stay put rather than
        // moving the learner somewhere they didn't ask to go.
        error('Earlier step incomplete', `Please finish “${steps[blocking].label}” first.`);
        return;
      }
    }

    await leaveStep();
  }, [steps, saveIlr, error, warning, wizard.reviewCvAnswers, reportSaveError, currentIndex, mode, enrolmentSubmitted, bodyReady, isCommercial, ilrFinalisedAt, ilrLegacyReadOnly, hydrated, assessmentIndex, ready, assessmentMissing, modulesMissing, suitability, gated, stepPassable, draft, layout, onNavigateStep, previewIlr, readOnly, preparePathwayNavigation, stepLeaveMessage, canPrefetchLearningStep, waitForRadar]);

  const currentStep = steps[Math.min(currentIndex, steps.length - 1)];
  const hasPlr = currentStep?.items.some(item => item.builtin && item.key === 'block.plr');
  const BuiltinBody = currentStep && currentStep.builtin && !BLOCK_STEPS.has(currentStep.slug) ? getWizardStepBody(currentStep.slug) : undefined;
  const body = !currentStep ? null : BuiltinBody ? <BuiltinBody /> : (
    <LayoutStepBody slug={currentStep.slug} label={currentStep.label} custom={!currentStep.builtin} />
  );
  const isFirst = currentIndex === 0;
  const isLast = currentIndex === steps.length - 1;
  const moduleNextDisabled = mode === 'learner' && !enrolmentSubmitted && currentStep?.slug === 'your-modules' &&
    draft.yourModulesSelectionRequired && draft.yourModulesProposal?.complete !== true;

  // How far through the form the learner is. Counted from finished steps rather
  // than the step they happen to be looking at, so flicking backwards to re-read
  // the Introduction doesn't appear to undo their progress.
  //
  // Both staff and learner views derive progress from current validated content,
  // including saved and prefilled answers.
  //
  // Held behind `ready`, not merely `hydrated`, for both modes: the draft starts
  // as a blank seeded form, and the programme's competencies arrive in a second
  // request after the saved answers. Measuring in between reported finished steps
  // as "Not started", and counted the Skills Radar as complete (an empty
  // assessments map has nothing unrated in it) until seeding landed — so the
  // total ticked up twice. Unknown is shown as unknown instead.
  const statusKnown = ready;
  const requiredCount = steps.filter(step => step.slug !== 'inclusion').length;
  const doneCount = shownComplete.filter((complete, index) => complete && steps[index].slug !== 'inclusion').length;
  const pct = requiredCount ? Math.round((doneCount / requiredCount) * 100) : 0;
  const contractStatus = draft.contractOfServices;
  const tracksContract = mode === 'learner' && steps.some(step => step.slug === 'contract-of-services') && Boolean(wizard.retryContractProgress);
  const checkingContract = statusKnown && tracksContract && Boolean(contractStatus?.loading);
  const contractUnavailable = statusKnown && tracksContract && Boolean(contractStatus?.error);
  const progressUnresolved = checkingContract || contractUnavailable;
  const progressValue = statusKnown && !progressUnresolved ? `${pct}%` : '—';
  const confirmedProgress = progressUnresolved
    ? `${doneCount} of ${requiredCount} required steps confirmed`
    : `${doneCount} of ${requiredCount} required steps complete`;
  const verificationText = contractUnavailable ? 'Contract status unavailable.' : checkingContract ? 'Verifying Contract status…' : '';
  const progressVerification = tracksContract && (
    <span className={enrolmentStyles.progressVerification}>
      <span role="status" aria-live="polite">{verificationText}</span>
      {contractUnavailable && wizard.retryContractProgress && (
        <button type="button" onClick={wizard.retryContractProgress} className="ml-1 cursor-pointer font-semibold underline underline-offset-2">Retry</button>
      )}
    </span>
  );
  const unresolvedContractLabel = (slug: string, index: number) => {
    if (!progressUnresolved) return '';
    if (slug === 'contract-of-services') {
      return contractUnavailable ? 'Status unavailable' : 'Verifying';
    }
    return '';
  };

  const scrollTabs = (dir: number) => tabScrollRef.current?.scrollBy({ left: dir * 220, behavior: 'smooth' });

  const finish = useCallback(async () => {
    if (finishInFlight.current || radarNavigation.current) return;
    if (enrolmentSubmitted && mode === 'learner') return;
    if (mode === 'learner' && !bodyReady) return;
    const unfinished = mode === 'learner' ? stepLeaveMessage(true) : null;
    if (unfinished) { error('Finish this step first', unfinished); return; }
    if (mode === 'learner' && learningStepSlug && waitForRadar({ from: learningStepSlug, finish: true })) return;
    finishInFlight.current = true;
    setSubmitting(true);
    try {
      if (mode === 'learner' && assessmentMissing && assessmentIndex >= 0) {
        error('Assessment required', REQUIRED_MESSAGE);
        if (currentIndex === assessmentIndex) { setShowErrors(true); setBlockedAttempt((n) => n + 1); suitability?.start(); }
        else if (onValidationNavigate) onValidationNavigate(assessmentIndex);
        else { setRevealStep(assessmentIndex); onNavigateStep(assessmentIndex); }
        return;
      }
      if (mode === 'learner' && modulesMissing && assessmentIndex >= 0) {
        error('Module choices required', moduleMessage);
        if (onValidationNavigate) onValidationNavigate(assessmentIndex);
        else { setRevealStep(assessmentIndex); onNavigateStep(assessmentIndex); }
        return;
      }
      await onFinish();
    } finally {
      finishInFlight.current = false;
      setSubmitting(false);
    }
  }, [mode, enrolmentSubmitted, bodyReady, learningStepSlug, waitForRadar, assessmentMissing, modulesMissing, assessmentIndex, error, currentIndex, suitability, onNavigateStep, onValidationNavigate, onFinish, stepLeaveMessage]);

  useEffect(() => {
    if (radarNavigation.current && learningStepSlug !== radarNavigation.current.from) {
      radarNavigation.current = null;
      setRadarDestination(undefined);
    }
    if (!resumeRadarNavigation) return;
    setResumeRadarNavigation(undefined);
    if (radarNavigation.current !== resumeRadarNavigation) return;
    radarNavigation.current = null;
    setRadarDestination(undefined);
    // Resume after the saved draft has rendered so the regular gates use the confirmed answers.
    if ('finish' in resumeRadarNavigation) void finish();
    else {
      const { to, viaNext } = resumeRadarNavigation;
      void navigateTo(steps.findIndex(step => step.slug === to), viaNext);
    }
  }, [learningStepSlug, resumeRadarNavigation, navigateTo, finish, steps]);

  // The default registry includes every built-in step. Rendering it while the
  // learner's published layout loads briefly exposes steps removed by admins.
  if (layoutReady === false) return mode === 'learner' ? <WizardLoadingContent plr={hasPlr} /> : (
    <div role="status" className="rounded-2xl border border-foreground-200/60 bg-background-50 p-5 text-sm text-foreground-500">
      Loading enrolment layout…
    </div>
  );

  if (mode === 'learner' && !enrolmentSubmitted && assessmentIndex >= 0 &&
      currentIndex > assessmentIndex && (assessmentMissing || modulesMissing)) return (
    <div role="alert" className="rounded-xl border border-primary-200 bg-primary-50 p-4">
      <p>{assessmentMissing ? REQUIRED_MESSAGE : moduleMessage}</p>
      <button type="button" className={`${btnPrimary} mt-3`} onClick={() => onNavigateStep(assessmentIndex)}>Return to {SUITABILITY_STEP.label}</button>
    </div>
  );

  return (
    <div className={mode === 'staff' ? 'min-h-full bg-background-200' : enrolmentStyles.wizard}>
      {mode === 'learner' && <EnrolmentSupportCard />}
      <div className={mode === 'staff' ? `${hasPlr ? 'w-full' : 'max-w-6xl'} mx-auto px-4 sm:px-6 py-6` : ''}>
        {mode === 'staff' && header}

        {/* Learners use a centred form and a separate right progress column.
            Staff keep their existing wizard layout. */}
        <div className={`flex flex-col gap-4 lg:flex-row lg:items-start ${mode === 'learner' ? enrolmentStyles.wizardLayout : ''}`}>
          {/* Step rail — lg and up. Below that the same list would push the form
              off the fold, so small screens get the compact header inside the
              card instead (both drive the same navigateTo). */}
          <nav aria-label="Enrolment progress" className={`hidden shrink-0 lg:block lg:w-64 xl:w-72 ${mode === 'learner' ? enrolmentStyles.progressRail : ''}`}>
            <div className={`overflow-hidden rounded-2xl border border-foreground-200/60 bg-background-50 shadow-sm ${mode === 'learner' ? enrolmentStyles.progressPanel : ''}`}>
              <div className={`border-b border-foreground-100 px-4 py-3.5 ${mode === 'learner' ? enrolmentStyles.progressHeading : ''}`}>
                <div className="flex items-baseline justify-between gap-2">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-foreground-400">Your progress</span>
                  <span className="text-[12px] font-semibold text-primary-700">{progressValue}</span>
                </div>
                <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-background-200">
                  {/* No bar at all until the answers are in: a 0%-then-jump bar
                      read as lost progress to a returning learner. */}
                  {statusKnown && (
                    <div className="h-full rounded-full bg-primary-500 transition-all duration-500" style={{ width: `${pct}%` }} />
                  )}
                </div>
                <p className="mt-2 text-[11px] text-foreground-400">
                  {statusKnown
                    ? confirmedProgress
                    : 'Loading your answers…'}
                  {progressVerification}
                </p>
              </div>
              <div role="tablist" aria-label="Enrolment steps" aria-orientation="vertical" className={`p-2 ${mode === 'learner' ? enrolmentStyles.timeline : ''}`}>
                {steps.map((step, i) => {
                  const active = i === currentIndex;
                  const isLocked = locked(i);
                  // The tick tracks the answers themselves in both modes, and is
                  // not trusted before the draft has hydrated — see statusKnown.
                  const done = statusKnown && shownComplete[i];
                  return (
                    <button
                      key={step.slug}
                      role="tab"
                      aria-selected={active}
                      aria-disabled={isLocked || Boolean(radarDestination) || undefined}
                      aria-busy={radarDestination === step.slug || undefined}
                      // The step label alone is the name. The number token and
                      // the status line below it are decoration — without this
                      // the tab announced as "3 Skills Radar Not started",
                      // burying the label the learner is looking for.
                      aria-label={step.slug === 'inclusion' ? `${step.label}, optional` : step.label}
                      title={isLocked ? `${step.label} — complete the earlier steps first` : step.label}
                      onClick={() => navigateTo(i)}
                      className={`group relative flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left transition-smooth ${mode === 'learner' ? enrolmentStyles.timelineItem : ''} ${
                        active
                          ? 'cursor-pointer bg-primary-50 text-primary-700'
                          : isLocked
                            ? 'cursor-not-allowed text-foreground-300'
                            : 'cursor-pointer text-foreground-600 hover:bg-background-100'
                      }`}
                    >
                      {/* Active marker, drawn rather than shifting the row */}
                      <span className={`absolute left-0 top-1/2 h-6 w-[3px] -translate-y-1/2 rounded-r-full bg-primary-500 transition-opacity ${active ? 'opacity-100' : 'opacity-0'}`} />
                      {/* Numbered token: a tick once the step is answered, a
                          padlock while it is still out of reach, its number
                          otherwise — so the rail says both where you are and
                          what remains. */}
                      {mode === 'learner' ? <span className={enrolmentStyles.timelineIcon}>{radarDestination === step.slug ? <AppIcon className="ri-loader-4-line motion-safe:animate-spin" /> : <EnrolmentStepIcon slug={step.slug} locked={isLocked} />}</span> : (
                      <span
                        className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full border text-[11px] font-semibold ${
                          done
                            ? 'border-emerald-200 bg-emerald-50 text-emerald-600'
                            : active
                              ? 'border-primary-300 bg-primary-100 text-primary-700'
                              : isLocked
                                ? 'border-foreground-200/70 bg-background-100 text-foreground-300'
                                : 'border-foreground-200 bg-background-50 text-foreground-500'
                        }`}
                      >
                        {done ? <AppIcon className="ri-check-line text-[13px]" /> : isLocked ? <AppIcon className="ri-lock-line text-[12px]" /> : i + 1}
                      </span>
                      )}
                      <span className={`min-w-0 flex-1 ${mode === 'learner' ? enrolmentStyles.timelineText : ''}`}>
                        <span className={`flex min-w-0 flex-wrap items-center gap-1.5 text-[12.5px] ${active ? 'font-semibold' : 'font-medium'} ${mode === 'learner' ? enrolmentStyles.timelineLabel : ''}`}><span className={mode === 'learner' ? 'min-w-0 whitespace-normal break-words' : 'truncate'}>{step.label}</span>{step.slug === 'inclusion' && <OptionalBadge />}</span>
                        <span className={`block text-[10.5px] text-foreground-400 ${mode === 'learner' ? enrolmentStyles.timelineStatus : ''}`}>
                          {/* "Not started" is a claim about the learner's saved
                              work, so it is withheld until that work has loaded;
                              the step they are on is knowable either way. */}
                          {done ? 'Complete' : !statusKnown ? '' : unresolvedContractLabel(step.slug, i) || (isLocked ? 'Locked' : step.slug === 'inclusion' ? inclusionPendingLabel : active ? 'In progress' : 'Not started')}
                        </span>
                      </span>
                      {mode === 'learner' && done && <span className={enrolmentStyles.timelineDone}><Check size={16} strokeWidth={2.5} aria-hidden="true" /></span>}
                    </button>
                  );
                })}
              </div>
            </div>
          </nav>

          <div className={mode === 'learner' ? enrolmentStyles.formColumn : 'contents'}>
          {mode === 'learner' && header}
          {/* Main panel */}
          <div style={mode === 'staff' && currentStep?.slug === SUITABILITY_STEP.slug ? { container: 'enrolment-wizard / inline-size' } : undefined} className={`min-w-0 flex-1 overflow-hidden rounded-2xl border border-foreground-200/60 bg-background-50 shadow-sm ${mode === 'learner' ? enrolmentStyles.wizardCard : ''}`}>
            {/* Compact progress and step navigation when the side panel is hidden. */}
            <div className={`border-b border-foreground-100 px-3 py-3 sm:px-4 lg:hidden ${mode === 'learner' ? enrolmentStyles.compactSteps : ''}`}>
              <div className="mb-2 flex items-center justify-between gap-3">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-foreground-400">Step {currentIndex + 1} of {steps.length}</span>
                {mode === 'learner'
                  ? <h1 aria-label={currentStep?.slug === 'inclusion' ? `${currentStep.label}, optional` : undefined} className="flex min-w-0 flex-wrap items-center gap-1.5 text-xs font-semibold text-primary-700"><span className="min-w-0 whitespace-normal break-words">{currentStep?.label}</span>{currentStep?.slug === 'inclusion' && <OptionalBadge />}</h1>
                  : <span className="flex min-w-0 items-center gap-1.5 text-xs font-semibold text-primary-700"><span className="truncate">{currentStep?.label}</span>{currentStep?.slug === 'inclusion' && <OptionalBadge />}</span>}
              </div>
              {mode === 'learner' && (
                <button type="button" aria-controls="compact-enrolment-steps" aria-expanded={compactStepsOpen} onClick={() => setCompactStepsOpen(value => !value)} className={enrolmentStyles.compactStepToggle}>
                  {compactStepsOpen ? 'Hide enrolment steps' : 'View all enrolment steps'}
                </button>
              )}
              {mode === 'learner' && <nav id="compact-enrolment-steps" aria-label="Enrolment steps" hidden={!compactStepsOpen} className={enrolmentStyles.compactStepList}>
                {steps.map((step, i) => {
                  const active = i === currentIndex;
                  const isLocked = locked(i);
                  const done = statusKnown && shownComplete[i];
                  return <button key={step.slug} type="button" aria-current={active ? 'step' : undefined} aria-disabled={isLocked || Boolean(radarDestination) || undefined}
                    aria-busy={radarDestination === step.slug || undefined}
                    title={isLocked ? `${step.label} — complete the earlier steps first` : step.label} onClick={() => navigateTo(i)}
                    className={`${enrolmentStyles.compactStepItem} ${active ? enrolmentStyles.compactStepItemActive : ''}`}>
                    <span className={enrolmentStyles.timelineIcon}>{radarDestination === step.slug ? <AppIcon className="ri-loader-4-line motion-safe:animate-spin" /> : <EnrolmentStepIcon slug={step.slug} locked={isLocked} />}</span>
                    <span className={enrolmentStyles.compactStepText}><strong className="flex flex-wrap items-center gap-1.5">{step.label}{step.slug === 'inclusion' && <OptionalBadge />}</strong><small>{done ? 'Complete' : !statusKnown ? '' : unresolvedContractLabel(step.slug, i) || (isLocked ? 'Locked' : step.slug === 'inclusion' ? inclusionPendingLabel : active ? 'In progress' : 'Not started')}</small></span>
                    {done && <span className={enrolmentStyles.timelineDone}><Check size={16} strokeWidth={2.5} aria-hidden="true" /></span>}
                  </button>;
                })}
              </nav>}
              {mode === 'staff' && <div>
              <div className="flex items-center gap-2">
                <button onClick={() => scrollTabs(-1)} aria-label="Scroll tabs left" className="hidden h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-lg border border-foreground-200 text-foreground-500 hover:bg-background-100 sm:flex">
                  <AppIcon className="ri-arrow-left-s-line" />
                </button>
                <div ref={tabScrollRef} className="min-w-0 flex-1 snap-x snap-mandatory overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden sm:scrollbar-thin">
                  <div className="flex min-w-max items-center gap-1.5">
                    {steps.map((step, i) => {
                      const active = i === currentIndex;
                      const isLocked = locked(i);
                      const done = statusKnown && shownComplete[i];
                      return (
                        <button
                          key={step.slug}
                          // Plain buttons, not a second role="tab" list: the rail
                          // owns the tablist, and exposing the same eight steps
                          // twice would make every step ambiguous. They must stay
                          // in the accessibility tree all the same — the rail is
                          // display:none below lg, so hiding these too would
                          // leave narrow screens with no step navigation at all.
                          aria-label={step.label}
                          aria-disabled={isLocked || undefined}
                          title={isLocked ? `${step.label} — complete the earlier steps first` : step.label}
                          onClick={() => navigateTo(i)}
                          className={`flex max-w-[160px] snap-start items-center gap-1.5 whitespace-nowrap rounded-lg px-3 py-1.5 text-[12px] font-medium transition-smooth ${
                            active
                              ? 'cursor-pointer border border-primary-300/60 bg-primary-50 text-primary-700'
                              : isLocked
                                ? 'cursor-not-allowed border border-transparent text-foreground-300'
                                : 'cursor-pointer border border-transparent text-foreground-500 hover:bg-background-100'
                          }`}
                        >
                          <AppIcon className={`text-[13px] ${active ? 'ri-checkbox-blank-circle-line text-primary-500' : done ? 'ri-checkbox-circle-fill text-emerald-500' : isLocked ? 'ri-lock-line text-foreground-300' : 'ri-checkbox-blank-circle-fill text-foreground-300'}`} />
                          <span className="truncate">{step.label}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
                <button onClick={() => scrollTabs(1)} aria-label="Scroll tabs right" className="hidden h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-lg border border-foreground-200 text-foreground-500 hover:bg-background-100 sm:flex">
                  <AppIcon className="ri-arrow-right-s-line" />
                </button>
              </div>
              </div>}
              {mode === 'learner' && <div className={enrolmentStyles.compactProgressText}>
                <span>{statusKnown ? confirmedProgress : 'Loading saved progress…'}{progressVerification}</span>
                <strong>{progressValue}</strong>
              </div>}
              <div className="mt-2.5 h-1 overflow-hidden rounded-full bg-background-200">
                <div className="h-full rounded-full bg-primary-500 transition-all duration-300" style={{ width: `${statusKnown ? pct : 0}%` }} />
              </div>
            </div>

            {/* Step title bar — names the step beside the form on wide screens,
                where the card no longer carries a tab strip of its own. */}
            <div className={`hidden items-center justify-between gap-4 border-b border-foreground-100 px-5 py-3.5 md:px-6 lg:flex ${mode === 'learner' ? enrolmentStyles.stepHeader : ''}`}>
              <div className="min-w-0">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-foreground-400">
                  Step {currentIndex + 1} of {steps.length}
                </p>
                {mode === 'learner'
                  ? <h1 aria-label={currentStep?.slug === 'inclusion' ? `${currentStep.label}, optional` : undefined} className="flex min-w-0 items-center gap-2 text-[15px] font-heading font-semibold text-foreground-900"><span className="truncate">{currentStep?.label}</span>{currentStep?.slug === 'inclusion' && <OptionalBadge />}</h1>
                  : <p className="flex min-w-0 items-center gap-2 text-[15px] font-heading font-semibold text-foreground-900"><span className="truncate">{currentStep?.label}</span>{currentStep?.slug === 'inclusion' && <OptionalBadge />}</p>}
              </div>
              {/* Same gate as the footer Next — this arrow is a second way
                  forward, so it cannot be allowed to skip the check. */}
              <button onClick={() => !isLast && navigateTo(currentIndex + 1, true)} disabled={isLast || (mode === 'learner' && (!bodyReady || !ready)) || ilrSaving || advancing || Boolean(radarDestination) || navigatingSignature.current || moduleNextDisabled} aria-label="Next step" aria-busy={advancing || ilrSaving || Boolean(radarDestination) || (mode === 'learner' && !ready)} className={`primary-action flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-full bg-primary-500 text-white transition-smooth hover:bg-primary-600 disabled:cursor-not-allowed disabled:opacity-40 ${mode === 'learner' ? enrolmentStyles.nextArrow : ''}`}>
                <AppIcon className={advancing || ilrSaving || radarDestination ? 'ri-loader-4-line motion-safe:animate-spin' : 'ri-arrow-right-line'} />
              </button>
            </div>

            {/* Step body.
                Keyed on the step so per-step local state (open modals, a
                half-typed row) doesn't leak into the next one. That makes every
                switch a fresh mount, so the entrance has to be cheap — a 0.7s
                slide-from-invisible replayed here read as a page reload. */}
            <div key={currentIndex} ref={bodyRef} data-plr-step={hasPlr || undefined} className={`animate-step-in p-4 sm:p-5 md:p-6 lg:px-8 lg:py-7 ${mode === 'learner' ? enrolmentStyles.wizardBody : ''}`}>
              <StepErrorsContext.Provider value={{ show: showErrors, missing: currentMissing, attempt: blockedAttempt }}>
                <CompactLearnerStepHeaderContext.Provider value={mode === 'learner'}>
                  <LearnerEnrolmentVisualContext.Provider value={mode === 'learner' || currentStep?.slug === SUITABILITY_STEP.slug}>
                    <Suspense fallback={hasPlr ? <PlrLoadingContent /> : <div role="status" aria-label="Loading enrolment step"><RowsSkeleton rows={4} /></div>}>
                      <InclusionNextContext.Provider value={mode === 'learner' && !isLast && bodyReady && ready ? () => { void navigateTo(currentIndex + 1, true); } : null}>
                        <StepBodyReady slug={currentStep?.slug ?? ''} onReady={setRenderedStepSlug}>
                          <RadarNavigationContext.Provider value={registerRadarNavigation}>
                            <LearnerStepContent slug={currentStep?.slug}>{body}</LearnerStepContent>
                          </RadarNavigationContext.Provider>
                        </StepBodyReady>
                      </InclusionNextContext.Provider>
                    </Suspense>
                  </LearnerEnrolmentVisualContext.Provider>
                </CompactLearnerStepHeaderContext.Provider>
              </StepErrorsContext.Provider>
            </div>

            {/* Outstanding answers on this step, once the learner has tried to
                move on. Listed by field so they know exactly what to go back to. */}
            {showErrors && currentMissing.length > 0 && (
              <div ref={summaryRef} tabIndex={-1} className="mx-4 mb-4 rounded-xl border border-red-200 bg-red-50 p-3.5 sm:mx-5 lg:mx-8">
                <p className="text-[13px] font-semibold text-red-700">
                  <AppIcon className="ri-error-warning-line mr-1.5" />
                  Please complete this step before continuing
                </p>
                <ul className="mt-2 list-disc space-y-0.5 pl-5 text-[12px] text-red-700">
                  {currentMissing.map((label) => <li key={label}>{label}</li>)}
                </ul>
              </div>
            )}

            {/* Footer */}
            <div className={`flex flex-wrap items-center justify-end gap-2.5 border-t border-foreground-100 bg-background-100/40 px-4 py-4 sm:gap-3 sm:px-5 lg:px-8 ${mode === 'learner' ? enrolmentStyles.wizardFooter : ''}`}>
              {/* Routed through navigateTo, not onNavigateStep, so Back saves on
                  the learner side exactly as a backward tab-click does — a
                  learner who typed on this step and pressed Back was otherwise
                  one closed tab from losing it. */}
              {!isFirst && (
                <button onClick={() => navigateTo(currentIndex - 1)} className={btnDestructive}>
                  <AppIcon className="ri-arrow-left-line" />Back
                </button>
              )}
              {/* Staff only — save on every step, not just the ILR, so someone
                  correcting one field on (say) Policies can keep it without
                  walking the rest of the wizard. */}
              {showSaveButton && (
                <button onClick={save} disabled={ilrSaving} className={`${btnSecondary} ${isFirst ? 'ml-auto' : 'sm:ml-auto'} justify-center`}>
                  {ilrSaving ? <><AppIcon className="ri-loader-4-line animate-spin" />Saving…</> : <><AppIcon className="ri-save-line" />Save progress</>}
                </button>
              )}
              {mode === 'learner' && enrolmentSubmitted && !isLast && steps[lastIndex]?.slug === 'next-steps' && (
                <button type="button" onClick={() => navigateTo(lastIndex)} className={btnPrimary}>
                  Go to What Happens Now?<AppIcon className="ri-arrow-right-line" />
                </button>
              )}
              {/* Assessment submission is independent; ordinary step data saves behind navigation. */}
              {isLast && mode === 'learner' && enrolmentSubmitted ? (
                (firstSessionBooked || firstSessionBookable) &&
                <button type="button"
                  onClick={() => document.getElementById('first-session-booking')?.scrollIntoView?.({ behavior: 'smooth', block: 'start' })}
                  className={btnSuccess}>
                  <AppIcon className="ri-calendar-check-line" />
                  {firstSessionBookingStatus === 'confirmed' ? 'Booking confirmed'
                    : firstSessionBookingStatus === 'pending' ? 'Checking your booking…'
                      : firstSessionBookingStatus === 'review_required' ? 'Booking needs review'
                        : firstSessionBooked ? 'View First Learning Session' : 'Book First Learning Session'}
                </button>
              ) : isLast ? (
                <button onClick={finish} disabled={submitting || Boolean(radarDestination) || (mode === 'learner' && !bodyReady)} aria-busy={submitting || Boolean(radarDestination)} className={btnSuccess}>
                  {submitting ? <><AppIcon className="ri-loader-4-line animate-spin" />Submitting…</> : <><AppIcon className={radarDestination ? 'ri-loader-4-line motion-safe:animate-spin' : 'ri-check-double-line'} />{finishLabel}</>}
                </button>
              ) : (
                <button onClick={() => navigateTo(currentIndex + 1, true)} disabled={(mode === 'learner' && (!bodyReady || !ready)) || ilrSaving || advancing || Boolean(radarDestination) || moduleNextDisabled} aria-busy={advancing || ilrSaving || Boolean(radarDestination) || (mode === 'learner' && !ready)} className={btnPrimary}>
                  Next<AppIcon className={advancing || ilrSaving || radarDestination ? 'ri-loader-4-line motion-safe:animate-spin' : 'ri-arrow-right-line'} />
                </button>
              )}
            </div>
          </div>
          </div>

          {/* Right sidebar */}
          {sidebar && <aside className="lg:w-56 shrink-0">{sidebar}</aside>}
        </div>
      </div>
    </div>
  );
}
