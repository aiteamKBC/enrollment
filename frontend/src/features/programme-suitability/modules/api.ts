import { request } from '../api';
import { createCachedResource, invalidateCachedResource } from '@/api/cachedRequest';
import type { LearnerKind } from '@/api/extendedIlr';
import type { ModulesConfiguration, ModulesState, ProgrammeModuleSelection, ModuleSelectionCommit, CohortPathwayDraft } from './configuration';

const base = '/enrolment_api/programme-suitability';
const modules = createCachedResource<ModulesState>('programme-modules', key => request<ModulesState>(`${base}/${key}/modules/`));
export const getModules = (kind: LearnerKind, id: string, revalidate = false) => modules.read(`${kind}/${id}`, { revalidate });
export const saveModuleSelection = async (kind: LearnerKind, id: string, selection: ProgrammeModuleSelection, expectedRevision: number) => {
  const saved = await request<ModuleSelectionCommit>(`${base}/${kind}/${id}/modules/`, { ...selection, expectedRevision });
  modules.invalidate(`${kind}/${id}`);
  invalidateCachedResource('skills-radar-module-impact', `${kind}/${id}`);
  return saved;
};
export const getModuleDefaults = () => request<{ configuration: ModulesConfiguration }>(`${base}/modules/defaults/`);
export const getModulesDraft = () => request<{ configuration: ModulesConfiguration | null; baseVersion: number | null; cohortDrafts?: CohortPathwayDraft[] }>(`${base}/modules/draft/`);
export const saveModulesDraft = (configuration: ModulesConfiguration, baseVersion: number | null) =>
  request<{ configuration: ModulesConfiguration; baseVersion: number | null }>(`${base}/modules/draft/`, { configuration, baseVersion });
