import { useEffect, useRef, useState, type FormEvent } from 'react';
import { IlrDependentCodeField, IlrReferenceFieldControl, LarsAimField,
  fetchIlrOptions, type IlrReferenceContext, type IlrReferenceField } from '@/features/ilr-reference';
import { btnPrimary, btnSecondary } from '@/pages/users/components/ui';

export interface CorrectionChange {
  kind: 'aim_field' | 'aim_fields' | 'prior_attainment' | 'child_upsert' | 'child_remove' | 'learner_upsert' | 'learner_remove'
    | 'episode_add' | 'aim_add' | 'aim_remove' | 'episode_continuing';
  episode_id: string | null; aim_id: string | null; record_id: string | null;
  field: string; value: unknown;
}
export type Row = Record<string, unknown>;
const input = 'w-full rounded-xl border border-foreground-200 bg-background-50 px-3 py-2 text-[13px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-500';
const label = 'block text-[12px] font-medium text-foreground-800';
const asRows = (value: unknown): Row[] => Array.isArray(value) ? value as Row[] : [];
const text = (value: unknown) => value == null ? '' : String(value);
const title = (name: string) => name.replaceAll('_', ' ').replace(/\b\w/g, value => value.toUpperCase());
const ukDate = (value: unknown) => /^\d{4}-\d{2}-\d{2}$/.test(text(value))
  ? `${text(value).slice(8, 10)}/${text(value).slice(5, 7)}/${text(value).slice(0, 4)}` : text(value);
const pounds = (value: unknown) => value === '' || value == null ? '' :
  new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'GBP', maximumFractionDigits: 0 }).format(Number(value));
function reviewValue(path: string, value: unknown) {
  if (value == null || value === '') return 'Not recorded';
  if (path.endsWith('Amount') && path.includes('Financial')) return pounds(value);
  return ukDate(value);
}
function rowTitle(row: Row, index: number) {
  if (row.episode_id) return `Episode ${text(row.episode_number)}`;
  if (row.logical_aim_id) return `${row.aim_type === '1' ? 'Programme' : 'Component'} aim ${text(row.aim_seq_number)} (${text(row.learn_aim_ref)})`;
  if (row.type || row.code) return `${text(row.type)} ${text(row.code)}`.trim();
  return `Record ${index + 1}`;
}
// eslint-disable-next-line react-refresh/only-export-components
export function changesBetween(before: unknown, after: unknown, path = ''): { path: string; before: string; after: string }[] {
  if (JSON.stringify(before) === JSON.stringify(after)) return [];
  if (Array.isArray(before) || Array.isArray(after)) {
    if ([...(Array.isArray(before) ? before : []), ...(Array.isArray(after) ? after : [])]
      .some(value => value == null || typeof value !== 'object')) {
      return [{ path: path.replace(/^ \/ /, ''),
        before: (Array.isArray(before) ? before : []).map(text).join(', ') || 'Not recorded',
        after: (Array.isArray(after) ? after : []).map(text).join(', ') || 'Not recorded' }];
    }
    const oldRows = asRows(before), newRows = asRows(after);
    const ids = new Set([...oldRows, ...newRows].map(row => text(row.id || row.logical_aim_id || row.episode_id)));
    return [...ids].flatMap((id, index) => {
      const oldRow = oldRows.find(row => text(row.id || row.logical_aim_id || row.episode_id) === id);
      const newRow = newRows.find(row => text(row.id || row.logical_aim_id || row.episode_id) === id);
      return changesBetween(oldRow, newRow, `${path} / ${rowTitle(newRow || oldRow || {}, index)}`);
    });
  }
  if ((before && typeof before === 'object') || (after && typeof after === 'object')) {
    const oldRow = (before && typeof before === 'object' ? before : {}) as Row;
    const newRow = (after && typeof after === 'object' ? after : {}) as Row;
    return [...new Set([...Object.keys(oldRow), ...Object.keys(newRow)])]
      .filter(key => !['source_manifest', 'revision', 'field_provenance', 'type_label', 'code_label'].includes(key))
      .flatMap(key => changesBetween(oldRow[key], newRow[key], `${path} / ${title(key)}`));
  }
  return [{ path: path.replace(/^ \/ /, ''), before: reviewValue(path, before), after: reviewValue(path, after) }];
}
const aimFields = [
  ['learn_aim_ref', 'Learning aim reference', 'lars'], ['funding_model', 'Funding model', 'funding_model'],
  ['programme_type', 'Programme type', 'programme_type'], ['standard_code', 'Standard code', 'text'],
  ['delivery_postcode', 'Delivery postcode', 'text'], ['assessment_organisation', 'Assessment organisation', 'text'],
  ['start_date', 'Learning start', 'date'], ['planned_end_date', 'Planned end', 'date'],
  ['original_start_date', 'Original start', 'date'], ['actual_end_date', 'Actual end', 'date'],
  ['completion_status', 'Completion status', 'completion_status'], ['outcome', 'Outcome', 'outcome'],
  ['outcome_grade', 'Outcome grade', 'outcome_grade'], ['withdrawal_reason', 'Withdrawal reason', 'withdrawal_reason'],
  ['achievement_date', 'Achievement date', 'date'],
] as const;
// eslint-disable-next-line react-refresh/only-export-components
export const aimGroups = [
  { id: 'learning_start', heading: 'Learning start', fields: aimFields.filter(([field]) =>
    ['learn_aim_ref', 'start_date', 'original_start_date', 'planned_end_date', 'delivery_postcode'].includes(field)) },
  { id: 'funding_monitoring', heading: 'Funding and monitoring', fields: aimFields.filter(([field]) =>
    ['funding_model', 'programme_type', 'standard_code', 'assessment_organisation'].includes(field)) },
  { id: 'learning_end', heading: 'Learning end', fields: aimFields.filter(([field]) =>
    ['actual_end_date', 'completion_status', 'outcome', 'outcome_grade', 'withdrawal_reason', 'achievement_date'].includes(field)) },
] as const;
// eslint-disable-next-line react-refresh/only-export-components
export const codeFields = new Set(['funding_model', 'programme_type', 'completion_status', 'outcome', 'outcome_grade', 'withdrawal_reason']);

function CodeDescription({ field, value, context }: { field: IlrReferenceField; value: string; context: IlrReferenceContext }) {
  const [labelText, setLabelText] = useState('');
  const contextKey = JSON.stringify(context);
  useEffect(() => {
    if (!value) return;
    const controller = new AbortController();
    fetchIlrOptions(field, { ...JSON.parse(contextKey) as IlrReferenceContext, existing_code: value }, controller.signal)
      .then(result => setLabelText(result.options.find(option => option.code === value)?.label || ''))
      .catch(() => {});
    return () => controller.abort();
  }, [field, value, contextKey]);
  return labelText ? <span className="text-foreground-600"> · {labelText}</span> : null;
}
const childGroups = [
  ['fam_records', 'Delivery FAM / ACT'], ['financial_records', 'Financial records'],
  ['hours_records', 'Hours records'], ['provider_monitoring_records', 'Delivery monitoring'],
] as const;
// eslint-disable-next-line react-refresh/only-export-components
export const recordFields: Record<string, string[]> = {
  fam_records: ['type', 'code', 'date_from', 'date_to', 'evidence', 'source'],
  financial_records: ['type', 'code', 'date', 'amount', 'evidence', 'source'],
  hours_records: ['type', 'code', 'amount', 'evidence', 'source'],
  provider_monitoring_records: ['occurrence', 'value', 'evidence', 'source'],
  learner_fam_records: ['type', 'code', 'evidence', 'source'],
  provider_learner_monitoring_records: ['occurrence', 'value', 'evidence', 'source'],
  employment_records: ['dateStatusApplies', 'employmentStatusCode', 'employerIdentifier', 'agreementIdentifier', 'evidence'],
  prior_attainment_records: ['level', 'date_applies', 'evidence', 'source'],
  health_records: ['code'],
};

// eslint-disable-next-line react-refresh/only-export-components
export function recordDialogTitle(group: string, type: string) {
  if (group === 'financial_records') return 'Financial Record';
  if (group === 'hours_records') return 'Hours Record';
  if (group === 'provider_monitoring_records') return 'Provider Specified Delivery Monitoring';
  if (group === 'fam_records') return ({ ACT: 'Apprenticeship Contract Type', LSF: 'Learning Support Funding',
    LDM: 'Delivery Monitoring Record', SOF: 'Source of Funding', RES: 'Restart Monitoring',
    EEF: 'Enhanced Funding' } as Record<string, string>)[type] || 'Delivery Funding and Monitoring Record';
  return title(group).replace(/ Records$/, ' Record');
}

export function RecordDialog({ administrative = false, group, row, context, initialType, requireReason = false, reportedFinancial = false, onClose, onSave, onSaved }: {
  group: string; row: Row | null; context?: IlrReferenceContext;
  initialType?: string; requireReason?: boolean; reportedFinancial?: boolean;
  administrative?: boolean; onClose: () => void; onSave: (values: Row, reason: string) => Promise<void>; onSaved?: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [form, setForm] = useState<Row>(() => Object.fromEntries(recordFields[group].map(field =>
    [field, row?.[field] ?? (field === 'source' ? 'staff_confirmed' :
      group === 'learner_fam_records' && field === 'type' ? 'EHC' :
      group === 'learner_fam_records' && field === 'code' ? '1' :
      group === 'provider_learner_monitoring_records' && field === 'occurrence' ? 'A' :
      field === 'type' ? initialType || '' : '')])));
  const [error, setError] = useState('');
  const [reason, setReason] = useState('');
  const [evidenceNeeded, setEvidenceNeeded] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => { const element = ref.current; element?.showModal(); return () => { if (element?.open) element.close(); }; }, []);
  const set = (field: string, value: unknown) => setForm(current => ({ ...current, [field]: value }));
  const fields = recordFields[group];
  const routine = group === 'financial_records' || group === 'hours_records'
    || (group === 'fam_records' && (initialType || text(row?.type)) === 'ACT');
  const fixedType = group === 'fam_records' && ['ACT', 'LSF', 'LDM', 'SOF', 'RES', 'EEF'].includes(initialType || text(row?.type));
  const dialogTitle = `${row ? 'Edit' : 'Add'} ${recordDialogTitle(group, text(row?.type) || initialType || '')}`;
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const values = Object.fromEntries(fields.map(field => [field,
        field === 'amount' ? (form[field] === '' ? null : Number(form[field])) : text(form[field]).trim()])) as Row;
      if (reportedFinancial && !evidenceNeeded && (row === null ||
          ['type', 'code', 'date', 'amount'].some(field => String(row[field] ?? '') !== String(values[field] ?? '')))) {
        setEvidenceNeeded(true); set('evidence', '');
        return;
      }
      if (requireReason && (!routine || evidenceNeeded) && !reason.trim()) throw new Error('Record a reason and supporting evidence.');
      await onSave(values, reason); (onSaved || onClose)();
    } catch (failure) {
      const message = failure instanceof Error ? failure.message : 'Could not save record.';
      if (routine && /Previously reported financial changes require new supporting evidence/.test(message)) {
        setEvidenceNeeded(true); set('evidence', '');
      }
      setError(message);
    }
    finally { setBusy(false); }
  }
  const dependent = group === 'fam_records' || group === 'financial_records' || group === 'hours_records';
  return <dialog ref={ref} onCancel={onClose} aria-label={dialogTitle}
    className="w-[min(94vw,38rem)] max-h-[90vh] rounded-2xl border border-foreground-200 bg-background-50 p-0 shadow-2xl backdrop:bg-foreground-900/40">
    <form onSubmit={event => void submit(event)} className="flex max-h-[90vh] flex-col">
      <header className="border-b border-foreground-100 px-5 py-4"><h4 className="font-heading text-[17px] font-semibold">{dialogTitle}</h4>
         <p className="mt-1 text-[12px] text-foreground-600">{administrative ? 'Save the details you know. Missing information can be added before reporting.' : routine ? 'This record will be saved in the editable ILR draft.'
           : requireReason ? 'Save this change with a reason for the audit history.' : 'Record a reason in the correction workspace before saving.'}</p></header>
      <div className="grid gap-4 overflow-y-auto p-5 sm:grid-cols-2">{fields.filter(field => field !== 'source').map(field => {
        if (field === 'evidence' && routine && !administrative && !evidenceNeeded) return null;
        if (field === 'type' && fixedType) return null;
        if (context && field === 'type' && dependent) {
          const domain = group === 'fam_records' ? 'fam_type' : group === 'financial_records' ? 'financial_type' : 'hours_type';
          return <IlrReferenceFieldControl key={field} field={domain} context={context} label="Type" value={text(form.type)} onChange={value => { set('type', value); set('code', ''); }} required />;
        }
        if (context && field === 'code' && dependent) {
          const domain = group === 'fam_records' ? 'fam_code' : group === 'financial_records' ? 'financial_code' : 'hours_code';
          return <IlrDependentCodeField key={field} field={domain} context={context} parentCode={text(form.type)} recordStatus="draft" label="Code" value={text(form.code)} onChange={value => set('code', value)} required />;
        }
        if (context && field === 'occurrence') return <IlrReferenceFieldControl key={field} field="provider_monitoring_occurrence" context={context}
          label="Occurrence" value={text(form.occurrence)} onChange={value => set('occurrence', value)} required />;
        if (!context && group === 'learner_fam_records' && field === 'type') return <label key={field} className={label}>Learner FAM type<select className={`${input} mt-1`}
          value={text(form.type) || 'EHC'} onChange={event => set('type', event.target.value)}><option value="EHC">Education, Health and Care plan</option></select></label>;
        if (!context && group === 'learner_fam_records' && field === 'code') return <label key={field} className={label}>Learner FAM code<select className={`${input} mt-1`}
          value={text(form.code) || '1'} onChange={event => set('code', event.target.value)}><option value="1">EHC 1</option></select></label>;
        if (!context && group === 'provider_learner_monitoring_records' && field === 'occurrence') return <label key={field} className={label}>Occurrence<select className={`${input} mt-1`}
          value={text(form.occurrence) || 'A'} onChange={event => set('occurrence', event.target.value)}><option value="A">A</option><option value="B">B</option></select></label>;
        if (field === 'evidence') return <label key={field} className={`${label} sm:col-span-2`}>Source evidence or document reference<textarea className={`${input} mt-1`} rows={2}
          value={text(form[field])} onChange={event => set(field, event.target.value)} required={!administrative} /></label>;
        const fieldLabel = field === 'amount' ? group === 'financial_records' ? 'Amount (£)' : 'Hours'
          : field === 'date_from' ? 'Date From' : field === 'date_to' ? 'Date To'
          : field === 'date' ? 'Effective date' : title(field);
        return <label key={field} className={label}>{fieldLabel}<input className={`${input} mt-1`}
          type={field === 'date' || field === 'date_applies' || field.endsWith('_from') || field.endsWith('_to') || field === 'dateStatusApplies' ? 'date' : field === 'amount' ? 'number' : 'text'}
          min={field === 'amount' ? '0' : undefined} step={field === 'amount' ? '1' : undefined}
          value={text(form[field])} onChange={event => set(field, event.target.value)}
          required={!administrative && field !== 'agreementIdentifier' && field !== 'date_to'
            && !(group === 'fam_records' && field === 'date_from'
            && ['SOF', 'RES', 'EEF'].includes(text(form.type)))} />
          {field === 'agreementIdentifier' && <span className="mt-1 block text-[11px] text-foreground-600">
            Optional for a draft. Enter the employer Agreement ID when required for the apprenticeship contract.
          </span>}</label>;
      })}{requireReason && (!routine || evidenceNeeded) && <label className={`${label} sm:col-span-2`}>Reason for change<textarea required
        className={`${input} mt-1`} rows={2} value={reason} onChange={event => setReason(event.target.value)} /></label>}
        {error && <p role="alert" className="text-red-700 sm:col-span-2">{error}</p>}</div>
      <footer className="flex justify-end gap-2 border-t border-foreground-100 p-4"><button type="button" className={btnSecondary} onClick={onClose}>Cancel</button>
        <button className={btnPrimary} disabled={busy}>{busy ? 'Saving…' : routine ? 'Save' : 'Save record'}</button></footer>
    </form>
  </dialog>;
}

export function ReportingCorrectionEditor({ snapshot, beforeSnapshot, onChange, busy }: {
  snapshot: Row; beforeSnapshot: Row; onChange: (change: CorrectionChange) => Promise<void>; busy: boolean;
}) {
  const [editing, setEditing] = useState<{ group: string; row: Row | null; episodeId: string | null; aimId: string | null; context?: IlrReferenceContext } | null>(null);
  const [groupEdit, setGroupEdit] = useState<{ episodeId: string; aimId: string; group: string;
    values: Record<string, string>; original: Row; context: IlrReferenceContext; administrativeError: boolean } | null>(null);
  const [addEpisode, setAddEpisode] = useState(false);
  const [episodeForm, setEpisodeForm] = useState({ mode: 'transfer', predecessor_id: '', learning_start_date: '' });
  const [addAimTo, setAddAimTo] = useState<string | null>(null);
  const [aimForm, setAimForm] = useState({ aim_type: '3', learn_aim_ref: '', start_date: '',
    planned_end_date: '', standard_code: '1' });
  const [error, setError] = useState('');
  const episodes = asRows(snapshot.episodes);
  const review = changesBetween(beforeSnapshot, snapshot).slice(0, 60);
  async function save(change: CorrectionChange) {
    setError(''); try { await onChange(change); return true; }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Correction could not be saved.'); return false; }
  }
  const learnerGroups = [
    ['learner_fam_records', 'Learner FAM'], ['provider_learner_monitoring_records', 'Provider learner monitoring'],
    ['employment_records', 'Employment and Agreement ID'], ['health_records', 'Health conditions'],
    ['prior_attainment_records', 'Evidenced prior attainment'],
  ] as const;
  return <div className="space-y-5">
    <div className="flex flex-wrap justify-end gap-2"><button type="button" className={btnSecondary} disabled={busy || !episodes.length}
      onClick={() => { setEpisodeForm(current => ({ ...current, predecessor_id: text(episodes.at(-1)?.episode_id) })); setAddEpisode(true); }}>Add restart or transfer episode</button></div>
    <section id="reporting-learner" tabIndex={-1} className="rounded-xl border border-foreground-200 p-4"><h4 className="font-heading text-[14px] font-semibold">Learner details</h4>
      <p className="mt-2 text-[12px] text-foreground-600">Reference {text((snapshot.learner as Row | undefined)?.learn_ref_number)} · ULN {text((snapshot.learner as Row | undefined)?.uln) || 'Not recorded'}. Identity changes must be reviewed in their source records.</p>
      <p className="mt-1 text-[12px] text-foreground-600">Name: {text((snapshot.learner as Row | undefined)?.given_names) || 'Not recorded'} {text((snapshot.learner as Row | undefined)?.family_name) || 'Not recorded'} · Date of birth: {text((snapshot.learner as Row | undefined)?.date_of_birth) || 'Not recorded'}. Correct missing identity facts in the learner source, then reconcile and seal a new reporting revision.</p>
      <form className="mt-3 flex flex-wrap items-end gap-3" onSubmit={event => { event.preventDefault(); const value = new FormData(event.currentTarget).get('qualification');
        void save({ kind: 'prior_attainment', episode_id: null, aim_id: null, record_id: null, field: 'highest_qualification', value: text(value) }); }}>
        <label className={`${label} min-w-[12rem] flex-1`}>Highest qualification<input name="qualification" className={`${input} mt-1`}
          defaultValue={text((snapshot.prior_attainment as Row | undefined)?.highest_qualification)} /></label>
        <button className={btnSecondary} disabled={busy}>Save attainment</button></form>
      {learnerGroups.map(([group, heading]) => <div id={`reporting-group-${group}`} tabIndex={-1} key={group} className="mt-4 border-t border-foreground-100 pt-3">
        <div className="flex flex-wrap items-center justify-between gap-2"><h5 className="text-[13px] font-semibold">{heading}</h5>
          <button type="button" className={btnSecondary} disabled={busy} onClick={() => setEditing({ group, row: null, episodeId: null, aimId: null })}>Add record</button></div>
        {asRows(snapshot[group]).length ? <ul className="mt-2 space-y-2">{asRows(snapshot[group]).map(row => <li id={`reporting-record-${text(row.id)}`} tabIndex={-1} key={text(row.id)} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-foreground-100 p-2 text-[12px]">
          <span>{[row.type, row.code, row.occurrence, row.value, row.employmentStatusCode, row.agreementIdentifier, row.level, row.date_applies].filter(Boolean).map(text).join(' · ') || text(row.id)}</span>
          <span className="flex gap-2"><button type="button" className={btnSecondary} onClick={() => setEditing({ group, row, episodeId: null, aimId: null })}>Edit</button>
            <button type="button" className={btnSecondary} onClick={() => void save({ kind: 'learner_remove', episode_id: null, aim_id: null,
              record_id: text(row.id), field: group, value: null })}>Remove</button></span></li>)}</ul>
          : <p className="mt-2 text-[12px] text-foreground-600">No records.</p>}</div>)}
    </section>
    {episodes.map(episode => <section key={text(episode.episode_id)} className="rounded-xl border border-foreground-200 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2"><h4 className="font-heading text-[15px] font-semibold">Episode {text(episode.episode_number)}
        {episode.restart_of_id ? ' · Restart' : episode.transfer_of_id ? ' · Transfer' : ''}</h4>
        <button type="button" className={btnSecondary} disabled={busy} onClick={() => {
          setAddAimTo(text(episode.episode_id)); setAimForm(current => ({ ...current,
            aim_type: asRows(episode.aims).some(row => row.aim_type === '1') ? '3' : '1',
            start_date: text((episode.fields as Row | undefined)?.learning_start_date) }));
        }}>Add learning aim</button></div>
      {Boolean(episode.transfer_of_id) && <fieldset className="mt-3 rounded-lg border border-foreground-100 p-3 text-[12px]"><legend className="font-semibold">Continuing components from the prior episode</legend>
        {asRows(episodes.find(row => row.episode_id === episode.transfer_of_id)?.aims).filter(row => row.aim_type === '3').map(row => {
          const selected = Array.isArray(episode.continuing_component_ids) && episode.continuing_component_ids.includes(row.logical_aim_id);
          return <label key={text(row.logical_aim_id)} className="mt-2 flex items-center gap-2"><input type="checkbox" checked={Boolean(selected)} onChange={event => {
            const current = (episode.continuing_component_ids as string[] | undefined) || [];
            void save({ kind: 'episode_continuing', episode_id: text(episode.episode_id), aim_id: null, record_id: null,
              field: 'continuing_component_ids', value: event.target.checked ? [...current, text(row.logical_aim_id)] : current.filter(id => id !== row.logical_aim_id) });
          }} />Aim {text(row.aim_seq_number)} · {text(row.learn_aim_ref)}</label>;
        })}</fieldset>}
      {asRows(episode.aims).map(aim => {
        const context: IlrReferenceContext = { year: text(snapshot.collection_year), start_date: text(aim.start_date),
          funding_model: text(aim.funding_model), programme_type: text(aim.programme_type),
          aim_type: text(aim.aim_type), completion_status: text(aim.completion_status), standard_code: text(aim.standard_code) };
        return <article id={`reporting-aim-${text(aim.logical_aim_id)}`} tabIndex={-1} key={text(aim.logical_aim_id)} className="mt-4 border-t border-foreground-100 pt-4">
          <h5 className="font-heading text-[14px] font-semibold">{aim.aim_type === '1' ? 'Programme' : 'Component'} aim {text(aim.aim_seq_number)} · {text(aim.learn_aim_ref)}</h5>
          {aimGroups.map(group => <section key={group.id} className="mt-3 rounded-lg border border-foreground-100 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2"><h6 className="text-[13px] font-semibold">{group.heading}</h6>
              <button type="button" className={btnSecondary} disabled={busy} onClick={() => setGroupEdit({
                episodeId: text(episode.episode_id), aimId: text(aim.logical_aim_id), group: group.id,
                values: Object.fromEntries(group.fields.map(([field]) => [field, text(aim[field])])),
                original: aim, context, administrativeError: false,
              })}>Edit {group.heading.toLowerCase()}</button></div>
            <dl className="mt-2 grid gap-x-4 sm:grid-cols-2">{group.fields.map(([field, heading]) => <div key={field} className="border-b border-foreground-100 py-1.5 text-[12px]">
              <dt className="text-foreground-600">{heading}</dt><dd className="font-medium">{ukDate(aim[field]) || 'Not recorded'}
                {codeFields.has(field) && aim[field] ? <CodeDescription field={field as IlrReferenceField} value={text(aim[field])} context={context} /> : null}</dd></div>)}</dl>
          </section>)}
          {childGroups.map(([group, heading]) => <div id={`reporting-aim-group-${text(aim.logical_aim_id)}-${group}`} tabIndex={-1} key={group} className="mt-3"><div className="flex items-center justify-between gap-2"><h6 className="text-[13px] font-semibold">{heading}</h6>
            <button type="button" className={btnSecondary} onClick={() => setEditing({ group, row: null, episodeId: text(episode.episode_id), aimId: text(aim.logical_aim_id), context })}>Add</button></div>
            {asRows(aim[group]).map(row => <div id={`reporting-record-${text(row.id)}`} tabIndex={-1} key={text(row.id)} className="mt-2 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-foreground-100 p-2 text-[12px]">
              <span>{[row.type, row.code, row.occurrence, row.value].filter(value => value !== undefined && value !== '').map(text).join(' · ')}
                {row.amount != null ? ` · ${group === 'financial_records' ? pounds(row.amount) : text(row.amount)}` : ''}</span>
              <span className="flex gap-2"><button type="button" className={btnSecondary} onClick={() => setEditing({ group, row, episodeId: text(episode.episode_id), aimId: text(aim.logical_aim_id), context })}>Edit</button>
                <button type="button" className={btnSecondary} onClick={() => void save({ kind: 'child_remove', episode_id: text(episode.episode_id), aim_id: text(aim.logical_aim_id),
                  record_id: text(row.id), field: group, value: null })}>Remove</button></span></div>)}</div>)}
        </article>;
      })}
    </section>)}
    <section className="rounded-xl border border-foreground-200 bg-background-100 p-4"><h4 className="font-heading text-[14px] font-semibold">Review changes before sealing</h4>
      {!review.length ? <p className="mt-2 text-[12px]">No changes since this correction workspace opened.</p>
        : <div className="mt-3 overflow-x-auto"><table className="w-full min-w-[28rem] text-left text-[12px]"><thead><tr className="border-b border-foreground-400 bg-foreground-100 text-foreground-900"><th className="px-2 py-2 pr-3">Field</th><th className="px-2 py-2 pr-3">Before</th><th className="px-2 py-2">After</th></tr></thead>
          <tbody>{review.map((item, index) => <tr key={`${item.path}:${index}`} className="border-b border-foreground-100 align-top"><th className="py-2 pr-3 font-medium">{item.path}</th>
            <td className="break-words py-2 pr-3">{item.before}</td><td className="break-words py-2">{item.after}</td></tr>)}</tbody></table></div>}
    </section>
    {error && <p role="alert" className="text-[12px] text-red-700">{error}</p>}
    {editing && <RecordDialog group={editing.group} row={editing.row} context={editing.context} onClose={() => setEditing(null)}
      onSave={values => onChange({ kind: editing.aimId ? 'child_upsert' : 'learner_upsert', episode_id: editing.episodeId,
        aim_id: editing.aimId, record_id: editing.row ? text(editing.row.id) : null, field: editing.group, value: values })} />}
    {groupEdit && <dialog ref={element => { if (element && !element.open) element.showModal(); }} aria-label={`Edit ${aimGroups.find(group => group.id === groupEdit.group)?.heading}`}
      className="w-[min(94vw,34rem)] rounded-2xl border border-foreground-200 bg-background-50 p-5 shadow-2xl backdrop:bg-foreground-900/40">
      <form onSubmit={event => { event.preventDefault(); const fields = Object.fromEntries(Object.entries(groupEdit.values)
        .filter(([field, value]) => value !== text(groupEdit.original[field])));
        if (!Object.keys(fields).length) return;
        void save({ kind: 'aim_fields', episode_id: groupEdit.episodeId, aim_id: groupEdit.aimId,
          record_id: null, field: groupEdit.group, value: { fields,
            basis: groupEdit.administrativeError ? 'administrative_error' : null } }).then(saved => { if (saved) setGroupEdit(null); }); }}>
        <h4 className="font-heading text-[16px] font-semibold">Edit {aimGroups.find(group => group.id === groupEdit.group)?.heading}</h4>
        <div className="mt-4 grid max-h-[65vh] gap-4 overflow-y-auto sm:grid-cols-2">{aimGroups.find(group => group.id === groupEdit.group)?.fields.map(([field, heading]) =>
          field === 'learn_aim_ref' ? <LarsAimField key={field} context={groupEdit.context} value={groupEdit.values[field]}
            onChange={value => setGroupEdit({ ...groupEdit, values: { ...groupEdit.values, [field]: value } })} />
          : codeFields.has(field) ? <IlrReferenceFieldControl key={field} field={field as IlrReferenceField} context={groupEdit.context}
            label={heading} value={groupEdit.values[field]} onChange={value => setGroupEdit({ ...groupEdit,
              values: { ...groupEdit.values, [field]: value } })} />
          : <label key={field} className={label}>{heading}<input className={`${input} mt-1`}
              type={field.endsWith('_date') ? 'date' : 'text'} value={groupEdit.values[field]}
              onChange={event => setGroupEdit({ ...groupEdit, values: { ...groupEdit.values, [field]: event.target.value } })} /></label>)}</div>
        {groupEdit.group === 'learning_start' && (['start_date', 'planned_end_date'] as const).some(field =>
          groupEdit.values[field] !== text(groupEdit.original[field])) && <label className="mt-4 flex items-start gap-2 text-[12px]">
          <input type="checkbox" checked={groupEdit.administrativeError} onChange={event => setGroupEdit({ ...groupEdit, administrativeError: event.target.checked })} />
          I am correcting an original administrative error. The reason and evidence are recorded in this correction.</label>}
        <div className="mt-5 flex justify-end gap-2"><button type="button" className={btnSecondary} onClick={() => setGroupEdit(null)}>Cancel</button>
          <button className={btnPrimary} disabled={busy || (groupEdit.group === 'learning_start' &&
            (['start_date', 'planned_end_date'] as const).some(field => groupEdit.values[field] !== text(groupEdit.original[field]))
            && !groupEdit.administrativeError)}>Save section</button></div>
      </form></dialog>}
    {addEpisode && <dialog ref={element => { if (element && !element.open) element.showModal(); }} aria-label="Add restart or transfer episode"
      className="w-[min(94vw,34rem)] rounded-2xl border border-foreground-200 bg-background-50 p-5 shadow-2xl backdrop:bg-foreground-900/40">
      <form onSubmit={event => { event.preventDefault(); void save({ kind: 'episode_add', episode_id: null, aim_id: null, record_id: null,
        field: 'episodes', value: episodeForm }).then(saved => { if (saved) setAddEpisode(false); }); }}>
        <h4 className="font-heading text-[16px] font-semibold">Add a reporting episode</h4>
        <div className="mt-4 grid gap-3"><label className={label}>Reason for new episode<select className={`${input} mt-1`} value={episodeForm.mode}
          onChange={event => setEpisodeForm({ ...episodeForm, mode: event.target.value })}><option value="transfer">Transfer</option><option value="restart">Restart after agreed break</option></select></label>
          <label className={label}>Prior episode<select className={`${input} mt-1`} value={episodeForm.predecessor_id}
            onChange={event => setEpisodeForm({ ...episodeForm, predecessor_id: event.target.value })}>{episodes.map(row => <option key={text(row.episode_id)} value={text(row.episode_id)}>Episode {text(row.episode_number)}</option>)}</select></label>
          <label className={label}>Learning start date<input required type="date" className={`${input} mt-1`} value={episodeForm.learning_start_date}
            onChange={event => setEpisodeForm({ ...episodeForm, learning_start_date: event.target.value })} /></label></div>
        <div className="mt-5 flex justify-end gap-2"><button type="button" className={btnSecondary} onClick={() => setAddEpisode(false)}>Cancel</button>
          <button className={btnPrimary} disabled={busy}>Add episode</button></div></form></dialog>}
    {addAimTo && (() => {
      const episode = episodes.find(row => row.episode_id === addAimTo);
      const programme = asRows(episode?.aims).find(row => row.aim_type === '1');
      const context: IlrReferenceContext = { year: text(snapshot.collection_year), start_date: aimForm.start_date,
        funding_model: '36', programme_type: '25', aim_type: aimForm.aim_type, standard_code: aimForm.standard_code };
      return <dialog ref={element => { if (element && !element.open) element.showModal(); }} aria-label="Add learning aim"
        className="w-[min(94vw,36rem)] rounded-2xl border border-foreground-200 bg-background-50 p-5 shadow-2xl backdrop:bg-foreground-900/40">
        <form onSubmit={event => { event.preventDefault(); void save({ kind: 'aim_add', episode_id: addAimTo, aim_id: null, record_id: null,
          field: 'aims', value: { ...aimForm, learn_aim_ref: aimForm.aim_type === '1' ? 'ZPROG001' : aimForm.learn_aim_ref,
            parent_id: aimForm.aim_type === '3' ? programme?.logical_aim_id : null,
            funding_model: '36', programme_type: '25' } }).then(saved => { if (saved) setAddAimTo(null); }); }}>
          <h4 className="font-heading text-[16px] font-semibold">Add {aimForm.aim_type === '1' ? 'programme' : 'component'} aim</h4>
          <div className="mt-4 grid gap-3"><p className="text-[12px]">Funding model 36 · Programme type 25. Sequence and stable ID are assigned when the candidate is sealed.</p>
            {aimForm.aim_type === '1' ? <p className="text-[12px]">Programme reference: ZPROG001</p>
              : <LarsAimField context={context} value={aimForm.learn_aim_ref} onChange={value => setAimForm({ ...aimForm, learn_aim_ref: value })} />}
            <label className={label}>Standard code<input required className={`${input} mt-1`} value={aimForm.standard_code}
              onChange={event => setAimForm({ ...aimForm, standard_code: event.target.value })} /></label>
            <label className={label}>Learning start<input required type="date" className={`${input} mt-1`} value={aimForm.start_date}
              onChange={event => setAimForm({ ...aimForm, start_date: event.target.value })} /></label>
            <label className={label}>Planned end<input required type="date" className={`${input} mt-1`} value={aimForm.planned_end_date}
              onChange={event => setAimForm({ ...aimForm, planned_end_date: event.target.value })} /></label></div>
          <div className="mt-5 flex justify-end gap-2"><button type="button" className={btnSecondary} onClick={() => setAddAimTo(null)}>Cancel</button>
            <button className={btnPrimary} disabled={busy}>Add aim</button></div></form></dialog>;
    })()}
  </div>;
}
