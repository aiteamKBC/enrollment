import { useCallback, useEffect, useMemo, useRef, useState, type ComponentType, type ReactNode } from 'react';
import { useToast } from "@/hooks/useToast.helpers";
import { WIZARD_STEPS } from '../types';
import { btnDestructive, btnPrimary, btnSuccess, btnSecondary } from '../components/ui';
import { isStepComplete, missingForStep } from './validation';
import { hasStepConfirmation } from './progress';
import { useWizard } from "./WizardContext.helpers";
import { StepErrorsContext } from "./stepErrors.helpers";
import Introduction from './steps/Introduction';
import BeforeYouBegin from './steps/BeforeYouBegin';
import PersonalDetails from './steps/PersonalDetails';
import IlrLearnerDetails from './steps/IlrLearnerDetails';
import SkillsRadar from './steps/SkillsRadar';
import YourModules from './steps/YourModules';
import Inclusion from './steps/Inclusion';
import Ilr from './steps/Ilr';
import Plr from './steps/Plr';
import CvJob from './steps/CvJob';
import Policies from './steps/Policies';
import ContractOfServices from './steps/ContractOfServices';
import InitialAssessments from './steps/InitialAssessments';
import NextSteps from './steps/NextSteps';
import { StepHeading } from './steps/fields';
import { StepItems } from './layout/StepItems';
import { REQUIRED_MESSAGE } from '@/features/programme-suitability/useSuitability';
import ProgrammeSuitabilityStep from '@/features/programme-suitability/ProgrammeSuitabilityStep';
import { SUITABILITY_STEP } from '@/features/programme-suitability/wizardStep';
import { canPreviewIlrStep } from '@/lib/localIlrPreview';
import { EnrolmentStepIcon } from '@/features/learner-enrolment/EnrolmentVisuals';
import { LearnerEnrolmentVisualContext } from '@/features/learner-enrolment/enrolmentPresentation';
import enrolmentStyles from '@/features/learner-enrolment/learnerEnrolment.module.css';
import { Check } from 'lucide-react';
import { LearnerStepContent } from '@/features/learner-enrolment/LearnerStepContent';

/**
 * The step bodies are mode-agnostic — every one reads and writes only through
 * useWizard(), so the same components serve the staff wizard and the learner's
 * own onboarding form. Only the chrome around them differs (see WizardShell).
 */
const BODIES_BY_SLUG: Record<string, ComponentType> = {
  introduction: Introduction,
  'before-you-begin': BeforeYouBegin,
  'personal-details': PersonalDetails,
  'ilr-details': IlrLearnerDetails,
  ilr: Ilr,
  [SUITABILITY_STEP.slug]: ProgrammeSuitabilityStep,
  'cv-job': CvJob,
  plr: Plr,
  'skills-radar': SkillsRadar,
  'your-modules': YourModules,
  inclusion: Inclusion,
  policies: Policies,
  'contract-of-services': ContractOfServices,
  'initial-assessments': InitialAssessments,
  'next-steps': NextSteps,
};

/**
 * One body per WIZARD_STEPS entry, in its order. Matched on the slug rather
 * than written out positionally, so reordering the steps cannot put one step's
 * page under another step's name.
 */
export const STEP_BODIES: ComponentType[] = WIZARD_STEPS.map((step) => {
  const body = BODIES_BY_SLUG[step.slug];
  if (!body) throw new Error(`No wizard step body for '${step.slug}'`);
  return body;
});

/**
 * Steps whose built-in body is a single block (Welcome, PLR, Skills Radar,
 * Policies, …). Those blocks can be moved, so these steps render whatever the
 * layout now puts on them rather than their original component.
 */
const BLOCK_STEPS = new Set(['introduction', 'before-you-begin', 'plr', 'skills-radar', 'your-modules', 'inclusion', 'policies', 'contract-of-services', 'initial-assessments', 'next-steps']);

/** A step added in the wizard builder, or a block step: its items, in layout order. */
function LayoutStepBody({ slug, label, custom }: { slug: string; label: string; custom: boolean }) {
  if (!custom) return <StepItems slug={slug} />;
  return (
    <div>
      <StepHeading title={label} />
      <div className="max-w-3xl">
        <StepItems slug={slug} />
      </div>
    </div>
  );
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
  onFinish,
  finishLabel = 'Finish',
  header,
  sidebar,
}: {
  currentIndex: number;
  mode: 'staff' | 'learner';
  onNavigateStep: (index: number) => void;
  onFinish: () => Promise<void>;
  finishLabel?: string;
  header?: ReactNode;
  sidebar?: ReactNode;
}) {
  const { draft, board, hydrated, ready, layoutReady, saveIlr, confirmStep, ilrSaving, ilrFinalisedAt, ilrLegacyReadOnly, layout, steps, suitability, isCommercial, refreshLearningStep, preparePathwayNavigation, readOnly } = useWizard();
  const learningStepSlug = steps[currentIndex]?.slug;
  useEffect(() => {
    if (learningStepSlug === 'skills-radar' || learningStepSlug === 'your-modules') refreshLearningStep?.();
  }, [learningStepSlug, refreshLearningStep]);
  const previewIlr = mode === 'learner' && !isCommercial && canPreviewIlrStep(steps[currentIndex]?.slug);
  const continuedAssessment = useRef(0);
  const assessmentIndex = steps.findIndex((step) => step.slug === SUITABILITY_STEP.slug);
  const assessmentMissing = Boolean((layout.programmeSuitability?.enabled || draft.programmeSuitability?.required) && draft.programmeSuitability?.required !== false && (draft.programmeSuitability?.status !== 'SUBMITTED' || !draft.programmeSuitability.selectionConfirmed));
  const modulesMissing = Boolean(draft.programmeModulesCompletion?.required && !draft.programmeModulesCompletion.complete);
  const moduleMessage = 'Please complete and save your PCP pathway and module choices before continuing.';
  const { success, error } = useToast();
  // Learners save by moving on — Next writes the step as it advances, so a
  // separate Save progress button would only be a second name for the same
  // action. Staff keep it: they jump around the steps rather than walking them,
  // so they need a save that isn't tied to going forward.
  const showSaveButton = mode === 'staff';
  const tabScrollRef = useRef<HTMLDivElement>(null);
  const [submitting, setSubmitting] = useState(false);

  /**
   * Learners work through the steps in order: a step only opens once every step
   * before it is complete. Completeness is judged against the draft in hand, not
   * against what has landed on the server — moving on no longer waits for the
   * write (see navigateTo). Staff are not gated — they dip into whichever step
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
    () => steps.map((step, i) => mode === 'learner' && !isCommercial && (ilrFinalisedAt || ilrLegacyReadOnly) && step.slug === 'ilr-details'
      ? true : isStepComplete(i, draft, layout)),
    [draft, steps, layout, mode, isCommercial, ilrFinalisedAt, ilrLegacyReadOnly]
  );
  /** First step before `target` that is still unfilled, or -1 if the path is clear. */
  const blockingStep = (target: number) => stepComplete.slice(0, target).findIndex((c) => !c);
  const locked = (i: number) => gated && i > currentIndex && blockingStep(i) !== -1
    && !(previewIlr && canPreviewIlrStep(steps[i]?.slug));

  // Valid answers authorize navigation; they do not prove the learner reviewed
  // a step. Only a successfully saved Next receipt earns its progress tick.
  // Keep historical submitted records readable without reopening signed work.
  const submitted = ['submitted', 'completed'].includes((board?.programme?.onboardingStatus ?? '').toLowerCase());
  const shownComplete = stepComplete.map((complete, i) => complete &&
    (hasStepConfirmation(draft, steps[i].slug) || (submitted && (!draft.wizardStepProgress || i === steps.length - 1))) &&
    (steps[i].slug !== 'initial-assessments' || !steps.some(step => step.slug === 'contract-of-services') || Boolean(draft.contractOfServices?.complete)));

  // What the current step is still missing, recomputed live so the list shrinks
  // as the learner fills it in. Only shown once they've tried to move on.
  const [showErrors, setShowErrors] = useState(false);
  const currentMissing = mode === 'learner' && !(steps[currentIndex]?.slug === 'ilr-details' && (ilrFinalisedAt || ilrLegacyReadOnly))
    ? missingForStep(currentIndex, draft, layout) : [];
  useEffect(() => setShowErrors(false), [currentIndex]);
  // Each refused Next brings the first red box into view — it may be far above
  // the footer the learner just clicked.
  const [blockedAttempt, setBlockedAttempt] = useState(0);
  const bodyRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!blockedAttempt) return;
    const first = bodyRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]');
    first?.scrollIntoView?.({ block: 'center', behavior: 'smooth' });
    first?.focus({ preventScroll: true });
  }, [blockedAttempt]);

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
   * Content steps save in the background. Leaving the learner's ILR waits for
   * persistence because that page now carries their paperwork signature.
   * The provider serializes writes to prevent older drafts overwriting it.
   */
  const navigatingSignature = useRef(false);
  const [advancing, setAdvancing] = useState(false);
  const navigateTo = useCallback(async (target: number, viaNext = false) => {
    if (target < 0 || target >= steps.length) return;
    if (navigatingSignature.current) return;
    if (mode === 'learner' && viaNext && !ready) {
      error('Loading enrolment', 'Please wait for your saved enrolment information to finish loading.');
      return;
    }
    const leavingUnsignedIlr = mode === 'learner' && !isCommercial && !ilrFinalisedAt && !ilrLegacyReadOnly
      && steps[currentIndex]?.slug === 'ilr-details' && target > currentIndex;
    if (leavingUnsignedIlr && !viaNext) {
      error('Sign your ILR to continue', 'Review the ILR and use Next to sign and submit it.');
      return;
    }
    const leaveStep = async () => {
      if (mode === 'learner' && viaNext && target > currentIndex) {
        navigatingSignature.current = true; setAdvancing(true);
        try {
          await saveIlr({ ...(leavingUnsignedIlr ? { finalizeIlr: true } : {}),
            skillsRadarCheckpoint: steps[target]?.slug === 'skills-radar' });
          await confirmStep?.(steps[currentIndex].slug);
          onNavigateStep(target);
        } catch (reason) {
          const title = steps[currentIndex]?.slug === 'your-modules' ? 'Could not save Your Modules'
            : steps[currentIndex]?.slug === 'skills-radar' ? 'Could not save Skills Radar' : 'Could not save your answers';
          error(title, reason instanceof Error ? reason.message : 'Unexpected error');
        } finally { navigatingSignature.current = false; setAdvancing(false); }
        return;
      }
      // A signature must reach storage before leaving ILR. The provider queues
      // full-draft writes so an older background save cannot overwrite it.
      if (mode === 'learner' && steps[currentIndex]?.slug === 'ilr-details') {
        if ((ilrFinalisedAt || ilrLegacyReadOnly) && !isCommercial) { onNavigateStep(target); return; }
        navigatingSignature.current = true;
        try { await saveIlr({ finalizeIlr: leavingUnsignedIlr }); onNavigateStep(target); }
        catch (reason) { error('Could not save your answers', reason instanceof Error ? reason.message : 'Unexpected error'); }
        finally { navigatingSignature.current = false; }
      } else if (mode === 'learner' && steps[currentIndex]?.slug === 'skills-radar' &&
                 steps[target]?.slug === 'your-modules') {
        // The next page screens the saved answers. Wait for that write before
        // requesting its catalogue context, or it could show yesterday's result.
        try { await saveIlr(); onNavigateStep(target); }
        catch (reason) { error('Could not save Skills Radar', reason instanceof Error ? reason.message : 'Unexpected error'); }
      } else if (mode === 'learner' && steps[currentIndex]?.slug === 'your-modules' && target > currentIndex) {
        // Selection validation happens server-side; do not advance on a failed save.
        try { await saveIlr(); onNavigateStep(target); }
        catch (reason) { error('Could not save Your Modules', reason instanceof Error ? reason.message : 'Unexpected error'); }
      } else {
        saveInBackground();
        onNavigateStep(target);
      }
    };
    /** Write this step behind the move; a failure is reported, never blocking. */
    const saveInBackground = () =>
      saveIlr({ skillsRadarCheckpoint: mode === 'learner' && target > currentIndex && steps[target]?.slug === 'skills-radar' }).catch((e: unknown) =>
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
      error('Assessment required', REQUIRED_MESSAGE);
      if (currentIndex === assessmentIndex) suitability?.start();
      return;
    }
    if (mode === 'learner' && !readOnly && currentIndex === assessmentIndex && preparePathwayNavigation &&
        suitability?.state?.selectedProgramme === 'PCP_L6' && suitability.state.programmeSource === 'catalogue') {
      // Validate the rest of the wizard first. PCP completeness is checked by
      // its authoritative preference save, rather than by the old saved choice.
      const withoutPendingChoice = { ...draft, programmeModulesCompletion: { required: false, complete: false } };
      const blocking = gated ? stepComplete.slice(0, target).findIndex((complete, index) =>
        !(index === assessmentIndex ? isStepComplete(index, withoutPendingChoice, layout) : complete)) : -1;
      if (blocking >= 0) {
        setShowErrors(true); setBlockedAttempt(n => n + 1);
        error('This step isn’t finished', `Please finish “${steps[blocking].label}” before continuing.`);
        return;
      }
      navigatingSignature.current = true;
      try {
        const radarIndex = steps.findIndex(step => step.slug === 'skills-radar');
        // A changed pathway can invalidate previously complete radar answers.
        // Do not jump over their review using the old completion state.
        const destination = radarIndex > assessmentIndex && target > radarIndex ? radarIndex : target;
        if (await preparePathwayNavigation(steps[destination].slug, viaNext ? () => confirmStep?.(steps[currentIndex].slug) ?? Promise.resolve() : undefined)) return;
      } catch (reason) {
        setShowErrors(true);
        error('Could not save pathway choices', reason instanceof Error ? reason.message : 'Please retry.');
        return;
      } finally { navigatingSignature.current = false; }
    }
    if (mode === 'learner' && assessmentIndex >= 0 && target > assessmentIndex && modulesMissing) {
      setShowErrors(true); error('Module choices required', moduleMessage); return;
    }

    if (gated) {
      const blocking = stepComplete.slice(0, target).findIndex((complete) => !complete);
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
  }, [steps, saveIlr, confirmStep, error, currentIndex, mode, isCommercial, ilrFinalisedAt, ilrLegacyReadOnly, hydrated, assessmentIndex, ready, assessmentMissing, modulesMissing, suitability, gated, stepComplete, onNavigateStep, previewIlr, readOnly, preparePathwayNavigation, draft, layout]);

  const currentStep = steps[Math.min(currentIndex, steps.length - 1)];
  const BuiltinBody = currentStep && currentStep.builtin && !BLOCK_STEPS.has(currentStep.slug) ? BODIES_BY_SLUG[currentStep.slug] : undefined;
  const body = !currentStep ? null : BuiltinBody ? <BuiltinBody /> : (
    <LayoutStepBody slug={currentStep.slug} label={currentStep.label} custom={!currentStep.builtin} />
  );
  const isFirst = currentIndex === 0;
  const isLast = currentIndex === steps.length - 1;
  const moduleNextDisabled = mode === 'learner' && currentStep?.slug === 'your-modules' &&
    draft.yourModulesSelectionRequired && draft.yourModulesProposal?.complete !== true;

  // How far through the form the learner is. Counted from finished steps rather
  // than the step they happen to be looking at, so flicking backwards to re-read
  // the Introduction doesn't appear to undo their progress.
  //
  // Both staff and learner views use persisted Next receipts plus current
  // validation. Prefilled/read-only steps are not automatically completed.
  //
  // Held behind `ready`, not merely `hydrated`, for both modes: the draft starts
  // as a blank seeded form, and the programme's competencies arrive in a second
  // request after the saved answers. Measuring in between reported finished steps
  // as "Not started", and counted the Skills Radar as complete (an empty
  // assessments map has nothing unrated in it) until seeding landed — so the
  // total ticked up twice. Unknown is shown as unknown instead.
  const statusKnown = ready;
  const doneCount = shownComplete.filter(Boolean).length;
  const pct = steps.length ? Math.round((doneCount / steps.length) * 100) : 0;

  const scrollTabs = (dir: number) => tabScrollRef.current?.scrollBy({ left: dir * 220, behavior: 'smooth' });

  const finish = useCallback(async () => {
    setSubmitting(true);
    try {
      if (mode === 'learner' && assessmentMissing && assessmentIndex >= 0) {
        error('Assessment required', REQUIRED_MESSAGE);
        if (currentIndex === assessmentIndex) suitability?.start();
        else onNavigateStep(assessmentIndex);
        return;
      }
      if (mode === 'learner' && modulesMissing && assessmentIndex >= 0) {
        error('Module choices required', moduleMessage); onNavigateStep(assessmentIndex); return;
      }
      await onFinish();
    } finally {
      setSubmitting(false);
    }
  }, [mode, assessmentMissing, modulesMissing, assessmentIndex, error, currentIndex, suitability, onNavigateStep, onFinish]);

  useEffect(() => {
    const token = suitability?.continueToken ?? 0;
    if (!token || token === continuedAssessment.current) return;
    if (!ready) return;
    continuedAssessment.current = token;
    if (mode !== 'learner' || currentStep?.slug !== SUITABILITY_STEP.slug || suitability?.status !== 'SUBMITTED' || !suitability.selectionConfirmed) return;
    if (suitability.state?.selectedProgramme === 'PCP_L6' && draft.programmeModulesCompletion?.required) return;
    if (isLast) { void finish(); return; }
    navigateTo(currentIndex + 1);
  }, [suitability?.continueToken, suitability?.status, suitability?.selectionConfirmed, suitability?.state?.selectedProgramme, draft.programmeModulesCompletion?.required, mode, currentStep?.slug, isLast, currentIndex, navigateTo, finish, ready]);

  // The default registry includes every built-in step. Rendering it while the
  // learner's published layout loads briefly exposes steps removed by admins.
  if (layoutReady === false) return (
    <div role="status" className="rounded-2xl border border-foreground-200/60 bg-background-50 p-5 text-sm text-foreground-500">
      Loading enrolment layout…
    </div>
  );

  if (mode === 'learner' && assessmentIndex >= 0 && currentIndex > assessmentIndex && (assessmentMissing || modulesMissing)) return (
    <div role="alert" className="rounded-xl border border-primary-200 bg-primary-50 p-4">
      <p>{assessmentMissing ? REQUIRED_MESSAGE : moduleMessage}</p>
      <button type="button" className={`${btnPrimary} mt-3`} onClick={() => onNavigateStep(assessmentIndex)}>Return to {SUITABILITY_STEP.label}</button>
    </div>
  );

  return (
    <div className={mode === 'staff' ? 'min-h-full bg-background-200' : enrolmentStyles.wizard}>
      <div className={mode === 'staff' ? 'max-w-6xl mx-auto px-6 py-6' : ''}>
        {header}

        {/* Rail | body | optional staff sidebar. The rail is a real column rather
            than a scrolling tab strip: eight steps never fitted across the top,
            so the labels were clipped to "Personal Learning …" and two arrow
            buttons were needed to reach the rest. Down the side every step reads
            in full and the wide dead space beside the form is what pays for it. */}
        <div className={`flex flex-col gap-4 lg:flex-row lg:items-start ${mode === 'learner' ? enrolmentStyles.wizardLayout : ''}`}>
          {/* Step rail — lg and up. Below that the same list would push the form
              off the fold, so small screens get the compact header inside the
              card instead (both drive the same navigateTo). */}
          <nav className={`hidden shrink-0 lg:block lg:w-64 xl:w-72 ${mode === 'learner' ? enrolmentStyles.progressRail : ''}`}>
            <div className={`overflow-hidden rounded-2xl border border-foreground-200/60 bg-background-50 shadow-sm ${mode === 'learner' ? enrolmentStyles.progressPanel : ''}`}>
              <div className={`border-b border-foreground-100 px-4 py-3.5 ${mode === 'learner' ? enrolmentStyles.progressHeading : ''}`}>
                <div className="flex items-baseline justify-between gap-2">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-foreground-400">Your progress</span>
                  <span className="text-[12px] font-semibold text-primary-700">{statusKnown ? `${pct}%` : '—'}</span>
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
                    ? `${doneCount} of ${steps.length} steps complete`
                    : 'Loading your answers…'}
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
                      aria-disabled={isLocked || undefined}
                      // The step label alone is the name. The number token and
                      // the status line below it are decoration — without this
                      // the tab announced as "3 Skills Radar Not started",
                      // burying the label the learner is looking for.
                      aria-label={step.label}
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
                      {mode === 'learner' ? <span className={enrolmentStyles.timelineIcon}><EnrolmentStepIcon slug={step.slug} locked={isLocked} /></span> : (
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
                      <span className="min-w-0 flex-1">
                        <span className={`block truncate text-[12.5px] ${active ? 'font-semibold' : 'font-medium'} ${mode === 'learner' ? enrolmentStyles.timelineLabel : ''}`}>{step.label}</span>
                        <span className={`block text-[10.5px] text-foreground-400 ${mode === 'learner' ? enrolmentStyles.timelineStatus : ''}`}>
                          {/* "Not started" is a claim about the learner's saved
                              work, so it is withheld until that work has loaded;
                              the step they are on is knowable either way. */}
                          {done ? 'Complete' : active ? 'In progress' : !statusKnown ? '' : isLocked ? 'Locked' : 'Not started'}
                        </span>
                      </span>
                      {mode === 'learner' && done && <span className={enrolmentStyles.timelineDone}><Check size={16} strokeWidth={2.5} aria-hidden="true" /></span>}
                    </button>
                  );
                })}
              </div>
            </div>
          </nav>

          {/* Main panel */}
          <div style={mode === 'staff' && currentStep?.slug === SUITABILITY_STEP.slug ? { container: 'enrolment-wizard / inline-size' } : undefined} className={`min-w-0 flex-1 overflow-hidden rounded-2xl border border-foreground-200/60 bg-background-50 shadow-sm ${mode === 'learner' ? enrolmentStyles.wizardCard : ''}`}>
            {/* Compact step header — below lg, where the rail is hidden. Keeps a
                horizontal step list so narrow screens can still jump between
                steps; the rail above owns the tablist role. */}
            <div className={`border-b border-foreground-100 px-3 py-3 sm:px-4 lg:hidden ${mode === 'learner' ? enrolmentStyles.compactSteps : ''}`}>
              <div className="mb-2 flex items-center justify-between gap-3">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-foreground-400">Step {currentIndex + 1} of {steps.length}</span>
                <span className="truncate text-xs font-semibold text-primary-700">{currentStep?.label}</span>
              </div>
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
              <div className="mt-2.5 h-1 overflow-hidden rounded-full bg-background-200">
                <div className="h-full rounded-full bg-primary-500 transition-all duration-300" style={{ width: `${steps.length ? ((currentIndex + 1) / steps.length) * 100 : 0}%` }} />
              </div>
            </div>

            {/* Step title bar — names the step beside the form on wide screens,
                where the card no longer carries a tab strip of its own. */}
            <div className={`hidden items-center justify-between gap-4 border-b border-foreground-100 px-5 py-3.5 md:px-6 lg:flex ${mode === 'learner' ? enrolmentStyles.stepHeader : ''}`}>
              <div className="min-w-0">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-foreground-400">
                  Step {currentIndex + 1} of {steps.length}
                </p>
                <p className="truncate text-[15px] font-heading font-semibold text-foreground-900">{currentStep?.label}</p>
              </div>
              {/* Same gate as the footer Next — this arrow is a second way
                  forward, so it cannot be allowed to skip the check. */}
              <button onClick={() => !isLast && navigateTo(currentIndex + 1, true)} disabled={isLast || advancing || navigatingSignature.current || moduleNextDisabled} aria-label="Next step" className={`primary-action flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-full bg-primary-500 text-white transition-smooth hover:bg-primary-600 disabled:cursor-not-allowed disabled:opacity-40 ${mode === 'learner' ? enrolmentStyles.nextArrow : ''}`}>
                <AppIcon className="ri-arrow-right-line" />
              </button>
            </div>

            {/* Step body.
                Keyed on the step so per-step local state (open modals, a
                half-typed row) doesn't leak into the next one. That makes every
                switch a fresh mount, so the entrance has to be cheap — a 0.7s
                slide-from-invisible replayed here read as a page reload. */}
            <div key={currentIndex} ref={bodyRef} className={`animate-step-in p-4 sm:p-5 md:p-6 lg:px-8 lg:py-7 ${mode === 'learner' ? enrolmentStyles.wizardBody : ''}`}>
              <StepErrorsContext.Provider value={{ show: showErrors, missing: currentMissing }}>
                <LearnerEnrolmentVisualContext.Provider value={mode === 'learner' || currentStep?.slug === SUITABILITY_STEP.slug}>
                  <LearnerStepContent slug={currentStep?.slug}>{body}</LearnerStepContent>
                </LearnerEnrolmentVisualContext.Provider>
              </StepErrorsContext.Provider>
            </div>

            {/* Outstanding answers on this step, once the learner has tried to
                move on. Listed by field so they know exactly what to go back to. */}
            {showErrors && currentMissing.length > 0 && (
              <div className="mx-4 mb-4 rounded-xl border border-red-200 bg-red-50 p-3.5 sm:mx-5 lg:mx-8">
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
              {/* Assessment submission is independent; ordinary step data saves behind navigation. */}
              {isLast ? (
                <button onClick={finish} disabled={submitting} className={btnSuccess}>
                  {submitting ? <><AppIcon className="ri-loader-4-line animate-spin" />Submitting…</> : <><AppIcon className="ri-check-double-line" />{finishLabel}</>}
                </button>
              ) : (
                <button onClick={() => navigateTo(currentIndex + 1, true)} disabled={ilrSaving || advancing || moduleNextDisabled} className={btnPrimary}>
                  Next<AppIcon className="ri-arrow-right-line" />
                </button>
              )}
            </div>
          </div>

          {/* Right sidebar */}
          {sidebar && <aside className="lg:w-56 shrink-0">{sidebar}</aside>}
        </div>
      </div>
    </div>
  );
}
