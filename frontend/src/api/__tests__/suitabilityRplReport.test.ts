import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { clearAllCachedResources } from '@/api/cachedRequest';
import { analyseSuitabilityRplEvidence, fetchSuitabilityRplIssuedDocuments, fetchSuitabilityRplSignatures, issueSuitabilityRplReport, previewSuitabilityRplReport, saveSuitabilityRplReport, signSuitabilityRplReport, streamSuitabilityRplAi, SuitabilityRplRequestError } from '../suitabilityRplReport';
import { getYourModules } from '@/features/programme-suitability/api';

const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), {
  status,
  headers: { 'Content-Type': 'application/json' },
});

beforeEach(() => clearAllCachedResources());
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); clearAllCachedResources(); });

it('delivers provider SSE chunks before the complete result and rejects interrupted output', async () => {
  const encoder = new TextEncoder();
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  const stream = new ReadableStream<Uint8Array>({
    async start(controller) {
      controller.enqueue(encoder.encode('event: delta\ndata: {"text":"First sentence. "}\n\n'));
      await hold;
      controller.enqueue(encoder.encode('event: delta\ndata: {"text":"Second sentence."}\n\nevent: complete\ndata: {"report":{"revision":3}}\n\n'));
      controller.close();
    },
  });
  const fetcher = vi.fn(async (url: string) => url.includes('enrollment-csrf')
    ? json({ csrfToken: 'synthetic-csrf' })
    : new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream' } }));
  vi.stubGlobal('fetch', fetcher);
  const received: string[] = [];
  const complete = streamSuitabilityRplAi<{ report: { revision: number } }>(
    'apprenticeship', '1601', 'suitability', text => received.push(text), new AbortController().signal);
  await vi.waitFor(() => expect(received).toEqual(['First sentence. ']));
  release();
  expect((await complete).report.revision).toBe(3);
  expect(received).toEqual(['First sentence. ', 'Second sentence.']);
  expect(fetcher.mock.calls.some(([url]) => url.includes('/ai/stream/suitability/'))).toBe(true);

  vi.stubGlobal('fetch', vi.fn(async (url: string) => url.includes('enrollment-csrf')
    ? json({ csrfToken: 'synthetic-csrf' })
    : new Response('event: delta\ndata: {"text":"Partial"}\n\n', { status: 200, headers: { 'Content-Type': 'text/event-stream' } })));
  await expect(streamSuitabilityRplAi('apprenticeship', '1601', 'rpl', vi.fn(), new AbortController().signal))
    .rejects.toThrow('ended before a complete response');
});

it('parses many bounded SSE events in one large network read', async () => {
  const delta = `event: delta\ndata: ${JSON.stringify({ text: 'x'.repeat(400) })}\n\n`;
  const body = delta.repeat(700) + 'event: complete\ndata: {"reportPatch":{"revision":3}}\n\n';
  expect(body.length).toBeGreaterThan(250_000);
  vi.stubGlobal('fetch', vi.fn(async (url: string) => url.includes('enrollment-csrf')
    ? json({ csrfToken: 'synthetic-csrf' })
    : new Response(body, { headers: { 'Content-Type': 'text/event-stream' } })));
  let deltas = 0;
  const completed = await streamSuitabilityRplAi<{ reportPatch: { revision: number } }>(
    'apprenticeship', '1601', 'suitability', () => { deltas += 1; }, new AbortController().signal);
  expect(deltas).toBe(700);
  expect(completed.reportPatch.revision).toBe(3);
});

it('rejects an oversized single SSE frame without accepting a completion', async () => {
  const body = `event: complete\ndata: ${JSON.stringify({ report: { sourceSnapshot: 'x'.repeat(300_000) } })}\n\n`;
  vi.stubGlobal('fetch', vi.fn(async (url: string) => url.includes('enrollment-csrf')
    ? json({ csrfToken: 'synthetic-csrf' })
    : new Response(body, { headers: { 'Content-Type': 'text/event-stream' } })));
  await expect(streamSuitabilityRplAi('apprenticeship', '1601', 'suitability', vi.fn(), new AbortController().signal))
    .rejects.toThrow('safe response limit');
});

it('invalidates the affected module snapshot after an RPL report is issued', async () => {
  const fetcher = vi.fn(async (url: string) => url.includes('enrollment-csrf')
    ? json({ csrfToken: 'synthetic-csrf' })
    : url.includes('your-modules') ? json({ status: 'ready', version: 1 })
      : json({ issued: true, issueId: 'synthetic-issue', sha256: 'abc', alreadyIssued: false, signingEnabled: true }));
  vi.stubGlobal('fetch', fetcher);
  await getYourModules('apprenticeship', '1601', 'same-pathway');
  await issueSuitabilityRplReport('apprenticeship', '1601', { reportId: 'synthetic', reportVersion: 1, reportRevision: 1 });
  await getYourModules('apprenticeship', '1601', 'same-pathway');
  expect(fetcher.mock.calls.filter(([url]) => url.includes('your-modules'))).toHaveLength(2);
});

it('posts the advisory RPL analysis request with CSRF and returns structured recommendations', async () => {
  const fetcher = vi.fn(async (url: string, _init?: RequestInit) => url.includes('enrollment-csrf')
    ? json({ csrfToken: 'synthetic-csrf' })
    : json({
      recommendation: {
        overallOutcome: 'relevant-partial-no-exemption',
        reasoning: 'Partial evidence requires assessor review.',
        modules: [{
          moduleId: 'module-a', moduleName: 'Campaign planning', plannedHours: 70,
          wholeModuleReductionRecommended: false, evidenceSufficiency: 'partial',
          supportingEvidence: [{ evidenceId: 'evidence.skills-radar.1', detail: 'Self-assessment context only.' }], authoritativeKsbMappings: [], missingEvidence: ['Independent verification required.'],
          explanation: 'Partial evidence does not support removing the complete module.',
        }], evidenceGaps: ['PLR not recorded.'], warnings: [],
      },
      metadata: {
        provider: 'openai', model: 'gpt-5-nano', generatedAt: '2026-11-15T10:00:00Z',
        sourceSnapshotHash: 'snapshot-a', cvEvidenceVersion: { documentId: 'cv-a', container: 'approved', blobName: 'cv-a.pdf', sha256: 'a'.repeat(64), extractorVersion: 'cv-text-v1' },
      },
    }));
  vi.stubGlobal('fetch', fetcher);

  const result = await analyseSuitabilityRplEvidence('apprenticeship', '1601');
  expect(result.recommendation.overallOutcome).toBe('relevant-partial-no-exemption');
  expect(result.recommendation.modules[0].wholeModuleReductionRecommended).toBe(false);
  expect(result.recommendation.modules[0].evidenceSufficiency).toBe('partial');
  expect(result.recommendation.modules[0].supportingEvidence[0].evidenceId).toBe('evidence.skills-radar.1');
  const request = fetcher.mock.calls.find(([, init]) => (init as RequestInit | undefined)?.method === 'POST');
  expect(request?.[0]).toContain('/enrolment_api/programme-suitability/apprenticeship/1601/suitability-rpl/ai/rpl-analysis/');
  expect(request?.[1]).toMatchObject({ credentials: 'include', method: 'POST' });
  expect((request?.[1] as RequestInit).headers).toMatchObject({ 'X-CSRFToken': 'synthetic-csrf' });
});

it('surfaces a blocked recommendation without weakening API errors', async () => {
  const fetcher = vi.fn(async (url: string) => url.includes('enrollment-csrf')
    ? json({ csrfToken: 'synthetic-csrf' })
    : json({ error: 'The approved CV has not been extracted.' }, 400));
  vi.stubGlobal('fetch', fetcher);
  await expect(analyseSuitabilityRplEvidence('apprenticeship', '1601')).rejects.toThrow('The approved CV has not been extracted.');
});

it('preserves gateway status so finalisation can reconcile a committed write', async () => {
  const fetcher = vi.fn(async (url: string) => url.includes('enrollment-csrf')
    ? json({ csrfToken: 'synthetic-csrf' })
    : json({ error: 'The report request failed (502).' }, 502));
  vi.stubGlobal('fetch', fetcher);
  await expect(saveSuitabilityRplReport('apprenticeship', '1601', {
    relevantPriorLearning: false, reductionJustified: false, assessorEvidenceReview: '', noReductionReason: '',
    suitabilityOutcome: 'not_assessed', finalSummary: '', suitabilityJustification: 'Suitable', suitabilityReviewed: true,
    rplJustification: 'Full programme', rplReviewed: true, cvExtractionAcknowledged: false,
    cvExtractionAcknowledgementReason: '', reductions: [], revision: 9, finalise: true,
  })).rejects.toMatchObject({ status: 502 } as Partial<SuitabilityRplRequestError>);
});

it('uses the canonical server PDF endpoint for draft preview data', async () => {
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => url.includes('enrollment-csrf')
    ? json({ csrfToken: 'synthetic-csrf' })
    : new Response('%PDF-1.7\ncanonical\n%%EOF', { status: 200, headers: { 'Content-Type': 'application/pdf' } }));
  vi.stubGlobal('fetch', fetcher);
  const payload = {
    relevantPriorLearning: false, reductionJustified: false, assessorEvidenceReview: '', noReductionReason: '',
    suitabilityOutcome: 'suitable' as const, finalSummary: 'Proceed.', suitabilityJustification: 'Suitable.', suitabilityReviewed: true,
    rplJustification: 'Full programme.', rplReviewed: true, reductions: [], revision: 2, finalise: false,
  };
  const pdf = await previewSuitabilityRplReport('apprenticeship', '1601', payload);
  expect(pdf.type).toContain('application/pdf');
  const request = fetcher.mock.calls.find(([, init]) => (init as RequestInit | undefined)?.method === 'POST');
  expect(request?.[0]).toContain('/suitability-rpl/preview-pdf/');
  expect((request?.[1] as RequestInit).headers).toMatchObject({ 'X-CSRFToken': 'synthetic-csrf' });
  expect(JSON.parse(String((request?.[1] as RequestInit).body))).toMatchObject({ finalSummary: 'Proceed.', revision: 2 });
});

it('reads and posts signatures against the immutable issued report URL', async () => {
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => url.includes('enrollment-csrf')
    ? json({ csrfToken: 'synthetic-csrf' })
    : json({ status: { issueId: 'issue-1', fullySigned: false, signingEnabled: false } }));
  vi.stubGlobal('fetch', fetcher);
  const status = await fetchSuitabilityRplSignatures('apprenticeship', '1601', 'issue-1');
  expect(status.status.issueId).toBe('issue-1');
  await signSuitabilityRplReport('apprenticeship', '1601', 'issue-1', {
    role: 'admin', name: 'Assessor', signature: 'data:image/png;base64,AA==', consent: true, consentText: 'I consent.',
  });
  const post = fetcher.mock.calls.find(([, init]) => (init as RequestInit | undefined)?.method === 'POST');
  expect(post?.[0]).toContain('/suitability-rpl/issued/issue-1/signatures/');
  expect((post?.[1] as RequestInit).headers).toMatchObject({ 'X-CSRFToken': 'synthetic-csrf' });
});

it('discovers only issued report envelopes for learner document lists', async () => {
  const fetcher = vi.fn(async (_url: string) => json({ documents: [{ issueId: 'issue-1', title: 'Suitability & RPL Report', signingEnabled: true, fullySigned: false }] }));
  vi.stubGlobal('fetch', fetcher);
  const result = await fetchSuitabilityRplIssuedDocuments('apprenticeship', '1601');
  expect(result.documents[0].title).toBe('Suitability & RPL Report');
  expect(fetcher.mock.calls[0][0]).toContain('/suitability-rpl/issued/');
});
