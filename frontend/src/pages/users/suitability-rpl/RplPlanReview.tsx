import { useEffect, useRef, useState } from 'react';
import type { LearnerKind } from '@/api/learnerDetail';
import { calculateRplReview, type RplCalculation, type SuitabilityRplEvidence, type SuitabilityRplReport, type SuitabilityRplSavePayload, type SuitabilityRplState } from '@/api/suitabilityRplReport';

type Form = Omit<SuitabilityRplSavePayload, 'revision' | 'finalise'>;
const box = 'rounded-2xl border border-foreground-200 bg-background-50 p-5';
const input = 'rounded-lg border border-foreground-200 bg-white px-3 py-2 text-sm disabled:bg-background-100';
const button = 'rounded-lg border border-purple-300 bg-white px-3 py-2 text-sm font-semibold text-purple-900 disabled:opacity-50';
const show = (value: string | number | null | undefined) => value == null ? 'Not available' : Number(value).toLocaleString('en-GB', { maximumFractionDigits: 2 });
const money = (value: string | null | undefined) => value == null ? 'Not available' : new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'GBP' }).format(Number(value));

export function RplProposalSummary({ proposal, preview, form, standardModules }: {
  proposal?: SuitabilityRplEvidence['proposedPlan']; preview?: SuitabilityRplState['proposalPreview']; form: Form;
  standardModules?: SuitabilityRplEvidence['trainingPlan']['modules'];
}) {
  const plan = proposal ?? preview?.proposal;
  const draft = !proposal && preview?.source === 'development_draft';
  if (!plan && !preview?.message) return null;
  const chosen = form.reductions.filter(row => !standardModules || Number(row.reducedHours) === Number(standardModules.find(module => module.moduleId === row.moduleId)?.plannedHours)).map(row => row.moduleId);
  const mismatch = plan && form.relevantPriorLearning !== null && (form.relevantPriorLearning === false ||
    chosen.length !== form.reductions.length || chosen.length !== plan.state.excludedModuleIds.length || plan.state.excludedModuleIds.some(id => !chosen.includes(id)));
  return <section className="mt-5 rounded-xl border border-purple-200 bg-purple-50 p-4" aria-label="Learner's Proposed Learning Plan">
    <h4 className="font-semibold text-purple-950">Learner's Proposed Learning Plan</h4>
    <p className="mt-1 text-sm font-medium">{draft ? 'Draft proposal — not submitted' : 'Submitted proposal — advisory'}</p>
    {draft && <p className="mt-1 text-xs text-amber-900">Development preview only. Excluded from report evidence, AI analysis and issued documents.</p>}
    {!plan && <p role="status" className="mt-2 text-sm">{preview?.message}</p>}
    {plan && <ul className="mt-3 space-y-2 text-sm">{plan.data.modules.map(module => {
      const excluded = plan.state.excludedModuleIds.includes(module.id);
      const fixed = plan.state.fixedModuleIds.includes(module.id);
      const selected = plan.saved.selections.find(row => row.moduleId === module.id);
      const delivery = selected ? plan.data.offerings?.find(row => row.id === selected.deliveryId)
        : fixed ? plan.data.offerings?.find(row => row.home && row.moduleId === module.id) : undefined;
      return <li key={module.id}><strong>{module.name}</strong> — {excluded ? 'Proposed exclusion (Potential Prior Learning)' : fixed ? 'Fixed home module' : 'Selected remaining delivery'}
        {!excluded && <span className="block text-xs text-foreground-600">{delivery ? `${delivery.cohortName} · ${delivery.start} – ${delivery.end}` : 'Delivery not selected'}{delivery && !delivery.home && delivery.equivalence !== 'verified' ? ' · Academic equivalence requires review' : ''}</span>}
      </li>;
    })}</ul>}
    {mismatch && <p className="mt-3 text-xs text-amber-900">The assessment exclusions differ from this proposal. These delivery preferences are advisory and are not applied to the assessed or official plan.</p>}
  </section>;
}

export function RplPlanReview({ kind, learnerId, evidence, report, form, onChange }: {
  kind: LearnerKind; learnerId: string; evidence: SuitabilityRplEvidence; report: SuitabilityRplReport | null;
  form: Form; onChange: (changes: Partial<Form>, invalidate?: boolean) => void;
}) {
  const locked = report?.status === 'finalised';
  const [calculation, setCalculation] = useState<RplCalculation | null>(report?.assessmentReview ?? null);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const lastValidBasis = useRef('');
  const payload = JSON.stringify({ ...form, revision: report?.revision || 0, finalise: false });
  useEffect(() => {
    if (locked) { setCalculation(report?.assessmentReview ?? null); return; }
    let active = true;
    const values = JSON.parse(payload);
    const basis = JSON.stringify([values.revision, values.baselineHash, values.relevantPriorLearning,
      values.reductionJustified, values.reductions, values.deliverySelections]);
    setPending(true);
    const timer = window.setTimeout(() => {
      void calculateRplReview(kind, learnerId, JSON.parse(payload)).then(result => {
        if (active) { lastValidBasis.current = basis; setCalculation(result.calculation); setError(''); }
      }).catch(cause => { if (active) {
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
  const proposal = evidence.proposedPlan;
  const reducing = form.relevantPriorLearning === true && form.reductionJustified === true;
  const add = (id: string) => {
    const module = modules.find(item => item.moduleId === id)!;
    return { moduleId: id, reducedHours: Number(module.plannedHours), ksbCodes: [], evidence: '', assessorComments: '' };
  };
  const toggle = (id: string, checked: boolean) => onChange({
    reductions: checked ? [...form.reductions, add(id)] : form.reductions.filter(row => row.moduleId !== id),
    // A changed exclusion set cannot silently inherit a previously assessed delivery plan.
    deliverySelections: [],
  });
  const proposedIds = proposal?.state.excludedModuleIds ?? [];
  const fullIds = form.reductions.filter(row => Number(row.reducedHours) === Number(modules.find(m => m.moduleId === row.moduleId)?.plannedHours)).map(row => row.moduleId);
  const differs = proposal && (proposedIds.length !== fullIds.length || proposedIds.some(id => !fullIds.includes(id)) || form.reductions.length !== fullIds.length);
  const differentAmount = Boolean(form.financialReduction?.trim()) && calculation?.suggestedDiscount != null &&
    Number.isFinite(Number(form.financialReduction)) && Number(form.financialReduction) !== Number(calculation.suggestedDiscount);
  return <>
    <section className={box} aria-label="Standard and proposed learning plans">
      <h3 className="font-heading text-lg font-semibold">{reducing ? 'Module reductions' : 'Standard Training Plan'}</h3>
      <p className="mt-1 text-sm text-foreground-500">Programme Structure · {evidence.trainingPlan.homeCohort?.name} · Frozen curriculum and pricing. Assessment only; official assignments remain unchanged.</p>
      {!evidence.trainingPlan.available && <p role="alert" className="mt-3 text-amber-900">{evidence.trainingPlan.message}</p>}
      {reducing && !proposal && <p className="mt-3 text-sm">No submitted proposal in this report evidence. Record the assessor's decision against the standard modules below.</p>}
      {reducing && differs && <p className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">Assessor exclusions differ from the learner's proposal. Delivery preferences have not been accepted as an adjusted plan. Official assignments remain unchanged.</p>}
      <div className="mt-4 space-y-3">{modules.map(module => {
        const row = form.reductions.find(item => item.moduleId === module.moduleId);
        const isPartial = Boolean(row && Number(row.reducedHours) !== Number(module.plannedHours));
        return <article key={module.moduleId} className="rounded-xl bg-purple-50/60 p-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="flex items-center gap-3 font-semibold">{reducing && <input type="checkbox" aria-label={`Reduce ${module.title}`} checked={!!row} disabled={locked || module.plannedHours == null || Number(module.plannedHours) === 0} onChange={e => toggle(module.moduleId, e.target.checked)} />}{module.title}</label>
            <span className="text-sm">{show(module.plannedHours)} hours · {module.durationWeeks ?? 'Unknown'} weeks</span>
          </div>
          <p className="mt-1 text-xs text-foreground-500">{module.start ?? 'Dates not configured'} {module.end && `– ${module.end}`}</p>
          {reducing && row && isPartial && <p className="mt-2 text-sm text-amber-900">Existing partial reduction: {show(row.reducedHours)} hours. Preserved unchanged. Unchecking removes this reduction; selecting again uses full module hours.</p>}
          {row && (row.evidence || row.assessorComments || row.ksbCodes.length > 0) && <p className="mt-2 text-xs text-foreground-500">Saved assessment evidence is retained with this reduction.</p>}
        </article>;
      })}</div>
      {error && <p role="alert" className="mt-3 text-red-700">{error}</p>}
      {pending && <p role="status" className="mt-3 text-sm">Calculating…</p>}
      {calculation && !pending && <><div className="mt-4 grid gap-2 sm:grid-cols-4">{[['Original hours', calculation.originalHours], ['RPL reduction', calculation.reductionHours], ['Remaining hours', calculation.remainingHours], ['RPL percentage', calculation.reductionPercentage]].map(([title, value]) => <div key={title} className="rounded-lg bg-purple-100 p-3"><p className="text-xs">{title}</p><strong>{show(value)}{value != null ? title === 'RPL percentage' ? '%' : ' hours' : ''}</strong></div>)}</div>
        <p className="mt-3 text-sm">Delivery curriculum difference: {show(calculation.deliveryHoursDifference)} hours. Projected delivery-plan hours: {show(calculation.projectedDeliveryHours)}. Delivery differences do not increase the RPL discount.</p></>}
    </section>
    <section className={box} aria-label="Programme cost adjustment">
      <h3 className="font-heading text-lg font-semibold">Programme cost adjustment</h3>
      <p className="mt-1 text-xs text-foreground-500">Internal suggested calculation. No ILR, contract or official Training Plan changes are applied.</p>
      <div className="mt-4 grid gap-3 sm:grid-cols-3">{[['Original programme cost', evidence.trainingPlan.pricing?.originalPrice], ['EPA cost (unchanged)', evidence.trainingPlan.pricing?.epaCost], ['Training cost excluding EPA', calculation?.trainingCost]].map(([title, value]) => <div key={title}><p className="text-xs text-foreground-500">{title}</p><strong>{money(value)}</strong></div>)}</div>
      {!reducing ? <p className="mt-4 text-sm">No financial reduction is applied. The original programme price remains unchanged.</p> : <>
        <p className="mt-3 text-sm">RPL reduction: {show(calculation?.reductionPercentage)}{calculation?.reductionPercentage != null ? '%' : ''}. Suggested reduction: {money(calculation?.suggestedDiscount)}.</p>
        <label className="mt-3 block text-sm font-medium">Confirmed financial reduction (£)
          <input aria-label="Confirmed financial reduction" className={`${input} mt-1 block w-full placeholder:text-gray-400`} type="text" inputMode="decimal" disabled={locked || calculation?.suggestedDiscount == null && !form.financialReduction} placeholder={calculation?.suggestedDiscount != null ? money(calculation.suggestedDiscount) : 'Not available'} value={form.financialReduction ?? ''} onChange={e => onChange({ financialReduction: e.target.value, financialContext: calculation?.contextKey ?? form.financialContext }, false)} />
        </label>
        <button type="button" className={`${button} mt-2`} disabled={locked || pending || calculation?.suggestedDiscount == null} onClick={() => onChange({ financialReduction: calculation!.suggestedDiscount!, financialReason: '', financialContext: calculation!.contextKey }, false)}>Use suggested amount</button>
        {differentAmount && <label className="mt-3 block text-sm">Reason for a different amount<input aria-label="Financial adjustment reason" className={`${input} mt-1 block w-full`} disabled={locked} value={form.financialReason ?? ''} onChange={e => onChange({ financialReason: e.target.value }, false)} /></label>}
        <p className="mt-3 font-semibold">Adjusted programme cost: {money(!pending ? calculation?.adjustedPrice : null)}</p>
        {!form.financialReduction && <p className="mt-1 text-sm text-foreground-500">No financial reduction confirmed. The suggestion has not been accepted.</p>}
        {calculation?.financialReviewedAt && <p className="mt-2 text-xs">Recorded by {calculation.financialReviewedBy} · {calculation.financialReviewedAt}</p>}
      </>}
    </section>
  </>;
}
