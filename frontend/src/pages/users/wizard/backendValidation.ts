import type { WizardDraft } from '../types';
import type { WizardLayout } from './layout/types';
import { BUILTIN_ITEMS } from './layout/registry';
import { itemLabel, visibleSteps } from './layout/resolve';
import { FieldValidationError } from '@/api/fieldValidation';

function valueAt(draft: WizardDraft, path: string): unknown {
  return path.split('.').reduce<unknown>((value, key) => value && typeof value === 'object'
    ? (value as Record<string, unknown>)[key] : undefined, draft);
}

export interface ServerFieldEntry { key: string; entry: string; stepIndex: number | null; path: string | null; snapshot: string | null }

function answerPath(key: string): string | undefined {
  if (key === 'ild.dob' || key === 'pd.dob') return 'personalDetails.dob';
  if (key === 'ild.currentPostcode') return 'personalDetails.currentPostcode';
  const special: Record<string, string> = {
    'ild.title': 'personalDetails.title',
    'ild.telephone': 'personalDetails.phone',
    'ild.email': 'personalDetails.email',
    'ild.postcodePrior': 'ilrDetails.postcodePriorToEnrolment',
    'ild.ni': 'ilrDetails.niNumber',
    'ild.disability': 'ilrDetails.longTermDisability',
    'ild.healthConditions': 'ilrDetails.healthConditionCodes',
    'ild.primaryHealth': 'ilrDetails.primaryHealthConditionCode',
    'ild.workingHours': 'ilrDetails.workingHoursPerWeek',
  };
  if (special[key]) return special[key];
  const parts = /^(pd|ild|cv)\.(.+)$/.exec(key);
  if (!parts || parts[2].includes('.')) return undefined;
  return `${{ pd: 'personalDetails', ild: 'ilrDetails', cv: 'cvJob' }[parts[1] as 'pd' | 'ild' | 'cv']}.${parts[2]}`;
}

function validationLabel(key: string, fallback: string): string {
  if (key === 'ild.email') return 'Email';
  if (key === 'ild.telephone') return 'Telephone number';
  if (key === 'pd.dob') return 'Date of Birth';
  if (key === 'ild.dob') return 'Date of birth';
  if (key === 'ild.employmentStatus') return 'Employment status';
  return fallback;
}

/** Match server keys to the published field label and capture its submitted value. */
export function serverFieldEntries(error: unknown, draft: WizardDraft, layout: WizardLayout): ServerFieldEntry[] {
  if (!(error instanceof FieldValidationError)) return [];
  const items = visibleSteps(layout).flatMap((step, stepIndex) => step.items.map((item) => ({ item, stepIndex })));
  return Object.entries(error.fields).map(([key, messages]) => {
    const supplied = key.replace(/^(draft|answers)\./, '');
    const normalized = supplied.startsWith('pd.') ? `personalDetails.${supplied.slice(3)}` : supplied;
    let located = items.find(({ item: candidate }) => {
      const def = candidate.builtin ? BUILTIN_ITEMS[candidate.key] : undefined;
      return [candidate.key, itemLabel(candidate), def?.label, def?.path, answerPath(candidate.key), candidate.builtin ? undefined : `custom.${candidate.key}`]
        .some((alias) => alias?.toLowerCase() === normalized.toLowerCase());
    });
    const recordLabels: Record<string, string> = { firstName: 'Given names', lastName: 'Family name', email: 'Email',
      country: 'Country of residence', addressLine1: 'Address line 1', addressLine2: 'Current address line 2',
      addressLine3: 'Address line 3', addressLine4: 'Current address line 4' };
    const recordKey = normalized.startsWith('personalDetails.') ? normalized.slice('personalDetails.'.length) : '';
    if (!located && recordLabels[recordKey]) located = items.find(({ item }) => item.key === 'ild.record');
    const item = located?.item;
    const label = item?.key === 'ild.record' ? recordLabels[recordKey] : item ? validationLabel(item.key, itemLabel(item)) : key;
    const path = item?.key === 'ild.record' ? normalized : item?.builtin ? BUILTIN_ITEMS[item.key]?.path ?? answerPath(item.key) ?? normalized : item ? `custom.${item.key}` : normalized;
    const value = valueAt(draft, path);
    const message = Array.isArray(messages) ? messages.join(' ') : messages;
    return { key, entry: `${label} — ${message}`, stepIndex: located?.stepIndex ?? null, path: value === undefined ? null : path,
      snapshot: value === undefined ? null : JSON.stringify(value) };
  });
}

export function activeServerEntries(entries: ServerFieldEntry[], draft: WizardDraft, stepIndex?: number): string[] {
  return entries.filter(({ path, snapshot, stepIndex: owner }) => (stepIndex === undefined || owner === null || owner === stepIndex)
      && (!path || JSON.stringify(valueAt(draft, path)) === snapshot))
    .map(({ entry }) => entry);
}
