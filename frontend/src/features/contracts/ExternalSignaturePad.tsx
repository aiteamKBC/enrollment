import { useEffect, useRef, useState } from 'react';
import SignaturePadLib from 'signature_pad';
import { imageFileToSignature } from '@/lib/signatureImage';

/** Anonymous, email-verified representative capture using the existing signature_pad library. */
export function ExternalSignaturePad({ signatoryName, onCommit, onCancel, disabled = false, submissionDisabled = false, submissionRequirements }: {
  signatoryName: string;
  onCommit: (png: string, method?: 'drawn' | 'uploaded') => void | Promise<unknown>;
  onCancel?: () => void;
  disabled?: boolean;
  submissionDisabled?: boolean;
  submissionRequirements?: string[];
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const pad = useRef<SignaturePadLib | null>(null);
  const submitting = useRef(false);
  const generation = useRef(0);
  const [image, setImage] = useState('');
  const [loading, setLoading] = useState(false);
  const [hasInk, setHasInk] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const target = canvas.current;
    if (!target) return undefined;
    const instance = new SignaturePadLib(target, { backgroundColor: 'rgb(255,255,255)', penColor: 'rgb(15,23,42)' });
    pad.current = instance;
    let width = 0;
    const resize = () => {
      const next = Math.round(target.getBoundingClientRect().width || 420);
      if (width === next) return;
      const strokes = instance.toData();
      const ratio = Math.min(Math.max(window.devicePixelRatio || 1, 1), 2);
      target.width = Math.round(next * ratio); target.height = Math.round(160 * ratio);
      target.getContext('2d')?.scale(ratio, ratio); instance.clear();
      if (width && strokes.length) instance.fromData(strokes.map(group => ({ ...group,
        points: group.points.map(point => ({ ...point, x: point.x * next / width })) })));
      width = next;
    };
    resize();
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(resize);
    observer?.observe(target);
    const update = () => { setHasInk(!instance.isEmpty()); setError(''); };
    instance.addEventListener('endStroke', update);
    return () => { generation.current++; observer?.disconnect(); instance.removeEventListener('endStroke', update); instance.off(); pad.current = null; };
  }, []);
  useEffect(() => { if (disabled || busy || loading || image) pad.current?.off(); else pad.current?.on(); }, [disabled, busy, loading, image]);
  const clear = () => { if (disabled || busy || loading) return; generation.current++; pad.current?.clear(); setImage(''); setHasInk(false); setError(''); setLoading(false); };
  const upload = async (file?: File) => {
    if (!file || disabled || submitting.current) return;
    const current = ++generation.current; setLoading(true); setError('');
    try {
      const png = await imageFileToSignature(file);
      const picture = new Image(); picture.src = png; await picture.decode();
      const check = document.createElement('canvas'); check.width = picture.width; check.height = picture.height;
      const context = check.getContext('2d');
      if (!context || picture.width < 40 || picture.height < 20) throw new Error('Please use a signature image at least 40 by 20 pixels.');
      context.drawImage(picture, 0, 0);
      const pixels = context.getImageData(0, 0, check.width, check.height).data;
      if (!pixels.some((value, index) => index % 4 !== 3 && value < 250)) throw new Error('That image is blank. Please upload your signature.');
      if (current === generation.current) { setImage(png); setHasInk(true); }
    } catch (cause) { if (current === generation.current) setError(cause instanceof Error ? cause.message : 'Could not read signature image.'); }
    finally { if (current === generation.current) setLoading(false); }
  };
  const submit = async () => {
    if (disabled || submissionDisabled || !hasInk || !signatoryName.trim() || submitting.current || loading) return;
    submitting.current = true;
    setBusy(true); setError('');
    try { await onCommit(image || pad.current!.toDataURL('image/png'), image ? 'uploaded' : 'drawn'); }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not record signature.'); }
    finally { submitting.current = false; setBusy(false); }
  };
  const remaining = submissionRequirements === undefined ? [] : [
    ...submissionRequirements, ...(!hasInk ? ['Draw or upload your signature.'] : []),
  ];
  return <div className="contract-external-signature"><h3>Your signature</h3><p>Sign as <strong>{signatoryName}</strong>. Draw below or upload your signature image.</p>
    <div className="contract-signature-canvas"><canvas ref={canvas} aria-label="Draw your signature" aria-disabled={disabled} aria-describedby="signature-help" />{image ? <img src={image} alt="Your uploaded signature" /> : null}</div>
    <p id="signature-help" className="contract-field-hint">Use your mouse, touch or stylus. PNG or JPEG images, up to 5 MB.</p>
    {error ? <p className="contract-field-error" role="alert">{error}</p> : null}
    <div className="contract-signature-tools"><label className="contract-button-secondary contract-signature-upload">Upload signature image<input type="file" accept="image/png,image/jpeg" aria-label="Upload signature image" disabled={disabled || busy || loading} onChange={event => { void upload(event.target.files?.[0]); event.target.value = ''; }} /></label>
      <button type="button" className="contract-button-secondary" disabled={disabled || busy || loading} onClick={clear}>Clear</button><button type="button" className="contract-button-secondary" disabled={disabled || busy || loading} onClick={clear}>Redraw</button>{loading ? <span role="status">Reading image…</span> : null}</div>
    {remaining.length ? <div id="contract-signature-requirements" className="contract-signature-readiness" role="status"><p>Before you can submit:</p><ul>{remaining.map(requirement => <li key={requirement}>{requirement}</li>)}</ul></div> : null}
    <div className={`contract-actions ${onCancel ? '' : 'contract-signature-submit-only'}`}>{onCancel ? <button type="button" className="contract-button-secondary" disabled={busy || loading} onClick={onCancel}>Cancel</button> : null}
      <button type="button" className="contract-button-primary" aria-describedby={remaining.length ? 'contract-signature-requirements' : undefined} disabled={disabled || submissionDisabled || !hasInk || busy || loading} onClick={() => void submit()}>{busy ? 'Signing…' : 'Sign & Submit Agreement'}</button></div>
  </div>;
}
