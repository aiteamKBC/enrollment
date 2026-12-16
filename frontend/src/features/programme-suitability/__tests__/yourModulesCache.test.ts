import { afterEach, expect, it, vi } from 'vitest';
import { setCachedResourceScope } from '@/api/cachedRequest';
import type { WizardDraft } from '@/pages/users/types';
import { getYourModules, peekYourModules } from '../api';
import { yourModulesCacheContext } from '../your-modules/cacheContext';
import { confirmedMe, meModules } from './meRadarFixtures';

const inputs: Parameters<typeof yourModulesCacheContext>[0] = {
  userId: '41', isCommercial: false,
  board: { programme: { name: 'Marketing Executive Level 4', cohort: 'Home cohort' } } as Parameters<typeof yourModulesCacheContext>[0]['board'],
  draft: { skillsRadar: { standardId: 'standard:st0596-v1-0', assessments: {} } } as WizardDraft,
  suitability: { selectionConfirmed: true, state: confirmedMe } as Parameters<typeof yourModulesCacheContext>[0]['suitability'],
  modules: { data: meModules() } as Parameters<typeof yourModulesCacheContext>[0]['modules'],
};

afterEach(() => {
  setCachedResourceScope('');
  vi.unstubAllGlobals();
});

const payload = { status: 'ready', programmeName: 'Marketing Executive', modules: [] };
const response = () => Response.json(payload);

it('reuses a pending prefetch for fresh verification and keeps a completed snapshot available during revalidation', async () => {
  setCachedResourceScope('synthetic-session');
  let finishPrefetch!: (value: Response) => void;
  let finishRefresh!: (value: Response) => void;
  const fetcher = vi.fn()
    .mockImplementationOnce(() => new Promise<Response>(resolve => { finishPrefetch = resolve; }))
    .mockImplementationOnce(() => new Promise<Response>(resolve => { finishRefresh = resolve; }));
  vi.stubGlobal('fetch', fetcher);
  const prefetch = yourModulesCacheContext(inputs);
  const page = yourModulesCacheContext({ ...inputs, draft: { ...inputs.draft, yourModulesProposal: null } });
  const pending = getYourModules(prefetch.kind, inputs.userId, prefetch.dependency);
  const verified = getYourModules(page.kind, inputs.userId, page.dependency, true);
  expect(fetcher).toHaveBeenCalledOnce();
  finishPrefetch(response());
  expect(await pending).toEqual(await verified);
  expect(peekYourModules(page.kind, inputs.userId, page.dependency)).toEqual(payload);

  const revalidation = getYourModules(page.kind, inputs.userId, page.dependency, true);
  expect(fetcher).toHaveBeenCalledTimes(2);
  expect(peekYourModules(page.kind, inputs.userId, page.dependency)).toEqual(payload);
  finishRefresh(response());
  expect(await revalidation).toEqual(payload);
});

it('does not reuse a timeline across learner, programme, cohort, curriculum, saved rating or session changes', async () => {
  setCachedResourceScope('synthetic-first-session');
  const fetcher = vi.fn(async () => response());
  vi.stubGlobal('fetch', fetcher);
  const base = yourModulesCacheContext(inputs);
  await getYourModules(base.kind, inputs.userId, base.dependency);
  for (const changes of [
    { userId: '42' },
    { suitability: { ...inputs.suitability!, state: { ...confirmedMe, selectedProgramme: 'MM_L6' as const } } },
    { board: { ...inputs.board, programme: { ...inputs.board.programme, cohort: 'Another cohort' } } },
    { modules: { ...inputs.modules!, data: { ...meModules(), configurationVersion: 12 } } },
    { savedRadarAssessments: { K1: { ksbId: 'K1', level: 'expert' as const, evidenceFiles: [], actionPlan: null } } },
  ]) {
    const context = { ...inputs, ...changes };
    const next = yourModulesCacheContext(context);
    expect(peekYourModules(next.kind, context.userId, next.dependency)).toBeUndefined();
  }
  setCachedResourceScope('synthetic-second-session');
  expect(peekYourModules(base.kind, inputs.userId, base.dependency)).toBeUndefined();
});
