import { ddmmToIso, ageFromDob, WizardContext, useWizard, type WizardContextValue } from './WizardContext.helpers';
import { RadarResultError } from './RadarNavigation';
import { createContext, useContext, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import {
  fetchExtendedIlr,
  peekExtendedIlr,
  saveExtendedIlr,
  saveSkillsRadarRatings,
  type ExtendedIlrResponse,
  type LearnerKind,
} from '@/api/extendedIlr';
import { uploadEnrolmentDocument } from '@/api/enrolmentDocuments';
import { fetchKsbProfile } from '@/api/curriculum';
import { fetchWizardLayout, peekWizardLayout } from '@/api/wizardLayout';
import { fetchInclusionStatus } from '@/api/wizardInclusion';
import { fetchContractOnboarding } from '@/api/contractOnboarding';
import { importPlrPdf } from '@/api/plrPdfPreview';
import { confirmPlrCvName, importCvQualifications, type CvNameCheck, type CvPlrImportResult } from '@/api/cvJobDocuments';
import { useCvAnswerReview } from './useCvAnswerReview';
import { cvDocumentsSnapshot } from './stepSnapshots';
import type { IlrLearnerRecord, IlrFieldPolicy } from '@/api/ilrLearnerRecord';
import { layoutForLearner, resolveLayout, visibleSteps } from './layout/resolve';
import { WizardTextsContext } from './layout/textsContext';
import { changedWizardSections, changedWizardAnswerFields, samePersistedWizardDraft, sameIlrAnswers, withoutProtectedIlrFields } from './persistedDraft';
import { signedIlrComplete, submittedModuleProposal } from './validation';
import type { CustomAnswer, LayoutStep, WizardLayout } from './layout/types';
import { type WizardBoard, type IlrForm, type Ksb, type WizardDraft } from '../types';
import { useSuitability } from '@/features/programme-suitability/useSuitability';
import { useModulesConfiguration } from '@/features/programme-suitability/modules/useModulesConfiguration';
import { moduleSelectionComplete, selectionFingerprint, type ProgrammeModuleSelection, type ModulesState } from '@/features/programme-suitability/modules/configuration';
import { saveModuleSelection } from '@/features/programme-suitability/modules/api';
import { invalidateWizardLearningReads, invalidateYourModules } from '@/features/programme-suitability/api';
import { invalidateCachedResource, onCachedResourceScopeChange } from '@/api/cachedRequest';
import { ModuleSaveQueue } from '@/features/programme-suitability/modules/moduleSaveQueue';
import { fillBlankFields, mergeFields, preserveEdits } from './prefill';
import { isPcpRadar, radarProfileProgramme, resolvePcpRadar } from '@/features/programme-suitability/skills-radar/allocation';
import { isMmRadar, mmRadarProfileProgramme, resolveMmRadar } from '@/features/programme-suitability/skills-radar/marketingManager';
import { isMeRadar, meRadarProfileProgramme, resolveMeRadar } from '@/features/programme-suitability/skills-radar/marketingExecutive';
import { isApmRadar, isApmStaffReview, apmRadarProfileProgramme, resolveApmRadar } from '@/features/programme-suitability/skills-radar/associateProjectManager';
import { useCatalogue } from '@/features/programme-suitability/skills-radar/catalogue/useCatalogue';
import { catalogueQuestions } from '@/features/programme-suitability/skills-radar/catalogue/runtime';
import { getModuleImpact } from '@/features/programme-suitability/skills-radar/catalogue/api';
import { SCREENING_RULE_CHANGED } from '@/features/programme-suitability/skills-radar/catalogue/screeningRefresh';
import { assessmentQuestionIds, bindImpactModules, impactResolutionKey, retainProfileQuestions, type ModuleImpact } from '@/features/programme-suitability/skills-radar/moduleImpact';

function emptyIlr(firstNames: string, surname: string): IlrForm {
  return {
    contact: { byPost: null, byPhone: null, byEmail: null },
    nextOfKin: { fullName: '', relationship: '', email: '', phone: '', sameAddressAsLearner: null, postcode: '', address: '' },
    eligibility: {
      employedInEngland: null, countryOfResidence: '', ukEeaNational: null, nationality: '', residencyStatus: '',
      residentPrev3Years: null, yearsInUk: undefined, requiresWorkPermit: null, evidenceDescription: '', evidenceFiles: [],
    },
    employer: { organisationName: '', postcode: '', address: '', city: '', lineManagerName: '', lineManagerEmail: '', lineManagerPhone: '' },
    otherTraining: { attended12m: null, completedWhen: '' },
    circumstances: { caringResponsibilities: '', other: '', careLeaver: null },
    understanding: { programmeUnderstanding: '', careerProgression: '' },
    additionalInformation: { jobRoleRelevance: '', residenceNotForFullTimeEducation: '', residenceForFullTimeEducation: null, ehcp: '', otherNames: '' },
    additional: { aged16to18: null, aged19to24: null },
    media: { consent: null },
    declarations: {
      plrShared: null, dfeContact: null, epaoDetails: null, kbcHoldsCerts: null, infoAccurate: null,
      over50PercentEngland: null, atLeast50PercentEngland: null, wageRateBand: '', knownByOtherName: null, plrAccessAware: null,
    },
    // Pre-fill the declaration name from the learner record; the signature and
    // date stay empty until someone actually signs.
    learnerSignature: { firstNames, surname, date: '' },
    providerSignature: { printName: '', date: '' },
  };
}

function makeInitialDraft(b: WizardBoard, isCommercial = false): WizardDraft {
  const parts = b.user.name.split(' ');
  const first = parts[0] ?? '';
  const last = parts.slice(1).join(' ');
  const iso = ddmmToIso(b.contact.dob);
  return {
    // Older submitted drafts predate per-step review markers. Submission is
    // evidence that these content pages were passed in the saved journey.
    ...(['submitted', 'completed'].includes(String(b.programme?.onboardingStatus).toLowerCase()) ? {
      completedContentSteps: Object.fromEntries([
        'introduction', 'before-you-begin', 'plr', 'skills-radar', 'your-modules',
        'initial-assessments', 'next-steps', 'programme-suitability',
      ].map(slug => [slug, true])),
    } : {}),
    // Age is derived from the DOB, so a learner whose record already carries one
    // arrives with the field filled — it is read-only and could not be answered
    // by hand otherwise.
    personalDetails: {
      firstName: first, lastName: last, email: b.contact.email, phone: b.contact.phone,
      address: isCommercial ? '' : b.contact.address ?? '',
      ...(!isCommercial ? {
        country: b.contact.country ?? '', currentPostcode: b.contact.currentPostcode ?? '',
        addressLine1: b.contact.addressLine1 ?? '', addressLine2: b.contact.addressLine2 ?? '',
        addressLine3: b.contact.addressLine3 ?? '', addressLine4: b.contact.addressLine4 ?? '',
      } : {}),
      dob: iso, age: ageFromDob(iso), sex: '',
      ...(!isCommercial && (b.contact.title || b.contact.titleRequired !== false) ? { title: b.contact.title || '' } : {}),
    },
    // ILR Learner Details. Benefits require an explicit learner answer.
    ilrDetails: {
      yearsAtAddress: null, sinceBirth: null, niNumber: '', niApplied: null,
      legalSex: '', pronouns: '', ethnicity: '', longTermDisability: null,
      ...(!isCommercial ? { healthConditionCodes: [], primaryHealthConditionCode: '', additionalSupportDetails: '' } : {}),
      highestQualification: '',
      employmentStatus: '', employmentStartDate: '', jobTitle: '', selfEmployed: null,
      fullTimeEducation: null, ...(!isCommercial ? { workingHoursPerWeek: '' } : {}),
      expectedLeavingDate: '', lengthOfUnemployment: '', volunteers: null,
      stateBenefits: '', benefitClaimBasis: '', signature: null, signatureDate: '',
    },
    // The standard is resolved from the learner's own programme by the Skills
    // Radar step (curriculum.ksb_profiles), so it isn't seeded to a fixed one.
    skillsRadar: { standardId: '', assessments: {} },
    ilr: emptyIlr(first, last),
    plr: { uln: '', records: [] },
    cvJob: {
      programmeUnderstanding: '', careerProgression: '', jobRoleRelevance: '',
      pmQualifications: '', experienceText: '', functionalSkillsEnrol: '',
      highestQualification: '', highestQualificationField: '', hasFieldQualification: null,
      highestFieldQualification: '', gcseEnglish: null, gcseMaths: null,
    },
    policies: { acknowledged: {} },
    contractOfServices: { complete: false, loading: true },
  };
}

/**
 * Fill blank Personal Details answers from what the learner's record already
 * holds — the phone, address, date of birth and signature a new apprentice
 * gives on their first sign-in, before this wizard opens.
 *
 * Blanks only: anything already answered in the wizard is kept. Applied after
 * the saved draft is merged, because that merge replaces personalDetails
 * wholesale and would otherwise drop the record's values again. Returns the
 * same object when there is nothing to fill, so an untouched draft still reads
 * as saved.
 */
function withRecordDefaults(d: WizardDraft, b: WizardBoard): WizardDraft {
  // Linked defaults are merged beneath saved answers centrally. Filling blanks
  // here would undo deliberate clearing of an already saved answer.
  if (b.contact.eligibilityLinked) return d;
  const pd = d.personalDetails;
  const c = b.contact;
  const blank = (v?: string) => !v || v.trim() === '';
  const fill: Partial<WizardDraft['personalDetails']> = {};
  if (blank(pd.phone) && !blank(c.phone)) fill.phone = c.phone;
  if (blank(pd.address) && !blank(c.address)) fill.address = c.address;
  if (blank(pd.dob)) {
    const iso = ddmmToIso(c.dob);
    if (iso) {
      fill.dob = iso;
      fill.age = ageFromDob(iso);
    }
  }
  if (pd.signature == null && !blank(c.savedSignature)) {
    fill.signature = c.savedSignature;
    // Keep an unknown historical signing date unknown; opening a page is not signing.
    fill.signatureDate = c.savedSignatureDate || undefined;
  }
  if (Object.keys(fill).length === 0) return d;
  return { ...d, personalDetails: { ...pd, ...fill } };
}

/**
 * Fold a saved ILR response onto a seeded draft.
 *
 * Extracted so the synchronous cache seed and the async hydration below cannot
 * drift: a returning learner must get exactly the same draft whether their
 * answers came from memory or from the wire.
 */
function mergeSaved(prev: WizardDraft, res: ExtendedIlrResponse): WizardDraft {
  const source = res.prefill ? mergeFields<WizardDraft>(prev, { ...res.prefill.draft, ilr: mergeFields(prev.ilr, res.prefill.answers) }) : prev;
  const next: WizardDraft = mergeFields<WizardDraft>(source, res.draft ?? {});
  // Merged per-section over the seeded blanks so a step added after this row was
  // saved still gets its defaults instead of coming back undefined.
  if (res.answers) next.ilr = mergeFields(source.ilr, res.answers);
  // Older versions stored these answers in Extended ILR. Display them in the
  // current CV step without changing signed ILR evidence or writing a migration.
  const legacyUnderstanding = next.ilr.understanding;
  const legacyAdditional = next.ilr.additionalInformation;
  const storedCv = res.draft?.cvJob ?? {};
  const legacyCvCustom = res.draft?.custom ?? {};
  const customKeys = {
    programmeUnderstanding: 'cf_understanding_of_the_programme',
    careerProgression: 'cf_career_progression',
    jobRoleRelevance: 'cf_job_role_and_the_programme',
  };
  const currentOrLegacy = (key: 'programmeUnderstanding' | 'careerProgression' | 'jobRoleRelevance', legacy?: string) => {
    if (Object.prototype.hasOwnProperty.call(storedCv, key)) return next.cvJob[key];
    const saved = legacyCvCustom[customKeys[key]];
    return typeof saved === 'string' ? saved : legacy || '';
  };
  next.cvJob = {
    ...next.cvJob,
    programmeUnderstanding: currentOrLegacy('programmeUnderstanding', legacyUnderstanding?.programmeUnderstanding),
    careerProgression: currentOrLegacy('careerProgression', legacyUnderstanding?.careerProgression),
    jobRoleRelevance: currentOrLegacy('jobRoleRelevance', legacyAdditional?.jobRoleRelevance),
  };
  const residency = res.prefill?.answers?.eligibility?.residentPrev3Years;
  if (typeof residency === 'boolean' && next.ilr.eligibility.residentPrev3Years == null) {
    next.ilr = { ...next.ilr, eligibility: { ...next.ilr.eligibility, residentPrev3Years: residency } };
  }
  // Recomputed rather than trusted: a row saved last year carries an age that is
  // now a year out of date, and rows written before age was derived may hold a
  // hand-typed value that never matched the DOB.
  if (!res.meta.ilrFinalisedAt && !res.meta.ilrLegacyReadOnly && next.personalDetails?.dob) {
    next.personalDetails = { ...next.personalDetails, age: ageFromDob(next.personalDetails.dob) };
  }
  // The Inclusion status comes from the Safeguarding database on every open,
  // never from a saved draft, which the learner could have written themselves.
  next.inclusion = prev.inclusion;
  next.programmeSuitability = prev.programmeSuitability;
  next.programmeModulesCompletion = prev.programmeModulesCompletion;
  next.contractOfServices = prev.contractOfServices;
  next.yourModulesReady = false;
  // Likewise the programme's KSB list: read from the curriculum, never saved.
  if (next.skillsRadar) next.skillsRadar = { ...next.skillsRadar, programmeKsbIds: prev.skillsRadar?.programmeKsbIds };
  return next;
}

export function WizardProvider({
  userId,
  isCommercial = false,
  board,
  readOnlyLearnerSteps = false,
  onFunctionalSkillsStatusSaved,
  recoverSavedAssessment = false,
  layout: layoutOverride,
  children,
}: {
  userId: string;
  isCommercial?: boolean;
  board: WizardBoard;
  /** Set on the staff wizard: learner-owned steps render read-only. */
  readOnlyLearnerSteps?: boolean;
  onFunctionalSkillsStatusSaved?: WizardContextValue['onFunctionalSkillsStatusSaved'];
  /** Learner portal: recover the assessment snapshot if its layout is unavailable. */
  recoverSavedAssessment?: boolean;
  /** Render this layout instead of the published one (the builder's preview). */
  layout?: WizardLayout;
  children: ReactNode;
}) {
  const kindForSeed: LearnerKind = isCommercial ? 'commercial' : 'apprenticeship';
  const [stepState] = useState(() => new Map<string, unknown>());
  const stateKey = useCallback((key: string) => `${kindForSeed}/${userId}:${key}`, [kindForSeed, userId]);
  const getStepState = useCallback(<T,>(key: string): T | undefined => stepState.get(stateKey(key)) as T | undefined, [stepState, stateKey]);
  const setStepState = useCallback((key: string, value: unknown) => { stepState.set(stateKey(key), value); }, [stepState, stateKey]);
  const clearStepState = useCallback((key: string) => { stepState.delete(stateKey(key)); }, [stepState, stateKey]);
  const stepGuards = useRef(new Set<{ message: string; blockBack: boolean }>());
  useEffect(() => onCachedResourceScopeChange(() => {
    stepState.clear();
    stepGuards.current.clear();
  }), [stepState]);
  const previousStepIdentity = useRef(`${kindForSeed}/${userId}`);
  useEffect(() => {
    const identity = `${kindForSeed}/${userId}`;
    if (previousStepIdentity.current === identity) return;
    previousStepIdentity.current = identity;
    stepState.clear();
    stepGuards.current.clear();
  }, [kindForSeed, userId, stepState]);
  const registerStepLeaveGuard = useCallback((message: string, blockBack = true) => {
    const guard = { message, blockBack };
    stepGuards.current.add(guard);
    return () => { stepGuards.current.delete(guard); };
  }, []);
  const stepLeaveMessage = useCallback((forward = false) =>
    [...stepGuards.current].find(guard => forward || guard.blockBack)?.message ?? null, []);
  const importTarget = useRef(`${kindForSeed}/${userId}`);
  importTarget.current = `${kindForSeed}/${userId}`;
  /**
   * The saved answers, if they are already in memory.
   *
   * The bootstrap primes this cache before the provider mounts, so on a normal
   * open — and on every revisit within the TTL — the wizard can hydrate on its
   * first frame. Read during render rather than in an effect precisely because
   * effects run after paint: hydrating there always cost one visible frame of
   * "Loading your answers…" for a draft that was never actually missing.
   */
  const seed = peekExtendedIlr(kindForSeed, userId);
  const [ulnAllowed, setUlnAllowed] = useState(seed?.meta.canEditUln === true);
  const ulnBaseline = useRef(seed?.draft?.plr?.uln ?? '');
  const canEditUln = readOnlyLearnerSteps && ulnAllowed;

  // `saved` is what the server holds; `filled` adds the record's values to its
  // blanks. Kept apart so the filled-in values count as unsaved (see
  // lastSavedDraft below) and are written on the next move, not only shown.
  const [initial] = useState(() => {
    const blank = makeInitialDraft(board, isCommercial);
    const saved = seed && (seed.answers || seed.draft || seed.prefill) ? mergeSaved(blank, seed) : blank;
    // Apprentices only: the first-sign-in screens that capture these are theirs.
    const recordDefaults = isCommercial || seed?.meta.ilrFinalisedAt || seed?.meta.ilrLegacyReadOnly ? saved : withRecordDefaults(saved, board);
    return { saved, recordDefaults, filled: fillBlankFields(recordDefaults, seed?.wizardPrefill ?? {}) };
  });
  const [draft, setDraft] = useState<WizardDraft>(initial.filled);
  const [savedModuleChoice, setSavedModuleChoice] = useState<ProgrammeModuleSelection | undefined>(initial.saved.programmeModules);
  const [moduleEditVersion, setModuleEditVersion] = useState(0);
  const [savedModuleEditVersion, setSavedModuleEditVersion] = useState(0);
  const moduleEditRef = useRef(0);
  const moduleSavedEditRef = useRef(0);
  const moduleRevisionRef = useRef(0);
  const moduleServerLoaded = useRef(false);
  const pathwayNavigation = useRef<((targetSlug: string, afterSave?: () => Promise<void>) => Promise<boolean>) | null>(null);
  const registerPathwayNavigation = useCallback((handler: (targetSlug: string, afterSave?: () => Promise<void>) => Promise<boolean>) => {
    pathwayNavigation.current = handler;
    return () => { if (pathwayNavigation.current === handler) pathwayNavigation.current = null; };
  }, []);
  const preparePathwayNavigation = useCallback((targetSlug: string, afterSave?: () => Promise<void>) => {
    if (!pathwayNavigation.current) return Promise.reject(new Error('Pathway choices are still loading. Please retry.'));
    return pathwayNavigation.current(targetSlug, afterSave);
  }, []);
  const moduleWriter = useRef<(selection: ProgrammeModuleSelection) => Promise<void>>(async () => {});
  const [moduleSaveQueue] = useState(() => new ModuleSaveQueue((selection) => moduleWriter.current(selection), () => {}));
  useEffect(() => () => { moduleSaveQueue.flushOnLeave(); }, [moduleSaveQueue]);
  // Read by the hydration effect, which is keyed on the learner rather than on
  // every new board object.
  const boardRef = useRef(board);
  boardRef.current = board;
  const [completedBySlug, setCompletedBySlug] = useState<Record<string, boolean>>({});
  const saveQueue = useRef<Promise<void>>(Promise.resolve());
  const loadFailed = useRef(false);
  const [ilrSaving, setIlrSaving] = useState(false);
  const [ilrSavedAt, setIlrSavedAt] = useState(() => seed?.meta.updatedAt ?? '');
  const [ilrFinalisedAt, setIlrFinalisedAt] = useState(() => seed?.meta.ilrFinalisedAt ?? '');
  const [ilrFieldPolicy, setIlrFieldPolicy] = useState<IlrFieldPolicy | undefined>(() => seed?.meta.ilrFieldPolicy);
  const [eligibilityAnswers, setEligibilityAnswers] = useState(() => seed?.prefill?.answers);
  const fieldPolicyRef = useRef(ilrFieldPolicy);
  fieldPolicyRef.current = ilrFieldPolicy;
  const [ilrCorrectionToken, setIlrCorrectionToken] = useState(() => seed?.meta.ilrCorrectionToken ?? '');
  const [ilrLegacyReadOnly, setIlrLegacyReadOnly] = useState(() => seed?.meta.ilrLegacyReadOnly ?? false);
  const [ilrCorrectionError] = useState('');
  const ilrState = useRef({ finalisedAt: ilrFinalisedAt, legacy: ilrLegacyReadOnly, token: ilrCorrectionToken });
  ilrState.current = { finalisedAt: ilrFinalisedAt, legacy: ilrLegacyReadOnly, token: ilrCorrectionToken };
  const [ilrFiling, setIlrFiling] = useState(false);
  // A cache hit means the answers are already in `draft`, so there is nothing to
  // wait for; the effect below still runs and is a no-op on the same payload.
  const [hydrated, setHydrated] = useState(Boolean(seed));
  const [plrChecking, setPlrChecking] = useState(false);
  const plrRetrying = useRef(false);
  const plrCheck = useMemo(() => ({
    checking: plrChecking,
    refresh: () => {
      if (plrRetrying.current) return;
      plrRetrying.current = true;
      setPlrChecking(true);
      fetchExtendedIlr(kindForSeed, userId, { force: true }).then((res) => {
        const plr = res.draft?.plr;
        if (!plr || plr.loadError || !Array.isArray(plr.records)) throw new Error('PLR unavailable');
        ulnBaseline.current = plr.uln;
        setUlnAllowed(res.meta.canEditUln === true);
        setDraft((prev) => ({ ...prev, plr: { ...plr, loadError: undefined } }));
      }).catch(() => {
        setDraft((prev) => ({ ...prev, plr: { ...prev.plr, loadError: 'Personal Learning Record could not be loaded. Please retry.' } }));
      }).finally(() => { plrRetrying.current = false; setPlrChecking(false); });
    },
  }), [kindForSeed, userId, plrChecking]);
  /** Whether the programme's competencies have been seeded (or settled as none). */
  const [ksbsSettled, setKsbsSettled] = useState(false);
  const [radarProfile, setRadarProfile] = useState<{ programme: string; ksbs: Ksb[] | null; error: string }>({ programme: '', ksbs: null, error: '' });

  // The published layout. Read from the cache on the first frame when it is
  // already there (as the saved answers are), otherwise the default layout
  // stands in until the request settles. A failed load keeps the default — the
  // wizard as it was before the builder existed — rather than blocking anyone.
  const [layoutPeek] = useState(() => (layoutOverride ? undefined : peekWizardLayout({ kind: kindForSeed, learnerId: userId })));
  const [publishedLayout, setPublishedLayout] = useState<WizardLayout | null>(() => layoutPeek?.layout ?? null);
  const [publishedVersion, setPublishedVersion] = useState<number | null>(() => layoutPeek?.version ?? null);
  const [publishedLayoutToken, setPublishedLayoutToken] = useState<string | null>(() => layoutPeek?.layoutToken ?? null);
  const [layoutSettled, setLayoutSettled] = useState(Boolean(layoutOverride || layoutPeek));
  useEffect(() => {
    if (layoutOverride) return;
    let cancelled = false;
    fetchWizardLayout({ kind: kindForSeed, learnerId: userId })
      .then((res) => { if (!cancelled) { setPublishedLayout(res.layout ?? null); setPublishedVersion(res.version); setPublishedLayoutToken(res.layoutToken ?? null); } })
      .catch(() => {
        // Not fatal: the default layout stays in place.
      })
      .finally(() => { if (!cancelled) setLayoutSettled(true); });
    return () => { cancelled = true; };
  }, [layoutOverride, kindForSeed, userId]);
  const layout = useMemo(
    () => layoutForLearner(resolveLayout(layoutOverride ?? publishedLayout ?? (publishedVersion === 0 ? { steps: [] } : null)), isCommercial),
    [layoutOverride, publishedLayout, publishedVersion, isCommercial]
  );
  const steps = useMemo(() => visibleSteps(layout), [layout]);
  const contractStepVisible = !isCommercial && steps.some(step => step.slug === 'contract-of-services');
  const checksContractProgress = layoutSettled && contractStepVisible && !layoutOverride;
  const [contractProgressAttempt, setContractProgressAttempt] = useState(0);
  const retryContractProgress = useCallback(() => setContractProgressAttempt(attempt => attempt + 1), []);
  useEffect(() => {
    if (!checksContractProgress) return;
    let cancelled = false;
    setDraft(previous => previous.contractOfServices?.error ? {
      ...previous, contractOfServices: { complete: false, loading: true },
    } : previous);
    const settle = (contractOfServices: NonNullable<WizardDraft['contractOfServices']>) => {
      if (cancelled) return;
      // The open Contract step can also deliver the status using the shared
      // request. Leave its verified status in place if it has already settled.
      setDraft(previous => previous.contractOfServices?.loading ? { ...previous, contractOfServices } : previous);
    };
    void fetchContractOnboarding(userId).then(status => settle({ complete: !status.required || status.complete }))
      .catch(error => settle({ complete: false, error: error instanceof Error ? error.message : 'Contract status is unavailable.' }));
    return () => { cancelled = true; };
  }, [checksContractProgress, contractProgressAttempt, userId]);
  const completed = useMemo(() => steps.map(step => Boolean(completedBySlug[step.slug])), [steps, completedBySlug]);
  // The assessment endpoint owns its saved configuration snapshot. A missing
  // or failed layout read must not hide a learner's existing result/modules.
  // Builder overrides remain local; staff/commercial fallback is unchanged.
  const loadSuitability = Boolean(layout.programmeSuitability) || (!isCommercial && !readOnlyLearnerSteps && !layoutOverride &&
    (publishedLayout !== null || recoverSavedAssessment) && layoutSettled &&
    steps.some(step => step.slug === 'programme-suitability'));
  const suitability = useSuitability(kindForSeed, userId, loadSuitability, publishedVersion,
    ['submitted', 'completed'].includes(String(board.programme?.onboardingStatus).toLowerCase()) || layout.programmeSuitability?.enabled === false);
  const modules = useModulesConfiguration(kindForSeed, userId, suitability.selectionConfirmed, publishedVersion, false, suitability.state?.selectedProgramme);
  const apmStaffReview = isApmStaffReview(readOnlyLearnerSteps, board.programme.name || '', suitability.state);
  // Unconfirmed staff reviews cannot use the learner modules endpoint (which
  // requires confirmation and may pin a snapshot). Read published metadata only.
  const reviewModules = useMemo<ModulesState | null>(() => apmStaffReview && !suitability.loading && !suitability.error && layout.programmeModules ? {
    configuration: layout.programmeModules, configurationVersion: publishedVersion,
    selectedProgramme: 'APM_L4', savedSelection: null,
  } : null, [apmStaffReview, suitability.loading, suitability.error, layout.programmeModules, publishedVersion]);
  const radarModulesData = apmStaffReview ? reviewModules : modules.data;
  const radarModulesError = apmStaffReview
    ? suitability.error || (layoutSettled && !suitability.loading && !reviewModules ? 'Published APM modules are unavailable. Reload the wizard to retry.' : '')
    : modules.error;
  useEffect(() => {
    if (!modules.data) return;
    moduleServerLoaded.current = true;
    moduleRevisionRef.current = modules.data.selectionRevision ?? 0;
    // A step-entry refresh may acknowledge another tab; keep unsaved edits.
    if (moduleEditRef.current !== moduleSavedEditRef.current) return;
    const saved = modules.data.savedSelection ?? undefined;
    setSavedModuleChoice(saved);
    setDraft((previous) => selectionFingerprint(previous.programmeModules) === selectionFingerprint(saved)
      ? previous : { ...previous, programmeModules: saved });
  }, [modules.data]);
  const modulesRequired = !['submitted', 'completed'].includes(String(board.programme?.onboardingStatus).toLowerCase()) && suitability.selectionConfirmed && suitability.state?.selectedProgramme === 'PCP_L6';
  const modulesComplete = Boolean(modules.data && modules.data.selectionComplete && !modules.error && savedModuleChoice && moduleEditVersion === savedModuleEditVersion &&
    selectionFingerprint(modules.data.savedSelection ?? undefined) === selectionFingerprint(savedModuleChoice) &&
    selectionFingerprint(draft.programmeModules) === selectionFingerprint(savedModuleChoice) &&
    moduleSelectionComplete(modules.data.configuration, savedModuleChoice, modules.data.configurationVersion));

  /**
   * The draft as it was last written to the server (or last read from it).
   *
   * saveIlr writes the other wizard answers in one row, so without this every
   * step change fired a full write even when the learner had typed nothing —
   * a step with no inputs at all (Introduction, Next Steps) would still spin
   * "Saving…" on the way out of it. Reference equality is the whole test:
   * every edit goes through setSection, which always builds a new object, so
   * an untouched draft is still the very same object that was saved.
   */
  const lastSavedDraft = useRef<WizardDraft | null>(null);
  const [cvQualificationsStatus, setCvQualificationsStatus] = useState<WizardContextValue['cvQualificationsStatus']>();
  const cvQualificationChecks = useRef(new Set<string>());
  const cvCheckGeneration = useRef(0);
  const [cvNameChecks, setCvNameChecks] = useState<Record<string, CvNameCheck>>({});
  const applyCvImportResult = useCallback(async (result: CvPlrImportResult, generation: number) => {
    const target = `${kindForSeed}/${userId}`;
    if (importTarget.current !== target) return;
    const nameCheck = result.nameCheck;
    if (nameCheck) {
      cvDocumentsSnapshot.invalidate(kindForSeed, userId);
      setCvNameChecks(checks => ({ ...checks, [nameCheck.documentId]: nameCheck }));
    }
    if (result.current === false || (!result.recordsCurrent && !result.records.length)) return;
    const apply = saveQueue.current.catch(() => {}).then(() => {
      if (importTarget.current !== target || generation !== cvCheckGeneration.current) return;
      const merge = (draft: WizardDraft): WizardDraft => {
        if (draft.plr.loadError) return draft;
        if (result.recordsCurrent) {
          const records = [...draft.plr.records.filter(record => record.source !== 'CV'), ...result.records];
          return { ...draft, plr: { ...draft.plr, records } };
        }
        const known = new Set(draft.plr.records.map(record => record.id));
        const added = result.records.filter(record => !known.has(record.id));
        return added.length ? { ...draft, plr: { ...draft.plr, records: [...draft.plr.records, ...added] } } : draft;
      };
      if (lastSavedDraft.current) lastSavedDraft.current = merge(lastSavedDraft.current);
      setDraft(merge);
    });
    saveQueue.current = apply;
    await apply;
  }, [kindForSeed, userId]);
  const confirmCvName = useCallback(async (fileId: string, reviewId: string) => {
    const generation = cvCheckGeneration.current;
    const result = await confirmPlrCvName(kindForSeed, userId, fileId, reviewId);
    await applyCvImportResult(result, generation);
    if (result.current !== false && generation === cvCheckGeneration.current && importTarget.current === `${kindForSeed}/${userId}`) {
      setCvQualificationsStatus(result.status);
    }
  }, [kindForSeed, userId, applyCvImportResult]);
  const syncCvQualifications = useCallback((fileId?: string, force = false) => {
    const target = `${kindForSeed}/${userId}`;
    if (!userId || target !== importTarget.current) return;
    const requestKey = `${target}:${force ? `refresh-${cvCheckGeneration.current + 1}` : fileId ?? 'latest'}`;
    const activeChecks = cvQualificationChecks.current;
    if (!force && (activeChecks.has(requestKey) || (!fileId && [...activeChecks].some(key => key.startsWith(`${target}:`))))) return;
    const generation = ++cvCheckGeneration.current;
    activeChecks.add(requestKey);
    setCvQualificationsStatus('checking');
    void (async () => {
      let status: WizardContextValue['cvQualificationsStatus'] = 'failed';
      let current = true;
      try {
        let result = await importCvQualifications(kindForSeed, userId, fileId);
        for (let retries = 0; result.status === 'pending' && retries < 15 && importTarget.current === target
          && generation === cvCheckGeneration.current; retries += 1) {
          await new Promise(resolve => setTimeout(resolve, 2000));
          if (importTarget.current !== target || generation !== cvCheckGeneration.current) return;
          result = await importCvQualifications(kindForSeed, userId, fileId);
        }
        status = result.status === 'pending' ? 'failed' : result.status;
        current = result.current !== false;
        await applyCvImportResult(result, generation);
      } catch {
        status = 'failed';
      } finally {
        activeChecks.delete(requestKey);
        if (importTarget.current === target && generation === cvCheckGeneration.current) {
          setCvQualificationsStatus(current ? status : undefined);
        }
      }
    })();
  }, [kindForSeed, userId, applyCvImportResult]);
  // A draft seeded from the cache came off the server, so it is already saved.
  // Without this the learner's first move fired a full write of answers that had
  // not changed — and showed the "Saving…" spinner while doing it.
  if (lastSavedDraft.current === null && seed && (seed.answers || seed.draft)) {
    lastSavedDraft.current = initial.saved;
  }
  const currentDraft = useRef(draft);
  currentDraft.current = draft;
  const originalSignature = useRef(initial.filled.personalDetails.signature);
  const originalSignatureDeclaration = useRef(initial.filled.personalDetails.signatureDeclaration);
  useEffect(() => {
    if (isCommercial) return;
    const preventSignatureLoss = (event: BeforeUnloadEvent) => {
      const saved = lastSavedDraft.current ? lastSavedDraft.current.personalDetails?.signature : originalSignature.current;
      const savedDeclaration = lastSavedDraft.current ? lastSavedDraft.current.personalDetails?.signatureDeclaration : originalSignatureDeclaration.current;
      if (currentDraft.current.personalDetails.signature !== saved
        || JSON.stringify(currentDraft.current.personalDetails.signatureDeclaration) !== JSON.stringify(savedDeclaration)) {
        event.preventDefault();
        event.returnValue = '';
      }
    };
    window.addEventListener('beforeunload', preventSignatureLoss);
    return () => window.removeEventListener('beforeunload', preventSignatureLoss);
  }, [isCommercial]);

  const kind: LearnerKind = kindForSeed;

  // Hydrate the previously saved Extended ILR. A learner with nothing saved
  // comes back with answers: null, which leaves the seeded blank form in place.
  useEffect(() => {
    let cancelled = false;
    fetchExtendedIlr(kind, userId)
      .then((res) => {
        loadFailed.current = false;
        if (cancelled || (!res.answers && !res.draft && !res.prefill)) return;
        setUlnAllowed(res.meta.canEditUln === true);
        if (res.draft?.plr && !res.draft.plr.loadError) ulnBaseline.current = res.draft.plr.uln ?? '';
        setDraft((prev) => {
          const server = fillBlankFields(mergeSaved(initial.recordDefaults, res), res.wizardPrefill ?? {});
          const merged = preserveEdits(initial.filled, prev, server);
          if (moduleServerLoaded.current) merged.programmeModules = prev.programmeModules;
          // What just came back from the server is, by definition, saved — so
          // opening the wizard and paging through it writes nothing. Values
          // filled in from the learner's record are the exception: they are not
          // saved yet, so they leave the draft dirty and go out on the next move.
          // Early edits have not been saved. Source-only defaults are written
          // on the next normal save, never as a side effect of this read.
          // Record defaults are visible in `server`, but absent from the
          // persisted response. Keep that distinction for field-level saves.
          lastSavedDraft.current = res.answers || res.draft ? mergeSaved(initial.saved, res) : null;
          return kind === 'commercial' || res.meta.ilrFinalisedAt || res.meta.ilrLegacyReadOnly ? merged : withRecordDefaults(merged, boardRef.current);
        });
        setIlrSavedAt(res.meta.updatedAt);
        setIlrFinalisedAt(res.meta.ilrFinalisedAt ?? '');
        setIlrFieldPolicy(res.meta.ilrFieldPolicy);
        setEligibilityAnswers(res.prefill?.answers);
        setIlrCorrectionToken(res.meta.ilrCorrectionToken ?? '');
        setIlrLegacyReadOnly(res.meta.ilrLegacyReadOnly ?? false);
      })
      .catch(() => {
        // Never overwrite a signed historical draft with blanks after a failed read.
        loadFailed.current = true;
      })
      // Flagged in .finally, not .then: a failed load must still release the
      // gating, otherwise the learner is stuck on step one with no way forward.
      .finally(() => {
        if (!cancelled) setHydrated(true);
      });
    return () => {
      cancelled = true;
    };
  }, [kind, userId, initial.filled, initial.recordDefaults, initial.saved]);

  /**
   * Seed an unrated row for every competency on the learner's programme.
   *
   * The Skills Radar's completeness is measured against the assessments held in
   * the draft, and only the step itself knows the KSB list — so without this a
   * learner who never opened that step would have no rows at all and the step
   * would count as finished, letting them tab straight past their own
   * self-assessment. Seeded here rather than in the step because the gating
   * judges every step at once, including ones that have never been rendered.
   *
   * Runs after hydration (the merge above replaces skillsRadar wholesale) and
   * never for staff, who review this step rather than answer it.
   */
  const apmRadar = isApmRadar(suitability.state) || apmStaffReview;
  const meRadar = isMeRadar(suitability.state);
  const mmRadar = isMmRadar(suitability.state);
  const programmeName = apmRadar ? apmRadarProfileProgramme(suitability.state) : meRadar ? meRadarProfileProgramme(suitability.state) : mmRadar ? mmRadarProfileProgramme(suitability.state) : radarProfileProgramme(board.programme.name || '', suitability.state);
  const pcpRadar = isPcpRadar(suitability.state);
  const moduleRadar = pcpRadar || mmRadar || meRadar || apmRadar;
  const catalogueModules = useMemo<ModulesState | null>(() => radarModulesData || (layout.programmeModules ? {
    configuration: layout.programmeModules, configurationVersion: publishedVersion,
    selectedProgramme: suitability.state?.selectedProgramme || 'APM_L4', savedSelection: null,
  } : null), [radarModulesData, layout.programmeModules, publishedVersion, suitability.state?.selectedProgramme]);
  const [catalogueRetry, setCatalogueRetry] = useState(0);
  const waitingForProgramme = suitability.enabled && suitability.loading;
  const radarCatalogue = useCatalogue(Boolean(layout.skillsRadarCatalogues) && hydrated && !waitingForProgramme, kind, userId,
    suitability.state?.selectedProgramme || programmeName, catalogueModules, radarModulesError,
    !layoutSettled || (Boolean(layout.skillsRadarCatalogues) && (!hydrated || waitingForProgramme)), catalogueRetry);
  const managedRadar = radarCatalogue.enabled && !(radarCatalogue.data && !radarCatalogue.data.catalogue);
  const referenceRadarGrouping = useMemo(() => managedRadar ? radarCatalogue.grouping : pcpRadar ? resolvePcpRadar(radarProfile.programme === programmeName ? radarProfile.ksbs : null,
    modules.data, radarProfile.programme === programmeName ? radarProfile.error || modules.error : modules.error) : mmRadar ? resolveMmRadar(radarProfile.programme === programmeName ? radarProfile.ksbs : null,
    modules.data, radarProfile.programme === programmeName ? radarProfile.error || modules.error : modules.error) : meRadar ? resolveMeRadar(radarProfile.programme === programmeName ? radarProfile.ksbs : null,
    modules.data, radarProfile.programme === programmeName ? radarProfile.error || modules.error : modules.error) : apmRadar ? resolveApmRadar(radarProfile.programme === programmeName ? radarProfile.ksbs : null,
    radarModulesData, radarProfile.programme === programmeName ? radarProfile.error || radarModulesError : radarModulesError) : null,
    [managedRadar, radarCatalogue.grouping, pcpRadar, mmRadar, meRadar, apmRadar, radarProfile, programmeName, modules.data, modules.error, radarModulesData, radarModulesError]);
  const impactNeeded = hydrated && (managedRadar || moduleRadar) && /^\d+$/.test(userId);
  const canReadModuleImpact = suitability.selectionConfirmed || apmStaffReview;
  const moduleResolutionSettled = Boolean(radarModulesData || radarModulesError);
  const embeddedImpact = radarModulesData?.selectedProgramme === suitability.state?.selectedProgramme
    ? radarModulesData?.curriculumCoverage : undefined;
  const impactEnabled = impactNeeded && canReadModuleImpact && moduleResolutionSettled && !radarModulesError && !embeddedImpact;
  const [impactRetry, setImpactRetry] = useState(0);
  // Keep the last result during a refresh within the same learner and programme.
  const impactKey = `${kind}:${userId}:${programmeName}:${impactResolutionKey(suitability.state?.selectedProgramme, radarModulesData)}`;
  const [impactResult, setImpactResult] = useState<{ key: string; data: ModuleImpact | null; error: string }>({ key: '', data: null, error: '' });
  const [preferImpactRead, setPreferImpactRead] = useState('');
  const useImpactRead = impactEnabled || (impactNeeded && canReadModuleImpact && preferImpactRead === impactKey);
  useEffect(() => {
    if (!impactNeeded) return;
    const reload = () => { setPreferImpactRead(impactKey); setImpactRetry(value => value + 1); };
    window.addEventListener(SCREENING_RULE_CHANGED, reload);
    return () => window.removeEventListener(SCREENING_RULE_CHANGED, reload);
  }, [impactNeeded, impactKey]);
  const impactScope = useRef(impactKey);
  impactScope.current = impactKey;
  const radarAnswerKey = JSON.stringify([kind, userId, programmeName, draft.programmeChangeRevision]);
  const radarAnswerScope = useRef(radarAnswerKey);
  radarAnswerScope.current = radarAnswerKey;
  const impactWriteVersion = useRef(0);
  const outstandingRadarResult = useRef<{ scope: string; session: number } | undefined>(undefined);
  const sessionVersion = useRef(0);
  useEffect(() => onCachedResourceScopeChange(() => { sessionVersion.current += 1; }), []);
  const { checkField: reviewCvAnswer, reviewAll: reviewCvAnswers, feedback: cvAnswerFeedback, checking: cvAnswersChecking } = useCvAnswerReview({
    kind, userId, layoutVersion: publishedVersion, layoutToken: publishedLayoutToken, programme: board.programme?.name ?? '',
    enabled: hydrated && layoutSettled && !readOnlyLearnerSteps && !['submitted', 'completed'].includes(String(board.programme?.onboardingStatus).toLowerCase()),
    draft, currentDraft, sessionVersion,
  });
  const impactRead = useRef<{ key: string; promise: Promise<ModuleImpact> } | null>(null);
  useEffect(() => {
    if (!useImpactRead) return;
    let cancelled = false;
    const requestKey = `${impactKey}:${impactRetry}`;
    const version = impactWriteVersion.current;
    const session = sessionVersion.current;
    const active = () => !cancelled && version === impactWriteVersion.current && session === sessionVersion.current;
    if (impactRead.current?.key !== requestKey) impactRead.current = { key: requestKey, promise: getModuleImpact(kind, userId) };
    impactRead.current.promise
      .then((data) => { if (active()) setImpactResult({ key: impactKey, data, error: '' }); })
      .catch((error: Error) => { if (active()) setImpactResult(previous => ({ key: impactKey, data: previous.key === impactKey ? previous.data : null, error: error.message })); });
    return () => { cancelled = true; };
  }, [useImpactRead, kind, userId, impactKey, impactRetry]);
  const impactSettled = !impactNeeded || !canReadModuleImpact || Boolean(radarModulesError || embeddedImpact) || impactResult.key === impactKey;
  const radarImpact = impactResult.key === impactKey ? impactResult.data ?? embeddedImpact ?? null : embeddedImpact ?? null;
  const radarImpactError = (impactResult.key === impactKey ? impactResult.error : '') || (!radarImpact && !apmStaffReview ? radarModulesError : '');
  const radarGrouping = useMemo(() => managedRadar ? referenceRadarGrouping : retainProfileQuestions(referenceRadarGrouping,
    radarProfile.programme === programmeName && !radarProfile.error ? radarProfile.ksbs : null,
    radarImpact, suitability.state?.selectedProgramme || modules.data?.selectedProgramme),
    [managedRadar, referenceRadarGrouping, radarProfile, programmeName, radarImpact, suitability.state?.selectedProgramme, modules.data?.selectedProgramme]);
  const learningRefreshRef = useRef(() => {});
  const lastLearningEntry = useRef({
    key: `${kind}:${userId}:${programmeName}:${suitability.state?.selectedProgramme ?? ''}:${draft.programmeChangeRevision ?? ''}`,
    at: Date.now(),
  });
  learningRefreshRef.current = () => {
    const key = `${kind}:${userId}:${programmeName}:${suitability.state?.selectedProgramme ?? ''}:${draft.programmeChangeRevision ?? ''}`;
    const now = Date.now();
    if (lastLearningEntry.current.key === key && now - lastLearningEntry.current.at < 30_000) return;
    lastLearningEntry.current = { key, at: now };
    // Configuration reads already in flight can finish on the first entry.
    if (modules.data || modules.error) modules.retry();
    if (radarCatalogue.enabled && !radarCatalogue.loading) setCatalogueRetry(value => value + 1);
    if (useImpactRead || impactResult.key === impactKey) {
      setPreferImpactRead(impactKey);
      setImpactRetry(value => value + 1);
    }
  };
  const refreshLearningStep = useCallback(() => learningRefreshRef.current(), []);
  const learningDependency = `${kind}:${userId}:${programmeName}:${suitability.state?.selectedProgramme ?? ''}:${draft.programmeChangeRevision ?? ''}`;
  const priorLearningDependency = useRef(learningDependency);
  useEffect(() => {
    if (priorLearningDependency.current === learningDependency) return;
    priorLearningDependency.current = learningDependency;
    invalidateWizardLearningReads(kind, userId);
    lastLearningEntry.current.at = 0;
  }, [learningDependency, kind, userId]);
  const effectiveRadarIds = useMemo(() => {
    if (radarGrouping?.status !== 'ready') return undefined;
    const selectedProgramme = suitability.state?.selectedProgramme || (apmStaffReview ? radarModulesData : modules.data)?.selectedProgramme;
    const bound = bindImpactModules(radarGrouping.modules, radarGrouping.questions, radarImpact,
      selectedProgramme, draft.skillsRadar.standardId ?? '');
    return assessmentQuestionIds(radarGrouping.questions, bound);
  }, [radarGrouping, radarImpact, apmStaffReview, radarModulesData, modules.data, draft.skillsRadar.standardId, suitability.state?.selectedProgramme]);
  useEffect(() => {
    if (!managedRadar || radarCatalogue.loading) return;
    const catalogue = radarCatalogue.data?.catalogue;
    if (catalogue) {
      const questions = catalogueQuestions(catalogue);
      setDraft((prev) => {
        const assessments = { ...prev.skillsRadar.assessments };
        if (!readOnlyLearnerSteps) for (const k of questions) {
          assessments[k.id] ??= { ksbId: k.id, level: null, evidenceFiles: [], actionPlan: null };
        }
        const next = { ...prev, skillsRadar: { ...prev.skillsRadar, assessments,
          programmeKsbIds: questions.map((q) => q.id), catalogueToken: radarCatalogue.data!.token } };
        if (lastSavedDraft.current === prev) lastSavedDraft.current = next;
        return next;
      });
    }
    setKsbsSettled(true);
  }, [managedRadar, radarCatalogue.loading, radarCatalogue.data, readOnlyLearnerSteps]);
  useEffect(() => {
    if (managedRadar || !layoutSettled) return;
    // Staff never seed, and a learner with no programme has nothing to seed —
    // both are settled by definition, or `ready` would never come true and the
    // rail would sit on "Loading your answers…" for good.
    if ((readOnlyLearnerSteps && !moduleRadar) || !programmeName) {
      setKsbsSettled(true);
      return;
    }
    // Still waiting on the saved answers; this effect re-runs when they land.
    if (!hydrated) return;
    let cancelled = false;
    fetchKsbProfile(programmeName)
      .then((res) => {
        const ksbs = res.results as Ksb[];
        if (cancelled) return;
        setRadarProfile({ programme: programmeName, ksbs, error: '' });
        if (readOnlyLearnerSteps) return;
        setDraft((prev) => {
          const assessments = { ...prev.skillsRadar.assessments };
          for (const k of ksbs) {
            if (assessments[k.id]) continue;
            assessments[k.id] = { ksbId: k.id, level: null, evidenceFiles: [], actionPlan: null };
          }
          // What the step asks, so rows for KSBs no longer on the programme —
          // which the learner never sees — cannot hold the step back. They are
          // kept, not deleted: they may be answers given under an earlier profile.
          const next = {
            ...prev,
            skillsRadar: { ...prev.skillsRadar, assessments, programmeKsbIds: ksbs.map((k) => k.id) },
          };
          // Seeding is not an answer: these rows are unrated placeholders that
          // are regenerated from the programme on every load, so they are not
          // worth a write of their own. Counting them as dirty would make the
          // first Next of every visit save — the spinner this fix removes.
          // A learner rating a competency dirties the draft normally.
          if (lastSavedDraft.current === prev) lastSavedDraft.current = next;
          return next;
        });
      })
      .catch((error: unknown) => {
        if (!cancelled) setRadarProfile({ programme: programmeName, ksbs: null, error: error instanceof Error ? error.message : 'Could not load Skills Radar questions.' });
        // The step surfaces its own load error; a learner is not blocked on
        // competencies we could not fetch.
      })
      // Settled in .finally for the same reason `hydrated` is: a failed fetch
      // must still release whatever is waiting on it, or the rail would report
      // "loading" forever on a learner whose profile could not be read.
      .finally(() => {
        if (!cancelled) setKsbsSettled(true);
      });
    return () => {
      cancelled = true;
    };
  }, [managedRadar, layoutSettled, readOnlyLearnerSteps, hydrated, programmeName, moduleRadar]);

  /**
   * Whether the learner has answered the inclusion assessment, read from the
   * Safeguarding database by email (enrolment_api/wizard_inclusion.py) into
   * draft.inclusion. Read after hydration, like the competencies above, and
   * again on request. Like the seeding it is not an answer, so it never makes
   * the draft dirty; saveIlr leaves it out of what is written.
   */
  const [inclusionChecking, setInclusionChecking] = useState(false);
  const [inclusionError, setInclusionError] = useState<string | null>(null);
  const [inclusionToken, setInclusionToken] = useState(0);
  const inclusionRead = useRef<{ key: string; promise: ReturnType<typeof fetchInclusionStatus> } | null>(null);
  useEffect(() => {
    if (!hydrated) return;
    let cancelled = false;
    setInclusionChecking(true);
    setInclusionError(null);
    const requestKey = `${kind}:${userId}:${inclusionToken}`;
    if (inclusionRead.current?.key !== requestKey) inclusionRead.current = { key: requestKey, promise: fetchInclusionStatus(kind, userId) };
    inclusionRead.current.promise
      .then((status) => {
        if (cancelled) return;
        setDraft((prev) => {
          const next = { ...prev, inclusion: status };
          if (lastSavedDraft.current === prev) lastSavedDraft.current = next;
          return next;
        });
      })
      .catch((e: Error) => {
        // The step shows the failure and offers to check again; until a check
        // succeeds the assessment is not counted as done.
        if (!cancelled) setInclusionError(e.message);
      })
      .finally(() => {
        if (!cancelled) {
          setInclusionChecking(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [hydrated, kind, userId, inclusionToken]);
  const inclusionCheck = useMemo(
    () => ({ checking: inclusionChecking, error: inclusionError, refresh: () => setInclusionToken((n) => n + 1) }),
    [inclusionChecking, inclusionError]
  );

  const applyLearnerRecord = useCallback((record: IlrLearnerRecord) => {
    if (record.ilrFieldPolicy) setIlrFieldPolicy(record.ilrFieldPolicy);
    const policy = record.ilrFieldPolicy ?? fieldPolicyRef.current;
    const fields: Partial<WizardDraft['personalDetails']> = {
      firstName: record.givenNames, lastName: record.familyName, email: record.email,
      dob: record.dateOfBirth, age: ageFromDob(record.dateOfBirth), phone: record.telephone,
      sex: record.legalSex,
      address: [record.addressLine1, record.addressLine2, record.addressLine3, record.addressLine4].filter(Boolean).join('\n'),
      currentPostcode: record.currentPostcode, addressLine1: record.addressLine1, addressLine2: record.addressLine2,
      addressLine3: record.addressLine3, addressLine4: record.addressLine4,
      ...(record.title !== undefined ? { title: record.title } : {}),
      ...(record.country !== undefined ? { country: record.country } : {}),
    };
    if (policy && policy.fields['personalDetails.dob']?.readOnly !== true) delete fields.age;
    if (policy && [1, 2, 3, 4].some(n => policy.fields[`personalDetails.addressLine${n}`]?.readOnly !== true)) delete fields.address;
    if (policy) for (const key of Object.keys(fields) as (keyof typeof fields)[]) {
      if (key !== 'age' && key !== 'address' && policy.fields[`personalDetails.${key}`]?.readOnly !== true) delete fields[key];
    }
    const details: Partial<WizardDraft['ilrDetails']> = {};
    if (policy?.fields['ilrDetails.legalSex']?.readOnly) details.legalSex = record.legalSex;
    if (policy?.fields['ilrDetails.niNumber']?.readOnly) details.niNumber = record.nationalInsuranceNumber;
    // This is a read refresh, not a learner edit or a new signing action.
    setDraft(previous => Object.entries(fields).some(([key, value]) => previous.personalDetails[key as keyof typeof fields] !== value) ||
      Object.entries(details).some(([key, value]) => previous.ilrDetails[key as keyof typeof details] !== value)
      ? { ...previous, personalDetails: { ...previous.personalDetails, ...fields }, ilrDetails: { ...previous.ilrDetails, ...details } } : previous);
  }, []);

  const value = useMemo<WizardContextValue>(
    () => ({
      userId,
      applyLearnerRecord,
      identityReadOnly: !readOnlyLearnerSteps,
      ilrFieldPolicy,
      eligibilityAnswers,
      isCommercial,
      board,
      onFunctionalSkillsStatusSaved,
      retryContractProgress: checksContractProgress ? retryContractProgress : undefined,
      draft: { ...draft,
        yourModulesProposal: submittedModuleProposal(board.programme?.onboardingStatus, suitability.state?.review)
          ?? draft.yourModulesProposal,
        yourModulesProgrammeReviewRequired: Boolean((suitability.state?.review?.programmeChange || suitability.state?.review?.pathwayChange) && !suitability.state.review.cohortReview?.yourModulesReviewed),
        ...(suitability.enabled ? { programmeSuitability: { required: suitability.required, status: suitability.status, selectionConfirmed: suitability.selectionConfirmed, selectedProgramme: suitability.state?.selectedProgramme },
        programmeModulesCompletion: { required: modulesRequired, complete: modulesComplete } } : {}),
        skillsRadar: radarGrouping ? { ...draft.skillsRadar,
          ...(effectiveRadarIds ? { programmeKsbIds: effectiveRadarIds } : {}),
          configurationError: radarGrouping.status === 'ready' ? undefined : radarGrouping.message } : draft.skillsRadar,
      },
      savedRadarAssessments: lastSavedDraft.current?.skillsRadar.assessments,
      saveRadarRatings: (ratings, refreshImpact) => {
        const session = sessionVersion.current;
        const active = () => radarAnswerScope.current === radarAnswerKey && sessionVersion.current === session;
        const operation = saveQueue.current.catch(() => {}).then(async () => {
          if (!active() || !hydrated || loadFailed.current || readOnlyLearnerSteps) throw new Error('Reload Skills Radar before saving your answers.');
          const baseline = lastSavedDraft.current ?? initial.saved;
          const changes = Object.fromEntries(Object.entries(ratings).filter(([id, level]) => baseline.skillsRadar.assessments[id]?.level !== level));
          const resultPending = outstandingRadarResult.current?.scope === radarAnswerKey && outstandingRadarResult.current.session === session;
          const confirmImpact = (key: string, data: ModuleImpact) => {
            if (!active() || impactScope.current !== key) throw new RadarResultError('Your Skills Radar changed. Retry to load the current module results.');
            outstandingRadarResult.current = undefined;
            setImpactResult({ key, data, error: '' });
            lastLearningEntry.current.at = Date.now();
          };
          const refreshSavedImpact = async () => {
            const key = impactScope.current;
            confirmImpact(key, await getModuleImpact(kind, userId));
          };
          if (!Object.keys(changes).length) {
            if (resultPending) {
              try { await refreshSavedImpact(); }
              catch { throw new RadarResultError('Your ratings are saved. Retry to load the latest module results.'); }
            }
            return;
          }
          const includeRadarImpact = refreshImpact || resultPending;
          const response = await saveSkillsRadarRatings(kind, userId, changes, {
            standardId: draft.skillsRadar.standardId,
            catalogueToken: managedRadar ? radarCatalogue.data?.token : undefined,
            programmeChangeRevision: draft.programmeChangeRevision,
            layoutVersion: publishedVersion,
            layoutToken: publishedLayoutToken,
            ilrCorrectionToken: ilrState.current.token || undefined,
            includeRadarImpact,
          });
          if (!active()) return;
          const saved = response.draft?.skillsRadar;
          if (!saved) throw new Error('The server did not confirm the saved Skills Radar answers.');
          const proposal = response.draft?.yourModulesProposal;
          lastSavedDraft.current = { ...baseline, skillsRadar: { ...baseline.skillsRadar, ...saved }, yourModulesProposal: proposal };
          setDraft(current => ({ ...current, skillsRadar: { ...current.skillsRadar, ...saved,
            assessments: { ...current.skillsRadar.assessments, ...saved.assessments } }, yourModulesProposal: proposal }));
          setIlrSavedAt(response.meta.updatedAt);
          invalidateYourModules(kind, userId);
          // The prefetched configuration also carries screening for the old ratings.
          invalidateCachedResource('programme-modules', `${kind}/${userId}`);
          invalidateCachedResource('skills-radar-module-impact', `${kind}/${userId}`);
          if (includeRadarImpact) {
            impactWriteVersion.current += 1;
            outstandingRadarResult.current = { scope: radarAnswerKey, session };
            if (!response.radarImpact) throw new RadarResultError('Your ratings are saved. Retry to load the latest module results.');
            try {
              if (impactScope.current === impactKey) confirmImpact(impactKey, response.radarImpact);
              else await refreshSavedImpact();
            } catch {
              throw new RadarResultError('Your ratings are saved. Retry to load the latest module results.');
            }
          }
        });
        saveQueue.current = operation;
        return operation;
      },
      radarCatalogue,
      radarImpact,
      radarBoundModules: radarGrouping?.status === 'ready' ? bindImpactModules(radarGrouping.modules, radarGrouping.questions,
        radarImpact, suitability.state?.selectedProgramme || modules.data?.selectedProgramme, draft.skillsRadar.standardId ?? '') : [],
      radarImpactError,
      radarImpactLoading: impactNeeded && !impactSettled,
      retryRadarImpact: () => {
        if (modules.error) { modules.retry(); return; }
        setPreferImpactRead(impactKey);
        setImpactRetry(value => value + 1);
      },
      retryRadarCatalogue: () => setCatalogueRetry(value => value + 1),
      refreshLearningStep,
      getStepState, setStepState, clearStepState, registerStepLeaveGuard, stepLeaveMessage,
      canPrefetchLearningStep: hydrated && !ilrSaving && Boolean(lastSavedDraft.current &&
        samePersistedWizardDraft(draft, lastSavedDraft.current, Boolean(ilrFinalisedAt || ilrLegacyReadOnly))),
      importPlrPdf: (file, enteredUln, signal) => {
        if (!canEditUln || draft.plr.loadError) return Promise.reject(new Error('PLR import is not available right now.'));
        const target = `${kind}/${userId}`;
        const operation = saveQueue.current.catch(() => {}).then(async () => {
          const result = await importPlrPdf(kind, userId, file, enteredUln, signal);
          if (importTarget.current === target && !signal.aborted) {
            const persistedIds = new Set(lastSavedDraft.current?.plr.records.map((record) => record.id) ?? []);
            const returnedIds = new Set(result.plr.records.map((record) => record.id));
            ulnBaseline.current = result.plr.uln;
            if (lastSavedDraft.current) lastSavedDraft.current = { ...lastSavedDraft.current, plr: result.plr };
            setDraft((current) => {
              const pending = current.plr.records.filter((record) => record.recordType === 'Manual' && !persistedIds.has(record.id) && !returnedIds.has(record.id));
              return { ...current, plr: pending.length ? { ...result.plr, records: [...result.plr.records, ...pending] } : result.plr };
            });
          }
          return result;
        });
        saveQueue.current = operation.then(() => undefined, () => undefined);
        return operation;
      },
      canEditUln,
      suitability,
      modules: apmStaffReview ? { ...modules, data: radarModulesData, error: radarModulesError } : modules,
      moduleSaveQueue,
      readOnly: readOnlyLearnerSteps,
      setSection: (key, val) => {
        if (key === 'plr' && draft.plr.loadError) return;
        if ((ilrState.current.finalisedAt || ilrState.current.legacy) && !isCommercial && !readOnlyLearnerSteps && (key === 'personalDetails' || key === 'ilrDetails')) {
          return;

        }
        if (key === 'programmeModules') { moduleEditRef.current += 1; setModuleEditVersion(moduleEditRef.current); }
        setDraft((prev) => ({ ...prev, [key]: val,
          ...((key === 'skillsRadar' || key === 'programmeModules') && prev.yourModulesProposal
            ? { yourModulesProposal: null } : {}) }));
      },
      setCustom: (fieldKey, val) => {
        const ilrField = layout.steps.some(step => step.slug === 'ilr-details' &&
          step.items.some(item => !item.builtin && item.key === fieldKey));
        if (ilrField && !isCommercial && !readOnlyLearnerSteps && (ilrState.current.finalisedAt || ilrState.current.legacy)) {
          return;

        }
        setDraft(prev => ({ ...prev, custom: { ...(prev.custom ?? {}), [fieldKey]: val } }));
      },
      layout,
      layoutReady: layoutSettled,
      steps,
      completed,
      markComplete: (index, done) => {
        const step = steps[index];
        if (step) setCompletedBySlug(previous => ({ ...previous, [step.slug]: done }));
      },
      saveModules: async (selection) => {
        if (readOnlyLearnerSteps || !hydrated || !modules.data) throw new Error('Module settings are still loading. Please retry.');
        const editing = moduleEditRef.current;
        const committed = await saveModuleSelection(kind, userId, selection, moduleRevisionRef.current);
        invalidateWizardLearningReads(kind, userId);
        moduleRevisionRef.current = Math.max(moduleRevisionRef.current, committed.selectionRevision);
        moduleSavedEditRef.current = editing;
        setSavedModuleChoice(committed.selection);
        setSavedModuleEditVersion(editing);
        modules.acceptSaved(committed);
        // Canonical mandatory IDs must not replace a newer local selection.
        setDraft((previous) => selectionFingerprint(previous.programmeModules) === selectionFingerprint(selection)
          ? { ...previous, programmeModules: committed.selection } : previous);
      },
      registerPathwayNavigation,
      preparePathwayNavigation,
      prepareIlrSignature: async () => {
        if (!isCommercial && (ilrState.current.finalisedAt || ilrState.current.legacy)) {
          throw new Error('Your completed ILR is read-only. Ask an authorised administrator to correct it.');
        }
      },
      saveIlr: async (options = {}) => {
        if (!hydrated || loadFailed.current) throw new Error('Your saved answers could not be loaded. Refresh and try again before saving.');
        if (options.submitted && draft.plr.loadError) throw new Error(draft.plr.loadError);
        if (options.plrRecordChange && (!canEditUln || draft.plr.loadError)) throw new Error('PLR records cannot be changed right now.');
        const saving = options.completedStep ? {
          ...draft,
          completedContentSteps: { ...draft.completedContentSteps, [options.completedStep]: true },
        } : draft;
        if (options.completedStep) setDraft(saving);
        const requestedUlnBaseline = ulnBaseline.current;
        const operation = saveQueue.current.catch(() => {}).then(async () => {
          // A failed preparation must not silently strip the learner's edits
          // and report a successful save of an unchanged signed snapshot.
          if ((ilrState.current.finalisedAt || ilrState.current.legacy) && !isCommercial &&
              saving.personalDetails.signature === '' && !readOnlyLearnerSteps) {
            throw new Error('Your ILR changes could not be prepared. Please refresh and retry.');
          }
          const lockedIlr = Boolean((ilrState.current.finalisedAt || ilrState.current.legacy) && !isCommercial && !readOnlyLearnerSteps);
          const ulnUpdate = canEditUln && !saving.plr.loadError && saving.plr.uln !== requestedUlnBaseline && saving.plr.uln !== ulnBaseline.current
            ? { value: saving.plr.uln, expected: requestedUlnBaseline } : undefined;
          if (ulnUpdate && ulnUpdate.value !== '' && !/^[0-9]{10}$/.test(ulnUpdate.value)) {
            throw new Error('ULN must be empty or contain exactly 10 digits.');
          }
          // Nothing has changed since the last write — moving off a step the
          // learner didn't touch costs no request and shows no spinner.
          const mustRecordVersion = Boolean(options.skillsRadarCheckpoint || options.yourModulesCheckpoint || options.validateExtendedIlr || options.submitted);
          const learnerPolicy = !isCommercial && !readOnlyLearnerSteps ? fieldPolicyRef.current : undefined;
          const savedComparable = withoutProtectedIlrFields(saving, learnerPolicy);
          const baselineComparable = withoutProtectedIlrFields(lastSavedDraft.current ?? initial.saved, learnerPolicy);
          if (!options.finalizeIlr && !options.plrRecordChange && !mustRecordVersion && lastSavedDraft.current &&
              samePersistedWizardDraft(savedComparable, baselineComparable, lockedIlr)) return;
          // Captured before the await: the learner can keep typing while the
          // request is in flight, and marking *that* newer draft saved would
          // silently drop the edits made during the round-trip.
          setIlrSaving(true);
          try {
            // Modules use their own endpoint; the remaining answers keep the
            // existing wizard persistence and projection workflow.
            const { ilr, ...savedRest } = saving;
            const rest: Partial<typeof savedRest> = withoutProtectedIlrFields({ ...savedRest }, learnerPolicy);
            if (rest.ilrDetails?.additionalSupportDetails && (rest.ilrDetails.longTermDisability !== true ||
                rest.ilrDetails.healthConditionCodes?.some(code => ['98', '99'].includes(code)))) {
              rest.ilrDetails = { ...rest.ilrDetails, additionalSupportDetails: '' };
            }
            if (saving.plr.loadError) delete rest.plr;
            else if (rest.plr) rest.plr = { ...rest.plr, records: rest.plr.records.filter((record) => record.recordType !== 'Imported') };
            // Read from the Safeguarding database on every open; never stored.
            delete rest.inclusion;
            delete rest.programmeSuitability;
            delete rest.programmeModulesCompletion;
            delete rest.contractOfServices;
            delete rest.programmeModules;
            delete rest.yourModulesProgrammeReviewRequired;
            delete rest.wizardStepProgress;
            delete rest.yourModulesReady;
            if (lockedIlr) {
              delete rest.personalDetails;
              delete rest.ilrDetails;
            }
            // Staff can save other sections while a learner is editing ratings.
            if (readOnlyLearnerSteps) delete rest.skillsRadar;
            // The curriculum-derived fields themselves are never stored.
            if (rest.skillsRadar) {
              const skillsRadar = { ...rest.skillsRadar };
              if (managedRadar && radarCatalogue.data?.catalogue) skillsRadar.catalogueToken = radarCatalogue.data.token;
              delete skillsRadar.programmeKsbIds;
              delete skillsRadar.configurationError;
              rest.skillsRadar = skillsRadar;
            }
            // Other steps must not resend the unchanged Extended ILR document,
            // signature image and attachments on every Next. Omission preserves
            // the existing server answers and their signing flags.
            const answers = !options.validateExtendedIlr && !options.submitted && lastSavedDraft.current && sameIlrAnswers(ilr, lastSavedDraft.current.ilr) ? undefined : ilr;
            // Normal learner Next sends changed sections, not every untouched
            // PLR/Radar/profile projection. Signature/checkpoint/admin saves
            // retain their full existing validation path.
            const baseline = lastSavedDraft.current ?? initial.saved;
            const academicChanged = Object.keys(changedWizardSections({
              skillsRadar: saving.skillsRadar,
              programmeModules: saving.programmeModules,
              yourModulesProposal: saving.yourModulesProposal,
            }, baseline)).length > 0;
            // A retained proposal must be checked on its own step, submission
            // and academic edits. Its mere presence must not rebuild the full
            // academic schedule when saving an unrelated ILR/CV answer.
            const mergeDraft = !readOnlyLearnerSteps && !isCommercial && !options.finalizeIlr &&
              !options.plrRecordChange && !ulnUpdate && !mustRecordVersion &&
              !(saving.yourModulesProposal && academicChanged);
            const changedRest = changedWizardAnswerFields(rest, baselineComparable);
            const sending = mergeDraft ? changedRest : {
              ...rest,
              ...(rest.personalDetails ? { personalDetails: changedRest.personalDetails ?? {} } : {}),
              ...(rest.ilrDetails ? { ilrDetails: changedRest.ilrDetails ?? {} } : {}),
              ...(rest.custom ? { custom: changedRest.custom ?? {} } : {}),
            };
            // Always retain the programme-change concurrency guard.
            if (mergeDraft && rest.programmeChangeRevision !== undefined) sending.programmeChangeRevision = rest.programmeChangeRevision;
            const res = await saveExtendedIlr(kind, userId, answers, sending, {
              ...(mergeDraft ? { mergeDraft: true } : {}),
              layoutVersion: publishedVersion,
              layoutToken: publishedLayoutToken,
              skillsRadarCheckpoint: Boolean(options.skillsRadarCheckpoint),
              submitted: Boolean(options.submitted),
              ...(options.validateExtendedIlr ? { validateExtendedIlr: true } : {}),
              finalizeIlr: Boolean(options.finalizeIlr),
              ...(ilrState.current.token ? { ilrCorrectionToken: ilrState.current.token } : {}),
              ...(ulnUpdate ? { ulnUpdate } : {}),
              ...(options.plrRecordChange ? { plrRecordChange: options.plrRecordChange } : {}),
            });
            if (academicChanged || options.skillsRadarCheckpoint || options.yourModulesCheckpoint || options.submitted) {
              invalidateWizardLearningReads(kind, userId);
              if (academicChanged) invalidateCachedResource('programme-modules', `${kind}/${userId}`);
              lastLearningEntry.current.at = 0;
            }
            lastSavedDraft.current = saving;
            if (res.draft && 'yourModulesProposal' in res.draft &&
                JSON.stringify(res.draft.yourModulesProposal) !== JSON.stringify(saving.yourModulesProposal)) {
              const verified = res.draft.yourModulesProposal ?? null;
              lastSavedDraft.current = { ...saving, yourModulesProposal: verified };
              setDraft((current) => current.yourModulesProposal === saving.yourModulesProposal
                ? { ...current, yourModulesProposal: verified } : current);
            }
            if (res.draft?.plr && !res.draft.plr.loadError) {
              const savedPlr = res.draft.plr;
              const sentIds = new Set(saving.plr.records.map((record) => record.id));
              lastSavedDraft.current = { ...saving, plr: savedPlr };
              setDraft((current) => ({ ...current, plr: current.plr === saving.plr ? savedPlr : {
                ...current.plr, records: [...savedPlr.records, ...current.plr.records.filter((record) => !sentIds.has(record.id) && !savedPlr.records.some((saved) => saved.id === record.id))],
              } }));
            }
            if (ulnUpdate && res.draft?.plr && !res.draft.plr.loadError) ulnBaseline.current = res.draft.plr.uln;
            if (res.draft?.plr?.loadError) {
              const loadError = res.draft.plr.loadError;
              setDraft((current) => ({ ...current, plr: { ...current.plr, loadError } }));
            }
            setIlrSavedAt(res.meta.updatedAt);
            ilrState.current = { finalisedAt: res.meta.ilrFinalisedAt ?? '', legacy: res.meta.ilrLegacyReadOnly ?? false,
              token: res.meta.ilrCorrectionToken ?? '' };
            setIlrFinalisedAt(res.meta.ilrFinalisedAt ?? '');
        setIlrFieldPolicy(res.meta.ilrFieldPolicy);
            setIlrCorrectionToken(res.meta.ilrCorrectionToken ?? '');
            setIlrLegacyReadOnly(res.meta.ilrLegacyReadOnly ?? false);
          } finally {
            setIlrSaving(false);
          }
        });
        const committed = options.completedStep ? operation.catch((reason) => {
          setDraft((current) => current.completedContentSteps === saving.completedContentSteps
            ? { ...current, completedContentSteps: draft.completedContentSteps } : current);
          throw reason;
        }) : operation;
        saveQueue.current = committed;
        return committed;
      },
      ilrSaving,
      ilrSavedAt,
      ilrFinalisedAt,
      ilrCorrectionToken,
      ilrCorrectionError,
      ilrLegacyReadOnly,
      hydrated,
      // Inclusion is optional for submission, so an unavailable status service must not hold navigation.
      ready: hydrated && ksbsSettled && !radarCatalogue.loading && layoutSettled && (!suitability.enabled || !suitability.loading) && (!modulesRequired || Boolean(modules.data || modules.error)),
      fileIlrDocument: async () => {
        setIlrFiling(true);
        try {
          const { ilrDocumentBlob, ilrDocumentFilename } = await import('./steps/ilrDocument');
          const sig = draft.ilr.learnerSignature;
          // Printed in the wording the learner was asked — edits from the builder included.
          const pdf = await ilrDocumentBlob(draft.ilr, board, layout.texts);
          await uploadEnrolmentDocument(
            kind,
            userId,
            'extended-ilr',
            pdf,
            ilrDocumentFilename(board),
            // Flagged signed only when both parties have signed, matching how
            // the ILR row's Completed is derived server-side.
            { signed: Boolean(sig.signatureUrl && draft.ilr.providerSignature.signatureUrl), learnerName: board.user.name }
          );
        } finally {
          setIlrFiling(false);
        }
      },
      ilrFiling,
      inclusionCheck,
      plrCheck,
      syncCvQualifications,
      cvQualificationsStatus,
      cvNameChecks,
      confirmCvName,
      reviewCvAnswer,
      reviewCvAnswers,
      cvAnswerFeedback,
      cvAnswersChecking,
    }),
    [
      ilrFieldPolicy, eligibilityAnswers, applyLearnerRecord, userId, isCommercial, board, onFunctionalSkillsStatusSaved,
      checksContractProgress, retryContractProgress,
      readOnlyLearnerSteps, draft, canEditUln, layout, publishedVersion, publishedLayoutToken, steps, completed,
      kind, ilrSaving, ilrSavedAt, ilrFinalisedAt, ilrCorrectionToken, ilrCorrectionError, ilrLegacyReadOnly,
      hydrated, ksbsSettled, impactSettled, layoutSettled, ilrFiling, inclusionCheck, plrCheck,
      syncCvQualifications, cvQualificationsStatus, cvNameChecks, confirmCvName,
      reviewCvAnswer, reviewCvAnswers, cvAnswerFeedback, cvAnswersChecking,
      suitability, modules, modulesRequired, modulesComplete, moduleSaveQueue, radarGrouping, radarCatalogue,
      radarImpact, radarImpactError, impactKey, radarAnswerKey, effectiveRadarIds, managedRadar, apmStaffReview, radarModulesData,
      radarModulesError, registerPathwayNavigation, preparePathwayNavigation,
      getStepState, setStepState, clearStepState, registerStepLeaveGuard, stepLeaveMessage,
    ]
  );
  moduleWriter.current = value.saveModules;

  return (
    <WizardContext.Provider value={value}>
      <WizardTextsContext.Provider value={layout.texts}>{children}</WizardTextsContext.Provider>
    </WizardContext.Provider>
  );
}
