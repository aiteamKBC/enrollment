import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ReviewIssueAll } from './ReviewIssueAll';

const issue = vi.hoisted(() => vi.fn());
vi.mock('@/api/reviewForm', () => ({ issueOnboardingReview: issue }));

beforeEach(() => { vi.resetAllMocks(); issue.mockResolvedValue({}); });

it('issues only completed drafts through the individual review workflow', async () => {
  const onIssued = vi.fn(async () => {});
  const reviews = [
    { type: 'eligibility-review', label: 'Eligibility', issued: false, draft: true, completed: true, eventKey: 'ready-1' },
    { type: 'workspace', label: 'RPL', issued: false, draft: true, completed: false, eventKey: 'draft-2' },
    { type: 'training-plan', label: 'Health and Safety', issued: true, draft: false, completed: true, eventKey: 'issued-3' },
    { type: 'uln-privacy', label: 'Privacy', issued: false, draft: false, completed: false },
  ] as Parameters<typeof ReviewIssueAll>[0]['reviews'];
  render(<ReviewIssueAll kind="apprenticeship" learnerId="41" reviews={reviews} onIssued={onIssued} />);
  fireEvent.click(screen.getByRole('button', { name: 'Issue All' }));
  expect(screen.getByRole('checkbox', { name: 'Issue RPL' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Confirm issue of 1' }));
  await waitFor(() => expect(onIssued).toHaveBeenCalledTimes(1));
  expect(issue).toHaveBeenCalledExactlyOnceWith('apprenticeship', '41', 'eligibility-review', 'ready-1');
  expect(screen.getByText(/RPL: skipped/)).toBeVisible();
});
