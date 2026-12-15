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
import { clearCachedResourcesContaining, createCachedResource, invalidateCachedResource } from './cachedRequest';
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

export interface OrganisationPage {
  count: number;
  page: number;
  pageSize: number;
  results: OrganisationRow[];
  backgroundExportEnabled?: boolean;
}

export interface LearningProviderOption {
  id: string;
  name: string;
  ukprn: string;
  isDefault: boolean;
}

export interface LearningProviderPage {
  count: number;
  page: number;
  pageSize: number;
  results: LearningProviderOption[];
}

const defaultLearningProvider = createCachedResource<{ provider: LearningProviderOption | null }>(
  'default-learning-provider', url => request<{ provider: LearningProviderOption | null }>(url), 15_000);
const learningProviderPages = createCachedResource<LearningProviderPage>(
  'learning-provider-options', url => request<LearningProviderPage>(url), 15_000, 50);
const defaultLearningProviderUrl = `${ORGS}/?providerView=default`;

export function fetchDefaultLearningProvider(): Promise<LearningProviderOption | null> {
  return defaultLearningProvider.read(defaultLearningProviderUrl).then(data => data.provider);
}
export function peekDefaultLearningProvider(): LearningProviderOption | null | undefined {
  return defaultLearningProvider.peek(defaultLearningProviderUrl)?.provider;
}
function learningProviderUrl(search: string, page: number): string {
  const qs = new URLSearchParams({ providerView: 'eligible', page: String(page) });
  if (search) qs.set('search', search);
  return `${ORGS}/?${qs}`;
}
export function listLearningProviders(search = '', page = 1): Promise<LearningProviderPage> {
  return learningProviderPages.read(learningProviderUrl(search, page));
}
export function peekLearningProviders(search = '', page = 1): LearningProviderPage | undefined {
  return learningProviderPages.peek(learningProviderUrl(search, page));
}

function invalidateLearningProviderOptions(): void {
  invalidateCachedResource('default-learning-provider');
  invalidateCachedResource('learning-provider-options');
}

const organisationPages = createCachedResource<OrganisationPage>(
  'organisation-directory', url => request<OrganisationPage>(url), 15_000, 50);
const organisationById = createCachedResource<OrganisationRow>(
  'organisation-by-id', url => request<OrganisationRow>(url), 15_000, 100);
const employerPages = createCachedResource<{ count: number; results: EmployerRow[] }>(
  'employer-directory', url => request<{ count: number; results: EmployerRow[] }>(url), 15_000, 50);
const employerOptions = createCachedResource<EmployerOptions>(
  'employer-options', url => request<EmployerOptions>(url), 5 * 60_000);

function invalidateOrganisationDirectory(): void {
  invalidateCachedResource('organisation-directory');
  invalidateCachedResource('support-directory-summary');
}
function invalidateEmployerDirectory(): void {
  invalidateCachedResource('employer-directory');
  invalidateCachedResource('support-directory-summary');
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

function organisationListUrl(opts: OrganisationFilters & { page?: number; pageSize?: number }): string {
  const qs = organisationQuery(opts);
  if (opts.page) qs.set('page', String(opts.page));
  if (opts.page && opts.pageSize) qs.set('pageSize', String(opts.pageSize));
  return `${ORGS}/${qs.toString() ? `?${qs}` : ''}`;
}

/** Omit page to return all rows, as used by the form pickers. */
export function listOrganisations(opts: OrganisationFilters & { page?: number; pageSize?: number } = {}): Promise<OrganisationPage> {
  return organisationPages.read(organisationListUrl(opts));
}
export function peekOrganisations(opts: OrganisationFilters & { page?: number; pageSize?: number } = {}): OrganisationPage | undefined {
  return organisationPages.peek(organisationListUrl(opts));
}

/** Resolve a selected organisation without loading the entire directory. */
export function fetchOrganisation(id: string): Promise<OrganisationRow> {
  return organisationById.read(organisationPath(id));
}

export async function exportOrganisations(filters: OrganisationFilters): Promise<Blob> {
  const qs = organisationQuery(filters).toString();
  const response = await requestResponse(`${ORGS}/export/${qs ? `?${qs}` : ''}`);
  return response.blob();
}

export type ExportJobStatus = 'queued' | 'running' | 'completed' | 'failed';

/** Large exports run in PostgreSQL's durable worker and remain private to the staff account. */
export async function exportOrganisationsInBackground(
  filters: OrganisationFilters,
  onStatus: (status: ExportJobStatus) => void,
  signal?: AbortSignal,
): Promise<Blob> {
  // A CSRF bootstrap failure occurs before a queue request, so the existing
  // authenticated GET export is a safe fallback.
  let csrfToken: string;
  try {
    ({ csrfToken } = await prefetchAssessmentSecurity());
  } catch {
    return exportOrganisations(filters);
  }
  const qs = organisationQuery(filters).toString();
  // Only an explicit pre-acceptance response may fall back. A transport error,
  // malformed response or later polling error could follow a committed job.
  const response = await fetch(`/learner_api/jobs/organisations-export/${qs ? `?${qs}` : ''}`, {
    method: 'POST', credentials: 'include', signal,
    headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest', 'X-CSRFToken': csrfToken },
  });
  const payload = await response.json().catch(() => null) as {
    id?: string; status?: ExportJobStatus; code?: string; fallbackAllowed?: boolean; error?: string;
  } | null;
  if (response.status !== 202) {
    if ((response.status === 409 || response.status === 503) && payload?.fallbackAllowed === true &&
        (payload.code === 'background_exports_disabled' || payload.code === 'job_ledger_missing')) {
      return exportOrganisations(filters);
    }
    throw new Error(payload?.error || 'Could not confirm whether the export was queued. Please check before retrying.');
  }
  if (!payload?.id || !payload.status) throw new Error('Could not confirm the accepted export. Please check before retrying.');
  const start = { id: payload.id, status: payload.status };
  onStatus(start.status);
  const path = `/learner_api/jobs/${encodeURIComponent(start.id)}/`;
  try {
    for (let attempt = 0; attempt < 240; attempt += 1) {
    await new Promise<void>((resolve, reject) => {
      if (signal?.aborted) {
        reject(new DOMException('Export polling cancelled', 'AbortError'));
        return;
      }
      const onAbort = () => {
        window.clearTimeout(timer);
        reject(new DOMException('Export polling cancelled', 'AbortError'));
      };
      const timer = window.setTimeout(() => {
        signal?.removeEventListener('abort', onAbort);
        resolve();
      }, 1500);
      signal?.addEventListener('abort', onAbort, { once: true });
    });
      const state = await request<{ status: ExportJobStatus; resultReady: boolean }>(path, { signal });
      onStatus(state.status);
      if (state.status === 'failed') throw new Error('The export failed. Please try again.');
      if (state.status === 'completed') {
        if (!state.resultReady) throw new Error('The export result expired. Please try again.');
        return (await requestResponse(`${path}result/`, { signal })).blob();
      }
    }
    throw new Error('The accepted export is still pending. Do not start another export; check again later.');
  } catch (reason) {
    if (signal?.aborted || (reason instanceof Error && (
      reason.message === 'The export failed. Please try again.' ||
      reason.message === 'The export result expired. Please try again.' ||
      reason.message === 'The accepted export is still pending. Do not start another export; check again later.'
    ))) throw reason;
    throw new Error(`Export ${start.id} was accepted, but its status could not be confirmed. Do not start another export; check again later.`);
  }
}

export async function createOrganisation(input: OrganisationInput): Promise<OrganisationRow> {
  const row = await request<OrganisationRow>(`${ORGS}/`, { method: 'POST', body: JSON.stringify(input) });
  invalidateOrganisationDirectory();
  invalidateLearningProviderOptions();
  if (row.type === 'Our Organisation') refreshOrganisationBranding();
  return row;
}

export async function updateOrganisation(id: string, patch: OrganisationInput): Promise<OrganisationRow> {
  const url = organisationPath(id);
  const row = await request<OrganisationRow>(url, { method: 'PATCH', body: JSON.stringify(patch) });
  clearCachedResourcesContaining(patch.isDefault ? ORGS : url);
  invalidateOrganisationDirectory();
  invalidateLearningProviderOptions();
  invalidateCachedResource('organisation-profile-learners');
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
  invalidateOrganisationDirectory();
  invalidateLearningProviderOptions();
  invalidateCachedResource('organisation-profile-learners');
  refreshOrganisationBranding();
}

export function listOrganisationContacts(organisationId: string) {
  return request<{ results: OrganisationContactRow[] }>(organisationContactsUrl(organisationId));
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
  invalidateOrganisationDirectory();
  return contact;
}

/** List employers, optionally filtered to the people at one organisation. */
export function listEmployers(opts: { search?: string; organisation?: string } = {}): Promise<{ count: number; results: EmployerRow[] }> {
  const qs = new URLSearchParams();
  if (opts.search) qs.set('search', opts.search);
  if (opts.organisation) qs.set('organisation', opts.organisation);
  const suffix = qs.toString() ? `?${qs}` : '';
  return employerPages.read(`${EMPLOYERS}/${suffix}`);
}

export async function createEmployer(input: EmployerInput): Promise<EmployerRow> {
  const row = await request<EmployerRow>(`${EMPLOYERS}/`, { method: 'POST', body: JSON.stringify(input) });
  invalidateEmployerDirectory();
  // Employer contacts also participate in the organisation contact filters.
  invalidateOrganisationDirectory();
  invalidateCachedResource('organisation-profile-learners');
  row.employerGroupIds.forEach((organisationId) => clearCachedResourcesContaining(organisationPath(organisationId)));
  return row;
}

export async function updateEmployer(id: string, patch: EmployerInput): Promise<EmployerRow> {
  const row = await request<EmployerRow>(`${EMPLOYERS}/${id}/`, { method: 'PATCH', body: JSON.stringify(patch) });
  invalidateEmployerDirectory();
  invalidateOrganisationDirectory();
  // The server keeps each contact in its existing organisation.
  invalidateCachedResource('organisation-profile-learners');
  row.employerGroupIds.forEach((organisationId) => clearCachedResourcesContaining(organisationPath(organisationId)));
  return row;
}

export function fetchEmployerOptions(): Promise<EmployerOptions> {
  return employerOptions.read(`${EMPLOYERS}/options/`);
}
export function peekEmployerOptions(): EmployerOptions | undefined {
  return employerOptions.peek(`${EMPLOYERS}/options/`);
}
