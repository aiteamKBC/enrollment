import { useEffect, useRef, useState, type FormEvent } from 'react';
import { ChevronDown } from 'lucide-react';
import { IlrDependentCodeField, IlrReferenceFieldControl, type IlrReferenceContext } from '@/features/ilr-reference';
import { btnPrimary, btnSecondary } from '@/pages/users/components/ui';
import { mutateAimChild, type AimChildKind, type AimChildRecord, type LearnerAim, type LearnerEpisode } from './api';

const input = 'mt-1.5 w-full rounded-xl border border-foreground-200 bg-background-50 px-3 py-2 text-[13px] focus:border-primary-400 focus:outline-none focus:ring-2 focus:ring-primary-100';
const label = 'block text-[11px] font-semibold uppercase tracking-wide text-foreground-500';

type ChildSection = AimChildKind | 'act';
const sections: { kind: ChildSection; title: string; hint: string }[] = [
  { kind: 'financial', title: 'Apprenticeship financial records', hint: 'Negotiated prices, payments and RPL price reductions. Existing dated prices remain visible.' },
  { kind: 'hours', title: 'Hours records', hint: 'Whole hours. Actual hours on a continuing aim need practical-period completion evidence.' },
  { kind: 'act', title: 'Apprenticeship contract type', hint: 'Dated ACT records for the programme or an applicable English and maths component.' },
  { kind: 'fam', title: 'Funding and monitoring records', hint: 'SOF, restart, enhanced funding, learning support and delivery monitoring.' },
  { kind: 'provider_monitoring', title: 'Provider specified delivery monitoring', hint: 'Optional provider code; do not enter personal data.' },
];

const rowsFor = (aim: LearnerAim, kind: ChildSection) => kind === 'act'
  ? aim.fam_records.filter(row => row.type === 'ACT')
  : kind === 'fam' ? aim.fam_records.filter(row => row.type !== 'ACT')
    : ({ financial: aim.financial_records, hours: aim.hours_records,
      provider_monitoring: aim.provider_monitoring_records })[kind] || [];

const ukDate = (value?: string | null) => value && /^\d{4}-\d{2}-\d{2}$/.test(value)
  ? new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${value}T12:00:00Z`))
  : value || '';
const sourceLabel = (source: string) => ({
  published_template: 'Published template default', staff_entry: 'Staff entry',
  approved_programme: 'Approved Programme', approved_training_plan: 'Approved Training Plan',
  approved_learner_price: 'Approved Learner Price', finalised_rpl_report: 'Finalised RPL Report',
})[source] || source.replaceAll('_', ' ');

function EvidenceDisclosure({ evidence }: { evidence: string }) {
  return <details className="mt-1 max-w-sm text-[12px] text-foreground-600"><summary className="cursor-pointer font-medium">View evidence</summary>
    <p className="mt-1 break-all leading-relaxed">{evidence}</p></details>;
}

function summary(row: AimChildRecord, kind: AimChildKind) {
  if (kind === 'provider_monitoring') return `${row.occurrence} · ${row.value}`;
  return `${row.type} ${row.code}${row.code_label ? ` · ${row.code_label}` : ''}`;
}

const gbp = (value: number) => new Intl.NumberFormat('en-GB', {
  style: 'currency', currency: 'GBP', maximumFractionDigits: 0,
}).format(value);
const amountLabel = (row: AimChildRecord, kind: AimChildKind) => row.amount === undefined ? ''
  : kind === 'financial' ? gbp(row.amount) : `${row.amount.toLocaleString('en-GB')} hours`;

function latestNegotiatedPrices(rows: AimChildRecord[]) {
  if (rows.some(row => row.type === 'TNP' && ['3', '4'].includes(row.code || ''))) return null;
  const selected = ['1', '2'].map(code => rows.filter(row => row.type === 'TNP' && row.code === code)
    .sort((a, b) => (b.date || '').localeCompare(a.date || '') || b.revision - a.revision)[0]).filter(Boolean);
  return selected.length === 2 && selected.every(row => row.amount !== undefined)
    ? { total: selected.reduce((sum, row) => sum + (row.amount || 0), 0),
        confirmed: selected.every(row => ['confirmed', 'reported'].includes(row.state)) } : null;
}

function dates(row: AimChildRecord, kind: AimChildKind) {
  if (kind === 'financial') return ukDate(row.date) || 'Date needed';
  if (kind === 'fam') return [row.date_from, row.date_to].filter(Boolean).map(ukDate).join(' → ') || 'No effective dates';
  return '';
}

function ChildEditor({ aim, episode, learnerId, kind, section, existing, onDone, onClose }: {
  aim: LearnerAim; episode: LearnerEpisode; learnerId: string; kind: AimChildKind; section: ChildSection;
  existing: AimChildRecord | null; onDone: () => Promise<void>; onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [form, setForm] = useState<Record<string, string>>(() => existing ? {
    type: existing.type || '', code: existing.code || '', date: existing.date || '',
    date_from: existing.date_from || '', date_to: existing.date_to || '',
    amount: existing.amount === undefined ? '' : String(existing.amount),
    occurrence: existing.occurrence || '', value: existing.value || '',
    evidence: existing.evidence || '',
  } : { type: kind === 'hours' ? 'HRS' : section === 'act' ? 'ACT' : '', code: '', date: '', date_from: '',
    date_to: '', amount: '', occurrence: '', value: '', evidence: '' });
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const context: IlrReferenceContext = { year: episode.collection_year, start_date: aim.start_date,
    funding_model: aim.funding_model, programme_type: aim.programme_type, aim_type: aim.aim_type,
    completion_status: aim.completion_status, standard_code: aim.standard_code,
    learner_child_record: true, english_maths_component: aim.english_maths_component };
  useEffect(() => { const element = dialog.current; element?.showModal(); return () => { if (element?.open) element.close(); }; }, []);
  const change = (key: string, value: string) => setForm(current => ({ ...current, [key]: value }));
  async function save(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    const fields: Record<string, unknown> = { evidence: form.evidence };
    if (kind === 'financial') Object.assign(fields, { type: form.type, code: form.code, date: form.date, amount: form.amount });
    if (kind === 'hours') Object.assign(fields, { type: form.type, code: form.code, amount: form.amount });
    if (kind === 'fam') Object.assign(fields, { type: form.type, code: form.code, date_from: form.date_from || null, date_to: form.date_to || null });
    if (kind === 'provider_monitoring') Object.assign(fields, { occurrence: form.occurrence, value: form.value });
    try {
      await mutateAimChild(learnerId, aim, kind, existing ? 'edit' : 'add', fields, reason, existing?.id);
      await onDone(); onClose();
    } catch (value) { setError(value instanceof Error ? value.message : 'Could not save the record.'); }
    finally { setBusy(false); }
  }
  return <dialog ref={dialog} onClose={onClose} className="w-[min(94vw,570px)] max-h-[90vh] rounded-2xl border border-foreground-200 bg-background-50 p-0 text-foreground-900 shadow-2xl backdrop:bg-foreground-900/40">
    <form onSubmit={event => void save(event)} className="flex max-h-[90vh] flex-col">
      <header className="border-b border-foreground-100 px-4 py-4 sm:px-6"><h4 className="font-heading text-[18px] font-semibold">{existing ? 'Edit' : 'Add'} {sections.find(item => item.kind === section)?.title}</h4>
        <p className="mt-1 text-[12px] text-foreground-600">Aim {aim.aim_seq_number} · {aim.learn_aim_ref}. Changes create an audit event and update the reporting revision.</p></header>
      <div className="grid gap-4 overflow-y-auto px-4 py-5 sm:grid-cols-2 sm:px-6">
        {kind === 'financial' && <><IlrReferenceFieldControl field="financial_type" context={context} label="Financial type" value={form.type} onChange={value => change('type', value)} required />
          <IlrDependentCodeField field="financial_code" context={context} parentCode={form.type} recordStatus="draft" label="Financial code" value={form.code} onChange={value => change('code', value)} required />
          <label className={label}>Financial record date<input required type="date" lang="en-GB" className={input} value={form.date} onChange={event => change('date', event.target.value)} />{form.date && <span className="mt-1 block text-[12px] font-normal normal-case text-foreground-600">{ukDate(form.date)}</span>}</label>
          <label className={label}>Amount in pounds<input required type="number" min="0" max="99999999" step="1" className={input} value={form.amount} onChange={event => change('amount', event.target.value)} /></label></>}
        {kind === 'hours' && <><IlrReferenceFieldControl field="hours_type" context={context} label="Hours type" value={form.type} onChange={value => change('type', value)} required />
          <IlrDependentCodeField field="hours_code" context={context} parentCode={form.type} recordStatus="draft" label="Hours code" value={form.code} onChange={value => change('code', value)} required />
          <label className={label}>Whole hours<input required type="number" min="0" max="99999999" step="1" className={input} value={form.amount} onChange={event => change('amount', event.target.value)} /></label></>}
        {kind === 'fam' && <>{section === 'act' ? <p className="self-center text-[13px] font-medium text-foreground-700 sm:col-span-2">ACT · Apprenticeship contract type</p>
          : <IlrReferenceFieldControl field="fam_type" context={context} label="Monitoring type" value={form.type} onChange={value => change('type', value)} required />}
          <IlrDependentCodeField field="fam_code" context={context} parentCode={form.type} recordStatus="draft" label={section === 'act' ? 'ACT code' : 'Monitoring code'} value={form.code} onChange={value => change('code', value)} required />
          {(['ACT', 'LSF'].includes(form.type) || form.date_from) && <label className={label}>Date from<input type="date" lang="en-GB" required={['ACT', 'LSF'].includes(form.type)} className={input} value={form.date_from} onChange={event => change('date_from', event.target.value)} />{form.date_from && <span className="mt-1 block text-[12px] font-normal normal-case text-foreground-600">{ukDate(form.date_from)}</span>}</label>}
          {(['ACT', 'LSF'].includes(form.type) || form.date_to) && <label className={label}>Date to<input type="date" lang="en-GB" required={form.type === 'LSF'} className={input} value={form.date_to} onChange={event => change('date_to', event.target.value)} />{form.date_to && <span className="mt-1 block text-[12px] font-normal normal-case text-foreground-600">{ukDate(form.date_to)}</span>}</label>}</>}
        {kind === 'provider_monitoring' && <><IlrReferenceFieldControl field="provider_monitoring_occurrence" context={context} label="Occurrence" value={form.occurrence} onChange={value => change('occurrence', value)} required />
          <label className={label}>Provider code<input required maxLength={20} className={input} value={form.value} onChange={event => change('value', event.target.value)} /></label></>}
        <label className={`${label} sm:col-span-2`}>Source evidence or context {(kind === 'financial' || kind === 'hours' && form.code === '3') ? '· Required' : ''}<textarea required={kind === 'financial' || kind === 'hours' && form.code === '3'} rows={2} maxLength={4000} className={input} value={form.evidence} onChange={event => change('evidence', event.target.value)} /></label>
        <label className={`${label} sm:col-span-2`}>Reason for change · Required<textarea required rows={2} className={input} value={reason} onChange={event => setReason(event.target.value)} /></label>
        {error && <p role="alert" className="text-[12px] text-red-700 sm:col-span-2">{error}</p>}
      </div>
      <footer className="flex justify-end gap-2 border-t border-foreground-100 px-4 py-4 sm:px-6"><button type="button" className={btnSecondary} onClick={() => dialog.current?.close()}>Cancel</button>
        <button type="submit" className={btnPrimary} disabled={busy}>{busy ? 'Saving…' : 'Save record'}</button></footer>
    </form>
  </dialog>;
}

export function AimChildren({ aim, episode, learnerId, onSaved }: {
  aim: LearnerAim; episode: LearnerEpisode; learnerId: string; onSaved: () => Promise<void>;
}) {
  const [editing, setEditing] = useState<{ section: ChildSection; row: AimChildRecord | null } | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const locked = episode.status !== 'draft' || aim.previously_reported || Boolean(aim.reported_at);
  async function remove(kind: AimChildKind, row: AimChildRecord) {
    const reason = window.prompt(`Reason for removing ${summary(row, kind)}:`);
    if (!reason?.trim()) return;
    setBusy(true); setError('');
    try { await mutateAimChild(learnerId, aim, kind, 'delete', null, reason, row.id); await onSaved(); }
    catch (value) { setError(value instanceof Error ? value.message : 'Could not remove the record.'); }
    finally { setBusy(false); }
  }
  return <div className="space-y-4">
    {sections.filter(item => rowsFor(aim, item.kind).length > 0
      || (!['financial', 'hours'].includes(item.kind) || aim.aim_type === '1')
      && (item.kind !== 'act' || aim.aim_type === '1' || aim.english_maths_component)).map(item => {
      const rows = rowsFor(aim, item.kind);
      const price = item.kind === 'financial' ? latestNegotiatedPrices(rows) : null;
      const childKind: AimChildKind = item.kind === 'act' ? 'fam' : item.kind;
      const applicable = (!['financial', 'hours'].includes(item.kind) || aim.aim_type === '1')
        && (item.kind !== 'act' || aim.aim_type === '1' || aim.english_maths_component);
      return <details key={item.kind} className="group rounded-xl border border-foreground-200/70" aria-label={item.title}>
        <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-4 py-3 focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-500 [&::-webkit-details-marker]:hidden">
          <span className="min-w-0"><strong className="font-heading text-[14px] font-semibold text-foreground-900">{item.title}</strong>
            <span className="ml-2 text-[12px] text-foreground-600">{rows.length} record{rows.length === 1 ? '' : 's'}</span></span>
          <ChevronDown size={17} className="shrink-0 transition-transform group-open:rotate-180" aria-hidden /></summary>
        <div className="border-t border-foreground-100 px-4 pb-4"><div className="flex flex-wrap items-center justify-between gap-3 py-3">
          <p className="text-[12px] leading-relaxed text-foreground-600">{item.hint}</p>
          <button type="button" className={btnSecondary} disabled={locked || !applicable || busy} onClick={() => setEditing({ section: item.kind, row: null })}>Add record</button></div>
          {price && <p className="rounded-lg bg-background-100 px-3 py-2 text-[13px] font-medium text-foreground-800">{price.confirmed ? 'Effective initial TNP1 + TNP2' : 'Latest entered TNP1 + TNP2'}: {gbp(price.total)} <span className="font-normal text-foreground-600">· {price.confirmed ? 'superseded rows excluded' : 'draft values need evidence review'}</span></p>}
          {rows.length ? [...new Set(['reported', 'confirmed', 'draft', 'proposed', ...rows.map(row => row.state)])].map(state => {
            const group = rows.filter(row => row.state === state);
            if (!group.length) return null;
            return <div key={state} className="mt-3"><h6 className="text-[12px] font-semibold text-foreground-700">{state === 'proposed' ? 'Proposed template defaults' : state === 'confirmed' ? 'Confirmed records' : state === 'reported' ? 'Reported records' : state === 'draft' ? 'Draft records' : `${state} records`}</h6>
              {['financial', 'hours', 'act'].includes(item.kind) && <div className="mt-2 hidden overflow-x-auto sm:block"><table className="w-full border-collapse text-left text-[12px]"><thead className="border-y border-foreground-200 bg-background-100 text-foreground-900"><tr><th className="px-3 py-2 font-semibold">Code and description</th><th className="px-3 py-2 font-semibold">{item.kind === 'act' ? 'Effective dates' : item.kind === 'financial' ? 'Amount / date' : 'Hours'}</th><th className="px-3 py-2 font-semibold">Source</th><th className="px-3 py-2 text-right font-semibold">Actions</th></tr></thead><tbody>{group.map(row => <tr key={row.id} className="border-b border-foreground-100 align-top"><td className="px-3 py-2"><strong className="font-medium">{summary(row, childKind)}</strong></td><td className="whitespace-nowrap px-3 py-2">{amountLabel(row, childKind)}{dates(row, childKind) && <span className="block text-foreground-600">{dates(row, childKind)}</span>}</td><td className="px-3 py-2 text-foreground-600">{sourceLabel(row.source)}{row.evidence && <EvidenceDisclosure evidence={row.evidence} />}</td><td className="px-3 py-2 text-right">{!locked && applicable && ['draft', 'proposed'].includes(row.state) && <span className="inline-flex gap-1"><button type="button" className={btnSecondary} onClick={() => setEditing({ section: item.kind, row })}>Edit</button><button type="button" className={btnSecondary} disabled={busy} onClick={() => void remove(childKind, row)}>Remove</button></span>}</td></tr>)}</tbody></table></div>}
              <ul className={`mt-1 divide-y divide-foreground-100 ${['financial', 'hours', 'act'].includes(item.kind) ? 'sm:hidden' : ''}`}>{group.map(row => <li key={row.id} className="flex flex-wrap items-center justify-between gap-3 py-3 text-[13px]">
                <div className="min-w-0"><strong className="block text-foreground-900">{summary(row, childKind)}</strong>
                  {amountLabel(row, childKind) && <span className="block font-medium text-foreground-900">{amountLabel(row, childKind)}</span>}
                  {dates(row, childKind) && <span className="text-foreground-600">{dates(row, childKind)}</span>}
                  <p className="mt-1 text-[12px] text-foreground-600">{sourceLabel(row.source)}</p>{row.evidence && <EvidenceDisclosure evidence={row.evidence} />}</div>
                {!locked && applicable && ['draft', 'proposed'].includes(row.state) && <div className="flex gap-2"><button type="button" className={btnSecondary} onClick={() => setEditing({ section: item.kind, row })}>Edit</button>
                  <button type="button" className={btnSecondary} disabled={busy} onClick={() => void remove(childKind, row)}>Remove</button></div>}
              </li>)}</ul></div>;
          }) : <p className="py-3 text-[13px] text-foreground-500">No records yet.</p>}
        </div>
      </details>;
    })}
    {error && <p role="alert" className="text-[12px] text-red-700">{error}</p>}
    {editing && <ChildEditor key={`${editing.section}:${editing.row?.id || 'new'}`} kind={editing.section === 'act' ? 'fam' : editing.section} section={editing.section} existing={editing.row}
      aim={aim} episode={episode} learnerId={learnerId} onDone={onSaved} onClose={() => setEditing(null)} />}
  </div>;
}
