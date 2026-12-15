import { useState } from 'react';
import { btnPrimary, btnSecondary } from '@/pages/users/components/ui';
import type { QaState } from './reportingAdminApi';

const statusLabel: Record<string, string> = {
  draft: 'Draft', validation_incomplete: 'Validation incomplete', validation_failed: 'Validation failed',
  ready_for_qa: 'Ready for QA', review_required: 'Review required', qa_verified: 'QA verified',
  qa_rejected: 'QA rejected', qa_stale: 'QA stale · re-review required',
};

export function ReportingValidationPanel({ state, busy, onRun, onDecision }: {
  state: QaState | null; busy: boolean; onRun: () => Promise<void>;
  onDecision: (decision: 'verified' | 'rejected', reason: string) => Promise<void>;
}) {
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  if (!state) return null;
  const issues = state.validation?.issues || [];
  function resolve(issue: typeof issues[number]) {
    const group = issue.path.split('.')[0];
    const target = (issue.record_id && document.getElementById(`reporting-record-${issue.record_id}`))
      || (issue.aim_id && document.getElementById(`reporting-aim-group-${issue.aim_id}-${group}`))
      || (!issue.aim_id && document.getElementById(`reporting-group-${group}`))
      || (issue.aim_id && document.getElementById(`reporting-aim-${issue.aim_id}`))
      || (issue.path.startsWith('learner') || issue.path.startsWith('employment') ||
          issue.path.startsWith('health') || issue.path.startsWith('prior_attainment') ||
          issue.path.startsWith('provider_learner')
        ? document.getElementById('reporting-learner') : null)
      || document.getElementById('reporting-correction');
    target?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    target?.focus();
  }
  async function decide(decision: 'verified' | 'rejected') {
    if (!reason.trim()) { setError('Record the QA decision reason.'); return; }
    setError('');
    try { await onDecision(decision, reason); setReason(''); }
    catch (value) { setError(value instanceof Error ? value.message : 'QA decision could not be recorded.'); }
  }
  return <section className="rounded-2xl border border-foreground-200 bg-background-50 p-4 sm:p-5" aria-labelledby="reporting-validation-title">
    <div className="flex flex-wrap items-start justify-between gap-3"><div><h3 id="reporting-validation-title" className="font-heading text-[16px] font-semibold">Reporting validation</h3>
      <p className="mt-1 text-[12px] text-foreground-600">Candidate {state.candidate?.number ?? 'not sealed'} · {statusLabel[state.status] || state.status}</p></div>
      <button type="button" className={btnPrimary} disabled={busy || !state.candidate} onClick={() => void onRun()}>Run validation</button></div>
    {state.validation && <><div className="mt-4 flex flex-wrap gap-3 text-[12px]"><strong className="text-red-700">{state.validation.counts.error || 0} errors</strong>
      <strong className="text-amber-800">{state.validation.counts.warning || 0} warnings</strong>
      <strong>{state.validation.counts.review_required || 0} require review</strong>
      <span className="text-foreground-600">Rules {state.validation.rule_release}</span></div>
      {issues.length ? <ul className="mt-4 space-y-2">{issues.map((issue, index) => <li key={`${issue.code}:${issue.path}:${index}`}
        className="flex flex-wrap items-start justify-between gap-2 rounded-lg border border-foreground-100 p-3 text-[12px]">
        <div className="min-w-0 flex-1"><strong className={issue.severity === 'error' ? 'text-red-700' : issue.severity === 'warning' ? 'text-amber-800' : 'text-foreground-800'}>{issue.severity.replace('_', ' ')}</strong>
          <span className="ml-2 text-foreground-600">{issue.official_rule || 'Local check'}</span>
          <p className="mt-1">{issue.message}</p><p className="mt-1 text-foreground-600">{issue.aim_label ||
            (issue.episode_id ? 'Programme episode' : 'Learner')}: {issue.path.split('.').at(-1)?.replaceAll('_', ' ')}</p>
          <details className="mt-2 text-[11px] text-foreground-600"><summary className="cursor-pointer">Technical location</summary>
            <p className="mt-1 break-all">Path: {issue.path}</p>{issue.aim_id && <p className="break-all">Aim ID: {issue.aim_id}</p>}
            {issue.record_id && <p className="break-all">Record ID: {issue.record_id}</p>}</details></div>
        <button type="button" className={btnSecondary} onClick={() => resolve(issue)}>Resolve</button></li>)}</ul>
        : <p className="mt-3 text-[12px]">No issues in the implemented rule subset.</p>}</>}
    {state.qa && <p className="mt-4 rounded-lg bg-background-100 p-3 text-[12px]">{statusLabel[state.qa.decision] || state.qa.decision} by {state.qa.reviewer} on {new Date(state.qa.at).toLocaleString('en-GB')}. Reason: {state.qa.reason}</p>}
    <p className="mt-3 text-[12px] text-foreground-600">Human QA is {state.human_qa_required ? 'required by this provider' : 'optional for this provider'}.
      Current local validation is always required before diagnostic XML.</p>
    {state.can_review && state.candidate && !state.qa && <div className="mt-4 border-t border-foreground-100 pt-4">
      <label className="block text-[12px] font-medium">QA decision reason<textarea className="mt-1 w-full rounded-xl border border-foreground-200 p-3 text-[13px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-500"
        rows={2} value={reason} onChange={event => setReason(event.target.value)} /></label>
      <div className="mt-3 flex flex-wrap gap-2"><button type="button" className={btnPrimary} disabled={busy || !state.validation?.ready_for_qa || !reason.trim()} onClick={() => void decide('verified')}>Verify candidate</button>
        <button type="button" className={btnSecondary} disabled={busy || !reason.trim()} onClick={() => void decide('rejected')}>Reject candidate</button></div></div>}
    <p className="mt-4 text-[12px] text-foreground-600">QA verification is separate from diagnostic XML, full-return validation, submission and government acceptance.</p>
    {error && <p role="alert" className="mt-3 text-[12px] text-red-700">{error}</p>}
  </section>;
}
