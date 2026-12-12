/** Staff mutations affect every open local assignment selector. */
import { invalidateCachedResource } from './cachedRequest';

export const STAFF_DIRECTORY_CHANGED = 'enrolment:staff-directory-changed';
let version = 0;
export function staffDirectoryVersion(): number { return version; }
export function notifyStaffDirectoryChanged(): void {
  invalidateCachedResource('programme-assignment-staff');
  version++;
  if (typeof window !== 'undefined') window.dispatchEvent(new Event(STAFF_DIRECTORY_CHANGED));
}
