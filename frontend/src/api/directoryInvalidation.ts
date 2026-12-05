import { clearCachedResourcesContaining, currentCacheAccountGeneration } from './cachedRequest';

const DIRECTORY_CHANGED = 'kbc_directory_changed';

export function invalidateDirectoryReads(): void {
  for (const path of ['/learner_api/enrolment-users/', '/learner_api/staff-users/', '/learner_api/employers/']) {
    clearCachedResourcesContaining(path);
  }
}

export function publishDirectoryChange(): void {
  invalidateDirectoryReads();
  try {
    // A ping only. No account, record identifiers or request data enter storage.
    window.localStorage.setItem(DIRECTORY_CHANGED, globalThis.crypto.randomUUID());
  } catch {
    // Local invalidation remains available when browser storage is disabled.
  }
}

export async function invalidateDirectoryAfter<T>(write: Promise<T>): Promise<T> {
  const generation = currentCacheAccountGeneration();
  const result = await write;
  if (generation === currentCacheAccountGeneration()) publishDirectoryChange();
  return result;
}

export function subscribeToDirectoryChanges(refresh: () => void): () => void {
  const onChange = (event: StorageEvent) => {
    if (event.key === DIRECTORY_CHANGED && event.newValue) refresh();
  };
  window.addEventListener('storage', onChange);
  return () => window.removeEventListener('storage', onChange);
}
