import { FormWorkspaceSkeleton, LoadingPlaceholder, PanelSkeleton, RowsSkeleton } from '@/components/feature/Skeletons';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Filter, RefreshCw, Search, ShieldCheck } from 'lucide-react';
import { AdminPage, StatusBadge } from '@/pages/admin/_shared/AdminPage';
import { contractRequest } from '../httpClient';
import { ContractBuilderWorkspace } from './ContractBuilderWorkspace';
import { ContractCreateDraft } from './ContractCreateDraft';
import { ContractDetailPanel } from './ContractDetailPanel';
import './contractAdmin.css';

export type Summary = { id: string; status: string; revision: number; learner: { id: number; name: string }; organisation: { id: number; name: string }; programmeRef: string | null; programmeName?: string | null; updatedAt: string };
type Correction = { id: string; field: string; original: unknown; proposed: unknown; reason: string; status: string; sensitive: boolean; requestedAt: string; requestedBy: string; decisionNote: string | null; source: Record<string, unknown> };
export type Detail = { id: string; status: string; revision: number; learner: { id: number; name: string; email: string }; organisation: { id: number; name: string }; programme: { ref: string | null; name?: string | null }; existingManager?: { id: string; source: string } | null; conflicts?: { field: string; action: string }[]; outstanding: string[]; sectionConfirmations: Record<string, boolean>; invitations: { id: string; email: string; status: string; createdAt: string; expiresAt: string; attempts?: number; delivery?: string; lastSentAt?: string | null }[]; corrections: Correction[]; audit: { id: number; type: string; at: string; actorEmail: string | null; details: Record<string, unknown> }[]; document?: { issueId: string; sha256: string; issuedAt: string; termsVersion: string }; signatures?: { party: string; name: string; verifiedEmail: string; signedAt: string; pdfSha256: string; termsVersion: string }[]; finalSha256?: string | null };
export type TemplateOverview = { draft: { revision: number; baseVersion: string; content: Record<string, unknown>; updatedAt?: string; updatedBy?: string } | null; current: { id: string; number: number; termsVersion: string; publishedAt: string } | null; versions: { id: string; number: number; termsVersion: string; publishedAt: string; publishedBy?: string; superseded: boolean }[] };
const fmt = (date: string) => new Date(date).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' });
const tone = (status: string): 'ok' | 'warn' | 'bad' | 'neutral' => status === 'completed' || status === 'applied' || status === 'verified' ? 'ok' : status.includes('pending') || status === 'invited' || status === 'approved' ? 'warn' : status === 'revoked' || status === 'stale' || status === 'rejected' ? 'bad' : 'neutral';
const human = (value: string) => ({ draft: 'Draft', invited: 'Awaiting Employer',
  correction_pending: 'Correction Pending', ready_to_issue: 'Awaiting Issue',
  awaiting_employer_signature: 'Awaiting Employer Signature',
  awaiting_provider_signature: 'Awaiting Provider Signature', completed: 'Completed',
  cancelled: 'Cancelled', superseded: 'Superseded' } as Record<string, string>)[value] || value.replaceAll('_', ' ');

export default function ContractAdminPage({ previewData, templateOnly = false, onDirtyChange }: {
  previewData?: { rows: Summary[]; detail: Detail; templates: TemplateOverview };
  templateOnly?: boolean; onDirtyChange?: (dirty: boolean) => void;
}) {
  const preview = Boolean(previewData);
  const linkedId = !preview && !templateOnly && typeof window !== 'undefined' ? new URLSearchParams(window.location.search).get('contractId') : null;
  const initialContractId = linkedId && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(linkedId) ? linkedId : null;
  const [tab, setTab] = useState<'contracts' | 'builder'>(templateOnly ? 'builder' : 'contracts');
  const [query, setQuery] = useState(initialContractId || '');
  const [search, setSearch] = useState(initialContractId || '');
  const [status, setStatus] = useState('');
  const [needsReview, setNeedsReview] = useState(false);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [count, setCount] = useState(previewData?.rows.length ?? 0);
  const [summary, setSummary] = useState({ total: previewData?.rows.length ?? 0, needsReview: previewData?.rows.filter(row => row.status === 'correction_pending').length ?? 0, completed: previewData?.rows.filter(row => row.status === 'completed').length ?? 0 });
  const [statuses, setStatuses] = useState<string[]>([]);
  const [documents, setDocuments] = useState<{ kind: string; issueId: string | null; version: number | null; termsVersion: string | null; issuedAt: string | null; current: boolean }[]>([]);
  const [pdfUrl, setPdfUrl] = useState('');
  const [pdfLabel, setPdfLabel] = useState('');
  const [pdfPage, setPdfPage] = useState(1);
  const [pdfZoom, setPdfZoom] = useState(100);
  const [rows, setRows] = useState<Summary[]>(previewData?.rows ?? []);
  const [detail, setDetail] = useState<Detail | null>(previewData?.detail ?? null);
  const [templates, setTemplates] = useState<TemplateOverview | null>(previewData?.templates ?? null);
  const [selectedId, setSelectedId] = useState<string | null>(previewData?.detail.id ?? initialContractId);
  const [loading, setLoading] = useState(!preview);
  const [hasLoaded, setHasLoaded] = useState(preview);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [link, setLink] = useState('');
  const [content, setContent] = useState<Record<string, unknown> | null>(null);
  const loadedDraftKey = useRef('');
  const readSequence = useRef(0);

  useEffect(() => { const timer = window.setTimeout(() => setSearch(query.trim()), 300); return () => window.clearTimeout(timer); }, [query]);
  useEffect(() => { setPage(1); }, [search, status, needsReview]);

  const reload = useCallback(async () => {
    if (preview) return;
    const read = ++readSequence.current;
    setLoading(true); setError('');
    try {
      if (templateOnly) {
        const templateState = await contractRequest<TemplateOverview>('/admin/templates/');
        if (read !== readSequence.current) return;
        setTemplates(templateState);
        setHasLoaded(true);
        return;
      }
      const params = new URLSearchParams({ page: String(page), pageSize: '25' });
      if (search) params.set('q', search);
      if (status) params.set('status', status);
      if (needsReview) params.set('needsReview', 'true');
      const [contracts, templateState] = await Promise.all([
        contractRequest<{ results: Summary[]; summary: typeof summary; count: number; pages: number; statuses: string[] }>(`/admin/?${params}`), contractRequest<TemplateOverview>('/admin/templates/'),
      ]);
      if (read !== readSequence.current) return;
      setRows(contracts.results); setTemplates(templateState);
      setSummary(contracts.summary ?? { total: contracts.results.length, needsReview: contracts.results.filter(row => row.status === 'correction_pending').length, completed: contracts.results.filter(row => row.status === 'completed').length });
      setCount(contracts.count ?? contracts.results.length); setPages(Math.max(1, contracts.pages ?? 1));
      setStatuses(contracts.statuses ?? Array.from(new Set(contracts.results.map(row => row.status))));
      setHasLoaded(true);
      if (selectedId) {
        const [contract, files] = await Promise.all([contractRequest<Detail>(`/admin/${selectedId}/`), contractRequest<{ documents: typeof documents }>(`/admin/${selectedId}/documents/`)]);
        if (read !== readSequence.current) return;
        setDetail(contract); setDocuments(files.documents);
      }
    } catch (cause) {
      if (read === readSequence.current) setError(cause instanceof Error ? cause.message : 'Could not load contracts.');
    } finally {
      if (read === readSequence.current) setLoading(false);
    }
  }, [preview, templateOnly, selectedId, page, search, status, needsReview]);
  useEffect(() => { void reload(); }, [reload]);
  useEffect(() => {
    const key = templates?.draft ? `${templates.draft.baseVersion}:${templates.draft.revision}` : '';
    if (key !== loadedDraftKey.current) {
      setContent(templates?.draft?.content || null);
      loadedDraftKey.current = key;
    }
  }, [templates?.draft]);
  const filtered = useMemo(() => preview ? rows.filter(row => (!status || row.status === status) &&
    `${row.id} ${row.learner.name} ${row.learner.id} ${row.organisation.name} ${row.programmeRef || ''}`.toLowerCase().includes(query.toLowerCase())) : rows, [preview, rows, query, status]);
  const selected = detail && detail.id === selectedId ? detail : null;
  const draftDirty = Boolean(content && templates?.draft && JSON.stringify(content) !== JSON.stringify(templates.draft.content));
  useEffect(() => { onDirtyChange?.(draftDirty); }, [draftDirty, onDirtyChange]);
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange]);
  const createContract = async (learnerId: number) => {
    if (preview || !templates?.current) return;
    try {
      const created = await contractRequest<Detail>('/admin/', { method: 'POST', body: JSON.stringify({ learnerId, templateVersionId: templates.current.id }) });
      setSelectedId(created.id); setDetail(created);
      setNotice('Draft created from linked learner and organisation records.');
      await reload();
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not create draft.'); throw cause; }
  };
  const choose = async (id: string) => {
    setSelectedId(id); setLink(''); setNotice(''); setPdfUrl('');
    const showDetail = () => window.requestAnimationFrame(() => document.getElementById('cos-contract-detail')?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
    if (previewData) { const row = previewData.rows.find(item => item.id === id); setDetail(id === previewData.detail.id || !row ? previewData.detail : { ...previewData.detail, id, status: row.status, revision: row.revision, learner: { ...row.learner, email: previewData.detail.learner.email }, organisation: row.organisation, programme: { ref: row.programmeRef }, corrections: [], audit: previewData.detail.audit.slice(1), outstanding: [] }); showDetail(); return; }
    try { const [contract, files] = await Promise.all([contractRequest<Detail>(`/admin/${id}/`), contractRequest<{ documents: typeof documents }>(`/admin/${id}/documents/`)]); setDetail(contract); setDocuments(files.documents); showDetail(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not load contract.'); }
  };
  const action = async (path: string, payload: unknown, success: string, method = 'POST') => {
    if (preview) return;
    setError(''); setNotice('');
    try {
      const result = await contractRequest<Record<string, unknown>>(path, { method, body: JSON.stringify(payload) });
      setNotice(typeof result.delivery === 'string' ? result.delivery === 'sent' ? 'Invitation submitted to the configured email service.' : typeof result.message === 'string' ? result.message : 'Invitation Not Sent. Check email configuration or retry.' : success);
      if (typeof result.share_link === 'string') setLink(result.share_link);
      if (typeof result.replacementContractId === 'string') { setSelectedId(result.replacementContractId); setDetail(null); setTab('contracts'); }
      if (typeof result.amendmentContractId === 'string') { setSelectedId(result.amendmentContractId); setDetail(null); setTab('contracts'); }
      await reload();
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Action failed.'); }
  };
  const frame = <div className={`cos-admin${templateOnly ? ' cos-admin-template-only' : ''}`}>
    {import.meta.env.DEV && preview ? <div className="cos-admin-preview"><ShieldCheck size={17} /> Fictional contract records · original incomplete Terms source · no database connection or actions</div> : null}
    {tab === 'contracts' ? <><div className="cos-admin-heading"><div><span className="cos-admin-kicker">ENROLMENT WORKSPACE · CONTRACTS</span><h1>Contract of Services</h1><p>Review drafts, resolve corrections and manage approved template versions.</p></div><button className="cos-admin-soft" type="button" onClick={() => void reload()}><RefreshCw size={16} /> Refresh</button></div>
    <div className="cos-admin-stats"><div><span>Total Contracts</span><strong>{summary.total}</strong></div><div><span>Needs Review</span><strong>{summary.needsReview}</strong></div><div><span>Completed Contracts</span><strong>{summary.completed}</strong></div></div></> : null}
    {!templateOnly && <div className="cos-admin-tabs" role="tablist" aria-label="Contract management">
      {(['contracts', 'builder'] as const).map(item => <button key={item} type="button" role="tab" aria-selected={tab === item} className={tab === item ? 'active' : ''} onClick={() => { if (tab === 'builder' && item !== 'builder' && draftDirty && !window.confirm('Leave Contract Builder with unsaved changes?')) return; setTab(item); }}>{item === 'contracts' ? 'All Contracts' : 'Contract Builder'}</button>)}
    </div>}
    {error ? <div className="cos-admin-alert error" role="alert">{error}</div> : null}
    {notice ? <div className="cos-admin-alert" role="status">{notice}</div> : null}
    {loading && !(tab === 'builder' ? templates : hasLoaded) && <LoadingPlaceholder label={tab === 'builder' ? 'Loading contract template…' : 'Loading contracts…'}>
      {tab === 'builder' ? <FormWorkspaceSkeleton /> : <div className="cos-admin-grid">
        <div className="cos-admin-card"><RowsSkeleton rows={6} avatar={false} /></div><PanelSkeleton />
      </div>}
    </LoadingPlaceholder>}
    {loading && hasLoaded && tab === 'contracts' && <p role="status" className="text-sm text-foreground-600">Updating contracts…</p>}
    {templateOnly && error ? <button className="cos-admin-soft" type="button" onClick={() => void reload()}><RefreshCw size={16} /> Retry contract template</button> : null}
    {(hasLoaded || (!loading && !error)) && tab === 'contracts' ? <div className="cos-admin-grid">
      <section className="cos-admin-card"><div className="cos-admin-card-head"><h2>All Contracts</h2><span>{preview ? filtered.length : count} matching</span></div>
        <ContractCreateDraft preview={preview} enabled={Boolean(templates?.current)} onCreate={createContract} />
        <div className="cos-admin-filters"><label><Search size={15} /><input aria-label="Search contracts" placeholder="Search learner, organisation, programme or contract ID" value={query} onChange={event => setQuery(event.target.value)} /></label><label><Filter size={15} /><select aria-label="Filter by status" value={status} onChange={event => setStatus(event.target.value)}><option value="">All statuses</option>{(preview ? Array.from(new Set(rows.map(row => row.status))) : statuses).map(value => <option key={value} value={value}>{human(value)}</option>)}</select></label></div>
        <label className="cos-admin-check cos-admin-quick-filter"><input type="checkbox" checked={needsReview} onChange={event => setNeedsReview(event.target.checked)} /> Needs My Review</label>
        {filtered.length ? <div className="cos-admin-list" inert={loading || undefined}><table className="cos-admin-table" aria-busy={loading}><thead><tr><th>Learner</th><th>Organisation</th><th>Programme</th><th>Contract Status</th><th>Last Updated</th></tr></thead><tbody>{filtered.map(row => <tr key={row.id} className={selectedId === row.id ? 'selected' : ''}><td><button type="button" onClick={() => void choose(row.id)}><strong>{row.learner.name}</strong><small>Ref {row.id.slice(0, 8).toUpperCase()}</small></button></td><td>{row.organisation.name}</td><td>{row.programmeName || row.programmeRef || 'Programme pending'}</td><td><StatusBadge status={human(row.status)} tone={tone(row.status)} /></td><td>{fmt(row.updatedAt)}</td></tr>)}</tbody></table></div> : !loading && !error && <p className="cos-admin-empty">No contracts match the search.</p>}
        {!preview && pages > 1 ? <nav className="cos-admin-pagination" aria-label="Contracts pages"><button type="button" disabled={page <= 1} onClick={() => setPage(value => value - 1)}>Previous</button><span>Page {page} of {pages}</span><button type="button" disabled={page >= pages} onClick={() => setPage(value => value + 1)}>Next</button></nav> : null}
      </section>
      <section id="cos-contract-detail" className="cos-admin-card cos-admin-detail" aria-busy={loading} inert={loading || undefined}>{selected ? <ContractDetailPanel detail={selected} documents={documents} preview={preview} link={link} onAction={action} onPreview={(url, label) => { setPdfUrl(url); setPdfLabel(label); setPdfPage(1); setPdfZoom(100); }} /> : <div className="cos-admin-empty">Select a contract to review its progress and history.</div>}</section>
    </div> : null}
    {tab === 'builder' && (templates || !loading) ? <div aria-busy={loading} inert={loading || undefined}><ContractBuilderWorkspace templates={templates} content={content} onChange={setContent} preview={preview} onAction={action} onOpenPdf={(url, label) => { setPdfUrl(url); setPdfLabel(label); setPdfPage(1); setPdfZoom(100); }} /></div> : null}
    {pdfUrl ? <div className="cos-admin-pdf-overlay" role="dialog" aria-modal="true" aria-label={`${pdfLabel} preview`}><div className="cos-admin-pdf-viewer" id="cos-admin-pdf-viewer"><div className="cos-admin-pdf-toolbar"><strong>{pdfLabel}</strong><button type="button" onClick={() => setPdfPage(value => Math.max(1, value - 1))}>Previous page</button><span>Page {pdfPage}</span><button type="button" onClick={() => setPdfPage(value => value + 1)}>Next page</button><button type="button" onClick={() => setPdfZoom(value => Math.max(50, value - 25))}>−</button><span>{pdfZoom}%</span><button type="button" onClick={() => setPdfZoom(value => Math.min(200, value + 25))}>+</button><button type="button" onClick={() => void document.getElementById('cos-admin-pdf-viewer')?.requestFullscreen()}>Full screen</button><a href={pdfUrl} download="contract.pdf">Download</a><button type="button" onClick={() => setPdfUrl('')}>Close</button></div><iframe title={pdfLabel} src={`${pdfUrl}#page=${pdfPage}&zoom=${pdfZoom}`} /></div></div> : null}
  </div>;
  return preview || templateOnly ? frame : <AdminPage title="Contracts" subtitle="Contract of Services" icon="ri-file-text-line" heroTitle="Contract management" heroBlurb="Drafts, correction review and approved template versions in one place." compact>{frame}</AdminPage>;
}
