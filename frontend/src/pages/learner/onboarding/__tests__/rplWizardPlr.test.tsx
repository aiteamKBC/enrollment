import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { ReactNode } from 'react';
import type { ReviewFormResponse } from '@/api/reviewForm';
import { payloadFor } from '@/features/compliance-documents/__tests__/fixtures';
import { buildRows, buildReviewPdf } from '../reviews/reviewDocument';
import { REVIEW_QUESTION_LABELS } from '../reviews/questions';
import { renderManagedDocument } from '@/features/compliance-documents/render';

const api = vi.hoisted(() => ({ fetchReviewForm: vi.fn(), saveReviewForm: vi.fn() }));
vi.mock('@/api/reviewForm', async original => ({ ...(await original<typeof import('@/api/reviewForm')>()), ...api }));
vi.mock('@/hooks/useMyLearner', () => ({ useMyLearner: () => ({ kind: 'apprenticeship', id: '42' }) }));
vi.mock('@/components/feature/WorkspaceShell', () => ({ WorkspaceShell: ({ children }: { children: ReactNode }) => <>{children}</> }));
import ReviewForm from '../reviews/form';

function response(subject = 'Synthetic Alpha'): ReviewFormResponse {
  return { ...payloadFor('review-rpl').data, template: undefined, sections: ['plr', 'comments'],
    uln: '0012345678', plrSource: 'wizard', plrRecords: [{ subject, placeOfStudy: 'Synthetic College',
      qualificationType: 'Diploma', level: '3', awardDate: '2025-01-01', credits: 0, grade: 'Pass', recordType: 'Imported' }],
  } as unknown as ReviewFormResponse;
}
function open(path = '/users/42/reviews/rpl?admin=1') {
  render(<MemoryRouter initialEntries={[path]}><Routes>
    <Route path="/users/:userId/reviews/:eventKey" element={<ReviewForm />} />
    <Route path="/learner/onboarding/reviews/:eventKey" element={<ReviewForm />} />
  </Routes></MemoryRouter>);
}
beforeEach(() => vi.clearAllMocks());

it.each(['/users/42/reviews/rpl?admin=1', '/learner/onboarding/reviews/rpl'])(
  'shows the selected learner PLR and leading-zero ULN at %s', async path => {
    api.fetchReviewForm.mockResolvedValue(response()); open(path);
    expect(await screen.findByText('Synthetic Alpha')).toBeInTheDocument();
    expect(screen.getByDisplayValue('0012345678')).toHaveAttribute('readonly');
    expect(screen.queryByText('Synthetic Beta')).not.toBeInTheDocument();
    expect(screen.getByRole('cell', { name: '0' })).toBeInTheDocument();
  });

it('keeps a genuine empty PLR empty without an error or an invented ULN', async () => {
  api.fetchReviewForm.mockResolvedValue({ ...response(), uln: '', plrRecords: [] }); open();
  expect(await screen.findByText('There are no personal learning records.')).toBeInTheDocument();
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  expect(screen.getByPlaceholderText('9999999999')).toHaveValue('');
});

it('isolates a failed PLR read and retries without losing edited comments', async () => {
  api.fetchReviewForm.mockResolvedValueOnce({ ...response(), plrRecords: null, uln: null, plrLoadError: 'PLR unavailable' })
    .mockResolvedValueOnce(response()); open();
  expect(await screen.findByRole('alert')).toHaveTextContent('PLR unavailable');
  expect(screen.queryByText('There are no personal learning records.')).not.toBeInTheDocument();
  const panel = screen.getByRole('heading', { name: 'Personal Learner Record (PLR)' }).closest('section')!;
  expect(within(panel).getByRole('button', { name: 'Save' })).toBeDisabled();
  await userEvent.type(screen.getByRole('textbox', { name: 'Comments:' }), 'Unsaved reviewer comments');
  await userEvent.click(screen.getByRole('button', { name: 'Retry PLR' }));
  expect(await screen.findByText('Synthetic Alpha')).toBeInTheDocument();
  expect(screen.getByRole('textbox', { name: 'Comments:' })).toHaveValue('Unsaved reviewer comments');
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
});

it('prints captured qualifications and does not restore a cleared ULN from review answers', () => {
  const value = response(); value.template = payloadFor('review-rpl', true).template;
  value.template.bindingVersion = 2;
  value.uln = ''; value.answers = { plr: { uln: '9999999999' } };
  const rows = JSON.stringify(buildRows(value, REVIEW_QUESTION_LABELS));
  expect(rows).toContain('Synthetic Alpha'); expect(rows).not.toContain('9999999999');
  expect(buildReviewPdf(value, REVIEW_QUESTION_LABELS).output()).toContain('Synthetic Alpha');
  const managed = renderManagedDocument(value.template, value)!.output();
  expect(managed).toContain('Synthetic Alpha'); expect(managed).not.toContain('(9999999999) Tj');
  // Historical payloads retain their existing manual-ULN behaviour.
  delete value.plrSource;
  expect(JSON.stringify(buildRows(value, REVIEW_QUESTION_LABELS))).toContain('9999999999');
});
