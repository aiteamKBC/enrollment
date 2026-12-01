import { afterEach, describe, expect, it, vi } from 'vitest';
import { FixtureContractApi } from './fixtureApi';

afterEach(() => { vi.unstubAllGlobals(); });

describe('fictional Phase 8 signing preview', () => {
  it('requires the exact PDF to be opened, reviewed and explicitly accepted', async () => {
    const api = new FixtureContractApi('phase8-fictional');
    await api.requestOtp('preview-invitation', 'preview-token');
    await api.verifyOtp('preview-invitation', 'preview-token', '123456');
    const draft = await api.loadDraft();
    expect(draft.legal.status).toBe('approved');
    expect(draft.legal.sections).toHaveLength(5);
    expect(draft.document?.sha256).toMatch(/^[a-f0-9]{64}$/);
    const document = draft.document!;
    await expect(api.reviewIssuedPdf(document.issueId, document.sha256)).rejects.toThrow(/Open the exact/);
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true,
      blob: async () => new Blob(['%PDF-fictional'], { type: 'application/pdf' }) }));
    vi.stubGlobal('URL', { ...URL, createObjectURL: vi.fn(() => 'blob:fictional-pdf') });
    const opened = await api.openIssuedPdf();
    expect(opened.sha256).toBe(document.sha256);
    await expect(api.reviewIssuedPdf(document.issueId, '0'.repeat(64))).rejects.toThrow(/exact fictional/);
    await api.reviewIssuedPdf(document.issueId, document.sha256);
    const payload = { issueId: document.issueId, sha256: document.sha256,
      termsVersion: document.termsVersion, signerName: String(draft.answers.representative.name),
      signature: 'data:image/png;base64,fictional', acceptedTerms: false, authorityDeclared: true };
    await expect(api.signIssuedPdf(payload)).rejects.toThrow(/incomplete/);
    expect((await api.signIssuedPdf({ ...payload, acceptedTerms: true })).status).toBe('awaiting_provider_signature');
  });
});
