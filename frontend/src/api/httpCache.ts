/**
 * GET cache with in-flight dedupe.
 *
 * Planner GETs are computed as of AS_OF_DATE and only change when a human
 * override lands, so revisits within the TTL answer instantly from cache and
 * every successful mutation clears the whole cache. POST responses are never
 * cached. Numbers are still computed in Python; this layer only avoids
 * re-fetching identical payloads.
 */

interface CacheEntry {
  data: unknown;
  storedAt: number;
}

const GET_CACHE = new Map<string, CacheEntry>();
const INFLIGHT = new Map<string, Promise<unknown>>();

/** Revisit window: inside it a cached GET answers without a network round trip. */
const MAX_AGE_MS = 60_000;

export function cachedGet<T>(url: string, fetcher: () => Promise<T>): Promise<T> {
  const hit = GET_CACHE.get(url);
  if (hit && Date.now() - hit.storedAt < MAX_AGE_MS) {
    return Promise.resolve(hit.data as T);
  }

  const pending = INFLIGHT.get(url);
  if (pending) return pending as Promise<T>;

  const request = fetcher()
    .then((data) => {
      GET_CACHE.set(url, { data, storedAt: Date.now() });
      INFLIGHT.delete(url);
      return data;
    })
    .catch((err: unknown) => {
      INFLIGHT.delete(url);
      throw err;
    });

  INFLIGHT.set(url, request);
  return request;
}

/** Clear every cached GET: called after a mutation that changes server state. */
export function clearApiCache(): void {
  GET_CACHE.clear();
}
