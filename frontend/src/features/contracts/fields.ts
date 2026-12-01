import catalogue from './catalogue.generated.json';
import type { ContractAnswers, FieldDefinition, FieldSource } from './types';
import { configuredFields, defaultFormLayout, displayKinds, fieldApplies, sectionKeys } from './formLayout';
import type { FormSection } from './formLayout';

export const definitions = catalogue as FieldDefinition[];
export const steps = [
  { title: 'Employer & organisation', short: 'Employer', description: 'Confirm who is entering the agreement and the employing organisation.' },
  { title: 'Learner details', short: 'Learner', description: 'Check the details of the learner covered by this draft.' },
  { title: 'Programme & Funding', short: 'Programme', description: 'Review the indicative programme details and funding arrangement.' },
  { title: 'Line Manager & preferences', short: 'Manager', description: 'Nominate the person who will support this learner.' },
  { title: 'Declarations & terms', short: 'Terms', description: 'Review declarations and the approved legal text when available.' },
  { title: 'Review & signature', short: 'Review', description: 'Check the complete draft. Signing is unavailable in this phase.' },
] as const;

export function stepFor(field: FieldDefinition): number {
  if (field.section === 'representative' && field.key === 'authority_declared') return 4;
  if (field.section === 'representative' || field.section === 'organisation') return 0;
  if (field.section === 'learner') return 1;
  if (field.section === 'programme' || field.section === 'funding') return 2;
  if (field.section === 'line_manager' || field.section === 'functional_skills') return 3;
  return 4;
}

export function fieldsForStep(step: number, layout: FormSection[] = defaultFormLayout): FieldDefinition[] {
  return configuredFields(step, layout);
}

export const labels: Record<string, string> = {
  'representative.name': 'Full name', 'representative.email': 'Work email',
  'representative.phone': 'Phone', 'representative.position': 'Position',
  'representative.authority_declared': 'I am authorised to sign on behalf of the employer',
  'organisation.name': 'Organisation name', 'organisation.address_1': 'Address line 1',
  'organisation.address_2': 'Address line 2', 'organisation.city': 'Town or city',
  'organisation.county': 'County', 'organisation.postcode': 'Postcode',
  'organisation.company_registration_number': 'Company Registration Number, if applicable',
  'organisation.size': 'Number of employees', 'organisation.levy_status': 'Levy status',
  'organisation.agreement_type': 'Agreement type', 'organisation.agreement_expires_at': 'Agreement expiry date',
  'learner.name': 'Full name', 'learner.email': 'Email', 'learner.phone': 'Phone',
  'programme.programme_ref': 'Programme reference', 'programme.title': 'Apprenticeship Programme Name',
  'programme.schedule': 'Published cohort schedule', 'programme.schedule_version': 'Published schedule version',
  'programme.delivery_model': 'Delivery model',
  'programme.planned_start_date': 'Planned Start Date', 'programme.planned_end_date': 'Planned End Date',
  'programme.duration_months': 'Programme Duration', 'programme.total_cost': 'Total Programme Cost',
  'funding.option': 'Funding & Payment',
  'functional_skills.opt_in': 'Include additional Functional Skills',
  'functional_skills.english': 'English', 'functional_skills.maths': 'Maths',
  'functional_skills.preferences': 'Functional Skills preferences',
  'line_manager.same_as_representative': "I am also the learner's Line Manager",
  'line_manager.first_name': 'First name', 'line_manager.surname': 'Surname',
  'line_manager.name': 'Full name', 'line_manager.email': 'Work email',
  'line_manager.phone': 'Phone', 'line_manager.confirmed': 'I confirm this Line Manager nomination',
  'line_manager.change_reviewed': 'Existing manager change reviewed',
  'declarations.employer': 'I confirm the employer declaration',
  'declarations.terms_accepted': 'I accept the approved Terms and Conditions',
  'declarations.terms_version': 'Terms version',
  'declarations.logo_consent': 'Optional: allow use of our company logo in marketing',
};

export function pathOf(field: FieldDefinition): string { return `${field.section}.${field.key}`; }

export function valueOf(answers: ContractAnswers, field: FieldDefinition): ContractAnswers[string][string] {
  return answers[field.section]?.[field.key] ?? null;
}

export function isReadOnlyField(field: FieldDefinition, source?: FieldSource): boolean {
  if (field.mode === 'system') return true;
  return ['representative', 'organisation', 'learner', 'programme'].includes(field.section) && Boolean(source);
}

export function displayValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return 'Not provided';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (typeof value === 'object') {
    const schedule = value as Record<string, unknown>;
    return [schedule.name, schedule.startDate && `Starts ${schedule.startDate}`, schedule.endDate && `Ends ${schedule.endDate}`]
      .filter(Boolean).join(' · ') || 'Schedule details unavailable';
  }
  return String(value);
}

export function programmeDisplayValue(path: string, value: unknown): string {
  if (value === null || value === undefined || value === '') return 'Staff review required';
  if (path === 'programme.planned_start_date' || path === 'programme.planned_end_date') {
    const match = String(value).match(/^(\d{4})-(\d{2})-\d{2}$/);
    const month = match && Number(match[2]);
    return month && month <= 12 ? `${new Intl.DateTimeFormat('en-GB', { month: 'long', timeZone: 'UTC' }).format(new Date(Date.UTC(Number(match![1]), month - 1, 1)))} ${match![1]}` : 'Staff review required';
  }
  if (path === 'programme.duration_months') return `${value} months`;
  if (path === 'programme.total_cost') {
    const amount = Number(value);
    return Number.isFinite(amount) ? new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'GBP' }).format(amount) : 'Staff review required';
  }
  return displayValue(value);
}

export function requiresField(field: FieldDefinition, answers: ContractAnswers): boolean {
  if (!field.required) return false;
  if (field.condition && !fieldApplies({ visible: true, when: field.condition } as import('./formLayout').FormField, answers)) return false;
  if (field.when === 'not_same_as_representative' && answers.line_manager?.same_as_representative === true) return false;
  if (field.section === 'functional_skills' && ['english', 'maths', 'preferences'].includes(field.key)
      && answers.functional_skills?.opt_in !== true) return false;
  return true;
}

export function validationForStep(step: number, answers: ContractAnswers, sectionConfirmations: Record<string, boolean>, legalApproved: boolean, legalVersion?: string | null, layout: FormSection[] = defaultFormLayout): string[] {
  const missing: string[] = [];
  const semanticStep = sectionKeys.indexOf(layout[step]?.key as typeof sectionKeys[number]);
  for (const field of fieldsForStep(step, layout)) {
    const path = pathOf(field);
    if (displayKinds.has(field.kind) || field.condition && !fieldApplies({ visible: true, when: field.condition } as import('./formLayout').FormField, answers)) continue;
    const value = valueOf(answers, field);
    if (requiresField(field, answers) && (value === null || value === undefined || value === '' ||
      (field.kind === 'bool' && value !== true && path !== 'functional_skills.opt_in'))) missing.push(field.label || labels[path]);
  }
  const section = layout[step]?.key;
  if (['employer', 'learner', 'programme'].includes(section) && !sectionConfirmations[section]) missing.push(`Confirm the displayed ${section} information`);
  if (semanticStep === 0 && answers.organisation?.agreement_type === 'multiple') missing.push('Multiple-programme agreements need staff review');
  if (semanticStep === 2) {
    const status = String(answers.organisation?.levy_status || '').trim().toLowerCase();
    const route = answers.funding?.option;
    if (['yes', 'true', 'levy', 'levy paying', 'levy payer'].includes(status) && route === 'non_levy'
      || ['no', 'false', 'non levy', 'non-levy', 'non levy paying', 'non-levy paying'].includes(status) && route === 'levy')
      missing.push('The selected funding route conflicts with the employer levy status');
  }
  if (semanticStep === 3 && answers.functional_skills?.opt_in === true && answers.functional_skills?.english !== true && answers.functional_skills?.maths !== true) {
    missing.push('Choose English or Maths for Functional Skills');
  }
  if (semanticStep === 3) {
    const managerEmail = answers.line_manager?.same_as_representative === true ? answers.representative?.email : answers.line_manager?.email;
    if (managerEmail && String(managerEmail).toLowerCase() === String(answers.learner?.email || '').toLowerCase()) missing.push('The learner cannot be their own Line Manager');
  }
  if (semanticStep === 4 && !legalApproved) missing.push('Approved full Terms and Conditions are not available');
  if (semanticStep === 4 && legalApproved && answers.declarations?.terms_accepted === true
      && legalVersion && answers.declarations?.terms_version !== legalVersion) {
    missing.push('Accept the current Terms and Conditions version');
  }
  return [...new Set(missing)];
}
