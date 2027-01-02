import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ChevronDown, FileText, Filter, Plus, RefreshCw, Search, ShieldCheck } from 'lucide-react';
import { AdminPage, StatusBadge } from '@/pages/admin/_shared/AdminPage';
import { contractRequest } from '../httpClient';
import type { ContractDraft } from '../types';
import { ContractBuilderWorkspace } from './ContractBuilderWorkspace';
import { ContractCreateDraft } from './ContractCreateDraft';
import { ContractDetailPanel, type ContractDocument } from './ContractDetailPanel';
import './contractAdmin.css';
import type { LegalReviewAssessment } from './LegalReviewSummary';

export type Summary = { id: string; status: string; revision: number; learner: { id: number; name: string }; organisation: { id: number; name: string }; programmeRef: string | null; programmeName?: string | null; createdAt?: string; updatedAt: string; versionNumber?: number };
type ContractVersion = Summary & { versionNumber: number };
type LearnerContracts = Summary & { versions: ContractVersion[] };
type ContractCounts = { total: number; needsReview: number; completed: number };
export type Detail = Pick<ContractDraft, 'representativeHandover'> & { canDiscard?: boolean; currentRepresentativeEmail?: string; id: string; status: string; revision: number; learner: { id: number; name: string; email: string }; organisation: { id: number; name: string }; programme: { ref: string | null; name?: string | null }; existingManager?: { id: string; source: string } | null; conflicts?: { field: string; action: string }[]; outstanding: string[]; sectionConfirmations: Record<string, boolean>; invitations: { id: string; email: string; status: string; createdAt: string; expiresAt: string; attempts?: number; delivery?: string; lastSentAt?: string | null }[]; audit: { id: number; type: string; at: string; actorEmail: string | null; details: Record<string, unknown> }[]; document?: { issueId: string; sha256: string; issuedAt: string; termsVersion: string }; signatures?: { party: string; name: string; verifiedEmail: string; signedAt: string; pdfSha256: string; termsVersion: string }[]; finalSha256?: string | null };
export type TemplateOverview = { draft: { revision: number; baseVersion: string; content: Record<string, unknown>; updatedAt?: string; updatedBy?: string; draftSeriesId?: string | null; snapshotId?: string | null; contentHash?: string; historyReady?: boolean; legalReview?: LegalReviewAssessment } | null; current: { id: string; number: number; termsVersion: string; publishedAt: string } | null; versions: { id: string; number: number; termsVersion: string; publishedAt: string; publishedBy?: string; superseded: boolean }[] };
const fmt = (date: string) => new Date(date).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' });
const tone = (status: string): 'ok' | 'warn' | 'bad' | 'neutral' => status === 'completed' || status === 'applied' || status === 'verified' ? 'ok' : status.includes('pending') || status === 'invited' || status === 'approved' ? 'warn' : status === 'revoked' || status === 'stale' || status === 'rejected' ? 'bad' : 'neutral';
const human = (value: string) => ({ draft: 'Draft', invited: 'Awaiting Employer',
  ready_to_issue: 'Awaiting Issue',
  awaiting_employer_signature: 'Awaiting Employer Signature',
  awaiting_provider_signature: 'Awaiting our signature', completed: 'Completed',
  cancelled: 'Cancelled', superseded: 'Superseded' } as Record<string, string>)[value] || value.replaceAll('_', ' ');
const programmeName = (version: Summary) => version.programmeName || version.programmeRef || 'Programme pending';

const orderVersions = (versions: Summary[]): ContractVersion[] => versions
  .map((version, index) => ({ ...version, versionNumber: version.versionNumber ?? versions.length - index }))
  .sort((first, second) => second.versionNumber - first.versionNumber);

function VersionsButton({ row, expanded, onToggle }: { row: LearnerContracts; expanded: boolean; onToggle: () => void }) {
  const historyId = `cos-contract-versions-${row.learner.id}`;
  const previewId = `${historyId}-preview`;
  const button = useRef<HTMLButtonElement>(null);
  const dismissTimer = useRef(0);
  const [anchor, setAnchor] = useState<DOMRect | null>(null);

  const cancelDismiss = () => window.clearTimeout(dismissTimer.current);
  const showPreview = () => {
    cancelDismiss();
    if (!expanded && button.current) setAnchor(button.current.getBoundingClientRect());
  };
  const dismiss = () => {
    cancelDismiss();
    setAnchor(null);
  };
  const leavePreview = () => {
    cancelDismiss();
    dismissTimer.current = window.setTimeout(() => {
      if (!button.current?.matches(':focus-visible')) setAnchor(null);
    }, 120);
  };

  useEffect(() => () => window.clearTimeout(dismissTimer.current), []);
  useEffect(() => {
    if (!anchor) return;
    const hide = () => setAnchor(null);
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') hide(); };
    window.addEventListener('scroll', hide, true);
    window.addEventListener('resize', hide);
    window.addEventListener('keydown', escape);
    return () => {
      window.removeEventListener('scroll', hide, true);
      window.removeEventListener('resize', hide);
      window.removeEventListener('keydown', escape);
    };
  }, [anchor]);

  const show = Boolean(anchor && !expanded);
  return <>
    <button ref={button} type="button" className="cos-admin-versions-button" aria-expanded={expanded}
      aria-controls={expanded ? historyId : undefined} aria-describedby={show ? previewId : undefined}
      aria-label={`Versions (${row.versions.length}) for ${row.learner.name}`}
      onPointerEnter={event => { if (event.pointerType === 'mouse') showPreview(); }} onPointerLeave={leavePreview}
      onFocus={event => { if (event.currentTarget.matches(':focus-visible')) showPreview(); }} onBlur={dismiss}
      onClick={() => { dismiss(); onToggle(); }}>
      Versions ({row.versions.length}) <ChevronDown size={14} aria-hidden="true" />
    </button>
    {show && anchor && createPortal(<div id={previewId} role="tooltip" className="cos-admin-versions-preview"
      style={{ left: Math.max(8, Math.min(anchor.right - 256, window.innerWidth - 264)),
        ...(window.innerHeight - anchor.bottom < 180 ? { bottom: window.innerHeight - anchor.top } : { top: anchor.bottom }) }}
      onPointerEnter={cancelDismiss} onPointerLeave={leavePreview}>
      <ul>{row.versions.slice(0, 3).map(version => <li key={version.id}>
        <div><strong>Version {version.versionNumber}</strong><time dateTime={version.createdAt || version.updatedAt}>{fmt(version.createdAt || version.updatedAt)}</time></div>
        <StatusBadge status={human(version.status)} tone={tone(version.status)} />
      </li>)}</ul>
    </div>, document.body)}
  </>;
}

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
  const [summary, setSummary] = useState({ total: previewData?.rows.length ?? 0, needsReview: previewData?.rows.filter(row => row.status === 'awaiting_provider_signature').length ?? 0, completed: previewData?.rows.filter(row => row.status === 'completed').length ?? 0 });
  const [statuses, setStatuses] = useState<string[]>([]);
  const [documentResult, setDocumentResult] = useState<{ contractId: string; documents: ContractDocument[] | null; error: string } | null>(null);
  const [detailError, setDetailError] = useState('');
  const [selectionRefresh, setSelectionRefresh] = useState(0);
  const [rows, setRows] = useState<LearnerContracts[]>([]);
  const [expandedLearnerId, setExpandedLearnerId] = useState<number | null>();
  const [detail, setDetail] = useState<Detail | null>(previewData?.detail ?? null);
  const [templates, setTemplates] = useState<TemplateOverview | null>(previewData?.templates ?? null);
  const [selectedId, setSelectedId] = useState<string | null>(previewData?.detail.id ?? initialContractId);
  const [listLoading, setListLoading] = useState(!preview && !templateOnly);
  const [templateLoading, setTemplateLoading] = useState(!preview);
  const [listError, setListError] = useState('');
  const [templateError, setTemplateError] = useState('');
  const [listRefresh, setListRefresh] = useState(0);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [link, setLink] = useState('');
  const [content, setContent] = useState<Record<string, unknown> | null>(null);
  const [createDraftOpen, setCreateDraftOpen] = useState(false);
  const createDraftButton = useRef<HTMLButtonElement>(null);
  const templateRequest = useRef<AbortController | null>(null);
  const loadedDraftKey = useRef('');
  const loadedDraftContent = useRef<Record<string, unknown> | null>(null);

  useEffect(() => {
    const nextSearch = query.trim();
    if (nextSearch === search) return;
    const timer = window.setTimeout(() => { setPage(1); setSearch(nextSearch); }, 300);
    return () => window.clearTimeout(timer);
  }, [query, search]);

  const reloadTemplates = useCallback(async () => {
    if (preview) return;
    templateRequest.current?.abort();
    const controller = new AbortController();
    templateRequest.current = controller;
    const { signal } = controller;
    setTemplateLoading(true);
    setTemplateError('');
    try {
      const result = await contractRequest<TemplateOverview>('/admin/templates/', { signal });
      if (!signal.aborted) {
        setTemplates(result);
        return result;
      }
    } catch (cause) {
      if (!signal.aborted) setTemplateError(cause instanceof Error ? cause.message : 'Could not load the contract template.');
    } finally {
      if (!signal.aborted) setTemplateLoading(false);
    }
  }, [preview]);
  useEffect(() => {
    void reloadTemplates();
    return () => templateRequest.current?.abort();
  }, [reloadTemplates]);
  useEffect(() => {
    if (preview || templateOnly) return;
    const controller = new AbortController();
    const { signal } = controller;
    const params = new URLSearchParams({ page: String(page), pageSize: '20', groupByLearner: 'true' });
    if (search) params.set('q', search);
    if (status) params.set('status', status);
    if (needsReview) params.set('needsReview', 'true');
    setListLoading(true);
    setListError('');
    void contractRequest<{ results: (Summary & { versions?: Summary[] })[]; summary: ContractCounts; pages: number; statuses: string[] }>(`/admin/?${params}`, { signal }).then(result => {
      if (signal.aborted) return;
      const lastPage = Math.max(1, result.pages || 1);
      if (page > lastPage) { setPage(lastPage); return; }
      setRows(result.results.map(row => ({ ...row, versions: orderVersions(row.versions?.length ? row.versions : [row]) })));
      if (result.summary) setSummary(result.summary);
      setPages(lastPage);
      setStatuses(result.statuses ?? []);
    }, cause => {
      if (!signal.aborted) setListError(cause instanceof Error ? cause.message : 'Could not load contracts.');
    }).finally(() => { if (!signal.aborted) setListLoading(false); });
    return () => controller.abort();
  }, [preview, templateOnly, page, search, status, needsReview, listRefresh]);
  useEffect(() => {
    if (preview || templateOnly || !selectedId) return;
    const controller = new AbortController();
    const { signal } = controller;
    const path = `/admin/${selectedId}/`;
    setDetailError('');
    setDocumentResult(null);

    void contractRequest<Detail>(path, { signal }).then(contract => {
      if (!signal.aborted) setDetail(contract);
    }, cause => {
      if (signal.aborted) return;
      setDetail(null);
      setDetailError(cause instanceof Error ? cause.message : 'Request failed.');
    });
    void contractRequest<{ documents: ContractDocument[] }>(`${path}documents/`, { signal }).then(files => {
      if (!signal.aborted) setDocumentResult({ contractId: selectedId, documents: files.documents, error: '' });
    }, cause => {
      if (signal.aborted) return;
      setDocumentResult({ contractId: selectedId, documents: null, error: cause instanceof Error ? cause.message : 'Request failed.' });
    });

    return () => controller.abort();
  }, [preview, templateOnly, selectedId, selectionRefresh]);
  useEffect(() => {
    const key = templates?.draft ? `${templates.draft.draftSeriesId || templates.draft.baseVersion}:${templates.draft.revision}` : '';
    if (key !== loadedDraftKey.current) {
      const serverContent = templates?.draft?.content || null;
      setContent(current => current && loadedDraftContent.current && serverContent
        && JSON.stringify(current) !== JSON.stringify(loadedDraftContent.current)
        && JSON.stringify(current) !== JSON.stringify(serverContent) ? current : serverContent);
      loadedDraftKey.current = key;
      loadedDraftContent.current = serverContent;
    }
  }, [templates?.draft]);
  const filtered = useMemo(() => {
    if (!previewData) return rows;
    const groups = new Map<number, Summary[]>();
    for (const row of previewData.rows) {
      const group = groups.get(row.learner.id);
      if (group) group.push(row);
      else groups.set(row.learner.id, [row]);
    }
    return [...groups.values()]
      .filter(versions => versions.some(version =>
        (!status || version.status === status) && (!needsReview || version.status === 'awaiting_provider_signature')
        && `${version.id} ${version.learner.name} ${version.organisation.name} ${programmeName(version)} ${version.programmeRef || ''}`.toLowerCase().includes(query.toLowerCase())))
      .map(group => {
        const versions = orderVersions(group);
        return { ...versions[0], versions, updatedAt: versions.reduce((latest, version) => version.updatedAt > latest ? version.updatedAt : latest, versions[0].updatedAt) };
      });
  }, [previewData, rows, query, status, needsReview]);
  const selected = detail && detail.id === selectedId ? detail : null;
  const openLearnerId = expandedLearnerId === undefined
    ? filtered.find(row => row.versions.some(version => version.id === selectedId))?.learner.id
    : expandedLearnerId;
  const selectedDocuments = documentResult?.contractId === selectedId ? documentResult : null;
  const draftDirty = Boolean(content && templates?.draft && JSON.stringify(content) !== JSON.stringify(templates.draft.content));
  useEffect(() => { onDirtyChange?.(draftDirty); }, [draftDirty, onDirtyChange]);
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange]);
  const createContract = async (learnerId: number) => {
    if (preview || !templates?.current) return;
    const created = await contractRequest<Detail>('/admin/', { method: 'POST', body: JSON.stringify({ learnerId, templateVersionId: templates.current.id }) });
    setExpandedLearnerId(undefined); setSelectedId(created.id); setDetail(created);
    setNotice('Draft created from linked learner and organisation records.');
    setListRefresh(value => value + 1);
  };
  const toggleVersions = (row: LearnerContracts) => {
    const opening = openLearnerId !== row.learner.id;
    setExpandedLearnerId(opening ? row.learner.id : null);
    if (opening && !row.versions.some(version => version.id === selectedId)) {
      setSelectedId(null); setDetailError(''); setLink(''); setNotice('');
    }
  };
  const choose = (id: string) => {
    setSelectedId(id); setLink(''); setNotice('');
    const showDetail = () => window.requestAnimationFrame(() => document.getElementById('cos-contract-detail')?.scrollIntoView?.({ behavior: 'smooth', block: 'start' }));
    if (previewData) { const row = previewData.rows.find(item => item.id === id); setDetail(id === previewData.detail.id || !row ? previewData.detail : { ...previewData.detail, id, status: row.status, revision: row.revision, learner: { ...row.learner, email: previewData.detail.learner.email }, organisation: row.organisation, programme: { ref: row.programmeRef, name: row.programmeName }, audit: previewData.detail.audit.slice(1), outstanding: [] }); showDetail(); return; }
    setDetailError('');
    setSelectionRefresh(value => value + 1);
    showDetail();
  };
  const action = async (path: string, payload: unknown, success: string, method = 'POST', rethrow = false) => {
    if (preview) return;
    setError(''); setNotice('');
    try {
      const result = await contractRequest<Record<string, unknown>>(path, { method, body: JSON.stringify(payload) });
      setNotice(typeof result.delivery === 'string' ? result.delivery === 'sent' ? 'Invitation submitted to the configured email service.' : typeof result.message === 'string' ? result.message : 'Invitation Not Sent. Check email configuration or retry.' : success);
      if (typeof result.share_link === 'string') setLink(result.share_link);
      if (typeof result.replacementContractId === 'string') { setExpandedLearnerId(undefined); setSelectedId(result.replacementContractId); setDetail(null); setTab('contracts'); }
      if (typeof result.amendmentContractId === 'string') { setExpandedLearnerId(undefined); setSelectedId(result.amendmentContractId); setDetail(null); setTab('contracts'); }
      if (path.startsWith('/admin/templates/')) {
        if (path === '/admin/templates/' && method === 'DELETE' && result.discarded === true) {
          setContent(null);
          setTemplates(current => current ? { ...current, draft: null } : current);
        }
        await reloadTemplates();
      }
      else {
        setSelectionRefresh(value => value + 1);
        setListRefresh(value => value + 1);
      }
    } catch (cause) {
      if (rethrow) throw cause;
      setError(cause instanceof Error ? cause.message : 'Action failed.');
    }
  };
  const discard = async (id: string) => {
    await contractRequest(`/admin/${id}/`, { method: 'DELETE' });
    setExpandedLearnerId(openLearnerId);
    setRows(current => current.flatMap(row => {
      const versions = row.versions.filter(version => version.id !== id);
      return versions.length ? [{ ...row, versions }] : [];
    }));
    setSelectedId(null);
    setDetail(null);
    setNotice('Draft discarded.');
    setListRefresh(value => value + 1);
  };
  const frame = <div className={`cos-admin${templateOnly ? ' cos-admin-template-only' : ''}`}>
    {import.meta.env.DEV && preview ? <div className="cos-admin-preview"><ShieldCheck size={17} /> Fictional contract records · original incomplete Terms source · no database connection or actions</div> : null}
    {tab === 'contracts' ? <><section className="cos-admin-hero" aria-labelledby="cos-admin-hero-title">
      <svg className="cos-admin-hero-wave" viewBox="0 0 1600 120" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="cos-admin-wave-fill"><stop stopColor="#f5eafa"/><stop offset="1" stopColor="#dfc1f7"/></linearGradient></defs><path fill="url(#cos-admin-wave-fill)" d="M0 0H800C940 0 930 120 1110 120C1340 120 1390 -25 1550 30Q1600 45 1600 80V120H0Z"/><path fill="none" stroke="#e9bd43" strokeWidth="1.5" d="M630 0H800C940 0 930 120 1110 120"/></svg>
      <img className="cos-admin-hero-art" src="/images/contracts-hero.png" alt="" aria-hidden="true" />
      <div className="cos-admin-hero-copy"><span className="cos-admin-hero-icon" aria-hidden="true"><FileText size={38} strokeWidth={1.7}/></span><div><h1 id="cos-admin-hero-title">Contract of Services</h1><p>Review contracts and manage approved template versions.</p></div></div>
    </section>
    <div className="cos-admin-stats"><div><span>Total Contracts</span><strong>{summary.total}</strong></div><div><span>Awaiting our signature</span><strong>{summary.needsReview}</strong></div><div><span>Completed Contracts</span><strong>{summary.completed}</strong></div></div></> : null}
    {!templateOnly && <div className="cos-admin-tabs" role="tablist" aria-label="Contract management">
      {(['contracts', 'builder'] as const).map(item => <button key={item} type="button" role="tab" aria-selected={tab === item} className={tab === item ? 'active' : ''} onClick={() => { if (tab === 'builder' && item !== 'builder' && draftDirty && !window.confirm('Leave Contract Builder with unsaved changes?')) return; setTab(item); }}>{item === 'contracts' ? 'All Contracts' : 'Contract Builder'}</button>)}
    </div>}
    {error ? <div className="cos-admin-alert error" role="alert">{error}</div> : null}
    {notice ? <div className="cos-admin-alert" role="status">{notice}</div> : null}
    {tab === 'builder' && templateLoading && !templates ? <div className="cos-admin-card" role="status">Loading contract template…</div> : null}
    {templateError && (tab === 'builder' || createDraftOpen) ? <div className="cos-admin-alert error" role="alert">{templateError} <button className="cos-admin-soft" type="button" onClick={() => void reloadTemplates()}>Retry</button></div> : null}
    {tab === 'contracts' ? <div className="cos-admin-contracts-layout">
      <section className="cos-admin-card cos-admin-table-card cos-admin-contracts-list" aria-labelledby="cos-admin-contracts-title">
        <div className="cos-admin-card-head cos-admin-list-head">
          <h2 id="cos-admin-contracts-title">All Contracts</h2>
          <div className="cos-admin-list-actions">
            <button ref={createDraftButton} className="cos-admin-soft" type="button" aria-haspopup="dialog" onClick={() => setCreateDraftOpen(true)}><Plus size={16} aria-hidden="true" /> Create draft</button>
            <button className="cos-admin-soft" type="button" onClick={() => { setSelectionRefresh(value => value + 1); setListRefresh(value => value + 1); }}><RefreshCw size={16} aria-hidden="true" /> Refresh</button>
          </div>
        </div>
        <div className="cos-admin-contract-controls">
          <div className="cos-admin-filters"><label><Search size={15} /><input aria-label="Search contracts" placeholder="Search learner, organisation, programme or contract ID" value={query} onChange={event => setQuery(event.target.value)} /></label><label><Filter size={15} /><select aria-label="Filter by any version status" value={status} onChange={event => { setPage(1); setStatus(event.target.value); }}><option value="">All version statuses</option>{(preview ? Array.from(new Set(previewData?.rows.map(row => row.status))) : statuses).map(value => <option key={value} value={value}>{human(value)}</option>)}</select></label></div>
          <label className="cos-admin-check cos-admin-quick-filter"><input type="checkbox" checked={needsReview} onChange={event => { setPage(1); setNeedsReview(event.target.checked); }} /> Awaiting our signature</label>
        </div>
        <div className="cos-admin-table-body" aria-busy={listLoading}>
          {listError && <p className="cos-admin-alert error" role="alert">{listError}</p>}
          {listLoading && <p className="cos-admin-muted" role="status">Loading contracts…</p>}
          {filtered.length ? <div key={`${page}:${search}:${status}:${needsReview}`} className="cos-admin-list cos-admin-table-scroll" tabIndex={0} role="region" aria-label="Learner contracts table">
            <table className="cos-admin-table cos-admin-learners-table">
              <thead><tr><th scope="col">Learner</th><th scope="col">Organisation</th><th scope="col">Programme</th><th scope="col">Latest version status</th><th scope="col">Last updated</th><th scope="col" className="cos-admin-versions-column">Versions</th></tr></thead>
              <tbody>{filtered.map(row => {
                const latest = row.versions[0];
                const expanded = openLearnerId === row.learner.id;
                return <Fragment key={row.learner.id}>
                  <tr className={expanded ? 'selected' : undefined}>
                    <th scope="row"><strong>{row.learner.name}</strong></th>
                    <td>{latest.organisation.name}</td>
                    <td>{programmeName(latest)}</td>
                    <td><StatusBadge status={human(latest.status)} tone={tone(latest.status)} /></td>
                    <td><time dateTime={row.updatedAt}>{fmt(row.updatedAt)}</time></td>
                    <td className="cos-admin-versions-column"><VersionsButton row={row} expanded={expanded} onToggle={() => toggleVersions(row)} /></td>
                  </tr>
                  {expanded && <tr className="cos-admin-version-history-row"><td colSpan={6}>
                    <div id={`cos-contract-versions-${row.learner.id}`} className="cos-admin-version-history">
                      <table className="cos-admin-table cos-admin-versions-table" aria-label={`Contract versions for ${row.learner.name}`}>
                        <thead><tr><th scope="col">Version</th><th scope="col">Organisation</th><th scope="col">Programme</th><th scope="col">Created</th><th scope="col">Status</th></tr></thead>
                        <tbody>{row.versions.map(version => <tr key={version.id} className={selectedId === version.id ? 'selected' : undefined}>
                          <td><button type="button" aria-pressed={selectedId === version.id} onClick={() => choose(version.id)}><strong>Version {version.versionNumber}</strong><small>Ref {version.id.slice(0, 8).toUpperCase()}</small></button></td>
                          <td>{version.organisation.name}</td><td>{programmeName(version)}</td>
                          <td><time dateTime={version.createdAt || version.updatedAt}>{fmt(version.createdAt || version.updatedAt)}</time></td><td><StatusBadge status={human(version.status)} tone={tone(version.status)} /></td>
                        </tr>)}</tbody>
                      </table>
                    </div>
                  </td></tr>}
                </Fragment>;
              })}</tbody>
            </table>
          </div> : !listLoading && !listError && <p className="cos-admin-empty">No contracts match the search.</p>}
        </div>
        {!preview && pages > 1 ? <nav className="cos-admin-pagination" aria-label="Contracts pages"><button type="button" disabled={listLoading || page <= 1} onClick={() => setPage(value => value - 1)}>Previous</button><span>Page {page} of {pages}</span><button type="button" disabled={listLoading || page >= pages} onClick={() => setPage(value => value + 1)}>Next</button></nav> : null}
      </section>
      {(selected || detailError || selectedId) && <section id="cos-contract-detail" className="cos-admin-detail">
        {selected ? <div className="cos-admin-card"><ContractDetailPanel detail={selected} documents={selectedDocuments?.documents ?? null} documentsError={selectedDocuments?.error} preview={preview} link={link} onAction={action}
          onDiscard={() => discard(selected.id)}
          onAmend={note => action(`/admin/${selected.id}/amendment/`, { note }, 'Amendment draft created.', 'POST', true)} /></div>
          : detailError ? <div className="cos-admin-card"><div className="cos-admin-alert error" role="alert">Could not load contract details. {detailError}</div></div>
          : <p className="cos-admin-card" role="status">Loading contract details…</p>}
      </section>}
    </div> : null}
    {createDraftOpen ? <ContractCreateDraft preview={preview} enabled={Boolean(templates?.current)} onCreate={createContract} onClose={() => setCreateDraftOpen(false)} returnFocusRef={createDraftButton} /> : null}
    {tab === 'builder' && (templates || !templateLoading && !templateError) ? <ContractBuilderWorkspace templates={templates} content={content} onChange={setContent} preview={preview} onAction={(path, payload, success, method) => action(path, payload, success, method, true)} onReload={reloadTemplates} /> : null}
  </div>;
  return preview || templateOnly ? frame : <AdminPage title="Contracts" subtitle="Contract of Services" icon="ri-file-text-line" heroTitle="Contract management" heroBlurb="Manage learner contracts and approved templates." compact>{frame}</AdminPage>;
}
