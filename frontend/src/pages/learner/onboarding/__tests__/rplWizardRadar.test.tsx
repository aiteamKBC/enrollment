import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { ReactNode } from 'react';
import type { ReviewFormResponse } from '@/api/reviewForm';
import { payloadFor } from '@/features/compliance-documents/__tests__/fixtures';
import { renderManagedDocument } from '@/features/compliance-documents/render';

const api = vi.hoisted(() => ({ fetchReviewForm: vi.fn() }));
vi.mock('@/api/reviewForm', async original => ({ ...(await original<typeof import('@/api/reviewForm')>()), ...api }));
vi.mock('@/hooks/useMyLearner', () => ({ useMyLearner: () => ({ kind: 'apprenticeship', id: '42' }) }));
vi.mock('@/components/feature/WorkspaceShell', () => ({ WorkspaceShell: ({ children }: { children: ReactNode }) => <>{children}</> }));
import ReviewForm from '../reviews/form';

function response(level = 'never', score = 1): ReviewFormResponse {
  return { ...payloadFor('review-rpl').data, template: undefined, sections: ['skillsRadar', 'comments'],
    skillsRadarSource: 'wizard', skillsRadar: { standardId: 'synthetic', standardLabel: 'Synthetic saved programme',
      answered: 1, total: 3, maxScore: 9, catalogueVersion: 'saved-version', items: [
        { ksbId: 'k1', kind: 'Knowledge', theme: 'Knowledge', codes: ['K1'], title: 'Synthetic saved K1 wording', level, score, note: 'This learner note' },
        { ksbId: 's1', kind: 'Skill', theme: 'Skill', codes: ['S1'], title: 'Synthetic saved S1 wording', level: '', score: null, note: '' },
        { ksbId: 'b1', kind: 'Behaviour', theme: 'Behaviour', codes: ['B1'], title: 'Synthetic saved B1 wording', level: '', score: null, note: '' },
      ] },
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
  'shows the captured wizard answers on %s, using the nine-point scale', async path => {
    api.fetchReviewForm.mockResolvedValue(response()); open(path);
    expect(await screen.findByText('Synthetic saved K1 wording')).toBeInTheDocument();
    expect(screen.getByText('Never')).toBeInTheDocument();
    expect(screen.getByText(/average 1.0\/9/)).toBeInTheDocument();
    expect(screen.getByText(/1 of 3 answered/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Show all 3 themes' }));
    expect(screen.getByText('Synthetic saved S1 wording')).toBeInTheDocument();
    expect(screen.getByText('Synthetic saved B1 wording')).toBeInTheDocument();
    expect(screen.getAllByText('Not answered')).toHaveLength(2);
  });

it('shows the selected learner rating instead of another learner rating', async () => {
  api.fetchReviewForm.mockResolvedValue(response('champion', 9)); open('/users/43/reviews/rpl?admin=1');
  expect(await screen.findByText('Champion')).toBeInTheDocument();
  expect(screen.queryByText('Never')).not.toBeInTheDocument();
  expect(api.fetchReviewForm).toHaveBeenCalledWith('apprenticeship', '43', 'rpl');
  expect(screen.getByText(/average 9.0\/9/)).toBeInTheDocument();
});

it('allows no saved assessment without treating it as a failed read', async () => {
  const data = response(); data.skillsRadar!.items = []; data.skillsRadar!.answered = data.skillsRadar!.total = 0;
  api.fetchReviewForm.mockResolvedValue(data); open();
  expect(await screen.findByText('This learner has not completed the Skills Radar self-assessment yet.')).toBeInTheDocument();
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
});

it('isolates a failed read and retries without clearing reviewer notes or other edits', async () => {
  api.fetchReviewForm.mockResolvedValueOnce({ ...response(), skillsRadar: null, skillsRadarLoadError: 'Skills Radar unavailable' })
    .mockResolvedValueOnce(response()); open();
  expect(await screen.findByRole('alert')).toHaveTextContent('Skills Radar unavailable');
  expect(screen.queryByText(/has not completed the Skills Radar/)).not.toBeInTheDocument();
  const panel = screen.getByRole('heading', { name: 'Skills Radar' }).closest('section')!;
  expect(within(panel).getByRole('button', { name: 'Save' })).toBeDisabled();
  const notes = screen.getByRole('textbox', { name: 'Notes on the learner’s skills self-assessment' });
  await userEvent.type(notes, 'Unsaved reviewer notes');
  await userEvent.type(screen.getByRole('textbox', { name: 'Comments:' }), 'Keep this comment');
  await userEvent.click(screen.getByRole('button', { name: 'Retry Skills Radar' }));
  expect(await screen.findByText('Synthetic saved K1 wording')).toBeInTheDocument();
  expect(notes).toHaveValue('Unsaved reviewer notes');
  expect(screen.getByRole('textbox', { name: 'Comments:' })).toHaveValue('Keep this comment');
});

it('renders the captured assessment into the managed review PDF without reviewRows', () => {
  const data = response(); data.template = payloadFor('review-rpl', true).template;
  const output = renderManagedDocument(data.template, data)!.output();
  expect(output).toContain('Synthetic saved K1 wording');
  expect(output).toContain('Never \\(1/9\\)');
  expect(output).toContain('This learner note');
});
