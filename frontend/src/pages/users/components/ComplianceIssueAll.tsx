import { useRef, useState } from 'react';
import { issueAgreement } from '@/api/apprenticeshipAgreement';
import { issueIlrDocument } from '@/api/ilrDocument';
import { issueTrainingPlanDocument } from '@/api/trainingPlanDocument';
import { issueWrittenAgreement } from '@/api/writtenAgreement';

type Key = 'apprenticeship-agreement' | 'ilr' | 'training-plan' | 'written-agreement';
type Item = { key: Key; label: string; status: 'ready' | 'blocked' | 'already_issued'; reason: string };
type Result = { key: Key; label: string; status: 'issued' | 'failed' | 'skipped'; message: string };
const issue: Record<Key, (id: string) => Promise<unknown>> = {
  'apprenticeship-agreement': issueAgreement,
  ilr: issueIlrDocument,
  'training-plan': issueTrainingPlanDocument,
  'written-agreement': issueWrittenAgreement,
};

export function ComplianceIssueAll({ learnerId, onIssued }: { learnerId: string; onIssued: () => Promise<void> }) {
  const [items, setItems] = useState<Item[] | null>(null);
  const [selected, setSelected] = useState<Key[]>([]);
  const [results, setResults] = useState<Result[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const running = useRef(false);
  const open = async () => {
    if (running.current) return;
    setBusy(true); setError(''); setResults([]);
    try {
      const response = await fetch(`/learner_api/documents/${encodeURIComponent(learnerId)}/issue-readiness/`, { credentials: 'include', cache: 'no-store' });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Could not check document readiness.');
      const rows: Item[] = data.documents;
      setItems(rows);
      setSelected(rows.filter(row => row.status === 'ready').map(row => row.key));
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not check document readiness.'); }
    finally { setBusy(false); }
  };
  const confirm = async () => {
    if (running.current || !items || !selected.length) return;
    running.current = true; setBusy(true); setError('');
    const outcomes: Result[] = [];
    for (const row of items) {
      if (row.status !== 'ready' || !selected.includes(row.key)) {
        outcomes.push({ key: row.key, label: row.label, status: 'skipped', message: row.status === 'blocked' ? row.reason : row.status === 'already_issued' ? 'Already issued.' : 'Not selected.' });
        continue;
      }
      try {
        await issue[row.key](learnerId);
        outcomes.push({ key: row.key, label: row.label, status: 'issued', message: 'Issued the current version.' });
      } catch (cause) {
        outcomes.push({ key: row.key, label: row.label, status: 'failed', message: cause instanceof Error ? cause.message : 'Issue failed.' });
      }
      setResults([...outcomes]);
    }
    try { await onIssued(); } catch { /* Individual outcomes remain available. */ }
    setResults(outcomes); setBusy(false); running.current = false;
  };
  return <>
    <button type="button" className="rounded-lg border border-primary-200 bg-primary-50 px-3 py-1.5 text-xs font-semibold text-primary-700 hover:bg-primary-100 disabled:opacity-50" disabled={busy} onClick={() => { void open(); }}>Issue All</button>
    {error && <p role="alert" className="mt-2 text-xs text-red-700">{error}</p>}
    {items && <div role="dialog" aria-modal="true" aria-label="Issue compliance documents" className="fixed inset-0 z-[2100] flex items-center justify-center bg-black/60 p-4">
      <div className="max-h-[90vh] w-full max-w-xl overflow-auto rounded-xl bg-white p-5 shadow-xl">
        <h3 className="font-heading text-lg font-semibold">Issue compliance documents</h3>
        <p className="mt-1 text-sm text-foreground-600">Review the ready documents. Each uses its existing Issue action and keeps its own version and signatures.</p>
        <ul className="mt-4 divide-y divide-foreground-100 border-y border-foreground-100">
          {items.map(row => <li key={row.key} className="flex items-start gap-3 py-3 text-sm">
            <input type="checkbox" aria-label={`Issue ${row.label}`} className="mt-1 accent-primary-700" disabled={busy || row.status !== 'ready' || results.length > 0} checked={selected.includes(row.key)} onChange={event => setSelected(current => event.target.checked ? [...current, row.key] : current.filter(key => key !== row.key))} />
            <span><strong>{row.label}</strong><span className="ml-2 text-xs text-foreground-500">{row.status === 'ready' ? 'Ready' : row.status === 'already_issued' ? 'Already issued' : 'Blocked'}</span><small className="block text-foreground-600">{row.reason}</small></span>
          </li>)}
        </ul>
        {results.length > 0 && <div role="status" className="mt-4 text-sm"><strong>Results</strong><ul className="mt-1 space-y-1">{results.map(row => <li key={row.key}>{row.label}: {row.status} — {row.message}</li>)}</ul></div>}
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" className="rounded-lg border px-3 py-2 text-sm" disabled={busy} onClick={() => setItems(null)}>Close</button>
          {results.length === 0 && <button type="button" className="rounded-lg bg-primary-700 px-3 py-2 text-sm font-semibold text-white disabled:opacity-50" disabled={busy || !selected.length} onClick={() => { void confirm(); }}>{busy ? 'Issuing…' : `Confirm issue of ${selected.length}`}</button>}
        </div>
      </div>
    </div>}
  </>;
}
