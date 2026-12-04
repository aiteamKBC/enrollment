import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import type { ReactNode } from 'react';
import { clearAllCachedResources } from '@/api/cachedRequest';
import { enrolmentReviewPath, reviewReturnPath } from '../reviews/navigation';

const api = vi.hoisted(() => ({
  fetchReviewForm: vi.fn(), fetchInitialAssessments: vi.fn(), fetchFunctionalSkillsExemptions: vi.fn(),
  fetchEvidence: vi.fn(), getEvidenceDownloadUrl: vi.fn(),
}));
vi.mock('@/api/reviewForm', async original => ({ ...(await original<typeof import('@/api/reviewForm')>()), ...api }));
vi.mock('@/api/bksb', () => ({ fetchInitialAssessments: api.fetchInitialAssessments }));
vi.mock('@/api/enrolmentUsers', () => ({ fetchFunctionalSkillsExemptions: api.fetchFunctionalSkillsExemptions }));
vi.mock('@/api/evidence', () => ({ fetchEvidence: api.fetchEvidence, getEvidenceDownloadUrl: api.getEvidenceDownloadUrl }));
vi.mock('@/hooks/useMyLearner', () => ({ useMyLearner: () => ({ kind: 'commercial', id: '999' }) }));
vi.mock('@/components/feature/WorkspaceShell', () => ({ WorkspaceShell: ({ children }: { children: ReactNode }) => <>{children}</> }));
import ReviewForm from '../reviews/form';

beforeEach(() => {
  vi.clearAllMocks();
  clearAllCachedResources();
  api.fetchReviewForm.mockResolvedValue({ reviewLabel: 'Selected review', answers: {}, sections: [], sectionStatus: {}, completed: false });
});

function Destination() {
  const location = useLocation();
  return <p data-testid="destination">{location.pathname}{location.search}</p>;
}
function open(path: string) {
  // A single initial entry proves Back does not depend on browser history.
  render(<MemoryRouter initialEntries={[path]}><Routes>
    <Route path="/users/:userId/reviews/:eventKey" element={<ReviewForm />} />
    <Route path="/learner/onboarding/reviews/:eventKey" element={<ReviewForm />} />
    <Route path="/users/:userId" element={<Destination />} />
    <Route path="/learner/onboarding/reviews" element={<Destination />} />
  </Routes></MemoryRouter>);
}

it.each(['eligibility-review', 'workspace', 'training-plan', 'uln-privacy', 'future-review'])(
  'returns %s directly to the originating learner Documents tab after refresh/direct entry', async type => {
    open(enrolmentReviewPath('670', `review:apprenticeship:670:${type}`));
    await screen.findByRole('heading', { name: 'Selected review' });
    expect(api.fetchReviewForm).toHaveBeenCalledWith('apprenticeship', '670', `review:apprenticeship:670:${type}`);
    await userEvent.click(screen.getByRole('button', { name: 'Back' }));
    expect(screen.getByTestId('destination')).toHaveTextContent('/users/670?tab=documents');
  },
);

it('uses the route learner for Back even without the admin query flag', async () => {
  open('/users/42/reviews/existing-review');
  await userEvent.click(screen.getByRole('button', { name: 'Back' }));
  expect(screen.getByTestId('destination')).toHaveTextContent('/users/42?tab=documents');
});

it('shows the selected learner’s saved BKSB results and exemption status in the eligibility review', async () => {
  api.fetchReviewForm.mockResolvedValue({
    reviewType: 'eligibility-review', reviewLabel: 'Eligibility Review & FS Discussion',
    sections: ['functionalSkills'], sectionStatus: { functionalSkills: true },
    answers: { functionalSkills: { initialAssessments: [{ subject: 'English', level: 'Old review level' }] } },
    completed: false,
  });
  api.fetchInitialAssessments.mockResolvedValue({ enabled: true, needsSync: true, assessments: [
    { subject: 'english', status: 'completed', level: 'Level 2', assessmentDate: '2026-11-01' },
    { subject: 'maths', status: 'completed', level: 'Entry 3' },
  ] });
  api.fetchFunctionalSkillsExemptions.mockResolvedValue({ english: { status: 'NOT_EXEMPT' }, maths: { status: 'OPT_OUT' } });
  api.fetchEvidence.mockImplementation(async (_kind, _id, { sectionRef }) => sectionRef === 'functional-skills:maths'
    ? [{ id: 'maths-evidence', filename: 'Maths certificate.pdf', status: 'approved' }] : []);
  open(enrolmentReviewPath('670', 'existing-review'));
  const toggle = await screen.findByRole('button', { name: 'Functional Skills' });
  expect(toggle).toHaveAttribute('aria-expanded', 'true');
  const english = await screen.findByRole('region', { name: 'English' });
  const maths = await screen.findByRole('region', { name: 'Maths' });
  expect(await within(english).findByText('Level 2')).toBeInTheDocument();
  expect(within(english).getByText('1 Nov 2026')).toBeInTheDocument();
  expect(within(english).getByText('Completed')).toBeInTheDocument();
  expect(await within(english).findByText('Not Exempt')).toBeInTheDocument();
  expect(within(maths).getByText('Entry 3')).toBeInTheDocument();
  expect(within(maths).getByText('Opt out')).toBeInTheDocument();
  expect(await within(english).findByText('None')).toBeInTheDocument();
  expect(await within(maths).findByText('Maths certificate.pdf')).toBeInTheDocument();
  expect(within(maths).getByRole('button', { name: 'Download Maths certificate.pdf' })).toBeEnabled();
  const preview = { opener: {}, closed: false, location: { replace: vi.fn() } };
  const openPreview = vi.spyOn(window, 'open').mockReturnValue(preview as unknown as Window);
  api.getEvidenceDownloadUrl.mockResolvedValue('https://files.example.test/maths.pdf');
  try {
    await userEvent.click(within(maths).getByRole('button', { name: 'View Maths certificate.pdf' }));
    expect(openPreview).toHaveBeenCalledWith('about:blank', '_blank');
    expect(preview.opener).toBeNull();
    expect(api.getEvidenceDownloadUrl).toHaveBeenCalledWith('apprenticeship', '670', 'maths-evidence');
    await waitFor(() => expect(preview.location.replace).toHaveBeenCalledWith('https://files.example.test/maths.pdf'));
  } finally {
    openPreview.mockRestore();
  }
  expect(maths).toHaveAttribute('data-assessment-band', 'entry');
  expect(screen.queryByRole('link', { name: /View Functional Skills/ })).not.toBeInTheDocument();
  expect(screen.queryByText('Diagnostic Assessments')).not.toBeInTheDocument();
  expect(screen.queryByText('Old review level')).not.toBeInTheDocument();
  await userEvent.click(toggle);
  expect(toggle).toHaveAttribute('aria-expanded', 'false');
  expect(screen.queryByRole('region', { name: 'Maths' })).not.toBeInTheDocument();
  await userEvent.keyboard('{Enter}');
  expect(toggle).toHaveAttribute('aria-expanded', 'true');
  expect(within(screen.getByRole('region', { name: 'Maths' })).getByText('Maths certificate.pdf')).toBeVisible();
  expect(screen.queryByText('Loading…')).not.toBeInTheDocument();
  expect(api.fetchInitialAssessments).toHaveBeenCalledExactlyOnceWith('apprenticeship', '670', { source: 'saved' });
  expect(api.fetchFunctionalSkillsExemptions).toHaveBeenCalledExactlyOnceWith('670', expect.any(AbortSignal));
  expect(api.fetchEvidence).toHaveBeenCalledTimes(2);
  for (const subject of ['english', 'maths']) {
    expect(api.fetchEvidence).toHaveBeenCalledWith('apprenticeship', '670', expect.objectContaining({ sectionRef: `functional-skills:${subject}` }));
  }
});

it('keeps the learner-origin Reviews return destination', async () => {
  open('/learner/onboarding/reviews/own-review');
  await userEvent.click(screen.getByRole('button', { name: 'Back' }));
  expect(screen.getByTestId('destination')).toHaveTextContent('/learner/onboarding/reviews');
});

it('uses the same return destination for Save and Close', async () => {
  open(enrolmentReviewPath('42', 'draft-review'));
  await userEvent.click(await screen.findByRole('button', { name: 'Save and Close' }));
  expect(screen.getByTestId('destination')).toHaveTextContent('/users/42?tab=documents');
});

it('encodes event keys and does not mix learner identities', () => {
  expect(enrolmentReviewPath('42', 'review:42/1')).toBe('/users/42/reviews/review%3A42%2F1?admin=1');
  expect(reviewReturnPath('42')).not.toBe(reviewReturnPath('670'));
  expect(reviewReturnPath()).toBe('/learner/onboarding/reviews');
});
