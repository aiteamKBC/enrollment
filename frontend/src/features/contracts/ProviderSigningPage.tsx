import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { FileCheck2, LockKeyhole } from 'lucide-react';
import { Panel } from '@/components/ui/Panel';
import { SignaturePad } from '@/pages/users/wizard/steps/SignaturePad';
import { useAuth } from '@/hooks/useAuth.helpers';
import { contractPdf, contractRequest } from './httpClient';
import './contract.css';

type Document = { url: string; sha256: string; issueId: string; termsVersion: string };

export default function ProviderSigningPage() {
  const { contractId } = useParams();
  const { auth } = useAuth();
  const [document, setDocument] = useState<Document | null>(null);
  const [reviewed, setReviewed] = useState(false);
  const [accepted, setAccepted] = useState(false);
  const [showSignature, setShowSignature] = useState(false);
  const [completed, setCompleted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => () => { if (document) URL.revokeObjectURL(document.url); }, [document]);

  const open = async () => {
    if (!contractId) return;
    setBusy(true); setError('');
    try {
      const next = await contractPdf(`/provider/${contractId}/pdf/`);
      if (!next.issueId || !next.sha256 || !next.termsVersion) throw new Error('Issued PDF metadata is missing.');
      setDocument(next); setReviewed(false); setAccepted(false); setShowSignature(false);
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not open PDF.'); }
    finally { setBusy(false); }
  };
  const review = async () => {
    if (!document || !contractId) return;
    setBusy(true); setError('');
    try {
      await contractRequest(`/provider/${contractId}/review/`, { method: 'POST', body: JSON.stringify({ issueId: document.issueId, sha256: document.sha256 }) });
      setReviewed(true);
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not confirm review.'); }
    finally { setBusy(false); }
  };
  const sign = async (signature: string) => {
    if (!document || !contractId || !reviewed || !accepted) return;
    setBusy(true); setError('');
    try {
      await contractRequest(`/provider/${contractId}/sign/`, { method: 'POST', body: JSON.stringify({
        issueId: document.issueId, sha256: document.sha256, reviewedHash: document.sha256,
        termsVersion: document.termsVersion, acceptedTerms: true, authorityDeclared: true, signature,
      }) });
      setCompleted(true); setShowSignature(false);
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not countersign.'); }
    finally { setBusy(false); }
  };

  return <div className="contract-page"><header className="contract-header"><div className="contract-brand"><span className="contract-brand-mark">K</span><div><strong>Kent Business College</strong><span>Provider countersignature</span></div></div><span className="contract-header-secure"><LockKeyhole size={14} /> Authorised staff</span></header>
    <main className="contract-main"><Panel className="contract-section-panel" padding="lg"><div className="contract-section-heading"><div><span className="contract-step-overline">CONTRACT OF SERVICES</span><h1>Provider countersignature</h1><p>Open and review the same issued PDF signed by the Employer Representative.</p></div><FileCheck2 size={24} /></div>
      {error ? <div className="contract-alert error" role="alert">{error}</div> : null}
      {completed ? <div className="contract-alert info" role="status">The provider signature and completed PDF were recorded.</div> : <>
        <button type="button" className="contract-button-secondary" disabled={busy} onClick={() => void open()}>Open issued PDF</button>
        {document ? <><p>Issue {document.issueId} · Terms {document.termsVersion}</p><iframe title="Issued Contract of Services PDF for provider review" src={document.url} className="contract-issued-pdf" /><p className="contract-field-hint">Unsigned SHA-256: {document.sha256}</p>
          <label className="contract-section-confirmation"><input type="checkbox" checked={reviewed} disabled={reviewed || busy} onChange={() => void review()} /><span>I reviewed this exact issued PDF.</span></label></> : null}
        {reviewed ? <><label className="contract-section-confirmation"><input type="checkbox" checked={accepted} onChange={event => setAccepted(event.target.checked)} /><span>I accept the provider obligations in Terms version {document?.termsVersion} and am authorised to countersign for the Learning Provider named in the issued document.</span></label>
          {!showSignature ? <button type="button" className="contract-button-primary" disabled={!accepted || busy} onClick={() => setShowSignature(true)}>Continue to countersignature</button> : <SignaturePad signatoryName={auth.user?.fullName || ''} onCommit={sign} onCancel={() => setShowSignature(false)} />}</> : null}</>}
    </Panel></main></div>;
}
