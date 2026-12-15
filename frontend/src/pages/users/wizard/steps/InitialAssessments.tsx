import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AppIcon } from '@/components/feature/AppIcon';
import {
  autoLoginBksbAccount,
  fetchInitialAssessments,
  type InitialAssessment,
  type InitialAssessmentStatus,
  type InitialAssessmentSubject,
  type InitialAssessmentsResponse,
} from '@/api/bksb';
import {
  cacheRefreshedInitialAssessments,
  invalidateSavedInitialAssessments,
  peekSavedInitialAssessments,
  readSavedInitialAssessments,
} from '@/api/savedInitialAssessments';
import type { LearnerKind } from '@/api/extendedIlr';
import { formatSystemTimestamp } from '@/lib/format';
import type { EnrolmentBoard } from '../../types';
import { btnPrimary, btnSecondary } from '../../components/ui';
import { useWizard, type WizardContextValue } from '../WizardContext.helpers';
import { useText } from '../layout/textsContext';
import { StepHeading } from './fields';
import { useLearnerEnrolmentVisuals } from '@/features/learner-enrolment/enrolmentPresentation';
import { BookOpen, CalendarDays, TriangleAlert } from 'lucide-react';
import { FinalStepHeader } from './FinalStepHeader';
import { FunctionalSkillsExemption } from './FunctionalSkillsExemption';
import { assessmentBand, assessmentStatusClass, categoricalLevel, formatAssessmentDate, STATUS_LABELS, SUBJECT_LABELS } from './assessmentPresentation';
import styles from './finalSteps.module.css';

function actionLabel(status: InitialAssessmentStatus, subject: InitialAssessmentSubject): string {
  const label = SUBJECT_LABELS[subject];
  if (status === 'completed') return `Review ${label} Assessment`;
  if (status === 'in_progress') return `Continue ${label} Assessment`;
  if (status === 'error') return `Retry ${label} Assessment`;
  return `Start ${label} Assessment`;
}

const emptyAssessment = (subject: InitialAssessmentSubject): InitialAssessment => ({ subject, status: 'not_started' });

export default function InitialAssessments() {
  const { userId, isCommercial, board, onFunctionalSkillsStatusSaved } = useWizard();
  const kind = isCommercial ? 'commercial' : 'apprenticeship';
  const functionalSkills = board?.user?.id === userId ? board.functionalSkills : undefined;
  return <LearnerInitialAssessments key={`${kind}/${userId}`} kind={kind} userId={userId}
    functionalSkills={functionalSkills} onFunctionalSkillsStatusSaved={onFunctionalSkillsStatusSaved} />;
}

function LearnerInitialAssessments({ kind, userId, functionalSkills, onFunctionalSkillsStatusSaved }: {
  kind: LearnerKind;
  userId: string;
  functionalSkills?: EnrolmentBoard['functionalSkills'];
  onFunctionalSkillsStatusSaved?: WizardContextValue['onFunctionalSkillsStatusSaved'];
}) {
  const learner = useLearnerEnrolmentVisuals();
  const t = useText();
  const [snapshot, setSnapshot] = useState<InitialAssessmentsResponse | null>(
    () => peekSavedInitialAssessments(kind, userId) ?? null,
  );
  const [loadingSaved, setLoadingSaved] = useState(() => !peekSavedInitialAssessments(kind, userId));
  const [savedReadDenied, setSavedReadDenied] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [accountWorking, setAccountWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestScope = useRef<AbortController | null>(null);

  const refresh = useCallback(async (signal: AbortSignal) => {
    setRefreshing(true);
    setError(null);
    try {
      const response = await fetchInitialAssessments(kind, userId, { signal });
      if (!signal.aborted) {
        setSnapshot(response);
        cacheRefreshedInitialAssessments(kind, userId, response);
      }
    } catch (reason) {
      if (!signal.aborted) {
        setError(reason instanceof Error ? reason.message : 'Could not refresh BKSB assessment status.');
      }
    } finally {
      if (!signal.aborted) setRefreshing(false);
    }
  }, [kind, userId]);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    requestScope.current = controller;

    void readSavedInitialAssessments(kind, userId).then((saved) => {
      if (signal.aborted) return;
      setSnapshot(saved);
      setLoadingSaved(false);
      if (saved.needsSync) void refresh(signal);
    }).catch((reason: unknown) => {
      if (signal.aborted) return;
      if (reason instanceof Error && 'status' in reason
        && [401, 403, 404, 409].some((status) => status === reason.status)) {
        invalidateSavedInitialAssessments(kind, userId);
        setSnapshot(null);
        setSavedReadDenied(true);
      }
      setError(reason instanceof Error ? reason.message : 'Could not load saved assessments.');
      setLoadingSaved(false);
    });

    return () => controller.abort();
  }, [kind, refresh, userId]);

  const enabled = snapshot?.enabled ?? true;
  const bySubject = useMemo(() => new Map(snapshot?.assessments.map((item) => [item.subject, item])), [snapshot]);

  const reserveTab = () => {
    const tab = window.open('about:blank', '_blank');
    if (tab) {
      tab.opener = null;
      try {
        tab.document.title = 'Opening BKSB';
        tab.document.body.innerHTML = '<main style="font:16px system-ui,sans-serif;padding:2rem">Opening BKSB…</main>';
      } catch {
        // A browser may expose a restricted WindowProxy for the reserved tab.
      }
    }
    return tab;
  };

  const openBksbAccount = async (subject: InitialAssessmentSubject = 'english') => {
    // The temporary tab is created synchronously from the user's click. The
    // short-lived URL returned by Django is never stored in state or browser
    // storage; a failed request closes the reserved tab.
    const tab = reserveTab();
    setAccountWorking(true);
    try {
      const result = await autoLoginBksbAccount(kind, userId, subject);
      invalidateSavedInitialAssessments(kind, userId);
      if (tab) tab.location.replace(result.url);
      else window.open(result.url, '_blank', 'noopener,noreferrer');
    } catch (reason) {
      if (tab && !tab.closed) tab.close();
      setError(reason instanceof Error ? reason.message : 'Could not open the BKSB account.');
    } finally {
      setAccountWorking(false);
    }
  };

  return (
    <div className={learner ? `${styles.finalStep} ${styles.initialStep}` : 'max-w-4xl space-y-6'}>
      {learner && <FinalStepHeader title={t('block.initialAssessments.title')} />}
      <div className={learner ? styles.informationPanel : undefined}>
        {!learner && <StepHeading title={t('block.initialAssessments.title')} />}
        <button type="button" className={btnSecondary} disabled={loadingSaved || refreshing || accountWorking} onClick={() => {
          if (requestScope.current) void refresh(requestScope.current.signal);
        }}>
          Refresh assessment status
        </button>
        {refreshing && <p role="status" className="mt-2 text-[12px] text-foreground-600">Checking for updated results in BKSB…</p>}
        <h3 className="mt-5 text-[15px] font-semibold text-foreground-900">{t('block.initialAssessments.what')}</h3>
        <p className="mt-1 text-[13px] leading-relaxed text-foreground-700">
          {t('block.initialAssessments.whatBody')}
        </p>
        <h3 className="mt-5 text-[15px] font-semibold text-foreground-900">{t('block.initialAssessments.why')}</h3>
        <p className="mt-1 text-[13px] leading-relaxed text-foreground-700">
          {t('block.initialAssessments.whyBody')}
        </p>
        <h3 className="mt-5 text-[15px] font-semibold text-foreground-900">{t('block.initialAssessments.completing')}</h3>
        <p className="mt-1 text-[13px] leading-relaxed text-foreground-700">
          {t('block.initialAssessments.completingBody')}
        </p>
      </div>

      {(error || !enabled) && (
        <div role="alert" className={learner ? styles.warning : 'rounded-xl border border-red-200 bg-red-50 p-3 text-[13px] text-red-800'}>
          {learner ? <span className={styles.warningIcon} aria-hidden="true"><TriangleAlert size={23} /></span> : <AppIcon className="ri-error-warning-line mr-1.5" />}
          <span>{error || 'BKSB is currently unavailable. You can continue onboarding and try again later.'}</span>
        </div>
      )}

      <div className={learner ? styles.assessmentGrid : 'grid gap-4 md:grid-cols-2'}>
        {(['english', 'maths'] as const).map((subject) => {
          const skills = functionalSkills?.[subject];
          // The board already carries completed BKSB scores. Use them for display
          // if the wizard opens directly on this step before the preload finishes.
          const boardResult = !snapshot && !savedReadDenied
            ? skills?.assessments.find((record) => record.source === 'bksb' && record.status === 'Completed')
            : undefined;
          const item: InitialAssessment = bySubject.get(subject) ?? (boardResult
            ? { subject, status: 'completed', level: boardResult.level, assessmentDate: boardResult.date }
            : emptyAssessment(subject));
          const label = SUBJECT_LABELS[subject];
          // Browser launches use the account dashboard for both subjects.
          // Keep this flag only for interpreting an old direct-launch error
          // in a previously stored status response.
          const directLaunchEnabled = item.directLaunchEnabled ?? false;
          const complete = item.status === 'completed';
          const displayLevel = categoricalLevel(item.level);
          const band = complete ? assessmentBand(displayLevel) : undefined;
          const contractLaunchBlocked = item.contractLaunchAllowed === false;
          const bksbReady = item.bksbAccountReady === true || item.accessStatus === 'ready';
          // A legacy ENG_NEW deep-link 404 is not an assessment failure.  The
          // dashboard Auto-login path remains valid, so keep the card usable
          // and show only the separate BKSB access state.
          const directLaunchError = subject === 'english'
            && item.status === 'error'
            && !displayLevel
            && directLaunchEnabled === false
            && /404|direct\s+.*launch/i.test(item.error || '');
          const displayStatus: InitialAssessmentStatus = directLaunchError
            ? bksbReady ? 'in_progress' : 'not_started'
            : item.status;
          const cardClassName = learner ? styles.assessmentCard : `rounded-xl border p-4 ${assessmentStatusClass(displayStatus)}`;
          const action = actionLabel(displayStatus, subject);
          let statusLabel = STATUS_LABELS[displayStatus];
          if (!snapshot && !boardResult) {
            if (loadingSaved) statusLabel = 'Loading saved assessment…';
            else if (error) statusLabel = 'Status unavailable';
          }
          const date = formatAssessmentDate(item.assessmentDate);
          return (
            <section
              key={subject}
              className={`${styles.assessmentResult} ${cardClassName}`}
              data-assessment-status={displayStatus}
              data-assessment-band={band}
              aria-labelledby={`bksb-${subject}`}
            >
              <div className={learner ? styles.assessmentHeader : 'flex items-start justify-between gap-3'}>
                {learner && <span className={styles.subjectIcon} aria-hidden="true">{subject === 'english' ? <BookOpen size={24} /> : <CalendarDays size={24} />}</span>}
                <div>
                  <h4 id={`bksb-${subject}`} className="text-[16px] font-semibold text-foreground-900">{label}</h4>
                  <p className="mt-1 text-[12px] font-medium text-foreground-600">
                    {statusLabel}
                  </p>
                </div>
                {band === 'entry' ? (
                  <TriangleAlert className={styles.assessmentIndicator} size={22} aria-hidden="true" />
                ) : complete && (
                  <AppIcon className={`ri-checkbox-circle-fill text-[22px] ${styles.assessmentIndicator}`} aria-hidden="true" />
                )}
              </div>
              {(complete || displayLevel || date) && (
                <dl className="mt-4 space-y-1 text-[12px] text-foreground-700">
                  <div className="text-center">
                    <dt className="sr-only">Assessment level</dt>
                    <dd className="text-lg font-bold text-foreground-900">
                      {displayLevel || 'Level pending verification'}
                      {band === 'entry' && <span className="sr-only">. Below Level 1</span>}
                    </dd>
                  </div>
                  {date && <div className="flex justify-between gap-2"><dt className="font-medium">Assessment date</dt><dd>{date}</dd></div>}
                </dl>
              )}
              {item.error && item.status === 'error' && !directLaunchError && <p className="mt-3 text-[12px] text-red-700">{item.error}</p>}
              {enabled && item.syncError && <p className="mt-3 text-[12px] text-red-700">Could not refresh this assessment. {item.syncError}</p>}
              <button
                type="button"
                className={learner ? `primary-action ${styles.assessmentButton}` : `${btnPrimary} mt-4`}
              onClick={() => void openBksbAccount(subject)}
                disabled={loadingSaved || !snapshot || accountWorking || contractLaunchBlocked}
              >
                <AppIcon className={accountWorking ? 'ri-loader-4-line animate-spin' : complete ? 'ri-file-search-line' : 'ri-external-link-line'} />
                {contractLaunchBlocked ? 'Contract required for new access' : action}
              </button>
              <p className="mt-2 text-[11px] text-foreground-500">
                {contractLaunchBlocked
                  ? 'Your existing assessment result remains recorded. Complete the employer contract before launching BKSB again.'
                  : complete
                  ? `Review your completed assessment results and access your ${label} course in BKSB.`
                  : `Open BKSB to access your ${label} course and complete your Initial Assessment.`}
              </p>
              {!complete && <p className="mt-2 text-[11px] text-foreground-500">Opening BKSB does not mark this assessment complete.</p>}
              {skills && onFunctionalSkillsStatusSaved && (
                <>
                  <FunctionalSkillsExemption
                    subject={subject} kind={kind} learnerId={userId}
                    persistedStatus={skills.status ?? (skills.exempt ? 'EXEMPT' : 'NOT_EXEMPT')}
                    onSaved={onFunctionalSkillsStatusSaved}
                  />
                  {skills.assessments.some((assessment) => assessment.source !== 'bksb') && (
                    <details className="mt-3 text-[12px] text-foreground-700">
                      <summary className="cursor-pointer font-semibold">Other recorded assessments</summary>
                      <ul className="mt-2 space-y-1">
                        {skills.assessments.filter((assessment) => assessment.source !== 'bksb').map((assessment) => (
                          <li key={assessment.id}>
                            {[
                              assessment.name,
                              assessment.level || assessment.result,
                              assessment.status,
                              assessment.date && formatSystemTimestamp(assessment.date, { day: 'numeric', month: 'short', year: 'numeric' }),
                            ].filter(Boolean).join(' · ')}
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </>
              )}
            </section>
          );
        })}
      </div>
    </div>
  );
}
