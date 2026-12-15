import type { ContractAnswers, ContractDraft, ContractProgress, FieldDefinition, FieldSource } from './types';

// Runtime input behaviour only; published formLayout, wording and hashes are immutable.
export const ordinaryFields = new Set(['organisation.address_1','organisation.address_2','organisation.city',
  'organisation.county','organisation.postcode','organisation.size','organisation.levy_status',
  'representative.phone','representative.position','learner.phone']);
export const phoneFields = new Set(['representative.phone','learner.phone','line_manager.phone']);
export const levyStatuses = ['Levy','Non levy'];
export const populatedSource = (source?: FieldSource) => Boolean(source && source.value !== null && source.value !== undefined && source.value !== '');
export const inlineCorrection = (field: FieldDefinition, source?: FieldSource) =>
  ordinaryFields.has(`${field.section}.${field.key}`) && populatedSource(source);

export function levyChoice(value: unknown): string {
  const status=String(value ?? '').trim().toLowerCase();
  if (['levy','yes','true','levy paying','levy payer'].includes(status)) return 'Levy';
  if (['non levy','non-levy','no','false','non levy paying','non-levy paying'].includes(status)) return 'Non levy';
  return String(value ?? '');
}

export function proposedAnswers(draft: ContractDraft | null, answers: ContractAnswers, progress: ContractProgress): ContractAnswers {
  const next=structuredClone(answers);
  if (!draft) return next;
  for (const path of ordinaryFields) {
    const pending=draft.corrections.find(item=>item.field===path && ['pending','approved','stale'].includes(item.status));
    const proposed=progress.correctionDrafts[path]?.proposed ?? pending?.proposed;
    if (proposed===undefined) continue;
    const [group,key]=path.split('.');
    (next[group] ||= {})[key]=path==='organisation.size' && proposed!=='' ? Number(proposed) : proposed;
  }
  return next;
}

export function fieldError(field: FieldDefinition, value: unknown, required=false): string | undefined {
  const path=`${field.section}.${field.key}`;
  if (value===null || value===undefined || typeof value==='string' && !value.trim())
    return required ? 'Please complete this field.' : undefined;
  if (field.kind==='bool' && required && value!==true && path!=='functional_skills.opt_in') return 'Please confirm this statement.';
  if (path==='functional_skills.opt_in' && typeof value!=='boolean') return 'Choose Yes or No.';
  if (field.kind==='integer' && (!Number.isInteger(value) || Number(value)<(path==='organisation.size'?1:0)))
    return path==='organisation.size' ? 'Enter a whole number greater than zero.' : 'Enter a whole number of zero or more.';
  if (path==='organisation.levy_status' && !levyStatuses.includes(levyChoice(value))) return 'Select Levy or Non levy.';
  if (path==='organisation.company_registration_number' && !/^(?=.*[0-9])[A-Za-z0-9]{8}$/.test(String(value).trim()))
    return 'Enter an 8-character company registration number, or leave it blank.';
  if (field.kind==='email' && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(String(value))) return 'Enter a valid email address.';
  if (phoneFields.has(path) || field.kind==='phone') {
    const parts=String(value).trim().split(/\s*(?:ext\.?|x)\s*/i),digits=parts[0].replace(/\D/g,'').length;
    if (!/^\+?[0-9 ()/.\-]+$/.test(parts[0]) || digits<7 || digits>15 || parts.length>2 || parts.length===2 && !/^\d{1,6}$/.test(parts[1]))
      return 'Enter a valid phone number, including the area or country code.';
  }
  if (field.kind==='date' && (!/^\d{4}-\d{2}-\d{2}$/.test(String(value)) || Number.isNaN(Date.parse(String(value))) || new Date(String(value)).toISOString().slice(0,10)!==String(value))) return 'Enter a valid date.';
  if (['select','radio'].includes(field.kind) && field.options?.length && !field.options.some(option=>option.value===value)) return 'Choose one of the available options.';
  return undefined;
}
