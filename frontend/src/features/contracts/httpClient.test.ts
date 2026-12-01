import { afterEach, describe, expect, it, vi } from 'vitest';
import { HttpContractApi, contractPdf } from './httpClient';

afterEach(() => {
  vi.unstubAllGlobals();
  document.cookie = 'enrollment_csrftoken=; Max-Age=0; path=/';
});

describe('isolated contract HTTP adapter', () => {
  it('uses CSRF and same-origin cookies without storing invitation secrets', async () => {
    sessionStorage.clear(); localStorage.clear();
    document.cookie = 'enrollment_csrftoken=test-csrf; path=/';
    const fetcher = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ verified: true }) });
    vi.stubGlobal('fetch', fetcher);
    const api = new HttpContractApi();
    await api.verifyOtp('fictional-invitation', 'secret-link', '123456');
    expect(fetcher).toHaveBeenCalledOnce();
    const [url, options] = fetcher.mock.calls[0];
    expect(url).toContain('/external/invitations/fictional-invitation/otp/');
    expect(options.credentials).toBe('same-origin');
    expect(options.headers['X-CSRFToken']).toBe('test-csrf');
    expect(JSON.parse(options.body)).toEqual({ action: 'verify', token: 'secret-link', code: '123456' });
    expect(sessionStorage.length).toBe(0);
    expect(localStorage.length).toBe(0);
  });

  it('ends the verified session through a CSRF protected server request', async () => {
    document.cookie = 'enrollment_csrftoken=test-csrf; path=/';
    const fetcher = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ ended: true }) });
    vi.stubGlobal('fetch', fetcher);
    await new HttpContractApi().endSession();
    expect(fetcher.mock.calls[0][0]).toBe('/enrolment_api/contracts/external/session/');
    expect(fetcher.mock.calls[0][1].method).toBe('DELETE');
  });

  it('opens the exact PDF using binary browser transport and checks its bytes', async () => {
    const bytes = new TextEncoder().encode('%PDF-1.4\nfictional');
    const fetcher = vi.fn().mockResolvedValue(new Response(bytes, { status: 200, headers: {
      'Content-Type': 'application/octet-stream', 'X-Contract-PDF-SHA256': 'test-hash',
      'X-Contract-Issue-ID': 'test-issue', 'X-Contract-Terms-Version': 'test-version',
    } }));
    vi.stubGlobal('fetch', fetcher);
    vi.stubGlobal('URL', { ...URL, createObjectURL: vi.fn(() => 'blob:fictional-contract') });
    const pdf = await contractPdf('/external/pdf/');
    expect(fetcher.mock.calls[0][1].headers.Accept).toBe('application/octet-stream');
    expect(pdf).toMatchObject({ url: 'blob:fictional-contract', sha256: 'test-hash',
      issueId: 'test-issue', termsVersion: 'test-version' });
    fetcher.mockResolvedValueOnce(new Response('not a PDF', { status: 200 }));
    await expect(contractPdf('/external/pdf/')).rejects.toThrow('The document is not a PDF.');
  });
});
