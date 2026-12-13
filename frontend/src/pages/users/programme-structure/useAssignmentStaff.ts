import { useCallback, useEffect, useSyncExternalStore } from 'react';
import { createCachedResource } from '@/api/cachedRequest';
import { STAFF_DIRECTORY_CHANGED, staffDirectoryVersion } from '@/api/staffDirectoryEvents';
import { catalogRequest } from './catalogApi';
import type { AssignmentPerson } from './StaffAssignmentControl';

type Kind = 'coach' | 'tutor';
type Snapshot = { people: AssignmentPerson[] | null; loading: boolean; error: string; updatedAt: number };
const empty: Snapshot = { people: null, loading: false, error: '', updatedAt: 0 };
export const STAFF_OPTIONS_TTL_MS = 5 * 60_000;
const resource = createCachedResource<AssignmentPerson[]>('programme-assignment-staff', async kind =>
  (await catalogRequest<{ staff: AssignmentPerson[] }>(`assignment-staff/?kind=${kind}`)).staff, STAFF_OPTIONS_TTL_MS);
const state = new Map<Kind, Snapshot>();
const listeners = new Map<Kind, Set<() => void>>();
const requests = new Map<Kind, Promise<void>>();
const generations = new Map<Kind, number>();
let listening = false;
let directoryVersion = staffDirectoryVersion();

function snapshot(kind: Kind) { return state.get(kind) ?? empty; }
function publish(kind: Kind, patch: Partial<Snapshot>) {
  state.set(kind, { ...snapshot(kind), ...patch });
  listeners.get(kind)?.forEach(notify => notify());
}
export function refreshAssignmentStaff(kind: Kind, revalidate = false): Promise<void> {
  syncDirectoryVersion();
  const pending = requests.get(kind);
  if (pending) return pending;
  const current = snapshot(kind);
  if (!revalidate && current.people && Date.now() - current.updatedAt < STAFF_OPTIONS_TTL_MS) return Promise.resolve();
  const generation = generations.get(kind) ?? 0;
  publish(kind, { loading: true });
  const request = resource.read(kind, { revalidate: true }).then(people => {
    if ((generations.get(kind) ?? 0) === generation) publish(kind, { people, loading: false, error: '', updatedAt: Date.now() });
  }).catch(reason => {
    if ((generations.get(kind) ?? 0) === generation) publish(kind, { loading: false, error: reason instanceof Error ? reason.message : 'Could not load staff options.' });
  }).finally(() => { if (requests.get(kind) === request) requests.delete(kind); });
  requests.set(kind, request);
  return request;
}
function activeKinds() { return [...listeners.entries()].filter(([, value]) => value.size).map(([kind]) => kind); }
function onFocus() { if (document.visibilityState !== 'hidden') activeKinds().forEach(kind => void refreshAssignmentStaff(kind)); }
function syncDirectoryVersion() {
  if (directoryVersion === staffDirectoryVersion()) return;
  directoryVersion = staffDirectoryVersion();
  for (const kind of ['coach', 'tutor'] as const) {
    generations.set(kind, (generations.get(kind) ?? 0) + 1);
    resource.invalidate(kind); requests.delete(kind);
    publish(kind, { updatedAt: 0 });
  }
}
function onMutation() {
  syncDirectoryVersion();
  activeKinds().forEach(kind => void refreshAssignmentStaff(kind));
}
function subscribe(kind: Kind, notify: () => void) {
  const bucket = listeners.get(kind) ?? new Set<() => void>();
  listeners.set(kind, bucket); bucket.add(notify);
  if (!listening) {
    listening = true;
    window.addEventListener('focus', onFocus);
    document.addEventListener('visibilitychange', onFocus);
    window.addEventListener(STAFF_DIRECTORY_CHANGED, onMutation);
  }
  return () => {
    bucket.delete(notify);
    if (!activeKinds().length) {
      listening = false;
      window.removeEventListener('focus', onFocus);
      document.removeEventListener('visibilitychange', onFocus);
      window.removeEventListener(STAFF_DIRECTORY_CHANGED, onMutation);
      // Keep fresh options across navigation. The version check on the next
      // read also detects staff edits made while no selectors were mounted.
    }
  };
}
export function useAssignmentStaff(kind: Kind) {
  const subscribeKind = useCallback((notify: () => void) => subscribe(kind, notify), [kind]);
  const getSnapshot = useCallback(() => snapshot(kind), [kind]);
  const current = useSyncExternalStore(subscribeKind, getSnapshot, getSnapshot);
  useEffect(() => { void refreshAssignmentStaff(kind); }, [kind]);
  const refresh = useCallback((force = false) => refreshAssignmentStaff(kind, force), [kind]);
  return { ...current, refresh };
}
