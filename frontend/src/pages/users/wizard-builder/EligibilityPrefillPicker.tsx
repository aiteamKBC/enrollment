import type { EligibilityPrefillCatalogue, EligibilityPrefillType } from '@/api/wizardLayout';
import { BUILTIN_ITEMS, isBuiltinQuestion } from '@/pages/apprenticeship-application/layout/registry';
import { inputClass } from '../components/ui';
import type { CustomFieldType } from '../wizard/layout/types';

export interface PrefillQuestions {
  catalogue: EligibilityPrefillCatalogue | null;
  error: boolean;
  retry: () => void;
}

export function customPrefillType(type: CustomFieldType, options: string[]): EligibilityPrefillType | undefined {
  switch (type) {
    case 'text':
    case 'single_line':
    case 'multi_line':
      return { type: 'text' };
    case 'number':
    case 'date':
    case 'yesno':
      return { type };
    case 'dropdown':
      return { type, options };
    case 'radio':
      if (options.length === 2 && options.includes('Yes') && options.includes('No')) return { type: 'yesno' };
  }
}

export function compatibleSources(catalogue: EligibilityPrefillCatalogue, target: EligibilityPrefillType) {
  return catalogue.sources.filter((source) => source.type === target.type &&
    (target.type !== 'dropdown' || (source.options ?? []).every((value) => target.options?.includes(value))));
}

export function EligibilityPrefillPicker({ questions, target, value, onChange }: {
  questions: PrefillQuestions;
  target: EligibilityPrefillType;
  value?: string;
  onChange: (key: string | undefined) => void;
}) {
  const { catalogue, error, retry } = questions;
  const compatible = catalogue ? compatibleSources(catalogue, target) : [];
  const unavailable = value && !compatible.some((source) => source.key === value);
  return (
    <div>
      <label className="block text-[12px] font-medium text-foreground-600">
        Prefill from Eligibility Form
        <select className={`${inputClass} mt-1`} value={value ?? ''} disabled={!catalogue && !value}
          onChange={(event) => onChange(event.target.value || undefined)}>
          <option value="">No prefill</option>
          {unavailable && <option value={value} disabled>{catalogue ? 'Current link is unavailable' : 'Current link'}</option>}
          {compatible.map((source) => {
            const builtin = BUILTIN_ITEMS[source.key];
            return <option key={source.key} value={source.key}>{source.label || (isBuiltinQuestion(builtin) ? builtin.label : source.key)}</option>;
          })}
        </select>
      </label>
      {error ? (
        <p role="status" className="mt-1 text-[12px] text-foreground-600">
          Eligibility questions could not be loaded.{' '}
          <button type="button" onClick={retry} className="text-primary-700 underline">Retry</button>
        </p>
      ) : !catalogue ? (
        <p role="status" className="mt-1 text-[12px] text-foreground-600">Loading Eligibility Form questions…</p>
      ) : (
        <p className="mt-1 text-[12px] text-foreground-600">
          {unavailable ? 'Choose another question or clear this link before publishing.' : !compatible.length
            ? 'The published Eligibility Form has no compatible questions.' : 'The learner’s saved Eligibility Form answer fills this question when it is unanswered.'}
        </p>
      )}
    </div>
  );
}
