import { afterEach, describe, expect, it, vi } from 'vitest';
import { apiLogin, apiLogout, apiMe, AuthError, clearAuthInFlightGets } from '../auth';

describe('authentication API', () => {
  afterEach(() => { clearAuthInFlightGets(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

  function prepareSession(age = 0) {
    const abort = vi.fn();
    const text = JSON.stringify({ user: { id: 1 } });
    Object.assign(window, { __kbcInitialSession: {
      startedAt: Date.now() - age, abort,
      request: Promise.resolve({ response: new Response(text), text }),
    } });
    return abort;
  }

  it('shares the early lookup across simultaneous initializers and uses the server for a later read', async () => {
    const fetch = vi.fn(async () => new Response(JSON.stringify({ user: { id: 2 } })));
    vi.stubGlobal('fetch', fetch);
    prepareSession();

    const users = await Promise.all([apiMe({ initial: true }), apiMe({ initial: true })]);
    expect(users.map(user => user?.id)).toEqual([1, 1]);
    expect(fetch).not.toHaveBeenCalled();
    await expect(apiMe()).resolves.toMatchObject({ id: 2 });
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(fetch).toHaveBeenCalledWith('/login_api/me/', expect.objectContaining({ cache: 'no-store' }));
  });

  it('discards an expired startup lookup before restoring the session', async () => {
    const fetch = vi.fn(async () => new Response('{}', { status: 401 }));
    vi.stubGlobal('fetch', fetch);
    const abort = prepareSession(11_000);

    await expect(apiMe({ initial: true })).resolves.toBeNull();
    expect(abort).toHaveBeenCalledOnce();
    expect(fetch).toHaveBeenCalledTimes(1);
  });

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
