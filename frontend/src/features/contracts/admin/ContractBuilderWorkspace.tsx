import { useEffect, useMemo, useState } from 'react';
import { ArrowLeft, ArrowRight, Copy, FileText, Maximize2, Minus, Plus, RefreshCw, Save, Upload } from 'lucide-react';
import { StatusBadge } from '@/pages/admin/_shared/AdminPage';
import { contractRequest, contractTemplatePdfPreview } from '../httpClient';
import { ContractBuilderEditor } from './ContractBuilderEditor';
import { LegalTemplatePreview } from './LegalTemplateEditor';
import { EmployerFormPreview } from './EmployerFormPreview';
import { ContractPdfCanvasPreview } from './ContractPdfCanvasPreview';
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

export function ContractBuilderWorkspace({ templates, content, onChange, preview, onAction, onOpenPdf }: {
  templates: TemplateOverview | null; content: Record<string, unknown> | null;
  onChange: (content: Record<string, unknown>) => void; preview: boolean;
  onAction: (path: string, payload: unknown, success: string, method?: string) => Promise<void>;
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
  const [approval, setApproval] = useState(false);
  const [approvalNote, setApprovalNote] = useState('');
  const [localError, setLocalError] = useState('');
  const draft = templates?.draft;
  const dirty = Boolean(content && draft && JSON.stringify(content) !== JSON.stringify(draft.content));
  const missing = Array.isArray(content?.missingClauses) ? content.missingClauses as string[] : [];
  const complete = Array.isArray(content?.completeParts) ? content.completeParts as number[] : [];
  const parts = Array.isArray(content?.termsParts) ? content.termsParts as { heading: string; body: string }[] : [];
  const declarations = Array.isArray(content?.contractDeclarations) ? content.contractDeclarations as { key: string; text: string; required: boolean }[] : [];
  const mandatoryDeclarationsReady = ['authority', 'employer', 'terms'].every(key => declarations.some(row => row.key === key && row.required && row.text.trim()));
  const blocked = missing.length > 0 || complete.length !== 5 || parts.length !== 5
    || parts.some(part => !part.heading.trim() || !part.body.trim()) || !String(content?.termsVersion || '').trim()
    || !mandatoryDeclarationsReady;
  const currentNumber = templates?.current?.number || 0;
  const differences = useMemo(() => content && currentContent ? changes(content, currentContent) : [], [content, currentContent]);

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
  const save = () => { if (content && draft) void onAction('/admin/templates/', { content, revision: draft.revision, baseVersion: draft.baseVersion }, 'Template draft saved.', 'PUT'); };
  const published = templates?.versions || [];
  const shownVersions = historyOpen ? published : published.slice(0, 3);

  return <div className="cos-admin-grid cos-admin-builder-grid">
    <section className="cos-admin-card cos-admin-builder-versions"><div className="cos-admin-card-head"><h2>Templates &amp; Versions</h2><FileText size={19} /></div><p className="cos-admin-muted">Contract of Services</p>
      {draft ? <div className="cos-builder-version selected"><FileText size={17} /><div><strong>Draft v{currentNumber + 1}</strong><small title={draft.updatedAt ? fmt(draft.updatedAt) : 'Editable draft'}>Revision {draft.revision} · {draft.updatedAt ? fmt(draft.updatedAt) : 'Editable draft'}</small><small title={draft.updatedBy || 'authorised admin'}>Edited by {draft.updatedBy || 'authorised admin'}</small></div><StatusBadge status="Draft" tone="neutral" /></div> : null}
      {shownVersions.map(item => <button className="cos-builder-version" type="button" key={item.id} onClick={() => void loadVersion(item.id)} disabled={preview}><FileText size={17} /><span><strong>{item.superseded ? 'Archived' : 'Published'} v{item.number}</strong><small>{fmt(item.publishedAt)} · {item.publishedBy || 'Authorised admin'}</small></span><StatusBadge status={item.superseded ? 'Archived' : 'Published'} tone={item.superseded ? 'neutral' : 'ok'} /></button>)}
      {!published.length ? <p className="cos-admin-muted">No published version yet.</p> : null}
      {published.length > 3 ? <button type="button" className="cos-builder-text-action" onClick={() => setHistoryOpen(!historyOpen)}>{historyOpen ? 'Show recent versions' : `View version history (${published.length})`}</button> : null}
      <div className="cos-builder-version-actions"><button type="button" className="cos-admin-primary" disabled={preview || Boolean(draft)} title={draft ? 'Finish the current draft first' : ''} onClick={() => void onAction('/admin/templates/', {}, 'New draft version created.')}><Plus size={16} /> New Version</button><button type="button" disabled={preview || Boolean(draft) || !templates?.current} title={draft ? 'Finish the current draft first' : ''} onClick={() => { if (templates?.current) void onAction(`/admin/templates/versions/${templates.current.id}/draft/`, {}, 'Draft duplicated from current version.'); }}><Copy size={16} /> Duplicate from Current</button></div>
      {localError ? <div className="cos-admin-alert error" role="alert">{localError}</div> : null}
    </section>
    <section className="cos-admin-card cos-admin-builder-editor"><div className="cos-builder-editor-header"><h2>Contract Builder</h2><div className="cos-builder-top-actions"><button type="button" onClick={() => void compare()} disabled={!content}><RefreshCw size={15} /> Compare</button><button type="button" onClick={save} disabled={preview || !dirty}><Save size={15} /> Save Draft</button><button type="button" className="cos-admin-primary" onClick={() => setPublishOpen(true)} disabled={preview || !draft}><Upload size={15} /> Publish Version</button></div></div>
      <div className="cos-builder-banner"><span>Draft v{currentNumber + 1}</span><p>{missing.length ? 'Legal approval is required. Original clauses are incomplete.' : 'Complete legal review is required before publishing.'}</p></div>
      <p className="cos-admin-muted cos-builder-help">Edit, add, duplicate and reorder sections or clauses. The PDF preview updates as you work.</p>
      {dirty ? <p className="cos-builder-unsaved" role="status">Unsaved changes · Save Draft to keep your edits.</p> : draft ? <p className="cos-builder-saved">All draft changes saved.</p> : null}
      {content && draft ? <ContractBuilderEditor content={content} onChange={onChange} placeholders={placeholders} /> : <div className="cos-admin-empty">Create a new version to start editing the contract.</div>}
    </section>
    <section className="cos-admin-card cos-admin-builder-preview"><div className="cos-admin-card-head"><h2>{previewMode === 'pdf' ? 'Live PDF Preview' : 'Employer Form Preview'}</h2><FileText size={19} /></div><div className="cos-builder-preview-modes"><button type="button" className={previewMode === 'form' ? 'selected' : ''} onClick={() => setPreviewMode('form')}>Employer Form Preview</button><button type="button" className={previewMode === 'pdf' ? 'selected' : ''} onClick={() => setPreviewMode('pdf')}>Contract PDF Preview</button></div><p className="cos-builder-preview-state">{pdfLoading && previewMode === 'pdf' ? 'Updating draft preview…' : pdfError && previewMode === 'pdf' ? 'Preview needs attention' : 'Updates automatically as you edit'}</p>{pdfError && previewMode === 'pdf' ? <div className="cos-admin-alert error" role="alert">{pdfError}</div> : null}
      {previewMode === 'form' && content ? <EmployerFormPreview content={content} /> : pdf ? <><div className="cos-builder-pdf-toolbar"><button type="button" aria-label="Previous preview page" disabled={pdfPage <= 1} onClick={() => setPdfPage(page => page - 1)}><ArrowLeft size={15} /></button><span>{pdfPage} of {pdf.pages}</span><button type="button" aria-label="Next preview page" disabled={pdfPage >= pdf.pages} onClick={() => setPdfPage(page => page + 1)}><ArrowRight size={15} /></button><i /><button type="button" aria-label="Zoom out" disabled={pdfZoom !== 'fit' && pdfZoom <= 50} onClick={() => setPdfZoom(zoom => zoom === 'fit' ? 75 : Math.max(50, zoom - 25))}><Minus size={15} /></button><span>{pdfZoom === 'fit' ? 'Fit width' : `${pdfZoom}%`}</span><button type="button" aria-label="Zoom in" disabled={pdfZoom !== 'fit' && pdfZoom >= 200} onClick={() => setPdfZoom(zoom => zoom === 'fit' ? 125 : Math.min(200, zoom + 25))}><Plus size={15} /></button><button type="button" aria-label="Fit PDF to width" onClick={() => setPdfZoom('fit')}>Fit width</button><button type="button" aria-label="Full-screen preview" onClick={() => onOpenPdf(pdf.url, 'Draft contract preview')}><Maximize2 size={15} /></button></div><ContractPdfCanvasPreview url={pdf.url} page={pdfPage} zoom={pdfZoom} /><div className="cos-admin-actions"><a href={pdf.url} download="contract-draft-preview.pdf">Download preview</a></div></> : <div className="cos-builder-preview-empty">{preview ? 'Open the authenticated Admin Portal for the live PDF preview.' : 'Rendering draft preview…'}</div>}
      <small className="cos-admin-muted">Illustrative data · Draft preview · Not issued or approved.</small>
    </section>
    {viewedVersion ? <div className="cos-admin-pdf-overlay" role="dialog" aria-modal="true" aria-label={`Published version ${viewedVersion.number}`}><div className="cos-builder-modal"><div className="cos-admin-card-head"><h2>Version {viewedVersion.number} · Read only</h2><button type="button" onClick={() => setViewedVersion(null)}>Close</button></div><p className="cos-admin-muted">Published versions are immutable. Create a draft from this version to edit its content.</p><button type="button" disabled={preview || Boolean(draft)} onClick={() => { const item = published.find(row => row.number === viewedVersion.number); if (item) void onAction(`/admin/templates/versions/${item.id}/draft/`, {}, `Draft created from version ${item.number}.`); setViewedVersion(null); }}>Create draft from this version</button><LegalTemplatePreview content={viewedVersion.content} label={`Published version ${viewedVersion.number}`} /></div></div> : null}
    {compareOpen ? <div className="cos-admin-pdf-overlay" role="dialog" aria-modal="true" aria-label="Compare contract versions"><div className="cos-builder-modal cos-builder-compare"><div className="cos-admin-card-head"><h2>Compare versions</h2><button type="button" onClick={() => setCompareOpen(false)}>Close</button></div><p>Draft v{currentNumber + 1} compared with {templates?.current ? `published v${currentNumber}` : 'a new template'}.</p>{currentContent ? differences.length ? <ul>{differences.map(item => <li key={item}>{item} changed</li>)}</ul> : <p>No content differences detected.</p> : <p>No published version to compare.</p>}</div></div> : null}
    {publishOpen ? <div className="cos-admin-pdf-overlay" role="dialog" aria-modal="true" aria-label="Legal publication approval"><div className="cos-builder-modal cos-builder-compare"><div className="cos-admin-card-head"><h2>Publish Version</h2><button type="button" onClick={() => setPublishOpen(false)}>Close</button></div>{blocked ? <div className="cos-admin-alert error">Publication blocked: {missing.length ? `original legal text is incomplete (${missing.join('; ')}).` : 'the Terms version, all five reviewed parts and required declarations must be complete.'}</div> : null}<p>Publishing creates a new immutable version. Existing issued and signed documents keep their original version.</p><label className="cos-admin-check"><input type="checkbox" checked={approval} onChange={event => setApproval(event.target.checked)} /> I confirm a complete, authorised legal review.</label><label className="cos-admin-note">Approval note<textarea value={approvalNote} onChange={event => setApprovalNote(event.target.value)} /></label><button className="cos-admin-primary" type="button" disabled={preview || dirty || blocked || !approval || !approvalNote.trim()} onClick={() => { if (draft) void onAction('/admin/templates/publish/', { revision: draft.revision, approvalNote, legalReviewConfirmed: true }, 'New immutable template version published.'); setPublishOpen(false); }}>Approve and publish</button></div></div> : null}
  </div>;
}
