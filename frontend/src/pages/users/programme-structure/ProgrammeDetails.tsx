import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { Pencil, Plus, Trash2 } from 'lucide-react';
import { btnPrimary, btnSecondary } from '@/pages/users/components/ui';
import { catalogRequest, programmePath, type Programme, type ProgrammeCustomField } from './catalogApi';
import { catalogueFocus, catalogueInput } from './catalogControls';

const fields = [
  ['description', 'Description', 10000, 'textarea'],
  ['standard', 'Standard', 500, 'text'],
  ['epao', 'End-point assessment organisation', 200, 'text'],
  ['epao_registration_number', 'Registration number', 100, 'text'],
  ['epao_address', 'Address', 4000, 'textarea'],
  ['epao_telephone', 'Telephone', 60, 'tel'],
  ['epao_website', 'Website', 500, 'url'],
] as const;
export type ProgrammeDetailsValues = Record<typeof fields[number][0], string> & { custom_fields: ProgrammeCustomField[] };
const values = (programme: Programme): ProgrammeDetailsValues => ({
  ...Object.fromEntries(fields.map(([key]) => [key, programme[key] ?? ''])),
  custom_fields: (programme.custom_fields ?? []).map(field => ({ ...field })),
}) as ProgrammeDetailsValues;

export function ProgrammeDetails({ programme, onSaved, onDirtyChange, onBusyChange, savePreview }: {
  programme: Programme; onSaved: (saved: Programme) => void;
  onDirtyChange: (dirty: boolean) => void; onBusyChange: (busy: boolean) => void;
  savePreview?: (draft: ProgrammeDetailsValues) => Programme;
}) {
  const formId = useId();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(() => values(programme));
  const [saving, setSaving] = useState(false);
  const [editingRevision, setEditingRevision] = useState(programme.revision);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const cleanup = useRef(onDirtyChange);
  cleanup.current = onDirtyChange;
  useEffect(() => () => cleanup.current(false), []);

  function changeCustomField(index: number, key: keyof ProgrammeCustomField, value: string) {
    setDraft(current => ({ ...current, custom_fields: current.custom_fields.map((field, i) => i === index ? { ...field, [key]: value } : field) }));
    onDirtyChange(true);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setSaving(true); onBusyChange(true); setError('');
    try {
      const saved = savePreview ? savePreview(draft) : await catalogRequest<Programme>(`${programmePath(programme.id)}details/`, {
        method: 'PATCH', revision: editingRevision, data: draft,
      });
      onDirtyChange(false); setEditing(false); setNotice('Programme details saved.'); onSaved(saved);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Unable to save programme details. Try again.');
    } finally { setSaving(false); onBusyChange(false); }
  }

  return <section className="min-w-0 rounded-xl border border-background-200 bg-background-50 p-4 sm:p-5" aria-label="Programme details">
    <div className="flex items-center justify-between gap-3">
      <h3 className="font-semibold">Programme details</h3>
      {!editing && !programme.archived_at && <button type="button" aria-label="Edit programme details" title="Edit programme details"
        className={`${btnSecondary} ${catalogueFocus}`} onClick={() => {
          setDraft(values(programme)); setEditingRevision(programme.revision); setError(''); setNotice(''); setEditing(true);
        }}><Pencil size={16} aria-hidden /></button>}
    </div>
    {notice && <p role="status" className="mt-3 text-sm text-emerald-700">{notice}</p>}
    {editing ? <form onSubmit={submit} className="mt-3 space-y-4">
      <fieldset disabled={saving} className="space-y-3">
        {fields.map(([key, label, maxLength, type], index) => <div key={key} className="space-y-1 text-sm font-medium">
          <label htmlFor={`${formId}-${key}`} className="block">{label}</label>
          {type === 'textarea' ? <textarea id={`${formId}-${key}`} className={catalogueInput} rows={key === 'description' ? 4 : 3} maxLength={maxLength}
            autoFocus={index === 0} value={draft[key]} onChange={event => { setDraft({ ...draft, [key]: event.target.value }); onDirtyChange(true); }} />
            : <input id={`${formId}-${key}`} className={catalogueInput} type={type} maxLength={maxLength} value={draft[key]}
              onChange={event => { setDraft({ ...draft, [key]: event.target.value }); onDirtyChange(true); }} />}
        </div>)}
        <div className="space-y-3 border-t border-background-200 pt-4">
          {draft.custom_fields.map((field, index) => <fieldset key={index} className="space-y-3 rounded-lg border border-background-200 p-3">
            <legend className="px-1 text-sm font-medium">Additional field {index + 1}</legend>
            <div className="space-y-1">
              <label htmlFor={`${formId}-custom-label-${index}`} className="block text-sm font-medium">Field name {index + 1}</label>
              <input id={`${formId}-custom-label-${index}`} className={catalogueInput} required maxLength={100} value={field.label}
                onChange={event => changeCustomField(index, 'label', event.target.value)} />
            </div>
            <div className="space-y-1">
              <label htmlFor={`${formId}-custom-value-${index}`} className="block text-sm font-medium">Field value {index + 1}</label>
              <textarea id={`${formId}-custom-value-${index}`} className={catalogueInput} rows={2} maxLength={4000} value={field.value}
                onChange={event => changeCustomField(index, 'value', event.target.value)} />
            </div>
            <button type="button" aria-label={`Remove custom field ${index + 1}`} className={`${btnSecondary} ${catalogueFocus}`} onClick={() => {
              setDraft(current => ({ ...current, custom_fields: current.custom_fields.filter((_, i) => i !== index) })); onDirtyChange(true);
            }}><Trash2 size={15} aria-hidden />Remove field</button>
          </fieldset>)}
          <button type="button" className={`${btnSecondary} ${catalogueFocus}`} disabled={draft.custom_fields.length >= 50} onClick={() => {
            setDraft(current => ({ ...current, custom_fields: [...current.custom_fields, { label: '', value: '' }] })); onDirtyChange(true);
          }}><Plus size={16} aria-hidden />Add field</button>
        </div>
      </fieldset>
      {error && <p role="alert" className="whitespace-pre-wrap text-sm text-red-700">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={saving} className={`${btnPrimary} ${catalogueFocus}`}>{saving ? 'Saving…' : 'Save changes'}</button>
        <button type="button" disabled={saving} className={`${btnSecondary} ${catalogueFocus}`} onClick={() => {
          setEditing(false); setError(''); onDirtyChange(false);
        }}>Cancel</button>
      </div>
    </form> : <dl className="mt-3 divide-y divide-background-200 text-sm">
      {fields.map(([key, label]) => <div key={key} className="py-3 first:pt-0 last:pb-0">
        <dt className="font-medium">{label}</dt>
        <dd className="mt-1 whitespace-pre-wrap break-words text-foreground-600">{programme[key] || 'Not provided'}</dd>
      </div>)}
      {(programme.custom_fields ?? []).map((field, index) => <div key={index} className="py-3 last:pb-0">
        <dt className="font-medium">{field.label}</dt>
        <dd className="mt-1 whitespace-pre-wrap break-words text-foreground-600">{field.value || 'Not provided'}</dd>
      </div>)}
    </dl>}
  </section>;
}
