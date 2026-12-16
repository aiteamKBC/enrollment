import { useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type SetStateAction } from 'react';
import { Flag, Info } from 'lucide-react';
import { AppIcon } from '@/components/feature/AppIcon';
import { useWizard } from "../WizardContext.helpers";
import { RadarNavigationContext } from '../RadarNavigation';
import { COMPETENCE_LEVELS, UNRATED_COMPETENCE, competenceMeta, competenceScore } from '@/mocks/enrolment-console';
import { fetchKsbProfile, peekKsbProfile } from '@/api/curriculum';
import { invalidateCachedResource, onCachedResourceScopeChange } from '@/api/cachedRequest';
import type { Ksb, KsbAssessment, RagLevel } from '../../types';
import { Modal } from '../../components/Modal';
import { FileList, inputClass, btnPrimary, btnSecondary, EmptyState } from '../../components/ui';
import { StepHeading } from './fields';
import { useCompactLearnerStepHeader } from '@/features/learner-enrolment/enrolmentPresentation';
import { useText } from '../layout/textsContext';
import { useShowStepErrors, useValidationAttempt } from "../stepErrors.helpers";
import { RowsSkeleton } from '@/components/feature/Skeletons';
import { isPcpRadar, radarProfileProgramme, resolvePcpRadar } from '@/features/programme-suitability/skills-radar/allocation';
import { isMmRadar, mmRadarProfileProgramme, resolveMmRadar } from '@/features/programme-suitability/skills-radar/marketingManager';
import { isMeRadar, meRadarProfileProgramme, resolveMeRadar } from '@/features/programme-suitability/skills-radar/marketingExecutive';
import { isApmRadar, isApmStaffReview, apmRadarProfileProgramme, resolveApmRadar } from '@/features/programme-suitability/skills-radar/associateProjectManager';
import styles from './SkillsRadar.module.css';
import { useLearnerStepPresentation } from '@/features/learner-enrolment/stepPresentation';
import { bindImpactModules, impactResolutionKey, retainProfileQuestions } from '@/features/programme-suitability/skills-radar/moduleImpact';
import { acknowledgeCohortReview, getCohortReview, peekCohortReview, type CohortReview } from '@/features/programme-suitability/api';
import { useRadarAutosave } from './useRadarAutosave';

/**
 * Skills Radar: a sequential self-assessment questionnaire.
 *
 * One KSB at a time ("Question N of M") on a 9-point scale. Historical notes
 * and evidence remain in the saved answer and visible to staff in read-only mode.
 */

/**
 * Staff can see which self-ratings are above four during their review.
 */
const FLAG_ABOVE_SCORE = 4;

function isHighRating(level?: string | null): boolean {
  return (competenceScore(level) ?? 0) > FLAG_ABOVE_SCORE;
}

function HighRatingFlag() {
  return (
    <span
      role="img"
      aria-label={`Flagged: rated above ${FLAG_ABOVE_SCORE}`}
      title={`Rated above ${FLAG_ABOVE_SCORE}`}
      className="w-7 h-7 rounded-full flex items-center justify-center shrink-0 bg-amber-50 text-amber-600 ring-1 ring-amber-200"
    >
      <Flag aria-hidden="true" className="h-3.5 w-3.5" />
    </span>
  );
}

interface WorkingAnswer {
  level: RagLevel | null;
  note: string;
  evidenceFiles: string[];
}

interface RatingDialog { questionId: string; answer: WorkingAnswer }

function reviewMatches(review: CohortReview | null | undefined, programme: string | undefined, cohortId: string | undefined) {
  const current = review?.current;
  return Boolean(programme && cohortId && current?.cohortId === cohortId &&
    (!('programme' in current) || current.programme === programme));
}

function workingFrom(existing?: KsbAssessment): WorkingAnswer {
  return {
    level: existing?.level ?? null,
    note: existing?.note ?? '',
    evidenceFiles: existing?.evidenceFiles ?? [],
  };
}

type KsbCategory = 'Knowledge' | 'Skill' | 'Behaviour';
const CATEGORIES: { kind: KsbCategory; label: string }[] = [
  { kind: 'Knowledge', label: 'Knowledge' }, { kind: 'Skill', label: 'Skills' },
  { kind: 'Behaviour', label: 'Behaviours' },
];
function categoryOf(ksb: Ksb): KsbCategory {
  if (ksb.kind === 'Knowledge' || ksb.kind === 'Skill' || ksb.kind === 'Behaviour') return ksb.kind;
  const prefixes = new Set(ksb.codes.map(code => code.match(/^([KSB])\d+$/i)?.[1]?.toUpperCase()));
  if (prefixes.size === 1) {
    const prefix = [...prefixes][0];
    if (prefix === 'S') return 'Skill';
    if (prefix === 'B') return 'Behaviour';
  }
  return 'Knowledge';
}

function codeNumber(ksb: Ksb, category: KsbCategory): number | null {
  const prefix = category === 'Knowledge' ? 'K' : category === 'Skill' ? 'S' : 'B';
  for (const code of ksb.codes) {
    const match = code.trim().match(new RegExp(`^${prefix}(\\d+)$`, 'i'));
    if (match) {
      const value = Number(match[1]);
      if (Number.isSafeInteger(value)) return value;
    }
  }
  return null;
}

export default function SkillsRadar() {
  const learnerPresentation = useLearnerStepPresentation();
  const compactLearnerHeader = useCompactLearnerStepHeader();
  const { userId, isCommercial, draft, saveRadarRatings, saveIlr, readOnly, board, suitability,
    modules, radarCatalogue, radarImpact, radarImpactError, radarImpactLoading, retryRadarImpact, retryRadarCatalogue,
    getStepState, setStepState, registerStepLeaveGuard } = useWizard();
  const session = useRef(0);
  const [sessionVersion, setSessionVersion] = useState(0);
  useLayoutEffect(() => onCachedResourceScopeChange(() => setSessionVersion(++session.current)), []);
  const managed = Boolean(radarCatalogue?.enabled && !(radarCatalogue.data && !radarCatalogue.data.catalogue));
  const pcp = isPcpRadar(suitability?.state);
  const mm = isMmRadar(suitability?.state);
  const me = isMeRadar(suitability?.state);
  const confirmedApm = isApmRadar(suitability?.state);
  const apm = confirmedApm || isApmStaffReview(readOnly, board.programme.name || '', suitability?.state);
  const moduleBased = managed || pcp || mm || me || apm;
  const coverageProgramme = suitability?.selectionConfirmed || pcp || mm || me || confirmedApm
    ? suitability?.state?.selectedProgramme || modules?.data?.selectedProgramme
    : radarCatalogue?.data?.programmeId || modules?.data?.selectedProgramme;
  const currentModules = modules?.data?.selectedProgramme === coverageProgramme ? modules?.data : undefined;
  const resolvedCohortId = currentModules?.curriculumContext?.cohortId ?? currentModules?.homeCohort?.cohortId;
  const impact = radarImpact?.programmeId === coverageProgramme && (!resolvedCohortId || radarImpact?.cohortId === resolvedCohortId)
    ? radarImpact ?? null : null;
  const cohortId = impact?.cohortId ?? resolvedCohortId ?? undefined;
  const reviewKey = JSON.stringify([sessionVersion, userId, draft.programmeChangeRevision,
    impactResolutionKey(coverageProgramme, currentModules), cohortId]);
  const [review, setReview] = useState<{ key: string; data: CohortReview }>();
  const cohortReview = review?.key === reviewKey ? review.data :
    !readOnly && !isCommercial && userId && cohortId ? peekCohortReview(userId) : null;
  const [reviewError, setReviewError] = useState('');
  const [reviewBusy, setReviewBusy] = useState(false);
  const [reviewRetry, setReviewRetry] = useState(0);
  const reviewRequest = useRef(0);
  const previousReview = useRef<{ userId: string; reviewKey: string } | undefined>(undefined);
  useLayoutEffect(() => {
    if (readOnly || isCommercial || !userId || !coverageProgramme || !cohortId) return;
    const requestId = ++reviewRequest.current;
    const active = () => requestId === reviewRequest.current && sessionVersion === session.current;
    const prior = previousReview.current;
    const scopeChanged = prior?.userId === userId && prior.reviewKey !== reviewKey;
    if (scopeChanged) {
      // The existing API deduplicates reads by learner. Detach a pending read for the prior selection.
      invalidateCachedResource('wizard-cohort-review', userId);
    }
    previousReview.current = { userId, reviewKey };
    setReview(undefined);
    setReviewBusy(false);
    setReviewError('');
    void getCohortReview(userId, scopeChanged || reviewRetry > 0).then(data => {
      if (active()) setReview({ key: reviewKey, data });
    }).catch(() => {
      if (active()) setReviewError('Could not check the current cohort review.');
    });
    return () => { reviewRequest.current += 1; };
  }, [userId, readOnly, isCommercial, coverageProgramme, cohortId, reviewKey, reviewRetry, sessionVersion]);
  const impactError = radarImpactError ?? '';
  const t = useText();
  const showErrors = useShowStepErrors();
  const validationAttempt = useValidationAttempt();
  const sr = draft.skillsRadar;

  // The KSBs come from the profile authored against THIS learner's programme
  // (curriculum.ksb_profiles), not a fixed standard; a learner must only ever
  // self-assess against their own programme's competencies.
  const programmeLookup = apm ? apmRadarProfileProgramme(suitability?.state) : me ? meRadarProfileProgramme(suitability?.state) : mm ? mmRadarProfileProgramme(suitability?.state) : radarProfileProgramme(board.programme.name || '', suitability?.state);
  const selectedProgramme = suitability?.state?.configuration?.programmes.find(item => item.id === coverageProgramme);
  const moduleProgramme = modules?.data?.configuration.programmes.find(item => item.id === coverageProgramme);
  const programme = selectedProgramme?.title || (moduleBased ? moduleProgramme?.title : undefined) ||
    (apm ? 'Associate Project Manager Level 4' : me ? 'Marketing Executive Level 4' : mm ? 'Marketing Manager Level 6'
      : pcp ? 'Project Controls Professional Level 6' : board.programme.name || '');
  const programmeLevel = selectedProgramme?.level ?? coverageProgramme?.match(/_L(\d+)$/)?.[1];
  const programmeLabel = programme && programmeLevel && !/\blevel\s*\d+/i.test(programme)
    ? `${programme} · Level ${programmeLevel}` : programme;
  // already visited (or one opened after the bootstrap) renders its competencies
  // on the first frame. Starting empty-and-loading meant a spinner flashed on
  // every mount for a list that was already in memory; effects run after paint,
  // so even an instantly-resolving promise costs one visible frame.
  const cached = peekKsbProfile(programmeLookup);
  const [profileKsbs, setKsbs] = useState<Ksb[]>(() => (cached?.results as Ksb[]) ?? []);
  const profileKey = JSON.stringify([sessionVersion, userId, programmeLookup]);
  const [loadedProfileKey, setLoadedProfileKey] = useState(cached ? profileKey : '');
  const [profileLoading, setLoading] = useState(!cached && Boolean(programmeLookup));
  const [profileError, setLoadError] = useState<string | null>(null);
  const [profileRetry, setProfileRetry] = useState(0);
  const loading = managed ? Boolean(radarCatalogue?.loading) : profileLoading;
  const loadError = managed ? radarCatalogue?.error : profileError;

  useLayoutEffect(() => {
    if (managed) return;
    if (!programmeLookup) {
      setKsbs([]);
      setLoadedProfileKey('');
      setLoading(false);
      return;
    }
    let cancelled = false;
    // A cache hit is served synchronously above; re-reading it here would only
    // re-set identical state. A miss still shows the spinner it always did.
    const hit = peekKsbProfile(programmeLookup);
    if (hit) {
      setKsbs(hit.results as Ksb[]);
      setLoadedProfileKey(profileKey);
      setLoadError(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    setLoadError(null);
    fetchKsbProfile(programmeLookup)
      .then((res) => {
        if (cancelled || sessionVersion !== session.current) return;
        setKsbs(res.results as Ksb[]);
        setLoadedProfileKey(profileKey);
      })
      .catch((e: Error) => { if (!cancelled && sessionVersion === session.current) setLoadError(e.message); })
      .finally(() => { if (!cancelled && sessionVersion === session.current) setLoading(false); });
    return () => { cancelled = true; };
  }, [programmeLookup, profileKey, managed, sessionVersion, profileRetry]);

  const currentProfile = !loading && !loadError && loadedProfileKey === profileKey ? profileKsbs : null;
  const catalogueMatches = !radarCatalogue?.data || radarCatalogue.data.programmeId === coverageProgramme;
  const referenceGrouping = useMemo(() => {
    if (managed) return catalogueMatches ? radarCatalogue?.grouping : null;
    const error = loadError || modules?.error;
    if (pcp) return resolvePcpRadar(currentProfile, modules?.data, error);
    if (mm) return resolveMmRadar(currentProfile, modules?.data, error);
    if (me) return resolveMeRadar(currentProfile, modules?.data, error);
    if (apm) return resolveApmRadar(currentProfile, modules?.data, error);
    return null;
  }, [managed, catalogueMatches, radarCatalogue?.grouping, pcp, mm, me, apm, currentProfile, modules?.data, modules?.error, loadError]);
  const grouping = useMemo(() => managed ? referenceGrouping : retainProfileQuestions(referenceGrouping,
    currentProfile, impact, coverageProgramme), [managed, referenceGrouping, currentProfile, impact, coverageProgramme]);
  const mappedModules = useMemo(() => bindImpactModules(grouping?.modules ?? [], grouping?.questions ?? [],
    impact, coverageProgramme, sr.standardId ?? ''),
  [grouping, impact, coverageProgramme, sr.standardId]);
  // Hard mappings identify which cards can change. Django evaluates the full rule.
  const screeningQuestions = useMemo(() => new Map(mappedModules.map(module => {
    const codes = new Set(module.impact?.status === 'ready' ? module.impact.ksbs
      .filter(ksb => (ksb.weight?.hard_count ?? 0) > 0).map(ksb => ksb.code) : []);
    return [module.id, module.questions.filter(question => question.codes.some(code => codes.has(code))).map(question => question.id)];
  })), [mappedModules]);
  const answerScope = JSON.stringify([sessionVersion, userId, isCommercial, readOnly, programmeLookup, draft.programmeChangeRevision]);
  const autosave = useRadarAutosave(answerScope, ratings => saveRadarRatings(ratings,
    Boolean(moduleBased && (radarImpactLoading || impactError)) ||
    [...screeningQuestions.values()].some(questions => questions.some(id => id in ratings))));
  const answerLevel = (id: string) => autosave.ratings[id] ?? sr.assessments[id]?.level ?? null;
  const verifiedCoverage = impact?.programmeId === coverageProgramme && impact?.status === 'ready'
    && mappedModules.every(module => module.impact?.status === 'ready');
  // The assessment's published questions remain authoritative. A new local
  // revision can cover fewer unique KSBs than the original questionnaire.
  const ksbs = useMemo(() => {
    if (!grouping) return managed ? [] : currentProfile ?? [];
    const seen = new Set<string>();
    return grouping.questions.filter((question) => {
      if (seen.has(question.id)) return false;
      seen.add(question.id);
      return true;
    });
  }, [grouping, managed, currentProfile]);
  const coverageById = useMemo(() => {
    const byId = new Map<string, string[]>();
    for (const module of mappedModules) {
      if (module.impact?.status !== 'ready') continue;
      for (const question of module.questions) {
        const modules = byId.get(question.id) ?? [];
        if (!modules.includes(module.title)) modules.push(module.title);
        byId.set(question.id, modules);
      }
    }
    return byId;
  }, [mappedModules, impact]);
  const coverageByCode = useMemo(() => new Map(mappedModules.filter((module) => module.impact?.status === 'ready')
    .flatMap((module) => module.questions.flatMap((question) => question.codes.map((code) => [code, module.title] as const)))), [mappedModules, impact]);
  const moduleCoverage = useMemo(() => mappedModules.map((module) => ({
    id: module.id, title: module.title,
    screening: module.impact?.status === 'ready' ? module.impact.screening : undefined,
    pending: screeningQuestions.get(module.id)?.some(id => id in autosave.ratings),
  })), [mappedModules, screeningQuestions, autosave.ratings]);
  // An unrated row per competency is seeded by WizardProvider rather than here:
  // completeness is judged for every step at once, so a learner who never opens
  // this one must still show it as outstanding.

  const catalogueVersion = radarCatalogue?.data?.catalogue?.version || (coverageProgramme && sr.catalogueVersions?.[coverageProgramme]);
  const referenceVersion = useMemo(() => JSON.stringify(ksbs.map(ksb =>
    [ksb.id, ksb.catalogueKsbId, ksb.standard, ksb.standardVersion, ksb.codes, ksb.title])), [ksbs]);
  const uiKey = `skillsRadar.${JSON.stringify([sessionVersion, userId, isCommercial, readOnly, coverageProgramme,
    programmeLookup, draft.programmeChangeRevision, catalogueVersion || referenceVersion])}`;
  const [dialogState, setDialogState] = useState<{ key: string; value: RatingDialog | null }>();
  const dialog = dialogState?.key === uiKey ? dialogState.value : getStepState<RatingDialog>(`${uiKey}.dialog`) ?? null;
  const setDialog = useCallback((value: RatingDialog | null) => {
    setStepState(`${uiKey}.dialog`, value);
    setDialogState({ key: uiKey, value });
  }, [setStepState, uiKey]);
  const [categoryState, setCategoryState] = useState<{ key: string; value: KsbCategory }>();
  const activeCategory = categoryState?.key === uiKey ? categoryState.value : getStepState<KsbCategory>(`${uiKey}.category`) ?? 'Knowledge';
  const setActiveCategory = useCallback((next: KsbCategory) => {
    setStepState(`${uiKey}.category`, next);
    setCategoryState({ key: uiKey, value: next });
  }, [setStepState, uiKey]);
  const revealedAttempt = useRef(0);
  useEffect(() => {
    if (!validationAttempt || revealedAttempt.current === validationAttempt || !showErrors || readOnly || !ksbs.length) return;
    revealedAttempt.current = validationAttempt;
    // Only one category is mounted at a time. Reveal the first unanswered
    // category so the shared wizard focus can find its actual control.
    const first = CATEGORIES.flatMap(({ kind }) => ksbs.filter((ksb) => categoryOf(ksb) === kind))
      .find((ksb) => sr.assessments[ksb.id]?.level == null);
    if (first) setActiveCategory(categoryOf(first));
  }, [validationAttempt, showErrors, readOnly, ksbs, sr.assessments, setActiveCategory]);
  const visibleQuestions = useMemo(() => ksbs.map((ksb, index) => ({ ksb, index }))
    .filter(({ ksb }) => categoryOf(ksb) === activeCategory)
    .sort((a, b) => {
      const first = codeNumber(a.ksb, activeCategory);
      const second = codeNumber(b.ksb, activeCategory);
      if (first === null || second === null) return first === null && second === null
        ? a.index - b.index : first === null ? 1 : -1;
      return first - second || a.index - b.index;
    }), [ksbs, activeCategory]);
  const position = dialog ? ksbs.findIndex(ksb => ksb.id === dialog.questionId) : -1;
  const openIndex = position < 0 ? null : position;
  const visiblePosition = openIndex == null ? -1 : visibleQuestions.findIndex(({ index }) => index === openIndex);
  const work = dialog?.answer ?? workingFrom();
  const setWork = (next: SetStateAction<WorkingAnswer>) => {
    if (dialog && openIndex !== null) setDialog({ ...dialog, answer: typeof next === 'function' ? next(work) : next });
  };
  useEffect(() => {
    if (dialog && ksbs.length && openIndex === null) setDialog(null);
  }, [dialog, ksbs.length, openIndex, setDialog]);
  useLayoutEffect(() => {
    if (openIndex === null || readOnly) return;
    return registerStepLeaveGuard('Confirm or cancel the open Skills Radar answer before leaving.');
  }, [openIndex, readOnly, registerStepLeaveGuard]);
  const registerRadarNavigation = useContext(RadarNavigationContext);
  useLayoutEffect(() => {
    if (autosave.pending) return registerRadarNavigation?.(autosave.flush);
  }, [autosave.pending, autosave.flush, registerRadarNavigation]);
  useEffect(() => {
    if ((openIndex === null && !autosave.pending) || readOnly) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [openIndex, autosave.pending, readOnly]);

  const answeredCount = useMemo(
    () => ksbs.filter((k) => autosave.ratings[k.id] ?? sr.assessments[k.id]?.level).length,
    [ksbs, sr.assessments, autosave.ratings]
  );

  const pendingReview = !readOnly && !isCommercial && reviewMatches(cohortReview, coverageProgramme, cohortId) &&
    cohortReview?.status === 'pending' && !cohortReview.skillsRadarReviewed;
  const canReview = pendingReview && review?.key === reviewKey && !reviewBusy && !reviewError &&
    ksbs.length > 0 && answeredCount === ksbs.length && !autosave.pending && !impactError && impact?.status === 'ready' && !radarImpactLoading &&
    impact.cohortId === cohortReview?.current?.cohortId;
  const confirmReview = async () => {
    const target = cohortReview?.current;
    if (!canReview || !target || !cohortReview) return;
    const requestId = reviewRequest.current;
    const active = () => requestId === reviewRequest.current && sessionVersion === session.current;
    setReviewBusy(true);
    try {
      await saveIlr({ skillsRadarCheckpoint: true });
      if (!active()) return;
      const latest = await getCohortReview(userId, true);
      if (!active()) return;
      setReview({ key: reviewKey, data: latest });
      if (!reviewMatches(latest, coverageProgramme, target.cohortId) || latest.status !== 'pending' || latest.skillsRadarReviewed) return;
      if (latest.reason !== cohortReview.reason || latest.previous?.cohortId !== cohortReview.previous?.cohortId ||
          ('at' in latest ? latest.at : undefined) !== ('at' in cohortReview ? cohortReview.at : undefined)) return;
      const saved = await acknowledgeCohortReview(userId, 'skillsRadar', target.cohortId);
      if (active()) setReview({ key: reviewKey, data: saved });
    } catch (reason) {
      if (active()) setReviewError(reason instanceof Error ? reason.message : 'Could not save the review.');
    } finally {
      if (active()) setReviewBusy(false);
    }
  };

  const open = (index: number) => {
    const ksb = ksbs[index];
    if (!ksb) return;
    setActiveCategory(categoryOf(ksb));
    setDialog({ questionId: ksb.id, answer: { ...workingFrom(sr.assessments[ksb.id]), level: answerLevel(ksb.id) } });
  };

  const confirm = () => {
    if (readOnly || openIndex == null || !work.level) return;
    const questionId = ksbs[openIndex].id;
    if (work.level !== answerLevel(questionId)) autosave.confirm(questionId, work.level);
    // Continue within the selected category; the learner chooses the next tab.
    const nextIndex = visiblePosition < 0 ? undefined : visibleQuestions[visiblePosition + 1]?.index;
    if (nextIndex != null) {
      open(nextIndex);
    } else {
      setDialog(null);
    }
  };

  const openKsb = openIndex != null ? ksbs[openIndex] : null;
  const highRating = isHighRating(work.level);

  const renderQuestion = (ksb: Ksb, i: number) => {
    const level = answerLevel(ksb.id);
    const actionLabel = readOnly ? 'View' : level !== null ? 'Edit' : learnerPresentation ? 'Assess' : 'Answer';
    const meta = competenceMeta(level);
    const score = competenceScore(level);
    const linkedModules = coverageById.get(ksb.id) ?? ksb.codes.flatMap((code) => coverageByCode.has(code) ? [coverageByCode.get(code)!] : []);
    const coverageLabel = linkedModules.length ? null : radarImpactLoading ? 'Loading module coverage…'
      : verifiedCoverage ? 'Not covered by your selected modules' : 'Mapping unavailable';
    // After a refused Next, every competency still to rate is marked.
    const unrated = showErrors && !readOnly && !level;
    return (
      <div key={ksb.id} role="row" className={`${styles.row}${unrated ? ` ${styles.unrated}` : ''}`}>
        <span role="cell" className={styles.description}>
          <span className={styles.number}>{i + 1}.</span>
          <span><span className={styles.question}>{ksb.codes.join(', ')} {ksb.title}</span>
            <span className={styles.meta}>{ksb.theme} &middot; {ksb.kind}</span>
          </span>
        </span>
        <div role="cell" className={styles.coverageCell}>
          <span className={styles.mobileLabel}>Covered by Modules</span>
          <div className={styles.chips}>{linkedModules.map((name) =>
            <span key={name} className={styles.chip}>{name}</span>
          )}</div>
          {coverageLabel && <span className="text-foreground-400">{coverageLabel}</span>}
        </div>
        <div role="cell" className={styles.answerCell}>
          <span className={styles.mobileLabel}>Answer</span>
        {score != null && meta ? (
          <span className={`text-[11px] font-bold w-7 h-7 rounded-full flex items-center justify-center shrink-0 ${meta.tintBg} ${meta.tintText}`} title={meta.label}>
            {score}
          </span>
        ) : unrated ? (
          <span id={`ksb-${ksb.id}-error`} className="text-[11px] text-red-600 shrink-0">Please answer</span>
        ) : (
          <span className={`rounded-full px-2 py-1 text-[11px] font-medium shrink-0 ${UNRATED_COMPETENCE.tintBg} ${UNRATED_COMPETENCE.tintText}`}>Not rated</span>
        )}
        {readOnly && isHighRating(level) && <HighRatingFlag />}
        <button
          onClick={() => open(i)}
          aria-label={moduleBased ? `${actionLabel} ${ksb.codes[0]}` : undefined}
          aria-invalid={unrated || undefined}
          aria-describedby={unrated ? `ksb-${ksb.id}-error` : undefined}
          className={`${btnSecondary} ${styles.action}${unrated ? ' !border-red-500' : ''}`}
        >
          <AppIcon className={readOnly ? 'ri-eye-line' : 'ri-edit-line'} />{actionLabel}
        </button>
        </div>
      </div>
    );
  };

  return (
    <div className={styles.radar}>
      <StepHeading
        title={t('block.skillsRadar.title')}
        subtitle={programmeLabel || 'No programme assigned'}
      />
      <p className={styles.pageDescription}>{readOnly
        ? "The Skills Radar records the learner's self-assessed knowledge, skills and behaviours (KSBs). Their responses help inform the initial assessment, identify potential prior learning and support an individualised training plan."
        : 'The Skills Radar helps us understand the knowledge, skills and behaviours (KSBs) you already have from previous education, training and work experience. Your answers help us identify prior learning and tailor your apprenticeship training plan.'}</p>
      {compactLearnerHeader && programmeLabel && <p className="mt-2 text-sm font-medium text-foreground-700">Programme: {programmeLabel}</p>}

      {loading && <RowsSkeleton rows={4} avatar={false} className="py-4" />}
      {!loading && loadError && (
        <div role="alert" className={styles.impactError}>
          <span>{loadError}</span>
          <button type="button" onClick={managed ? retryRadarCatalogue : () => setProfileRetry(n => n + 1)}>Retry questions</button>
        </div>
      )}
      {grouping && !loading && !loadError && (grouping.status !== 'ready' || grouping.message) && (
        <p role={grouping.status === 'loading' ? 'status' : 'alert'} className="my-4 text-sm text-foreground-700">{grouping.message}</p>
      )}
      {!moduleBased && !loading && !loadError && ksbs.length === 0 && (
        <div className="py-6">
          <EmptyState text={
            programme
              ? `No competencies have been authored for ${programme} yet. Please contact your programme team.`
              : 'This learner has no programme assigned, so there are no competencies to rate.'
          } />
        </div>
      )}

      {ksbs.length > 0 && <div className={styles.completion} role="status">
        <span className={styles.completionValue}>{answeredCount} of {ksbs.length}</span>
        <span>KSBs answered</span>
      </div>}
      {pendingReview && (
        <div className="my-4 rounded-lg border border-amber-300 bg-amber-50 p-4" role="status">
          <p>{cohortReview.reason === 'pathway_changed' ? 'Your pathway or module choices changed. Review affected Skills Radar answers and module results. Your home cohort is unchanged.' : cohortReview.reason === 'programme_changed' ? 'Your programme has changed. Complete and review Skills Radar for your new programme.' : <>Your cohort changed from {cohortReview.previous?.cohortName} to {cohortReview.current?.cohortName}. Review your answers and module results for the new cohort.</>}</p>
          <button type="button" className={`${btnPrimary} mt-3`} disabled={!canReview}
            onClick={confirmReview}>Confirm Skills Radar review</button>
        </div>
      )}
      {reviewError && <p role="alert" className="mt-2 text-sm text-red-700">{reviewError}{' '}
        <button type="button" className="underline" onClick={() => setReviewRetry(retry => retry + 1)}>Retry</button>
      </p>}

      {impact?.coverageScope === 'cohort' && !verifiedCoverage && <p role="status" className="mb-4 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
        {impact.status === 'unavailable' && impact.programmeId === coverageProgramme && impact.message
          ? impact.message : 'Module coverage cannot be verified for your current programme and cohort. Please contact the enrolment team.'} Your KSB answers are preserved.
      </p>}
      {impactError && <div role="alert" className={styles.impactError}>
        <span>We couldn’t load module results right now. Your answers are still saved.</span>
        <button type="button" onClick={retryRadarImpact}>Retry</button>
      </div>}
      {autosave.error && <div role="alert" className={styles.impactError}>
        <span>{autosave.resultFailed ? autosave.error : `Couldn’t save your latest ratings. ${autosave.error}`}</span>
        <button type="button" onClick={autosave.retry}>{autosave.resultFailed ? 'Retry module results' : 'Retry save'}</button>
        {!autosave.resultFailed && <button type="button" onClick={autosave.discard}>Discard unsaved changes</button>}
      </div>}
      {moduleCoverage.length > 0 && <section aria-labelledby="module-results-heading" className={styles.moduleCoverage}>
        <h3 id="module-results-heading" className={styles.moduleTitle}>Your prior knowledge by module</h3>
        <p className={styles.moduleIntro}>Your answers may indicate prior learning for an assessor to review. This is not an RPL decision.</p>
        <div className={styles.moduleGrid}>{moduleCoverage.map((module) => {
          const status = impactError ? 'unavailable' : module.screening?.status ?? 'unavailable';
          return <article key={module.id} aria-busy={Boolean(module.pending && !autosave.error)} className={`${styles.moduleCard} ${status === 'unavailable' ? styles.moduleCardUnavailable : ''}`}>
            <div className={styles.moduleHeading}>
              <h4 className={styles.moduleName}>{module.title}</h4>
            </div>
            <p aria-live="polite" className={`${styles.moduleStatus} ${status === 'potential' ? styles.moduleStatusPotential : ''}`}>
              {module.pending && <span className="sr-only">Last confirmed result. </span>}
              {radarImpactLoading ? 'Loading…' : status === 'potential' ? 'Potential Prior Learning' : status === 'none' ? 'No indication yet' : 'Not available yet'}
            </p>
            <div className={styles.moduleUpdate} aria-hidden={!module.pending || undefined}>
              {module.pending && <>
                {!autosave.error && <AppIcon className="ri-loader-4-line motion-safe:animate-spin" aria-hidden="true" />}
                <span>{autosave.error ? autosave.resultFailed ? 'Update failed' : 'Rating changes not saved' : 'Updating…'}</span>
              </>}
            </div>
          </article>;
        })}</div>
      </section>}

      {ksbs.length > 0 && (grouping?.status === 'ready' || !moduleBased) &&
        <div role="tablist" aria-label="KSB categories" className={styles.categoryTabs}>
          {CATEGORIES.map(({ kind, label }, index) => <button key={kind} id={`ksb-tab-${kind.toLowerCase()}`}
            type="button" role="tab" aria-selected={activeCategory === kind} aria-controls="skills-radar-ksb-table"
            className={`${styles.categoryTab} ${activeCategory === kind ? styles.categoryTabActive : ''}`}
            onClick={() => setActiveCategory(kind)}
            onKeyDown={event => {
              const current = CATEGORIES.findIndex(item => item.kind === activeCategory);
              const next = event.key === 'ArrowRight' ? (current + 1) % CATEGORIES.length
                : event.key === 'ArrowLeft' ? (current + CATEGORIES.length - 1) % CATEGORIES.length
                : event.key === 'Home' ? 0 : event.key === 'End' ? CATEGORIES.length - 1 : index;
              if (next !== index) { event.preventDefault(); setActiveCategory(CATEGORIES[next].kind);
                document.getElementById(`ksb-tab-${CATEGORIES[next].kind.toLowerCase()}`)?.focus(); }
            }}>{label}</button>)}
        </div>}

      {/* One assessment row per stable KSB ID, for both learner and staff views. */}
      {(grouping?.status === 'ready' || !moduleBased) && <div id="skills-radar-ksb-table" role="table" aria-label="Skills assessments" className={styles.table}>
        <div role="row" className={styles.tableHeader}>
          <span role="columnheader">SKILL DESCRIPTION</span>
          <span role="columnheader">COVERED BY MODULES</span>
          <span role="columnheader">ANSWER</span>
        </div>
        {visibleQuestions.map(({ ksb, index }) => renderQuestion(ksb, index))}
      </div>}

      {!readOnly && answeredCount < ksbs.length && (
        <button className={`${btnPrimary} mt-4`} onClick={() => open(ksbs.findIndex((k) => !answerLevel(k.id)))}>
          <AppIcon className="ri-play-line" />{answeredCount === 0 ? 'Start assessment' : 'Continue assessment'}
        </button>
      )}

      {/* Question modal */}
      {openIndex != null && openKsb && (
        <Modal
          title={`Question ${openIndex + 1} of ${ksbs.length}`}
          onClose={() => setDialog(null)}
          size="max-w-3xl"
          /* Each question starts at the top rather than inheriting the last scroll. */
          scrollResetKey={openIndex}
          footer={
            readOnly ? (
              <button className={btnSecondary} onClick={() => setDialog(null)}>Close</button>
            ) : (
              <>
                <button className={btnSecondary} onClick={() => setDialog(null)}>Cancel</button>
                <button className={btnPrimary} onClick={confirm} disabled={!work.level}>
                  <AppIcon className="ri-check-line" />{visiblePosition >= 0 && visiblePosition < visibleQuestions.length - 1 ? 'Confirm & next' : 'Confirm'}
                </button>
              </>
            )
          }
        >
          {/* Position within the questionnaire */}
          <div className="h-1.5 bg-background-200 rounded-full overflow-hidden mb-4">
            <div className={styles.progressFill} style={{ width: `${((openIndex + 1) / ksbs.length) * 100}%` }} />
          </div>

          <p className="text-[14px] text-foreground-900 mb-4">
            <span className="font-semibold mr-1.5">{openIndex + 1}.</span>
            {openKsb.codes.join(', ')} {openKsb.title}
          </p>

          {!readOnly && highRating && (
            <div role="status" aria-live="polite" className={styles.priorLearningNotice}>
              <Info aria-hidden="true" />
              <div>
                <strong>Potential Prior Learning</strong>
                <p>Your rating suggests you may already have relevant knowledge or experience that could be considered during your initial assessment.</p>
                <p>If you already meet many of the apprenticeship requirements, this may affect how much new training you need and, in some cases, the suitability or funding eligibility of the apprenticeship.</p>
              </div>
            </div>
          )}

          <div className="border border-foreground-200/70 rounded-lg overflow-hidden mb-4">
            <p className="text-[12px] font-medium text-foreground-700 px-3 py-2 bg-background-100/60 border-b border-foreground-100">
              {t('block.skillsRadar.choose')}
            </p>
            <div className="divide-y divide-foreground-100">
              {COMPETENCE_LEVELS.map((lvl) => {
                const selected = work.level === lvl.level;
                return (
                  <label
                    key={lvl.level}
                    className={`flex items-center gap-3 px-3 py-2.5 transition-smooth ${readOnly ? '' : 'cursor-pointer hover:bg-background-50'} ${selected ? lvl.tintBg : ''}`}
                  >
                    <input
                      type="radio"
                      name={`competence-${openKsb.id}`}
                      checked={selected}
                      disabled={readOnly}
                      onChange={() => setWork((w) => ({ ...w, level: lvl.level }))}
                      className="accent-primary-500 shrink-0"
                    />
                    <span className="flex-1 text-[12px] text-foreground-700">
                      <span className={`font-semibold ${selected ? lvl.tintText : 'text-foreground-800'}`}>{lvl.label}</span>
                      {' '}{lvl.help}
                    </span>
                    <span className={`text-[11px] font-bold w-7 h-7 rounded-full flex items-center justify-center shrink-0 ${lvl.tintBg} ${lvl.tintText}`}>
                      {lvl.score}
                    </span>
                  </label>
                );
              })}
            </div>
          </div>

          {readOnly && highRating && (
            <div role="status" className="mb-4 flex items-start gap-2.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5">
              <Flag aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
              <p className="text-[12px] leading-relaxed text-amber-800">
                <span className="font-semibold">Flagged: the learner rated this above {FLAG_ABOVE_SCORE}.</span>{' '}
                This self-assessment does not determine eligibility or RPL. Review any existing evidence through the normal assessment process.
              </p>
            </div>
          )}

          {readOnly && <div className="mb-4">
            <label htmlFor={`competence-note-${openKsb.id}`} className="block text-[12px] font-medium text-foreground-700 mb-1.5">
              {t('block.skillsRadar.note')}:
            </label>
            <textarea
              id={`competence-note-${openKsb.id}`}
              rows={3}
              value={work.note}
              readOnly
              className={inputClass}
            />
          </div>}

          {readOnly && <div>
            <label className="block text-[12px] font-medium text-foreground-700 mb-1.5">{t('block.skillsRadar.upload')}</label>
            {work.evidenceFiles.length === 0 ? (
              <EmptyState text="No evidence uploaded" />
            ) : (
              <FileList
                files={work.evidenceFiles.map((n, i) => ({ id: `${n}-${i}`, name: n }))}
                emptyText="No evidence uploaded"
              />
            )}
          </div>}
        </Modal>
      )}
    </div>
  );
}
