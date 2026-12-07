import { useEffect, useState } from 'react';
import { contractRequest, contractTemplatePdfPreview } from '../httpClient';
import { LegalTemplatePreview } from './LegalTemplateEditor';
import type { TemplateOverview } from './ContractAdminPage';

type Revision = {
  id: string; draftSeriesId: string; revision: number; contentHash: string;
  createdAt: string; createdBy: string; action: string; active: boolean;
};
type Detail = { revision: Revision; content: Record<string, unknown> };
type Comparison = { left: Revision; right: Revision; changedKeys: string[] };

const date = (value: string) => new Date(value).toLocaleString('en-GB', {
  dateStyle: 'medium', timeStyle: 'short',
});

export function DraftRevisionHistory({ draft, preview, busy, dirty, onWrite, onOpenPdf }: {
  draft: TemplateOverview['draft']; preview: boolean; busy: boolean; dirty: boolean;
  onWrite: (path: string, payload: unknown, success: string) => Promise<void>;
  onOpenPdf: (url: string, label: string) => void;
}) {
  const [rows, setRows] = useState<Revision[]>([]);
  const [total, setTotal] = useState(0);
  const [selected, setSelected] = useState<Detail | null>(null);
  const [leftId, setLeftId] = useState('');
  const [rightId, setRightId] = useState('');
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const activeSnapshotId = draft?.snapshotId;
  const activeSeriesId = draft?.draftSeriesId;
  const historyReady = draft?.historyReady;
  const hasDraft = Boolean(draft);

  useEffect(() => {
    if (preview || (hasDraft && !historyReady)) return;
    let cancelled = false;
    setLoading(true);
    void contractRequest<{ results: Revision[]; count?: number }>('/admin/templates/revisions/?limit=50')
      .then(result => {
        if (cancelled) return;
        setRows(result.results);
        setTotal(result.count ?? result.results.length);
        setLeftId(current => current || result.results.find(row => row.revision === 1
          && (!activeSeriesId || row.draftSeriesId === activeSeriesId))?.id
          || result.results.at(-1)?.id || '');
        setRightId(current => current || activeSnapshotId || result.results[0]?.id || '');
        setError('');
      })
      .catch(cause => { if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not load revisions.'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [activeSnapshotId, activeSeriesId, hasDraft, historyReady, preview]);

  const loadOlder = async () => {
    setLoading(true);
    try {
      const result = await contractRequest<{ results: Revision[]; count: number }>(
        `/admin/templates/revisions/?limit=50&offset=${rows.length}`);
      setRows(current => [...current, ...result.results]);
      setTotal(result.count); setError('');
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not load older revisions.'); }
    finally { setLoading(false); }
  };

  const view = async (id: string) => {
    try {
      setSelected(await contractRequest<Detail>(`/admin/templates/revisions/${id}/`));
      setError('');
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not open revision.'); }
  };
  const compare = async () => {
    if (!leftId || !rightId) return;
    try {
      const params = new URLSearchParams({ left: leftId, right: rightId });
      setComparison(await contractRequest<Comparison>(`/admin/templates/revisions/compare/?${params}`));
      setError('');
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not compare revisions.'); }
  };
  const previewPdf = async () => {
    if (!selected) return;
    setPreviewing(true);
    try {
      const result = await contractTemplatePdfPreview(selected.content);
      onOpenPdf(result.url, `Draft revision ${selected.revision.revision} preview`);
      setError('');
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not preview revision.'); }
    finally { setPreviewing(false); }
  };
  const restore = async () => {
    if (!draft?.contentHash || !selected || busy || dirty) return;
    if (!window.confirm(`Restore draft revision ${selected.revision.revision} as a new revision?`)) return;
    try {
      await onWrite(`/admin/templates/revisions/${selected.revision.id}/restore/`,
        { revision: draft.revision, contentHash: draft.contentHash }, 'Earlier content restored as a new draft revision.');
      setSelected(null);
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not restore revision.'); }
  };

  return <section className="cos-builder-draft-history" aria-label="Draft Revision History">
    <h3>Draft Revision History</h3>
    {preview ? <p className="cos-admin-muted">Open the live Admin Portal to inspect saved revisions.</p>
      : draft && !draft.historyReady ? <p className="cos-admin-muted">Revision history is awaiting the approved baseline setup.</p>
      : <>
        {loading ? <p className="cos-admin-muted" role="status">Loading draft revisions…</p> : null}
        <ol className="cos-builder-revision-list">{rows.map(row => <li key={row.id}>
          <button type="button" onClick={() => void view(row.id)}>
            <strong>Draft Revision {row.revision}</strong>
            <small>{date(row.createdAt)} · {row.createdBy}</small>
          </button>
          <span>{row.active ? 'Current working draft' : draft && row.draftSeriesId === draft.draftSeriesId
            ? 'Historical · Read only' : 'Earlier draft cycle · Read only'}</span>
        </li>)}</ol>
        {rows.length < total ? <button type="button" className="cos-builder-text-action" disabled={loading} onClick={() => void loadOlder()}>Load older revisions</button> : null}
        {rows.length > 1 ? <div className="cos-builder-revision-compare">
          <label>From revision<select aria-label="From revision" value={leftId} onChange={event => setLeftId(event.target.value)}>{rows.map(row => <option key={row.id} value={row.id}>Draft Revision {row.revision}{draft && row.draftSeriesId !== draft.draftSeriesId ? ' · earlier cycle' : ''}</option>)}</select></label>
          <label>To revision<select aria-label="To revision" value={rightId} onChange={event => setRightId(event.target.value)}>{rows.map(row => <option key={row.id} value={row.id}>Draft Revision {row.revision}{draft && row.draftSeriesId !== draft.draftSeriesId ? ' · earlier cycle' : ''}</option>)}</select></label>
          <button type="button" onClick={() => void compare()}>Compare revisions</button>
        </div> : null}
        {comparison ? <div className="cos-builder-revision-result" role="status"><strong>Draft Revision {comparison.left.revision} to {comparison.right.revision}</strong>
          <p>{comparison.changedKeys.length ? `Changed: ${comparison.changedKeys.join(', ')}` : 'No content differences.'}</p></div> : null}
      </>}
    {error ? <div className="cos-admin-alert error" role="alert">{error}</div> : null}
    {selected ? <div className="cos-admin-pdf-overlay" role="dialog" aria-modal="true" aria-label={`Draft Revision ${selected.revision.revision}`}>
      <div className="cos-builder-modal"><div className="cos-admin-card-head"><h2>Draft Revision {selected.revision.revision} · Read only</h2><button type="button" onClick={() => setSelected(null)}>Close</button></div>
        <p className="cos-admin-muted">Saved {date(selected.revision.createdAt)} by {selected.revision.createdBy}. Historical content cannot be edited.</p>
        <div className="cos-builder-revision-actions"><button type="button" disabled={previewing} onClick={() => void previewPdf()}>{previewing ? 'Rendering PDF…' : 'Preview historical PDF'}</button>
          <button type="button" disabled={preview || busy || dirty || selected.revision.active || !draft?.contentHash} onClick={() => void restore()}>Restore as new revision</button></div>
        <LegalTemplatePreview content={selected.content} label={`Draft Revision ${selected.revision.revision}`} />
      </div>
    </div> : null}
  </section>;
}
