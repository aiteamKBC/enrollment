import type { KsbAssessment } from '@/pages/users/types';
import { screenModule, screeningRuleFromImpact, type BoundModule, type ModuleImpact } from '../skills-radar/moduleImpact';

export interface AcademicModule { id: string; name: string; weeks: number; revisionIds?: string[] }
export interface Offering {
  id: string; programmeId: string; moduleId: string; cohortId: string; cohortName: string;
  academicModuleId?: string | null;
  requiredModuleId?: string | null;
  equivalence?: 'verified' | 'unverified';
  relevanceBasis?: string;
  revisionId?: string;
  cohortStart?: string;
  groupId?: string; groupName?: string; start: string; end: string; home: boolean; extendsWindow: boolean;
}
export interface YourModulesData {
  status: 'ready' | 'unavailable'; message?: string; version?: number;
  selectedProgramme?: string; programmeId?: string; programmeName?: string;
  homeCohort?: { id: string; name: string; start: string; end: string };
  evaluatedOn?: string; requiresModuleSelection?: boolean; modules: AcademicModule[]; offerings?: Offering[];
  curriculumContext?: 'assigned' | 'existing_membership' | 'common' | 'reference';
  alternativeModules?: AcademicModule[];
  proposalContext?: ProposalContext;
  submittedProposal?: YourModulesProposal;
  proposalStatus?: 'under_review' | 'approved';
  trainingPlanStatus?: 'awaiting_assessment' | 'approved';
}
export type Result = 'potential' | 'none' | 'unavailable';

export interface ProposalContext {
  contextKey: string;
  screening: Record<string, Result>;
  excludedModuleIds: string[];
  fixedModuleIds: string[];
  selectableModuleIds: string[];
  scheduleReady: boolean;
  selectionKnown: boolean;
}
export interface ProposedModuleChoice { moduleId: string; deliveryId: string }
export interface YourModulesProposal {
  contextKey: string;
  selections: ProposedModuleChoice[];
  complete: boolean;
}

export const requiredModule = (item: Offering) => item.requiredModuleId !== undefined
  ? item.requiredModuleId : item.academicModuleId !== undefined ? item.academicModuleId : item.moduleId;

/** Both schedules include their end date. A calendar-month anniversary is exclusive. */
export function deliveryOverlap(first: Offering, second: Offering) {
  const start = first.start > second.start ? first.start : second.start;
  const end = first.end < second.end ? first.end : second.end;
  if (end < start) return null;
  const from = new Date(`${start}T00:00:00Z`);
  const target = new Date(Date.UTC(from.getUTCFullYear(), from.getUTCMonth() + 2, 1));
  const lastDay = new Date(Date.UTC(target.getUTCFullYear(), target.getUTCMonth() + 1, 0)).getUTCDate();
  target.setUTCDate(Math.min(from.getUTCDate(), lastDay));
  const days = (Date.parse(`${end}T00:00:00Z`) - from.getTime()) / 86400000 + 1;
  return { start, end, days, allowed: Date.parse(`${end}T00:00:00Z`) < target.getTime() };
}

export function nextDeliveryOptions(data: YourModulesData, context: ProposalContext,
  selections: ProposedModuleChoice[]): Offering[] {
  const used = new Set(selections.map(item => item.moduleId));
  const byId = new Map((data.offerings ?? []).map(item => [item.id, item]));
  const fixed = (data.offerings ?? []).filter(item => item.home && context.fixedModuleIds.includes(item.moduleId));
  const prior = [...fixed, ...selections.flatMap(item => byId.get(item.deliveryId) ? [byId.get(item.deliveryId)!] : [])];
  const after = prior.reduce((latest, item) => item.start > latest ? item.start : latest, '');
  const home = data.homeCohort;
  return (data.offerings ?? []).filter(item => {
    const academicId = requiredModule(item);
    return Boolean(academicId && context.selectableModuleIds.includes(academicId) &&
      !used.has(academicId) && item.programmeId === data.programmeId &&
      item.start >= after && item.start >= (data.evaluatedOn ?? londonToday()) &&
      prior.every(previous => deliveryOverlap(item, previous)?.allowed !== false) &&
      (item.home || Boolean(home && item.start >= home.start && item.start <= home.end)));
  }).sort((a, b) => a.start.localeCompare(b.start) || a.end.localeCompare(b.end) || a.id.localeCompare(b.id));
}

/** An earlier choice can invalidate later ones; retain only the valid prefix. */
export function reconcileProposal(data: YourModulesData, context: ProposalContext,
  previous?: YourModulesProposal): YourModulesProposal {
  const selections: ProposedModuleChoice[] = [];
  if (previous?.contextKey === context.contextKey) for (const choice of previous.selections) {
    if (!nextDeliveryOptions(data, context, selections).some(option =>
      option.id === choice.deliveryId && requiredModule(option) === choice.moduleId)) break;
    selections.push(choice);
  }
  return { contextKey: context.contextKey, selections,
    complete: context.scheduleReady && context.selectionKnown && selections.length === context.selectableModuleIds.length };
}

/** Reuse Skills Radar's verified home-module binding, saved answers and calculator.
 * Module identity survives revision changes. Never infer it from a title or
 * require equality with an older wizard publication's revision list.
 */
export function moduleResults(data: YourModulesData, impact: ModuleImpact | null | undefined, bound: BoundModule[]) {
  const matches = new Map<string, BoundModule[]>();
  const answers = Object.fromEntries(Object.entries(impact?.savedLevels ?? {}).map(([id, level]) =>
    [id, { ksbId: id, level, evidenceFiles: [], actionPlan: null }])) as Record<string, KsbAssessment>;
  const rule = screeningRuleFromImpact(impact ?? null);
  const byCode = new Map<string, string>();
  const ambiguous = new Set<string>();
  for (const module of bound) for (const question of module.questions) for (const code of question.codes) {
    if (byCode.has(code) && byCode.get(code) !== question.id) ambiguous.add(code);
    else byCode.set(code, question.id);
  }
  for (const code of ambiguous) byCode.delete(code);
  for (const module of data.modules) matches.set(module.id, impact?.status === 'ready' && impact.programmeId === data.selectedProgramme
    ? bound.filter(item => item.impact?.catalogueModuleId === module.id) : []);
  const results = new Map<string, Result>();
  for (const module of data.modules) {
    const records = matches.get(module.id) ?? [];
    const record = records.length === 1 ? records[0].impact : undefined;
    results.set(module.id, impact?.savedLevels == null ? 'unavailable' : screenModule(record, answers, byCode, rule).status);
  }
  // PCP elective/pathway scope comes from the existing saved Skills Radar
  // module selection. Never substitute every optional module when it is absent.
  const selectionKnown = !data.requiresModuleSelection || Boolean(impact?.status === 'ready' &&
    impact.programmeId === data.selectedProgramme && bound.length && bound.length === impact.modules.length &&
    impact.modules.every(module => bound.some(item => item.id === module.id)) &&
    bound.every(item => data.modules.filter(module => item.impact?.catalogueModuleId === module.id).length === 1));
  return { results, selectionKnown, modules: data.requiresModuleSelection
    ? data.modules.filter(module => (matches.get(module.id)?.length ?? 0) > 0) : data.modules };
}

export function permittedOfferings(data: YourModulesData, moduleId: string, allowAlternatives: boolean): Offering[] {
  const home = data.homeCohort;
  if (!home) return [];
  return (data.offerings ?? []).filter(offering => offering.moduleId === moduleId &&
    offering.programmeId === data.programmeId && (offering.cohortId === home.id ||
      (allowAlternatives && offering.start >= home.start && offering.start <= home.end &&
        offering.start >= (data.evaluatedOn ?? londonToday()))));
}

export function londonToday() {
  const parts = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/London', year: 'numeric', month: '2-digit', day: '2-digit' })
    .formatToParts(new Date());
  const part = (type: string) => parts.find(item => item.type === type)?.value;
  return `${part('year')}-${part('month')}-${part('day')}`;
}

export function dateLabel(iso: string) {
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' });
}
