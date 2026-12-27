import { useEffect, useRef, useState } from 'react';
import { Pencil } from 'lucide-react';
import { Link } from 'react-router-dom';
import type { LearnerKind } from '@/api/learnerDetail';
import { calculateRplReview, type RplCalculation, type SuitabilityRplEvidence, type SuitabilityRplReport, type SuitabilityRplSavePayload } from '@/api/suitabilityRplReport';

type Form = Omit<SuitabilityRplSavePayload, 'revision' | 'finalise'>;
const box = 'rounded-2xl border border-foreground-200 bg-background-50 p-5';
const input = 'rounded-lg border border-foreground-200 bg-white px-3 py-2 text-sm disabled:bg-background-100';
const button = 'rounded-lg border border-purple-300 bg-white px-3 py-2 text-sm font-semibold text-purple-900 disabled:opacity-50';
const show = (value: string | number | null | undefined) => value == null ? 'Not available' : Number(value).toLocaleString('en-GB', { maximumFractionDigits: 2 });
const money = (value: string | null | undefined) => value == null ? 'Not available' : new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'GBP' }).format(Number(value));

export function RplProposalSummary({ proposal, form, standardModules }: {
  proposal?: SuitabilityRplEvidence['proposedPlan']; form: Form;
  standardModules?: SuitabilityRplEvidence['trainingPlan']['modules'];
}) {
  const plan = proposal;
  if (!plan) return null;
  const chosen = form.reductions.filter(row => !standardModules || Number(row.reducedHours) === Number(standardModules.find(module => module.moduleId === row.moduleId)?.plannedHours)).map(row => row.moduleId);
  const mismatch = plan && form.relevantPriorLearning !== null && (form.relevantPriorLearning === false ||
    chosen.length !== form.reductions.length || chosen.length !== plan.state.excludedModuleIds.length || plan.state.excludedModuleIds.some(id => !chosen.includes(id)));
  return <section className="mt-5 rounded-xl border border-purple-200 bg-purple-50 p-4" aria-label="Learner's Proposed Learning Plan">
    <h4 className="font-semibold text-purple-950">Learner's Proposed Learning Plan</h4>
    <p className="mt-1 text-sm font-medium">Submitted proposal — advisory</p>
    {plan && <ul className="mt-3 space-y-2 text-sm">{plan.data.modules.map(module => {
      const excluded = plan.state.excludedModuleIds.includes(module.id);
      const fixed = plan.state.fixedModuleIds.includes(module.id);
      const selected = plan.saved.selections.find(row => row.moduleId === module.id);
      const delivery = selected ? plan.data.offerings?.find(row => row.id === selected.deliveryId)
        : fixed ? plan.data.offerings?.find(row => row.home && row.moduleId === module.id) : undefined;
      return <li key={module.id}><strong>{module.name}</strong> — {excluded ? 'Proposed exclusion (Potential Prior Learning)' : fixed ? 'Fixed home module' : 'Selected remaining delivery'}
        {!excluded && <span className="block text-xs text-foreground-600">{delivery ? `${delivery.cohortName} · ${delivery.start} – ${delivery.end}` : 'Delivery not selected'}{delivery && !delivery.home ? ' · Alternative cohort curriculum' : ''}</span>}
      </li>;
    })}</ul>}
    {mismatch && <p className="mt-3 text-xs text-amber-900">The assessment exclusions differ from this proposal. These delivery preferences are advisory and are not applied to the assessed or official plan.</p>}
  </section>;
}

export function RplPlanReview({ kind, learnerId, evidence, report, form, onChange, onTemporaryHoursChange, onStaleRevision }: {
  kind: LearnerKind; learnerId: string; evidence: SuitabilityRplEvidence; report: SuitabilityRplReport | null;
  form: Form; onChange: (changes: Partial<Form>, invalidate?: boolean) => void;
  onTemporaryHoursChange?: (active: boolean) => void;
  onStaleRevision?: () => void;
}) {
  const locked = report?.status === 'finalised';
  const [calculation, setCalculation] = useState<RplCalculation | null>(report?.assessmentReview ?? null);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [overrides, setOverrides] = useState<Record<string, string>>({});
  const [editing, setEditing] = useState<string | null>(null);
  const [hoursInput, setHoursInput] = useState('');
  const [hoursError, setHoursError] = useState('');
  const lastValidBasis = useRef('');
  const staleRevisionCallback = useRef(onStaleRevision);
  useEffect(() => { staleRevisionCallback.current = onStaleRevision; }, [onStaleRevision]);
  const payload = JSON.stringify({ relevantPriorLearning: form.relevantPriorLearning,
    reductionJustified: form.reductionJustified, reductions: form.reductions,
    deliverySelections: form.deliverySelections, financialReduction: form.financialReduction,
    financialReason: form.financialReason, financialContext: form.financialContext,
    baselineHash: form.baselineHash, revision: report?.revision || 0, finalise: false,
    draftHoursOverrides: overrides });
  useEffect(() => { setOverrides({}); setEditing(null); }, [report?.sourceSnapshotHash]);
  useEffect(() => {
    if (locked) { setCalculation(report?.assessmentReview ?? null); return; }
    let active = true;
    const values = JSON.parse(payload);
    const basis = JSON.stringify([values.revision, values.baselineHash, values.relevantPriorLearning,
      values.reductionJustified, values.reductions, values.deliverySelections, values.draftHoursOverrides]);
    setPending(true);
    const timer = window.setTimeout(() => {
      void calculateRplReview(kind, learnerId, JSON.parse(payload)).then(result => {
        if (active) { lastValidBasis.current = basis; setCalculation(result.calculation); setError(''); }
      }).catch(cause => { if (active) {
        if (cause.message === 'This report changed in another session. Reload before calculating.') staleRevisionCallback.current?.();
        setError(cause.message || 'Calculation unavailable');
        // Keep the still-valid suggestion available when only a manual amount is
        // invalid. Never show that invalid amount as a confirmed adjustment.
        setCalculation(current => lastValidBasis.current === basis && current
          ? { ...current, confirmedDiscount: null, adjustedPrice: null } : null);
      } })
        .finally(() => { if (active) setPending(false); });
    }, 200);
    return () => { active = false; clearTimeout(timer); };
  }, [payload, kind, learnerId, locked, report?.assessmentReview]);
  const modules = evidence.trainingPlan.modules;
  const missingHours = modules.filter(module => module.plannedHours == null).map(module => module.title);
  const effectiveHours = (module: typeof modules[number]) => overrides[module.moduleId] ?? module.plannedHours;
  const hasOverrides = Object.keys(overrides).length > 0;
  useEffect(() => { onTemporaryHoursChange?.(hasOverrides); }, [hasOverrides, onTemporaryHoursChange]);
  const proposal = evidence.proposedPlan;
  const reducing = form.relevantPriorLearning === true && form.reductionJustified === true;
  const add = (id: string) => {
    const module = modules.find(item => item.moduleId === id)!;
    return { moduleId: id, reducedHours: Number(effectiveHours(module)), ksbCodes: [], evidence: '', assessorComments: '' };
  };
  const toggle = (id: string, checked: boolean) => onChange({
    reductions: checked ? [...form.reductions, add(id)] : form.reductions.filter(row => row.moduleId !== id),
    // A changed exclusion set cannot silently inherit a previously assessed delivery plan.
    deliverySelections: [],
  });
  const proposedIds = proposal?.state.excludedModuleIds ?? [];
  const fullIds = form.reductions.filter(row => {
    const module = modules.find(item => item.moduleId === row.moduleId);
    return module && Number(row.reducedHours) === Number(effectiveHours(module));
  }).map(row => row.moduleId);
  const differs = proposal && (proposedIds.length !== fullIds.length || proposedIds.some(id => !fullIds.includes(id)) || form.reductions.length !== fullIds.length);
  const differentAmount = Boolean(form.financialReduction?.trim()) && calculation?.suggestedDiscount != null &&
    Number.isFinite(Number(form.financialReduction)) && Number(form.financialReduction) !== Number(calculation.suggestedDiscount);
  return <>
    <section className={box} aria-label="Standard and proposed learning plans">
      <h3 className="font-heading text-lg font-semibold">{reducing ? 'Module reductions' : 'Standard Training Plan'}</h3>
      {kind === 'apprenticeship' && report?.status === 'finalised' && report.planApplicationStatus === 'not_applied' && <p role="status" className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">This assessment is finalised, but its Training Plan has not been applied. Existing assignments are preserved pending controlled reconciliation; do not finalise this report again.</p>}
      <p className="mt-1 text-sm text-foreground-500">Programme Structure · {evidence.trainingPlan.homeCohort?.name} · Frozen curriculum and pricing. Assessment only; official assignments remain unchanged.</p>
      {!evidence.trainingPlan.available && <div role="alert" className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
        <p>{missingHours.length ? `Authoritative hours are missing for ${missingHours.join(', ')}.` : evidence.trainingPlan.message}</p>
        <p className="mt-1">Review the LMS source and apply the relevant Programme Structure update. If source hours are still missing, correct them in LMS first. Return here and explicitly refresh this report&apos;s frozen evidence before saving reductions.</p>
        {evidence.trainingPlan.programmeId && <Link className="mt-2 inline-block font-semibold underline" to={`/users/programme-structure?programme=${encodeURIComponent(evidence.trainingPlan.programmeId)}`} target="_blank" rel="noopener noreferrer">Open Programme Structure in a new tab</Link>}
      </div>}
      {reducing && !proposal && <p className="mt-3 text-sm">No submitted proposal in this report evidence. Record the assessor's decision against the standard modules below.</p>}
      {reducing && differs && <p className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">Assessor exclusions differ from the learner's proposal. Proposed: {proposedIds.map(id => modules.find(module => module.moduleId === id)?.title || id).join(', ') || 'none'}. Assessor: {fullIds.map(id => modules.find(module => module.moduleId === id)?.title || id).join(', ') || 'none'}. Delivery preferences have not been accepted as an adjusted plan. Official assignments remain unchanged.</p>}
      <div className="mt-4 space-y-3">{modules.map(module => {
        const row = form.reductions.find(item => item.moduleId === module.moduleId);
        const hours = effectiveHours(module);
        const isPartial = Boolean(row && Number(row.reducedHours) !== Number(hours));
        return <article key={module.moduleId} className="rounded-xl bg-purple-50/60 p-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="flex min-w-0 items-center gap-3 font-semibold">{reducing && <input type="checkbox" aria-label={`Reduce ${module.title}`} checked={!!row} disabled={locked || hours == null || Number(hours) === 0} onChange={e => toggle(module.moduleId, e.target.checked)} />}{module.title}</label>
            <div className="ml-auto flex shrink-0 items-center gap-2 text-sm"><span>{show(hours)} hours · {module.durationWeeks ?? 'Unknown'} weeks{overrides[module.moduleId] && <span className="ml-1 text-xs font-medium text-amber-800">Draft override</span>}</span>
              {reducing && !locked && <button type="button" aria-label={`Edit hours for ${module.title}`} title={`Edit temporary hours for ${module.title}`} className="rounded-lg p-2 text-primary-700 hover:bg-purple-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500" onClick={() => { setEditing(module.moduleId); setHoursInput(String(hours ?? '')); setHoursError(''); }}><Pencil size={15} /></button>}</div>
          </div>
          <p className="mt-1 text-xs text-foreground-500">{module.start ?? 'Dates not configured'} {module.end && `– ${module.end}`}</p>
          {editing === module.moduleId && <div className="mt-2 flex flex-wrap items-end gap-2"><label className="text-xs font-semibold">Temporary module hours<input type="number" min="0.01" max="10000" step="0.01" value={hoursInput} onChange={event => { setHoursInput(event.target.value); setHoursError(''); }} className={`${input} mt-1 block w-32`} /></label><button type="button" className={button} onClick={() => {
            const value = Number(hoursInput);
            if (!hoursInput.trim() || !Number.isFinite(value) || value <= 0 || value > 10000 || !/^\d+(?:\.\d{1,2})?$/.test(hoursInput.trim())) { setHoursError('Enter a positive number up to 10,000 with at most two decimal places.'); return; }
            if (row && Number(row.reducedHours) > value && Number(row.reducedHours) !== Number(hours)) { setHoursError('The existing partial reduction exceeds these hours. Change the reduction first.'); return; }
            if (row && Number(row.reducedHours) === Number(hours)) onChange({ reductions: form.reductions.map(item => item.moduleId === module.moduleId ? { ...item, reducedHours: value } : item) });
            setOverrides(current => ({ ...current, [module.moduleId]: value.toFixed(2) })); setEditing(null);
          }}>Apply</button><button type="button" className={button} onClick={() => { setEditing(null); setHoursError(''); }}>Cancel</button>{overrides[module.moduleId] && <button type="button" className={button} onClick={() => {
            const authoritativeHours = module.plannedHours;
            if (row && authoritativeHours == null) { setHoursError('This module has no authoritative hours to restore. Uncheck the reduction first.'); return; }
            if (row && Number(row.reducedHours) > Number(authoritativeHours) && Number(row.reducedHours) !== Number(hours)) { setHoursError('The partial reduction exceeds authoritative hours. Change the reduction first.'); return; }
            if (row && Number(row.reducedHours) === Number(hours)) onChange({ reductions: form.reductions.map(item => item.moduleId === module.moduleId ? { ...item, reducedHours: Number(authoritativeHours) } : item) });
            setOverrides(current => { const next = { ...current }; delete next[module.moduleId]; return next; });
            setEditing(null); setHoursError('');
          }}>Restore authoritative hours</button>}{hoursError && <p role="alert" className="w-full text-xs text-red-700">{hoursError}</p>}</div>}
          {reducing && row && isPartial && <p className="mt-2 text-sm text-amber-900">Existing partial reduction: {show(row.reducedHours)} hours. Preserved unchanged. Unchecking removes this reduction; selecting again uses full module hours.</p>}
          {row && (row.evidence || row.assessorComments || row.ksbCodes.length > 0) && <p className="mt-2 text-xs text-foreground-500">Saved assessment evidence is retained with this reduction.</p>}
        </article>;
      })}</div>
      {hasOverrides && <p className="mt-3 text-xs text-amber-900">Temporary hours affect this draft preview only. Saving or finalising uses authoritative hours; reductions that rely on these estimates will be rejected.</p>}
      {error && <p role="alert" className="mt-3 text-red-700">{error}</p>}
      {pending && <p role="status" className="mt-3 text-sm">Calculating…</p>}
      {calculation && !pending && <>{calculation.draftEstimate && <p className="mt-3 text-xs font-semibold text-amber-900">Draft estimate using temporary module hours</p>}<div className="mt-4 grid gap-2 sm:grid-cols-4">{[['Original hours', calculation.originalHours], ['RPL reduction', calculation.reductionHours], ['Remaining hours', calculation.remainingHours], ['RPL percentage', calculation.reductionPercentage]].map(([title, value]) => <div key={title} className="rounded-lg bg-purple-100 p-3"><p className="text-xs">{title}</p><strong>{show(value)}{value != null ? title === 'RPL percentage' ? '%' : ' hours' : ''}</strong></div>)}</div>
        <p className="mt-3 text-sm">Delivery curriculum difference: {show(calculation.deliveryHoursDifference)} hours. Projected delivery-plan hours: {show(calculation.projectedDeliveryHours)}. Delivery differences do not increase the RPL discount.</p></>}
    </section>
    <section className={box} aria-label="Programme cost adjustment">
      <h3 className="font-heading text-lg font-semibold">Programme cost adjustment</h3>
      <p className="mt-1 text-xs text-foreground-500">Confirm the financial reduction here and review the report before finalising. Finalise Report saves the current decisions and approves the learner-specific price and programme dates together.</p>
      <div className="mt-4 grid gap-3 sm:grid-cols-3">{[['Original programme cost', evidence.trainingPlan.pricing?.originalPrice], ['EPA cost (unchanged)', evidence.trainingPlan.pricing?.epaCost], ['Training cost excluding EPA', calculation?.trainingCost]].map(([title, value]) => <div key={title}><p className="text-xs text-foreground-500">{title}</p><strong>{money(value)}</strong></div>)}</div>
      {!reducing ? <p className="mt-4 text-sm">No RPL financial reduction is proposed. Finalising retains the original Programme Structure price for this learner.</p> : <>
        {hasOverrides && <p className="mt-3 text-sm text-amber-900">Financial confirmation is disabled while temporary hours are active. Correct the authoritative curriculum and refresh the frozen report evidence before confirming an amount.</p>}
        <p className="mt-3 text-sm">RPL reduction: {show(calculation?.reductionPercentage)}{calculation?.reductionPercentage != null ? '%' : ''}. Suggested reduction: {money(calculation?.suggestedDiscount)}.</p>
        <label className="mt-3 block text-sm font-medium">Confirmed financial reduction (£)
          <input aria-label="Confirmed financial reduction" className={`${input} mt-1 block w-full placeholder:text-gray-400`} type="text" inputMode="decimal" disabled={locked || hasOverrides || calculation?.suggestedDiscount == null && !form.financialReduction} placeholder={calculation?.suggestedDiscount != null ? money(calculation.suggestedDiscount) : 'Not available'} value={form.financialReduction ?? ''} onChange={e => onChange({ financialReduction: e.target.value, financialContext: calculation?.contextKey ?? form.financialContext }, false)} />
        </label>
        <button type="button" className={`${button} mt-2`} disabled={locked || hasOverrides || pending || calculation?.suggestedDiscount == null} onClick={() => onChange({ financialReduction: calculation!.suggestedDiscount!, financialReason: '', financialContext: calculation!.contextKey }, false)}>Use suggested amount</button>
        {differentAmount && <label className="mt-3 block text-sm">Reason for a different amount<input aria-label="Financial adjustment reason" className={`${input} mt-1 block w-full`} disabled={locked} value={form.financialReason ?? ''} onChange={e => onChange({ financialReason: e.target.value }, false)} /></label>}
        <p className="mt-3 font-semibold">{hasOverrides || !form.financialReduction ? 'Estimated adjusted programme cost' : 'Adjusted programme cost'}: {money(!pending ? hasOverrides || !form.financialReduction ? calculation?.suggestedAdjustedPrice : calculation?.adjustedPrice : null)}</p>
        {!form.financialReduction && <p className="mt-1 text-sm text-foreground-500">No financial reduction confirmed. The suggestion has not been accepted.</p>}
        {calculation?.financialReviewedAt && <p className="mt-2 text-xs">Recorded by {calculation.financialReviewedBy} · {calculation.financialReviewedAt}</p>}
      </>}
    </section>
  </>;
}
