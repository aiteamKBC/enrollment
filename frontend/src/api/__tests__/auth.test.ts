import { afterEach, describe, expect, it, vi } from 'vitest';
import { apiLogin, apiLogout, apiMe, AuthError, clearAuthInFlightGets } from '../auth';

describe('authentication API', () => {
  afterEach(() => { clearAuthInFlightGets(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

  it('identifies the configured local Django port when the proxy is unreachable', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('connect refused')));

    await expect(apiLogin('learner@example.test', 'not-a-real-password'))
      .rejects.toMatchObject({
        name: 'AuthError',
        status: 0,
        message: 'Could not reach the server. Is the backend running on port 8001?',
      } satisfies Partial<AuthError>);
  });

  it('does not join an old session lookup after logout while that lookup is pending', async () => {
    let resolveOld!: (response: Response) => void;
    const old = new Promise<Response>(resolve => { resolveOld = resolve; });
    let meReads = 0;
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      if (url.endsWith('/logout/')) return new Response('{}', { status: 200 });
      meReads++;
      return meReads === 1 ? old : new Response(JSON.stringify({ user: { id: 2 } }), { status: 200 });
    }));
    const prior = apiMe();
    await apiLogout();
    await expect(apiMe()).resolves.toMatchObject({ id: 2 });
    resolveOld(new Response(JSON.stringify({ user: { id: 1 } }), { status: 200 }));
    await expect(prior).resolves.toMatchObject({ id: 1 });
    expect(meReads).toBe(2);
  });
});
