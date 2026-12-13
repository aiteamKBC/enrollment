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
