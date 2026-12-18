import { useRef, useState } from 'react';
import { issueOnboardingReview, type OnboardingReviewSlot } from '@/api/reviewForm';
import type { LearnerKind } from '@/api/extendedIlr';

type Result = { type: string; label: string; status: 'issued' | 'failed' | 'skipped'; message: string };

export function ReviewIssueAll({ kind, learnerId, reviews, onIssued }: {
  kind: LearnerKind; learnerId: string; reviews: OnboardingReviewSlot[]; onIssued: () => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [results, setResults] = useState<Result[]>([]);
  const [busy, setBusy] = useState(false);
  const running = useRef(false);
  const ready = (row: OnboardingReviewSlot) => !row.issued && row.draft && row.completed && Boolean(row.eventKey);
  const show = () => { setSelected(reviews.filter(ready).map(row => row.type)); setResults([]); setOpen(true); };
  const confirm = async () => {
    if (running.current || !selected.length) return;
    running.current = true; setBusy(true);
    const outcomes: Result[] = [];
    for (const row of reviews) {
      if (!ready(row) || !selected.includes(row.type)) {
        outcomes.push({ type: row.type, label: row.label, status: 'skipped', message: row.issued ? 'Already issued.' : !row.draft ? 'Prepare and complete the review first.' : !row.completed ? 'Complete and save the review first.' : 'Not selected.' });
        continue;
      }
      try {
        await issueOnboardingReview(kind, learnerId, row.type, row.eventKey);
        outcomes.push({ type: row.type, label: row.label, status: 'issued', message: 'Issued the reviewed version.' });
      } catch (cause) {
        outcomes.push({ type: row.type, label: row.label, status: 'failed', message: cause instanceof Error ? cause.message : 'Issue failed.' });
      }
      setResults([...outcomes]);
    }
    try { await onIssued(); } catch { /* Per-review outcomes remain visible. */ }
    setResults(outcomes); setBusy(false); running.current = false;
  };
  return <>
    <button type="button" className="rounded-lg border border-primary-200 bg-primary-50 px-3 py-1.5 text-xs font-semibold text-primary-700 hover:bg-primary-100" onClick={show}>Issue All</button>
    {open && <div role="dialog" aria-modal="true" aria-label="Issue review documents" className="fixed inset-0 z-[2100] flex items-center justify-center bg-black/60 p-4">
      <div className="max-h-[90vh] w-full max-w-xl overflow-auto rounded-xl bg-white p-5 shadow-xl">
        <h3 className="font-heading text-lg font-semibold">Issue review documents</h3>
        <p className="mt-1 text-sm text-foreground-600">Only completed review drafts can be issued. Each review retains its own content, version and signatures.</p>
        <ul className="mt-4 divide-y divide-foreground-100 border-y border-foreground-100">
          {reviews.map(row => <li key={row.type} className="flex items-start gap-3 py-3 text-sm">
            <input type="checkbox" className="mt-1 accent-primary-700" aria-label={`Issue ${row.label}`} checked={selected.includes(row.type)} disabled={busy || !ready(row) || results.length > 0} onChange={event => setSelected(current => event.target.checked ? [...current, row.type] : current.filter(type => type !== row.type))} />
            <span><strong>{row.label}</strong><small className="ml-2 text-foreground-600">{row.issued ? 'Already issued' : ready(row) ? 'Ready' : !row.draft ? 'Prepare and complete the review first' : 'Complete and save the draft first'}</small></span>
          </li>)}
        </ul>
        {results.length > 0 && <div role="status" className="mt-4 text-sm"><strong>Results</strong><ul className="mt-1 space-y-1">{results.map(row => <li key={row.type}>{row.label}: {row.status} — {row.message}</li>)}</ul></div>}
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" className="rounded-lg border px-3 py-2 text-sm" disabled={busy} onClick={() => setOpen(false)}>Close</button>
          {results.length === 0 && <button type="button" className="rounded-lg bg-primary-700 px-3 py-2 text-sm font-semibold text-white disabled:opacity-50" disabled={busy || !selected.length} onClick={() => { void confirm(); }}>{busy ? 'Issuing…' : `Confirm issue of ${selected.length}`}</button>}
        </div>
      </div>
    </div>}
  </>;
}
