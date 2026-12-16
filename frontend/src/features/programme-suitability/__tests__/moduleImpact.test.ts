import { describe, expect, it } from 'vitest';
import { assessmentQuestionIds, bindImpactModules, impactResolutionKey, matchesQuestionStandard, readinessBand, retainProfileQuestions, screenedModules, weightedReadiness, type ImpactModule } from '../skills-radar/moduleImpact';
import type { KsbAssessment } from '@/pages/users/types';
import type { Ksb } from '@/pages/users/types';

const module = (weights: (string | undefined)[]): ImpactModule => ({
  id: 'social-media', name: 'Social Media', status: 'ready', revisionId: 'verified-revision', ksbs: weights.map((weight, index) => ({
    id: `local-${index}`, code: `K${index + 1}`, description: `Knowledge ${index + 1}`,
    kind: 'Knowledge', standard: 'ST0596', standardVersion: '1.0',
    ...(weight === undefined ? {} : { weight: { total_weight: weight, hard_weight: weight,
      hard_count: 1, mapping_count: 1 } }),
  })),
});
const answers = (levels: (KsbAssessment['level'] | null)[]) => Object.fromEntries(levels.map((level, index) =>
  [`profile-${index}`, { ksbId: `profile-${index}`, level, evidenceFiles: [], actionPlan: null }]));
const ids = new Map([['K1', 'profile-0'], ['K2', 'profile-1']]);
it('keeps the full legacy question profile independently of reference module names, while preserving PCP gating', () => {
  const profile = ['K1', 'B2', 'S15'].map(code => ({ id: `st0596-v1-0-${code}`, codes: [code],
    title: code, kind: 'Knowledge', theme: '' } as Ksb));
  const reference = { status: 'error' as const, message: 'Legacy module title/key differs', modules: [], questions: [] };
  const impact = { status: 'ready' as const, coverageScope: 'cohort' as const, programmeId: 'MM_L6', modules: [module(['40'])] };
  const resolved = retainProfileQuestions(reference, profile, impact, 'MM_L6')!;
  expect(resolved.status).toBe('ready');
  expect(resolved.questions).toEqual(profile);
  expect(retainProfileQuestions(reference, null, impact, 'MM_L6')).toBe(reference);
  expect(retainProfileQuestions(reference, profile, impact, 'APM_L4')).toBe(reference);
  const waiting = { ...reference, status: 'waiting' as const };
  expect(retainProfileQuestions(waiting, profile, impact, 'MM_L6')).toBe(waiting);
});

it('refreshes on programme, cohort, pinned revision and saved pathway changes without depending on display names', () => {
  const state: any = { selectedProgramme: 'MM_L6', configurationVersion: 29, selectionRevision: 1,
    configuration: { programmes: [] }, curriculumContext: { programmeId: 'p', cohortId: 'c',
      modules: [{ moduleId: 'module-a', revisionId: 'pin-a' }] } };
  const key = impactResolutionKey('MM_L6', state);
  expect(impactResolutionKey('MM_L6', { ...state, assignedCohortName: 'Renamed cohort' })).toBe(key);
  expect(impactResolutionKey('APM_L4', state)).not.toBe(key);
  expect(impactResolutionKey('MM_L6', { ...state, curriculumContext: { ...state.curriculumContext, cohortId: 'other-c' } })).not.toBe(key);
  expect(impactResolutionKey('MM_L6', { ...state, curriculumContext: { ...state.curriculumContext,
    modules: [{ moduleId: 'module-a', revisionId: 'new-pin' }] } })).not.toBe(key);
  expect(impactResolutionKey('MM_L6', { ...state, selectionRevision: 2 })).not.toBe(key);
  expect(impactResolutionKey('PCP_L6', { ...state, savedSelection: { programme: 'PCP_L6', pathway: 'strategic',
    modulesByPathway: { strategic: ['m1'] } } })).not.toBe(impactResolutionKey('PCP_L6', state));
});

it('binds published catalogue KSB UUIDs directly and rejects an unrelated UUID with the same code', () => {
  const record = module(['40']);
  const question: Ksb = { id: 'published-question', codes: ['K1'], title: 'Approved question', kind: 'Knowledge', theme: '',
    catalogueKsbId: record.ksbs[0].id, standard: 'ST0596', standardVersion: '1.0' };
  const impact = { status: 'ready' as const, coverageScope: 'cohort' as const, programmeId: 'ME_L4', modules: [record] };
  const bound = bindImpactModules([], [question], impact, 'ME_L4', 'legacy-profile-header');
  expect(bound[0].impact?.status).toBe('ready');
  expect(bound[0].questions[0]).toBe(question);
  const wrong = bindImpactModules([], [{ ...question, catalogueKsbId: 'unrelated-uuid' }], impact, 'ME_L4', 'standard:st0596-v1-0');
  expect(wrong[0].impact?.reason).toBe('question_identity_mismatch');
});

describe('weighted module readiness', () => {
  it('shows verified server results and excludes unavailable modules from the staff summary', () => {
    const first = module(['40', '20']);
    const second = { ...module(['20', '40']), id: 'second', name: 'Second module' };
    const screening = { status: 'potential' as const, qualifyingCodes: ['K1', 'K2'] };
    const results = screenedModules({ status: 'ready', modules: [{ ...first, screening }, { ...second, screening },
      { ...first, id: 'unmapped', status: 'unavailable', screening }] });
    expect(results.map(item => [item.name, item.qualifyingCodes])).toEqual([
      ['Social Media', ['K1', 'K2']], ['Second module', ['K1', 'K2']]]);
  });
  it('uses module weights and the full 1–9 scale for a shared answer', () => {
    const ratings = answers(['champion', 'never']);
    expect(weightedReadiness(module(['40', '20']), ratings, ids).score).toBe(67);
    expect(weightedReadiness(module(['20', '40']), ratings, ids).score).toBe(33);
  });
  it('uses Hard weights only while retaining Soft/Possible-only KSBs for completion', () => {
    const mixed = module(['100', '40']);
    mixed.ksbs[0].weight = { total_weight: '100', hard_weight: '60', hard_count: 1, mapping_count: 3 };
    mixed.ksbs[1].weight = { total_weight: '40', hard_weight: '0', hard_count: 0, mapping_count: 2 };
    expect(weightedReadiness(mixed, answers(['champion', 'never']), ids)).toMatchObject({
      count: 2, answered: 2, hardKsbCount: 1, coveredOnlyCount: 1,
      availableWeight: 60, score: 100,
    });
    expect(weightedReadiness(mixed, answers(['never', 'champion']), ids).score).toBe(0);
  });
  it('keeps incomplete assessments separate from the answered-only score', () => {
    const result = weightedReadiness(module(['40', '20']), answers(['mastery', null]), ids);
    expect(result).toMatchObject({ answered: 1, count: 2, reason: 'incomplete', score: 88 });
  });
  it('distinguishes missing weights, zero weights and no answers', () => {
    expect(weightedReadiness(module(['40', undefined]), answers(['champion', 'never']), ids).reason).toBe('hard_weight_missing');
    expect(weightedReadiness(module(['0', '0']), answers(['champion', 'never']), ids).reason).toBe('hard_weight_unavailable');
    const historical = module(['40']);
    historical.ksbs[0].weight = { total_weight: '40', mapping_count: 1 };
    expect(weightedReadiness(historical, answers(['champion']), ids).reason).toBe('hard_weight_missing');
    const softOnly = module(['40']);
    softOnly.ksbs[0].weight = { total_weight: '40', hard_weight: '0', hard_count: 0, mapping_count: 1 };
    expect(weightedReadiness(softOnly, answers(['champion']), ids).reason).toBe('hard_weight_unavailable');
    softOnly.ksbs[0].weight!.hard_weight = '20';
    expect(weightedReadiness(softOnly, answers(['champion']), ids).reason).toBe('hard_weight_invalid');
    expect(weightedReadiness(module(['40', '20']), answers([null, null]), ids).reason).toBe('not_answered');
  });
  it('uses presentation bands without making RPL decisions', () => {
    expect([readinessBand(80), readinessBand(50), readinessBand(10)]).toEqual(['strong', 'mixed', 'learning']);
  });
  it('requires the question standard and version to match the local revision', () => {
    expect(matchesQuestionStandard([{ id: 'st0596-v1-0-K1' }], '', module(['40']).ksbs.map((item) => ({ ...item, standard: 'ST0596' })))).toBe(true);
    expect(matchesQuestionStandard([{ id: 'st0596-v0-9-K1' }], '', module(['40']).ksbs.map((item) => ({ ...item, standard: 'ST0596' })))).toBe(false);
  });
  it('binds only selected module identities from the matching programme', () => {
    const question: Ksb = { id: 'st0596-v1-0-K1', codes: ['K1'], title: 'Knowledge one',
      kind: 'Knowledge', theme: 'Knowledge' };
    const selected = [{ id: 'selected', title: 'Selected module', questions: [question] }];
    const record = { ...module(['40']), id: 'selected', name: 'Selected module' };
    const impact = { status: 'ready' as const, programmeId: 'ME_L4', modules: [record,
      { ...record, id: 'unrelated', name: 'Unrelated module' }] };
    const bound = bindImpactModules(selected, [question], impact, 'ME_L4', 'standard:st0596-v1-0');
    expect(bound).toHaveLength(1);
    expect(bound[0].impact?.id).toBe('selected');
    const wrongProgramme = bindImpactModules(selected, [question], impact, 'MM_L6', 'standard:st0596-v1-0');
    expect(wrongProgramme).toHaveLength(1);
    expect(wrongProgramme[0].impact).toBeUndefined();
  });
  it('uses the verified delivery KSBs while retaining an unmapped selected module', () => {
    const questions: Ksb[] = ['K1', 'K2', 'K3'].map((code) => ({
      id: `st0596-v1-0-${code}`, codes: [code], title: code, kind: 'Knowledge', theme: 'Marketing',
    }));
    const social = module(['40', '20']);
    const technology: ImpactModule = { ...module(['60']), id: 'martech', name: 'Marketing Technology (MarTech)',
      ksbs: [{ ...module(['60']).ksbs[0], code: 'K3' }] };
    const selected = [
      { id: 'marketing-impact', title: 'Marketing Impact and Planning', questions: [questions[0]] },
      { id: 'social-media', title: 'Social Media', questions: [questions[1]] },
      { id: 'martech', title: 'Marketing Technology (MarTech)', questions: [questions[2]] },
    ];
    const bound = bindImpactModules(selected, questions, { status: 'ready', programmeId: 'ME_L4', modules: [
      { id: 'marketing-impact', name: selected[0].title, status: 'unavailable', reason: 'module_mapping_unavailable', ksbs: [] },
      social, technology,
    ] }, 'ME_L4', '');
    expect(bound.map((item) => [item.id, item.impact?.status, item.questions.map((q) => q.codes[0])])).toEqual([
      ['marketing-impact', 'unavailable', ['K1']],
      ['social-media', 'ready', ['K1', 'K2']],
      ['martech', 'ready', ['K3']],
    ]);
    expect(weightedReadiness(bound[1].impact!, answers(['champion', 'never']), ids).score).toBe(67);
    expect(assessmentQuestionIds(questions, bound)).toEqual(questions.map((question) => question.id));
  });
  it('does not shrink the 33 published answers to 27 locally covered KSBs', () => {
    const questions: Ksb[] = Array.from({ length: 33 }, (_, index) => ({
      id: `st0596-v1-0-K${index + 1}`, codes: [`K${index + 1}`],
      title: `Knowledge ${index + 1}`, kind: 'Knowledge', theme: 'Marketing',
    }));
    const local = [{ id: 'social-media', title: 'Social Media', questions: questions.slice(0, 22) },
      { id: 'martech', title: 'Marketing Technology (MarTech)', questions: questions.slice(16, 27) }];
    expect(new Set(local.flatMap((item) => item.questions.map((question) => question.id))).size).toBe(27);
    expect(assessmentQuestionIds(questions, local)).toHaveLength(33);
  });
});
