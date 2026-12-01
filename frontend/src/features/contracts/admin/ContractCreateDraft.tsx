import { useEffect, useState } from 'react';
import { Search } from 'lucide-react';
import { contractRequest } from '../httpClient';

type Learner = { id: number; name: string; reference: string; organisation: string; programme: string };
type ReviewedLearner = Learner & { programmeRef: string | null; ready: boolean; reason: string | null };

export function ContractCreateDraft({ preview, enabled, onCreate }: {
  preview: boolean;
  enabled: boolean;
  onCreate: (learnerId: number) => Promise<void>;
}) {
  const [search, setSearch] = useState('');
  const [results, setResults] = useState<Learner[]>([]);
  const [selected, setSelected] = useState<ReviewedLearner | null>(null);
  const [loading, setLoading] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (preview || selected || search.trim().length < 2) { setResults([]); return; }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      setLoading(true);
      void contractRequest<{ results: Learner[] }>(`/admin/learners/?q=${encodeURIComponent(search.trim())}`)
        .then(data => { if (!cancelled) { setResults(data.results); setError(''); } })
        .catch(cause => { if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not search learners.'); })
        .finally(() => { if (!cancelled) setLoading(false); });
    }, 300);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [search, preview, selected]);

  const choose = async (learner: Learner) => {
    if (preview) return;
    setLoading(true); setError('');
    try {
      setSelected(await contractRequest<ReviewedLearner>(`/admin/learners/${learner.id}/`));
      setResults([]);
      setSearch(learner.name);
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not review learner.'); }
    finally { setLoading(false); }
  };

  const create = async () => {
    if (!selected?.ready || !enabled || preview) return;
    setCreating(true);
    try { await onCreate(selected.id); setSelected(null); setSearch(''); }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not create draft.'); }
    finally { setCreating(false); }
  };

  return <details className="cos-admin-create-panel">
    <summary>Create a draft contract</summary>
    <div className="cos-admin-create-body">
      <label className="cos-admin-search-label"><Search size={15} /><input aria-label="Search learner for new contract" type="search" value={search}
        onChange={event => { setSearch(event.target.value); setSelected(null); }} placeholder="Search learner name or reference" disabled={preview} /></label>
      {loading ? <p className="cos-admin-muted">Searching learners…</p> : null}
      {error ? <p className="cos-admin-alert error" role="alert">{error}</p> : null}
      {results.length ? <div className="cos-admin-learner-results">{results.map(learner => <button key={learner.id} type="button" onClick={() => void choose(learner)}>
        <strong>{learner.name}</strong><small>Ref {learner.reference} · {learner.organisation}</small>
      </button>)}</div> : search.trim().length >= 2 && !selected && !loading && !preview ? <p className="cos-admin-muted">No learners found.</p> : null}
      {selected ? <div className="cos-admin-selected-learner"><strong>{selected.name}</strong><dl><div><dt>Reference</dt><dd>{selected.reference}</dd></div><div><dt>Organisation</dt><dd>{selected.organisation}</dd></div><div><dt>Programme</dt><dd>{selected.programme}</dd></div></dl>{selected.reason ? <p className="cos-admin-alert error">{selected.reason}</p> : null}<button type="button" className="cos-admin-primary" disabled={!selected.ready || !enabled || creating} onClick={() => void create()}>{creating ? 'Creating…' : 'Create draft'}</button></div> : null}
      {preview ? <p className="cos-admin-muted">Learner search uses the authenticated Admin Portal only.</p> : !enabled ? <p className="cos-admin-muted">An approved contract template is required.</p> : null}
    </div>
  </details>;
}
