import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { fetchEnrolmentBoard } from '../enrolmentUsers';
import { fetchWizardBootstrap, invalidateWizardCache } from '../extendedIlr';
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
