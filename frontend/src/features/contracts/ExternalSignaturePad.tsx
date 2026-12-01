import { useEffect, useRef, useState } from 'react';
import SignaturePadLib from 'signature_pad';

/** Anonymous, email-verified representative capture using the existing signature_pad library. */
export function ExternalSignaturePad({ signatoryName, onCommit, onCancel }: {
  signatoryName: string;
  onCommit: (png: string) => void | Promise<unknown>;
  onCancel: () => void;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const pad = useRef<SignaturePadLib | null>(null);
  const [hasInk, setHasInk] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const target = canvas.current;
    if (!target) return undefined;
    const ratio = Math.max(window.devicePixelRatio || 1, 1);
    const width = target.getBoundingClientRect().width || 420;
    target.width = Math.round(width * ratio);
    target.height = Math.round(160 * ratio);
    target.getContext('2d')?.scale(ratio, ratio);
    const instance = new SignaturePadLib(target, { backgroundColor: 'rgb(255,255,255)', penColor: 'rgb(15,23,42)' });
    pad.current = instance;
    const update = () => setHasInk(!instance.isEmpty());
    instance.addEventListener('endStroke', update);
    return () => { instance.removeEventListener('endStroke', update); instance.off(); pad.current = null; };
  }, []);
  const submit = async () => {
    if (!pad.current || pad.current.isEmpty() || !signatoryName.trim() || busy) return;
    setBusy(true); setError('');
    try { await onCommit(pad.current.toDataURL('image/png')); }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not record signature.'); }
    finally { setBusy(false); }
  };
  return <div className="contract-external-signature"><p>Sign as <strong>{signatoryName}</strong></p>
    <canvas ref={canvas} aria-label="Draw your signature" />
    {error ? <p role="alert">{error}</p> : null}
    <div className="contract-actions"><button type="button" className="contract-button-secondary" disabled={busy} onClick={() => { pad.current?.clear(); setHasInk(false); }}>Clear</button>
      <div><button type="button" className="contract-button-secondary" disabled={busy} onClick={onCancel}>Cancel</button>
        <button type="button" className="contract-button-primary" disabled={!hasInk || busy} onClick={() => void submit()}>{busy ? 'Recording…' : 'Sign and submit'}</button></div></div>
  </div>;
}
