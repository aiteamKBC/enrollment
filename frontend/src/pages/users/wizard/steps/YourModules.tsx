import { useContext, useEffect, useMemo, useRef, useState } from 'react';
import { AuthContext } from '@/hooks/useAuth.helpers';
import { request } from '@/features/programme-suitability/api';
import { requiredModule, nextDeliveryOptions, proposalEligibility, PROPOSAL_POLICY, reconcileProposal, type YourModulesData, type YourModulesProposal } from '@/features/programme-suitability/your-modules/model';
import { createCachedResource } from '@/api/cachedRequest';
import { SCREENING_RULE_CHANGED } from '@/features/programme-suitability/skills-radar/catalogue/screeningRefresh';
import { ModuleTimeline } from '@/features/programme-suitability/your-modules/ModuleTimeline';
import { acknowledgeCohortReview, getCohortReview, type CohortReview } from '@/features/programme-suitability/api';
import { useWizard } from '../WizardContext.helpers';
import { PersonalLearningCalendar } from '@/features/personal-calendar/PersonalLearningCalendar';
import { useMissing } from '../stepErrors.helpers';
import { FieldError } from '../stepErrors';
import { useCompactLearnerStepHeader } from '@/features/learner-enrolment/enrolmentPresentation';
import { RowsSkeleton } from '@/components/feature/Skeletons';

const proposalReads = createCachedResource<YourModulesData>('your-modules-proposal', key => {
  const [kind, id] = JSON.parse(key) as string[];
  return request(`/enrolment_api/programme-suitability/${kind}/${id}/your-modules/`);
}, 0);

export default function YourModules() {
  const account = useContext(AuthContext)?.auth.account;
  const staff = account?.role === 'admin' || account?.role === 'staff';
  const compactLearnerHeader = useCompactLearnerStepHeader();
  const { userId, isCommercial, retryRadarImpact, suitability, modules: programmeModules, radarImpact,
    ilrSavedAt, draft, setSection, readOnly, saveIlr } = useWizard();
  const [state, setState] = useState<{ data?: YourModulesData; error?: string }>({});
  const [cohortReview, setCohortReview] = useState<CohortReview | null>(null);
  const [reviewError, setReviewError] = useState('');
  const [reviewBusy, setReviewBusy] = useState(false);
  const [retry, setRetry] = useState(0);
  const radarLevels = Object.fromEntries(Object.entries(draft?.skillsRadar?.assessments ?? {})
    .filter(([, answer]) => typeof answer.level === 'string').map(([id, answer]) => [id, answer.level]));
  const radarSignature = JSON.stringify(Object.entries(radarLevels).sort(([a], [b]) => a.localeCompare(b)));
  const lastSavedRadar = useRef({ at: ilrSavedAt, signature: JSON.stringify(
    Object.entries(radarImpact?.savedLevels ?? radarLevels).sort(([a], [b]) => a.localeCompare(b))) });
  const [savedRadarKey, setSavedRadarKey] = useState('initial');
  useEffect(() => {
    if (lastSavedRadar.current.at === ilrSavedAt) return;
    const changed = lastSavedRadar.current.signature !== radarSignature;
    lastSavedRadar.current = { at: ilrSavedAt, signature: radarSignature };
    if (changed) setSavedRadarKey(radarSignature);
  }, [ilrSavedAt, radarSignature]);
  const curriculumKey = JSON.stringify([programmeModules?.data?.configurationVersion,
    programmeModules?.data?.selectionRevision, programmeModules?.data?.assignedCohortName,
    radarImpact?.cohortId, radarImpact?.modules.map(item => [item.catalogueModuleId, item.revisionId])]);
  useEffect(() => {
    const refresh = () => setRetry(value => value + 1);
    window.addEventListener(SCREENING_RULE_CHANGED, refresh);
    return () => window.removeEventListener(SCREENING_RULE_CHANGED, refresh);
  }, []);
  const [pendingSave, setPendingSave] = useState<string | null>(null);
  const [savingSelection, setSavingSelection] = useState(false);
  const [selectionSaveError, setSelectionSaveError] = useState('');
  const missingSelection = useMissing('Choose and save the remaining modules and deliveries');
  useEffect(() => {
    if (!pendingSave || readOnly || JSON.stringify(draft?.yourModulesProposal) !== pendingSave) return;
    setPendingSave(null);
    setSavingSelection(true);
    setSelectionSaveError('');
    Promise.resolve().then(() => saveIlr()).then(() => setSelectionSaveError('')).catch(reason =>
      setSelectionSaveError(reason instanceof Error ? reason.message : 'Could not save your timeline selection.'))
      .finally(() => setSavingSelection(false));
  }, [pendingSave, draft?.yourModulesProposal, readOnly, saveIlr]);
  useEffect(() => {
    if (!pendingSave && !savingSelection && !selectionSaveError) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [pendingSave, savingSelection, selectionSaveError]);
  const data = state.data;
  useEffect(() => {
    const ready = data?.status === 'ready';
    if (draft.yourModulesReady !== ready) setSection('yourModulesReady', ready);
  }, [data?.status, draft.yourModulesReady, setSection]);
  const context = data?.proposalContext;
  const submitted = Boolean(data?.submittedProposal);
  const selectionRequired = Boolean(context?.excludedModuleIds.length);
  const proposal = useMemo(() => data?.status === 'ready' && context && selectionRequired
    ? data.submittedProposal ?? reconcileProposal(data, context, draft?.yourModulesProposal ?? undefined) : null,
  [data, context, selectionRequired, draft?.yourModulesProposal]);
  const eligibility = useMemo(() => data && context?.proposalPolicy === PROPOSAL_POLICY
    ? proposalEligibility(data, context, proposal?.selections ?? []) : undefined, [data, context, proposal]);
  useEffect(() => {
    if (readOnly || submitted || !context) return;
    if (Boolean(draft?.yourModulesSelectionRequired) !== selectionRequired)
      setSection('yourModulesSelectionRequired', selectionRequired);
    if (!selectionRequired) {
      if (draft?.yourModulesProposal) setSection('yourModulesProposal', null);
      return;
    }
    if (!proposal || !context.selectionKnown || !context.scheduleReady) return;
    if (JSON.stringify(draft?.yourModulesProposal) !== JSON.stringify(proposal))
      setSection('yourModulesProposal', proposal);
  }, [readOnly, submitted, proposal, context, selectionRequired, draft?.yourModulesSelectionRequired, draft?.yourModulesProposal, setSection]);
  useEffect(() => {
    let cancelled = false;
    setState({});
    proposalReads.read(JSON.stringify([isCommercial ? 'commercial' : 'apprenticeship', userId,
      suitability?.state?.selectedProgramme, curriculumKey, savedRadarKey, retry]))
      .then(data => { if (!cancelled) setState({ data }); })
      .catch((error: Error) => { if (!cancelled) setState({ error: error.message }); });
    return () => { cancelled = true; };
  }, [userId, isCommercial, retry, suitability?.state?.selectedProgramme, curriculumKey, savedRadarKey]);
  useEffect(() => {
    if (isCommercial) return;
    let active = true;
    void getCohortReview(userId).then(value => { if (active) setCohortReview(value); }).catch(() => {});
    return () => { active = false; };
  }, [userId, isCommercial, retry]);
  const reload = () => { setRetry(value => value + 1); retryRadarImpact?.(); };
  const retryButton = <button type="button" className="mt-2 rounded-lg border border-purple-300 px-3 py-1 text-sm text-purple-900" onClick={reload}>Retry</button>;
  if (state.error) return <section aria-label="Your Modules">{!compactLearnerHeader && <h2 className="text-xl font-semibold">Your Modules</h2>}<p role="alert" className="mt-3 text-red-700">{state.error}</p>{retryButton}</section>;
  if (!state.data) return <section aria-label="Your Modules" role="status"><RowsSkeleton rows={5} avatar={false} /></section>;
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
  const update = (items: YourModulesProposal['selections']) => {
    if (!context || readOnly || submitted) return;
    const next = reconcileProposal(data, context, {
      contextKey: context.contextKey, selections: items, complete: false,
    });
    setSection('yourModulesProposal', next);
    setPendingSave(JSON.stringify(next));
  };
  return <section aria-label="Your Modules">
    {!compactLearnerHeader && <h2 className="text-xl font-semibold text-purple-950">Your Modules</h2>}
    {(submitted || data.trainingPlanStatus) && <div role="status" className="mt-4 rounded-xl border border-purple-200 bg-purple-50 p-4"><h3 className="font-semibold text-purple-950">{data.trainingPlanStatus === 'approved' ? 'Training Plan Approved' : 'Training Plan Under Review'}</h3><p>{data.trainingPlanStatus === 'approved' ? 'Your approved assignments are available in your Learner Profile Modules tab.' : 'Your modules will be assigned once your assessor has reviewed and approved your training plan.'}</p>{submitted && <p className="mt-2 text-sm">Submitted proposal · Read-only historical snapshot</p>}</div>}
    <p className="mt-3 text-sm font-medium">{data.programmeName} · Cohort: {data.homeCohort?.name}</p>
    {!submitted && cohortReview?.status === 'pending' && !cohortReview.yourModulesReviewed && (
      <div className="mt-3 rounded-lg border border-amber-300 bg-amber-50 p-4" role="status">
        <p>{cohortReview.reason === 'pathway_changed' ? 'Your pathway or module choices changed. Review your updated modules and schedule. Your home cohort is unchanged.' : cohortReview.reason === 'programme_changed' ? 'Your programme has changed. Review the new programme modules and schedules before finishing onboarding.' : <>Your cohort changed from {cohortReview.previous?.cohortName} to {cohortReview.current?.cohortName}. Review these modules and schedules before finishing onboarding.</>}</p>
        <button type="button" className="mt-3 rounded-lg bg-purple-700 px-3 py-2 text-sm font-semibold text-white" disabled={reviewBusy || data.homeCohort?.id !== cohortReview.current?.cohortId}
          onClick={async () => {
            if (!cohortReview.current) return;
            setReviewBusy(true); setReviewError('');
            try { setCohortReview(await acknowledgeCohortReview(userId, 'yourModules', cohortReview.current.cohortId)); }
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
          {selectionSaveError && <p role="alert">{selectionSaveError} <button type="button" className="underline" onClick={() => setPendingSave(JSON.stringify(proposal))}>Retry saving</button></p>}
          {!proposal!.complete && !choices.length && <p className="mt-2 text-amber-900" role="alert">No suitable delivery is available for the next module. Change an earlier choice or contact admissions.</p>}
        </div> : undefined}
        onSelectOffering={hasSelection && !readOnly && !submitted ? offering => {
          const index = chosen.findIndex(item => item.deliveryId === offering.id);
          if (index >= 0) update(chosen.filter((_, position) => position !== index));
          else if (choices.some(item => item.id === offering.id))
            update([...chosen, { moduleId: requiredModule(offering)!, deliveryId: offering.id }]);
        } : undefined} />
      {missingSelection && <FieldError id="module-selection-error" message="Choose and save one delivery for each remaining module." />}
      </div>
    </>}
    <PersonalLearningCalendar kind={isCommercial ? 'commercial' : 'apprenticeship'} learnerId={userId}
      refreshKey={JSON.stringify(proposal)} paused={Boolean(pendingSave || savingSelection || selectionSaveError)} readOnly={readOnly} staff={staff} />
  </section>;
}
