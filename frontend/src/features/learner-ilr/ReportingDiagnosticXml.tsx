import { useState } from 'react';
import { btnPrimary, btnSecondary } from '@/pages/users/components/ui';
import type { DiagnosticArtifact, DiagnosticStatus } from './reportingAdminApi';

export function ReportingDiagnosticXml({ status, busy, onGenerate, learnerId, year = '2026-27' }: {
  status: DiagnosticStatus | null; busy: boolean;
  learnerId: string; year?: string;
  onGenerate: (reason: string) => Promise<DiagnosticArtifact>;
}) {
  const [reason, setReason] = useState('');
  const [artifact, setArtifact] = useState<DiagnosticArtifact | null>(null);
  const [error, setError] = useState('');
  if (!status) return null;
  async function preview() {
    setError(''); setArtifact(null);
    try { setArtifact(await onGenerate(reason)); }
    catch (value) { setError(value instanceof Error ? value.message : 'Diagnostic XML could not be generated.'); }
  }
  function download() {
    if (!artifact) return;
    const blob = new Blob([artifact.xml], { type: 'application/xml;charset=utf-8' });
    const address = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = address;
    link.download = artifact.filename;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(address), 1000);
  }
  return <section className="rounded-2xl border border-foreground-200 bg-background-50 p-4 sm:p-5" aria-labelledby="diagnostic-xml-title">
    <h3 id="diagnostic-xml-title" className="font-heading text-[16px] font-semibold">Individual XML diagnostic</h3>
    <p className="mt-1 text-[12px] text-foreground-600">One learner for checking the 2026/27 XML structure. This is not a complete provider return or a submission.</p>
    <dl className="mt-4 grid gap-3 text-[12px] sm:grid-cols-3">
      <div><dt className="text-foreground-600">Collection year</dt><dd className="font-semibold">2026/27</dd></div>
      <div><dt className="text-foreground-600">Candidate</dt><dd className="font-semibold">{status.candidate ? `Revision ${status.candidate.number}` : 'None sealed'}</dd></div>
      <div><dt className="text-foreground-600">Local validation</dt><dd className="font-semibold">{status.validation
        ? `${status.validation.counts.error || 0} errors, ${status.validation.counts.review_required || 0} to review` : 'Not run'}</dd></div>
    </dl>
    <p className="mt-3 text-[12px]">Human QA: {status.human_qa_required ? 'required by provider' : 'optional for this provider'}.
      {status.qa?.decision === 'qa_verified' ? ' This candidate was verified.' : ''}</p>
    {status.diagnostic_xml && <p className="mt-2 text-[12px]">Latest diagnostic: {status.diagnostic_xml.current_candidate
      ? 'generated for this candidate' : 'belongs to an earlier candidate'} on {new Date(status.diagnostic_xml.generated_at).toLocaleString('en-GB')}.</p>}
    {status.diagnostic_xml?.filename && <a className="mt-2 inline-block text-[12px] font-semibold text-primary-700 underline"
      href={`/enrolment_api/learners/${encodeURIComponent(learnerId)}/ilr/reporting-profile/${encodeURIComponent(year)}/diagnostic-xml/${status.diagnostic_xml.event_id}/download/`}>Download stored diagnostic</a>}
    {status.diagnostic_export_blockers?.length ? <ul className="mt-3 list-inside list-disc space-y-1 text-[12px] text-amber-900">
      {status.diagnostic_export_blockers.map(item => <li key={item}>{item}</li>)}</ul> : null}
    {status.can_generate && status.candidate && <div className="mt-4 border-t border-foreground-100 pt-4">
      <label className="block text-[12px] font-medium">Reason for diagnostic export<textarea
        className="mt-1 w-full rounded-xl border border-foreground-200 bg-background-50 p-3 text-[13px]"
        rows={2} value={reason} onChange={event => setReason(event.target.value)} /></label>
      <button type="button" className={`${btnPrimary} mt-3`} disabled={busy || !reason.trim() || !status.diagnostic_export_eligible}
        onClick={() => void preview()}>Generate XML preview</button></div>}
    {artifact && <div className="mt-4 space-y-3"><p className="text-[12px] font-semibold text-emerald-800">Official XSD validation passed. Diagnostic artifact generated.</p>
      <pre className="max-h-80 overflow-auto rounded-xl border border-foreground-200 bg-background-100 p-3 text-[11px]">{artifact.xml}</pre>
      <button type="button" className={btnSecondary} onClick={download}>Download diagnostic XML</button>
      <details className="text-[11px] text-foreground-600"><summary className="cursor-pointer">Technical artifact details</summary>
        <p className="mt-2 break-all">Artifact SHA-256: {artifact.artifact_sha256}</p>
        <p className="break-all">Snapshot SHA-256: {artifact.snapshot_sha256}</p>
        <p className="break-all">XSD SHA-256: {artifact.xsd_sha256}</p></details></div>}
    {error && <p role="alert" className="mt-3 text-[12px] text-red-700">{error}</p>}
  </section>;
}
