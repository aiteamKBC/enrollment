import { useState } from 'react';
import { itemLabel } from '@/pages/apprenticeship-application/layout/resolve';
import { conditionMatches, conditionRules, MAX_CONDITION_RULES, ruleValues, validConditionRule } from '@/pages/apprenticeship-application/layout/conditions';
import type { EligibilityCondition, EligibilityConditionRule, EligibilityItem, EligibilityLayout, EligibilitySection } from '@/pages/apprenticeship-application/layout/types';
import { inputClass } from '../components/ui';

type Source = { item: EligibilityItem; section: EligibilitySection; answers: readonly string[]; kind: 'choice' | 'number' | 'date' };
type Rules = { mode: 'all' | 'any'; rules: EligibilityConditionRule[] };

const emptyRule = (): EligibilityConditionRule => ({ field: '', operator: 'is', value: '' });
const choiceLabel = (source: Source, answer: string) => source.item.type === 'yesno'
  ? source.item.optionLabels?.[answer as 'Yes' | 'No'] ?? answer : answer;

export function ConditionEditor({ layout, sources, value, onChange, subject = 'question' }: {
  layout: EligibilityLayout;
  sources: Source[];
  value: EligibilityCondition;
  onChange: (condition: EligibilityCondition) => void;
  subject?: 'question' | 'description' | 'heading' | 'information card';
}) {
  const current = conditionRules(value);
  const [search, setSearch] = useState<Record<number, string>>({});
  const [open, setOpen] = useState<number | null>(null);
  const [preview, setPreview] = useState<Record<string, string>>({});
  const setRules = (patch: Rules) => onChange(patch);
  const update = (index: number, next: EligibilityConditionRule) => setRules({
    ...current, rules: current.rules.map((rule, position) => position === index ? next : rule),
  });
  const sourceOf = (field: string) => sources.find(source => source.item.key === field);
  const valid = current.rules.length > 0 && current.rules.every(rule => {
    const source = sourceOf(rule.field);
    return source && validConditionRule(rule, source.kind, source.answers);
  });
  const visible = valid && conditionMatches(current, field => preview[field] ?? '');
  const summary = valid ? current.rules.map(rule => {
    const source = sourceOf(rule.field)!;
    const comparison = rule.operator === 'is_one_of' ? 'is one of' : rule.operator === 'is' ? 'is' : rule.operator === 'is_not' ? 'is not'
      : source.kind === 'date' ? (rule.operator === 'greater_than' ? 'is after' : 'is before')
        : (rule.operator === 'greater_than' ? 'is greater than' : 'is less than');
    return `${itemLabel(layout, source.item)} ${comparison} ${ruleValues(rule).map(answer => choiceLabel(source, answer)).join(', ')}`;
  }).join(current.mode === 'all' ? ' AND ' : ' OR ') : '';

  return <div className="mt-3 space-y-3">
    <div className="flex flex-wrap items-center gap-2 text-[12px]">
      <span className="font-medium text-foreground-700">Show when</span>
      <select aria-label="Match display rules" className={`${inputClass} w-auto py-1.5`} value={current.mode}
        onChange={event => setRules({ ...current, mode: event.target.value as Rules['mode'] })}>
        <option value="all">All rules match</option>
        <option value="any">Any rule matches</option>
      </select>
    </div>
    {current.rules.map((rule, index) => {
      const source = sourceOf(rule.field);
      const query = (search[index] ?? '').trim().toLowerCase();
      const grouped = layout.sections.map(section => ({
        section, items: sources.filter(entry => entry.section.slug === section.slug
          && (!query || `${section.title} ${itemLabel(layout, entry.item)}`.toLowerCase().includes(query))),
      })).filter(group => group.items.length);
      return <div key={index} className="rounded-lg border border-foreground-100 bg-white p-3">
        <div className="flex items-center justify-between gap-2">
          <span className="text-[12px] font-medium text-foreground-700">Rule {index + 1}</span>
          <button type="button" className="text-[11px] text-primary-700 hover:underline" aria-label={`Remove rule ${index + 1}`}
            onClick={() => setRules({ ...current, rules: current.rules.filter((_, position) => position !== index) })}>Remove rule</button>
        </div>
        <div className="relative mt-2">
          <button type="button" className={`${inputClass} flex w-full items-center justify-between text-left`}
            aria-expanded={open === index} aria-label={`Choose source question for rule ${index + 1}`}
            onClick={() => setOpen(open === index ? null : index)}>
            {source ? `${source.section.title} › ${itemLabel(layout, source.item)}` : 'Choose an earlier question'}
            <span aria-hidden="true">⌄</span>
          </button>
          {open === index && <div className="absolute z-20 mt-1 w-full rounded-lg border border-foreground-200 bg-white p-2 shadow-lg">
            <input type="search" className={`${inputClass} w-full`} aria-label="Search earlier questions" placeholder="Search questions"
              value={search[index] ?? ''} onChange={event => setSearch(previous => ({ ...previous, [index]: event.target.value }))} />
            <div className="mt-1 max-h-44 overflow-y-auto">
              {grouped.map(group => <div key={group.section.slug}>
                <p className="px-2 pt-2 text-[11px] font-semibold text-foreground-500">{group.section.title}</p>
                {group.items.map(entry => <button type="button" key={entry.item.key}
                  className="block w-full rounded px-2 py-1 text-left text-[12px] hover:bg-primary-50"
                  onClick={() => { update(index, { field: entry.item.key, operator: entry.kind === 'choice' ? 'is' : 'greater_than', value: '' }); setOpen(null); }}>
                  {itemLabel(layout, entry.item)}
                </button>)}
              </div>)}
              {!grouped.length && <p className="p-2 text-[12px] text-foreground-500">No matching earlier questions.</p>}
            </div>
          </div>}
        </div>
        {source && <div className="mt-2 grid gap-2 sm:grid-cols-2">
          <select className={`${inputClass} self-start`} aria-label={`Comparison for rule ${index + 1}`} value={rule.operator}
            onChange={event => {
              const operator = event.target.value as EligibilityConditionRule['operator'];
              const values = ruleValues(rule);
              update(index, operator === 'is_one_of' ? { field: rule.field, operator, values }
                : { field: rule.field, operator, value: values[0] ?? '' });
            }}>
            {source.kind === 'choice' ? <><option value="is">is</option><option value="is_not">is not</option><option value="is_one_of">is one of</option></>
              : <><option value="greater_than">after / greater than</option><option value="less_than">before / less than</option></>}
          </select>
          {rule.operator === 'is_one_of' && source.kind === 'choice' ? (
            <fieldset aria-label={`Answers for rule ${index + 1}`} className="min-w-0 rounded-lg border border-foreground-200 px-3 pb-2">
              <legend className="px-1 text-[12px] font-medium text-foreground-700">Answers</legend>
              <div className="max-h-40 space-y-1 overflow-y-auto">
                {[...new Set([...source.answers, ...rule.values])].map(answer => (
                  <label key={answer} className="flex cursor-pointer items-start gap-2 rounded px-1 py-1 text-[12px] text-foreground-700 hover:bg-primary-50">
                    <input type="checkbox" className="mt-0.5 accent-primary-500" checked={rule.values.includes(answer)}
                      onChange={event => update(index, { ...rule, values: event.target.checked
                        ? [...rule.values, answer] : rule.values.filter(value => value !== answer) })} />
                    <span>{choiceLabel(source, answer)}{source.answers.includes(answer) ? '' : ' (unavailable)'}</span>
                  </label>
                ))}
              </div>
            </fieldset>
          ) : source.kind === 'choice' ? <select className={inputClass} aria-label={`Answer for rule ${index + 1}`} value={ruleValues(rule)[0] ?? ''}
            onChange={event => update(index, { field: rule.field, operator: rule.operator === 'is_not' ? 'is_not' : 'is', value: event.target.value })}>
            <option value="">Select an answer</option>
            {source.answers.map(answer => <option key={answer} value={answer}>{choiceLabel(source, answer)}</option>)}
          </select> : <input className={inputClass} aria-label={`Value for rule ${index + 1}`}
            type={source.kind === 'date' ? 'date' : 'number'} value={ruleValues(rule)[0] ?? ''}
            onChange={event => update(index, { field: rule.field, operator: rule.operator === 'less_than' ? 'less_than' : 'greater_than', value: event.target.value })} />}
        </div>}
      </div>;
    })}
    {current.rules.length < MAX_CONDITION_RULES && <button type="button" className="text-[12px] font-medium text-primary-700 hover:underline"
      onClick={() => setRules({ ...current, rules: [...current.rules, emptyRule()] })}>+ Add rule</button>}
    <p className="text-[11px] text-foreground-500">{summary
      ? `This ${subject} appears when ${summary}.`
      : current.rules.length ? `Complete every rule to preview when this ${subject} appears.` : `Add a rule to choose when this ${subject} appears.`}</p>
    {valid && <div className="rounded-lg border border-primary-100 bg-primary-50/40 p-3 text-[12px]">
      <p className="font-medium text-foreground-700">Try example answers</p>
      {Array.from(new Set(current.rules.map(rule => rule.field))).map(field => {
        const source = sourceOf(field)!;
        return <label key={field} className="mt-2 block text-foreground-600">{itemLabel(layout, source.item)}
          {source.kind === 'choice' ? <select className={`${inputClass} mt-1 w-full`} value={preview[field] ?? ''}
            onChange={event => setPreview(previous => ({ ...previous, [field]: event.target.value }))}>
            <option value="">Choose a sample answer</option>
            {source.answers.map(answer => <option key={answer} value={answer}>{choiceLabel(source, answer)}</option>)}
          </select> : <input className={`${inputClass} mt-1 w-full`} type={source.kind === 'date' ? 'date' : 'number'}
            value={preview[field] ?? ''} onChange={event => setPreview(previous => ({ ...previous, [field]: event.target.value }))} />}
        </label>;
      })}
      <p className="mt-2 font-medium">With these answers: {visible ? 'Shown' : 'Hidden'}</p>
    </div>}
  </div>;
}

