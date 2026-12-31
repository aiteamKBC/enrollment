import { describe, expect, it } from 'vitest';
import { conditionMatches, conditionRules } from './conditions';
import { defaultLayout } from './resolve';
import { formSections, isQuestion, isShown, toPayload } from '../form';

describe('eligibility display conditions', () => {
  it('keeps a published one-question condition readable', () => {
    const legacy = { field: 'status', values: ['Yes', 'Maybe'] };
    expect(conditionRules(legacy).rules).toHaveLength(2);
    expect(conditionMatches(legacy, field => field === 'status' ? true : null)).toBe(true);
  });

  it('combines choice and date comparisons without treating empty answers as matches', () => {
    const condition = { mode: 'all' as const, rules: [
      { field: 'employed', operator: 'is' as const, value: 'Yes' },
      { field: 'start', operator: 'greater_than' as const, value: '2026-01-01' },
    ] };
    expect(conditionMatches(condition, field => ({ employed: true, start: '2026-02-01' })[field as 'employed' | 'start'])).toBe(true);
    expect(conditionMatches(condition, field => ({ employed: true, start: '' })[field as 'employed' | 'start'])).toBe(false);
    expect(conditionMatches({ ...condition, mode: 'any' }, field => ({ employed: false, start: '2026-02-01' })[field as 'employed' | 'start'])).toBe(true);
    expect(conditionMatches({ mode: 'all', rules: [{ field: 'start', operator: 'greater_than', value: '2026-02-01' }] },
      () => '2026-02-30')).toBe(false);
  });

  it('matches any selected answer within an all-rules condition', () => {
    const condition = { mode: 'all' as const, rules: [
      { field: 'status', operator: 'is_one_of' as const, values: ['UK Citizen', 'Settled Status'] },
      { field: 'livesInUk', operator: 'is' as const, value: 'Yes' },
    ] };
    const shows = (status: string, livesInUk = true) => conditionMatches(condition, field => field === 'status' ? status : livesInUk);
    expect(shows('UK Citizen')).toBe(true);
    expect(shows('Settled Status')).toBe(true);
    expect(shows('Other')).toBe(false);
    expect(shows('')).toBe(false);
    expect(shows('Settled Status', false)).toBe(false);
  });

  it('hides a required custom question and omits its stale answer from submission', () => {
    const layout = defaultLayout();
    layout.sections.at(-1)!.items.push({ key: 'cf_followup', builtin: false, hidden: false, label: 'Follow up', type: 'text', required: true,
      condition: { mode: 'all', rules: [{ field: 'attendedFundedTraining', operator: 'is', value: 'Yes' }] } });
    const sections = formSections(layout);
    const followup = sections.flatMap(section => section.items).find(item => item.key === 'cf_followup');
    expect(followup && isQuestion(followup)).toBe(true);
    if (!followup || !isQuestion(followup)) return;
    expect(isShown(followup, { attendedFundedTraining: true })).toBe(true);
    const answers = { attendedFundedTraining: false, cf_followup: 'Stale answer' };
    expect(isShown(followup, answers)).toBe(false);
    expect(toPayload(answers, sections, 3).custom).not.toHaveProperty('cf_followup');
  });
});
