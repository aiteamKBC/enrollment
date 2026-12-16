/** Staff mutations affect every open local assignment selector. */
import { invalidateCachedResource } from './cachedRequest';

export const STAFF_DIRECTORY_CHANGED = 'enrolment:staff-directory-changed';
export const STAFF_ASSIGNMENT_CHANGED = 'enrolment:staff-assignment-changed';
export function notifyStaffAssignmentChanged(): void {
  invalidateCachedResource('personal-calendar-availability');
  if (typeof window !== 'undefined') window.dispatchEvent(new Event(STAFF_ASSIGNMENT_CHANGED));
}
let version = 0;
export function staffDirectoryVersion(): number { return version; }
export function notifyStaffDirectoryChanged(): void {
  invalidateCachedResource('staff-directory');
  invalidateCachedResource('staff-assignment-options');
  invalidateCachedResource('support-directory-summary');
  invalidateCachedResource('programme-assignment-staff');
  invalidateCachedResource('personal-calendar-availability');
  version++;
  if (typeof window !== 'undefined') window.dispatchEvent(new Event(STAFF_DIRECTORY_CHANGED));
}
