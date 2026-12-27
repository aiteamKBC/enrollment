import type { WizardDraft } from '../types';
import type { IlrFieldPolicy } from '@/api/ilrLearnerRecord';

// These fields come from separate authoritative services and are never written
// by saveIlr. Refreshing them must not turn an untouched wizard into a save.
const derived = new Set(['programmeModules', 'programmeModulesCompletion', 'programmeSuitability', 'inclusion', 'contractOfServices', 'yourModulesProgrammeReviewRequired', 'yourModulesReady', 'wizardStepProgress']);

function stable(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(stable);
  if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value)
    .filter(([, item]) => item !== undefined).sort(([a], [b]) => a.localeCompare(b)).map(([key, item]) => [key, stable(item)]));
  return value;
}

function activeIlrDetails(value: unknown): unknown {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return value;
  return Object.fromEntries(Object.entries(value).filter(([key]) => key !== 'postcodePriorToEnrolment'));
}

/** Learner saves omit protected values; the server restores canonical values
 * before projecting or signing the ILR. */
export function withoutProtectedIlrFields<T extends object>(draft: T, policy?: IlrFieldPolicy): T {
  const result = { ...draft } as Record<string, unknown>;
  for (const section of ['personalDetails', 'ilrDetails', 'custom'] as const) {
    const answers = result[section];
    if (!answers || typeof answers !== 'object' || Array.isArray(answers)) continue;
    result[section] = Object.fromEntries(Object.entries(answers).filter(([name]) =>
      !(section === 'ilrDetails' && name === 'postcodePriorToEnrolment') &&
      !policy?.fields[`${section}.${name}`]?.readOnly));
  }
  return result as T;
}

/** Partial saves carry only changed answer keys within editable ILR sections.
 * Explicit clearing values remain changes and must reach the server. */
export function changedWizardAnswerFields<T extends object>(incoming: T, previous: object): Partial<T> {
  const changed = changedWizardSections(incoming, previous) as Record<string, unknown>;
  const current = incoming as Record<string, unknown>;
  const saved = previous as Record<string, unknown>;
  for (const section of ['personalDetails', 'ilrDetails', 'custom']) {
    if (!(section in changed)) continue;
    const answers = current[section];
    const baseline = saved[section];
    if (!answers || typeof answers !== 'object' || Array.isArray(answers)) continue;
    const prior = baseline && typeof baseline === 'object' && !Array.isArray(baseline)
      ? baseline as Record<string, unknown> : {};
    const fields = Object.fromEntries(Object.entries(answers).filter(([key, value]) =>
      JSON.stringify(stable(value)) !== JSON.stringify(stable(prior[key]))));
    if (Object.keys(fields).length) changed[section] = fields;
    else delete changed[section];
  }
  return changed as Partial<T>;
}

export function samePersistedWizardDraft(a: WizardDraft, b: WizardDraft, lockedIlr = false): boolean {
  const snapshot = (draft: WizardDraft) => {
    const result = Object.fromEntries(Object.entries(draft).filter(([key]) =>
      !derived.has(key) && !(lockedIlr && (key === 'personalDetails' || key === 'ilrDetails'))));
    if (draft.ilrDetails && !lockedIlr) result.ilrDetails = activeIlrDetails(draft.ilrDetails);
    if (draft.skillsRadar) {
      // Catalogue metadata is refreshed by the service, not edited by learners.
      // The current token is still sent when saving real answers/checkpoints.
      result.skillsRadar = Object.fromEntries(Object.entries(draft.skillsRadar).filter(([key]) =>
        !['programmeKsbIds', 'configurationError', 'catalogueToken'].includes(key)));
    }
    return result;
  };
  return JSON.stringify(stable(snapshot(a))) === JSON.stringify(stable(snapshot(b)));
}

export function sameIlrAnswers(a: WizardDraft['ilr'], b: WizardDraft['ilr']): boolean {
  return JSON.stringify(stable(a)) === JSON.stringify(stable(b));
}

/** Whole changed sections, including explicit blanks; omitted sections stay stored. */
export function changedWizardSections<T extends object>(incoming: T, previous: object): Partial<T> {
  const saved = previous as Record<string, unknown>;
  const comparable = (key: string, value: unknown) => {
    if (key === 'ilrDetails') return activeIlrDetails(value);
    if (key === 'skillsRadar' && value && typeof value === 'object') return Object.fromEntries(
      Object.entries(value).filter(([name]) => !['programmeKsbIds', 'configurationError', 'catalogueToken'].includes(name)));
    if (key === 'plr' && value && typeof value === 'object') {
      const plr = value as WizardDraft['plr'];
      return { ...plr, records: plr.records?.filter(record => record.recordType !== 'Imported') };
    }
    return value;
  };
  return Object.fromEntries(Object.entries(incoming).filter(([key, value]) =>
    JSON.stringify(stable(comparable(key, value))) !== JSON.stringify(stable(comparable(key, saved[key]))))) as Partial<T>;
}
