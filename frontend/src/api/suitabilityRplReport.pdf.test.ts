import { afterEach, expect, it, vi } from 'vitest';
import { webcrypto } from 'node:crypto';
import { previewSuitabilityRplReport } from './suitabilityRplReport';

vi.mock('@/features/programme-suitability/api', () => ({ prefetchAssessmentSecurity: async () => ({ csrfToken: 'fixture' }) }));
afterEach(() => vi.unstubAllGlobals());
const pdf = '%PDF-1.4\nfixture\n%%EOF';
async function envelope() {
  const bytes = new TextEncoder().encode(pdf);
  return { kind: 'suitability-rpl-preview-pdf-v1', pdf: btoa(pdf), byteLength: bytes.length,
    sha256: Array.from(new Uint8Array(await webcrypto.subtle.digest('SHA-256', bytes)), n => n.toString(16).padStart(2, '0')).join('') };
}
function serve(value: unknown, status = 200) {
  vi.stubGlobal('crypto', webcrypto);
  const fetcher = vi.fn().mockResolvedValue(status === 204 ? new Response(null, { status }) :
    new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } }));
  vi.stubGlobal('fetch', fetcher);
  return fetcher;
}
const preview = () => previewSuitabilityRplReport('apprenticeship', '1601', {} as any);
it('decodes and verifies the exact PDF and requests JSON transport through the existing route', async () => {
  const fetcher = serve(await envelope());
  const result = await preview();
  expect(result.type).toBe('application/pdf'); expect(result.size).toBe(pdf.length);
  expect(fetcher.mock.calls[0][1].headers.Accept).toBe('application/json');
});
it.each(['length', 'hash', 'signature', 'eof', 'kind'])('rejects corrupt PDF %s instead of bypassing validation', async kind => {
  const value = await envelope();
  if (kind === 'length') value.byteLength++;
  if (kind === 'hash') value.sha256 = '0'.repeat(64);
  if (kind === 'signature') value.pdf = btoa('BAD!!1.4\nfixture\n%%EOF');
  if (kind === 'eof') value.pdf = btoa('%PDF-1.4\nfixture\nWRONG');
  if (kind === 'kind') value.kind = 'untrusted';
  serve(value); await expect(preview()).rejects.toThrow();
});
it('reports the observed empty 204 and preserves authentication errors', async () => {
  serve(null, 204); await expect(preview()).rejects.toThrow('HTTP 204, 0 bytes');
  serve({ error: 'Sign in required' }, 401); await expect(preview()).rejects.toThrow('Sign in required');
});
