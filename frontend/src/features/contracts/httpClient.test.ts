import { afterEach, describe, expect, it, vi } from 'vitest';
import { HttpContractApi, contractPdf } from './httpClient';

afterEach(() => {
  vi.unstubAllGlobals();
  document.cookie = 'enrollment_csrftoken=; Max-Age=0; path=/';
});

describe('isolated contract HTTP adapter', () => {
  it('reuses only the exact immutable template binding, with fresh answers and a single navigation request', async () => {
    document.cookie='enrollment_csrftoken=test-csrf; path=/';
    const legal={status:'approved',version:'fixture',templateHash:'hash-a',sections:[]};
    const fetcher=vi.fn().mockResolvedValueOnce({ok:true,json:async()=>({id:'fixture',revision:1,legal,answers:{}})})
      .mockResolvedValueOnce({ok:true,json:async()=>({id:'fixture',revision:2,legalBinding:'hash-a',answers:{organisation:{size:24}}})})
      .mockResolvedValueOnce({ok:true,json:async()=>({id:'fixture',revision:3,legalBinding:'other-hash',answers:{}})});
    vi.stubGlobal('fetch',fetcher);
    const api=new HttpContractApi(); await api.loadDraft();
    const saved=await api.saveDraft({organisation:{size:24}},1,{lastSection:1,maxReached:1},0,false,true);
    expect(saved.legal).toEqual(legal); expect(saved.answers.organisation.size).toBe(24);
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(JSON.parse(fetcher.mock.calls[1][1].body)).toMatchObject({knownTemplateHash:'hash-a',advanceFrom:0,confirmSection:true});
    await expect(api.saveDraft({},2)).rejects.toThrow('template changed');
  });
  it('prepares an issue through the existing verified session and only sends the expected revision',async()=>{
    document.cookie='enrollment_csrftoken=test-csrf; path=/';
    const fetcher=vi.fn().mockResolvedValue({ok:true,json:async()=>({document:{issueId:'test'}})});
    vi.stubGlobal('fetch',fetcher);
    await new HttpContractApi().prepareForSigning(55);
    expect(fetcher.mock.calls[0][0]).toBe('/enrolment_api/contracts/external/draft/issue/');
    expect(fetcher.mock.calls[0][1]).toMatchObject({method:'POST',credentials:'same-origin'});
    expect(fetcher.mock.calls[0][1].headers['X-CSRFToken']).toBe('test-csrf');
    expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({revision:55});
  });

  it('retains structured issuance blockers for actionable representative messages',async()=>{
    document.cookie='enrollment_csrftoken=test-csrf; path=/';
    vi.stubGlobal('fetch',vi.fn().mockResolvedValue({ok:false,status:409,json:async()=>({error:'Complete outstanding requirements.',blockers:['representative_email_confirmation_pending']})}));
    await expect(new HttpContractApi().prepareForSigning(55)).rejects.toMatchObject({code:'revision_conflict',blockers:['representative_email_confirmation_pending']});
  });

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

  it('renews the session without requesting or sending draft answers', async () => {
    document.cookie = 'enrollment_csrftoken=test-csrf; path=/';
    const fetcher = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ active: true }) });
    vi.stubGlobal('fetch', fetcher);
    const controller = new AbortController();
    await new HttpContractApi().renewSession(controller.signal);
    expect(fetcher).toHaveBeenCalledOnce();
    const [url, options] = fetcher.mock.calls[0];
    expect(url).toBe('/enrolment_api/contracts/external/session/renew/');
    expect(options).toMatchObject({ method: 'POST', signal: controller.signal, headers: { 'X-CSRFToken': 'test-csrf' } });
    expect(options.body).toBeUndefined();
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

  it('identifies an expired session when opening an agreement PDF', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 401 })));
    await expect(contractPdf('/external/pdf/')).rejects.toMatchObject({ code: 'session_expired' });
  });
});
