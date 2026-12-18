import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { WorkspaceShell } from '@/components/feature/WorkspaceShell';
import { roleNavMap } from '@/mocks/navigation';
import { useToast } from "@/hooks/useToast.helpers";
import { useMyLearner } from '@/hooks/useMyLearner';
import { useResetWorkspaceScroll } from '@/hooks/useResetWorkspaceScroll';
import { updateEnrolmentUser } from '@/api/enrolmentUsers';
import { updateCommercialBoard } from '@/api/commercialUsers';
import { fetchWizardBootstrap } from '@/api/extendedIlr';
import { fetchWizardLayout } from '@/api/wizardLayout';
import { getAssessment } from '@/features/programme-suitability/api';
import type { EnrolmentBoard } from '@/pages/users/types';
import { btnSecondary } from '@/pages/users/components/ui';
import { WizardProvider } from '@/pages/users/wizard/WizardContext';
import { useWizard } from "@/pages/users/wizard/WizardContext.helpers";
import { WizardShell } from '@/pages/users/wizard/WizardShell';
import { FirstSessionStepContext } from '@/pages/users/wizard/steps/FirstSessionStepContext';
import { fetchLearnerFirstSession, invalidateLearnerCalendarCache, type LearnerFirstSession } from '@/api/learnerCalendar';
import { serverFieldEntries, type ServerFieldEntry } from '@/pages/users/wizard/backendValidation';
import { FieldValidationError } from '@/api/fieldValidation';
import { maxReachableStep, missingAcrossWizard } from '@/pages/users/wizard/validation';
import { isEnrolmentSubmitted, ONBOARDING_REVIEWS_ROUTE } from '@/hooks/useOnboardingRedirect';
import { markEnrolmentSubmitted, syncLearnerStatus } from '@/hooks/useLearnerNavGate';
import { RowsSkeleton } from '@/components/feature/Skeletons';
import { shouldRedirectLearnerWizardStep } from './navigation';
import { EnrolmentHero } from '@/features/learner-enrolment/EnrolmentVisuals';
import enrolmentStyles from '@/features/learner-enrolment/learnerEnrolment.module.css';

const learnerNav = roleNavMap.learner;

/**
 * The learner's own enrolment form.
 *
 * Deliberately the SAME wizard the enrolment team uses (same step components,
 * same WizardContext, same enrolment."Extended_ILR" row) rather than a parallel
 * form — a second implementation would drift, and staff need to review exactly
 * what the learner submitted. Only the chrome differs: no "you are viewing"
 * banner, no admin quick actions, and Finish marks the enrolment submitted
 * instead of complete (staff still verify evidence and countersign).
 */
function LearnerWizard({ stepSlug, onDone }: { stepSlug: string | undefined; onDone: () => void }) {
  const { userId, isCommercial, board, draft, ready, saveIlr, layout, steps, suitability, ilrFinalisedAt } = useWizard();
  const navigate = useNavigate();
  const { success, error } = useToast();
  const [validationRequest, setValidationRequest] = useState<{ stepIndex: number; token: number; entries?: ServerFieldEntry[] } | null>(null);
  const validationToken = useRef(0);
  const submissionInFlight = useRef(false);
  const [submitted, setSubmitted] = useState(() => isEnrolmentSubmitted(board.programme.onboardingStatus));
  const [firstSession, setFirstSession] = useState<LearnerFirstSession | null>(null);
  const [firstSessionLoading, setFirstSessionLoading] = useState(true);
  const [firstSessionError, setFirstSessionError] = useState('');
  const sessionRequest = useRef(0);
  const refreshFirstSession = useCallback(() => {
    const request = ++sessionRequest.current;
    setFirstSessionLoading(true);
    setFirstSessionError('');
    invalidateLearnerCalendarCache('apprenticeship', userId);
    void fetchLearnerFirstSession('apprenticeship', userId)
      .then(result => { if (request === sessionRequest.current) setFirstSession(result); })
      .catch((reason: Error) => { if (request === sessionRequest.current) setFirstSessionError(reason.message); })
      .finally(() => { if (request === sessionRequest.current) setFirstSessionLoading(false); });
  }, [userId]);
  useEffect(() => {
    if (!isCommercial) refreshFirstSession();
    return () => { sessionRequest.current += 1; };
  }, [isCommercial, refreshFirstSession]);

  // Resolved against the published layout's steps (see the wizard builder).
  const idx = steps.findIndex((s) => s.slug === stepSlug);
  const currentIndex = idx === -1 ? 0 : idx;
  // Keep the isolated browser fixture available for automated contract tests.
  // The ordinary learner journey always follows the published wizard layout.
  const localContractPreview = import.meta.env.DEV && import.meta.env.VITE_CONTRACT_PREVIEW === '1'
    && stepSlug === 'contract-of-services'
    && new URLSearchParams(window.location.search).get('phase9Preview') === '1';
  const goTo = (i: number) => { setValidationRequest(null); navigate(`/learner/onboarding/${steps[i].slug}`); };
  const showErrorsOn = (i: number, entries?: ServerFieldEntry[]) => {
    setValidationRequest({ stepIndex: i, token: ++validationToken.current, entries });
    navigate(`/learner/onboarding/${steps[i].slug}`);
  };

  // The step tabs are gated, but the URL is not — typing a later step's slug
  // would otherwise walk straight past the steps in between. Held until the
  // draft is worth measuring (`ready`, not just `hydrated` — the competencies
  // land in a second request), or a returning learner is bounced to step one on
  // answers that hadn't loaded yet.
  const reachable = maxReachableStep(draft, steps.length, layout, isCommercial || Boolean(ilrFinalisedAt));
  const reachableSlug = steps[reachable]?.slug;
  const currentSlug = steps[currentIndex]?.slug;
  // The preserved assessment result remains readable after a controlled change.
  // All forward/finish gates still enforce the newly outstanding answers.
  const changedProgrammeResult = currentSlug === 'programme-suitability' && suitability?.selectionConfirmed
    && Boolean(suitability.state?.review?.programmeChange);
  useEffect(() => {
    if (ready && idx === -1 && steps[0]) {
      navigate(`/learner/onboarding/${steps[0].slug}`, { replace: true });
    } else if (!localContractPreview && !changedProgrammeResult && shouldRedirectLearnerWizardStep({ ready, currentIndex, reachable, stepSlug: currentSlug,
      submitted }) && reachableSlug) {
      navigate(`/learner/onboarding/${reachableSlug}`, { replace: true });
    }
  }, [ready, idx, steps, currentIndex, reachable, reachableSlug, currentSlug, localContractPreview, changedProgrammeResult, submitted, navigate]);

  const finish = async () => {
    if (submitted || submissionInFlight.current) return;
    // Backstop to the step gating: completeness is judged live, so the whole
    // form is re-checked before anything is marked submitted.
    const gaps = missingAcrossWizard(draft, steps.length, layout);
    if (gaps.length > 0) {
      const first = gaps[0];
      error(
        'Your enrolment isn’t complete',
        `${gaps.length} ${gaps.length === 1 ? 'answer is' : 'answers are'} still outstanding, starting with “${first.label}” on ${steps[first.stepIndex].label}.`
      );
      showErrorsOn(first.stepIndex);
      return;
    }

    const pd = draft.personalDetails;
    const name = `${pd.firstName} ${pd.lastName}`.trim();
    submissionInFlight.current = true;
    try {
      // The ILR lives in its own table — save it before touching the learner row
      // so a learner who never pressed Save on that step doesn't lose it.
      if (!isCommercial) await saveIlr();

      if (isCommercial) {
        await updateCommercialBoard(userId, {
          username: name || board.user.name,
          email: pd.email,
          phone: pd.phone,
        });
      } else {
        // 'Submitted' — not 'Completed'. Completion is the provider's call once
        // identity/eligibility evidence has been verified and countersigned.
        const updated = await updateEnrolmentUser(userId, {
          onboardingStatus: 'Submitted',
          assignHomeCohortModules: true,
        });
        if (!isEnrolmentSubmitted(updated.programme?.onboardingStatus)) {
          throw new Error('The server did not confirm Submitted status. Check your enrolment before trying again.');
        }
        // Record the submitted layout only after the learner record confirms
        // submission, so a failed status update cannot leave a false snapshot.
        setSubmitted(true);
        markEnrolmentSubmitted('apprenticeship', userId);
        refreshFirstSession();
        window.requestAnimationFrame(() => document.getElementById('first-session-booking')
          ?.scrollIntoView?.({ behavior: 'smooth', block: 'start' }));
        try {
          await saveIlr({ submitted: true });
        } catch (snapshotError) {
          error('Enrolment submitted; layout snapshot needs attention', snapshotError instanceof Error ? snapshotError.message : 'Contact the enrolment team.');
          return;
        }
      }
      success('Enrolment submitted', 'Thank you — your enrolment has been sent to the team for review.');
      if (isCommercial) onDone();
    } catch (err) {
      if (err instanceof FieldValidationError) {
        const entries = serverFieldEntries(err, draft, layout);
        const first = entries.reduce<number>((index, entry) => entry.stepIndex === null ? index : Math.min(index, entry.stepIndex), currentIndex);
        showErrorsOn(first, entries);
        error('Could not submit your enrolment', err.message);
        return;
      }
      if (err && typeof err === 'object' && 'code' in err &&
          (err.code === 'cohort_changed' || err.code === 'cohort_review_required')) {
        error('Your cohort has changed', err instanceof Error ? err.message : 'Review Skills Radar and Your Modules for your new cohort.');
        window.location.assign('/learner/onboarding/skills-radar');
        return;
      }
      error('Could not submit your enrolment', err instanceof Error ? err.message : 'Unexpected error');
    } finally {
      submissionInFlight.current = false;
    }
  };

  return (
    <FirstSessionStepContext.Provider value={{ submitted, kind: 'apprenticeship', learnerId: userId,
      session: firstSession, loading: firstSessionLoading, error: firstSessionError, refresh: refreshFirstSession }}>
    <WizardShell
      currentIndex={currentIndex}
      mode="learner"
      onNavigateStep={goTo}
      onValidationNavigate={showErrorsOn}
      onFinish={finish}
      validationRequest={validationRequest}
      finishLabel="Submit & Book First Learning Session"
      enrolmentSubmitted={submitted}
      firstSessionBookable={Boolean(firstSession?.canBook && !firstSession.booked)}
      firstSessionBooked={Boolean(firstSession?.booked)}
      firstSessionExternalUrl={firstSession?.externalBookingUrl}
      header={<EnrolmentHero />}
    />
    </FirstSessionStepContext.Provider>
  );
}

export default function LearnerOnboardingPage() {
  const { stepSlug } = useParams();
  const navigate = useNavigate();
  const myLearner = useMyLearner();
  const isCommercial = myLearner.kind === 'commercial';

  const [board, setBoard] = useState<EnrolmentBoard | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Keyed on the learner, not the step — switching tabs must not refetch. The
  // board is only reloaded when the learner actually changes (or on Retry).
  const learnerId = myLearner.id;
  const [reloadToken, setReloadToken] = useState(0);
  const reload = () => setReloadToken((n) => n + 1);

  // Commercial learners do not have an apprenticeship onboarding flow. This
  // also clears an old bookmarked/sidebar URL once the account type is known.
  useEffect(() => {
    if (isCommercial) navigate('/workspace/learner', { replace: true });
  }, [isCommercial, navigate]);

  useEffect(() => {
    if (isCommercial) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setLoadError(null);
    // One request for the board *and* the saved ILR, cached per learner: the
    // wizard used to fetch them separately (and StrictMode doubled each), so a
    // single open cost four round-trips. Retry forces a fresh read.
    fetchWizardBootstrap(isCommercial ? 'commercial' : 'apprenticeship', learnerId, {
      force: reloadToken > 0,
    })
      .then((data) => { if (!cancelled) {
        syncLearnerStatus('apprenticeship', learnerId, data.board.programme.status);
        setBoard(data.board);
      } })
      .catch((e: Error) => { if (!cancelled) setLoadError(e.message); })
      .finally(() => { if (!cancelled) setLoading(false); });
    // These reads used to start only AFTER bootstrap and provider mounting.
    // Prime their existing caches in parallel; the provider still owns all
    // readiness/validation and handles failures through its normal read path.
    void fetchWizardLayout({ kind: 'apprenticeship', learnerId }).then(result =>
      getAssessment('apprenticeship', learnerId, result.version),
    ).catch(() => {});
    // Initial Assessments reads its saved snapshot when that step is opened.
    // Its potentially slow BKSB read must not compete with opening ILR.
    return () => { cancelled = true; };
  }, [learnerId, isCommercial, reloadToken]);

  // Neither ILR step applies to commercial delivery.
  const resolvedStepSlug = isCommercial && (stepSlug === 'ilr' || stepSlug === 'ilr-details') ? 'plr' : stepSlug;

  // Each step opens at its top rather than at the previous step's position.
  const topRef = useResetWorkspaceScroll<HTMLElement>(resolvedStepSlug);

  if (isCommercial) return null;

  return (
    <WorkspaceShell
      role="learner"
      roleLabel={learnerNav.label}
      // WorkspaceShell trims this to match the learner's programme status
      // (onboarding and delivery each get a reduced menu), so the full nav is
      // handed over here and gated in one place for every learner page.
      navItems={learnerNav.items}
      workspaceLabel={learnerNav.workspaceLabel}
      pageTitle="My Enrolment"
      pageSubtitle="Complete your onboarding"
      hidePageHeading
      userName={board?.user.name || 'Learner'}
      userRole="Learner"
      showBackButton={false}
    >
      {/* w-full, matching the other learner pages — the shell already offsets for
          the collapsed sidebar rail, so an extra centred max-width fought it. */}
      <main ref={topRef} className={`page-container min-w-0 w-full space-y-3 p-3 md:space-y-4 md:p-6 ${enrolmentStyles.onboardingPage}`}>
        {loading && (
          <div className="rounded-2xl border border-foreground-200/60 bg-background-50 p-5">
            <RowsSkeleton rows={5} />
          </div>
        )}
        {!loading && loadError && (
          <div className="py-20 text-center text-[13px]">
            <p className="text-red-600 mb-3"><AppIcon className="ri-error-warning-line mr-1.5" />{loadError}</p>
            <button className={btnSecondary} onClick={reload}><AppIcon className="ri-refresh-line" />Retry</button>
          </div>
        )}
        {!loading && !loadError && board && (
          <WizardProvider userId={myLearner.id} isCommercial={isCommercial} board={board} recoverSavedAssessment>
            {/* Submission stays on What Happens Now? so the learner can book
                the First Learning Session without leaving the wizard. */}
            <LearnerWizard stepSlug={resolvedStepSlug} onDone={() => navigate(ONBOARDING_REVIEWS_ROUTE)} />
          </WizardProvider>
        )}
      </main>
    </WorkspaceShell>
  );
}
