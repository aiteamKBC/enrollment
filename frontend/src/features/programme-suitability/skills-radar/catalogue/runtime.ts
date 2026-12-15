import type { Ksb } from '@/pages/users/types';
import { isModuleGroup, ordered, selectableModules, selectedModuleIds, type ModulesState, type ProgrammeModule } from '../../modules/configuration';
import { allocatePcpQuestions, type PcpRadar } from '../allocation';
import type { RadarCatalogue } from './types';

export const catalogueQuestions = (catalogue: RadarCatalogue): Ksb[] => catalogue.records.map((r) => ({
  id: r.id, codes: [r.code], title: r.description, kind: r.kind, theme: r.kind,
  ...(r.catalogueKsbId ? { catalogueKsbId: r.catalogueKsbId } : {}),
  ...(r.standard ? { standard: r.standard, standardVersion: r.standardVersion } : {}),
}));

function leaves(items: ProgrammeModule[]): ProgrammeModule[] {
  return ordered(items).filter((m) => m.active).flatMap((m) => isModuleGroup(m) ? leaves(m.items ?? []) : [m]);
}

/** Catalogue size and ownership come from the applicable published snapshot. */
export function resolveCatalogueRadar(catalogue: RadarCatalogue | null, state: ModulesState | null | undefined, error = ''): PcpRadar {
  const empty = { modules: [], questions: [] };
  if (!catalogue) return { ...empty, status: error ? 'error' : 'loading', message: error || 'Loading saved Skills Radar catalogue and modules…' };
  try {
    const questions = catalogueQuestions(catalogue);
    if (new Set(questions.map((q) => q.id)).size !== questions.length) throw new Error('The Skills Radar catalogue contains duplicate identifiers.');
    if (state && state.selectedProgramme !== catalogue.programmeId)
      throw new Error('The Skills Radar catalogue does not match the learner\'s confirmed programme.');
    if (catalogue.programmeId === 'PCP_L6' && (!state?.selectionComplete || !state.savedSelection))
      return { ...empty, status: 'waiting', message: 'Complete and save your PCP module selection in Programme Suitability & Modules before answering Skills Radar.' };
    if (error || !state)
      return { status: 'ready', modules: [], questions, message: error || 'Module mapping is not available yet.' };
    if (catalogue.programmeId === 'PCP_L6') {
      if (!questions.length) throw new Error('The Skills Radar catalogue is empty.');
      if (catalogue.source === 'programme_structure') {
        const definition = state.configuration.programmes.find(p => p.id === 'PCP_L6');
        const path = definition?.pathways.find(p => p.id === state.savedSelection!.pathway && p.active);
        if (!path) throw new Error('The selected published pathway is unavailable.');
        const ids = new Set(selectedModuleIds(state.savedSelection, path));
        const modules = selectableModules(path.modules).filter(m => ids.has(m.id)).map(module => {
          const covered = new Set((definition?.cohortCoverage ?? catalogue.coverage)?.[`${path.id}:${module.id}`] ?? []);
          return { id: module.id, title: module.title, sessions: module.sessions,
            questions: questions.filter((_, i) => covered.has(catalogue.records[i].catalogueKsbId ?? '')) };
        });
        const covered = new Set(modules.flatMap(m => m.questions.map(q => q.id)));
        const missing = questions.filter(q => !covered.has(q.id));
        return { status: 'ready', modules, questions, message: missing.length
          ? `${missing.length} required KSBs have no verified coverage in your selected modules. All required questions remain available; admissions must review the mapping.` : '' };
      }
      const modules = allocatePcpQuestions(questions, state, { ksbs: catalogue.records.map((r) => ({
        code: r.code, type: r.kind, full_description: r.description, original_owner_group_by_pathway: r.owners,
      })) }, true);
      return { status: 'ready', message: '', modules, questions };
    }
    const definition = state.configuration.programmes.find((p) => p.id === catalogue.programmeId);
    if (!definition) throw new Error('Published programme modules are unavailable.');
    const modules = leaves(definition.modules).map((m) => ({ id: m.id, title: m.title, sessions: m.sessions, questions: [] as Ksb[] }));
    // An approved snapshot may have no assigned modules. Keep its questions
    // available for assessment without inventing a delivery or screening card.
    if (!modules.length) return { status: 'ready', message: '', modules, questions };
    if (!questions.length) throw new Error('The Skills Radar catalogue is empty.');
    catalogue.records.forEach((r, index) => {
      const keys = Array.isArray(r.moduleKeys) && r.moduleKeys.length ? r.moduleKeys : (r.moduleKey ? [r.moduleKey] : []);
      const targets = modules.filter((m) => keys.includes(m.id));
      targets.forEach((module) => module.questions.push(questions[index]));
    });
    return { status: 'ready', message: '', modules, questions };
  } catch (failure) {
    return { ...empty, status: 'error', message: failure instanceof Error ? failure.message : 'Invalid Skills Radar catalogue.' };
  }
}
