import baseline from './formLayout.generated.json';
import catalogue from './catalogue.generated.json';
import type { FieldDefinition } from './types';

export type FormField = { path: string; label: string; description: string;
  kind: FieldDefinition['kind'] | 'phone' | 'radio' | 'headline' | 'description' | 'divider';
  required: boolean; visible: boolean; includeInPdf?: boolean; saveCheckpoint?: boolean;
  when?: { path: string; equals: string | boolean | number } | null;
  options: { value: string; label: string; description?: string }[] };
export type FormSection = { key: string; title: string; description: string; visible?: boolean; fields: FormField[] };
export const defaultFormLayout = baseline as FormSection[];
export const formLayoutOf = (content?: Record<string, unknown> | null): FormSection[] =>
  Array.isArray(content?.formLayout) ? content.formLayout as FormSection[] : defaultFormLayout;
export const fieldConfig = (layout: FormSection[], path: string): FormField | undefined =>
  layout.flatMap(section => section.fields).find(field => field.path === path);
export const sectionKeys = ['employer', 'learner', 'programme', 'manager', 'declarations'] as const;
export const displayKinds = new Set<FormField['kind']>(['headline', 'description', 'divider']);
export const visibleSections = (layout: FormSection[]): FormSection[] => layout.filter(section => section.visible !== false);
export function fieldApplies(field: FormField, answers: Record<string, Record<string, unknown>>): boolean {
  if (!field.visible) return false;
  if (!field.when) return true;
  const [group, key] = field.when.path.split('.', 2);
  return answers[group]?.[key] === field.when.equals;
}
export function configuredFields(step: number, layout: FormSection[]): FieldDefinition[] {
  const section = layout[step];
  if (!section) return [];
  const native = new Map((catalogue as FieldDefinition[]).map(field => [`${field.section}.${field.key}`, field]));
  return section.fields.filter(item => item.visible).map(item => {
    const known = native.get(item.path);
    return { ...(known || { section: 'custom', key: item.path.split('.')[1], mode: 'editable',
      when: '', sources: [] }), kind: item.kind, required: item.required,
      label: item.label, description: item.description, options: item.options,
      condition: item.when, includeInPdf: item.includeInPdf } as FieldDefinition;
  });
}
