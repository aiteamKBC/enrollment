import { ContractAccessError } from './types';
import type { ContractAnswers, ContractApi, ContractDraft, ContractProgress, Correction } from './types';

const root = '/enrolment_api/contracts';

function csrfToken(): string {
  const entry = document.cookie.split('; ').find(part => part.startsWith('enrollment_csrftoken='));
  return entry ? decodeURIComponent(entry.split('=')[1]) : '';
}

export async function contractRequest<T>(path: string, options: RequestInit = {}): Promise<T> {
  const method = options.method || 'GET';
  if (method !== 'GET' && !csrfToken()) {
    const ready = await fetch(`${root}/external/csrf/`, { credentials: 'same-origin', cache: 'no-store' });
    if (!ready.ok) throw new Error('The contract service is unavailable.');
  }
  const response = await fetch(`${root}${path}`, {
    credentials: 'same-origin', cache: 'no-store', ...options,
    headers: { ...(method !== 'GET' ? { 'X-CSRFToken': csrfToken(), 'Content-Type': 'application/json' } : {}), ...options.headers },
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = typeof payload.error === 'string' ? payload.error : 'The contract request failed.';
    if (response.status === 401) throw new ContractAccessError('session_expired', message);
    if (response.status === 429) throw new ContractAccessError('rate_limited', message);
    if (response.status === 409) {
      const problem=new ContractAccessError('revision_conflict',message);
      if(Array.isArray(payload.blockers) && payload.blockers.every(item=>typeof item==='string'))problem.blockers=payload.blockers;
      throw problem;
    }
    if (response.status === 400) throw new ContractAccessError('invalid', message);
    throw new Error(message);
  }
  return payload as T;
}

const json = (value: unknown) => JSON.stringify(value);

export async function uploadExternalContract<T>(path: string, file: File): Promise<T> {
  if (!csrfToken()) {
    const ready = await fetch(`${root}/external/csrf/`, { credentials: 'same-origin', cache: 'no-store' });
    if (!ready.ok) throw new Error('The contract service is unavailable.');
  }
  const body = new FormData();
  body.append('file', file);
  const response = await fetch(`${root}${path}`, { method: 'POST', credentials: 'same-origin',
    cache: 'no-store', headers: { 'X-CSRFToken': csrfToken() }, body });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof payload.error === 'string' ? payload.error : 'Could not upload the contract PDF.');
  return payload as T;
}

export async function contractPdf(path: string): Promise<{ url: string; sha256: string; issueId: string; termsVersion: string }> {
  const response = await fetch(`${root}${path}`, {
    credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/octet-stream' },
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    const message = typeof payload.error === 'string' ? payload.error : 'Could not open the contract PDF.';
    if (response.status === 401) throw new ContractAccessError('session_expired', message);
    throw new Error(message);
  }
  const bytes = await response.arrayBuffer();
  if (new TextDecoder().decode(bytes.slice(0, 5)) !== '%PDF-') {
    throw new Error('The document is not a PDF.');
  }
  const blob = new Blob([bytes], { type: 'application/pdf' });
  return { url: URL.createObjectURL(blob), sha256: response.headers.get('X-Contract-PDF-SHA256') || '',
    issueId: response.headers.get('X-Contract-Issue-ID') || '',
    termsVersion: response.headers.get('X-Contract-Terms-Version') || '' };
}

export async function contractTemplatePdfPreview(content: Record<string, unknown>): Promise<{ url: string; pages: number }> {
  if (!csrfToken()) {
    const ready = await fetch(`${root}/external/csrf/`, { credentials: 'same-origin', cache: 'no-store' });
    if (!ready.ok) throw new Error('The contract service is unavailable.');
  }
  const response = await fetch(`${root}/admin/templates/preview/pdf/`, {
    method: 'POST', credentials: 'same-origin', cache: 'no-store',
    headers: { 'X-CSRFToken': csrfToken(), 'Content-Type': 'application/json', Accept: 'application/octet-stream' },
    body: JSON.stringify({ content }),
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new Error(typeof payload.error === 'string' ? payload.error : 'Could not render the template preview.');
  }
  const bytes = await response.arrayBuffer();
  if (new TextDecoder().decode(bytes.slice(0, 5)) !== '%PDF-') throw new Error('The preview is not a PDF.');
  return { url: URL.createObjectURL(new Blob([bytes], { type: 'application/pdf' })),
    pages: Math.max(1, Number(response.headers.get('X-Contract-Preview-Pages') || 1)) };
}

export class HttpContractApi implements ContractApi {
  async openLink(invitationId: string, linkToken: string): Promise<void> {
    await contractRequest(`/external/invitations/${encodeURIComponent(invitationId)}/access/`,
      { method: 'POST', body: json({ token: linkToken }) });
  }
  private legal?: ContractDraft['legal'];
  private remember(draft: ContractDraft & { legalBinding?: string }): ContractDraft {
    if (!draft.legal) {
      if (!this.legal?.templateHash || draft.legalBinding !== this.legal.templateHash) throw new Error('The contract template changed. Reload your saved draft.');
      draft.legal = this.legal;
    } else this.legal = draft.legal;
    return draft;
  }
  openSignedPdf() { return contractPdf('/external/pdf/signed/'); }
  prepareForSigning(revision:number):Promise<ContractDraft> {
    return contractRequest('/external/draft/issue/',{method:'POST',body:json({revision})});
  }
  openIssuedPdf(): Promise<{ url: string; sha256: string; issueId: string; termsVersion: string }> {
    return contractPdf('/external/pdf/');
  }
  reviewIssuedPdf(issueId: string, sha256: string): Promise<{ reviewed: boolean }> {
    return contractRequest('/external/pdf/review/', { method: 'POST', body: json({ issueId, sha256 }) });
  }
  signIssuedPdf(payload: { issueId: string; sha256: string; termsVersion: string; signerName: string; signature: string; signatureMethod?: 'drawn' | 'uploaded'; acceptedTerms: boolean; authorityDeclared: boolean }): Promise<{ status: string; draft?: ContractDraft }> {
    return contractRequest('/external/sign/', { method: 'POST', body: json(payload) });
  }
  async endSession(): Promise<void> {
    await contractRequest('/external/session/', { method: 'DELETE', body: '{}' });
  }
  async requestOtp(invitationId: string, linkToken: string): Promise<void> {
    await contractRequest(`/external/invitations/${encodeURIComponent(invitationId)}/otp/`, { method: 'POST', body: json({ action: 'request', token: linkToken }) });
  }
  async verifyOtp(invitationId: string, linkToken: string, code: string): Promise<void> {
    await contractRequest(`/external/invitations/${encodeURIComponent(invitationId)}/otp/`, { method: 'POST', body: json({ action: 'verify', token: linkToken, code }) });
  }
  async requestResumeOtp(invitationId: string): Promise<void> {
    await contractRequest(`/external/invitations/${encodeURIComponent(invitationId)}/otp/`, { method: 'POST', body: json({ action: 'resume-request' }) });
  }
  async verifyResumeOtp(invitationId: string, code: string): Promise<void> {
    await contractRequest(`/external/invitations/${encodeURIComponent(invitationId)}/otp/`, { method: 'POST', body: json({ action: 'resume-verify', code }) });
  }
  async loadDraft(): Promise<ContractDraft> { return this.remember(await contractRequest('/external/draft/')); }
  async saveDraft(answers: ContractAnswers, revision: number, progress?: ContractProgress, advanceFrom?: number): Promise<ContractDraft> {
    return this.remember(await contractRequest('/external/draft/', { method: 'PATCH', body: json({ answers, revision, ...(progress ? { progress } : {}), ...(advanceFrom !== undefined ? {advanceFrom} : {}), ...(this.legal?.templateHash ? {knownTemplateHash:this.legal.templateHash} : {}) }) }));
  }
  async confirmSection(section: 'employer' | 'learner' | 'programme' | 'agreement', revision: number): Promise<ContractDraft> {
    return this.remember(await contractRequest('/external/draft/confirm/', { method: 'POST', body: json({ section, revision, ...(this.legal?.templateHash ? {knownTemplateHash:this.legal.templateHash} : {}) }) }));
  }
  requestCorrection(field: string, proposed: string, reason: string): Promise<Correction> {
    return contractRequest('/external/draft/corrections/', { method: 'POST', body: json({ field, proposed, reason }) });
  }
  requestCorrections(corrections: {field: string; proposed: string; reason: string}[], revision: number): Promise<ContractDraft> {
    return contractRequest('/external/draft/corrections/', {method:'POST',body:json({corrections,revision})});
  }
}
