import type { EligibilityCondition, EligibilityConditionRule } from './types';

export const MAX_CONDITION_RULES = 5;
export const newCondition = (): EligibilityCondition => ({ mode: 'all', rules: [{ field: '', operator: 'is', value: '' }] });

export function validConditionDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const parsed = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
}

export function conditionRules(condition: EligibilityCondition): { mode: 'all' | 'any'; rules: EligibilityConditionRule[] } {
  if ('rules' in condition) return condition;
  return { mode: 'any', rules: condition.values.map(value => ({ field: condition.field, operator: 'is', value })) };
}

export function ruleValues(rule: EligibilityConditionRule): string[] {
  return rule.operator === 'is_one_of' ? rule.values : rule.value === '' ? [] : [rule.value];
}

export function validConditionRule(rule: EligibilityConditionRule, kind: 'choice' | 'date' | 'number', answers: readonly string[]): boolean {
  if (kind === 'choice') {
    const values = ruleValues(rule);
    return (rule.operator === 'is' || rule.operator === 'is_not' || rule.operator === 'is_one_of')
      && values.length > 0 && values.every(value => answers.includes(value));
  }
  if (rule.operator !== 'greater_than' && rule.operator !== 'less_than') return false;
  return kind === 'date' ? validConditionDate(rule.value) : Boolean(rule.value.trim()) && Number.isFinite(Number(rule.value));
}

export function conditionMatches(condition: EligibilityCondition, answer: (field: string) => unknown): boolean {
  const { mode, rules } = conditionRules(condition);
  if (!rules.length) return false;
  const matches = (rule: EligibilityConditionRule): boolean => {
    const actual = answer(rule.field);
    const value = typeof actual === 'boolean' ? (actual ? 'Yes' : 'No') : String(actual ?? '');
    if (!value) return false;
    if (rule.operator === 'is_one_of') return rule.values.includes(value);
    if (!rule.value) return false;
    if (rule.operator === 'is') return value === rule.value;
    if (rule.operator === 'is_not') return value !== rule.value;
    const asDate = /^\d{4}-\d{2}-\d{2}$/.test(value) && /^\d{4}-\d{2}-\d{2}$/.test(rule.value);
    if (asDate && (!validConditionDate(value) || !validConditionDate(rule.value))) return false;
    const left = asDate ? Date.parse(`${value}T00:00:00Z`) : Number(value);
    const right = asDate ? Date.parse(`${rule.value}T00:00:00Z`) : Number(rule.value);
    if (!Number.isFinite(left) || !Number.isFinite(right)) return false;
    return rule.operator === 'greater_than' ? left > right : left < right;
  };
  return mode === 'all' ? rules.every(matches) : rules.some(matches);
}
