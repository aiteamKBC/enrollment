import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { EnrolmentBoard } from '@/pages/users/types';

const mocks = vi.hoisted(() => ({
  fetchEpisodes: vi.fn(),
  saveIlr: vi.fn(),
}));

vi.mock('./api', () => ({ fetchLearnerEpisodes: mocks.fetchEpisodes }));
vi.mock('@/pages/users/wizard/WizardContext', () => ({ WizardProvider: ({ children }: { children: React.ReactNode }) => children }));
vi.mock('@/pages/users/wizard/WizardContext.helpers', () => ({ useWizard: () => ({ hydrated: true,
  saveIlr: mocks.saveIlr, ilrSaving: false, ilrSavedAt: '', ilrFinalisedAt: null, ilrLegacyReadOnly: false }) }));
vi.mock('@/pages/users/wizard/steps/IlrLearnerDetails', () => ({ default: () => <div>Existing ILR learner details form</div> }));
vi.mock('@/pages/users/wizard/steps/Ilr', () => ({ default: () => <div>Existing Extended ILR form</div> }));
vi.mock('@/pages/users/components/EducationLevelDateCard', () => ({ EducationLevelDateCard: () => <div>Education level date editor</div> }));
vi.mock('@/pages/users/components/EmploymentStatusCard', () => ({ EmploymentStatusCard: () => <div>Employment status record editor</div> }));
vi.mock('./ReportingAdmin', () => ({ ReportingAdmin: () => null }));

import { LearnerIlrProfile } from './EditIlr';

const board = { user: { id: '123', name: 'Synthetic Learner', reference: 'SYN' },
  programme: { learnerStartDate: '2026-09-10', learnerEndDate: '2027-09-10' } } as EnrolmentBoard;

beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); };
  mocks.fetchEpisodes.mockReset().mockResolvedValue({ episodes: [] });
  mocks.saveIlr.mockReset().mockResolvedValue(undefined);
});

describe('learner profile ILR integration', () => {
  it('opens the ILR form directly and keeps all three sections available', async () => {
    render(<LearnerIlrProfile board={board} />);
    expect(screen.getAllByRole('tab').map(row => row.textContent)).toEqual(['ILR', 'Admin', 'Extended ILR']);
    expect(screen.getByRole('tab', { name: /^ILR$/ })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('Existing ILR learner details form')).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Edit learner dates' })).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Individualised Learner Record' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Edit ILR' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Close Edit ILR' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Save ILR details' }));
    await waitFor(() => expect(mocks.saveIlr).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole('tab', { name: 'Extended ILR' }));
    expect(screen.getByText('Existing Extended ILR form')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: 'Admin' }));
    expect(screen.queryByText('Learner episode history')).not.toBeInTheDocument();
    fireEvent.click(await screen.findByRole('button', { name: 'Show History' }));
    expect(within(screen.getByRole('dialog', { name: 'Reporting history' }))
      .getByText('Learner episode history')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('button', { name: /New episode/i })).not.toBeInTheDocument();
    expect(screen.queryByText('Learner episode history')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Show History' })).toBeInTheDocument();
  });

  it('removes the duplicate staff date section while retaining the other ILR editors', () => {
    render(<LearnerIlrProfile board={board} canEditAdmin />);
    expect(screen.queryByRole('region', { name: 'Edit learner dates' })).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Start date')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('End date')).not.toBeInTheDocument();
    expect(screen.getByText('Education level date editor')).toBeInTheDocument();
    expect(screen.getByText('Employment status record editor')).toBeInTheDocument();
  });

  it('reloads the read-only Admin source after the authoritative board dates change', async () => {
    const { rerender } = render(<LearnerIlrProfile board={board} canEditAdmin />);
    fireEvent.click(screen.getByRole('tab', { name: 'Admin' }));
    await waitFor(() => expect(mocks.fetchEpisodes).toHaveBeenCalledTimes(1));
    rerender(<LearnerIlrProfile board={{ ...board, programme: {
      ...board.programme, learnerStartDate: '2026-10-01',
    } }} canEditAdmin />);
    await waitFor(() => expect(mocks.fetchEpisodes).toHaveBeenCalledTimes(2));
  });
});
