import { beforeAll, beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ProgrammeChangeControl, ProgrammeChangeDialog } from '../ProgrammeChange';
import type { ProgrammeChangePreview } from '../programmeChangeApi';
import { samePersistedWizardDraft } from '@/pages/users/wizard/persistedDraft';
import { defaultLayout, visibleSteps } from '@/pages/users/wizard/layout/resolve';
import { missingForStep } from '@/pages/users/wizard/validation';
import type { WizardDraft } from '@/pages/users/types';

const api = vi.hoisted(() => ({ load: vi.fn(), change: vi.fn(), reload: vi.fn(), readOnly: false }));
vi.mock('../programmeChangeApi', () => ({ getProgrammeChange: api.load, changeProgramme: api.change, reloadProgrammeWizard: api.reload }));
vi.mock('@/pages/users/wizard/WizardContext.helpers', () => ({ useWizard: () => ({ userId: '41', isCommercial: false,
  readOnly: api.readOnly, suitability: { selectionConfirmed: true } }) }));

const preview: ProgrammeChangePreview = { allowed: true, reasons: [], message: '', revision: 4, token: 'verified-server-token',
  currentProgramme: 'ME_L4', recommendedProgramme: 'MM_L6', assessmentSubmittedAt: '2026-11-15T12:00:00Z', requiresReview: [], options: [
    { id: 'ME_L4', name: 'Marketing Executive Level 4', level: 4, available: true, cohort: { id: 'me-home', name: 'Feb 2027' }, cohortPending: false, targetIntake: 'Feb 2027' },
    { id: 'MM_L6', name: 'Marketing Manager Level 6', level: 6, available: true, cohort: { id: 'mm-home', name: 'Feb 2027' }, cohortPending: false, targetIntake: 'Feb 2027' },
  ] };
beforeAll(() => { HTMLDialogElement.prototype.showModal = function() { this.setAttribute('open', ''); }; });
beforeEach(() => { vi.clearAllMocks(); api.readOnly = false; api.load.mockResolvedValue(structuredClone(preview)); api.change.mockResolvedValue({ changed: true }); });
function page() {
  const close = vi.fn(), changed = vi.fn();
  render(<ProgrammeChangeDialog learnerId="41" onClose={close} onChanged={changed} />);
  return { close, changed };
}
async function choose() {
  fireEvent.click(await screen.findByRole('radio', { name: /Marketing Manager/ }));
}

it('shows only original eligible options, recommendation and current selection', async () => {
  page();
  expect(await screen.findByRole('radio', { name: /Marketing Executive/ })).toBeChecked();
  expect(screen.getAllByRole('radio')).toHaveLength(2);
  expect(screen.getByText('Recommended', { selector: 'p' })).toBeInTheDocument();
  expect(screen.queryByText(/Project Controls Professional/)).not.toBeInTheDocument();
});
it('cancels without submitting or clearing anything', async () => {
  const { close, changed } = page(); await choose();
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
  expect(close).toHaveBeenCalledOnce(); expect(changed).not.toHaveBeenCalled(); expect(api.change).not.toHaveBeenCalled();
});
it('selecting the current programme closes without resetting it', async () => {
  const { close } = page();
  await screen.findByRole('radio', { name: /Marketing Executive/ });
  fireEvent.click(screen.getByRole('button', { name: 'Confirm programme change' }));
  expect(close).toHaveBeenCalledOnce(); expect(api.change).not.toHaveBeenCalled();
});
it('requires acknowledgement and calls the atomic endpoint once before refreshing', async () => {
  let finish!: () => void;
  api.change.mockReturnValue(new Promise<void>(resolve => { finish = resolve; }));
  const { changed } = page(); await choose();
  const confirm = screen.getByRole('button', { name: 'Confirm programme change' });
  expect(confirm).toBeDisabled();
  fireEvent.click(screen.getByRole('checkbox'));
  fireEvent.click(confirm); fireEvent.click(confirm);
  expect(api.change).toHaveBeenCalledOnce(); expect(changed).not.toHaveBeenCalled();
  expect(api.change).toHaveBeenCalledWith('41', preview, 'MM_L6', expect.any(String), undefined);
  finish(); await waitFor(() => expect(changed).toHaveBeenCalledOnce());
});
it('explains a finalised pending-application report and offers no confirmation', async () => {
  api.load.mockResolvedValue({ ...preview, allowed: false, reasons: ['The RPL report is finalised; application is pending.'],
    message: 'An authorised administrator must review this programme change.' });
  page();
  expect(await screen.findByRole('alert')).toHaveTextContent('application is pending');
  expect(screen.queryByRole('button', { name: 'Confirm programme change' })).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Cancel' })).toBeEnabled();
});
it('preserves the request identifier on a failed confirmation retry', async () => {
  api.change.mockRejectedValueOnce(new Error('Another tab changed this assessment. Reload.'));
  const { changed } = page(); await choose(); fireEvent.click(screen.getByRole('checkbox'));
  fireEvent.click(screen.getByRole('button', { name: 'Confirm programme change' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('Another tab');
  expect(changed).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Confirm programme change' }));
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  expect(api.change.mock.calls[0][3]).toBe(api.change.mock.calls[1][3]);
});
it('hides learner controls in the staff review interface', () => {
  api.readOnly = true; render(<ProgrammeChangeControl userId="41" isCommercial={false} readOnly confirmed />);
  expect(screen.queryByRole('button', { name: 'Change Programme' })).not.toBeInTheDocument();
});
it('retains the reason requirement when changing from the recommendation to an eligible alternative', async () => {
  api.load.mockResolvedValue({ ...preview, currentProgramme: 'MM_L6' });
  page();
  fireEvent.click(await screen.findByRole('radio', { name: /Marketing Executive/ }));
  fireEvent.click(screen.getByRole('checkbox'));
  expect(screen.getByRole('button', { name: 'Confirm programme change' })).toBeDisabled();
  fireEvent.change(screen.getByLabelText('Reason for choosing this alternative'), { target: { value: 'This eligible programme matches my current role.' } });
  fireEvent.click(screen.getByRole('button', { name: 'Confirm programme change' }));
  await waitFor(() => expect(api.change).toHaveBeenCalledOnce());
  expect(api.change.mock.calls[0][4]).toBe('This eligible programme matches my current role.');
});
it('keeps Your Modules incomplete until the existing curriculum review is acknowledged', () => {
  const layout = defaultLayout();
  const index = visibleSteps(layout).findIndex(step => step.slug === 'your-modules');
  const draft = { plr: {}, skillsRadar: { assessments: {} }, yourModulesProgrammeReviewRequired: true } as unknown as WizardDraft;
  expect(missingForStep(index, draft, layout)).toContain('Review Your Modules for your new programme');
  expect(missingForStep(index, { ...draft, yourModulesProgrammeReviewRequired: false }, layout)).not.toContain('Review Your Modules for your new programme');
  expect(samePersistedWizardDraft(draft, { ...draft, yourModulesProgrammeReviewRequired: false })).toBe(true);
  expect(samePersistedWizardDraft(draft, { ...draft, programmeChangeRevision: 12 })).toBe(false);
});
