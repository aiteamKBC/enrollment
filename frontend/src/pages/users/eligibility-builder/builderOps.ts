/**
 * Pure edits on an eligibility form layout, for the builder. Each returns a new
 * layout and never mutates its input, so the builder can compare against what
 * was loaded to know whether anything is unpublished.
 */
import { BUILTIN_ITEMS, ITEM_TEXT_SLOTS, isBuiltinQuestion } from '@/pages/apprenticeship-application/layout/registry';
import { answersOf, isLocked, itemLabel } from '@/pages/apprenticeship-application/layout/resolve';
import { conditionRules, ruleValues, validConditionRule } from '@/pages/apprenticeship-application/layout/conditions';
import { resolveInformationTheme, type InformationTheme } from '@/pages/apprenticeship-application/informationThemes';
import {
  isContentType,
  type EligibilityCondition,
  type EligibilityItem,
  type EligibilityLayout,
  type EligibilityQuestionType,
  type EligibilitySection,
} from '@/pages/apprenticeship-application/layout/types';

const mapSections = (layout: EligibilityLayout, fn: (s: EligibilitySection) => EligibilitySection): EligibilityLayout => ({
  ...layout,
  sections: layout.sections.map(fn),
});

const swap = <T,>(list: T[], from: number, to: number): T[] => {
  if (to < 0 || to >= list.length || from === to) return list;
  const next = [...list];
  [next[from], next[to]] = [next[to], next[from]];
  return next;
};

const allItems = (layout: EligibilityLayout) => layout.sections.flatMap((s) => s.items);

export function findItem(layout: EligibilityLayout, key: string): EligibilityItem | undefined {
  return allItems(layout).find((it) => it.key === key);
}

export function moveSection(layout: EligibilityLayout, slug: string, delta: -1 | 1): EligibilityLayout {
  const i = layout.sections.findIndex((s) => s.slug === slug);
  return i === -1 ? layout : { ...layout, sections: swap(layout.sections, i, i + delta) };
}

export function updateSection(layout: EligibilityLayout, slug: string, patch: Partial<EligibilitySection>): EligibilityLayout {
  return mapSections(layout, (s) => (s.slug === slug ? { ...s, ...patch } : s));
}

/** A new, empty section at the end. Its slug is temporary — the server assigns the real one. */
export function addSection(layout: EligibilityLayout, title: string): { layout: EligibilityLayout; slug: string } {
  const slug = `new-section-${Date.now().toString(36)}`;
  const section: EligibilitySection = { slug, title, description: '', builtin: false, hidden: false, items: [] };
  return { layout: { ...layout, sections: [...layout.sections, section] }, slug };
}

/**
 * Move an item one place up or down among the section's shown items — removed
 * items keep their slot but are skipped over, so the arrows always move the
 * item past something the admin can actually see.
 */
export function moveItem(layout: EligibilityLayout, slug: string, key: string, delta: -1 | 1): EligibilityLayout {
  return mapSections(layout, (s) => {
    if (s.slug !== slug) return s;
    const visible = s.items.map((it, i) => ({ it, i })).filter(({ it }) => !it.hidden);
    const pos = visible.findIndex(({ it }) => it.key === key);
    const target = visible[pos + delta];
    if (pos === -1 || !target) return s;
    return { ...s, items: swap(s.items, visible[pos].i, target.i) };
  });
}

export function updateItem(layout: EligibilityLayout, key: string, patch: Partial<EligibilityItem>): EligibilityLayout {
  return mapSections(layout, (s) => ({ ...s, items: s.items.map((it) => (it.key === key ? { ...it, ...patch } : it)) }));
}

export function copyItemEdits(target: EligibilityLayout, source: EligibilityLayout, key: string): EligibilityLayout {
  const item = findItem(source, key);
  if (!item) return target;

  const existing = findItem(target, key);
  if (existing) {
    const withSettings = mapSections(target, (section) => ({
      ...section,
      items: section.items.map((candidate) => candidate.key === key ? { ...item, hidden: candidate.hidden } : candidate),
    }));
    return (ITEM_TEXT_SLOTS[key] ?? []).reduce(
      (layout, slot) => setText(layout, slot.key, source.texts?.[slot.key]), withSettings,
    );
  }

  // Adding a field to a new section also needs that section, without its other items.
  const section = source.sections.find((candidate) => candidate.items.some((entry) => entry.key === key))!;
  if (!target.sections.some((candidate) => candidate.slug === section.slug)) {
    return { ...target, sections: [...target.sections, { ...section, items: [item] }] };
  }
  return mapSections(target, (candidate) => candidate.slug === section.slug
    ? { ...candidate, items: [...candidate.items, item] }
    : candidate);
}

export function itemHasEdits(layout: EligibilityLayout, baseline: EligibilityLayout, item: EligibilityItem): boolean {
  const saved = findItem(baseline, item.key);
  if (!saved) return true;
  return item.required !== saved.required
    || JSON.stringify(item.options) !== JSON.stringify(saved.options)
    || (ITEM_TEXT_SLOTS[item.key] ?? []).some(({ key }) => layout.texts?.[key] !== baseline.texts?.[key]);
}

/** Put an item at the end of another section. Answers are stored by question, so any item may move. */
export function moveItemToSection(layout: EligibilityLayout, key: string, toSlug: string): EligibilityLayout {
  const moving = findItem(layout, key);
  if (!moving) return layout;
  const without = mapSections(layout, (s) => ({ ...s, items: s.items.filter((it) => it.key !== key) }));
  return mapSections(without, (s) => (s.slug === toSlug ? { ...s, items: [...s.items, moving] } : s));
}

/** The builder's working copy of one custom question while it is being added or edited. */
export interface QuestionDraft {
  label: string;
  type: EligibilityQuestionType;
  options: string[];
  optionLabels: { Yes: string; No: string };
  helpText: string;
  body?: string;
  theme?: InformationTheme;
  required: boolean;
  condition: EligibilityCondition | null;
  screeningRule?: { eligibleAnswers: string[] } | null;
}

export function questionDraftFrom(item?: EligibilityItem): QuestionDraft {
  return {
    label: item?.label ?? '',
    type: item?.type ?? 'text',
    options: item?.options ?? [],
    optionLabels: { Yes: item?.optionLabels?.Yes ?? 'Yes', No: item?.optionLabels?.No ?? 'No' },
    helpText: item?.helpText ?? '',
    body: item?.body ?? '',
    theme: resolveInformationTheme(item?.theme),
    required: item?.required ?? false,
    condition: item?.condition ?? null,
    screeningRule: item?.screeningRule ?? null,
  };
}

/** Add a custom question at the end of a section, or update one. A new question's key is temporary until published. */
export function saveCustomQuestion(
  layout: EligibilityLayout,
  slug: string,
  key: string | null,
  draft: QuestionDraft,
): { layout: EligibilityLayout; key: string } {
  const contentOnly = isContentType(draft.type);
  const fields: Partial<EligibilityItem> = {
    label: draft.label,
    type: draft.type,
    options: !contentOnly && draft.type === 'dropdown' ? draft.options : undefined,
    optionLabels: draft.type === 'yesno' ? draft.optionLabels : undefined,
    helpText: !contentOnly ? draft.helpText || undefined : undefined,
    body: draft.type === 'information' ? draft.body?.trim() : undefined,
    theme: draft.type === 'information' ? resolveInformationTheme(draft.theme) : undefined,
    required: contentOnly ? false : draft.required,
    condition: draft.condition,
    screeningRule: !contentOnly ? draft.screeningRule : null,
  };
  if (key) return { layout: updateItem(layout, key, fields), key };
  const newKey = `new_${Date.now().toString(36)}${Math.floor(Math.random() * 1000)}`;
  const item: EligibilityItem = { ...fields, key: newKey, builtin: false, hidden: false };
  return { layout: mapSections(layout, (s) => (s.slug === slug ? { ...s, items: [...s.items, item] } : s)), key: newKey };
}

/**
 * Remove an item from the form. A question never yet published simply goes;
 * a built-in item or a published question is hidden instead, so its column
 * and the answers in it are kept and it can be restored.
 */
export function removeItem(layout: EligibilityLayout, key: string): EligibilityLayout {
  if (findItem(layout, key)?.screeningRule) return layout;
  const unpublished = (it: EligibilityItem) => !it.builtin && !it.column;
  return mapSections(layout, (s) => ({
    ...s,
    items: s.items
      .filter((it) => !(it.key === key && unpublished(it)))
      .map((it) => (it.key === key ? { ...it, hidden: true } : it)),
  }));
}

/** Set the wording of one text slot; `undefined` puts the standard wording back. */
export function setText(layout: EligibilityLayout, key: string, value: string | undefined): EligibilityLayout {
  const texts = { ...(layout.texts ?? {}) };
  if (value === undefined) delete texts[key];
  else texts[key] = value;
  const next: EligibilityLayout = { ...layout };
  if (Object.keys(texts).length) next.texts = texts;
  else delete next.texts;
  return next;
}

/** The built-in question an item is only asked after, if any. */
function followUpOf(item: EligibilityItem): string | undefined {
  const def = item.builtin ? BUILTIN_ITEMS[item.key] : undefined;
  return isBuiltinQuestion(def) ? def.followUpOf?.key : undefined;
}

/** Shown items asked only for some answer to `key`. */
export function dependents(layout: EligibilityLayout, key: string): EligibilityItem[] {
  return allItems(layout).filter((it) => !it.hidden && (it.condition && conditionRules(it.condition).rules.some(rule => rule.field === key) || followUpOf(it) === key));
}

/** Whether `item` is shown only through a chain of conditions reaching `key`. */
function dependsOn(layout: EligibilityLayout, item: EligibilityItem, key: string): boolean {
  const visit = (current: EligibilityItem, seen: Set<string>): boolean => {
    if (!current.condition || seen.has(current.key)) return false;
    const nextSeen = new Set(seen).add(current.key);
    return conditionRules(current.condition).rules.some(rule => rule.field === key
      || Boolean(findItem(layout, rule.field) && visit(findItem(layout, rule.field)!, nextSeen)));
  };
  return visit(item, new Set());
}

/** Every shown question with set answers that a condition could hang off, except `exceptKey` and what depends on it. */
export function conditionSources(layout: EligibilityLayout, exceptKey?: string, newQuestionSection?: string) {
  const out: { item: EligibilityItem; section: EligibilitySection; answers: readonly string[]; kind: 'choice' | 'number' | 'date' }[] = [];
  const position = exceptKey ? allItems(layout).findIndex(item => item.key === exceptKey)
    : newQuestionSection ? layout.sections.slice(0, layout.sections.findIndex(section => section.slug === newQuestionSection) + 1)
      .reduce((count, section) => count + section.items.length, 0) : -1;
  let index = 0;
  for (const section of layout.sections) {
    for (const item of section.items) {
      const earlier = position < 0 || index < position;
      index += 1;
      if (section.hidden || !earlier) continue;
      if (item.hidden || item.key === exceptKey || (exceptKey && dependsOn(layout, item, exceptKey))) continue;
      const answers = answersOf(item);
      const def = item.builtin ? BUILTIN_ITEMS[item.key] : undefined;
      const builtinKind = isBuiltinQuestion(def) ? def.kind : undefined;
      const kind = answers?.length ? 'choice' : item.type === 'date' || builtinKind === 'date' ? 'date'
        : item.type === 'number' ? 'number' : undefined;
      if (kind) out.push({ item, section, answers: answers ?? [], kind });
    }
  }
  return out;
}

/** What publishing would add to enrolment.eligibility_form: one column per new question. */
export function pendingColumns(layout: EligibilityLayout): { label: string; type: EligibilityQuestionType }[] {
  return allItems(layout)
    .filter((it) => !it.builtin && !it.column && !isContentType(it.type))
    .map((it) => ({ label: itemLabel(layout, it), type: it.type ?? 'text' }));
}

/** What stops the layout being published, in words for the admin. Mirrors the server's checks. */
export function problems(layout: EligibilityLayout): string[] {
  const out = new Set<string>();
  const items = new Map(allItems(layout).map((it) => [it.key, it]));
  for (const section of layout.sections) {
    if (!section.title.trim()) out.add('Every section needs a name.');
    for (const item of section.items) {
      const label = itemLabel(layout, item);
      if (isLocked(item) && (item.hidden || section.hidden)) {
        out.add(`“${label}” identifies the applicant, so it must stay on a section applicants see.`);
      }
      if (item.screeningRule && (item.hidden || section.hidden)) {
        out.add(`“${label}” affects eligibility, so it must stay on the form.`);
      }
      if (item.hidden) continue;
      if (item.screeningRule) {
        const answers = answersOf(item);
        const eligible = item.screeningRule.eligibleAnswers;
        if (item.builtin || !answers || !['yesno', 'dropdown'].includes(item.type ?? '') || item.condition || !item.required || section.hidden) {
          out.add(`“${label}” must be a visible, mandatory yes/no or dropdown question without a display condition to affect screening.`);
        }
        if (!Array.isArray(eligible) || eligible.length === 0 || eligible.some(value => !answers?.includes(value)) || eligible.length === answers?.length) {
          out.add(`“${label}” needs at least one passing answer and at least one failing answer.`);
        }
      }
      if (!item.builtin && !item.label?.trim()) out.add('Every question needs a label.');
      if (item.type === 'information' && !item.body?.trim()) out.add(`“${label}” needs information text.`);
      if (!item.builtin && item.type === 'yesno' && item.optionLabels) {
        const yes = item.optionLabels.Yes?.trim();
        const no = item.optionLabels.No?.trim();
        if (!yes || !no) out.add(`“${label}” needs a label for both Yes and No.`);
        else if (yes.toLowerCase() === no.toLowerCase()) out.add(`“${label}” needs different Yes and No labels.`);
      }
      const list = item.builtin ? item.options : item.type === 'dropdown' ? item.options ?? [] : undefined;
      if (list) {
        const answers = list.map((o) => o.trim()).filter(Boolean);
        if (!answers.length) out.add(`“${label}” needs at least one answer.`);
        else if (new Set(answers).size !== answers.length) out.add(`“${label}” lists the same answer twice.`);
      }
      if (item.condition) {
        const { rules } = conditionRules(item.condition);
        const sources = conditionSources(layout, item.key);
        if (!rules.length) out.add(`“${label}” needs at least one display rule.`);
        for (const rule of rules) {
          if (rule.field === 'residencyStatus') continue; // A retired answer cannot match an existing rule.
          const source = sources.find(entry => entry.item.key === rule.field);
          if (!source) out.add(`“${label}” must depend on an earlier visible choice, number or date question.`);
          else if (!validConditionRule(rule, source.kind, source.answers)) {
            if (source.kind === 'choice') {
              out.add('values' in item.condition
                ? `“${label}” is shown for answers the form no longer offers: ${ruleValues(rule).join(', ')}.`
                : `“${label}” needs an offered answer and a choice comparison.`);
            } else out.add(`“${label}” needs a valid ${source.kind} comparison.`);
          }
          if (!items.has(rule.field)) out.add(`“${label}” depends on a question that is no longer in the form.`);
        }
      }
    }
  }
  return [...out];
}
