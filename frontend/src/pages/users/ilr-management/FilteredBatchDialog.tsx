import { LEARNER_STATUS_LABELS } from '@/lib/learnerStatusLabels';
import { useEffect, useRef, useState } from 'react';
import { ReportingReadiness } from '@/features/learner-ilr/ReportingReadiness';
import { btnPrimary, btnSecondary } from '../components/ui';

const field = 'mt-1 block w-full rounded-lg border border-foreground-200 bg-background-50 px-3 py-2 font-normal';
const url = '/enrolment_api/ilr/batches/';
const pageSize = 20;
const totals = { matching: 'Matching learners', eligible: 'Eligible for export', not_ready: 'Not ready',
  excluded: 'Excluded', included: 'To include' } as const;

type Preview = {
  counts: Record<keyof typeof totals, number>;
  learners: { id: number; username: string; programme: string | null; programme_status: string;
    ready: boolean; excluded: boolean; included: boolean; forced: boolean; blockers: string[] }[];
  preview_digest: string;
  reporting_setup: string | null;
};

function Choices({ label, all, options, selected, onChange, searchable }: {
  label: string; all: string; options: string[]; selected: string[]; onChange: (values: string[]) => void; searchable?: boolean;
}) {
  const [search, setSearch] = useState('');
  const visible = options.filter(option => option.toLowerCase().includes(search.trim().toLowerCase()));
  return <fieldset className="min-w-0">
    <legend className="font-semibold">{label}{selected.length > 0 && ` (${selected.length})`}</legend>
    {searchable && <input type="search" aria-label="Search programmes" placeholder="Search programmes"
      className={field} value={search} onChange={event => setSearch(event.target.value)} />}
    <div className="mt-2 max-h-44 overflow-y-auto rounded-xl border border-foreground-200 p-2">
      <label className="flex items-center gap-2 p-1.5 font-medium"><input type="checkbox" checked={!selected.length}
        onChange={() => { onChange([]); setSearch(''); }} />{all}</label>
      {visible.map(value => <label key={value} className="flex items-start gap-2 rounded-lg p-1.5 hover:bg-primary-50">
        <input className="mt-1" type="checkbox" checked={selected.includes(value)}
          onChange={event => onChange(event.target.checked ? [...selected, value] : selected.filter(item => item !== value))} />
        {value}
      </label>)}
      {!visible.length && <p className="p-1.5 text-foreground-600">No matching options</p>}
    </div>
  </fieldset>;
}

export function FilteredBatchDialog({ year, initialPeriod, options, post, onClose, onGenerated }: {
  year: string; initialPeriod: string; options: { programmes: string[]; programme_statuses: string[] };
  post: <T>(url: string, body: object) => Promise<T>; onClose: () => void;
  onGenerated: (batch: { filename: string; learner_count: number }) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [programmes, setProgrammes] = useState<string[]>([]);
  const [statuses, setStatuses] = useState<string[]>([]);
  const [readiness, setReadiness] = useState('all');
  const [period, setPeriod] = useState(initialPeriod);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [page, setPage] = useState(0);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const requestKey = useRef('');
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => { if (element?.open) element.close(); };
  }, []);

  const included = preview?.counts.included ?? 0;
  const canGenerate = included > 0 && included <= 500 && !preview?.reporting_setup;
  async function submit() {
    if (busy || (preview && (!canGenerate || !reason.trim()))) return;
    const body = { year, period, export_type: 'diagnostic_filtered',
      filters: { programmes, programme_statuses: statuses, readiness } };
    setBusy(true); setError('');
    try {
      if (preview) {
        onGenerated(await post(url, { ...body, preview_digest: preview.preview_digest,
          reason: reason.trim(), request_key: requestKey.current }));
      } else {
        const result = await post<Preview>(url + 'preview/', body);
        if (!result?.counts || !result.preview_digest || !Array.isArray(result.learners)
            || result.learners.length !== result.counts.matching) throw new Error('Batch preview unavailable.');
        requestKey.current = crypto.randomUUID();
        setPage(0); setReason(''); setPreview(result);
      }
    } catch (err) { setError(err instanceof Error ? err.message : 'Batch request failed.'); }
    finally { setBusy(false); }
  }

  return <dialog ref={dialog} aria-labelledby="batch-title" onCancel={event => busy ? event.preventDefault() : onClose()}
    className="w-[min(95vw,48rem)] rounded-2xl border border-foreground-200 bg-background-50 p-0 text-foreground-900 shadow-2xl backdrop:bg-foreground-900/50">
    <div className="flex max-h-[90dvh] flex-col text-left text-[13px]">
      <header className="border-b border-foreground-200 px-5 py-4">
        <h2 id="batch-title" className="font-heading text-[18px] font-semibold">{preview ? 'Batch preview' : 'Get ILR Batch'}</h2>
        <p className="mt-1 text-foreground-700">Filtered diagnostic XML for local review only. A complete provider return remains blocked.</p>
      </header>
      {!preview ? <fieldset disabled={busy} className="min-h-0 space-y-4 overflow-y-auto p-5">
        <div className="grid gap-3 font-medium sm:grid-cols-3">
          <label>Schema Year<select className={field} value={year} disabled><option value={year}>{year.replace('-', '/')}</option></select></label>
          <label>Return period<select className={field} value={period} onChange={event => setPeriod(event.target.value)}>
            {Array.from({ length: 14 }, (_, index) => <option key={index}>R{String(index + 1).padStart(2, '0')}</option>)}</select></label>
          <label>Reporting Readiness<select className={field} value={readiness} onChange={event => setReadiness(event.target.value)}>
            <option value="all">All</option><option value="ready">Ready</option><option value="not_ready">Not ready</option>
          </select></label>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Choices label="Programme" all="All programmes" options={options.programmes} selected={programmes} onChange={setProgrammes} searchable />
          <Choices label={LEARNER_STATUS_LABELS.programme} all="All statuses" options={options.programme_statuses} selected={statuses} onChange={setStatuses} />
        </div>
      </fieldset> : <div className="min-h-0 space-y-3 overflow-y-auto p-5" key={page}>
        <p className="font-medium">{year.replace('-', '/')} · {period} · {programmes.join(', ') || 'All programmes'} · {statuses.join(', ') || 'All statuses'} · {readiness === 'all' ? 'All readiness levels' : readiness === 'ready' ? 'Ready' : 'Not ready'}</p>
        <dl className="grid grid-cols-2 gap-2 sm:grid-cols-5">{(Object.keys(totals) as (keyof typeof totals)[]).map(key =>
          <div key={key} className="rounded-lg bg-primary-50 px-3 py-2"><dt className="text-[12px] text-foreground-700">{totals[key]}</dt>
            <dd className="text-lg font-semibold text-primary-800">{preview.counts[key]}</dd></div>)}</dl>
        {preview.reporting_setup && <p role="alert">Resolve the provider setup before generating a batch.</p>}
        {included > 500 && <p role="alert">Narrow the filters to include at most 500 learners per diagnostic batch.</p>}
        {!included && <p role="status">No eligible learners to include for this period and selection.</p>}
        <ul className="divide-y divide-foreground-200">{preview.learners.slice(page * pageSize, (page + 1) * pageSize).map(row =>
          <li key={row.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <div className="min-w-0 flex-1 basis-52 break-words"><strong>{row.username}</strong>
              <p className="text-foreground-600">{row.programme || 'No programme'} · {row.programme_status}</p>
              {row.blockers.map((message, i) => <p key={i} className="text-amber-900">{message}</p>)}</div>
            <ReportingReadiness ready={row.ready} learnerId={row.id} year={year} />
            <span className="min-w-24 text-right text-[12px]">{row.forced && 'Force include · '}{row.excluded ? 'Excluded' : row.included ? 'Included' : 'Not included'}</span>
          </li>)}</ul>
        {preview.learners.length > pageSize && <div className="flex items-center justify-between">
          <button type="button" className={btnSecondary} disabled={!page} onClick={() => setPage(page - 1)}>Previous</button>
          Page {page + 1} of {Math.ceil(preview.learners.length / pageSize)}
          <button type="button" className={btnSecondary} disabled={(page + 1) * pageSize >= preview.learners.length} onClick={() => setPage(page + 1)}>Next</button>
        </div>}
        {canGenerate && <label className="block font-medium">Generation reason<input className={field} value={reason} disabled={busy}
          onChange={event => setReason(event.target.value)} required /></label>}
      </div>}
      <footer className="border-t border-foreground-200 px-5 py-3">
        {error && <p role="alert" className="mb-3 text-red-800">{error}</p>}
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className={btnSecondary} disabled={busy} onClick={onClose}>Cancel</button>
          {preview && <button type="button" className={btnSecondary} disabled={busy} onClick={() => { setPreview(null); setError(''); }}>Edit filters</button>}
          <button type="button" className={btnPrimary} disabled={busy || Boolean(preview && (!canGenerate || !reason.trim()))}
            onClick={() => void submit()}>{busy ? 'Checking…' : preview ? 'Generate ILR Batch' : 'Preview Batch'}</button>
        </div>
      </footer>
    </div>
  </dialog>;
}
