import { useEffect, useRef, useState } from 'react';
import type { PDFDocumentProxy } from 'pdfjs-dist';
import pdfWorkerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
import { Link } from 'react-router-dom';
import { POLICY_DOCS_KBC } from '@/mocks/enrolment-console';
import { Modal } from '../../components/Modal';
import styles from './policies.module.css';

type Policy = (typeof POLICY_DOCS_KBC)[number];
const CACHE_MS = 5 * 60 * 1000;
const MAX_CACHED_POLICIES = 4;
const cache = new Map<string, { at: number; bytes: Promise<Uint8Array> }>();

function policyBytes(policy: Policy): Promise<Uint8Array> {
  const now = Date.now();
  for (const [id, entry] of cache) if (now - entry.at > CACHE_MS) cache.delete(id);
  const existing = cache.get(policy.id);
  if (existing) return existing.bytes;
  const bytes = fetch(policy.url, {
    credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/pdf' },
  }).then(async response => {
    if (!response.ok) throw new Error(`The policy could not be loaded (HTTP ${response.status}).`);
    if (!response.headers.get('Content-Type')?.toLowerCase().includes('application/pdf'))
      throw new Error('The policy service returned a page instead of a PDF.');
    const data = new Uint8Array(await response.arrayBuffer());
    if (new TextDecoder().decode(data.slice(0, 5)) !== '%PDF-')
      throw new Error('The policy service did not return valid PDF content.');
    return data;
  }).catch(error => {
    if (cache.get(policy.id)?.bytes === bytes) cache.delete(policy.id);
    throw error;
  });
  cache.set(policy.id, { at: now, bytes });
  while (cache.size > MAX_CACHED_POLICIES) cache.delete(cache.keys().next().value!);
  return bytes;
}

export function PolicyPdfDocument({ policy, standalone = false }: { policy: Policy; standalone?: boolean }) {
  const stage = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null);
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState(100);
  const [width, setWidth] = useState(0);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const target = stage.current;
    if (!target) return;
    const measure = () => setWidth(target.clientWidth);
    measure();
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', measure);
      return () => window.removeEventListener('resize', measure);
    }
    const observer = new ResizeObserver(measure);
    observer.observe(target);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    let active = true;
    let task: ReturnType<typeof import('pdfjs-dist')['getDocument']> | undefined;
    setPdf(null); setPage(1); setReady(false); setError('');
    void (async () => {
      const bytes = await policyBytes(policy);
      if (!active) return;
      const { getDocument, GlobalWorkerOptions } = await import('pdfjs-dist');
      if (!active) return;
      GlobalWorkerOptions.workerSrc = pdfWorkerUrl;
      // PDF.js may transfer its buffer to a worker. Keep the small cached copy intact.
      task = getDocument({ data: bytes.slice() });
      const document = await task.promise;
      if (active) setPdf(document);
    })().catch(cause => {
      if (active) setError(cause instanceof Error ? cause.message : 'The policy could not be loaded.');
    });
    return () => { active = false; if (task) void task.destroy(); };
  }, [policy, retry]);

  useEffect(() => {
    if (!pdf || !width || !canvas.current) return;
    let active = true;
    let render: ReturnType<Awaited<ReturnType<PDFDocumentProxy['getPage']>>['render']> | undefined;
    setReady(false); setError('');
    void (async () => {
      const sheet = await pdf.getPage(page);
      if (!active || !canvas.current) return;
      const natural = sheet.getViewport({ scale: 1 });
      const scale = Math.max(0.1, (width - 16) / natural.width) * zoom / 100;
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      const viewport = sheet.getViewport({ scale: scale * ratio });
      const target = canvas.current;
      const context = target.getContext('2d');
      if (!context) throw new Error('This browser cannot render PDF pages.');
      target.width = Math.ceil(viewport.width);
      target.height = Math.ceil(viewport.height);
      target.style.width = `${natural.width * scale}px`;
      target.style.height = `${natural.height * scale}px`;
      render = sheet.render({ canvas: target, canvasContext: context, viewport });
      await render.promise;
      if (active) setReady(true);
    })().catch(cause => {
      if (active) setError(cause instanceof Error ? cause.message : 'This PDF page could not be rendered.');
    });
    return () => { active = false; render?.cancel(); };
  }, [pdf, page, width, zoom]);

  return <div className={standalone ? styles.standaloneBody : undefined}>
    {!standalone && <p className={styles.previewHint}>Opening this policy does not acknowledge or sign it.</p>}
    {pdf && <div className={styles.previewToolbar} aria-label="PDF controls">
      <button type="button" disabled={page === 1 || !ready} onClick={() => setPage(value => value - 1)}>Previous page</button>
      <span>Page {page} of {pdf.numPages}</span>
      <button type="button" disabled={page === pdf.numPages || !ready} onClick={() => setPage(value => value + 1)}>Next page</button>
      <button type="button" disabled={zoom <= 75 || !ready} onClick={() => setZoom(value => value - 25)} aria-label="Zoom out">−</button>
      <span>{zoom}%</span>
      <button type="button" disabled={zoom >= 250 || !ready} onClick={() => setZoom(value => value + 25)} aria-label="Zoom in">+</button>
    </div>}
    {error && <div role="alert" className={styles.previewError}>
      <p>{error}</p>
      <button type="button" onClick={() => { cache.delete(policy.id); setRetry(value => value + 1); }}>Retry preview</button>
    </div>}
    {!error && !ready && <p role="status" className={styles.previewLoading}>Loading and rendering PDF…</p>}
    <div className={`${styles.previewStage}${standalone ? ` ${styles.standaloneStage}` : ''}`} ref={stage} style={error ? { display: 'none' } : undefined}>
      <canvas ref={canvas} aria-label={`${policy.label} page ${page}`} style={{ display: ready && !error ? 'block' : 'none' }} />
    </div>
    {!standalone && <p className={styles.previewFallback}>If this browser cannot display the policy, use Download PDF.</p>}
  </div>;
}

export function PolicyPdfPreview({ policy, onClose }: { policy: Policy; onClose: () => void }) {
  return <Modal title={policy.label} size="max-w-6xl" onClose={onClose} footer={<div className={styles.previewActions}>
    <Link to={`/learner/policy-documents/${encodeURIComponent(policy.id)}/view`} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer">Open in new tab</Link>
    <a href={`${policy.url}?download=1`} download={policy.label} referrerPolicy="no-referrer">Download PDF</a>
    <button type="button" onClick={onClose}>Close preview</button>
  </div>}>
    <PolicyPdfDocument policy={policy} />
  </Modal>;
}
