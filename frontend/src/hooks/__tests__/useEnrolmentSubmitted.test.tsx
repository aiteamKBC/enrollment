import { beforeEach, expect, it, vi } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { fetchLearnerSummary } from '@/api/learnerDetail';
import { useEnrolmentSubmitted } from '../useLearnerNavGate';

vi.mock('@/api/learnerDetail', () => ({ fetchLearnerSummary: vi.fn() }));

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
});

it('uses the current stored enrolment status even if an old browser cache says Submitted', async () => {
  sessionStorage.setItem('learner_onboarding_status:apprenticeship:1631', 'Submitted');
  vi.mocked(fetchLearnerSummary).mockResolvedValue({ onboardingStatus: 'Not started' } as never);
  const { result } = renderHook(() => useEnrolmentSubmitted('apprenticeship', '1631'));
  await waitFor(() => expect(result.current).toBe(false));
  expect(fetchLearnerSummary).toHaveBeenCalledWith('apprenticeship', '1631', true);
  expect(sessionStorage.getItem('learner_onboarding_status:apprenticeship:1631')).toBe('Not started');
});

it('shows submitted only after the current learner summary confirms submission', async () => {
  vi.mocked(fetchLearnerSummary).mockResolvedValue({ onboardingStatus: 'Submitted' } as never);
  const { result } = renderHook(() => useEnrolmentSubmitted('apprenticeship', '1632'));
  expect(result.current).toBeNull();
  await waitFor(() => expect(result.current).toBe(true));
});

it('reports unavailable rather than submitted when the summary request fails', async () => {
  vi.mocked(fetchLearnerSummary).mockRejectedValue(new Error('404'));
  const { result } = renderHook(() => useEnrolmentSubmitted('apprenticeship', '1633'));
  await waitFor(() => expect(result.current).toBe('unavailable'));
});

it('does not trust a stale submitted cache when the current status lookup fails', async () => {
  sessionStorage.setItem('learner_onboarding_status:apprenticeship:1634', 'Submitted');
  vi.mocked(fetchLearnerSummary).mockRejectedValue(new Error('service unavailable'));
  const { result } = renderHook(() => useEnrolmentSubmitted('apprenticeship', '1634'));
  expect(result.current).toBeNull();
  await waitFor(() => expect(result.current).toBe('unavailable'));
  expect(fetchLearnerSummary).toHaveBeenCalledWith('apprenticeship', '1634', true);
});
