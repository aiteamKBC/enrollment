import { useState } from 'react';
import { btnPrimary, btnSecondary } from '@/pages/users/components/ui';
import { applyReconciliation, fetchReconciliation, type LearnerAim, type ReconciliationCandidate, type ReconciliationPreview } from './api';

const statusLabels: Record<ReconciliationCandidate['status'], string> = {
  missing: 'Missing', discrepancy: 'Changed', unchanged: 'Unchanged',
  invalid: 'Invalid', review_required: 'Review required', protected: 'Protected',
};

function statusStyle(status: ReconciliationCandidate['status']) {
  if (status === 'invalid') return 'bg-red-50 text-red-800';
  if (status === 'protected' || status === 'review_required') return 'bg-amber-50 text-amber-900';
  if (status === 'missing' || status === 'discrepancy') return 'bg-primary-50 text-primary-900';
  return 'bg-background-100 text-foreground-700';
}

function sourceLabel(source: string) {
  return ({ approved_rpl_report: 'Approved RPL report', signed_training_plan: 'Signed Training Plan' } as Record<string, string>)[source]
    || source.replaceAll('_', ' ');
}

export function SourceReconciliation({ aim, learnerId, onSaved }: {
  aim: LearnerAim; learnerId: string; onSaved: () => Promise<void>;
}) {
  const [preview, setPreview] = useState<ReconciliationPreview | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [reviewed, setReviewed] = useState(false);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [requestKey, setRequestKey] = useState(() => crypto.randomUUID());
  async function refresh() {
    setBusy(true); setError(''); setReviewed(false);
    try { setPreview(await fetchReconciliation(learnerId, aim)); setSelected([]); setRequestKey(crypto.randomUUID()); }
    catch (value) { setError(value instanceof Error ? value.message : 'Could not read source evidence.'); }
    finally { setBusy(false); }
  }
  async function apply() {
    if (!preview || !selected.length || !reason.trim() || !reviewed) return;
    setBusy(true); setError('');
    try {
      await applyReconciliation(learnerId, aim, preview, selected, reason, requestKey);
      await onSaved(); setPreview(null); setSelected([]); setReviewed(false); setReason(''); setRequestKey(crypto.randomUUID());
    } catch (value) { setError(value instanceof Error ? value.message : 'Could not apply the selected suggestions.'); }
    finally { setBusy(false); }
  }
  return <details className="rounded-xl border border-foreground-200/70">
    <summary className="cursor-pointer px-4 py-3 font-heading text-[14px] font-semibold">Review source suggestions</summary>
    <div className="space-y-3 border-t border-foreground-100 px-4 py-4 text-[13px]">
      <p className="text-foreground-600">Compare approved evidence with this learner aim. Existing records are never overwritten automatically.</p>
      <button type="button" className={btnSecondary} onClick={() => void refresh()} disabled={busy}>Refresh evidence</button>
      {preview?.candidates.map(row => {
        const eligible = row.status === 'missing' || row.status === 'discrepancy';
        return <div key={`${row.type}:${row.code}`} className="flex gap-3 rounded-lg border border-foreground-200 p-3">
          <input type="checkbox" aria-label={`Select HRS ${row.code} proposal`} className="mt-1 accent-primary-600" disabled={!eligible || busy}
            checked={selected.includes(row.code)} onChange={event => { setReviewed(false); setSelected(current => event.target.checked
              ? [...current, row.code] : current.filter(code => code !== row.code)); }} />
          <span className="min-w-0 flex-1 space-y-2">
            <span className="flex flex-wrap items-center gap-2"><strong>HRS {row.code}</strong>
              <span className={`rounded-md px-2 py-0.5 text-[11px] font-semibold ${statusStyle(row.status)}`}>{statusLabels[row.status]}</span></span>
            <span className="grid gap-2 sm:grid-cols-2">
              <span className="rounded-lg bg-background-100 px-3 py-2"><span className="block text-[11px] font-semibold uppercase tracking-wide text-foreground-700">Current ILR</span>
                <strong className="mt-1 block text-foreground-900">{row.current === null ? 'Missing' : `${row.current} hours`}</strong>
                {row.current_state && <span className="text-[12px] text-foreground-700">{row.current_state} record</span>}</span>
              <span className="rounded-lg bg-background-100 px-3 py-2"><span className="block text-[11px] font-semibold uppercase tracking-wide text-foreground-700">Proposed</span>
                <strong className="mt-1 block text-foreground-900">{row.proposed} hours</strong>
                <span className="text-[12px] text-foreground-700">{sourceLabel(row.source)}</span></span></span>
            <span className="block leading-relaxed text-foreground-700">{row.explanation}</span>
            <details className="text-[12px] text-foreground-600"><summary className="cursor-pointer font-medium">Source evidence details</summary>
              <span className="mt-1 block break-all">Record {row.source_id} · revision {row.source_revision}</span></details>
          </span>
        </div>;
      })}
      {preview && !preview.candidates.length && <p className="text-foreground-600">No verified values are available for automatic application.</p>}
      {preview?.issues.length ? <ul className="list-disc space-y-1 pl-5 text-foreground-600">{preview.issues.map(issue => <li key={issue}>{issue}</li>)}</ul> : null}
      {selected.length > 0 && <div className="space-y-3 border-t border-foreground-100 pt-4">
        <button type="button" className={btnSecondary} onClick={() => { setSelected([]); setReviewed(false); }}>Clear selection</button>
        <label className="block font-semibold">Reason for applying selected values · Required
          <textarea className="mt-1.5 w-full rounded-xl border border-foreground-200 p-3 font-normal" rows={2} value={reason}
            onChange={event => { setReason(event.target.value); setReviewed(false); }} /></label>
        {!reviewed ? <button type="button" className={btnPrimary} disabled={busy || !reason.trim()}
          onClick={() => setReviewed(true)}>Review {selected.length} selected suggestion{selected.length === 1 ? '' : 's'}</button>
          : <div className="space-y-2 rounded-lg border border-primary-200 bg-primary-50 p-3">
            <p className="font-semibold text-primary-900">Ready to apply {selected.map(code => `HRS ${code}`).join(', ')}</p>
            <p className="text-[12px] text-primary-900">The server will recheck the aim revision and source evidence before saving.</p>
            <button type="button" className={btnPrimary} disabled={busy} onClick={() => void apply()}>Apply reviewed suggestions</button>
          </div>}
      </div>}
      {error && <p role="alert" className="text-red-700">{error}</p>}
    </div>
  </details>;
}
