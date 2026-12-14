// ============================================================================
// Shared read-through cache for GET endpoints.
//
// Generalised from the pattern already proven in learnerDetail.ts: a short TTL
// cache plus an in-flight map, so the same payload is fetched once no matter
// how many components ask for it.
//
// It solves two distinct duplications:
//   * React StrictMode double-mounts every effect in dev, so a single page load
//     fired each request twice — visible as duplicate rows, one of them left
//     "(pending)" when the first render is torn down.
//   * Moving between wizard steps and learner pages re-mounted components that
//     needed a payload already in memory, re-requesting it every time.
//
// In memory only, never sessionStorage: these payloads carry learner PII, and a
// tab that is closed should not leave it behind on disk.
// ============================================================================

interface Entry<T> {
  data: T;
  expiresAt: number;
}

/** Long enough to cover a page's mount storm and normal back-and-forth. */
export const DEFAULT_TTL_MS = 30_000;

const caches = new Map<string, Map<string, Entry<unknown>>>();
const inFlight = new Map<string, Map<string, Promise<unknown>>>();
let identityScope = '';
const scopeResetListeners = new Set<() => void>();

const scopedKey = (key: string) => JSON.stringify([identityScope, key]);

/** Set by the authenticated session resolver before protected reads can mount. */
export function setCachedResourceScope(scope: string): boolean {
  if (scope === identityScope) return false;
  clearAllCachedResources();
  identityScope = scope;
  scopeResetListeners.forEach(listener => listener());
  return true;
}

/** Lets existing resource-specific caches clear without importing them into auth. */
export function onCachedResourceScopeChange(listener: () => void): () => void {
  scopeResetListeners.add(listener);
  return () => scopeResetListeners.delete(listener);
}

function bucket<V>(store: Map<string, Map<string, V>>, name: string): Map<string, V> {
  let found = store.get(name);
  if (!found) {
    found = new Map<string, V>();
    store.set(name, found);
  }
  return found;
}

/**
 * A named group of cached GETs — one per resource, so invalidating "the board"
 * cannot accidentally drop unrelated entries.
 *
 * `fetcher` is the existing API function, untouched: this wraps call sites
 * rather than replacing the request layer, so an endpoint's error handling and
 * response shape stay exactly where they already are.
 */
export function createCachedResource<T>(
  name: string,
  fetcher: (key: string) => Promise<T>,
  ttlMs: number = DEFAULT_TTL_MS,
  maxEntries: number = 200,
) {
  const read = (key: string, options: { force?: boolean; revalidate?: boolean } = {}): Promise<T> => {
    const cache = bucket<Entry<unknown>>(caches, name);
    const pending = bucket<Promise<unknown>>(inFlight, name);
    const cacheKey = scopedKey(key);

    if (!options.force) {
      const hit = cache.get(cacheKey) as Entry<T> | undefined;
      // Background refresh bypasses the snapshot but still shares a read.
      if (!options.revalidate && hit && hit.expiresAt > Date.now()) return Promise.resolve(hit.data);
      // An identical request is already on the wire — join it rather than
      // opening a second one. This is what collapses the StrictMode pair.
      const existing = pending.get(cacheKey) as Promise<T> | undefined;
      if (existing) return existing;
    }

    const promise = fetcher(key)
      .then((data) => {
        // A save, account change or newer forced read may have superseded this
        // request while it was in flight. Never put that older response back.
        if (pending.get(cacheKey) === promise) {
          if (cache.size >= maxEntries) cache.delete(cache.keys().next().value!);
          cache.set(cacheKey, { data, expiresAt: Date.now() + ttlMs });
        }
        return data;
      })
      // A failure is never cached: the next mount retries rather than being
      // stuck with an error for the rest of the TTL.
      .finally(() => {
        if (pending.get(cacheKey) === promise) pending.delete(cacheKey);
      });

    pending.set(cacheKey, promise);
    return promise;
  };

  /**
   * The cached value right now, or undefined if there isn't a live one.
   *
   * Synchronous by design, for the one thing `read` cannot do: render cached data
   * on a component's *first* frame. Effects run after paint, so a component that
   * starts in a loading state always flashes its spinner once — even when the
   * payload was already in memory and the promise resolves in a microtask. That
   * flash is what made revisiting a wizard step look like a page load.
   *
   * Never a substitute for `read`: a miss returns undefined and the caller must
   * still fetch. Callers may opt into a bounded stale snapshot while `read`
   * refreshes it in the background. Invalidation always removes the snapshot.
   */
  const peek = (key: string, staleForMs = 0): T | undefined => {
    const hit = bucket<Entry<unknown>>(caches, name).get(scopedKey(key)) as Entry<T> | undefined;
    return hit && hit.expiresAt + staleForMs > Date.now() ? hit.data : undefined;
  };

  /** Drop one key (or the whole resource) after a write that changes it. */
  const invalidate = (key?: string): void => {
    const cache = bucket<Entry<unknown>>(caches, name);
    const pending = bucket<Promise<unknown>>(inFlight, name);
    if (key === undefined) { cache.clear(); pending.clear(); }
    else { cache.delete(scopedKey(key)); pending.delete(scopedKey(key)); }
  };

  /**
   * Store a payload a write already returned, so a save doesn't cost a refetch.
   * Only call this with a full server response — seeding a locally-assembled
   * object would serve something the server never sent.
   */
  const prime = (key: string, data: T): void => {
    const cacheKey = scopedKey(key);
    bucket<Promise<unknown>>(inFlight, name).delete(cacheKey);
    bucket<Entry<unknown>>(caches, name).set(cacheKey, { data, expiresAt: Date.now() + ttlMs });
  };

  return { read, peek, invalidate, prime };
}

/** Test seam — drops every cached resource. */
export function clearAllCachedResources(): void {
  // Clear the captured maps too: a pending promise can still reference them.
  caches.forEach(cache => cache.clear());
  inFlight.forEach(pending => pending.clear());
  caches.clear();
  inFlight.clear();
}

/** Drop every entry whose key mentions `fragment`, in every resource. Leaving a
 * personal course uses its identity: each of its reads carries it in the URL. */
export function clearCachedResourcesContaining(fragment: string): void {
  if (!fragment) return;
  const encoded = encodeURIComponent(fragment);
  const matches = (key: string) => key.includes(fragment) || key.includes(encoded);
  caches.forEach(cache => [...cache.keys()].filter(matches).forEach(key => cache.delete(key)));
  inFlight.forEach(pending => [...pending.keys()].filter(matches).forEach(key => pending.delete(key)));
}

/** Invalidate one registered resource even when its consuming page is unmounted. */
export function invalidateCachedResource(name: string, key?: string): void {
  if (key === undefined) {
    caches.get(name)?.clear();
    inFlight.get(name)?.clear();
  } else {
    caches.get(name)?.delete(scopedKey(key));
    inFlight.get(name)?.delete(scopedKey(key));
  }
}
