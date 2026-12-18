import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { fetchContractOnboarding, type ContractOnboardingStatus } from '@/api/contractOnboarding';
import { contractPdf, contractRequest, uploadExternalContract } from '../httpClient';
import { AssessmentOverrideControl } from './AssessmentOverrideControl';
import { ContractPdfCanvasPreview } from './ContractPdfCanvasPreview';

type Contract = { id: string; status: string };
type SystemPdf = { kind: 'draft' | 'issued' | 'employer' | 'signed'; issueId: string | null; issuedAt: string | null; current: boolean };
type ExternalPdf = { id: string; filename: string; status: string; uploadedAt: string; uploadedBy: string;
  events: { action: string; reason: string; actor: string; at: string }[] };
const actionStyle = 'text-[11px] font-semibold text-primary-700 hover:underline disabled:opacity-50';
const statuses: Record<string, string> = {
  not_required: 'Not required', legal_unavailable: 'Awaiting approved contract terms',
  not_sent: 'Not yet sent', awaiting_employer: 'Awaiting employer',
  employer_completing: 'Employer completing', correction_pending: 'Correction under review',
  awaiting_employer_signature: 'Awaiting employer signature',
  awaiting_provider_signature: 'Employer signed · awaiting KBC signature',
  completed: 'Fully signed', invitation_expired: 'Invitation expired',
};

export function LearnerContractTab({ learnerId, legacyDocuments = [], onOpenLegacy }: {
  learnerId: string | number;
  legacyDocuments?: { id: string; docLabel: string }[];
  onOpenLegacy?: (id: string) => void;
}) {
  const [contracts, setContracts] = useState<Contract[]>([]);
  const [status, setStatus] = useState<ContractOnboardingStatus | null>(null);
  const [systemPdfs, setSystemPdfs] = useState<SystemPdf[]>([]);
  const [externalPdfs, setExternalPdfs] = useState<ExternalPdf[]>([]);
  const [externalAvailable, setExternalAvailable] = useState(true);
  const [preview, setPreview] = useState<{ url: string; name: string; learnerId: string } | null>(null);
  const [previewVisible, setPreviewVisible] = useState(false);
  const [decision, setDecision] = useState<{ row: ExternalPdf; action: 'approved' | 'rejected'; reason: string } | null>(null);
  const [page, setPage] = useState(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const uploadInput = useRef<HTMLInputElement>(null);
  const learnerGeneration = useRef(0);
  // Issued and signed PDFs are immutable per issue ID. Keep their authenticated
  // Blob URLs only for this learner tab; a new tab/session still fetches with
  // normal authorisation. Failed requests are never cached.
  const pdfCache = useRef(new Map<string, Promise<Awaited<ReturnType<typeof contractPdf>>>>());
  const learner = encodeURIComponent(String(learnerId));
  const externalPath = `/admin/learners/${learner}/external-documents/`;
  const refresh = useCallback(async () => {
    const [a, b, c] = await Promise.allSettled([
      contractRequest<{ results: Contract[] }>(`/admin/?learnerId=${learner}`),
      fetchContractOnboarding(String(learnerId)),
      contractRequest<{ documents: ExternalPdf[] }>(externalPath),
    ]);
    if (a.status === 'fulfilled') setContracts(a.value.results);
    if (b.status === 'fulfilled') setStatus(b.value);
    if (c.status === 'fulfilled') { setExternalPdfs(c.value.documents); setExternalAvailable(true); }
    else setExternalAvailable(false);
    const first = a.status === 'fulfilled' ? a.value.results[0] : null;
    if (first) {
      try { setSystemPdfs((await contractRequest<{ documents: SystemPdf[] }>(`/admin/${first.id}/documents/`)).documents); }
      catch { setSystemPdfs([]); }
    } else setSystemPdfs([]);
  }, [learner, learnerId, externalPath]);
  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    const cache = pdfCache.current;
    const generation = learnerGeneration;
    return () => { generation.current++;
      for (const pending of cache.values()) void pending.then(pdf => URL.revokeObjectURL(pdf.url), () => {}); cache.clear(); };
  }, [learnerId]);
  const current = [...systemPdfs].filter(row => row.current).sort((a, b) => (b.issuedAt || '').localeCompare(a.issuedAt || '') ||
    ({ signed: 3, employer: 2, issued: 1, draft: 0 }[b.kind] - { signed: 3, employer: 2, issued: 1, draft: 0 }[a.kind]))[0];
  const systemPath = current && contracts[0] ? `/admin/${contracts[0].id}/pdf/?kind=${current.kind}${current.issueId ? `&issueId=${current.issueId}` : ''}` : '';
  const pdfPath = (row: ExternalPdf) => `${externalPath}${row.id}/pdf/`;
  const open = async (path: string, name: string, download = false) => {
    const generation = learnerGeneration.current;
    setBusy(true); setError('');
    try {
      let pending = pdfCache.current.get(path);
      if (!pending) {
        pending = contractPdf(path).catch(cause => { pdfCache.current.delete(path); throw cause; });
        pdfCache.current.set(path, pending);
      }
      const pdf = await pending;
      if (generation !== learnerGeneration.current) return;
      if (download) {
        const link = document.createElement('a'); link.href = pdf.url; link.download = name;
        document.body.append(link); link.click(); link.remove();
      } else { setPage(1); setPreview({ url: pdf.url, name, learnerId: String(learnerId) }); setPreviewVisible(true); }
    } catch (cause) { if (generation === learnerGeneration.current) setError(cause instanceof Error ? cause.message : 'Could not open PDF.'); }
    finally { if (generation === learnerGeneration.current) setBusy(false); }
  };
  const upload = async (file: File) => {
    setBusy(true); setError('');
    try { await uploadExternalContract(externalPath, file); await refresh(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not upload PDF.'); }
    finally { setBusy(false); if (uploadInput.current) uploadInput.current.value = ''; }
  };
  const decide = async (row: ExternalPdf, action: 'reviewed' | 'approved' | 'rejected', reason = '') => {
    if (action !== 'reviewed' && !reason.trim()) return;
    setBusy(true); setError('');
    try {
      await contractRequest(`${externalPath}${row.id}/review/`, { method: 'POST', body: JSON.stringify({ action, reason }) });
      await refresh(); setDecision(null);
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not record review.'); }
    finally { setBusy(false); }
  };
  return <div id="contract-of-services-document" className="mb-2 scroll-mt-24 rounded-lg border border-foreground-200 bg-white">
    <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
      <span className="inline-flex min-w-0 items-center gap-1.5 text-[12px] text-foreground-700">
        <i className="ri-file-pdf-line text-red-500" /><strong>Contract of Services</strong>
        <span className="rounded-full bg-background-200 px-2 py-0.5 text-[10px] font-semibold">{status ? statuses[status.state] || 'In progress' : 'Checking status'}</span>
      </span>
      <span className="flex flex-wrap items-center gap-3">
        {contracts[0] && <Link className={actionStyle} to={`/users/contracts?contractId=${contracts[0].id}`}>View contract</Link>}
        {systemPath && <><button className={actionStyle} disabled={busy} onClick={() => void open(systemPath, 'System-generated contract')}>Preview</button>
          <button className={actionStyle} disabled={busy} onClick={() => void open(systemPath, 'contract-of-services.pdf', true)}>Download</button></>}
        <input ref={uploadInput} type="file" className="hidden" accept="application/pdf,.pdf" aria-label="Upload externally signed Contract of Services PDF"
          onChange={event => { const file = event.target.files?.[0]; if (file) void upload(file); }} />
        {externalAvailable ? <button className={actionStyle} disabled={busy} onClick={() => uploadInput.current?.click()}>Upload</button>
          : <span className="text-[11px] text-amber-700" title="External document storage is unavailable in this environment.">Upload unavailable</span>}
      </span>
    </div>
    <div className="px-3 pb-2 text-[11px] text-foreground-500">
      {current ? `System-generated PDF: ${current.kind === 'signed' ? 'fully signed' : current.kind === 'employer' ? 'employer signed' : current.kind === 'issued' ? 'issued unsigned' : 'draft'}` : 'No system-generated PDF available yet.'}
    </div>
    {externalPdfs.length > 0 && <details className="border-t border-foreground-100 px-3 py-2 text-[11px]"><summary className="cursor-pointer font-semibold">External uploads ({externalPdfs.length})</summary>
      <p className="mt-2 text-foreground-500">Approval records document review only. It does not complete the contract or grant assessment access.</p>
      {externalPdfs.map(row => <div key={row.id} className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-foreground-100 pt-2">
        <span><strong>{row.filename}</strong> · External upload · {row.status.replaceAll('_', ' ')} · {new Date(row.uploadedAt).toLocaleString('en-GB')}</span>
        <span className="flex flex-wrap gap-3">
          <button className={actionStyle} disabled={busy} onClick={() => void open(pdfPath(row), row.filename)}>Preview</button>
          <button className={actionStyle} disabled={busy} onClick={() => void open(pdfPath(row), row.filename, true)}>Download</button>
          {row.status === 'pending_review' && <button className={actionStyle} disabled={busy} onClick={() => void decide(row, 'reviewed')}>Mark reviewed</button>}
          {row.status === 'reviewed' && <><button className={actionStyle} disabled={busy} onClick={() => setDecision({ row, action: 'approved', reason: '' })}>Approve</button>
            <button className={actionStyle} disabled={busy} onClick={() => setDecision({ row, action: 'rejected', reason: '' })}>Reject</button></>}
        </span>
        {row.events.length > 0 && <details className="w-full text-foreground-500"><summary className="cursor-pointer">Review history ({row.events.length})</summary>
          {row.events.map((event, index) => <p key={index}>{event.action} by {event.actor} on {new Date(event.at).toLocaleString('en-GB')}{event.reason ? ` — ${event.reason}` : ''}</p>)}</details>}
      </div>)}
    </details>}
    {legacyDocuments.length > 0 && <details className="border-t border-foreground-100 px-3 py-2 text-[11px]"><summary className="cursor-pointer font-semibold">Earlier document uploads ({legacyDocuments.length})</summary>
      {legacyDocuments.map(row => <div key={row.id} className="mt-2 flex items-center justify-between gap-2">
        <span>{row.docLabel} · Legacy upload · Unverified</span>
        <button className={actionStyle} onClick={() => onOpenLegacy?.(row.id)}>Open document</button>
      </div>)}
    </details>}
    {status?.required && <div className="border-t border-foreground-100 px-3 pb-2"><AssessmentOverrideControl learnerId={learnerId} onChange={refresh} /></div>}
    {error && <p className="px-3 pb-2 text-[11px] text-red-700" role="alert">{error}</p>}
    {decision && <div className="fixed inset-0 z-[2100] flex items-center justify-center bg-black/60 p-4" role="dialog" aria-modal="true" aria-label="Review external contract PDF">
      <div className="w-full max-w-lg rounded-xl bg-white p-5 shadow-xl">
        <h3 className="text-base font-semibold">{decision.action === 'approved' ? 'Approve' : 'Reject'} external contract PDF?</h3>
        <p className="mt-2 text-sm text-foreground-600">{decision.row.filename}. This review decision does not complete the contract or unlock Initial Assessment.</p>
        <label className="mt-3 block text-sm font-semibold">Reason for decision
          <textarea className="mt-1 min-h-24 w-full rounded-lg border border-foreground-300 p-2" maxLength={1000} required value={decision.reason}
            onChange={event => setDecision({ ...decision, reason: event.target.value })} /></label>
        {error && <p className="mt-2 text-sm text-red-700" role="alert">{error}</p>}
        <div className="mt-3 flex justify-end gap-3"><button className={actionStyle} disabled={busy} onClick={() => setDecision(null)}>Cancel</button>
          <button className="rounded-lg bg-primary-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50" disabled={busy || !decision.reason.trim()}
            onClick={() => void decide(decision.row, decision.action, decision.reason)}>{decision.action === 'approved' ? 'Approve' : 'Reject'}</button></div>
      </div>
    </div>}
    {preview && preview.learnerId === String(learnerId) && <div className="fixed inset-0 z-[2000] items-center justify-center bg-black/70 p-4" style={{ display: previewVisible ? 'flex' : 'none' }} role="dialog" aria-modal="true" aria-hidden={!previewVisible} aria-label={`${preview.name} preview`}>
      <div className="flex max-h-[95vh] w-full max-w-5xl flex-col rounded-xl bg-white p-4 shadow-xl">
        <div className="flex justify-between gap-3"><strong>{preview.name}</strong><button className={actionStyle} onClick={() => setPreviewVisible(false)}>Close</button></div>
        <div className="mt-2 flex gap-3"><button className={actionStyle} disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous page</button><span>Page {page}</span><button className={actionStyle} onClick={() => setPage(page + 1)}>Next page</button></div>
        <div className="mt-2 overflow-auto"><ContractPdfCanvasPreview url={preview.url} page={page} zoom="fit" /></div>
      </div>
    </div>}
  </div>;
}
