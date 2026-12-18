import { useState } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { RplPlanReview, RplProposalSummary } from './RplPlanReview';
import type { RplCalculation, SuitabilityRplEvidence, SuitabilityRplReport, SuitabilityRplSavePayload } from '@/api/suitabilityRplReport';

const api = vi.hoisted(() => ({ calculate: vi.fn() }));
vi.mock('@/api/suitabilityRplReport', () => ({ calculateRplReview: api.calculate }));
const evidence = {
  trainingPlan: { source: 'programme_structure', available: true, plannedHours: '358.00',
    pricing: { originalPrice: '6000.00', epaCost: '900.00', currency: 'GBP' },
    modules: [{ moduleId: 'a', title: 'Planning', plannedHours: '138.00', ksbCodes: [], durationWeeks: 20 },
      { moduleId: 'b', title: 'Social', plannedHours: '109.99', ksbCodes: [], durationWeeks: 14 },
      { moduleId: 'c', title: 'Technology', plannedHours: '110.01', ksbCodes: [], durationWeeks: 15 }], deliveries: [] },
} as unknown as SuitabilityRplEvidence;
const calculation = { contextKey: 'server-fingerprint', originalHours: '358.00', reductionHours: '109.99', remainingHours: '248.01',
  reductionPercentage: '30.723463687', originalPrice: '6000.00', epaCost: '900.00', trainingCost: '5100.00',
  suggestedDiscount: '1566.90', confirmedDiscount: null, adjustedPrice: null, deliveryHoursDifference: '0',
  projectedDeliveryHours: '248.01', financialReason: '', deliverySelections: [],
} as RplCalculation;
type Form = Omit<SuitabilityRplSavePayload, 'revision' | 'finalise'>;
function Harness({ source = evidence, rpl = true, initial = {} }: { source?: SuitabilityRplEvidence; rpl?: boolean; initial?: Partial<Form> }) {
  const [form, setForm] = useState<Form>({ relevantPriorLearning: rpl, reductionJustified: rpl, reductions: [],
    suitabilityReviewed: true, rplReviewed: true, financialReduction: '', financialReason: '', ...initial,
  } as Form);
  return <><RplProposalSummary proposal={source.proposedPlan} form={form} /><RplPlanReview kind="apprenticeship" learnerId="synthetic" evidence={source} report={null} form={form}
    onChange={(changes, invalidate = true) => setForm(current => ({ ...current, ...changes, rplReviewed: false,
      ...(invalidate ? { financialReduction: '', financialReason: '', financialContext: undefined } : {}) }))} />
    <output data-testid="form">{JSON.stringify(form)}</output></>;
}
const state = () => JSON.parse(screen.getByTestId('form').textContent!);
beforeEach(() => {
  api.calculate.mockReset();
  api.calculate.mockImplementation(async (_kind, _id, form) => ({ calculation: { ...calculation,
    confirmedDiscount: form.financialReduction || null, adjustedPrice: form.financialReduction ? '4433.10' : null } }));
});
afterEach(cleanup);

it.each([
  ['apprenticeship', 'not_applied', true],
  ['apprenticeship', 'applied', false],
  ['commercial', 'not_applied', false],
] as const)('shows reconciliation guidance only for an unapplied apprenticeship plan (%s/%s)', (kind, application, visible) => {
  const report = { status: 'finalised', planApplicationStatus: application, assessmentReview: calculation } as SuitabilityRplReport;
  const form = { relevantPriorLearning: true, reductionJustified: true, reductions: [] } as unknown as Form;
  render(<RplPlanReview kind={kind} learnerId="synthetic" evidence={evidence} report={report} form={form} onChange={vi.fn()} />);
  const guidance = screen.queryByText(/do not finalise this report again/i);
  if (visible) expect(guidance).toBeVisible();
  else expect(guidance).not.toBeInTheDocument();
  expect(api.calculate).not.toHaveBeenCalled();
});

it('shows an empty manual input with a server-calculated suggestion until explicitly accepted', async () => {
  render(<Harness />);
  const input = await screen.findByPlaceholderText('£1,566.90');
  expect(input).toHaveValue('');
  expect(screen.getByText('358 hours')).toBeInTheDocument();
  expect(screen.getByText('109.99 hours')).toBeInTheDocument();
  expect(screen.getByText('248.01 hours')).toBeInTheDocument();
  expect(screen.getByText('30.72%')).toBeInTheDocument();
  expect(state().financialReduction).toBe('');
  fireEvent.click(screen.getByRole('button', { name: 'Use suggested amount' }));
  expect(input).toHaveValue('1566.90');
  expect(state().financialContext).toBe('server-fingerprint');
  await screen.findByText('Adjusted programme cost: £4,433.10');
  expect(screen.getByText('£900.00')).toBeInTheDocument();
});

it('selects full modules, deselects them and invalidates financial and narrative approval', async () => {
  render(<Harness />);
  await screen.findByPlaceholderText('£1,566.90');
  fireEvent.click(screen.getByLabelText('Reduce Social'));
  expect(state().reductions[0].reducedHours).toBe(109.99);
  expect(state().rplReviewed).toBe(false);
  await waitFor(() => expect(screen.getByRole('button', { name: 'Use suggested amount' })).toBeEnabled());
  fireEvent.click(screen.getByRole('button', { name: 'Use suggested amount' }));
  fireEvent.click(screen.getByLabelText('Reduce Planning'));
  expect(state().reductions.map((r: { reducedHours: number }) => r.reducedHours)).toEqual([109.99, 138]);
  fireEvent.click(screen.getByLabelText('Reduce Social'));
  expect(state().reductions.map((r: { reducedHours: number }) => r.reducedHours)).toEqual([138]);
  expect(screen.queryByLabelText('Hours to reduce for Social')).not.toBeInTheDocument();
  expect(screen.queryByLabelText('Reduction type for Social')).not.toBeInTheDocument();
  expect(state().financialReduction).toBe('');
  expect(state().financialContext).toBeUndefined();
});

it('keeps assessor RPL available without a learner proposal, and preserves blank versus zero input', async () => {
  render(<Harness />);
  expect(screen.getByText(/No submitted proposal/)).toBeInTheDocument();
  const input = await screen.findByPlaceholderText('£1,566.90');
  fireEvent.change(input, { target: { value: '0' } });
  expect(state().financialReduction).toBe('0');
  fireEvent.change(screen.getByLabelText('Financial adjustment reason'), { target: { value: 'No monetary reduction agreed' } });
  expect(state().financialReason).toBe('No monetary reduction agreed');
  fireEvent.change(input, { target: { value: '' } });
  expect(state().financialReduction).toBe('');
});

it('shows backend validation and never substitutes a suggestion for invalid manual data', async () => {
  render(<Harness />);
  const input = await screen.findByPlaceholderText('£1,566.90');
  api.calculate.mockRejectedValue(new Error('Enter a valid non-negative financial reduction'));
  fireEvent.change(input, { target: { value: '-1' } });
  await screen.findByRole('alert');
  expect(state().financialReduction).toBe('-1');
  expect(screen.getByRole('button', { name: 'Use suggested amount' })).toBeEnabled();
  expect(screen.getByText('Adjusted programme cost: Not available')).toBeInTheDocument();
});

it('asks the parent to reconcile a stale calculation revision', async () => {
  const onStaleRevision = vi.fn();
  api.calculate.mockRejectedValue(new Error('This report changed in another session. Reload before calculating.'));
  render(<RplPlanReview kind="apprenticeship" learnerId="synthetic" evidence={evidence}
    report={{ revision: 2, status: 'draft' } as SuitabilityRplReport}
    form={{ relevantPriorLearning: true, reductionJustified: true, reductions: [] } as Form}
    onChange={vi.fn()} onStaleRevision={onStaleRevision} />);
  await waitFor(() => expect(onStaleRevision).toHaveBeenCalledOnce());
});

it('shows full standard modules and unchanged price for the no-RPL outcome', async () => {
  render(<Harness rpl={false} />);
  expect(screen.getByRole('heading', { name: 'Standard Training Plan' })).toBeInTheDocument();
  expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
  expect(screen.queryByLabelText('Confirmed financial reduction')).not.toBeInTheDocument();
  expect(screen.getByText(/Finalising retains the original Programme Structure price/)).toBeInTheDocument();
});

it('shows proposal preferences without applying deliveries, and identifies differing exclusions', async () => {
  const source = structuredClone(evidence);
  source.trainingPlan.deliveries = [{ id: 'alternative', moduleId: 'other-c', requiredModuleId: 'c', cohortName: 'Other intake', equivalence: 'unverified' } as any];
  source.proposedPlan = { status: 'provisional', submittedAt: '2026-12-03',
    data: { modules: [{ id: 'a', name: 'Planning', weeks: 20 }, { id: 'b', name: 'Social', weeks: 14 }, { id: 'c', name: 'Technology', weeks: 15 }],
      offerings: source.trainingPlan.deliveries } as any,
    state: { fixedModuleIds: ['a'], excludedModuleIds: ['b'] } as any,
    saved: { selections: [{ moduleId: 'c', deliveryId: 'alternative' }], complete: true, contextKey: 'frozen' },
  };
  render(<Harness source={source} />);
  expect(screen.getByText(/Fixed home module/)).toBeInTheDocument();
  expect(screen.getByText(/Proposed exclusion/)).toBeInTheDocument();
  expect(screen.getByText(/Other intake/)).toBeInTheDocument();
  expect(screen.getByText(/Alternative cohort curriculum/)).toBeInTheDocument();
  expect(screen.queryByText(/Academic equivalence requires review/)).not.toBeInTheDocument();
  expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
  fireEvent.click(screen.getByLabelText('Reduce Planning'));
  expect(state().deliverySelections).toEqual([]);
  expect(screen.getByText(/The assessment exclusions differ/)).toBeInTheDocument();

});

it('keeps the proposed Commercial Intelligence ID distinct from a Customer Journey assessor selection', async () => {
  const source = structuredClone(evidence);
  source.trainingPlan.modules[0] = { ...source.trainingPlan.modules[0], moduleId: 'customer-id', title: 'Customer Journey Optimisation' };
  source.trainingPlan.modules[1] = { ...source.trainingPlan.modules[1], moduleId: 'commercial-id', title: 'Commercial Intelligence' };
  source.proposedPlan = { status: 'provisional', submittedAt: '2026-12-03',
    data: { modules: [
      { id: 'customer-id', name: 'Customer Journey Optimisation' },
      { id: 'commercial-id', name: 'Commercial Intelligence' },
    ] }, state: { fixedModuleIds: [], excludedModuleIds: ['commercial-id'] },
    saved: { selections: [], complete: true, contextKey: 'frozen' },
  } as any;
  render(<Harness source={source} />);
  fireEvent.click(screen.getByLabelText('Reduce Customer Journey Optimisation'));
  expect(state().reductions.map((row: { moduleId: string }) => row.moduleId)).toEqual(['customer-id']);
  expect(screen.getByText(/Proposed: Commercial Intelligence\. Assessor: Customer Journey Optimisation/)).toBeInTheDocument();
  expect(screen.getByLabelText('Reduce Commercial Intelligence')).not.toBeChecked();
  await waitFor(() => expect(api.calculate).toHaveBeenCalledWith('apprenticeship', 'synthetic',
    expect.objectContaining({ reductions: [expect.objectContaining({ moduleId: 'customer-id' })] })));
});

it('keeps missing hours unselectable rather than reducing them as zero', async () => {
  const source = structuredClone(evidence);
  source.trainingPlan.modules[1].plannedHours = null;
  source.trainingPlan.available = false;
  source.trainingPlan.programmeId = 'programme-feb-2027';
  render(<MemoryRouter><Harness source={source} /></MemoryRouter>);
  expect(screen.getByLabelText('Reduce Social')).toBeDisabled();
  expect(screen.getByRole('alert')).toHaveTextContent('Authoritative hours are missing for Social.');
  expect(screen.getByRole('link', { name: 'Open Programme Structure in a new tab' }))
    .toHaveAttribute('href', '/users/programme-structure?programme=programme-feb-2027');
});

it('edits existing and missing hours inline for a draft-only calculation', async () => {
  const source = structuredClone(evidence);
  source.trainingPlan.modules[1].plannedHours = null;
  render(<Harness source={source} />);
  expect(screen.getAllByRole('button', { name: /^Edit hours for/ })).toHaveLength(3);
  expect(screen.getByLabelText('Reduce Social')).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Edit hours for Social' }));
  expect(screen.getByLabelText('Temporary module hours')).toHaveValue(null);
  fireEvent.change(screen.getByLabelText('Temporary module hours'), { target: { value: '120.50' } });
  fireEvent.click(screen.getByRole('button', { name: 'Apply' }));
  expect(screen.getByLabelText('Reduce Social')).toBeEnabled();
  fireEvent.click(screen.getByLabelText('Reduce Social'));
  expect(state().reductions[0].reducedHours).toBe(120.5);
  fireEvent.click(screen.getByRole('button', { name: 'Edit hours for Planning' }));
  expect(screen.getByLabelText('Temporary module hours')).toHaveValue(138);
  fireEvent.change(screen.getByLabelText('Temporary module hours'), { target: { value: '150.25' } });
  fireEvent.click(screen.getByRole('button', { name: 'Apply' }));
  await waitFor(() => expect(api.calculate).toHaveBeenCalledWith('apprenticeship', 'synthetic',
    expect.objectContaining({ draftHoursOverrides: { a: '150.25', b: '120.50' } })));
  expect(screen.getByLabelText('Confirmed financial reduction')).toBeDisabled();
  expect(screen.getByText(/draft preview only/)).toBeInTheDocument();
});

it('rejects invalid hours and cancels without changing the calculation basis', async () => {
  render(<Harness />);
  fireEvent.click(screen.getByRole('button', { name: 'Edit hours for Planning' }));
  fireEvent.change(screen.getByLabelText('Temporary module hours'), { target: { value: '1.001' } });
  fireEvent.click(screen.getByRole('button', { name: 'Apply' }));
  expect(screen.getByRole('alert')).toHaveTextContent('at most two decimal places');
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
  expect(screen.queryByText('Draft override')).not.toBeInTheDocument();
  expect(screen.getByText(/138 hours · 20 weeks/)).toBeInTheDocument();
});


it('preserves existing partial hours and evidence without silently promoting to a full module', async () => {
  const row = { moduleId: 'b', reducedHours: 50.25, ksbCodes: ['K1'], evidence: 'Reviewed evidence', assessorComments: 'Retain' };
  render(<Harness initial={{ reductions: [row], deliverySelections: [{ moduleId: 'c', deliveryId: 'old-choice' }] }} />);
  expect(screen.getByText(/Existing partial reduction: 50.25 hours/)).toBeInTheDocument();
  await waitFor(() => expect(api.calculate).toHaveBeenCalled());
  expect(state().reductions).toEqual([row]);
  expect(state().deliverySelections).toHaveLength(1);
  fireEvent.click(screen.getByLabelText('Reduce Planning'));
  expect(state().reductions[0]).toEqual(row);
  expect(state().deliverySelections).toEqual([]);
});

it('only asks for a reason when the entered amount differs from the suggestion', async () => {
  render(<Harness />);
  const input = await screen.findByLabelText('Confirmed financial reduction');
  await screen.findByPlaceholderText('\u00a31,566.90');
  expect(screen.queryByLabelText('Financial adjustment reason')).not.toBeInTheDocument();
  fireEvent.change(input, { target: { value: '1566.90' } });
  expect(screen.queryByLabelText('Financial adjustment reason')).not.toBeInTheDocument();
  fireEvent.change(input, { target: { value: '1500' } });
  expect(screen.getByLabelText('Financial adjustment reason')).toBeInTheDocument();
  fireEvent.change(input, { target: { value: '' } });
  expect(screen.queryByLabelText('Financial adjustment reason')).not.toBeInTheDocument();
});

it('renders only persisted submitted proposals and no development fallback', () => {
  const plan = { data: { modules: [], offerings: [] }, state: { excludedModuleIds: [] }, saved: { selections: [] } } as any;
  const form = { reductions: [], relevantPriorLearning: null } as unknown as Form;
  const { rerender } = render(<RplProposalSummary form={form} />);
  expect(screen.queryByRole('region')).not.toBeInTheDocument();
  rerender(<RplProposalSummary proposal={plan} form={form} />);
  expect(screen.getByText('Submitted proposal \u2014 advisory')).toBeInTheDocument();
});
