import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { clearAllCachedResources } from '../cachedRequest';
import { readLearnerJson } from '../learnerRead';

const fetch = vi.hoisted(() => vi.fn());
vi.mock('@/lib/personalLearning', () => ({ learningFetch: fetch }));

beforeEach(() => {
  fetch.mockReset();
  clearAllCachedResources();
  vi.useFakeTimers();
});
afterEach(() => vi.useRealTimers());

it.each(['3', 'http-date'])('waits for the server Retry-After deadline (%s)', async (header) => {
  const retryAfter = header === 'http-date' ? new Date(Math.ceil(Date.now() / 1000) * 1000 + 3000).toUTCString() : header;
  fetch.mockResolvedValueOnce(new Response('{}', { status: 429, headers: { 'Retry-After': retryAfter } }))
    .mockResolvedValueOnce(Response.json({ loaded: true }));
  const read = readLearnerJson('/learner_api/synthetic/');
  await vi.advanceTimersByTimeAsync(2900);
  expect(fetch).toHaveBeenCalledTimes(1);
  await vi.advanceTimersByTimeAsync(1200);
  await expect(read).resolves.toEqual({ loaded: true });
  expect(fetch).toHaveBeenCalledTimes(2);
});

it('does not retry earlier when the server delay exceeds the request deadline', async () => {
  fetch.mockResolvedValueOnce(new Response('{}', { status: 503, headers: { 'Retry-After': '90' } }));
  await expect(readLearnerJson('/learner_api/synthetic/')).rejects.toMatchObject({ status: 503 });
  expect(fetch).toHaveBeenCalledTimes(1);
});
