import { useMemo, useState } from 'react';
import { AppIcon } from '@/components/feature/AppIcon';
import { itemLabel } from '@/pages/apprenticeship-application/layout/resolve';
import { QUESTION_TYPES, isContentType, type EligibilityItem, type EligibilityLayout, type EligibilityQuestionType } from '@/pages/apprenticeship-application/layout/types';
import { INFORMATION_THEMES, resolveInformationTheme, type InformationTheme } from '@/pages/apprenticeship-application/informationThemes';
import { InformationCard } from '@/pages/apprenticeship-application/InformationCard';
import { btnPrimary, btnSecondary, inputClass } from '../components/ui';
import { conditionSources, questionDraftFrom, type QuestionDraft } from './builderOps';
import { OptionsEditor } from './OptionsEditor';
import { DescriptionEditor } from './DescriptionEditor';
import { ConditionEditor } from './ConditionEditor';
import { conditionRules, newCondition, validConditionRule } from '@/pages/apprenticeship-application/layout/conditions';

/**
 * Add or edit one custom question: label, type, dropdown answers, help text,
 * mandatory, and an optional "only show when <question> is …" condition.
 *
 * A question that has been published already has a column of its type, so its
 * type is fixed here (the server refuses a change too).
 */
export function QuestionEditor({
  layout,
  sectionSlug,
  item,
  hasPendingChanges,
  onSave,
  onDiscard,
}: {
  layout: EligibilityLayout;
  sectionSlug: string;
  /** The question being edited; absent when adding. */
  item?: EligibilityItem;
  hasPendingChanges?: boolean;
  onSave: (draft: QuestionDraft) => void;
  onDiscard: () => void;
}) {
  const [draft, setDraft] = useState<QuestionDraft>(() => {
    const initial = questionDraftFrom(item);
    return initial.type === 'dropdown' && initial.options.length === 0 ? { ...initial, options: ['', ''] } : initial;
  });
  const [tried, setTried] = useState(false);
  const [showAnswers, setShowAnswers] = useState(false);
  const changed = !item || hasPendingChanges || JSON.stringify(draft) !== JSON.stringify(questionDraftFrom(item));
  const published = Boolean(item?.column || (item && /^cf_/.test(item.key)));
  const set = (patch: Partial<QuestionDraft>) => setDraft((d) => ({ ...d, ...patch }));

  const sources = useMemo(() => conditionSources(layout, item?.key, sectionSlug), [layout, item?.key, sectionSlug]);
  const isDropdown = draft.type === 'dropdown';
  const isContent = isContentType(draft.type);
  const isInformation = draft.type === 'information';
  const theme = resolveInformationTheme(draft.theme);
  const body = draft.body ?? '';
  const subject = isContentType(draft.type) ? (draft.type === 'information' ? 'information card' : draft.type) : 'question';
  const options = draft.options.map((o) => o.trim()).filter(Boolean);
  const screeningAnswers = draft.type === 'yesno' ? ['Yes', 'No'] : options;

  const errors: string[] = [];
  if (!draft.label.trim()) errors.push(isInformation ? 'Enter a card title.' : isContent ? 'Enter the content.' : 'Enter the question.');
  if (isInformation && !body.trim()) errors.push('Enter the information text.');
  if (isDropdown && options.length === 0) errors.push('Add at least one answer to the dropdown.');
  if (isDropdown && new Set(options).size !== options.length) errors.push('Each answer must be different.');
  if (draft.type === 'yesno') {
    const labels = [draft.optionLabels.Yes.trim(), draft.optionLabels.No.trim()];
    if (labels.some((label) => !label)) errors.push('Enter a label for both Yes and No.');
    else if (labels[0].toLowerCase() === labels[1].toLowerCase()) errors.push('Yes and No must have different labels.');
  }
  if (draft.condition) {
    const rules = conditionRules(draft.condition).rules;
    if (!rules.length || rules.some(rule => {
      const source = sources.find(entry => entry.item.key === rule.field);
      return !source || !validConditionRule(rule, source.kind, source.answers);
    })) errors.push('Complete every display rule using an earlier question and a valid answer.');
  }
  if (draft.screeningRule && (draft.condition || !draft.required || !['yesno', 'dropdown'].includes(draft.type)
    || draft.screeningRule.eligibleAnswers.length === 0
    || draft.screeningRule.eligibleAnswers.length === screeningAnswers.length
    || draft.screeningRule.eligibleAnswers.some(value => !screeningAnswers.includes(value)))) {
    errors.push('Choose at least one passing and one failing answer. Screening questions must be mandatory and always shown.');
  }

  const submit = () => {
    setTried(true);
    if (isDropdown && (options.length === 0 || new Set(options).size !== options.length)) setShowAnswers(true);
    if (errors.length) return;
    onSave({
      ...draft,
      label: draft.label.trim(),
      helpText: draft.helpText.trim(),
      options: isDropdown ? options : [],
      optionLabels: { Yes: draft.optionLabels.Yes.trim(), No: draft.optionLabels.No.trim() },
    });
  };

  const chooseType = (type: EligibilityQuestionType) =>
    set({ type, options: type === 'dropdown' && draft.options.length === 0 ? ['', ''] : draft.options,
      screeningRule: type === draft.type ? draft.screeningRule : null,
      condition: draft.condition });

  const idPrefix = `question-editor-${item?.key ?? 'new'}`;

  return (
    <div className="rounded-xl border border-primary-200 bg-primary-50/40 p-4" role="group" aria-label={item ? `Edit ${itemLabel(layout, item)}` : 'New question'}>
      <p className="mb-3 text-[13px] font-semibold text-foreground-900">{item ? (isContent ? 'Edit content block' : 'Edit question') : (isContent ? 'New content block' : 'New question')}</p>
      <div className="grid gap-3 sm:grid-cols-2">
        {draft.type === 'description' ? (
          <div className="sm:col-span-2">
            <label className="text-[12px] font-medium text-foreground-600" htmlFor={`${idPrefix}-label`}>Description / instructions</label>
            <DescriptionEditor id={`${idPrefix}-label`} value={draft.label}
              onChange={label => set({ label })} invalid={tried && !draft.label.trim()} />
          </div>
        ) : (
          <label className="block text-[12px] font-medium text-foreground-600 sm:col-span-2" htmlFor={`${idPrefix}-label`}>
            {isInformation ? 'Card title' : draft.type === 'heading' ? 'Heading text' : 'Question'}
            <input
              id={`${idPrefix}-label`}
              maxLength={300}
              className={`${inputClass} mt-1`}
              value={draft.label}
              onChange={(e) => set({ label: e.target.value })}
              aria-invalid={tried && !draft.label.trim() ? true : undefined}
              placeholder={isInformation ? undefined : draft.type === 'heading' ? 'e.g. GCSEs' : 'e.g. How many hours a week do you work?'}
            />
          </label>
        )}
        <label className="block text-[12px] font-medium text-foreground-600" htmlFor={`${idPrefix}-type`}>
          Field type
          <select
            id={`${idPrefix}-type`}
            className={`${inputClass} mt-1 cursor-pointer disabled:cursor-not-allowed disabled:opacity-60`}
            value={draft.type}
            disabled={published}
            onChange={(e) => chooseType(e.target.value as EligibilityQuestionType)}
          >
            {QUESTION_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
          </select>
          {published && <span className="mt-1 block text-[11px] font-normal text-foreground-400">Published questions keep their type — remove it and add a new question to change it.</span>}
        </label>
        {isInformation && (
          <div className="space-y-3 sm:col-span-2">
            <fieldset>
              <legend className="mb-1.5 text-[12px] font-medium text-foreground-600">Card theme</legend>
              <div className="flex flex-wrap gap-2">
                {(Object.keys(INFORMATION_THEMES) as InformationTheme[]).map(key => {
                  const palette = INFORMATION_THEMES[key];
                  return (
                    <label key={key} className="flex cursor-pointer items-center gap-2 rounded-lg border border-foreground-100 bg-background-50 px-2.5 py-1.5 text-[12px] text-foreground-700">
                      <input type="radio" name={`${idPrefix}-theme`} className="accent-primary-500" checked={theme === key}
                        onChange={() => set({ theme: key })} />
                      <span aria-hidden="true" className="h-4 w-4 rounded border" style={{ backgroundColor: palette.background, borderColor: palette.border }} />
                      {palette.label}
                    </label>
                  );
                })}
              </div>
            </fieldset>
            <div>
              <label className="text-[12px] font-medium text-foreground-600" htmlFor={`${idPrefix}-body`}>Information text</label>
              <DescriptionEditor id={`${idPrefix}-body`} value={body} onChange={body => set({ body })}
                invalid={tried && !body.trim()} preview={<InformationCard title={draft.label.trim() || 'Information'} text={body} theme={theme} />} />
            </div>
          </div>
        )}
        {!isContent && <label className="flex items-center gap-2 self-end pb-2 text-[12px] font-medium text-foreground-700">
          <input type="checkbox" className="accent-primary-500" checked={draft.required} disabled={Boolean(draft.screeningRule)} onChange={(e) => set({ required: e.target.checked })} />
          Mandatory — applicants must answer before moving on
        </label>}
        {isDropdown && (
          <div className="sm:col-span-2">
            <button type="button" className="flex w-full cursor-pointer items-center justify-between gap-2 rounded-lg border border-primary-100 bg-primary-50/40 px-3 py-2 text-left text-[12px] font-medium text-foreground-700 transition-colors hover:bg-primary-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-500" aria-expanded={showAnswers} onClick={() => setShowAnswers((open) => !open)}>
              Answers applicants choose from
              <AppIcon className={showAnswers ? 'ri-arrow-up-s-line' : 'ri-arrow-down-s-line'} />
            </button>
            {showAnswers && <div className="mt-2">
              <OptionsEditor options={draft.options} onChange={(next) => set({ options: next })} name="Dropdown" showInvalid={tried} />
            </div>}
          </div>
        )}
        {draft.type === 'yesno' && (
          <fieldset className="grid gap-3 rounded-lg border border-foreground-100 bg-background-50 p-3 sm:col-span-2 sm:grid-cols-2">
            <legend className="px-1 text-[12px] font-medium text-foreground-600">Answer labels applicants see</legend>
            {(['Yes', 'No'] as const).map((answer) => (
              <label key={answer} className="block text-[12px] font-medium text-foreground-600" htmlFor={`${idPrefix}-${answer.toLowerCase()}-label`}>
                {answer} label
                <input id={`${idPrefix}-${answer.toLowerCase()}-label`} className={`${inputClass} mt-1`} maxLength={150}
                  value={draft.optionLabels[answer]}
                  onChange={(e) => set({ optionLabels: { ...draft.optionLabels, [answer]: e.target.value } })} />
              </label>
            ))}
          </fieldset>
        )}
        {(draft.type === 'yesno' || isDropdown) && (
          <fieldset className="rounded-lg border border-foreground-100 bg-background-50 p-3 sm:col-span-2">
            <legend className="px-1 text-[12px] font-medium text-foreground-600">Automatic eligibility screening</legend>
            <label className="flex items-center gap-2 text-[12px] text-foreground-700">
              <input type="checkbox" className="accent-primary-500" checked={Boolean(draft.screeningRule)}
                onChange={(e) => set({ screeningRule: e.target.checked ? { eligibleAnswers: [] } : null,
                  required: e.target.checked ? true : draft.required,
                  condition: e.target.checked ? null : draft.condition })} />
              Use this question to determine eligibility
            </label>
            {draft.screeningRule && (
              <div className="mt-3 space-y-2">
                <p className="text-[11px] text-foreground-500">Select the answers that pass this check. Every other answer fails. Existing screening checks still apply.</p>
                {screeningAnswers.map(answer => (
                  <label key={answer} className="flex items-center gap-2 text-[12px] text-foreground-700">
                    <input type="checkbox" className="accent-primary-500" checked={draft.screeningRule!.eligibleAnswers.includes(answer)}
                      onChange={() => set({ screeningRule: { eligibleAnswers: draft.screeningRule!.eligibleAnswers.includes(answer)
                        ? draft.screeningRule!.eligibleAnswers.filter(value => value !== answer)
                        : [...draft.screeningRule!.eligibleAnswers, answer] } })} />
                    {draft.type === 'yesno' ? draft.optionLabels[answer as 'Yes' | 'No'] || answer : answer} passes
                  </label>
                ))}
              </div>
            )}
          </fieldset>
        )}
        {!isContent && <div className="sm:col-span-2">
          <label className="block text-[12px] font-medium text-foreground-600" htmlFor={`${idPrefix}-help`}>
            Help text (optional)
          </label>
          <p id={`${idPrefix}-help-description`} className="mt-1 text-[11px] text-foreground-500">
            Applicants see these instructions below the question.
          </p>
          <textarea
            id={`${idPrefix}-help`}
            aria-describedby={`${idPrefix}-help-description`}
            rows={3}
            maxLength={500}
            className={`${inputClass} mt-1`}
            value={draft.helpText}
            onChange={(e) => set({ helpText: e.target.value })}
          />
        </div>}

        <div className="rounded-lg border border-foreground-100 bg-background-50 p-3 sm:col-span-2">
          <label className="flex items-center gap-2 text-[12px] font-medium text-foreground-700">
            <input
              type="checkbox"
              className="accent-primary-500"
              checked={Boolean(draft.condition)}
              disabled={sources.length === 0 || Boolean(draft.screeningRule)}
              onChange={(e) => set({ condition: e.target.checked ? newCondition() : null })}
            />
            {isContent ? `Only show this ${subject} when display rules match` : 'Only ask this question when display rules match'}
          </label>
          {sources.length === 0 && <p className="mt-1 text-[11px] text-foreground-400">Add an earlier choice, number or date question first.</p>}
          {draft.condition && <ConditionEditor layout={layout} sources={sources} value={draft.condition} onChange={condition => set({ condition })} subject={subject} />}
        </div>
      </div>

      {tried && errors.length > 0 && (
        <ul role="alert" className="mt-3 list-disc space-y-0.5 rounded-lg border border-red-200 bg-red-50 py-2 pl-7 pr-3 text-[12px] text-red-700">
          {errors.map((e) => <li key={e}>{e}</li>)}
        </ul>
      )}
      <div className="mt-4 flex flex-wrap justify-end gap-2">
        <button type="button" className={btnSecondary} onClick={onDiscard}>Discard</button>
        <button type="button" className={btnPrimary} disabled={!changed} onClick={submit}>Save</button>
      </div>
    </div>
  );
}
