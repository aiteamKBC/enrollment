import { LEARNER_STATUS_LABELS } from '@/lib/learnerStatusLabels';
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { WorkspaceShell } from '@/components/feature/WorkspaceShell';
import { SkeletonBlock, TableBodySkeleton, CardSkeleton, RowsSkeleton } from '@/components/feature/Skeletons';
import { SelectMenu } from '@/components/feature/SelectField';
import { roleNavMap } from '@/mocks/navigation';
import { LearnerReadError, readLearnerJson } from '@/api/learnerRead';
import { prefetchAssessmentSecurity } from '@/features/programme-suitability/api';
import { PROGRAMME_STATUS_OPTIONS } from '@/api/enrolmentUsers';
import { ReportingReadiness } from '@/features/learner-ilr/ReportingReadiness';
import { FilteredBatchDialog } from './FilteredBatchDialog';
import { btnPrimary, btnSecondary } from '../components/ui';

type Candidate = { id: string; number: number; sha256: string };
type Learner = { ready: boolean; id: number; username: string; reference_number: string | null; programme: string | null;
  cohort: string | null; programme_status: string; profile_id: string | null; status: string; candidate: Candidate | null;
  validation: Record<string, number> | null; issues: string[] };
type Batch = { id: string; return_period: string; created_at: string; created_by: string; reason: string;
  filename: string | null; artifact_sha256: string | null; learner_count: number };
type BatchDetail = Batch & { members: { learner_id: number; reference: string; revision_id: string;
  revision_number: number; snapshot_sha256: string; aim_count: number; qa_verified: boolean }[] };
type Summary = { total: number; locally_eligible: number; validation_errors: number;
  incomplete: number; status_counts: Record<string, number> };
type Listing = { learners: Learner[]; page: number; pages: number; total: number; counts: Record<string, number>;
  providers: { id: string; name: string; ukprn: number } | null;
  reporting_setup: 'provider_missing' | 'provider_ambiguous' | 'config_missing' | null; history: Batch[];
  summary: { provider: Summary; filtered: Summary }; options: { programme_statuses: string[]; programmes: string[]; cohorts: string[] };
  full_return: { eligible: false; blockers: string[] } };
type Preview = { eligible: boolean; export_type: string; learners: { learner_id: number; reference: string;
  aim_count: number; eligible: boolean; blockers: string[]; validation: Record<string, number>;
  human_qa_required: boolean }[]; aim_count: number; blockers: string[]; diagnostic_only: boolean };
const base = '/enrolment_api/ilr';
const field = 'w-full rounded-xl border border-foreground-200 bg-background-50 px-3 py-2.5 text-[13px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-500';
const panel = 'rounded-2xl border border-foreground-200/70 bg-background-50 p-5 shadow-sm';
const labels: Record<string, string> = { reporting_not_started: 'Not started', incomplete_records: 'Incomplete',
  blocking_validation_errors: 'Blocking errors', review_required: 'Review required', locally_validated: 'Locally validated',
  qa_verified: 'QA verified', stale_revision: 'Stale revision', included_in_diagnostic_batch: 'In diagnostic batch',
  exclusion_requested: 'Exclusion requested', historical_reconciliation_required: 'Historical reconciliation' };

async function post<T>(url: string, body: object): Promise<T> {
  const csrf = (await prefetchAssessmentSecurity()).csrfToken;
  const response = await fetch(url, { method: 'POST', credentials: 'include', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf }, body: JSON.stringify(body) });
  const result = await response.json().catch(() => null) as (T & { error?: string }) | null;
  if (!response.ok) throw new Error(result?.error || 'ILR request failed.');
  return result as T;
}

export default function IlrManagementPage() {
  const nav = roleNavMap.apprentice;
  const [batchOpen, setBatchOpen] = useState(false);
  const [accessDenied, setAccessDenied] = useState(false);
  const [year, setYear] = useState('2026-27');
  const [period, setPeriod] = useState('R01');
  const [scope, setScope] = useState<'diagnostic_filtered' | 'full_provider'>('diagnostic_filtered');
  const [search, setSearch] = useState('');
  const [programme, setProgramme] = useState('');
  const [cohort, setCohort] = useState('');
  const [programmeStatus, setProgrammeStatus] = useState('');
  const [status, setStatus] = useState('');
  const [filters, setFilters] = useState({ search: '', programme: '', cohort: '', programme_status: '', status: '' });
  const [page, setPage] = useState(1);
  const [listingResult, setListingResult] = useState<{ key: string; year: string; data: Listing } | null>(null);
  const listingKey = JSON.stringify([year, page, filters]);
  const listing = listingResult?.key === listingKey ? listingResult.data : null;
  const providerListing = listingResult?.year === year ? listingResult.data : null;
  const [refreshing, setRefreshing] = useState(false);
  const [listingErrorKey, setListingErrorKey] = useState<string | null>(null);
  const [retryToken, setRetryToken] = useState(0);
  const [selected, setSelected] = useState<Record<string, { profile_id: string; candidate_id: string; candidate_sha256: string }>>({});
  const [preview, setPreview] = useState<Preview | null>(null);
  const [reason, setReason] = useState('');
  const requestKey = useRef(crypto.randomUUID());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const loadingLedger = !listing && listingErrorKey !== listingKey;
  const [message, setMessage] = useState('');
  const [historyDetails, setHistoryDetails] = useState<Record<string, BatchDetail>>({});
  const [historyLoading, setHistoryLoading] = useState<Record<string, boolean>>({});

  const reload = useCallback(async (signal?: AbortSignal) => {
    const query = new URLSearchParams({ year, page: String(page), ...filters });
    setRefreshing(true);
    try {
      const data = await readLearnerJson<Listing>(`${base}/management/?${query}`, { signal });
      if (!signal?.aborted) { setListingResult({ key: listingKey, year, data }); setAccessDenied(false); }
    } finally { if (!signal?.aborted) setRefreshing(false); }
  }, [year, page, filters, listingKey]);
  useEffect(() => { const controller = new AbortController(); setError(''); setListingErrorKey(null);
    void reload(controller.signal).catch(value => { if (!controller.signal.aborted) {
      if (value instanceof LearnerReadError && value.status === 403) setAccessDenied(true);
      else setError(value instanceof Error ? value.message : 'Management data unavailable.');
      setListingErrorKey(listingKey);
    } });
    return () => controller.abort(); }, [reload, listingKey, retryToken]);
  const entries = useMemo(() => Object.values(selected), [selected]);
  function applyFilters(event: FormEvent) { event.preventDefault(); setPage(1);
    setFilters({ search, programme, cohort, programme_status: programmeStatus, status }); setPreview(null); }
  function toggle(row: Learner) {
    if (!row.profile_id || !row.candidate) return;
    const key = String(row.id);
    setSelected(current => { const next = { ...current }; if (next[key]) delete next[key];
      else next[key] = { profile_id: row.profile_id!, candidate_id: row.candidate!.id,
        candidate_sha256: row.candidate!.sha256 }; return next; });
    setPreview(null); requestKey.current = crypto.randomUUID();
  }
  async function action(task: () => Promise<void>) { setBusy(true); setError(''); setMessage('');
    try { await task(); } catch (value) { setError(value instanceof Error ? value.message : 'ILR request failed.'); }
    finally { setBusy(false); } }
  const request = { provider_id: listing?.providers?.id || '', year, period, export_type: scope, entries };
  function previewNow() { void action(async () => {
    const result = await post<Preview>(`${base}/batches/preview/`, request); setPreview(result);
  }); }
  function generateNow() { if (!preview?.eligible || !reason.trim()) return;
    void action(async () => { const row = await post<Batch>(`${base}/batches/`, { ...request, reason, request_key: requestKey.current });
      setMessage(`Diagnostic batch ${row.filename} was stored. ${row.learner_count} learner(s).`);
      await reload(); requestKey.current = crypto.randomUUID(); setPreview(null); }); }
  function decide(row: Learner, decision: 'include' | 'exclude') {
    const explanation = window.prompt(`Reason for ${decision === 'exclude' ? 'requesting exclusion' : 'including'} ${row.username}:`);
    if (!explanation?.trim()) return;
    void action(async () => { await post(`${base.replace('/ilr', '')}/learners/${row.id}/ilr/reporting-profile/${year}/batch-decisions/`,
      { request_key: crypto.randomUUID(), episode_id: null, aim_id: null, decision, reason: explanation });
      setPreview(null); await reload(); });
  }
  async function loadHistory(id: string) {
    if (historyDetails[id] || historyLoading[id]) return;
    setHistoryLoading(current => ({ ...current, [id]: true }));
    try {
      const detail = await readLearnerJson<BatchDetail>(`${base}/batches/${id}/`);
      setHistoryDetails(current => ({ ...current, [id]: detail }));
    } catch (value) { setError(value instanceof Error ? value.message : 'Batch membership unavailable.'); }
    finally { setHistoryLoading(current => ({ ...current, [id]: false })); }
  }

  function readiness(row: Learner) {
    return <ReportingReadiness learnerId={row.id} year={year}
      ready={refreshing || listingErrorKey === listingKey ? null : row.ready} />;
  }

  if (accessDenied) {
    return <WorkspaceShell role="compliance" roleLabel={nav.label} navItems={nav.items}
      workspaceLabel={nav.workspaceLabel} pageTitle="ILR Management" pageSubtitle="2026/27 learner reporting and diagnostic exports"
      userName="Enrolment Officer" userRole="Enrolment Officer">
      <main className="mx-auto max-w-[110rem] px-6 pb-12 pt-5 lg:px-8">
        <section className={panel} role="status">
          <h2 className="font-heading text-[17px] font-semibold">ILR access required</h2>
          <p className="mt-2 text-[13px] text-foreground-700">ILR Management requires an administrator account.</p>
        </section>
      </main>
    </WorkspaceShell>;
  }

  return <WorkspaceShell role="compliance" roleLabel={nav.label} navItems={nav.items}
    workspaceLabel={nav.workspaceLabel} pageTitle="ILR Management" pageSubtitle="2026/27 learner reporting and diagnostic exports"
    userName="Enrolment Officer" userRole="Enrolment Officer">
    <main className="mx-auto max-w-[110rem] space-y-6 px-6 pb-12 pt-5 text-[14px] leading-relaxed text-foreground-900 lg:px-8">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-primary-200 bg-primary-50 px-5 py-4">
        <p className="max-w-3xl text-[13px] text-foreground-700">2026/27 FM36 reporting for newly created learners. Diagnostic subsets are for local review; local validation does not establish government acceptance.</p>
        <button type="button" className={btnPrimary} disabled={!providerListing || busy || refreshing || listingErrorKey === listingKey}
          onClick={() => setBatchOpen(true)}>Get ILR Batch</button>
        {batchOpen && providerListing && <FilteredBatchDialog year={year} initialPeriod={period}
          options={providerListing.options} post={post} onClose={() => setBatchOpen(false)}
          onGenerated={batch => {
            setBatchOpen(false); setPreview(null); setMessage(`Diagnostic batch ${batch.filename} was stored for ${batch.learner_count} learner(s).`);
            setRetryToken(value => value + 1);
          }} />}
      </div>
      {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-[13px] text-red-800">{error}{listingErrorKey === listingKey && <button type="button" className={`${btnSecondary} ml-3`} onClick={() => { setError(''); setRetryToken(value => value + 1); }}>Retry</button>}</p>}
      {message && <p role="status" className="rounded-xl border border-green-200 bg-green-50 p-3 text-[13px] text-green-800">{message}</p>}
      {providerListing?.reporting_setup && <section className={`${panel} border-amber-200 bg-amber-50`} role="status">
        <h2 className="font-heading text-[15px] font-semibold">Reporting setup required</h2>
        <p className="mt-2 text-[13px] text-foreground-700">{providerListing.reporting_setup === 'provider_missing'
          ? 'No reporting identity has been approved. Existing learner records remain available; new reporting profiles and exports require approved setup.'
          : providerListing.reporting_setup === 'provider_ambiguous'
            ? 'More than one reporting identity is approved. Review the internal reporting setup before creating new profiles or exports.'
            : 'No approved reporting configuration currently covers this collection. Existing learner records remain available; export eligibility remains blocked.'}</p>
      </section>}
      <section className={panel} aria-label="Collection and learner filters"><div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <label className="text-[12px] font-medium">Collection year<select className={`${field} mt-1.5`} value={year} onChange={event => setYear(event.target.value)}><option>2026-27</option></select></label>
        <label className="text-[12px] font-medium">Return period<select className={`${field} mt-1.5`} value={period} onChange={event => { setPeriod(event.target.value); setPreview(null); }}>
          {Array.from({ length: 14 }, (_, index) => `R${String(index + 1).padStart(2, '0')}`).map(value => <option key={value}>{value}</option>)}</select></label>
        <div className="text-[12px] font-medium">Export scope<div className="mt-1.5 flex rounded-xl border border-foreground-200 p-1">
          <button type="button" className={`flex-1 rounded-lg px-2 py-2 ${scope === 'diagnostic_filtered' ? 'bg-primary-100 text-primary-800' : ''}`} onClick={() => { setScope('diagnostic_filtered'); setPreview(null); }}>Diagnostic</button>
          <button type="button" className={`flex-1 rounded-lg px-2 py-2 ${scope === 'full_provider' ? 'bg-primary-100 text-primary-800' : ''}`} onClick={() => { setScope('full_provider'); setPreview(null); }}>Full return</button></div></div></div>
        <form onSubmit={applyFilters} className="mt-5 grid gap-3 border-t border-foreground-100 pt-5 sm:grid-cols-2 lg:grid-cols-6">
          <label className="text-[12px] font-medium">Search name or reference<input className={`${field} mt-1.5`} value={search} onChange={event => setSearch(event.target.value)} /></label>
          <div className="text-[12px] font-medium"><span id="ilr-programme-filter-label">Programme</span><SelectMenu className="mt-1.5" size="sm" searchable ariaLabelledBy="ilr-programme-filter-label"
            value={programme} onChange={value => { setProgramme(value); setCohort(''); }} placeholder="All programmes"
            options={[{ value: '', label: 'All programmes' }, ...(providerListing?.options.programmes || []).map(value => ({ value, label: value }))]} /></div>
          <div className="text-[12px] font-medium"><span id="ilr-cohort-filter-label">Cohort</span><SelectMenu className="mt-1.5" size="sm" searchable ariaLabelledBy="ilr-cohort-filter-label"
            value={cohort} onChange={setCohort} placeholder="All cohorts"
            options={[{ value: '', label: 'All cohorts' }, ...(providerListing?.options.cohorts || []).map(value => ({ value, label: value }))]} /></div>
          <label className="text-[12px] font-medium">{LEARNER_STATUS_LABELS.programme}<select className={`${field} mt-1.5`} value={programmeStatus} onChange={event => setProgrammeStatus(event.target.value)}><option value="">All statuses</option>
            {PROGRAMME_STATUS_OPTIONS.map(value => <option key={value} value={value}>{value}</option>)}</select></label>
          <label className="text-[12px] font-medium">Reporting status<select className={`${field} mt-1.5`} value={status} onChange={event => setStatus(event.target.value)}><option value="">All statuses</option>
            {Object.entries(labels).map(([key, value]) => <option key={key} value={key}>{value}</option>)}</select></label>
          <button className={`${btnSecondary} self-end`}>Apply filters</button></form></section>
      <section aria-label="Summary counts" className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
        {([
          ['Apprenticeship learners', providerListing?.summary.provider.total],
          ['In current filter', listing?.summary.filtered.total],
          ['Locally eligible in filter', listing?.summary.filtered.locally_eligible],
          ['Validation errors in filter', listing?.summary.filtered.validation_errors],
          ['Incomplete in filter', listing?.summary.filtered.incomplete],
        ] as const).map(([label, value]) => <div key={label} className={panel}>
          <p className="text-[12px] font-medium text-foreground-600">{label}</p><strong className="mt-1 block min-h-8 font-heading text-[25px] leading-tight">{value ?? (loadingLedger ? <SkeletonBlock className="mt-1 h-7 w-14" /> : '—')}</strong></div>)}
      </section>
      <section className={panel}><div className="flex flex-wrap items-end justify-between gap-2"><div><h2 className="font-heading text-[17px] font-semibold">Learner reporting ledger</h2>
        <p className="mt-1 text-[12px] text-foreground-600">Incomplete and unreconciled learners remain visible. Selection is for a diagnostic subset only.</p>{listing && refreshing && <p role="status" className="mt-1 text-xs text-foreground-600">Refreshing ledger…</p>}</div><span className="text-[12px] text-foreground-600">{entries.length} selected</span></div>
        {providerListing?.summary.provider.total === 0 && <p role="status" className="mt-4 rounded-xl bg-background-100 p-4 text-[13px] text-foreground-700">No apprenticeship learners are available in the enrolment system.</p>}
        <div className="mt-4 space-y-3 md:hidden">{loadingLedger && <div role="status" aria-label="Loading learner ledger" className="space-y-3"><CardSkeleton /><CardSkeleton /><CardSkeleton /></div>}{listing?.learners.map(row => <article key={row.id} className="rounded-xl border border-foreground-200 bg-background-100 p-3 text-[12px]">
          <div className="flex items-start gap-3"><input type="checkbox" className="mt-1" aria-label={`Select ${row.username}`} checked={Boolean(selected[row.id])} disabled={!row.candidate || !row.profile_id || scope === 'full_provider'} onChange={() => toggle(row)} />
            <div className="min-w-0 flex-1"><h3 className="font-semibold text-foreground-900">{row.username}</h3><p className="mt-1 break-all font-mono text-foreground-700">{row.reference_number || 'Reference not assigned'}</p></div></div>
          <div className="mt-3 flex flex-wrap items-center gap-2">{readiness(row)}<span className="rounded-full bg-background-50 px-2 py-1 font-medium">{labels[row.status] || row.status}</span>{row.candidate && <span className="rounded-full bg-background-50 px-2 py-1">Revision {row.candidate.number}</span>}</div>
          <p className="mt-2 text-foreground-600">{row.programme || 'No programme'} · {row.cohort || 'No cohort'} · {LEARNER_STATUS_LABELS.programme}: {row.programme_status}</p>
          <p className="mt-1 text-foreground-600">{row.validation ? `${row.validation.error || 0} errors · ${row.validation.review_required || 0} reviews` : 'No current validation'}{row.issues.length ? ` · ${row.issues.join(' ')}` : ''}</p>
          <div className="mt-3 flex flex-wrap gap-4 border-t border-foreground-200 pt-3"><Link className="font-semibold text-primary-700 underline" to={`/users/${row.id}?tab=ilr&edit=1`}>View ILR</Link>
            {row.profile_id && <button type="button" className="font-semibold text-primary-700 underline" onClick={() => decide(row, row.status === 'exclusion_requested' ? 'include' : 'exclude')}>{row.status === 'exclusion_requested' ? 'Restore inclusion' : 'Request exclusion'}</button>}</div>
        </article>)}{listing && !listing.learners.length && <p className="text-[13px] text-foreground-600">No learners match these filters.</p>}</div>
        <div className="mt-4 hidden overflow-x-auto md:block"><table className="w-full min-w-[64rem] text-left text-[13px]"><thead><tr className="bg-primary-800 text-white"><th className="p-3">Select</th><th className="p-3">Learner</th><th className="p-3">Reference</th><th className="p-3">Programme / cohort</th><th className="p-3">{LEARNER_STATUS_LABELS.programme}</th><th className="p-3">Reporting Readiness</th><th className="p-3">Reporting</th><th className="p-3">Validation / issues</th><th className="p-3">Actions</th></tr></thead>
          <tbody aria-busy={loadingLedger}>{loadingLedger && <TableBodySkeleton rows={6} columns={9} leading={false} />}{listing?.learners.map(row => <tr key={row.id} className="border-b border-foreground-100 align-top"><td className="p-3"><input type="checkbox" aria-label={`Select ${row.username}`} checked={Boolean(selected[row.id])} disabled={!row.candidate || !row.profile_id || scope === 'full_provider'} onChange={() => toggle(row)} /></td>
            <td className="p-3 font-semibold">{row.username}</td><td className="p-3 font-mono">{row.reference_number || '—'}</td><td className="p-3">{row.programme || '—'}<br/><span className="text-foreground-600">{row.cohort || 'No cohort'}</span></td><td className="p-3">{row.programme_status}</td><td className="p-3">{readiness(row)}</td>
            <td className="p-3"><span className="rounded-full bg-foreground-100 px-2 py-1 font-medium">{labels[row.status] || row.status}</span>{row.candidate && <p className="mt-2 text-foreground-600">Revision {row.candidate.number}</p>}</td>
            <td className="p-3">{row.validation ? `${row.validation.error || 0} errors · ${row.validation.review_required || 0} reviews` : 'No current validation'}<p className="mt-1 max-w-[17rem] text-foreground-600">{row.issues.join(' ')}</p></td>
            <td className="p-3"><div className="flex flex-wrap gap-2"><Link className="font-semibold text-primary-700 underline" to={`/users/${row.id}?tab=ilr&edit=1`}>View ILR</Link>
              {row.profile_id && <button type="button" className="font-semibold text-primary-700 underline" onClick={() => decide(row, row.status === 'exclusion_requested' ? 'include' : 'exclude')}>{row.status === 'exclusion_requested' ? 'Restore inclusion' : 'Request exclusion'}</button>}</div></td></tr>)}</tbody></table>
          {listing && !listing.learners.length && <p className="p-5 text-[13px] text-foreground-600">No learners match these filters.</p>}</div>
        <div className="mt-4 flex items-center justify-between text-[12px]"><span>{listing ? `Page ${listing.page} of ${listing.pages}` : loadingLedger ? 'Loading page…' : 'Page unavailable'}</span><div className="flex gap-2">
          <button type="button" className={btnSecondary} disabled={!listing || page <= 1} onClick={() => setPage(page - 1)}>Previous</button>
          <button type="button" className={btnSecondary} disabled={!listing || page >= listing.pages} onClick={() => setPage(page + 1)}>Next</button></div></div></section>
      <section id="get-ilr-batch" className={`${panel} scroll-mt-6`}><h2 className="font-heading text-[18px] font-semibold">Manual batch selection</h2>
        <p className="mt-1 text-[12px] text-foreground-600">Preview exact learner revisions and aims. The server rechecks validation, source evidence and QA before storing the XML.</p>
        {scope === 'full_provider' && <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4 text-[12px] text-amber-900"><strong>Full provider return blocked</strong>
          <ul className="mt-2 list-disc pl-5">{providerListing?.full_return.blockers.map(blocker => <li key={blocker}>{blocker}</li>)}</ul></div>}
        <div className="mt-4 flex flex-wrap gap-2"><button type="button" className={btnSecondary} disabled={busy || !listing?.providers?.id || Boolean(listing?.reporting_setup) || (scope === 'diagnostic_filtered' && !entries.length)} onClick={previewNow}>Preview batch</button>
          {preview && <span className="self-center text-[12px]">{preview.learners.length} learners · {preview.aim_count} aims · {preview.eligible ? 'Eligible diagnostic' : 'Blocked'}</span>}</div>
        {preview && <div className="mt-4 rounded-xl border border-foreground-200 p-4 text-[12px]"><h3 className="font-semibold">Preview and eligibility</h3>
          {preview.blockers.length > 0 && <ul className="mt-2 list-disc space-y-1 pl-5 text-amber-800">{preview.blockers.map((blocker, index) => <li key={`${blocker}:${index}`}>{blocker}</li>)}</ul>}
          {preview.learners.map(row => <div key={row.learner_id} className="mt-3 flex flex-wrap justify-between gap-2 border-t border-foreground-100 pt-3"><span>{row.reference} · {row.aim_count} aims · {row.eligible ? 'eligible' : 'blocked'}</span><Link className="font-semibold text-primary-700 underline" to={`/users/${row.learner_id}?tab=ilr&edit=1`}>Open learner</Link></div>)}</div>}
        {preview?.eligible && scope === 'diagnostic_filtered' && <div className="mt-4 grid gap-3 sm:grid-cols-[1fr_auto]"><label className="text-[12px] font-medium">Generation reason<input className={`${field} mt-1.5`} value={reason} onChange={event => setReason(event.target.value)} required /></label>
          <button type="button" className={`${btnPrimary} self-end`} disabled={busy || !reason.trim()} onClick={generateNow}>Generate diagnostic XML</button></div>}
      </section>
      <section className={panel}><h2 className="font-heading text-[17px] font-semibold">Export and return history</h2>
        <p className="mt-1 text-[12px] text-foreground-600">Stored diagnostic artifacts retain exact bytes. Government submission and receipt tracking are not active.</p>
        <div className="mt-4 space-y-3">{!providerListing && loadingLedger && <RowsSkeleton rows={3} avatar={false} />}{providerListing?.history.map(row => <div key={row.id} className="rounded-xl border border-foreground-200 p-4 text-[13px]">
          <div className="flex flex-wrap items-center justify-between gap-3"><div className="min-w-0"><strong className="break-all">{row.filename}</strong><p className="mt-1 text-foreground-600">{row.return_period} · {row.learner_count} learners · {new Date(row.created_at).toLocaleString('en-GB')} · {row.created_by}</p><p className="mt-1 text-foreground-600">{row.reason}</p></div>
            <a className={btnSecondary} href={`${base}/batches/${row.id}/download/`}>Download exact XML</a></div>
          <details className="mt-3 border-t border-foreground-100 pt-3" onToggle={event => { if (event.currentTarget.open) void loadHistory(row.id); }}>
            <summary className="cursor-pointer font-semibold text-primary-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-500">Exact revision membership</summary>
            {historyLoading[row.id] && <p className="mt-2 text-foreground-600">Loading membership…</p>}
            {historyDetails[row.id] && <div className="mt-3 space-y-3">
              <p className="break-all text-[12px] text-foreground-600">Artifact SHA-256: {historyDetails[row.id].artifact_sha256}</p>
              {historyDetails[row.id].members.map(member => <div key={member.revision_id} className="rounded-lg bg-background-100 p-3 text-[12px]">
                <Link className="font-semibold text-primary-700 underline" to={`/users/${member.learner_id}?tab=ilr&edit=1`}>{member.reference}</Link>
                <p className="mt-1">Revision {member.revision_number} · {member.aim_count} aims · {member.qa_verified ? 'QA verified' : 'No QA decision required'}</p>
                <p className="mt-1 break-all text-foreground-600">Revision ID: {member.revision_id}</p>
                <p className="break-all text-foreground-600">Snapshot SHA-256: {member.snapshot_sha256}</p>
              </div>)}
            </div>}
          </details></div>)}
          {providerListing && !providerListing.history.length && <p className="text-[12px] text-foreground-600">No diagnostic batches generated for this year.</p>}</div></section>
    </main>
  </WorkspaceShell>;
}
