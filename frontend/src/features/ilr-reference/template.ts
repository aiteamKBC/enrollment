import { readLearnerJson } from '@/api/learnerRead';
import { prefetchAssessmentSecurity } from '@/features/programme-suitability/api';
import type { IlrValidationIssue } from './api';

/** Programme defaults contain no learner-specific reporting values. */
export interface ProgrammeIlrAimDefault {
  id?: string;
  aim_type: '1' | '3';
  learn_aim_ref: string;
  english_maths_component?: boolean;
  fam_defaults: { type: 'ACT'; code: string }[];
}

export interface ProgrammeIlrTemplate {
  collection_year: string;
  funding_model: string;
  programme_type: string;
  standard_code: string;
  source_of_funding: string;
  effective_from: string;
  effective_to?: string | null;
  programme_aim: ProgrammeIlrAimDefault;
  component_aims: ProgrammeIlrAimDefault[];
  delivery_monitoring_defaults: {
    type: 'LDM'; code: string;
    scope: 'programme' | 'components' | 'all_aims';
    initiative_evidence: string;
  }[];
}

export interface TemplatePreflightResult {
  stage: 'draft' | 'publish';
  collection_year: string | null;
  issues: IlrValidationIssue[];
  publishable: boolean;
  rule_coverage: 'phase_2b_template_scope';
  snapshot_sha256?: string;
}

export interface LarsStandardOption { code: string; label: string; source: string }

export interface ProgrammeIlrPublishedVersion {
  id: string; number: number; collection_year: string; effective_from: string;
  effective_to: string | null; snapshot_sha256: string;
  published_by: string; published_at: string; sealed: true;
}

export interface ProgrammeIlrStoredTemplate {
  draft: { revision: number; template: Partial<ProgrammeIlrTemplate>; updated_at: string } | null;
  versions: ProgrammeIlrPublishedVersion[];
}

function programmeTemplateUrl(programmeId: string, year: string) {
  return `/enrolment_api/programme-structure/catalog/programmes/${encodeURIComponent(programmeId)}/ilr-template/?year=${encodeURIComponent(year)}`;
}

export function fetchProgrammeIlrTemplate(programmeId: string, year: string, signal?: AbortSignal) {
  return readLearnerJson<ProgrammeIlrStoredTemplate>(programmeTemplateUrl(programmeId, year), { signal });
}

export function fetchProgrammeIlrVersion(programmeId: string, year: string, versionId: string) {
  const url = programmeTemplateUrl(programmeId, year).replace(
    '/ilr-template/?', `/ilr-template/versions/${encodeURIComponent(versionId)}/?`,
  );
  return readLearnerJson<ProgrammeIlrPublishedVersion & { snapshot: ProgrammeIlrTemplate }>(url);
}

async function writeProgrammeIlrTemplate<T>(url: string, method: 'PUT' | 'POST', revision: number, body: object): Promise<T> {
  const csrfToken = (await prefetchAssessmentSecurity()).csrfToken;
  const response = await fetch(url, {
    method, credentials: 'include', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken,
      'X-Requested-With': 'XMLHttpRequest', 'If-Match': `"${revision}"` },
    body: JSON.stringify(body),
  });
  const result = await response.json().catch(() => null) as T | { error?: string } | null;
  if (!response.ok) throw new Error((result && typeof result === 'object' && 'error' in result && result.error) || 'Could not save this ILR template.');
  return result as T;
}

export function saveProgrammeIlrDraft(programmeId: string, year: string, revision: number, template: Partial<ProgrammeIlrTemplate>) {
  return writeProgrammeIlrTemplate<{ revision: number; template: Partial<ProgrammeIlrTemplate>; validation: TemplatePreflightResult }>(
    programmeTemplateUrl(programmeId, year).replace('/ilr-template/?', '/ilr-template/draft/?'), 'PUT', revision, { template });
}

export function publishProgrammeIlrTemplate(programmeId: string, year: string, revision: number,
  snapshotSha256: string, publicationKey: string) {
  return writeProgrammeIlrTemplate<ProgrammeIlrPublishedVersion & { replayed: boolean }>(
    programmeTemplateUrl(programmeId, year).replace('/ilr-template/?', '/ilr-template/publish/?'),
    'POST', revision, { snapshot_sha256: snapshotSha256, publication_key: publicationKey });
}

export function searchLarsStandards(query: string, year: string, startDate: string, signal?: AbortSignal) {
  const params = new URLSearchParams({ q: query, year, start_date: startDate });
  return readLearnerJson<{ year: string; lars_release: string; options: LarsStandardOption[] }>(
    `/enrolment_api/ilr-reference/standards/?${params}`, { signal },
  );
}

export async function preflightProgrammeIlrTemplate(template: Partial<ProgrammeIlrTemplate>, stage: 'draft' | 'publish') {
  const csrfToken = (await prefetchAssessmentSecurity()).csrfToken;
  const response = await fetch('/enrolment_api/programme-structure/catalog/ilr-template/preflight/', {
    method: 'POST', credentials: 'include', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken, 'X-Requested-With': 'XMLHttpRequest' },
    body: JSON.stringify({ template, stage }),
  });
  const body = await response.json().catch(() => null) as TemplatePreflightResult | { error?: string } | null;
  if (!response.ok) throw new Error((body && 'error' in body && body.error) || 'Could not validate this ILR template.');
  return body as TemplatePreflightResult;
}

export type ProgrammeSettings = {
  revision: number; component: string; titles: Record<string, string>; warnings: string[];
  mapping: { standard_code: string; organisation: string; registration: string };
};

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);
const stringField = (value: unknown) => typeof value === 'string' ? value : '';

export async function programmeSettings(id: string, year: string, change?: { component: string; revision: number }, signal?: AbortSignal): Promise<ProgrammeSettings> {
  const url = programmeTemplateUrl(id, year) + '&settings=1';
  const data = change ? await writeProgrammeIlrTemplate<unknown>(url, 'PUT', change.revision, { component: change.component })
    : await readLearnerJson<unknown>(url, { signal });
  // Older servers return the template history here, also with HTTP 200.
  // Never treat that response as a new, editable revision.
  if (!isRecord(data) || typeof data.revision !== 'number' || !Number.isSafeInteger(data.revision)
      || data.revision < 0 || !('component' in data) || (data.component !== null && typeof data.component !== 'string')) {
    throw new Error('The server did not return ILR settings for this programme. Please retry or contact your administrator.');
  }
  const mapping = isRecord(data.mapping) ? data.mapping : {};
  const component = stringField(data.component);
  const titles = isRecord(data.titles) ? data.titles : {};
  return {
    revision: data.revision, component,
    mapping: { standard_code: stringField(mapping.standard_code), organisation: stringField(mapping.organisation),
      registration: stringField(mapping.registration) },
    titles: { ZPROG001: stringField(titles.ZPROG001), [component]: stringField(titles[component]) },
    warnings: Array.isArray(data.warnings) ? data.warnings.filter((item): item is string => typeof item === 'string') : [],
  };
}
