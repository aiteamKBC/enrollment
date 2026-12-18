// ============================================================================
// Staff / admin users API client
// Talks to the Django backend at /learner_api (proxied to :8000 by Vite in dev).
// Backs enrolment."Staff_users" — non-learner accounts created via the Create
// menu's "Create admin" option.
// ============================================================================
import type { UserListRow } from '@/pages/users/types';
import { notifyStaffDirectoryChanged } from './staffDirectoryEvents';
import { createCachedResource } from './cachedRequest';

const BASE = '/learner_api/staff-users';

/**
 * Staff positions. Mirrors POSITION_CHOICES in backend/learner_api/constants.py,
 * which validates writes — a value missing there is rejected on save.
 *
 * Position is a job title only. It no longer decides what an account can do —
 * that is `ACCESS_OPTIONS` below. Kept because existing rows carry these values
 * and the edit form still shows them.
 */
export const POSITION_OPTIONS = [
  'Caseowner',
  'Admin',
  'Enrolment',
  'Curriculum team',
  'Operations team',
  'Tutor',
];

/**
 * The position the staff creation form sends. Access grants are selected in
 * that form and determine the account's permissions.
 */
export const ADMIN_POSITION = 'Admin';

/** Supported access grants. Mirrors ACCESS_CHOICES in learner_api/constants.py. */
export type StaffAccess = 'enrolment' | 'curriculum' | 'coach' | 'tutor' | 'record-monitor' | 'advanced-admin' | 'super-admin' | 'support';

/**
 * What each access permits, and where it lands on sign-in.
 *
 * The backend is the authority on all of this — it sends `access`, `accessHome`
 * and `accessNavRole` on the account payload, and enforces the permission with
 * `require_access`. This table exists so the console can *describe* the choices
 * it offers; it grants nothing on its own.
 */
export const ACCESS_OPTIONS: {
  id: StaffAccess;
  label: string;
  description: string;
  home: string;
  icon: string;
}[] = [
  { id: 'support', label: 'Support access', description: 'Review and respond to learner support tickets in the LMS.', home: '/support/ticket-queue', icon: 'ri-customer-service-2-line' },
  {
    id: 'advanced-admin', label: 'Advanced Admin access',
    description: 'Review the assigned PCP and ME learners and mark their assessments.',
    home: '/workspace/advanced-admin', icon: 'ri-team-line',
  },
  {
    id: 'record-monitor', label: 'Learning record monitoring',
    description: 'Read-only access to active enrolled learners, previous records and signatures.',
    home: '/old-otjh/monitor', icon: 'ri-dashboard-line',
  },
  {
    id: 'enrolment',
    label: 'Enrolment access',
    description:
      'The enrolment workspace and every learner record. With Super Admin, the only access that can change enrolment data.',
    home: '/users',
    icon: 'ri-user-add-line',
  },
  {
    id: 'curriculum',
    label: 'Curriculum access',
    description: 'The curriculum workspace — programmes, modules and their content.',
    home: '/workspace/curriculum',
    icon: 'ri-book-open-line',
  },
  {
    id: 'coach',
    label: 'Coach access',
    description: 'The coach workspace — their caseload, reviews and evidence validation.',
    home: '/workspace/coach',
    icon: 'ri-user-star-line',
  },
  {
    id: 'tutor',
    label: 'Tutor access',
    description: 'The tutor workspace — their teaching groups and session delivery.',
    home: '/workspace/tutor',
    icon: 'ri-presentation-line',
  },
  {
    id: 'super-admin',
    label: 'Super Admin access',
    description: 'Everything, including this console. Can edit any data on the platform.',
    home: '/workspace/admin',
    icon: 'ri-shield-star-line',
  },
];

export function accessLabel(access: string | null | undefined): string {
  return ACCESS_OPTIONS.find((o) => o.id === access)?.label || 'No access set';
}

/** The grant's name without the word "access".
 *
 * Every label ends in "access", which reads fine on its own but turns a row
 * holding three into "Curriculum access Coach access Enrolment access" — the
 * only word repeated is the one carrying no information. Used where the column
 * heading already says Access; `accessLabel` stays for places that stand alone. */
export function accessShortLabel(access: string | null | undefined): string {
  const label = ACCESS_OPTIONS.find((o) => o.id === access)?.label;
  if (!label) return 'None';
  return label.replace(/\s*access$/i, '');
}

export interface CreateStaffUserInput {
  username: string;
  email: string;
  /** Required — one of POSITION_OPTIONS. */
  position: string;
  /** One of ACCESS_OPTIONS; can be used as the primary grant. */
  /** The PRIMARY grant — where this account lands at sign-in. */
  access?: StaffAccess;
  /** Every grant the account holds, including the primary. Omit to leave the
   *  existing set alone; send it to replace the set wholesale. */
  accesses?: StaffAccess[];
  type?: string;
  status?: string;
  phone?: string;
  dob?: string;
  title?: string;
  preferredName?: string;
  gender?: string;
  organization?: string;
  caseOwner?: string;
  referenceNumber?: string;
  allowCheckpoint?: boolean;
  allowConsole?: boolean;
  allowClassic?: boolean;
}

/**
 * A staff row, shaped like a UserListRow so the directory can list learners and
 * staff in one table. `type` carries the staff position (Admin, Caseowner, ...).
 */
export interface StaffUserRow extends UserListRow {
  position: string;
  /** The access grant — '' when nobody has set one yet. */
  access: StaffAccess | '';
  /** Every effective grant, including the primary grant. */
  accesses?: StaffAccess[];
  phone: string;
  organization: string;
  title: string;
  preferredName: string;
  gender: string;
  dob: string;
  caseOwner: string;
  referenceNumber: string;
  // `invitation` is inherited from UserListRow — present on create, where an
  // invitation is always issued.
}

async function request<T>(url: string, init?: globalThis.RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, {
      // Sends the kbc_session cookie — writes to this endpoint now require an
      // authenticated staff session (see login.permissions.staff_only).
      credentials: 'include',
      ...init,
      // Spread last: with `...init` after it, a caller passing any headers at
      // all would silently drop these two and the request would fail the
      // Content-Type parse and the CSRF check.
      headers: {
        'Content-Type': 'application/json',
        'X-Requested-With': 'XMLHttpRequest',
        ...(init?.headers || {}),
      },
    });
  } catch {
    throw new Error('Could not reach the server. Is the backend running on port 8000?');
  }
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    throw new Error((data && data.error) || `Request failed (${res.status})`);
  }
  return data as T;
}

/** List staff/admin accounts, optionally restricted to the given positions. */
const staffListResource = createCachedResource<StaffUserRow[]>(
  'staff-directory',
  async url => (await request<{ count: number; results: StaffUserRow[] }>(url)).results,
  30_000,
);

export function fetchStaffUsers(positions?: string[]): Promise<StaffUserRow[]> {
  const qs = (positions ?? []).map((p) => `position=${encodeURIComponent(p)}`).join('&');
  return staffListResource.read(`${BASE}/${qs ? `?${qs}` : ''}`);
}

/** A staff member who can be assigned as a learner's skills coach. */
export interface CoachOption {
  id: string;
  name: string;
  email: string;
}

/**
 * The server projects eligible staff with explicit Coach access and UUIDs.
 * Skills coach assignments are independent of the case owner and job title.
 * Staff without email are excluded because both contact fields are required.
 */
interface StaffAssignmentOptions { caseOwners: string[]; coaches: CoachOption[] }
const assignmentOptionsUrl = '/learner_api/staff-assignment-options/';
const assignmentOptions = createCachedResource<StaffAssignmentOptions>(
  'staff-assignment-options', url => request<StaffAssignmentOptions>(url), 30_000,
);

/** Compact server projection, shared by both selectors and scoped to the current account. */
export async function fetchCaseOwners(): Promise<string[]> {
  return (await assignmentOptions.read(assignmentOptionsUrl)).caseOwners;
}
export function peekCaseOwners(): string[] | undefined {
  return assignmentOptions.peek(assignmentOptionsUrl)?.caseOwners;
}
export async function fetchCoachOptions(): Promise<CoachOption[]> {
  return (await assignmentOptions.read(assignmentOptionsUrl)).coaches;
}
export function peekCoachOptions(): CoachOption[] | undefined {
  return assignmentOptions.peek(assignmentOptionsUrl)?.coaches;
}

/**
 * One staff/admin account by id. The Accounts console holds a login account,
 * which carries only `subjectId` — this is how it reaches the person record
 * behind it so the same edit form the directory uses can be opened there too.
 */
export function fetchStaffUser(id: string): Promise<StaffUserRow> {
  return request<StaffUserRow>(`${BASE}/${id}/`);
}

/** Create a staff/admin account; returns the new row. */
export async function createStaffUser(input: CreateStaffUserInput): Promise<StaffUserRow> {
  const result = await request<StaffUserRow>(`${BASE}/`, { method: 'POST', body: JSON.stringify(input) });
  notifyStaffDirectoryChanged();
  return result;
}

/** Patch a staff/admin account (e.g. change position). */
export async function updateStaffUser(id: string, patch: Partial<CreateStaffUserInput>): Promise<StaffUserRow> {
  const result = await request<StaffUserRow>(`${BASE}/${id}/`, { method: 'PATCH', body: JSON.stringify(patch) });
  notifyStaffDirectoryChanged();
  return result;
}
