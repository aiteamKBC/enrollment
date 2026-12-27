import { useEffect, useRef, useState } from 'react';
import { AlertCircle, CheckCircle2, X } from 'lucide-react';
import { readLearnerJson } from '@/api/learnerRead';
import { btnSecondary } from '@/pages/users/components/ui';

type Issue = { section: string; field: string; reason: string; status: string; action?: 'employment_status' };
type Details = { ready: boolean; issues: Issue[] };
const groups = ['Learner reporting identity', 'Learning aims', 'Financial records', 'Hours records',
  'Funding and monitoring', 'Reporting and validation checks'];

function ReadinessDialog({ learnerId, year, onClose }: { learnerId: string | number; year: string; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [result, setResult] = useState<Details | null>(null);
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => { if (element?.open) element.close(); };
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setFailed(false);
    setResult(null);
    void readLearnerJson<Details>(`/enrolment_api/learners/${encodeURIComponent(learnerId)}/ilr/readiness/?year=${encodeURIComponent(year)}`, { signal })
      .then(data => {
        if (!Array.isArray(data?.issues) || data.ready !== (data.issues.length === 0)
            || data.issues.some(issue => !groups.includes(issue.section) || !issue.field || !issue.reason || !issue.status)) {
          throw new Error('Incomplete readiness response');
        }
        if (!signal.aborted) setResult(data);
      }).catch(() => { if (!signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [learnerId, year, retry]);
  return <dialog ref={dialog} aria-label="Reporting readiness details" onCancel={event => { event.stopPropagation(); onClose(); }}
    className="w-[min(94vw,43rem)] rounded-2xl border border-foreground-200 bg-background-50 p-0 text-foreground-900 shadow-2xl backdrop:bg-foreground-900/50">
    <div className="flex max-h-[88dvh] flex-col text-left text-[13px]">
      <header className="flex items-start justify-between gap-3 border-b border-foreground-200 px-5 py-4">
        <div><h2 className="font-heading text-[18px] font-semibold">Reporting readiness details</h2>
          {result && <p className="mt-1 text-foreground-600">{year.replace('-', '/')} · {result.issues.length} outstanding {result.issues.length === 1 ? 'issue' : 'issues'}</p>}</div>
        <button type="button" aria-label="Close readiness details" className="rounded-lg p-1 hover:bg-foreground-100" onClick={onClose}><X size={20} /></button>
      </header>
      <div className="min-h-0 space-y-5 overflow-y-auto px-5 py-4">
        {failed ? <div role="alert">Readiness could not be verified. <button type="button" className="font-semibold text-primary-700 underline" onClick={() => setRetry(n => n + 1)}>Retry</button></div>
          : !result ? <p role="status">Checking reporting requirements…</p>
          : result.ready ? <p role="status">The current revision is now ready. Refresh the learner list to see the latest status.</p>
          : groups.map(group => {
            const items = result.issues.filter(item => item.section === group);
            return items.length > 0 && <section key={group}>
              <h3 className="rounded-lg bg-primary-50 px-3 py-2 text-[14px] font-semibold text-primary-800">{group} ({items.length})</h3>
              <ul className="divide-y divide-foreground-100">{items.map((item, index) => <li key={index} className="px-2 py-2.5">
                <div className="flex flex-wrap items-start justify-between gap-1.5">
                  <strong className="break-words font-semibold">{item.field}</strong>
                  <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-900">{item.status}</span>
                </div><p className="mt-1 break-words text-foreground-700">{item.reason}</p>
                {item.action === 'employment_status' && <a href={`/users/${encodeURIComponent(learnerId)}?tab=ilr`}
                  className="mt-1 inline-block font-semibold text-primary-700 underline">Edit employment status</a>}
              </li>)}</ul>
            </section>;
          })}
      </div>
      <footer className="flex justify-end border-t border-foreground-200 px-5 py-3"><button type="button" className={btnSecondary} onClick={onClose}>Close</button></footer>
    </div>
  </dialog>;
}

export function ReportingReadiness({ ready, learnerId, year }: {
  ready?: boolean | null; learnerId: string | number; year: string;
}) {
  const [open, setOpen] = useState(false);
  const style = 'inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-1 text-[12px] font-semibold';
  if (ready === true) return <span className={`${style} bg-green-100 text-green-800`}><CheckCircle2 size={14} />Ready</span>;
  if (ready !== false) return <span className="text-[12px] text-foreground-600">Readiness unavailable</span>;
  return <>
    <button type="button" aria-haspopup="dialog" onClick={() => setOpen(true)}
      className={`${style} bg-amber-100 text-amber-900 underline decoration-dotted underline-offset-2 hover:bg-amber-200 focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-500`}>
      <AlertCircle size={14} />Not ready
    </button>
    {open && <ReadinessDialog learnerId={learnerId} year={year} onClose={() => setOpen(false)} />}
  </>;
}
