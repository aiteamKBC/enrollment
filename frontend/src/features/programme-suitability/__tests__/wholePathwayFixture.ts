import data from './pcp-rules-defaults.json';
import { isModuleGroup, selectableModules, type ModulesConfiguration, type ProgrammeModule } from '../modules/configuration';

export function wholePathwayFixture(): ModulesConfiguration {
  const value = structuredClone(data) as ModulesConfiguration;
  const pcp = value.programmes.find(p => p.id === 'PCP_L6')!;
  pcp.pathwaySelectionMode = 'whole_pathway';
  pcp.catalogueBindingsVersion = 1;
  pcp.catalogueMatching = 'home_cohort_name';
  const required = (items: ProgrammeModule[]) => items.forEach(item => {
    if (isModuleGroup(item)) required(item.items ?? []);
    else { item.selectable = true; item.isMandatory = true; }
  });
  pcp.pathways.forEach(path => {
    required(path.modules);
    path.allowModuleSelection = false;
    path.requiredOptionalModulesCount = 0;
    path.targetCredits = selectableModules(path.modules).reduce((sum, m) => sum + (m.credits ?? 0), 0);
  });
  return value;
}
