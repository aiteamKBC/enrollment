import { useEffect, useRef, useState } from 'react';
import type { PDFDocumentProxy } from 'pdfjs-dist';
import pdfWorkerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';

export function ContractPdfCanvasPreview({ url, page, zoom }: {
  url: string; page: number; zoom: number | 'fit';
}) {
  const stage = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [document, setDocument] = useState<PDFDocumentProxy | null>(null);
  const [width, setWidth] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    const target = stage.current;
    if (!target) return;
    const observer = new ResizeObserver(() => setWidth(target.clientWidth));
    observer.observe(target);
    setWidth(target.clientWidth);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    let task: ReturnType<typeof import('pdfjs-dist')['getDocument']> | undefined;
    setDocument(null); setLoading(true); setError('');
    void (async () => {
      const { getDocument, GlobalWorkerOptions } = await import('pdfjs-dist');
      GlobalWorkerOptions.workerSrc = pdfWorkerUrl;
      const response = await fetch(url, { signal: controller.signal });
      if (!response.ok) throw new Error(`PDF request failed (${response.status}).`);
      const data = new Uint8Array(await response.arrayBuffer());
      if (!active) return;
      task = getDocument({ data });
      const loaded = await task.promise;
      if (active) setDocument(loaded);
    })().catch(() => { if (active) { setError('PDF preview could not be rendered. Download the preview to inspect it.'); setLoading(false); } });
    return () => { active = false; controller.abort(); if (task) void task.destroy(); };
  }, [url]);

  useEffect(() => {
    if (!document || !width || !canvas.current) return;
    let active = true;
    let render: ReturnType<Awaited<ReturnType<PDFDocumentProxy['getPage']>>['render']> | undefined;
    setLoading(true); setError('');
    void (async () => {
      const sheet = await document.getPage(Math.min(Math.max(page, 1), document.numPages));
      if (!active || !canvas.current) return;
      const natural = sheet.getViewport({ scale: 1 });
      const scale = zoom === 'fit' ? Math.max(0.1, (width - 16) / natural.width) : zoom / 100;
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      const viewport = sheet.getViewport({ scale: scale * ratio });
      const target = canvas.current;
      target.width = Math.ceil(viewport.width); target.height = Math.ceil(viewport.height);
      target.style.width = `${natural.width * scale}px`;
      target.style.height = `${natural.height * scale}px`;
      render = sheet.render({ canvas: target, canvasContext: target.getContext('2d')!, viewport });
      await render.promise;
      if (active) setLoading(false);
    })().catch(() => { if (active) { setError('This PDF page could not be rendered. Download the preview to inspect it.'); setLoading(false); } });
    return () => { active = false; render?.cancel(); };
  }, [document, page, width, zoom]);

  return <div className="cos-builder-pdf-stage" ref={stage}>
    {loading ? <p role="status">Rendering PDF page…</p> : null}
    {error ? <p role="alert">{error}</p> : null}
    <canvas ref={canvas} aria-label={`Contract PDF page ${page}`} style={{ display: loading || error ? 'none' : 'block' }} />
  </div>;
}
