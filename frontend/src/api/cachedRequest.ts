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

const emptyMetrics = () => ({ hits: 0, misses: 0, expired: 0, coalesced: 0, invalidations: 0, evictions: 0 });
type CacheMetrics = ReturnType<typeof emptyMetrics>;
let metrics: CacheMetrics | null = null;

/** Optional tab-local measurements. Only counts are recorded. */
export function startCacheMeasurement(): () => CacheMetrics {
  const sample = emptyMetrics();
  metrics = sample;
  return () => {
    if (metrics === sample) metrics = null;
    return { ...sample };
  };
}

let accountGeneration = 0;
export const currentCacheAccountGeneration = () => accountGeneration;
export function staleCacheResponse(): DOMException {
  return new DOMException('This response belongs to an invalidated session or resource.', 'AbortError');
}

interface Generations { revision: number; keys: Map<string, object> }
const generations = new Map<string, Generations>();
export interface CacheGeneration {
  readonly resource: string;
  readonly key?: string;
  readonly current: () => boolean;
}
function state(name: string): Generations {
  let value = generations.get(name);
  if (!value) { value = { revision: 0, keys: new Map() }; generations.set(name, value); }
  return value;
}
function advance(name: string, key?: string) {
  const value = state(name);
  value.revision++;
  if (key === undefined) value.keys.clear();
  else value.keys.delete(key);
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
  // Capture BEFORE starting an async operation. A resource-wide token is useful
  // when a response determines the destination key (bootstrap/module hydration).
  const capture = (key?: string): CacheGeneration => {
    const account = accountGeneration;
    const value = state(name);
    const revision = value.revision;
    let identity: object | undefined;
    if (key !== undefined) {
      identity = value.keys.get(key);
      if (!identity) {
        identity = {};
        if (value.keys.size >= maxEntries) value.keys.delete(value.keys.keys().next().value!);
        value.keys.set(key, identity);
      }
    }
    return { resource: name, key, current: () => account === accountGeneration && state(name) === value
      && (key === undefined ? revision === value.revision : value.keys.get(key) === identity) };
  };
  const store = (key: string, data: T) => {
    if (ttlMs <= 0) return;
    const cache = bucket<Entry<unknown>>(caches, name);
    if (!cache.has(key) && cache.size >= maxEntries) {
      cache.delete(cache.keys().next().value!);
      if (metrics) metrics.evictions++;
    }
    cache.set(key, { data, expiresAt: Date.now() + ttlMs });
  };
  const read = (key: string, options: { force?: boolean; revalidate?: boolean } = {}): Promise<T> => {
    const cache = bucket<Entry<unknown>>(caches, name);
    const pending = bucket<Promise<unknown>>(inFlight, name);

    if (!options.force) {
      const hit = cache.get(key) as Entry<T> | undefined;
      // Background refresh bypasses the snapshot but still shares a read.
      if (!options.revalidate && hit && hit.expiresAt > Date.now()) {
        const generation = capture(key);
        return Promise.resolve().then(() => {
          if (!generation.current()) throw staleCacheResponse();
          if (metrics) metrics.hits++;
          return hit.data;
        });
      }
      // An identical request is already on the wire — join it rather than
      // opening a second one. This is what collapses the StrictMode pair.
      const existing = pending.get(key) as Promise<T> | undefined;
      if (existing) {
        if (metrics) metrics.coalesced++;
        return existing;
      }
      if (metrics && hit && hit.expiresAt <= Date.now()) metrics.expired++;
    }

    if (metrics) metrics.misses++;
    advance(name, key);
    const generation = capture(key);
    const account = accountGeneration;
    const promise = fetcher(key)
      .then((data) => {
        // A save, account change or newer forced read may have superseded this
        // request while it was in flight. Never put that older response back.
        if (account !== accountGeneration) throw staleCacheResponse();
        // Same-account callers retain the established response contract; only
        // the current read may populate the cache. Cross-resource hydration
        // additionally checks its originating generation before priming.
        if (generation.current() && pending.get(key) === promise) store(key, data);
        return data;
      })
      // A failure is never cached: the next mount retries rather than being
      // stuck with an error for the rest of the TTL.
      .finally(() => {
        if (pending.get(key) === promise) pending.delete(key);
      });

    pending.set(key, promise);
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
    const hit = bucket<Entry<unknown>>(caches, name).get(key) as Entry<T> | undefined;
    return hit && hit.expiresAt + staleForMs > Date.now() ? hit.data : undefined;
  };

  /** Drop one key (or the whole resource) after a write that changes it. */
  const invalidate = (key?: string): void => {
    if (metrics) metrics.invalidations++;
    advance(name, key);
    const cache = bucket<Entry<unknown>>(caches, name);
    const pending = bucket<Promise<unknown>>(inFlight, name);
    if (key === undefined) { cache.clear(); pending.clear(); }
    else { cache.delete(key); pending.delete(key); }
  };

  /**
   * Store a payload a write already returned, so a save doesn't cost a refetch.
   * Only call this with a full server response — seeding a locally-assembled
   * object would serve something the server never sent.
   * The generation must be captured before the read/write that produced data.
   */
  const prime = (key: string, data: T, generation: CacheGeneration): boolean => {
    if (generation.resource !== name || (generation.key !== undefined && generation.key !== key) || !generation.current()) return false;
    advance(name, key);
    bucket<Promise<unknown>>(inFlight, name).delete(key);
    store(key, data);
    return true;
  };

  return { read, peek, invalidate, prime, capture };
}

/** Account boundary (also used by tests): retire every cache and response token. */
export function clearAllCachedResources(): void {
  if (metrics) metrics.invalidations++;
  accountGeneration++;
  generations.clear();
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
  if (metrics) metrics.invalidations++;
  const encoded = encodeURIComponent(fragment);
  const matches = (key: string) => key.includes(fragment) || key.includes(encoded);
  generations.forEach(value => {
    // Unknown destination keys captured by hydration must also be superseded.
    value.revision++;
    [...value.keys.keys()].filter(matches).forEach(key => value.keys.delete(key));
  });
  caches.forEach(cache => [...cache.keys()].filter(matches).forEach(key => cache.delete(key)));
  inFlight.forEach(pending => [...pending.keys()].filter(matches).forEach(key => pending.delete(key)));
}

/** Invalidate one registered resource even when its consuming page is unmounted. */
export function invalidateCachedResource(name: string): void {
  if (metrics) metrics.invalidations++;
  advance(name);
  caches.get(name)?.clear();
  inFlight.get(name)?.clear();
}
