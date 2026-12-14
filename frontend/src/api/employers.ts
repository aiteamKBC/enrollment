// ============================================================================
// Organisations + employers API client
// Talks to the Django backend at /learner_api (proxied to :8000 by Vite in dev).
// Backs enrolment."Organisations" and enrolment."Employers" — the two profile
// types managed from the Organisations directory and Users page.
//
// An organisation is a company; an employer is a person at one or more of them.
// The employer form's "Employer Group" picker lists organisations, which is why
// listOrganisations supports search + paging.
// ============================================================================

import type { InvitationOutcome } from '@/pages/users/types';
import { prefetchAssessmentSecurity } from '@/features/programme-suitability/api';
import { clearCachedResourcesContaining, createCachedResource } from './cachedRequest';
import { refreshOrganisationBranding } from './organisationBranding';

const ORGS = '/learner_api/organisations';
const EMPLOYERS = '/learner_api/employers';

function organisationPath(id: string) {
  return `${ORGS}/${encodeURIComponent(id)}/`;
}

export interface OrganisationRow {
  id: string;
  mergedIntoOrganisationId?: string | null;
  status: string;
  name: string;
  type: string;
  isDefault?: boolean;
  category: string;
  categories: string[];
  ukprn: string;
  edrsErnNumber: string;
  apprenticeshipAgreementId: string;
  postCode: string;
  address1: string;
  address2: string;
  cityTown: string;
  county: string;
  country: string;
  contactName: string;
  contactEmail: string;
  contactTelephone: string;
  contactRole: string;
  website: string;
  referenceNumber: string;
  levyStatus: string;
  approxNoOfEmployees: number | null;
  logoImageUrl: string;
}

export interface EmployerRow {
  id: string;
  firstName: string;
  surname: string;
  /** Server-side "first surname", so a list row needs no assembly. */
  name: string;
  gender: string;
  email: string;
  mobile: string;
  /** Organisation ids this person belongs to — the real link. */
  employerGroupIds: string[];
  /** Their names, denormalised server-side so a row renders without a lookup. */
  employerGroupNames: string[];
  /**
   * Present on create, where an invitation is always issued. Reports the
   * invitation's fate separately from the employer's creation, which succeeds
   * either way — see login/services.py.
   */
  invitation?: InvitationOutcome;
}

/** Option lists for both forms, served from the constants the API validates against. */
export interface EmployerOptions {
  status: string[];
  type: string[];
  category: string[];
  levyStatus: string[];
}

export type OrganisationInput = Partial<Omit<OrganisationRow, 'id' | 'logoImageUrl'>> & {
  logoUpload?: string | null;
  confirmDefaultChange?: boolean;
};
export type EmployerInput = Partial<
  Omit<EmployerRow, 'id' | 'name' | 'employerGroupNames' | 'invitation'>
>;

async function requestResponse(url: string, init?: RequestInit): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(url, {
      // Sends the kbc_session cookie — writes require an authenticated staff
      // session (see login.permissions.staff_only).
      credentials: 'include',
      ...init,
      // Spread last: with `...init` after it, a caller passing any headers at
      // all would silently drop these two, failing the Content-Type parse and
      // the CSRF check.
      headers: {
        'Content-Type': 'application/json',
        'X-Requested-With': 'XMLHttpRequest',
        ...(init?.headers || {}),
      },
    });
  } catch {
    throw new Error('Could not reach the server. Is the backend running on port 8000?');
  }
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    throw new Error(data?.error || `Request failed (${res.status})`);
  }
  return res;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const text = await (await requestResponse(url, init)).text();
  return text ? JSON.parse(text) : null;
}

export type OrganisationOption = Pick<OrganisationRow, 'id' | 'name' | 'type' | 'status' | 'isDefault' | 'ukprn'>;

export interface OrganisationPage<T = OrganisationRow> {
  count: number;
  page: number;
  pageSize: number;
  results: T[];
}

interface OrganisationFilters {
  search?: string;
  type?: string;
  postcode?: string;
  cityTown?: string;
  status?: string;
  categories?: string[];
  contactName?: string;
  contactEmail?: string;
  includeMerged?: boolean;
}

function organisationQuery(opts: OrganisationFilters) {
  const qs = new URLSearchParams();
  if (opts.search) qs.set('search', opts.search);
  if (opts.type) qs.set('type', opts.type);
  if (opts.postcode) qs.set('postcode', opts.postcode);
  if (opts.cityTown) qs.set('cityTown', opts.cityTown);
  if (opts.status) qs.set('status', opts.status);
  for (const category of opts.categories ?? []) qs.append('category', category);
  if (opts.contactName) qs.set('contactName', opts.contactName);
  if (opts.contactEmail) qs.set('contactEmail', opts.contactEmail);
  if (opts.includeMerged) qs.set('includeMerged', '1');
  return qs;
}

type OrganisationListOptions = OrganisationFilters & { page?: number; pageSize?: number };

function organisationListUrl(opts: OrganisationListOptions, view?: 'picker') {
  const qs = organisationQuery(opts);
  if (opts.page) qs.set('page', String(opts.page));
  if (opts.page && opts.pageSize) qs.set('pageSize', String(opts.pageSize));
  if (view) qs.set('view', view);
  const query = qs.toString();
  return query ? `${ORGS}/?${query}` : `${ORGS}/`;
}

export function listOrganisations(opts: OrganisationListOptions = {}): Promise<OrganisationPage> {
  return request<OrganisationPage>(organisationListUrl(opts));
}

export function listOrganisationOptions(opts: OrganisationListOptions = {}): Promise<OrganisationPage<OrganisationOption>> {
  return request<OrganisationPage<OrganisationOption>>(organisationListUrl(opts, 'picker'));
}

export async function exportOrganisations(filters: OrganisationFilters): Promise<Blob> {
  const qs = organisationQuery(filters).toString();
  const response = await requestResponse(`${ORGS}/export/${qs ? `?${qs}` : ''}`);
  return response.blob();
}

export async function createOrganisation(input: OrganisationInput): Promise<OrganisationRow> {
  const row = await request<OrganisationRow>(`${ORGS}/`, { method: 'POST', body: JSON.stringify(input) });
  if (row.type === 'Our Organisation') refreshOrganisationBranding();
  return row;
}

export async function updateOrganisation(id: string, patch: OrganisationInput): Promise<OrganisationRow> {
  const url = organisationPath(id);
  const row = await request<OrganisationRow>(url, { method: 'PATCH', body: JSON.stringify(patch) });
  clearCachedResourcesContaining(patch.isDefault ? ORGS : url);
  if ('type' in patch || row.type === 'Our Organisation') refreshOrganisationBranding();
  return row;
}

export interface OrganisationContactRow {
  id: string;
  name: string;
  email: string | null;
  phone: string | null;
  type: 'EMPLOYER_REPRESENTATIVE' | 'LINE_MANAGER' | 'BOTH';
  organisationId: string;
  role: string | null;
  isPrimary: boolean;
}

export interface OrganisationProfileSummary {
  organisation: OrganisationRow;
  canDelete: boolean;
}

export interface OrganisationLearnersPage {
  results: {
    id: string;
    name: string;
    source: 'apprenticeship' | 'commercial';
    programme: string;
    status: string;
    representativeName: string;
    lineManagerName: string;
  }[];
  count: number;
  page: number;
  pageSize: number;
}

export const organisationSummaryUrl = (id: string) => `${organisationPath(id)}profile/?summary=1`;
export const organisationContactsUrl = (id: string) => `${organisationPath(id)}contacts/`;
export const organisationLearnersUrl = (id: string, page: number) => `${organisationPath(id)}learners/?page=${page}`;

export const organisationSummaryResource = createCachedResource('organisation-profile-summary',
  (url) => request<OrganisationProfileSummary>(url));
export const organisationContactsResource = createCachedResource('organisation-profile-contacts',
  (url) => request<{ results: OrganisationContactRow[] }>(url));
export const organisationLearnersResource = createCachedResource('organisation-profile-learners',
  (url) => request<OrganisationLearnersPage>(url));

export async function deleteOrganisation(id: string): Promise<void> {
  const { csrfToken } = await prefetchAssessmentSecurity();
  const url = organisationPath(id);
  await requestResponse(`${url}delete/`, {
    method: 'DELETE',
    headers: { 'X-CSRFToken': csrfToken },
  });
  clearCachedResourcesContaining(url);
  refreshOrganisationBranding();
}

export type OrganisationContactOption = Pick<OrganisationContactRow, 'id' | 'name' | 'organisationId'>;

export function listOrganisationContactOptions(organisationId: string) {
  return request<{ results: OrganisationContactOption[] }>(`${organisationContactsUrl(organisationId)}?view=picker`);
}

export async function createOrganisationContact(organisationId: string, input: {
  name: string;
  email: string;
  phone: string;
  type: 'EMPLOYER_REPRESENTATIVE' | 'LINE_MANAGER';
}) {
  const contact = await request<OrganisationContactRow>(organisationContactsUrl(organisationId), {
    method: 'POST', body: JSON.stringify(input),
  });
  clearCachedResourcesContaining(organisationPath(organisationId));
  return contact;
}

/** List employers, optionally filtered to the people at one organisation. */
export function listEmployers(opts: { search?: string; organisation?: string } = {}): Promise<{ count: number; results: EmployerRow[] }> {
  const qs = new URLSearchParams();
  if (opts.search) qs.set('search', opts.search);
  if (opts.organisation) qs.set('organisation', opts.organisation);
  const suffix = qs.toString() ? `?${qs}` : '';
  return request<{ count: number; results: EmployerRow[] }>(`${EMPLOYERS}/${suffix}`);
}

export async function createEmployer(input: EmployerInput): Promise<EmployerRow> {
  const row = await request<EmployerRow>(`${EMPLOYERS}/`, { method: 'POST', body: JSON.stringify(input) });
  row.employerGroupIds.forEach((organisationId) => clearCachedResourcesContaining(organisationPath(organisationId)));
  return row;
}

export async function updateEmployer(id: string, patch: EmployerInput): Promise<EmployerRow> {
  const row = await request<EmployerRow>(`${EMPLOYERS}/${id}/`, { method: 'PATCH', body: JSON.stringify(patch) });
  row.employerGroupIds.forEach((organisationId) => clearCachedResourcesContaining(organisationPath(organisationId)));
  return row;
}

export function fetchEmployerOptions(): Promise<EmployerOptions> {
  return request<EmployerOptions>(`${EMPLOYERS}/options/`);
}
