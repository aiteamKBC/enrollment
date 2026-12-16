import { useEffect, useMemo, useState } from 'react';
import { ArrowLeft, ArrowRight, Copy, FileText, Maximize2, Minus, Plus, RefreshCw, Save, Upload } from 'lucide-react';
import { StatusBadge } from '@/pages/admin/_shared/AdminPage';
import { contractRequest, contractTemplatePdfPreview } from '../httpClient';
import { ContractBuilderEditor } from './ContractBuilderEditor';
import { LegalTemplatePreview } from './LegalTemplateEditor';
import { EmployerFormPreview } from './EmployerFormPreview';
import { ContractPdfCanvasPreview } from './ContractPdfCanvasPreview';
import { DraftRevisionHistory } from './DraftRevisionHistory';
import { ContractAccessError } from '../types';
import { LegalReviewSummary } from './LegalReviewSummary';
import type { TemplateOverview } from './ContractAdminPage';

type VersionContent = { number: number; content: Record<string, unknown> };
const fmt = (date: string) => new Date(date).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' });
const changes = (a: Record<string, unknown>, b: Record<string, unknown>) => [
  ['Employer form fields and sections', 'formLayout'],
  ['Sections and clauses', 'builderSections'], ['Section visibility', 'disabledBuilderSections'],
  ['Original Terms & Conditions', 'termsParts'], ['Legal part review', 'completeParts'],
  ['Declarations', 'contractDeclarations'], ['Signatures', 'signatureRequirements'],
  ['Terms version', 'termsVersion'],
].filter(([, key]) => JSON.stringify(a[key]) !== JSON.stringify(b[key])).map(([label]) => label);

export function ContractBuilderWorkspace({ templates, content, onChange, preview, onAction, onReload, onOpenPdf }: {
  templates: TemplateOverview | null; content: Record<string, unknown> | null;
  onChange: (content: Record<string, unknown>) => void; preview: boolean;
  onAction: (path: string, payload: unknown, success: string, method?: string) => Promise<void>;
  onReload: () => Promise<void>;
  onOpenPdf: (url: string, label: string) => void;
}) {
  const [placeholders, setPlaceholders] = useState<string[]>(preview ? ['learner.name', 'organisation.name', 'programme.title', 'programme.start_date'] : []);
  const [pdf, setPdf] = useState<{ url: string; pages: number } | null>(null);
  const [pdfError, setPdfError] = useState('');
  const [pdfLoading, setPdfLoading] = useState(false);
  const [pdfPage, setPdfPage] = useState(1);
  const [pdfZoom, setPdfZoom] = useState<number | 'fit'>('fit');
  const [previewMode, setPreviewMode] = useState<'pdf' | 'form'>('pdf');
  const [historyOpen, setHistoryOpen] = useState(false);
  const [viewedVersion, setViewedVersion] = useState<VersionContent | null>(null);
  const [currentContent, setCurrentContent] = useState<Record<string, unknown> | null>(null);
  const [compareOpen, setCompareOpen] = useState(false);
  const [publishOpen, setPublishOpen] = useState(false);
  const [publicationError, setPublicationError] = useState('');
  const [localError, setLocalError] = useState('');
  const [writeBusy, setWriteBusy] = useState(false);
  const [conflict, setConflict] = useState<TemplateOverview['draft']>(null);
  const [conflictCompareOpen, setConflictCompareOpen] = useState(false);
  const draft = templates?.draft;
  const dirty = Boolean(content && draft && JSON.stringify(content) !== JSON.stringify(draft.content));
  const missing = Array.isArray(content?.missingClauses) ? content.missingClauses as string[] : [];
  const complete = Array.isArray(content?.completeParts) ? content.completeParts as number[] : [];
  const parts = Array.isArray(content?.termsParts) ? content.termsParts as { heading: string; body: string }[] : [];
  const declarations = Array.isArray(content?.contractDeclarations) ? content.contractDeclarations as { key: string; text: string; required: boolean }[] : [];
  const mandatoryDeclarationsReady = ['authority', 'employer', 'terms'].every(key => declarations.some(row => row.key === key && row.required && row.text.trim()));
  const review = draft?.legalReview;
  const acceptanceEligible = review?.canAcceptUnchanged === true && review.findings.length > 0;
  const publicationBlocker = dirty ? 'Save your draft changes before publishing.'
    : !draft?.historyReady || !draft.contentHash ? 'The saved draft history must be available before publishing.'
    : parts.length !== 5 || parts.some(part => !part.heading.trim() || !part.body.trim()) ? 'Complete all five Terms & Conditions parts before publishing.'
    : !String(content?.termsVersion || '').trim() ? 'Add a Terms version before publishing.'
    : !mandatoryDeclarationsReady ? 'Complete the required contract declarations before publishing.'
    : !acceptanceEligible && missing.length > 0 ? `Resolve the outstanding legal requirements before publishing: ${(review?.blockingNotices.length ? review.blockingNotices : missing).join('; ')}.`
    : !acceptanceEligible && complete.length !== 5 ? 'Complete the legal review of all five Terms & Conditions parts before publishing.' : '';
  const currentNumber = templates?.current?.number || 0;
  const differences = useMemo(() => content && currentContent ? changes(content, currentContent) : [], [content, currentContent]);

  useEffect(() => { setPublishOpen(false); setPublicationError(''); }, [draft?.contentHash]);

  useEffect(() => {
    if (preview) return;
    void contractRequest<{ keys: string[] }>('/admin/templates/placeholders/').then(data => setPlaceholders(data.keys))
      .catch(cause => setLocalError(cause instanceof Error ? cause.message : 'Could not load dynamic fields.'));
  }, [preview]);
  useEffect(() => {
    if (preview || !content) return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      setPdfLoading(true);
      void contractTemplatePdfPreview(content).then(result => {
        if (cancelled) { URL.revokeObjectURL(result.url); return; }
        setPdf(result); setPdfPage(page => Math.min(page, result.pages)); setPdfError('');
      }).catch(cause => { if (!cancelled) setPdfError(cause instanceof Error ? cause.message : 'Preview unavailable.'); })
        .finally(() => { if (!cancelled) setPdfLoading(false); });
    }, 700);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [content, preview]);
  useEffect(() => () => { if (pdf?.url) URL.revokeObjectURL(pdf.url); }, [pdf?.url]);
  useEffect(() => {
    if (!dirty) return;
    const beforeUnload = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    const beforeLink = (event: MouseEvent) => {
      const anchor = (event.target as HTMLElement).closest('a[href]');
      if (anchor && !anchor.hasAttribute('download') && !window.confirm('Leave Contract Builder with unsaved changes?')) {
        event.preventDefault(); event.stopPropagation();
      }
    };
    window.addEventListener('beforeunload', beforeUnload);
    document.addEventListener('click', beforeLink, true);
    return () => { window.removeEventListener('beforeunload', beforeUnload); document.removeEventListener('click', beforeLink, true); };
  }, [dirty]);
  const loadVersion = async (id: string) => {
    if (preview) return;
    try {
      const result = await contractRequest<{ version: { number: number }; content: Record<string, unknown> }>(`/admin/templates/versions/${id}/`);
      setViewedVersion({ number: result.version.number, content: result.content }); setLocalError('');
    } catch (cause) { setLocalError(cause instanceof Error ? cause.message : 'Could not load version.'); }
  };
  const compare = async () => {
    if (!templates?.current || preview) { setCompareOpen(true); return; }
    try {
      const result = await contractRequest<{ content: Record<string, unknown> }>(`/admin/templates/versions/${templates.current.id}/`);
      setCurrentContent(result.content); setCompareOpen(true); setLocalError('');
    } catch (cause) { setLocalError(cause instanceof Error ? cause.message : 'Could not compare versions.'); }
  };
  const write = async (path: string, payload: unknown, success: string, method = 'POST') => {
    if (writeBusy || preview) return;
    setWriteBusy(true);
    try {
      await onAction(path, payload, success, method);
      setConflict(null); setConflictCompareOpen(false); setLocalError('');
    } catch (cause) {
      setLocalError(cause instanceof Error ? cause.message : 'Contract draft action failed.');
      if (cause instanceof ContractAccessError && cause.code === 'revision_conflict') {
        try { setConflict((await contractRequest<TemplateOverview>('/admin/templates/')).draft); }
        catch { setConflict(null); }
      }
      throw cause;
    } finally { setWriteBusy(false); }
  };
  const save = () => { if (content && draft?.contentHash) void write('/admin/templates/',
    { content, revision: draft.revision, baseVersion: draft.baseVersion, contentHash: draft.contentHash },
    'Template draft saved.', 'PUT').catch(() => {}); };
  const reloadConflict = async () => {
    if (!conflict) return;
    await onReload();
    onChange(conflict.content);
    setConflict(null); setConflictCompareOpen(false); setLocalError('');
  };
  const published = templates?.versions || [];
  const shownVersions = historyOpen ? published : published.slice(0, 3);

  return <div className="cos-admin-grid cos-admin-builder-grid">
    <section className="cos-admin-card cos-admin-builder-versions"><div className="cos-admin-card-head"><h2>Templates &amp; Versions</h2><FileText size={19} /></div><p className="cos-admin-muted">Contract of Services</p>
      {draft ? <div className="cos-builder-version selected"><FileText size={17} /><div><strong>Draft Revision {draft.revision}</strong><small title={draft.updatedAt ? fmt(draft.updatedAt) : 'Editable draft'}>{draft.updatedAt ? fmt(draft.updatedAt) : 'Editable draft'}</small><small title={draft.updatedBy || 'authorised admin'}>Edited by {draft.updatedBy || 'authorised admin'}</small></div><StatusBadge status="Draft" tone="neutral" /></div> : null}
      <h3 className="cos-builder-published-heading">Published Version History</h3>
      {shownVersions.map(item => <button className="cos-builder-version" type="button" key={item.id} onClick={() => void loadVersion(item.id)} disabled={preview}><FileText size={17} /><span><strong>{item.superseded ? 'Archived' : 'Published'} Version {item.number}</strong><small>{fmt(item.publishedAt)} · {item.publishedBy || 'Authorised admin'}</small></span><StatusBadge status={item.superseded ? 'Archived' : 'Published'} tone={item.superseded ? 'neutral' : 'ok'} /></button>)}
      {!published.length ? <p className="cos-admin-muted">No published version yet.</p> : null}
      {published.length > 3 ? <button type="button" className="cos-builder-text-action" onClick={() => setHistoryOpen(!historyOpen)}>{historyOpen ? 'Show recent versions' : `View version history (${published.length})`}</button> : null}
      <div className="cos-builder-version-actions"><button type="button" className="cos-admin-primary" disabled={preview || writeBusy || Boolean(draft)} title={draft ? 'Finish the current draft first' : ''} onClick={() => void write('/admin/templates/', {}, 'New draft created.').catch(() => {})}><Plus size={16} /> New Draft</button><button type="button" disabled={preview || writeBusy || Boolean(draft) || !templates?.current} title={draft ? 'Finish the current draft first' : ''} onClick={() => { if (templates?.current) void write(`/admin/templates/versions/${templates.current.id}/draft/`, {}, 'Draft duplicated from published version.').catch(() => {}); }}><Copy size={16} /> Duplicate Published</button></div>
      {draft?.historyReady ? <button type="button" className="cos-builder-text-action" disabled={preview || writeBusy || dirty || !draft.contentHash} onClick={() => void write('/admin/templates/revisions/fork/', { revision: draft.revision, contentHash: draft.contentHash }, 'New working draft revision created.').catch(() => {})}>Create Working Revision</button> : null}
      <DraftRevisionHistory draft={draft || null} preview={preview} busy={writeBusy} dirty={dirty} onWrite={write} onOpenPdf={onOpenPdf} />
      {conflict ? <div className="cos-admin-alert warning" role="alert"><strong>A newer draft was saved elsewhere.</strong><p>Your unsaved edits are still here. Changed areas: {content ? changes(content, conflict.content).join(', ') || 'none' : 'none'}.</p><button type="button" onClick={() => setConflictCompareOpen(true)}>Compare my edits with latest</button><button type="button" onClick={() => void reloadConflict()}>Discard my edits and load latest</button></div> : null}
      {localError ? <div className="cos-admin-alert error" role="alert">{localError}</div> : null}
    </section>
    <section className="cos-admin-card cos-admin-builder-editor"><div className="cos-builder-editor-header"><h2>Contract Builder</h2><div className="cos-builder-top-actions"><button type="button" onClick={() => void compare()} disabled={!content}><RefreshCw size={15} /> Compare with Published</button><button type="button" onClick={save} disabled={preview || writeBusy || !draft?.historyReady || !dirty}><Save size={15} /> {writeBusy ? 'Saving…' : 'Save Draft'}</button><button type="button" className="cos-admin-primary" onClick={() => { setPublicationError(''); setPublishOpen(true); }} disabled={preview || writeBusy || !draft?.historyReady}><Upload size={15} /> Publish Version</button></div></div>
      <div className="cos-builder-banner"><span>Draft Revision {draft?.revision || 0}</span><p>{acceptanceEligible ? 'Complete source text · documented findings await authorised review.' : missing.length ? 'Legal approval is required. Original clauses are incomplete.' : 'Complete legal review is required before publishing.'}</p></div>
      {review?.findings.length ? <LegalReviewSummary findings={review.findings} /> : null}
      <p className="cos-admin-muted cos-builder-help">Edit, add, duplicate and reorder sections or clauses. The PDF preview updates as you work.</p>
      {dirty ? <p className="cos-builder-unsaved" role="status">Unsaved changes · Save Draft to keep your edits.</p> : draft ? <p className="cos-builder-saved">All draft changes saved.</p> : null}
      {content && draft ? <ContractBuilderEditor content={content} onChange={onChange} placeholders={placeholders} legalReview={dirty ? undefined : review} /> : <div className="cos-admin-empty">Create a new version to start editing the contract.</div>}
    </section>
    <section className="cos-admin-card cos-admin-builder-preview"><div className="cos-admin-card-head"><h2>{previewMode === 'pdf' ? 'Live PDF Preview' : 'Employer Form Preview'}</h2><FileText size={19} /></div><div className="cos-builder-preview-modes"><button type="button" className={previewMode === 'form' ? 'selected' : ''} onClick={() => setPreviewMode('form')}>Employer Form Preview</button><button type="button" className={previewMode === 'pdf' ? 'selected' : ''} onClick={() => setPreviewMode('pdf')}>Contract PDF Preview</button></div><p className="cos-builder-preview-state">{pdfLoading && previewMode === 'pdf' ? 'Updating draft preview…' : pdfError && previewMode === 'pdf' ? 'Preview needs attention' : 'Updates automatically as you edit'}</p>{pdfError && previewMode === 'pdf' ? <div className="cos-admin-alert error" role="alert">{pdfError}</div> : null}
      {previewMode === 'form' && content ? <EmployerFormPreview content={content} /> : pdf ? <><div className="cos-builder-pdf-toolbar"><button type="button" aria-label="Previous preview page" disabled={pdfPage <= 1} onClick={() => setPdfPage(page => page - 1)}><ArrowLeft size={15} /></button><span>{pdfPage} of {pdf.pages}</span><button type="button" aria-label="Next preview page" disabled={pdfPage >= pdf.pages} onClick={() => setPdfPage(page => page + 1)}><ArrowRight size={15} /></button><i /><button type="button" aria-label="Zoom out" disabled={pdfZoom !== 'fit' && pdfZoom <= 50} onClick={() => setPdfZoom(zoom => zoom === 'fit' ? 75 : Math.max(50, zoom - 25))}><Minus size={15} /></button><span>{pdfZoom === 'fit' ? 'Fit width' : `${pdfZoom}%`}</span><button type="button" aria-label="Zoom in" disabled={pdfZoom !== 'fit' && pdfZoom >= 200} onClick={() => setPdfZoom(zoom => zoom === 'fit' ? 125 : Math.min(200, zoom + 25))}><Plus size={15} /></button><button type="button" aria-label="Fit PDF to width" onClick={() => setPdfZoom('fit')}>Fit width</button><button type="button" aria-label="Full-screen preview" onClick={() => onOpenPdf(pdf.url, 'Draft contract preview')}><Maximize2 size={15} /></button></div><ContractPdfCanvasPreview url={pdf.url} page={pdfPage} zoom={pdfZoom} /><div className="cos-admin-actions"><a href={pdf.url} download="contract-draft-preview.pdf">Download preview</a></div></> : <div className="cos-builder-preview-empty">{preview ? 'Open the authenticated Admin Portal for the live PDF preview.' : 'Rendering draft preview…'}</div>}
      <small className="cos-admin-muted">Illustrative data · Draft preview · Not issued or approved.</small>
    </section>
    {viewedVersion ? <div className="cos-admin-pdf-overlay" role="dialog" aria-modal="true" aria-label={`Published version ${viewedVersion.number}`}><div className="cos-builder-modal"><div className="cos-admin-card-head"><h2>Version {viewedVersion.number} · Read only</h2><button type="button" onClick={() => setViewedVersion(null)}>Close</button></div><p className="cos-admin-muted">Published versions are immutable. Create a draft from this version to edit its content.</p><button type="button" disabled={preview || Boolean(draft)} onClick={() => { const item = published.find(row => row.number === viewedVersion.number); if (item) void write(`/admin/templates/versions/${item.id}/draft/`, {}, `Draft created from published version ${item.number}.`).catch(() => {}); setViewedVersion(null); }}>Create draft from this version</button><LegalTemplatePreview content={viewedVersion.content} label={`Published version ${viewedVersion.number}`} /></div></div> : null}
    {conflictCompareOpen && conflict && content ? <div className="cos-admin-pdf-overlay" role="dialog" aria-modal="true" aria-label="Compare unsaved edits with latest draft"><div className="cos-builder-modal"><div className="cos-admin-card-head"><h2>Compare unsaved edits with latest draft</h2><button type="button" onClick={() => setConflictCompareOpen(false)}>Close</button></div><p>Changed areas: {changes(content, conflict.content).join(', ') || 'none'}.</p><div className="cos-builder-conflict-comparison"><LegalTemplatePreview content={content} label="My unsaved edits" /><LegalTemplatePreview content={conflict.content} label={`Latest saved Draft Revision ${conflict.revision}`} /></div></div></div> : null}
    {compareOpen ? <div className="cos-admin-pdf-overlay" role="dialog" aria-modal="true" aria-label="Compare contract versions"><div className="cos-builder-modal cos-builder-compare"><div className="cos-admin-card-head"><h2>Compare versions</h2><button type="button" onClick={() => setCompareOpen(false)}>Close</button></div><p>Draft Revision {draft?.revision || 0} compared with {templates?.current ? `Published Version ${currentNumber}` : 'a new template'}.</p>{currentContent ? differences.length ? <ul>{differences.map(item => <li key={item}>{item} changed</li>)}</ul> : <p>No content differences detected.</p> : <p>No published version to compare.</p>}</div></div> : null}
    {publishOpen ? <div className="cos-admin-pdf-overlay" role="dialog" aria-modal="true" aria-label="Legal publication approval"><div className="cos-builder-modal cos-builder-compare"><div className="cos-admin-card-head"><h2>Publish Version</h2></div>
      <p>{acceptanceEligible ? 'Confirm & Publish approves this contract and accepts the documented findings unchanged. All findings remain on record.' : 'Confirm & Publish approves this contract for publication.'} Existing issued and signed documents keep their original version.</p>
      {publicationBlocker || publicationError ? <div className="cos-admin-alert error" role="alert">{publicationBlocker || publicationError}</div> : null}
      <div className="cos-admin-actions cos-builder-publication-actions"><button type="button" disabled={writeBusy} onClick={() => setPublishOpen(false)}>Cancel</button>
      <button className="cos-admin-primary" type="button" disabled={preview || writeBusy || Boolean(publicationBlocker)} onClick={() => { if (draft?.contentHash) void write('/admin/templates/publish/', { revision: draft.revision, contentHash: draft.contentHash, publicationConfirmed: true }, 'New immutable template version published.').then(() => setPublishOpen(false)).catch(cause => setPublicationError(cause instanceof Error ? cause.message : 'Could not publish this contract. Please try again.')); }}>Confirm &amp; Publish</button></div>
    </div></div> : null}
  </div>;
}
