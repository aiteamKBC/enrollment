import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { fetchEnrolmentBoard } from '../enrolmentUsers';
import { fetchExtendedIlr, fetchWizardBootstrap, invalidateWizardCache } from '../extendedIlr';
import { clearAllCachedResources } from '../cachedRequest';

const board = { user: { id: '41', name: 'Synthetic' }, programme: { name: '' } };
const response = (data: unknown) => new Response(JSON.stringify(data), { headers: { 'Content-Type': 'application/json' } });
beforeEach(() => clearAllCachedResources());
afterEach(() => { clearAllCachedResources(); vi.unstubAllGlobals(); });

it('shares simultaneous gate and page reads and reuses their result', async () => {
  const fetch = vi.fn().mockResolvedValue(response(board)); vi.stubGlobal('fetch', fetch);
  await Promise.all([fetchEnrolmentBoard('41'), fetchEnrolmentBoard('41')]);
  expect(await fetchEnrolmentBoard('41')).toEqual(board);
  expect(fetch).toHaveBeenCalledTimes(1);
});

it('primes the board from the real bootstrap response without another request', async () => {
  const fetch = vi.fn().mockResolvedValue(response({ board, ilr: { answers: null, draft: null, meta: {} } }));
  vi.stubGlobal('fetch', fetch);
  await fetchWizardBootstrap('apprenticeship', '41');
  expect(await fetchEnrolmentBoard('41')).toEqual(board);
  expect(fetch).toHaveBeenCalledTimes(1);
});

it('shares the compact bootstrap and keeps its projection out of the full Board cache', async () => {
  const ilr = { answers: null, draft: { completedContentSteps: { introduction: true } }, meta: {} };
  const compact = { boardView: 'wizard', board, ilr };
  const full = { ...board, documents: [{ id: 'synthetic' }] };
  const fetch = vi.fn().mockResolvedValueOnce(response(compact)).mockResolvedValueOnce(response(full));
  vi.stubGlobal('fetch', fetch);

  await expect(Promise.all([fetchWizardBootstrap('apprenticeship', '41'), fetchWizardBootstrap('apprenticeship', '41')]))
    .resolves.toEqual([compact, compact]);
  expect(await fetchExtendedIlr('apprenticeship', '41')).toEqual(ilr);
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch.mock.calls[0][0]).toContain('/apprenticeship/41/?view=wizard');
  expect(await fetchEnrolmentBoard('41')).toEqual(full);
  expect(fetch).toHaveBeenCalledTimes(2);
});

it('invalidates the saved learner without discarding another learner', async () => {
  const fetch = vi.fn().mockImplementation(() => Promise.resolve(response(board))); vi.stubGlobal('fetch', fetch);
  await Promise.all([fetchEnrolmentBoard('41'), fetchEnrolmentBoard('42')]);
  invalidateWizardCache('apprenticeship', '41');
  await fetchEnrolmentBoard('42'); expect(fetch).toHaveBeenCalledTimes(2);
  await fetchEnrolmentBoard('41'); expect(fetch).toHaveBeenCalledTimes(3);
});

it('does not put a commercial bootstrap into the apprenticeship board cache', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(response({ board, ilr: {} })).mockResolvedValueOnce(response({ ...board, user: { id: '41', name: 'Apprenticeship' } }));
  vi.stubGlobal('fetch', fetch);
  await fetchWizardBootstrap('commercial', '41');
  expect((await fetchEnrolmentBoard('41')).user.name).toBe('Apprenticeship');
  expect(fetch).toHaveBeenCalledTimes(2);
});
