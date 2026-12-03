import { afterEach, expect, it, vi } from 'vitest';
import { cancelRplReviewDraft, issueOnboardingReview } from '../reviewForm';

afterEach(() => vi.unstubAllGlobals());

it('cancels the exact RPL draft without the initial-issue header or a PDF issuance', async () => {
  const result = { reviews: [], programme: '', allIssued: false, allCompleted: false };
  const fetcher = vi.fn(async () => new Response(JSON.stringify(result), { status: 200 }));
  vi.stubGlobal('fetch', fetcher);
  await expect(cancelRplReviewDraft('apprenticeship', '20', 'rpl-draft')).resolves.toEqual(result);
  expect(fetcher).toHaveBeenCalledExactlyOnceWith('/learner_api/reviews/apprenticeship/20/issue/', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ type: 'workspace', action: 'cancel-draft', eventKey: 'rpl-draft' }),
  });
});

it('propagates a rejected cancellation so the UI can keep the existing draft', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ error: 'Only unissued drafts can be cancelled.' }), { status: 409 })));
  await expect(cancelRplReviewDraft('apprenticeship', '20', 'issued-review')).rejects.toThrow('Only unissued drafts can be cancelled.');
});

it('identifies the exact reviewed copy on final Issue to reject a stale cancelled tab', async () => {
  const fetcher = vi.fn(async () => new Response('{}', { status: 200 }));
  vi.stubGlobal('fetch', fetcher);
  await issueOnboardingReview('apprenticeship', '20', 'workspace', 'fresh-draft');
  expect(fetcher).toHaveBeenCalledWith('/learner_api/reviews/apprenticeship/20/issue/', expect.objectContaining({
    body: JSON.stringify({ type: 'workspace', action: 'finalize', eventKey: 'fresh-draft' }),
  }));
});
