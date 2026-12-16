import { readFileSync } from 'node:fs';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { ModuleTimeline } from '../your-modules/ModuleTimeline';
import { PROPOSAL_POLICY, nextDeliveryOptions, proposalEligibility, reconcileProposal,
  type Offering, type ProposalContext, type YourModulesData } from '../your-modules/model';

interface Case { name: string; fixed: string[][]; domains: Record<string, string[][]>;
  choose: [string, number][]; expected: boolean; days?: number }
const cases: Case[] = JSON.parse(readFileSync('../backend/programme_suitability/fixtures/your_modules_schedule.json', 'utf8'));
function fixture(item: Case) {
  const offerings: Offering[] = [
    ...item.fixed.map(([start, end], i) => ({ id: `fixed-${i}`, moduleId: `fixed-${i}`, start, end, home: true,
      programmeId: 'programme', cohortId: 'home', cohortName: 'Home', extendsWindow: false })),
    ...Object.entries(item.domains).flatMap(([mid, dates]) => dates.map(([start, end], i) => ({
      id: `${mid}-${i}`, moduleId: `catalogue-${mid}-${i}`, requiredModuleId: mid, start, end,
      home: false, programmeId: 'programme', cohortId: `${mid}-cohort`, cohortName: `${mid} cohort`, extendsWindow: false }))),
  ];
  const context: ProposalContext = { proposalPolicy: PROPOSAL_POLICY, contextKey: 'synthetic',
    screening: {}, excludedModuleIds: ['omitted'], fixedModuleIds: offerings.filter(o => o.home).map(o => o.id),
    selectableModuleIds: Object.keys(item.domains), selectionKnown: true, scheduleReady: true };
  const data: YourModulesData = { status: 'ready', programmeId: 'programme', evaluatedOn: '2026-12-01',
    homeCohort: { id: 'home', name: 'Home', start: '2027-01-01', end: '2028-12-31' },
    modules: [...context.fixedModuleIds, ...context.selectableModuleIds].map(id => ({ id, name: id, weeks: 4 })),
    alternativeModules: offerings.filter(o => !o.home).map(o => ({ id: o.moduleId, name: o.requiredModuleId!, weeks: 4 })),
    offerings, proposalContext: context };
  const choices = item.choose.map(([moduleId, index]) => ({ moduleId, deliveryId: `${moduleId}-${index}` }));
  return { data, context, choices };
}

describe('shared Python/TypeScript proposal schedule cases', () => {
  for (const item of cases) it(item.name, () => {
    const { data, context, choices } = fixture(item);
    const [candidate, ...others] = choices;
    const options = nextDeliveryOptions(data, context, others);
    expect(candidate ? options.some(o => o.id === candidate.deliveryId) : options.length > 0).toBe(item.expected);
    if (item.days && candidate) {
      const result = proposalEligibility(data, context, others).get(candidate.deliveryId)!;
      expect(result).toMatchObject({ available: false, reason: 'gap', days: item.days });
    }
  });
});

it('restores reverse clicks chronologically, preserves later selections after deselection and resets changed contexts', () => {
  const { data, context, choices } = fixture(cases.find(c => c.name === 'eight_day_overlap_reverse_clicks')!);
  const restored = reconcileProposal(data, context, { contextKey: context.contextKey, selections: choices, complete: true });
  expect(restored.complete).toBe(true);
  expect(restored.selections.map(c => c.moduleId)).toEqual(['B', 'C']);
  const partial = reconcileProposal(data, context, { ...restored, selections: [choices[0]] });
  expect(partial.selections).toEqual([choices[0]]);
  expect(partial.complete).toBe(false);
  expect(reconcileProposal(data, { ...context, contextKey: 'changed' }, restored).selections).toEqual([]);
});

it('hides flexible home, omitted and out-of-window blocks and selects only through the rectangle radio', async () => {
  const { data, context } = fixture(cases[0]);
  data.offerings!.push({ ...data.offerings![1], id: 'flexible-home', home: true, moduleId: 'B', cohortId: 'home' },
    { ...data.offerings![1], id: 'omitted', moduleId: 'omitted', requiredModuleId: 'omitted' },
    { ...data.offerings![1], id: 'outside', end: '2029-01-01' });
  const select = vi.fn();
  render(<ModuleTimeline data={data} modules={data.modules} results={new Map()} proposalMode
    fixedModuleIds={new Set(context.fixedModuleIds)} selectedDeliveryIds={new Set()}
    selectableDeliveryIds={new Set(['B-0'])} eligibility={proposalEligibility(data, context, [])} onSelectOffering={select} />);
  for (const id of ['flexible-home', 'omitted', 'outside']) expect(screen.queryByTestId(`offering-${id}`)).not.toBeInTheDocument();
  await userEvent.click(screen.getByTestId('offering-B-0'));
  expect(select).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole('radio'));
  expect(select).toHaveBeenCalledOnce();
});

it('keeps an unacceptable 132-day gap visible with a disabled radio and an explicit reason', () => {
  const { data, context } = fixture(cases.find(c => c.name === 'gap_above_month')!);
  render(<ModuleTimeline data={data} modules={data.modules} results={new Map()} proposalMode
    fixedModuleIds={new Set(context.fixedModuleIds)} selectedDeliveryIds={new Set()}
    selectableDeliveryIds={new Set()} eligibility={proposalEligibility(data, context, [])} onSelectOffering={vi.fn()} />);
  expect(screen.getByText('Not accepted · 132-day gap')).toBeVisible();
  expect(screen.getByRole('radio')).toBeDisabled();
});

it('renders the eight-day orange overlap on both affected selected rectangles', () => {
  const { data, context, choices } = fixture(cases.find(c => c.name === 'eight_day_overlap_reverse_clicks')!);
  render(<ModuleTimeline data={data} modules={data.modules} results={new Map()} proposalMode
    fixedModuleIds={new Set(context.fixedModuleIds)} selectedDeliveryIds={new Set(choices.map(c => c.deliveryId))}
    selectableDeliveryIds={new Set(choices.map(c => c.deliveryId))} eligibility={proposalEligibility(data, context, choices)} onSelectOffering={vi.fn()} />);
  expect(screen.getAllByText('8-day overlap')).toHaveLength(2);
});
