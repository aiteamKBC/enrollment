import { useEffect, useRef, useState, type ReactNode } from 'react';
import { SelectField } from '@/components/feature/SelectField';
import {
  fetchIlrOptions, searchLarsAims,
  type IlrReferenceContext, type IlrReferenceField, type IlrReferenceOption,
  type IlrValidationResult, type LarsAimOption,
} from './api';

interface ReferenceFieldProps {
  field: IlrReferenceField;
  context: IlrReferenceContext;
  label: string;
  value: string;
  onChange: (value: string) => void;
  required?: boolean;
  error?: string;
  disabled?: boolean;
  helper?: string;
  optionRestrictions?: Record<string, string>;
}

/** Reuses the app's searchable, keyboard-accessible select and visual tokens. */
export function IlrReferenceFieldControl({ field, context, label, value, onChange, required,
  error, disabled, helper, optionRestrictions }: ReferenceFieldProps) {
  const [options, setOptions] = useState<IlrReferenceOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const contextKey = JSON.stringify(context);

  useEffect(() => {
    const controller = new AbortController();
    const current = JSON.parse(contextKey) as IlrReferenceContext;
    setLoading(true);
    setLoadError('');
    fetchIlrOptions(field, { ...current, existing_code: value || current.existing_code }, controller.signal)
      .then(response => { if (!controller.signal.aborted) setOptions(response.options); })
      .catch(errorValue => {
        if (!controller.signal.aborted) setLoadError(errorValue instanceof Error ? errorValue.message : 'Reference options are unavailable.');
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [contextKey, field, value]);

  const available = options.map(option => optionRestrictions?.[option.code]
    ? { ...option, selectable: false, reason: optionRestrictions[option.code] } : option);
  const selected = available.find(option => option.code === value);
  const selectOptions = available.map(option => ({
    value: option.code, label: `${option.code} — ${option.label}`,
    description: option.reason || (option.valid_to ? `Valid to ${option.valid_to}` : undefined),
    disabled: !option.selectable,
    meta: !option.selectable ? (optionRestrictions?.[option.code] ? 'Restricted' : 'Historical') : undefined,
  }));
  return (
    <div>
      <SelectField label={label} value={value} onChange={onChange} options={selectOptions}
        placeholder={loading ? 'Loading official codes…' : 'Select an official code'}
        disabled={disabled || loading || Boolean(loadError)} disabledHint={helper} required={required}
        searchable error={error || loadError} helper={helper || selected?.reason}
        emptyMessage="No applicable official codes" />
      {selected && !selected.selectable && <p className="mt-1 text-xs font-medium text-amber-800" role="status">
        Existing value retained for review: {selected.reason}
      </p>}
    </div>
  );
}

/** A type change clears a draft code even when the same numeral has a new meaning. */
export function IlrDependentCodeField({ parentCode, recordStatus, ...props }: ReferenceFieldProps & {
  parentCode: string;
  recordStatus: 'draft' | 'reported';
}) {
  const previousParent = useRef(parentCode);
  const [notice, setNotice] = useState('');
  const { value, onChange } = props;
  useEffect(() => {
    if (previousParent.current === parentCode) return;
    previousParent.current = parentCode;
    if (recordStatus === 'draft' && value) {
      onChange('');
      setNotice('Type changed. Select the corresponding code again.');
    } else if (recordStatus === 'reported' && value) {
      setNotice('This reported code needs an authorised correction before it can change.');
    }
  }, [parentCode, recordStatus, value, onChange]);
  return <div>
    <IlrReferenceFieldControl {...props} context={{ ...props.context,
      financial_type: props.field === 'financial_code' ? parentCode : props.context.financial_type,
      hours_type: props.field === 'hours_code' ? parentCode : props.context.hours_type,
      fam_type: props.field === 'fam_code' ? parentCode : props.context.fam_type,
    }} disabled={props.disabled || !parentCode} />
    {notice && <p className="mt-1 text-xs text-foreground-600" role="status">{notice}</p>}
  </div>;
}

export function LarsAimField({ context, value, onChange, label = 'Learning aim reference', error, existingLabel }: {
  context: IlrReferenceContext;
  value: string;
  onChange: (code: string) => void;
  label?: string;
  error?: string;
  existingLabel?: string;
}) {
  const [query, setQuery] = useState('');
  const [options, setOptions] = useState<LarsAimOption[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState('');
  const contextKey = JSON.stringify(context);
  useEffect(() => {
    if (query.trim().length < 2 || !context.funding_model || !context.start_date) {
      setOptions([]);
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setLoading(true);
      searchLarsAims(query, JSON.parse(contextKey) as IlrReferenceContext, controller.signal)
        .then(result => setOptions(result.options))
        .catch(errorValue => { if (!controller.signal.aborted) setLoadError(errorValue instanceof Error ? errorValue.message : 'LARS search is unavailable.'); })
        .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    }, 250);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [query, contextKey, context.funding_model, context.start_date]);
  return <div className="space-y-2">
    <label className="block text-[10px] font-bold uppercase text-foreground-400">
      Search {label}
      <input type="search" value={query} onChange={event => { setQuery(event.target.value); setLoadError(''); }}
        placeholder="Enter a LARS code or title" className="mt-1 w-full rounded-xl border border-background-200 bg-background-50 px-3 py-2.5 text-sm text-foreground-900 focus:border-primary-300 focus:outline-none focus:ring-2 focus:ring-primary-100" />
    </label>
    <SelectField label={label} value={value} onChange={onChange}
      options={[
        ...(value && !options.some(option => option.code === value)
          ? [{ value, label: existingLabel || value, meta: 'Existing aim', disabled: true }] : []),
        ...options.map(option => ({ value: option.code, label: option.label, meta: option.code })),
      ]}
      searchable disabled={!context.funding_model || !context.start_date || loading}
      placeholder={loading ? 'Searching LARS…' : 'Choose a matching aim'}
      error={error || loadError} emptyMessage="No valid LARS aims match this search"
      helper="Results are filtered by start date, funding model and standard where supplied." />
  </div>;
}

/** Drives conditional visibility from the backend's validation response. */
export function IlrConditionalField({ path, validation, children }: {
  path: string;
  validation: IlrValidationResult | null;
  children: ReactNode;
}) {
  if (validation?.requiredness[path] === 'not_applicable') return null;
  return <>{children}</>;
}
