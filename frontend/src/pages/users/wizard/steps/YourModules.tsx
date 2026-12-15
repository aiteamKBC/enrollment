import { useEffect, useMemo, useState } from 'react';
import { requiredModule, nextDeliveryOptions, reconcileProposal, type YourModulesData, type YourModulesProposal } from '@/features/programme-suitability/your-modules/model';
import { ModuleTimeline } from '@/features/programme-suitability/your-modules/ModuleTimeline';
import { acknowledgeCohortReview, getCohortReview, getYourModules, hasFreshYourModules, peekCohortReview, peekYourModules, type CohortReview } from '@/features/programme-suitability/api';
import { useWizard } from '../WizardContext.helpers';
import { PersonalLearningCalendar } from '@/features/personal-calendar/PersonalLearningCalendar';
import { useMissing } from '../stepErrors.helpers';
import { FieldError } from '../stepErrors';
import { useCompactLearnerStepHeader } from '@/features/learner-enrolment/enrolmentPresentation';
import { RowsSkeleton } from '@/components/feature/Skeletons';

export default function YourModules() {
  const compactLearnerHeader = useCompactLearnerStepHeader();
  const { userId, isCommercial, board, retryRadarImpact, suitability, draft, setSection, readOnly, saveIlr, registerStepLeaveGuard } = useWizard();
  const kind = isCommercial ? 'commercial' : 'apprenticeship';
  const dependency = `${kind}:${userId}:${board.programme.name}:${board.programme.cohort}:${board.trainingPlanReview?.reportId ?? ''}:${suitability?.state?.selectedProgramme ?? ''}:${draft.programmeChangeRevision ?? ''}`;
  const [state, setState] = useState<{ dependency: string; data?: YourModulesData; error?: string }>(() =>
    ({ dependency, data: peekYourModules(kind, userId, dependency) }));
  const data = state.dependency === dependency ? state.data : undefined;
  const loadError = state.dependency === dependency ? state.error : undefined;
  const [reviewSnapshot, setReviewSnapshot] = useState<{ dependency: string; data: CohortReview | null }>(() =>
    ({ dependency, data: isCommercial ? null : peekCohortReview(userId) ?? null }));
  const [verifiedDependency, setVerifiedDependency] = useState(() => hasFreshYourModules(kind, userId, dependency) ? dependency : '');
  const verified = verifiedDependency === dependency;
  const cohortReview = reviewSnapshot.dependency === dependency ? reviewSnapshot.data : null;
  const [reviewError, setReviewError] = useState('');
  const [reviewBusy, setReviewBusy] = useState(false);
  const [retry, setRetry] = useState(0);
  const [pendingSave, setPendingSave] = useState<string | null>(null);
  const [savingSelection, setSavingSelection] = useState(false);
  const [selectionSaveError, setSelectionSaveError] = useState('');
  useEffect(() => {
    if (!pendingSave && !savingSelection && !selectionSaveError && !reviewBusy && verified && !loadError) return;
    const unfinished = Boolean(pendingSave || savingSelection || selectionSaveError || reviewBusy);
    return registerStepLeaveGuard(verified && !loadError
      ? 'Wait for the module selection to save, or resolve its error, before leaving.'
      : 'Wait for the current module information to finish checking before continuing.', unfinished);
  }, [pendingSave, savingSelection, selectionSaveError, reviewBusy, verified, loadError, registerStepLeaveGuard]);
  const missingSelection = useMissing('Choose and save the remaining modules and deliveries');
  useEffect(() => {
    if (!pendingSave || readOnly || JSON.stringify(draft?.yourModulesProposal) !== pendingSave) return;
    setPendingSave(null);
    setSavingSelection(true);
    setSelectionSaveError('');
    Promise.resolve().then(() => saveIlr()).then(() => { setSelectionSaveError(''); setRetry(value => value + 1); }).catch(reason =>
      setSelectionSaveError(reason instanceof Error ? reason.message : 'Could not save your timeline selection.'))
      .finally(() => setSavingSelection(false));
  }, [pendingSave, draft?.yourModulesProposal, readOnly, saveIlr]);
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
  const proposal = useMemo(() => data?.status === 'ready' && context && selectionRequired
    ? data.submittedProposal ?? reconcileProposal(data, context, draft?.yourModulesProposal ?? undefined) : null,
  [data, context, selectionRequired, draft?.yourModulesProposal]);
  useEffect(() => {
    if (readOnly || submitted || !context || !verified) return;
    if (Boolean(draft?.yourModulesSelectionRequired) !== selectionRequired)
      setSection('yourModulesSelectionRequired', selectionRequired);
    if (!selectionRequired) {
      if (draft?.yourModulesProposal) setSection('yourModulesProposal', null);
      return;
    }
    if (!proposal || !context.selectionKnown || !context.scheduleReady) return;
    if (JSON.stringify(draft?.yourModulesProposal) !== JSON.stringify(proposal))
      setSection('yourModulesProposal', proposal);
  }, [readOnly, submitted, proposal, context, selectionRequired, draft?.yourModulesSelectionRequired, draft?.yourModulesProposal, setSection, verified]);
  useEffect(() => {
    let cancelled = false;
    // Keep a valid snapshot visible while the same learner's data revalidates.
    // A changed pathway invalidates this resource at the successful mutation.
    getYourModules(kind, userId, dependency, retry > 0)
      .then(data => { if (!cancelled) { setState({ dependency, data }); setVerifiedDependency(dependency); } })
      .catch((error: Error) => { if (!cancelled) setState(previous => previous.dependency === dependency
        ? { ...previous, error: error.message } : { dependency, error: error.message }); });
    return () => { cancelled = true; };
  }, [userId, kind, retry, dependency, suitability?.state?.selectedProgramme]);
  useEffect(() => {
    if (isCommercial) return;
    let active = true;
    void getCohortReview(userId, retry > 0).then(value => { if (active) setReviewSnapshot({ dependency, data: value }); }).catch(() => {});
    return () => { active = false; };
  }, [userId, isCommercial, retry, dependency]);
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
  const hasSelection = Boolean(excluded.length && context?.selectionKnown && context.scheduleReady && proposal);
  const chosen = proposal?.selections ?? [];
  const choices = hasSelection ? nextDeliveryOptions(data, context!, chosen) : [];
  const selectable = new Set([...choices.map(item => item.id), ...chosen.map(item => item.deliveryId)]);
  const update = (items: YourModulesProposal['selections']) => {
    if (!context || readOnly || submitted || loadError || !verified) return;
    const next = reconcileProposal(data, context, {
      contextKey: context.contextKey, selections: items, complete: false,
    });
    setSection('yourModulesProposal', next);
    setPendingSave(JSON.stringify(next));
  };
  return <section aria-label="Your Modules">
    {!compactLearnerHeader && <h2 className="text-xl font-semibold text-purple-950">Your Modules</h2>}
    {loadError && <div role="alert" className="mt-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
      Could not refresh module information. The last loaded view is shown for reference; changes are unavailable until Retry succeeds. {retryButton}
    </div>}
    {!verified && !loadError && <p role="status" className="mt-3 text-sm text-foreground-600">Checking current module information…</p>}
    {(submitted || data.trainingPlanStatus) && <div role="status" className="mt-4 rounded-xl border border-purple-200 bg-purple-50 p-4"><h3 className="font-semibold text-purple-950">{data.trainingPlanStatus === 'approved' ? 'Training Plan Approved' : 'Training Plan Under Review'}</h3><p>{data.trainingPlanStatus === 'approved' ? 'Your approved assignments are available in your Learner Profile Modules tab.' : 'Your modules will be assigned once your assessor has reviewed and approved your training plan.'}</p>{submitted && <p className="mt-2 text-sm">Submitted proposal · Read-only historical snapshot</p>}</div>}
    <p className="mt-3 text-sm font-medium">{data.programmeName} · Cohort: {data.homeCohort?.name}</p>
    {!submitted && cohortReview?.status === 'pending' && !cohortReview.yourModulesReviewed && (
      <div className="mt-3 rounded-lg border border-amber-300 bg-amber-50 p-4" role="status">
        <p>{cohortReview.reason === 'pathway_changed' ? 'Your pathway or module choices changed. Review your updated modules and schedule. Your home cohort is unchanged.' : cohortReview.reason === 'programme_changed' ? 'Your programme has changed. Review the new programme modules and schedules before finishing onboarding.' : <>Your cohort changed from {cohortReview.previous?.cohortName} to {cohortReview.current?.cohortName}. Review these modules and schedules before finishing onboarding.</>}</p>
        <button type="button" className="mt-3 rounded-lg bg-purple-700 px-3 py-2 text-sm font-semibold text-white" disabled={reviewBusy || !verified || Boolean(loadError) || data.homeCohort?.id !== cohortReview.current?.cohortId}
          onClick={async () => {
            if (!cohortReview.current) return;
            setReviewBusy(true); setReviewError('');
            try { setReviewSnapshot({ dependency, data: await acknowledgeCohortReview(userId, 'yourModules', cohortReview.current.cohortId) }); }
            catch (reason) { setReviewError(reason instanceof Error ? reason.message : 'Could not save the review.'); }
            finally { setReviewBusy(false); }
          }}>Confirm Your Modules review</button>
        {reviewError && <p role="alert" className="mt-2 text-sm text-red-700">{reviewError}</p>}
      </div>
    )}
    {data.curriculumContext === 'common' || data.curriculumContext === 'reference'
      ? <p className="mt-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm" role="status">
          This is the {data.curriculumContext === 'reference' ? 'administrator-selected reference' : 'shared'} cohort curriculum. Your teaching schedule will be confirmed after onboarding submission.
        </p> : null}
    {excluded.length > 0 && <div className="mt-4 rounded-xl border border-green-300 bg-green-50 p-4" role="status">
      <strong className="text-green-900">Potential prior learning: {excluded.map(module => module.name).join(', ')}</strong>
      <p className="mt-1 text-sm">Your Skills Radar answers indicate prior learning in {excluded.length === 1 ? 'this module' : 'these modules'}, so {excluded.length === 1 ? 'it is' : 'they are'} omitted from this proposed order. This is provisional. The modules remain in your formal Training Plan until RPL is approved.</p>
    </div>}
    {context && (!context.selectionKnown || !context.scheduleReady) && <div className="mt-4 rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm" role="alert">
      {context.selectionKnown ? 'The original module schedule cannot be verified. Please contact admissions.' : 'Your saved Skills Radar results or module choices cannot yet be verified. Please retry or contact admissions.'}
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
        selectedDeliveryIds={new Set(chosen.map(item => item.deliveryId))}
        selectableDeliveryIds={selectable}
        onSelectOffering={hasSelection && !readOnly && !submitted && verified && !loadError ? offering => {
          const index = chosen.findIndex(item => item.deliveryId === offering.id);
          if (index >= 0) update(chosen.filter((_, position) => position !== index));
          else if (choices.some(item => item.id === offering.id))
            update([...chosen, { moduleId: requiredModule(offering)!, deliveryId: offering.id }]);
        } : undefined} />
      {missingSelection && <FieldError id="module-selection-error" message="Choose and save one delivery for each remaining module." />}
      </div>
      {hasSelection && !submitted && <div className="mt-4 rounded-xl border border-purple-200 bg-purple-50 p-4 text-sm">
        <strong>One delivery option per module</strong>
        <p>Select deliveries on the timeline in your preferred learning order. Select a checked delivery again to clear it. Other options for that module are locked while it is selected.</p>
        <p className="mt-3 font-medium" role="status">{chosen.length} of {context!.selectableModuleIds.length} remaining modules selected</p>
        {(pendingSave || savingSelection) && <p role="status">Saving timeline selection…</p>}
        {selectionSaveError && <p role="alert">{selectionSaveError} <button type="button" className="underline" onClick={() => setPendingSave(JSON.stringify(proposal))}>Retry saving</button></p>}
        {!proposal!.complete && !choices.length && <p className="mt-2 text-amber-900" role="alert">No suitable delivery is available for the next module. Change an earlier choice or contact admissions.</p>}
      </div>}
    </>}
    <PersonalLearningCalendar kind={isCommercial ? 'commercial' : 'apprenticeship'} learnerId={userId}
      refreshKey={JSON.stringify(proposal)} paused={Boolean(pendingSave || savingSelection || selectionSaveError)} readOnly={readOnly || !verified || Boolean(loadError)} />
  </section>;
}
