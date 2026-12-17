import type { LearnerKind } from '@/api/extendedIlr';
import { prefetchAssessmentSecurity, request } from '../../api';
import type { ProgrammeId } from '../../types';
import type { CatalogueDraft, CatalogueIndex, ImportPreview, LearnerCatalogue } from './types';
import type { ModuleImpact, ScreeningRule } from '../moduleImpact';
import { SCREENING_RULE_CHANGED } from './screeningRefresh';
import { createCachedResource } from '@/api/cachedRequest';

const BASE = '/enrolment_api/skills-radar';
export const getCatalogues = () => request<CatalogueIndex>(`${BASE}/catalogues/`);
export const getCatalogueDraft = () => request<{ configuration: CatalogueDraft | null; baseVersion: number | null }>(`${BASE}/draft/`);
export const saveCatalogueDraft = (configuration: CatalogueDraft, baseVersion: number | null) =>
  request<{ configuration: CatalogueDraft; baseVersion: number | null }>(`${BASE}/draft/`, { configuration, baseVersion });
const learnerCatalogue = createCachedResource<LearnerCatalogue>('skills-radar-catalogue',
  key => request<LearnerCatalogue>(`${BASE}/${key}/`));
export const getLearnerCatalogue = (kind: LearnerKind, id: string, revalidate = false) => learnerCatalogue.read(`${kind}/${id}`, { revalidate });
// Share simultaneous reads only. A later visit/refresh always checks the current
// programme, saved ratings and local pins; there is no polling or result TTL.
const moduleImpact = createCachedResource<ModuleImpact>('skills-radar-module-impact',
  key => request<ModuleImpact>(`${BASE}/${key}/module-impact/`), 0);
export const getModuleImpact = (kind: LearnerKind, id: string) => moduleImpact.read(`${kind}/${id}`);
export interface ScreeningSetting extends ScreeningRule { revision: number; schemaReady: boolean }
export const getScreeningSetting = () => request<ScreeningSetting>(`${BASE}/screening-setting/`);
export const saveScreeningSetting = (rule: ScreeningRule, revision: number) =>
  request<ScreeningSetting>(`${BASE}/screening-setting/`, { ...rule, revision }).then((setting) => {
    window.dispatchEvent(new Event(SCREENING_RULE_CHANGED));
    return setting;
  });
export const csvUrl = (pid: ProgrammeId, template = false) => `${BASE}/catalogues/${pid}/${template ? '?template=1' : ''}`;
export async function uploadCatalogue(pid: ProgrammeId, file: File): Promise<ImportPreview> {
  const body = new FormData(); body.append('file', file, file.name);
  const response = await fetch(`${BASE}/catalogues/${pid}/`, { method: 'POST', credentials: 'include',
    headers: { 'X-CSRFToken': (await prefetchAssessmentSecurity()).csrfToken }, body });
  const text = await response.text();
  let result;
  try { result = JSON.parse(text); } catch { result = null; }
  if (!response.ok) throw Object.assign(new Error(result?.error || `CSV upload failed (${response.status}).`), { errors: result?.errors ?? [] });
  if (!result?.catalogue || !result?.comparison) throw new Error('Invalid CSV preview response. Please retry.');
  return result;
}
