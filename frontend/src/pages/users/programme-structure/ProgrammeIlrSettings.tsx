import { useEffect, useId, useState } from 'react';
import { Check, Layers, Target } from 'lucide-react';
import { programmeSettings, type ProgrammeSettings } from '@/features/ilr-reference/template';
import { searchLarsAims } from '@/features/ilr-reference/api';
import { btnPrimary, btnSecondary } from '../components/ui';

const year = '2026-27';
const card = 'min-w-0 rounded-xl border border-foreground-200/70 bg-background-50 p-4 shadow-sm sm:p-5';
const control = 'mt-1 w-full min-w-0 rounded-lg border border-foreground-200 bg-background-50 px-3 py-2 text-[13px] font-normal text-foreground-900 focus-visible:outline-2 focus-visible:outline-primary-500';
const heading = 'flex items-center gap-2 font-heading text-[17px] font-semibold';

function AimCard({ programme = false, code, title, choices, change }: {
  programme?: boolean; code: string; title: string;
  choices?: Record<string, string>; change?: (value: string) => void;
}) {
  const list = useId();
  const Icon = programme ? Target : Layers;
  const fixed = (label: string, value: string) => <label>{label}<select className={control} title={value} disabled>
    <option>{value}</option></select></label>;
  return <section className={card}>
    <div className="mb-4 flex flex-wrap items-center gap-3">
      <h3 className={heading}><Icon className="text-primary-600" size={23} aria-hidden />
        {programme ? 'Programme' : 'Component'} Learning Aim</h3>
      <span className="inline-flex items-center gap-1 rounded-lg bg-primary-50 px-2 py-1 text-xs text-primary-700">
        <Check size={16} aria-hidden />{programme ? 'Default for all learners on this programme' : 'Default component aim for this programme'}</span>
    </div>
    <div className="grid grid-cols-1 gap-x-5 gap-y-3 text-[13px] font-semibold sm:grid-cols-2 xl:grid-cols-3">
      {fixed('Aim type', programme ? '1 — Programme aim' : '3 — Component learning aim within a programme')}
      <label>Learning aim reference<input className={control} readOnly={programme} value={code}
        list={programme ? undefined : list} maxLength={8} onChange={e => change?.(e.target.value.toUpperCase())} />
        {!programme && <datalist id={list}>{Object.entries(choices || {}).map(([ref, name]) =>
          <option value={ref} key={ref}>{name}</option>)}</datalist>}</label>
      <label>Learning aim title<textarea rows={1} className={`${control} block resize-none [field-sizing:content]`} readOnly value={title} title={title} /></label>
      {fixed('Programme type', '25 — Apprenticeship standard')}
      {fixed('Funding model', '36 — Apprenticeships')}
      {fixed('Source of funding', '105 — Adult skills funded')}
      {fixed('Default completion status', '1 — Continuing')}
    </div>
  </section>;
}

export function ProgrammeIlrSettings({ programmeId }: { programmeId: string }) {
  const [data, setData] = useState<ProgrammeSettings>();
  const [code, setCode] = useState('');
  const [choices, setChoices] = useState<Record<string, string>>({});
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setError('');
    programmeSettings(programmeId, year, undefined, controller.signal).then(result => {
      if (!controller.signal.aborted) { setData(result); setCode(result.component); }
    }).catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [programmeId, attempt]);
  const selectedTitle = choices[code];
  useEffect(() => {
    if (!data || code === data.component || code.length < 2 || selectedTitle) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      searchLarsAims(code, { year, funding_model: '36', programme_type: '25', standard_code: data.mapping.standard_code,
        start_date: year.slice(0, 4) + '-08-01' }, controller.signal).then(result => {
        if (!controller.signal.aborted) setChoices(Object.fromEntries(result.options.filter(row => row.code !== 'ZPROG001').map(row => [row.code, row.label])));
      }).catch(e => { if (!controller.signal.aborted) setError(e.message); });
    }, 250);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [code, data, selectedTitle]);
  if (!data) return error ? <section className={card}>
    <h2 className={heading}>ILR Settings</h2>
    <p className="my-3 text-sm text-red-700" role="alert">{error}</p>
    <button className={btnSecondary} type="button" onClick={() => setAttempt(value => value + 1)}>Retry</button>
  </section> : <p role="status">Loading ILR settings…</p>;
  const { mapping, titles } = data;
  return <form className="space-y-4" onSubmit={async e => {
    e.preventDefault(); setSaving(true); setError(''); setSaved(false);
    try {
      const result = await programmeSettings(programmeId, year, { component: code, revision: data.revision });
      setData(result); setCode(result.component); setSaved(true);
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not save ILR settings.'); }
    finally { setSaving(false); }
  }}>
    <div><h2 className="font-heading text-xl font-semibold">ILR Settings</h2>
      <p className="mt-1 text-sm text-foreground-700">These defaults apply to new learner ILR records. Existing learner records keep their saved values.</p></div>
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(18rem,1fr)]">
      <AimCard programme code="ZPROG001" title={titles.ZPROG001} />
      <aside className={card}><h3 className={heading}><Layers size={22} className="text-primary-600" aria-hidden />Programme Mapping</h3>
        <p className="my-3 text-sm text-foreground-600">From Programme Structure</p>
        <dl className="divide-y divide-foreground-100 text-[13px]">
          {[['Assessment organisation', mapping.organisation], ['Registration number', mapping.registration],
            ['Apprenticeship standard code', mapping.standard_code]].map(([label, value]) =>
            <div key={label} className="grid grid-cols-2 gap-3 py-3"><dt className="font-semibold">{label}</dt><dd>{value || 'Not recorded'}</dd></div>)}</dl></aside>
    </div>
    <AimCard code={code} title={titles[code] || choices[code] || ''} choices={choices}
      change={value => { setCode(value); setSaved(false); setError(''); }} />
    {code === data.component && data.warnings.map(message => <p key={message} role="status" className="text-sm text-amber-800">
      {code} · {message}. Official reporting is blocked until resolved.</p>)}
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    <div className="flex flex-wrap items-center justify-end gap-3">
      {saved && <span role="status">ILR settings saved.</span>}
      <button className={btnSecondary} disabled={saving} type="button" onClick={() => { setCode(data.component); setError(''); setSaved(false); }}>Cancel</button>
      <button className={btnPrimary} disabled={saving || !code}>{saving ? 'Saving…' : 'Save ILR settings'}</button>
    </div>
  </form>;
}
