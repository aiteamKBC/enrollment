import { useEffect, useRef, useState, type ReactNode } from 'react';
import { btnPrimary, btnSecondary } from '@/pages/users/components/ui';
import type { DiagnosticArtifact, DiagnosticStatus, QaState, ReportingProfile } from './reportingAdminApi';

const input = 'w-full rounded-xl border border-foreground-200 bg-background-50 px-3 py-2 text-[13px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-500';
const statusText: Record<string, string> = {
  draft: 'Reporting draft', validation_incomplete: 'Validation incomplete', validation_failed: 'Blocking validation errors',
  ready_for_qa: 'Locally validated', review_required: 'Review required', qa_verified: 'QA verified',
  qa_rejected: 'QA rejected', qa_stale: 'QA review is stale',
};

function ActionDialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const element = ref.current; element?.showModal(); return () => { if (element?.open) element.close(); }; }, []);
  return <dialog ref={ref} aria-label={title} onCancel={onClose}
    className="w-[min(94vw,46rem)] max-h-[90vh] rounded-2xl border border-foreground-200 bg-background-50 p-0 shadow-2xl backdrop:bg-foreground-900/40">
    <div className="max-h-[90vh] overflow-y-auto p-5 sm:p-6">{children}</div>
  </dialog>;
}

export function ReportingActions({ profile, state, diagnostic, busy, learnerId, year, history,
  onRun, onDecision, onGenerate, onResolve, onContinueDraft, canPrepare = false, canValidateEntry = false, onPrepare }: {
  profile: ReportingProfile | null; state: QaState | null; diagnostic: DiagnosticStatus | null; busy: boolean;
  learnerId: string; year: string; history?: ReactNode;
  onRun: () => Promise<void>;
  onDecision: (decision: 'verified' | 'rejected', reason: string) => Promise<void>;
  onGenerate: (reason: string) => Promise<DiagnosticArtifact>;
  onResolve: (issue: NonNullable<QaState['validation']>['issues'][number]) => void;
  onContinueDraft: () => void;
  canValidateEntry?: boolean; canPrepare?: boolean; onPrepare?: () => void;
}) {
  const [panel, setPanel] = useState<'history' | 'issues' | 'qa' | 'xml' | null>(null);
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [artifact, setArtifact] = useState<DiagnosticArtifact | null>(null);
  const [working, setWorking] = useState(false);
  const issues = state?.validation?.issues || [];
  const counts = state?.validation?.counts;
  const status = state ? statusText[state.status] || state.status.replaceAll('_', ' ') : 'Validation not run';
  const close = () => { setPanel(null); setError(''); setReason(''); };
  async function decide(decision: 'verified' | 'rejected') {
    setWorking(true); setError('');
    try { await onDecision(decision, reason); close(); }
    catch (value) { setError(value instanceof Error ? value.message : 'QA decision could not be recorded.'); }
    finally { setWorking(false); }
  }
  async function generate() {
    setWorking(true); setError(''); setArtifact(null);
    try { setArtifact(await onGenerate(reason)); }
    catch (value) { setError(value instanceof Error ? value.message : 'Diagnostic XML could not be generated.'); }
    finally { setWorking(false); }
  }
  function download() {
    if (!artifact) return;
    const address = URL.createObjectURL(new Blob([artifact.xml], { type: 'application/xml;charset=utf-8' }));
    const link = document.createElement('a'); link.href = address; link.download = artifact.filename; link.click();
    window.setTimeout(() => URL.revokeObjectURL(address), 1000);
  }
  const stored = diagnostic?.diagnostic_xml;
  return <><section className="rounded-2xl border border-foreground-200/70 bg-background-50 px-4 py-3 shadow-sm sm:px-5" aria-labelledby="reporting-actions-title">
    <div className="flex flex-wrap items-center justify-between gap-3"><div>
      <h3 id="reporting-actions-title" className="font-heading text-[15px] font-semibold">Reporting actions</h3>
      <p className="mt-0.5 text-[12px] text-foreground-600">{status} · {state?.candidate ? `Revision ${state.candidate.number}` : 'No export snapshot'}
        {counts && ` · ${counts.error || 0} errors · ${counts.warning || 0} warnings · ${counts.review_required || 0} require review`}</p>
      {issues.length > 0 && <button type="button" className="mt-1 text-[12px] font-semibold text-primary-700 underline" onClick={() => setPanel('issues')}>View validation findings</button>}
    </div><div className="flex flex-wrap items-center gap-2">
      {!profile?.candidate && !profile?.open_draft && onPrepare && <button type="button" className={btnSecondary} disabled={busy || !canPrepare} onClick={onPrepare}>
        Prepare export snapshot</button>}
      <button type="button" className={btnSecondary} disabled={busy || (!state?.candidate && !canValidateEntry)} onClick={() => void onRun()}>Run Validation</button>
      <button type="button" className={btnSecondary} onClick={() => setPanel('history')}>Show History</button>
      {state?.human_qa_required && <button type="button" className={btnSecondary} onClick={() => setPanel('qa')}>Human QA</button>}
      <button type="button" className={btnPrimary} disabled={!diagnostic?.diagnostic_export_eligible} onClick={() => setPanel('xml')}>Export to XML</button>
    </div></div>
    {!diagnostic?.diagnostic_export_eligible && diagnostic?.diagnostic_export_blockers?.map(message =>
      <p key={message} className="mt-1 text-[12px] text-amber-800">{message}</p>)}
    <p className="mt-1 text-[11px] text-foreground-600">Local validation and diagnostic XML are not government acceptance or a complete provider return.</p>
  </section>
    {panel === 'history' && <ActionDialog title="Reporting history" onClose={close}>
      <div className="flex items-start justify-between gap-3"><div><h3 className="font-heading text-[17px] font-semibold">Reporting history</h3>
        <p className="mt-1 text-[12px] text-foreground-600">Sealed revisions, audit events and frozen base episode records are read only.</p></div>
        <button type="button" className={btnSecondary} onClick={close}>Close</button></div>
      {profile?.open_draft && <div className="mt-4 rounded-lg border border-amber-300 bg-amber-50 p-3 text-[12px]">
        <strong>Saved ILR draft revision {profile.open_draft.revision}</strong>. Run Validation to prepare an immutable export snapshot.
        <button type="button" className="ml-2 font-semibold text-primary-700 underline" onClick={() => { close(); onContinueDraft(); }}>Review export source changes</button></div>}
      <div className="mt-4 space-y-2">{profile?.revisions?.length ? profile.revisions.map(item =>
        <div key={item.id} className="rounded-lg border border-foreground-100 p-3 text-[12px]"><strong>Revision {item.number}</strong>
          <span className="ml-2 text-foreground-600">{new Date(item.created_at).toLocaleString('en-GB')} · {item.origin}</span>
          <p className="mt-1">{item.reason}</p><details className="mt-1 text-foreground-600"><summary className="cursor-pointer">Technical identity</summary>
            <p className="break-all">Revision ID: {item.id}</p><p className="break-all">Snapshot SHA-256: {item.sha256}</p></details></div>)
        : <p className="text-[12px]">No sealed revisions recorded.</p>}</div>
      {profile?.audit_events?.length ? <details className="mt-4 text-[12px]"><summary className="cursor-pointer font-semibold">Audit events ({profile.audit_events.length})</summary>
        <ol className="mt-2 space-y-2">{profile.audit_events.map(item => <li key={item.id} className="border-b border-foreground-100 pb-2">
          <strong>{item.event_type.replaceAll('_', ' ')}</strong> · {new Date(item.occurred_at).toLocaleString('en-GB')} · {item.actor}
          <p>{item.reason}</p></li>)}</ol></details> : null}
      {stored?.filename && <a className="mt-4 inline-block text-[12px] font-semibold text-primary-700 underline"
        href={`/enrolment_api/learners/${encodeURIComponent(learnerId)}/ilr/reporting-profile/${encodeURIComponent(year)}/diagnostic-xml/${stored.event_id}/download/`}>Download stored diagnostic XML</a>}
      {history && <div className="mt-4 border-t border-foreground-100 pt-3">{history}</div>}
    </ActionDialog>}
    {panel === 'issues' && <ActionDialog title="Validation findings" onClose={close}>
      <div className="flex items-start justify-between gap-3"><h3 className="font-heading text-[17px] font-semibold">Validation findings</h3>
        <button type="button" className={btnSecondary} onClick={close}>Close</button></div>
      <ul className="mt-4 space-y-2">{issues.map((issue, index) => <li key={`${issue.code}:${issue.path}:${index}`}
        className="flex flex-wrap items-start justify-between gap-2 rounded-lg border border-foreground-100 p-3 text-[12px]">
        <div className="min-w-0 flex-1"><strong>{issue.official_rule || issue.code}</strong> · {issue.severity.replaceAll('_', ' ')}
          <p className="mt-1">{issue.message}</p><p className="text-foreground-600">{issue.aim_label || 'Learner'} · {issue.path}</p></div>
        <button type="button" className={btnSecondary} onClick={() => { close(); onResolve(issue); }}>Resolve</button></li>)}</ul>
    </ActionDialog>}
    {panel === 'qa' && <ActionDialog title="Human QA" onClose={close}>
      <h3 className="font-heading text-[17px] font-semibold">Human QA</h3>
      <p className="mt-1 text-[12px] text-foreground-600">{state?.human_qa_required ? 'Required by this provider' : 'Optional for this provider'}.
        Local validation is required before a diagnostic export.</p>
      {state?.qa && <p className="mt-3 rounded-lg bg-background-100 p-3 text-[12px]">{state.qa.decision.replaceAll('_', ' ')} by {state.qa.reviewer}
        on {new Date(state.qa.at).toLocaleString('en-GB')}. Reason: {state.qa.reason}</p>}
      {state?.can_review && state.candidate && !state.qa ? <div className="mt-4 space-y-3">
        <label className="block text-[12px] font-medium">Decision reason and evidence<textarea className={`${input} mt-1`} rows={2}
          value={reason} onChange={event => setReason(event.target.value)} /></label>
        <div className="flex flex-wrap gap-2"><button type="button" className={btnPrimary}
          disabled={busy || working || !state.validation?.ready_for_qa || !reason.trim()} onClick={() => void decide('verified')}>Verify candidate</button>
          <button type="button" className={btnSecondary} disabled={busy || working || !reason.trim()}
            onClick={() => void decide('rejected')}>Reject candidate</button></div></div>
        : <p className="mt-3 text-[12px]">No QA decision is available for the current validation state.</p>}
      {error && <p role="alert" className="mt-3 text-[12px] text-red-700">{error}</p>}
      <button type="button" className={`${btnSecondary} mt-4`} onClick={close}>Close</button>
    </ActionDialog>}
    {panel === 'xml' && <ActionDialog title="Export diagnostic XML" onClose={close}>
      <h3 className="font-heading text-[17px] font-semibold">Export diagnostic XML</h3>
      <p className="mt-1 text-[12px] text-foreground-600">Individual diagnostic for {year.replace('-', '/')}.
        It is not a complete provider return or a submission.</p>
      <p className="mt-3 text-[12px]">{diagnostic?.validation
        ? `${diagnostic.validation.counts.error || 0} validation errors · ${diagnostic.validation.counts.review_required || 0} require review`
        : 'Run local validation before exporting.'} Human QA is {diagnostic?.human_qa_required ? 'required' : 'optional'}.</p>
      {diagnostic?.diagnostic_export_blockers?.length ? <ul className="mt-3 list-inside list-disc text-[12px] text-amber-900">
        {diagnostic.diagnostic_export_blockers.map(item => <li key={item}>{item}</li>)}</ul> : null}
      {stored?.filename && <a className="mt-3 inline-block text-[12px] font-semibold text-primary-700 underline"
        href={`/enrolment_api/learners/${encodeURIComponent(learnerId)}/ilr/reporting-profile/${encodeURIComponent(year)}/diagnostic-xml/${stored.event_id}/download/`}>Download stored diagnostic</a>}
      {diagnostic?.can_generate && diagnostic.candidate && <div className="mt-4 border-t border-foreground-100 pt-4">
        <label className="block text-[12px] font-medium">Reason for diagnostic export<textarea className={`${input} mt-1`} rows={2}
          value={reason} onChange={event => setReason(event.target.value)} /></label>
        <button type="button" className={`${btnPrimary} mt-3`} disabled={busy || working || !reason.trim() || !diagnostic.diagnostic_export_eligible}
          onClick={() => void generate()}>Generate XML preview</button></div>}
      {artifact && <div className="mt-4 space-y-3"><p className="text-[12px] font-semibold text-emerald-800">Pinned XSD validation passed. Diagnostic artifact stored.</p>
        <details className="text-[12px]"><summary className="cursor-pointer">Preview XML</summary><pre className="mt-2 max-h-72 overflow-auto rounded-lg border border-foreground-100 p-3 text-[11px]">{artifact.xml}</pre></details>
        <button type="button" className={btnSecondary} onClick={download}>Download diagnostic XML</button>
        <details className="text-[11px] text-foreground-600"><summary className="cursor-pointer">Artifact integrity</summary>
          <p className="break-all">SHA-256: {artifact.artifact_sha256}</p><p className="break-all">Revision: {artifact.candidate_id}</p></details></div>}
      {error && <p role="alert" className="mt-3 text-[12px] text-red-700">{error}</p>}
      <button type="button" className={`${btnSecondary} mt-4`} onClick={close}>Close</button>
    </ActionDialog>}
  </>;
}
