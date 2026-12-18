import { useEffect, useState } from 'react';
import type { BulkDocument, BulkSignManifest } from '@/features/compliance-documents/bulkSignApi';

export function BulkSignPanel({ data, busy, onView, onDownload, onConfirm }: {
  data: BulkSignManifest | null;
  busy: boolean;
  onView: (document: BulkDocument) => void;
  onDownload: (document: BulkDocument) => void;
  onConfirm: () => Promise<void>;
}) {
  const [consent, setConsent] = useState(false);
  const [reviewed, setReviewed] = useState<string[]>([]);
  useEffect(() => { setConsent(false); setReviewed([]); }, [data?.manifest]);
  if (!data?.documents.length) return null;
  return <section className="rounded-2xl border border-primary-200 bg-white p-5 shadow-sm" aria-label="Read and sign all eligible documents">
    <h2 className="font-heading text-lg font-semibold text-foreground-900">Read &amp; Sign All</h2>
    <p className="mt-1 text-sm text-foreground-600">Review the current issued versions below. Each document is signed separately with its own record and timestamp.</p>
    <ul className="mt-4 divide-y divide-background-200 rounded-xl border border-background-200">
      {data.documents.map(document => <li key={`${document.issueId}-${document.revisionId || 'original'}`} className="flex flex-wrap items-center justify-between gap-3 p-3 text-sm">
        <span className="font-medium text-foreground-900">{document.title} <span className="font-normal text-foreground-600">Version {document.version}</span></span>
        <span className="flex gap-2">
          <button type="button" className="font-semibold text-primary-700 underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-500" onClick={() => onView(document)}>View</button>
          <button type="button" className="font-semibold text-primary-700 underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-500" onClick={() => onDownload(document)}>Download</button>
        </span>
        <label className="flex w-full items-center gap-2 text-xs text-foreground-700"><input type="checkbox" className="accent-primary-700" checked={reviewed.includes(`${document.issueId}:${document.revisionId || ''}`)} disabled={busy} onChange={event => setReviewed(current => event.target.checked ? [...current, `${document.issueId}:${document.revisionId || ''}`] : current.filter(value => value !== `${document.issueId}:${document.revisionId || ''}`))} />I have reviewed this version</label>
      </li>)}
    </ul>
    {data.signatureReady && data.manifest ? <>
      <label className="mt-4 flex items-start gap-3 text-sm text-foreground-900">
        <input type="checkbox" className="mt-1 h-4 w-4 shrink-0 accent-primary-700" checked={consent} disabled={busy} onChange={event => setConsent(event.target.checked)} />
        <span>{data.declaration}</span>
      </label>
      <button type="button" className="mt-4 rounded-xl bg-primary-700 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-500"
        disabled={!consent || busy || reviewed.length !== data.documents.length} onClick={() => void onConfirm()}>{busy ? 'Signing…' : 'Confirm & Sign All Documents'}</button>
    </> : <p role="status" className="mt-4 text-sm text-amber-800">A valid finalised ILR signature is required before these documents can be signed together. Individual signing remains available.</p>}
  </section>;
}
