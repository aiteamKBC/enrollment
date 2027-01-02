import { useEffect, useRef, useState } from 'react';
import { Plus, Save, Upload } from 'lucide-react';
import { StatusBadge } from '@/pages/admin/_shared/AdminPage';
import { Modal } from '@/pages/users/components/Modal';
import { contractRequest } from '../httpClient';
import { ContractAccessError } from '../types';
import { formLayoutOf } from '../formLayout';
import { ContractBuilderEditor, ContractTermsEditor } from './ContractBuilderEditor';
import { ContractFormLayoutEditor } from './ContractFormLayoutEditor';
import { LegalTemplateContents, PublishedTerms } from './LegalTemplateEditor';
import { LegalReviewSummary } from './LegalReviewSummary';
import type { TemplateOverview } from './ContractAdminPage';

type Selection = { id: string };
type DiscardTarget = { revision: number; snapshotId: string | null; contentHash: string };
const formatDate = (date: string) => new Date(date).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' });

export function ContractBuilderWorkspace({ templates, content, onChange, preview, onAction, onReload }: {
  templates: TemplateOverview | null;
  content: Record<string, unknown> | null;
  onChange: (content: Record<string, unknown>) => void;
  preview: boolean;
  onAction: (path: string, payload: unknown, success: string, method?: string) => Promise<void>;
  onReload: () => Promise<TemplateOverview | undefined>;
}) {
  const [wordingOpen, setWordingOpen] = useState(false);
  const [selection, setSelection] = useState<Selection | null>(null);
  const [versionContent, setVersionContent] = useState<Record<string, unknown> | null>(null);
  const [readError, setReadError] = useState('');
  const [placeholders, setPlaceholders] = useState<string[] | null>(preview ? ['learner.name', 'organisation.name', 'programme.title'] : null);
  const [placeholderError, setPlaceholderError] = useState('');
  const [showArchived, setShowArchived] = useState(false);
  const [publishOpen, setPublishOpen] = useState(false);
  const [discardTarget, setDiscardTarget] = useState<DiscardTarget | null>(null);
  const [error, setError] = useState('');
  const [writeBusy, setWriteBusy] = useState(false);
  const [conflict, setConflict] = useState(false);
  const inFlight = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const publishButton = useRef<HTMLButtonElement>(null);
  const discardButton = useRef<HTMLButtonElement>(null);
  const draft = templates?.draft;
  const current = templates?.current;
  const versions = templates?.versions ?? [];
  const selectedVersion = versions.find(item => item.id === selection?.id);
  const dirty = Boolean(content && draft && JSON.stringify(content) !== JSON.stringify(draft.content));
  const editing = !selection && Boolean(content && draft);
  const visibleContent = selection ? versionContent : content;
  const review = draft?.legalReview;
  const acceptanceEligible = review?.canAcceptUnchanged === true && review.findings.length > 0;
  const parts = Array.isArray(content?.termsParts) ? content.termsParts as { heading: string; body: string }[] : [];
  const declarations = Array.isArray(content?.contractDeclarations) ? content.contractDeclarations as { key: string; text: string; required: boolean }[] : [];
  const missing = Array.isArray(content?.missingClauses) ? content.missingClauses as string[] : [];
  const complete = Array.isArray(content?.completeParts) ? content.completeParts as number[] : [];
  const publicationBlocker = dirty ? 'Save your draft changes before publishing.'
    : !draft?.historyReady || !draft.contentHash ? 'The saved draft could not be verified for publishing.'
    : parts.length !== 5 || parts.some(part => !part.heading.trim() || !part.body.trim()) ? 'Complete all five Terms & Conditions parts before publishing.'
    : !String(content?.termsVersion || '').trim() ? 'Add a Terms version before publishing.'
    : !['authority', 'employer', 'terms'].every(key => declarations.some(row => row.key === key && row.required && row.text.trim())) ? 'Complete the required contract declarations before publishing.'
    : !acceptanceEligible && missing.length ? `Resolve the outstanding legal requirements before publishing: ${(review?.blockingNotices.length ? review.blockingNotices : missing).join('; ')}.`
    : !acceptanceEligible && complete.length !== 5 ? 'Complete the legal review of all five Terms & Conditions parts before publishing.' : '';

  useEffect(() => { setPublishOpen(false); }, [draft?.contentHash]);

  useEffect(() => {
    if (!selection || preview) return;
    const controller = new AbortController();
    const { signal } = controller;
    void contractRequest<{ content: Record<string, unknown> }>(`/admin/templates/versions/${selection.id}/`, { signal })
      .then(result => { if (!signal.aborted) setVersionContent(result.content); })
      .catch(cause => { if (!signal.aborted) setReadError(cause instanceof Error ? cause.message : 'Could not open the saved template.'); });
    return () => controller.abort();
  }, [selection, preview]);

  useEffect(() => {
    if (preview || !editing || !wordingOpen || placeholders) return;
    const controller = new AbortController();
    const { signal } = controller;
    void contractRequest<{ keys: string[] }>('/admin/templates/placeholders/', { signal })
      .then(result => { if (!signal.aborted) { setPlaceholders(result.keys); setPlaceholderError(''); } })
      .catch(cause => { if (!signal.aborted) setPlaceholderError(cause instanceof Error ? cause.message : 'Could not load dynamic fields.'); });
    return () => controller.abort();
  }, [editing, wordingOpen, placeholders, preview]);

  useEffect(() => {
    if (!dirty) return;
    const beforeUnload = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    const beforeLink = (event: MouseEvent) => {
      const anchor = (event.target as HTMLElement).closest('a[href]');
      if (anchor && !anchor.hasAttribute('download') && !window.confirm('Leave Contract Builder with unsaved changes?')) {
        event.preventDefault();
        event.stopPropagation();
      }
    };
    window.addEventListener('beforeunload', beforeUnload);
    document.addEventListener('click', beforeLink, true);
    return () => { window.removeEventListener('beforeunload', beforeUnload); document.removeEventListener('click', beforeLink, true); };
  }, [dirty]);

  const choose = (next: Selection | null) => {
    setVersionContent(null);
    setReadError('');
    setError('');
    setSelection(next);
    heading.current?.focus();
  };

  const write = async (path: string, payload: unknown, success: string, method = 'POST') => {
    if (inFlight.current || preview) return;
    inFlight.current = true;
    setWriteBusy(true);
    setError('');
    try {
      await onAction(path, payload, success, method);
      setConflict(false);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Contract draft action failed.');
      if (cause instanceof ContractAccessError && cause.code === 'revision_conflict') setConflict(true);
      throw cause;
    } finally {
      inFlight.current = false;
      setWriteBusy(false);
    }
  };

  const startDraft = (versionId?: string) => {
    if (inFlight.current || preview) return;
    const path = versionId ? `/admin/templates/versions/${versionId}/draft/` : '/admin/templates/';
    void write(path, {}, 'Template draft created.').then(() => choose(null)).catch(() => {});
  };

  const save = () => {
    if (!content || !draft?.contentHash) return;
    void write('/admin/templates/', { content, revision: draft.revision, baseVersion: draft.baseVersion, contentHash: draft.contentHash },
      'Template draft saved.', 'PUT').catch(() => {});
  };

  const reloadConflict = async () => {
    if (dirty && !window.confirm('Discard your unsaved edits and load the latest draft?')) return;
    setWriteBusy(true);
    try {
      const latest = await onReload();
      if (!latest) return;
      if (latest.draft) onChange(latest.draft.content);
      setConflict(false);
      choose(null);
    } finally {
      setWriteBusy(false);
    }
  };

  const confirmPublish = () => {
    if (!draft?.contentHash || publicationBlocker || inFlight.current) return;
    void write('/admin/templates/publish/', { revision: draft.revision, contentHash: draft.contentHash, publicationConfirmed: true },
      'New immutable template version published.').then(() => setPublishOpen(false)).catch(() => {});
  };

  const openDiscard = () => {
    if (!draft?.contentHash) return;
    setError('');
    setDiscardTarget({ revision: draft.revision, snapshotId: draft.snapshotId ?? null, contentHash: draft.contentHash });
  };

  const confirmDiscard = () => {
    if (!discardTarget || inFlight.current) return;
    void write('/admin/templates/', discardTarget, 'Template draft discarded.', 'DELETE').then(() => {
      setDiscardTarget(null);
      choose(null);
    }).catch(() => {});
  };

  const title = selectedVersion
    ? `${selectedVersion.superseded ? 'Archived' : 'Published'} Version ${selectedVersion.number}`
    : draft ? 'Working draft' : 'Contract template';
  const archived = versions.filter(version => version.superseded);
  const shownVersions = showArchived ? versions : versions.filter(version => !version.superseded);

  return <div className="cos-admin-grid cos-admin-builder-grid">
    <aside className="cos-admin-card cos-admin-builder-versions" aria-label="Template versions">
      <h2>Templates &amp; Versions</h2>
      {draft && <button type="button" className={`cos-builder-version${editing ? ' selected' : ''}`}
        aria-pressed={editing} disabled={writeBusy} onClick={() => choose(null)}>
        <span><strong>Working draft</strong>{dirty && <small>Unsaved changes</small>}</span>
      </button>}
      <h3 className="cos-builder-published-heading">Published versions</h3>
      {shownVersions.map(item => <button type="button" key={item.id}
        className={`cos-builder-version${selectedVersion?.id === item.id ? ' selected' : ''}`}
        aria-pressed={selectedVersion?.id === item.id} disabled={preview || writeBusy}
        onClick={() => choose({ id: item.id })}>
        <span><strong>{item.superseded ? 'Archived' : 'Published'} Version {item.number}</strong><small>{formatDate(item.publishedAt)}</small></span>
        {!item.superseded && <StatusBadge status="Current" tone="ok" />}
      </button>)}
      {!versions.length && <p className="cos-admin-muted">No published versions yet.</p>}
      {archived.length > 0 && <button type="button" className="cos-builder-text-action" aria-expanded={showArchived}
        onClick={() => setShowArchived(value => !value)}>{showArchived ? 'Hide archived versions' : 'Show archived versions'}</button>}
    </aside>

    <section className="cos-admin-card cos-admin-builder-editor" aria-labelledby="contract-template-heading">
      <div className="cos-builder-editor-header">
        <div>
          <h2 id="contract-template-heading" ref={heading} tabIndex={-1}>{title}</h2>
          {selectedVersion && versionContent && <p className="cos-admin-muted">Read only / {formatDate(selectedVersion.publishedAt)}</p>}
          {editing && <p className="cos-admin-muted" role="status">{dirty ? 'Unsaved changes' : 'Saved'}</p>}
        </div>
        {editing && <div className="cos-builder-top-actions">
          <button type="button" className="cos-builder-discard" ref={discardButton} onClick={openDiscard}
            disabled={preview || writeBusy || !draft?.contentHash}>Discard draft</button>
          <button type="button" onClick={save} disabled={preview || writeBusy || !draft?.historyReady || !dirty}><Save size={16} /> Save Draft</button>
          <button type="button" className="cos-admin-primary" ref={publishButton} disabled={preview || writeBusy || !draft?.historyReady}
            onClick={() => { setError(''); setPublishOpen(true); }}><Upload size={16} /> Review &amp; Publish</button>
        </div>}
        {selectedVersion && versionContent && (draft
          ? <button type="button" className="cos-admin-soft" disabled={writeBusy} onClick={() => choose(null)}>Open working draft</button>
          : <button type="button" className="cos-admin-primary" disabled={preview || writeBusy}
              onClick={() => startDraft(selectedVersion.id)}>Create draft from this version</button>)}
      </div>

      {conflict && <div className="cos-admin-alert warning" role="alert">
        <p>A newer draft was saved elsewhere. Your unsaved edits are still here.</p>
        <button type="button" className="cos-admin-soft" disabled={writeBusy} onClick={() => void reloadConflict()}>Load latest draft</button>
      </div>}
      {error && !publishOpen && !discardTarget && <p className="cos-admin-alert error" role="alert">{error}</p>}
      {readError && <div className="cos-admin-alert error" role="alert">{readError} <button type="button" className="cos-admin-soft" onClick={() => selection && choose({ ...selection })}>Retry</button></div>}
      {selection && !versionContent && !readError && <p role="status">Loading template…</p>}

      {!draft && !selection && <div className="cos-builder-start">
        <p>{current ? `Start a draft from Published Version ${current.number}, or select a version to read it here.` : 'Create a draft to set up the employer form and contract wording.'}</p>
        <button type="button" className="cos-admin-primary" disabled={preview || writeBusy} onClick={() => startDraft(current?.id)}>
          <Plus size={16} /> {current ? 'Edit published template' : 'New Draft'}
        </button>
      </div>}
      {selectedVersion && versionContent && draft && <p className="cos-admin-muted cos-builder-selection-note">Publish or discard the working draft before creating a draft from this version.</p>}

      {visibleContent && (editing || selection) && <>
        {editing ? <ContractFormLayoutEditor layout={formLayoutOf(visibleContent)}
          onChange={layout => onChange({ ...visibleContent, formLayout: layout })}
          termsEditor={<ContractTermsEditor content={visibleContent} onChange={onChange} legalReview={dirty ? undefined : review} />}
        /> : <div className="cos-builder-template-contents">
          {formLayoutOf(visibleContent).filter(section => section.visible !== false).map(section => <details key={section.key}>
            <summary>{section.title}</summary>
            {section.description && <p>{section.description}</p>}
            <ul>{section.fields.filter(field => field.visible).map(field => <li key={field.path}>
              {field.path === 'declarations.terms_accepted' ? <details><summary>Terms and Conditions</summary>
                <PublishedTerms content={visibleContent} />
              </details> : <>{field.label}{field.required && <small>Required</small>}</>}
            </li>)}</ul>
          </details>)}
        </div>}
        <details className="cos-builder-section cos-builder-agreement-wording" open={wordingOpen}
          onToggle={event => setWordingOpen(event.currentTarget.open)}>
          <summary className="cos-builder-section-bar cos-builder-section-title">Agreement wording &amp; signatures</summary>
          <div className="cos-builder-section-body">
            {editing ? <>
              {placeholderError && <p className="cos-admin-alert error" role="alert">{placeholderError}</p>}
              <ContractBuilderEditor content={visibleContent} onChange={onChange}
                placeholders={placeholders ?? []} placeholdersLoading={placeholders === null && !placeholderError} />
            </> : <LegalTemplateContents content={visibleContent} />}
          </div>
        </details>
      </>}

    </section>

    {discardTarget && <Modal title="Discard template draft" returnFocusRef={discardButton} dismissible={!writeBusy}
      onClose={() => setDiscardTarget(null)} size="max-w-md" className="cos-admin-draft-dialog" footer={<>
        <button className="cos-admin-soft" type="button" disabled={writeBusy} onClick={() => setDiscardTarget(null)}>Keep draft</button>
        <button className="cos-admin-primary cos-builder-discard-confirm" type="button" disabled={preview || writeBusy}
          onClick={confirmDiscard}>{writeBusy ? 'Discarding…' : 'Discard draft'}</button>
      </>}>
      <p>Discard the working draft and any unsaved edits?</p>
      {error && <p className="cos-admin-alert error" role="alert">{error}</p>}
    </Modal>}

    {publishOpen && <Modal title="Legal publication approval" returnFocusRef={publishButton} dismissible={!writeBusy}
      onClose={() => setPublishOpen(false)} size="max-w-xl" className="cos-admin-draft-dialog" footer={<>
        <button className="cos-admin-soft" type="button" disabled={writeBusy} onClick={() => setPublishOpen(false)}>Cancel</button>
        <button className="cos-admin-primary" type="button" disabled={preview || writeBusy || Boolean(publicationBlocker)} onClick={confirmPublish}>Confirm &amp; Publish</button>
      </>}>
      <p>{acceptanceEligible ? 'Confirm & Publish approves this contract and accepts the documented findings unchanged. All findings remain on record.'
        : 'Confirm & Publish approves this contract for publication.'} Issued and signed documents keep their original version.</p>
      {review?.findings.length ? <LegalReviewSummary findings={review.findings} /> : null}
      {publicationBlocker || error ? <div className="cos-admin-alert error" role="alert">{publicationBlocker || error}</div> : null}
    </Modal>}
  </div>;
}
