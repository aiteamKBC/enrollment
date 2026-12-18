import { useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { AuthContext } from '@/hooks/useAuth.helpers';
import { requiredModule, nextDeliveryOptions, proposalEligibility, PROPOSAL_POLICY, reconcileProposal, type YourModulesData, type YourModulesProposal } from '@/features/programme-suitability/your-modules/model';
import { invalidateCachedResource, onCachedResourceScopeChange } from '@/api/cachedRequest';
import { yourModulesCacheContext } from '@/features/programme-suitability/your-modules/cacheContext';
import { SCREENING_RULE_CHANGED } from '@/features/programme-suitability/skills-radar/catalogue/screeningRefresh';
import { ModuleTimeline } from '@/features/programme-suitability/your-modules/ModuleTimeline';
import { acknowledgeCohortReview, getCohortReview, getYourModules, peekCohortReview, peekYourModules, type CohortReview } from '@/features/programme-suitability/api';
import { useWizard } from '../WizardContext.helpers';
import { PersonalLearningCalendar } from '@/features/personal-calendar/PersonalLearningCalendar';
import { useMissing } from '../stepErrors.helpers';
import { FieldError } from '../stepErrors';
import { useCompactLearnerStepHeader } from '@/features/learner-enrolment/enrolmentPresentation';
import { RowsSkeleton } from '@/components/feature/Skeletons';

function matchingReview(review: CohortReview | null | undefined, data: YourModulesData | undefined, programme: string | undefined) {
  const current = review?.current;
  return Boolean(current && data?.homeCohort?.id === current.cohortId &&
    (!('programme' in current) || current.programme === (programme ?? data.selectedProgramme)));
}

function matchesAcademicContext(data: YourModulesData, programme: string | undefined, cohort: string | undefined) {
  return !(programme && data.selectedProgramme && data.selectedProgramme !== programme) &&
    !(cohort && data.homeCohort && data.homeCohort.id !== cohort);
}

export default function YourModules() {
  const account = useContext(AuthContext)?.auth.account;
  const staff = account?.role === 'admin' || account?.role === 'staff';
  const compactLearnerHeader = useCompactLearnerStepHeader();
  const wizard = useWizard();
  const { userId, isCommercial, retryRadarImpact, draft, setSection, readOnly, saveIlr, registerStepLeaveGuard } = wizard;
  const { kind, programme, curriculum, academicKey, dependency } = yourModulesCacheContext(wizard);
  const session = useRef(0);
  const [sessionVersion, setSessionVersion] = useState(0);
  useLayoutEffect(() => onCachedResourceScopeChange(() => setSessionVersion(++session.current)), []);
  const academicScope = JSON.stringify([academicKey, sessionVersion]);
  const [retry, setRetry] = useState(0);
  const scope = JSON.stringify([dependency, sessionVersion]);
  const requestKey = JSON.stringify([scope, retry]);
  const [state, setState] = useState<{ scope: string; request?: string; data?: YourModulesData; error?: string }>(() =>
    ({ scope, data: peekYourModules(kind, userId, dependency) }));
  const assignedCohort = curriculum?.homeCohort?.cohortId;
  const data = state.scope === scope && state.data && matchesAcademicContext(state.data, programme, assignedCohort)
    ? state.data : undefined;
  const loadError = state.request === requestKey ? state.error : undefined;
  const verified = state.scope === scope && state.request === requestKey && !loadError;
  const lifetime = useRef(0);
  useLayoutEffect(() => () => { lifetime.current += 1; }, [scope]);

  const [reviewSnapshot, setReviewSnapshot] = useState<{ request: string; data: CohortReview | null }>();
  const cohortReview = reviewSnapshot?.request === requestKey ? reviewSnapshot.data :
    !readOnly && !isCommercial ? peekCohortReview(userId) : null;
  const [reviewAction, setReviewAction] = useState<{ scope: string; busy?: boolean; error?: string }>();
  const reviewGeneration = useRef(0);
  const reviewBusy = reviewAction?.scope === scope && Boolean(reviewAction.busy);
  const reviewError = reviewAction?.scope === scope ? reviewAction.error : undefined;
  useEffect(() => {
    const refresh = () => setRetry(value => value + 1);
    window.addEventListener(SCREENING_RULE_CHANGED, refresh);
    return () => window.removeEventListener(SCREENING_RULE_CHANGED, refresh);
  }, []);
  const [selectionSave, setSelectionSave] = useState<{ scope: string; proposal?: YourModulesProposal; pending?: boolean; saving?: boolean; error?: string }>();
  const currentSave = selectionSave?.scope === scope ? selectionSave : undefined;
  const pendingSave = currentSave?.pending ? currentSave.proposal : undefined;
  const savingSelection = Boolean(currentSave?.saving);
  const selectionSaveError = currentSave?.error;
  useEffect(() => {
    if (!pendingSave && !savingSelection && !selectionSaveError && !reviewBusy && verified && !loadError) return;
    const unfinished = Boolean(pendingSave || savingSelection || selectionSaveError || reviewBusy);
    return registerStepLeaveGuard(verified && !loadError
      ? 'Wait for the module selection to save, or resolve its error, before leaving.'
      : 'Wait for the current module information to finish checking before continuing.', unfinished);
  }, [pendingSave, savingSelection, selectionSaveError, reviewBusy, verified, loadError, registerStepLeaveGuard]);
  const missingSelection = useMissing('Choose and save the remaining modules and deliveries');
  useEffect(() => {
    if (!pendingSave || readOnly || !verified || JSON.stringify(draft.yourModulesProposal) !== JSON.stringify(pendingSave)) return;
    const operation = lifetime.current;
    const active = () => operation === lifetime.current && session.current === sessionVersion;
    setSelectionSave({ scope, saving: true, proposal: pendingSave });
    Promise.resolve().then(() => { if (active()) return saveIlr(); }).then(() => {
      if (active()) setSelectionSave({ scope });
    }).catch(reason => {
      if (active()) setSelectionSave({ scope, proposal: pendingSave,
        error: reason instanceof Error ? reason.message : 'Could not save your timeline selection.' });
    });
  }, [pendingSave, draft?.yourModulesProposal, readOnly, saveIlr, scope, sessionVersion, verified]);
  useEffect(() => {
    if (!pendingSave && !savingSelection && !selectionSaveError) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [pendingSave, savingSelection, selectionSaveError]);
  useEffect(() => {
    const ready = data?.status === 'ready';
    if (verified && draft.yourModulesReady !== ready) setSection('yourModulesReady', ready);
  }, [data?.status, draft.yourModulesReady, setSection, verified]);
  const context = data?.proposalContext;
  const submitted = Boolean(data?.submittedProposal);
  const selectionRequired = Boolean(context?.excludedModuleIds.length);
  const choiceDraft = currentSave?.proposal ?? draft.yourModulesProposal;
  const proposal = useMemo(() => data?.status === 'ready' && context && selectionRequired
    ? data.submittedProposal ?? (verified && !pendingSave && !savingSelection && !selectionSaveError && context.screeningReady !== false
      ? reconcileProposal(data, context, choiceDraft ?? undefined)
      : choiceDraft?.contextKey === context.contextKey ? choiceDraft : { contextKey: context.contextKey, selections: [], complete: false }) : null,
  [data, context, selectionRequired, choiceDraft, verified, pendingSave, savingSelection, selectionSaveError]);
  const eligibility = useMemo(() => data && context?.proposalPolicy === PROPOSAL_POLICY
    ? proposalEligibility(data, context, proposal?.selections ?? []) : undefined, [data, context, proposal]);
  useEffect(() => {
    if (readOnly || submitted || !context || !verified || context.screeningReady === false || pendingSave || savingSelection || selectionSaveError) return;
    if (Boolean(draft?.yourModulesSelectionRequired) !== selectionRequired)
      setSection('yourModulesSelectionRequired', selectionRequired);
    if (!selectionRequired) {
      if (draft?.yourModulesProposal) setSection('yourModulesProposal', null);
      return;
    }
    if (!proposal || !context.selectionKnown || !context.scheduleReady) return;
    if (JSON.stringify(draft?.yourModulesProposal) !== JSON.stringify(proposal))
      setSection('yourModulesProposal', proposal);
  }, [readOnly, submitted, proposal, context, selectionRequired, draft?.yourModulesSelectionRequired, draft?.yourModulesProposal, setSection,
    verified, pendingSave, savingSelection, selectionSaveError]);
  useLayoutEffect(() => {
    let cancelled = false;
    const active = () => !cancelled && session.current === sessionVersion;
    setState(previous => previous.scope === scope ? previous : { scope, data: peekYourModules(kind, userId, dependency) });
    void getYourModules(kind, userId, dependency, true).then(data => {
      if (!active()) return;
      if (!matchesAcademicContext(data, programme, assignedCohort)) {
        throw new Error('Your modules do not match the current programme and cohort. Please retry.');
      }
      setState({ scope, request: requestKey, data });
    }).catch((error: Error) => {
      if (active()) setState(previous => ({ scope, request: requestKey,
        data: previous.scope === scope ? previous.data : undefined, error: error.message }));
    });
    return () => { cancelled = true; };
  }, [userId, kind, dependency, scope, requestKey, programme, assignedCohort, sessionVersion]);
  const previousReview = useRef({ userId, academicScope });
  useLayoutEffect(() => {
    if (isCommercial || readOnly) return;
    let active = true;
    if (previousReview.current.userId === userId && previousReview.current.academicScope !== academicScope) {
      invalidateCachedResource('wizard-cohort-review', userId);
    }
    previousReview.current = { userId, academicScope };
    setReviewAction(undefined);
    void getCohortReview(userId, true).then(data => {
      if (active && session.current === sessionVersion) setReviewSnapshot({ request: requestKey, data });
    }).catch(() => {
      if (active && session.current === sessionVersion) setReviewAction({ scope, error: 'Could not check the current cohort review.' });
    });
    return () => { active = false; reviewGeneration.current += 1; };
  }, [userId, isCommercial, readOnly, academicScope, requestKey, scope, sessionVersion]);
  const reviewCurrent = !isCommercial && !readOnly && matchingReview(cohortReview, data, programme) &&
    cohortReview?.status === 'pending' && !cohortReview.yourModulesReviewed;
  const canConfirmReview = reviewCurrent && reviewSnapshot?.request === requestKey && verified && !reviewBusy && !reviewError &&
    !pendingSave && !savingSelection && !selectionSaveError && data?.status === 'ready' && !submitted;
  const confirmReview = async () => {
    const target = cohortReview?.current;
    if (!canConfirmReview || !target || !cohortReview) return;
    const operation = lifetime.current;
    const reviewVersion = reviewGeneration.current;
    const active = () => operation === lifetime.current && reviewVersion === reviewGeneration.current && session.current === sessionVersion;
    setReviewAction({ scope, busy: true });
    try {
      const latest = await getCohortReview(userId, true);
      if (!active()) return;
      setReviewSnapshot({ request: requestKey, data: latest });
      if (!latest || !matchingReview(latest, data, programme) || latest.status !== 'pending' || latest.yourModulesReviewed ||
          latest.reason !== cohortReview.reason || latest.previous?.cohortId !== cohortReview.previous?.cohortId ||
          ('at' in latest ? latest.at : undefined) !== ('at' in cohortReview ? cohortReview.at : undefined)) {
        setReviewAction({ scope });
        return;
      }
      const saved = await acknowledgeCohortReview(userId, 'yourModules', target.cohortId);
      if (active()) { setReviewSnapshot({ request: requestKey, data: saved }); setReviewAction({ scope }); }
    } catch (reason) {
      if (active()) setReviewAction({ scope, error: reason instanceof Error ? reason.message : 'Could not save the review.' });
    }
  };
  const reload = () => { setRetry(value => value + 1); retryRadarImpact?.(); };
  const retryButton = <button type="button" className="mt-2 rounded-lg border border-purple-300 px-3 py-1 text-sm text-purple-900" onClick={reload}>Retry</button>;
  if (loadError && !data) return <section aria-label="Your Modules">{!compactLearnerHeader && <h2 className="text-xl font-semibold">Your Modules</h2>}<p role="alert" className="mt-3 text-red-700">{loadError}</p>{retryButton}</section>;
  if (!data) return <section aria-label="Your Modules" role="status"><RowsSkeleton rows={5} avatar={false} /></section>;
  if (data.status !== 'ready') return <section aria-label="Your Modules">{!compactLearnerHeader && <h2 className="text-xl font-semibold">Your Modules</h2>}<p role="status" className="mt-3">{data.message}</p>{retryButton}</section>;
  const homeStart = new Map((data.offerings ?? []).filter(item => item.home).map(item => [item.moduleId, item.start]));
  const modules = data.modules.filter(module => !data.requiresModuleSelection || context?.screening[module.id] !== undefined)
    .sort((a, b) => (homeStart.get(a.id) ?? '9999-12-31').localeCompare(homeStart.get(b.id) ?? '9999-12-31') || a.name.localeCompare(b.name));
  const excluded = modules.filter(module => context?.excludedModuleIds.includes(module.id));
  const remaining = modules.filter(module => !context?.excludedModuleIds.includes(module.id));
  const results = new Map(modules.map(module => [module.id, context?.screening[module.id] ?? 'unavailable'] as const));
  const hasSelection = Boolean(excluded.length && context?.selectionKnown && proposal);
  const chosen = proposal?.selections ?? [];
  const choices = hasSelection ? eligibility
    ? (data.offerings ?? []).filter(item => eligibility.get(item.id)?.available && !chosen.some(choice => choice.moduleId === requiredModule(item)))
    : nextDeliveryOptions(data, context!, chosen) : [];
  const selectable = new Set([...choices.map(item => item.id), ...chosen.map(item => item.deliveryId)]);
  const canEditDelivery = hasSelection && !readOnly && !submitted && verified && !pendingSave && !savingSelection && !reviewBusy;
  const queueProposal = (proposal: YourModulesProposal | null | undefined) => {
    if (proposal) setSelectionSave({ scope, proposal, pending: true });
  };
  const update = (items: YourModulesProposal['selections']) => {
    if (!context || !canEditDelivery) return;
    const next = reconcileProposal(data, context, {
      contextKey: context.contextKey, selections: items, complete: false,
    });
    setSection('yourModulesProposal', next);
    queueProposal(next);
  };
  return <section aria-label="Your Modules">
    {!compactLearnerHeader && <h2 className="text-xl font-semibold text-purple-950">Your Modules</h2>}
    {loadError && <div role="alert" className="mt-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
      Could not refresh module information. The last loaded view is shown for reference; changes are unavailable until Retry succeeds. {retryButton}
    </div>}
    {!verified && !loadError && <p role="status" className="mt-3 text-sm text-foreground-600">Checking current module information…</p>}
    {(submitted || data.trainingPlanStatus) && <div role="status" className="mt-4 rounded-xl border border-purple-200 bg-purple-50 p-4"><h3 className="font-semibold text-purple-950">{data.trainingPlanStatus === 'approved' ? 'Training Plan Approved' : 'Training Plan Under Review'}</h3><p>{data.trainingPlanStatus === 'approved' ? 'Your approved deliveries and scheduled teaching sessions are shown below.' : 'Your modules will be assigned once your assessor has reviewed and approved your training plan.'}</p>{submitted && data.trainingPlanStatus !== 'approved' && <p className="mt-2 text-sm">Submitted proposal · Read-only historical snapshot</p>}</div>}
    {data.trainingPlanStatus !== 'approved' && <>
    <p className="mt-3 text-sm font-medium">{data.programmeName} · Cohort: {data.homeCohort?.name}</p>
    {!submitted && reviewCurrent && (
      <div className="mt-3 rounded-lg border border-amber-300 bg-amber-50 p-4" role="status">
        <p>{cohortReview.reason === 'pathway_changed' ? 'Your pathway or module choices changed. Review your updated modules and schedule. Your home cohort is unchanged.' : cohortReview.reason === 'programme_changed' ? 'Your programme has changed. Review the new programme modules and schedules before finishing onboarding.' : <>Your cohort changed from {cohortReview.previous?.cohortName} to {cohortReview.current?.cohortName}. Review these modules and schedules before finishing onboarding.</>}</p>
        <button type="button" className="mt-3 rounded-lg bg-purple-700 px-3 py-2 text-sm font-semibold text-white" disabled={!canConfirmReview}
          onClick={confirmReview}>Confirm Your Modules review</button>
      </div>
    )}
    {reviewError && <p role="alert" className="mt-2 text-sm text-red-700">{reviewError}{' '}
      <button type="button" className="underline" onClick={reload}>Retry</button>
    </p>}
    {data.curriculumContext === 'common' || data.curriculumContext === 'reference'
      ? <p className="mt-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm" role="status">
          This is the {data.curriculumContext === 'reference' ? 'administrator-selected reference' : 'shared'} cohort curriculum. Your teaching schedule will be confirmed after onboarding submission.
        </p> : null}
    {excluded.length > 0 && <div className="mt-4 rounded-xl border border-green-300 bg-green-50 p-4" role="status">
      <strong className="text-green-900">Potential prior learning: {excluded.map(module => module.name).join(', ')}</strong>
      <p className="mt-1 text-sm">Your Skills Radar answers indicate prior learning in {excluded.length === 1 ? 'this module' : 'these modules'}, so {excluded.length === 1 ? 'it is' : 'they are'} omitted from this proposed order. This is provisional. The modules remain in your formal Training Plan until RPL is approved.</p>
    </div>}
    {context && (!context.selectionKnown || !context.scheduleReady) && <div className="mt-4 rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm" role="alert">
      {context.selectionKnown && context.screeningReady !== false ? 'The proposal cannot currently be completed with the available deliveries and study-gap limits. Please contact admissions.' : 'Your saved Skills Radar results or module choices cannot yet be verified. Please retry or contact admissions.'}
      <div>{retryButton}</div>
    </div>}
    {modules.some(module => results.get(module.id) === 'unavailable') && <p className="mt-3 text-sm text-amber-900" role="status">Some Skills Radar results are unavailable. An unavailable result is not a negative assessment.</p>}
    {!modules.length ? <p className="mt-4">No academic modules are published for this programme.</p> : <>
      <div className="mt-4 overflow-x-auto rounded-xl border border-purple-200">
        <table className="w-full text-left text-sm">
          <thead className="bg-purple-100"><tr><th className="p-3">{selectionRequired ? 'Remaining module' : 'Module'}</th><th className="p-3">Duration</th><th className="p-3">Skills Radar result</th></tr></thead>
          <tbody>{remaining.map(module => <tr key={module.id} className="border-t border-purple-100">
            <td className="p-3">{module.name}{context?.fixedModuleIds.includes(module.id) && excluded.length > 0 && <span className="ml-2 rounded-full bg-purple-100 px-2 py-1 text-xs font-medium text-purple-900">Fixed</span>}</td>
            <td className="whitespace-nowrap p-3">{module.weeks} {module.weeks === 1 ? 'week' : 'weeks'}</td>
            <td className="p-3">{results.get(module.id) === 'none' ? 'No prior-learning indication' : 'Skills Radar result unavailable'}</td>
          </tr>)}</tbody>
        </table>
      </div>
      <div tabIndex={missingSelection ? -1 : undefined} aria-invalid={missingSelection ? true : undefined} aria-describedby={missingSelection ? 'module-selection-error' : undefined} className={missingSelection ? 'rounded-xl border border-red-500 p-2' : undefined}>
      <ModuleTimeline data={data} modules={remaining} results={results}
        proposalMode={hasSelection} fixedModuleIds={new Set(context?.fixedModuleIds ?? [])}
        eligibility={eligibility}
        selectedDeliveryIds={new Set(chosen.map(item => item.deliveryId))}
        selectableDeliveryIds={selectable}
        selectionStatus={hasSelection && !submitted && !readOnly && context!.selectableModuleIds.length > 0 ? <div className="mt-3 text-sm">
          <p>Select one delivery for each remaining module. Select it again to clear your choice.</p>
          <p className="mt-2 font-medium" role="status">{chosen.length} of {context!.selectableModuleIds.length} remaining modules selected</p>
          {(pendingSave || savingSelection) && <p role="status">Saving timeline selection…</p>}
          {selectionSaveError && <p role="alert">{selectionSaveError} <button type="button" className="underline" disabled={!verified}
            onClick={() => queueProposal(choiceDraft)}>Retry saving</button></p>}
          {!proposal!.complete && !choices.length && <p className="mt-2 text-amber-900" role="alert">No suitable delivery is available for the next module. Change an earlier choice or contact admissions.</p>}
        </div> : undefined}
        onSelectOffering={canEditDelivery ? offering => {
          const index = chosen.findIndex(item => item.deliveryId === offering.id);
          if (index >= 0) update(chosen.filter((_, position) => position !== index));
          else if (choices.some(item => item.id === offering.id))
            update([...chosen, { moduleId: requiredModule(offering)!, deliveryId: offering.id }]);
        } : undefined} />
      {missingSelection && <FieldError id="module-selection-error" message="Choose and save one delivery for each remaining module." />}
      </div>
    </>}
    </>}
    <PersonalLearningCalendar kind={isCommercial ? 'commercial' : 'apprenticeship'} learnerId={userId}
      refreshKey={JSON.stringify(proposal)} paused={Boolean(pendingSave || savingSelection || selectionSaveError)} readOnly={readOnly || !verified} staff={staff} />
  </section>;
}
