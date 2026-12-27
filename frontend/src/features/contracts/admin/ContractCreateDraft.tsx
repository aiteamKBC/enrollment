import { useEffect, useRef, useState, type RefObject } from 'react';
import { Search } from 'lucide-react';
import { Modal } from '@/pages/users/components/Modal';
import { contractRequest } from '../httpClient';

type Learner = { id: number; name: string; reference: string; organisation: string; programme: string };
type ReviewedLearner = Learner & { programmeRef: string | null; ready: boolean; reason: string | null };

export function ContractCreateDraft({ preview, enabled, onCreate, onClose, returnFocusRef }: {
  preview: boolean;
  enabled: boolean;
  onCreate: (learnerId: number) => Promise<void>;
  onClose: () => void;
  returnFocusRef: RefObject<HTMLButtonElement | null>;
}) {
  const searchInput = useRef<HTMLInputElement>(null);
  const createButton = useRef<HTMLButtonElement>(null);
  const [search, setSearch] = useState('');
  const [results, setResults] = useState<Learner[]>([]);
  const [selected, setSelected] = useState<ReviewedLearner | null>(null);
  const [searching, setSearching] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState('');
  const query = search.trim();
  const canCreate = !preview && enabled && selected?.ready === true;

  useEffect(() => {
    searchInput.current?.focus({ preventScroll: true });
  }, []);

  useEffect(() => {
    if (!selected) return;
    (canCreate ? createButton.current : searchInput.current)?.focus({ preventScroll: true });
  }, [selected, canCreate]);

  useEffect(() => {
    if (preview || selected || query.length < 2) return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = window.setTimeout(() => {
      void contractRequest<{ results: Learner[] }>(`/admin/learners/?q=${encodeURIComponent(query)}`, { signal })
        .then(data => { if (!signal.aborted) setResults(data.results); })
        .catch(cause => { if (!signal.aborted) setError(cause instanceof Error ? cause.message : 'Could not search learners.'); })
        .finally(() => { if (!signal.aborted) setSearching(false); });
    }, 300);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [query, preview, selected]);

  const changeSearch = (value: string) => {
    setSearch(value);
    if (!selected && value.trim() === query) return;
    setSelected(null);
    setResults([]);
    setError('');
    setSearching(value.trim().length >= 2);
  };

  const choose = async (learner: Learner) => {
    if (preview || reviewing) return;
    setReviewing(true);
    setError('');
    try {
      setSelected(await contractRequest<ReviewedLearner>(`/admin/learners/${learner.id}/`));
      setResults([]);
      setSearch(learner.name);
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not review learner.'); }
    finally { setReviewing(false); }
  };

  const create = async () => {
    if (!selected || !canCreate || creating) return;
    setCreating(true);
    setError('');
    try { await onCreate(selected.id); onClose(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not create draft.'); }
    finally { setCreating(false); }
  };

  return (
    <Modal
      title="Create a draft contract"
      onClose={onClose}
      returnFocusRef={returnFocusRef}
      dismissible={!creating}
      size="max-w-xl"
      className="cos-admin-create-dialog"
      footer={<>
        <button type="button" className="cos-admin-soft" disabled={creating} onClick={onClose}>Cancel</button>
        <button ref={createButton} type="button" className="cos-admin-primary" disabled={!canCreate || creating} onClick={() => void create()}>
          {creating ? 'Creating…' : 'Create draft'}
        </button>
      </>}
    >
      <label className="cos-admin-search-label">
        <Search size={15} aria-hidden="true" />
        <input ref={searchInput} aria-label="Search learner for new contract" type="search" value={search}
          onChange={event => changeSearch(event.target.value)} placeholder="Search learner name or reference"
          disabled={preview} readOnly={reviewing || creating} />
      </label>
      {searching && <p className="cos-admin-muted" role="status">Searching learners…</p>}
      {reviewing && <p className="cos-admin-muted" role="status">Checking learner details…</p>}
      {error ? <p className="cos-admin-alert error" role="alert">{error}</p> : null}
      {results.length > 0 && <div className="cos-admin-learner-results">
        {results.map(learner => <button key={learner.id} type="button" disabled={reviewing} onClick={() => void choose(learner)}>
          <strong>{learner.name}</strong><small>Ref {learner.reference} · {learner.organisation}</small>
        </button>)}
      </div>}
      {!preview && query.length >= 2 && !selected && !searching && !reviewing && !error && results.length === 0 && (
        <p className="cos-admin-muted" role="status">No learners found.</p>
      )}
      {selected && <div className="cos-admin-selected-learner">
        <strong>{selected.name}</strong>
        <dl>
          <div><dt>Reference</dt><dd>{selected.reference}</dd></div>
          <div><dt>Organisation</dt><dd>{selected.organisation}</dd></div>
          <div><dt>Programme</dt><dd>{selected.programme}</dd></div>
        </dl>
        {selected.reason && <p className="cos-admin-alert error" role="alert">{selected.reason}</p>}
      </div>}
      {preview ? <p className="cos-admin-muted">Learner search uses the authenticated Admin Portal only.</p> : !enabled ? <p className="cos-admin-muted">An approved contract template is required.</p> : null}
    </Modal>
  );
}
