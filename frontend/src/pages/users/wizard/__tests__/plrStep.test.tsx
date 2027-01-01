/**
 * Personal Learning Record — the step is just "Add" and the table; entries are
 * added and edited in the Add/Edit PLR form, with certificates stored as files.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AppIcon } from '@/components/feature/AppIcon';
import type { PlrRecord, WizardDraft } from '../../types';
import { WIZARD_STEPS } from '../../types';
import { missingForStep } from '../validation';

const api = vi.hoisted(() => ({
  fetchPlrEvidence: vi.fn(),
  uploadPlrEvidence: vi.fn(),
  deletePlrEvidence: vi.fn(),
  getPlrEvidenceUrl: vi.fn(),
}));
vi.mock('@/api/plrEvidence', () => api);
const wizard = vi.hoisted(() => ({ records: [] as PlrRecord[], setSection: vi.fn(), admin: false, saveIlr: vi.fn(), stepState: new Map<string, unknown>() }));
vi.mock("../WizardContext.helpers", () => ({
  useWizard: () => ({
    userId: '41',
    isCommercial: false,
    draft: { plr: { uln: '', records: wizard.records } },
    setSection: wizard.setSection,
    canEditUln: wizard.admin,
    saveIlr: wizard.saveIlr,
    getStepState: (key: string) => wizard.stepState.get(key),
    setStepState: (key: string, value: unknown) => wizard.stepState.set(key, value),
    clearStepState: (key: string) => wizard.stepState.delete(key),
    registerStepLeaveGuard: () => () => {},
  }),
}));
vi.mock("@/hooks/useToast.helpers", () => ({ useToast: () => ({ success: vi.fn(), error: vi.fn() }) }));

import Plr from '../steps/Plr';

const GCSE: PlrRecord = {
  id: 'rec-1', placeOfStudy: 'Canterbury College', qualificationType: 'GCSE', subject: 'Maths', level: '2',
  startDate: '2018-09-01', endDate: '2020-06-30', awardDate: '2020-08-20', credits: 0, grade: '5', recordType: 'Manual',
};
const dialog = () => screen.getByRole('dialog', { name: /^(Add|Edit) PLR$/ });
const combos = () => within(dialog()).getAllByRole('combobox');
const box = (label: string) => within(dialog()).getByText(label).closest('label')!.querySelector('input')!;

beforeEach(() => {
  vi.clearAllMocks();
  wizard.stepState.clear();
  vi.stubGlobal('AppIcon', AppIcon);
  wizard.records = [];
  wizard.admin = false;
  wizard.saveIlr.mockResolvedValue(undefined);
  api.fetchPlrEvidence.mockResolvedValue([]);
});

describe('Personal Learning Record step', () => {
  it('restores an unfinished editor after the keyed step body remounts without saving it', async () => {
    const first = render(<Plr />);
    await userEvent.click(screen.getByRole('button', { name: 'Add' }));
    await userEvent.type(box('Place of Study'), 'Synthetic College');
    first.unmount();
    render(<Plr />);
    expect(within(dialog()).getByDisplayValue('Synthetic College')).toBeInTheDocument();
    expect(wizard.setSection).not.toHaveBeenCalled();
    expect(wizard.saveIlr).not.toHaveBeenCalled();
  });

  it('shows only Add and the table: no ULN, Get PLR or Export', () => {
    render(<Plr />);

    expect(screen.getByRole('button', { name: 'Add' })).toBeInTheDocument();
    expect(screen.queryByText('ULN')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Get PLR/ })).not.toBeInTheDocument();
    expect(screen.queryByText('Export to CSV')).not.toBeInTheDocument();
    expect(screen.getByText('There are no personal learning records.')).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Subject / Qualification Title' })).toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'Actions' })).not.toBeInTheDocument();
    expect(screen.queryByText('Certificate / Evidence')).not.toBeInTheDocument();
  });

  it('needs a review but no ULN or records', () => {
    const step = WIZARD_STEPS.findIndex((s) => s.slug === 'plr');
    const draft = { plr: { uln: '', records: [] } } as unknown as WizardDraft;
    expect(missingForStep(step, draft)).toEqual(['Review Personal Learning Record and continue']);
    draft.completedContentSteps = { plr: true };
    expect(missingForStep(step, draft)).toEqual([]);
  });

  it('will not save an entry with required fields missing', async () => {
    render(<Plr />);
    await userEvent.click(screen.getByRole('button', { name: 'Add' }));
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Save' }));

    expect(wizard.setSection).not.toHaveBeenCalled();
    for (const message of ['Please choose a qualification type.', 'Please enter the place of study.', 'Please choose a subject.',
      'Please enter the level.', 'Please enter the award date.', 'Please enter the grade.']) {
      expect(within(dialog()).getByText(message)).toBeInTheDocument();
    }
  });

  it('adds a manual entry, storing the typed text when Other is chosen', async () => {
    render(<Plr />);
    await userEvent.click(screen.getByRole('button', { name: 'Add' }));
    const [qualType, subject] = combos();
    expect(within(qualType).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Select…', 'Degree', 'Higher Education', 'Access to HE', 'A Level', 'AS Level', 'BTEC', 'GCSE', 'CSE',
      'O-Level', 'NVQ', 'Key Skill', 'Functional Skill', 'Short course', 'Overseas Qualification', 'Basic Skill', 'Other',
    ]);
    expect(within(subject).getAllByRole('option').map((o) => o.textContent)).toEqual(['Select…', 'Maths', 'English', 'ICT', 'Other']);

    await userEvent.selectOptions(qualType, 'GCSE');
    await userEvent.type(box('Place of Study'), 'Canterbury College');
    await userEvent.selectOptions(subject, 'Other');
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Save' }));
    expect(within(dialog()).getByText('Please specify the subject.')).toBeInTheDocument();

    await userEvent.type(box('Please specify the subject'), 'Geography');
    await userEvent.type(box('Level'), '2');
    fireEvent.change(within(dialog()).getByRole('combobox', { name: 'Award date' }), { target: { value: '20/08/2020' } });
    await userEvent.type(box('Grade'), '6');
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Save' }));

    expect(wizard.setSection).toHaveBeenCalledWith('plr', expect.objectContaining({
      records: [expect.objectContaining({
        qualificationType: 'GCSE', placeOfStudy: 'Canterbury College', subject: 'Geography', level: '2',
        awardDate: '2020-08-20', grade: '6', recordType: 'Manual',
      })],
    }));
  });

  it('edits an entry in place, reading a free-text subject back as Other', async () => {
    wizard.admin = true;
    wizard.records = [GCSE, { ...GCSE, id: 'rec-2', subject: 'Business Management (Z0002074)', qualificationType: 'Other', recordType: 'Imported' }];
    render(<Plr />);

    await userEvent.click(screen.getByRole('button', { name: 'Edit Business Management (Z0002074)' }));
    expect(within(dialog()).getByText('Edit PLR')).toBeInTheDocument();
    const [, subject] = combos();
    expect(subject).toHaveValue('Other');
    expect(box('Please specify the subject')).toHaveValue('Business Management (Z0002074)');

    await userEvent.clear(box('Grade'));
    await userEvent.type(box('Grade'), 'Pass');
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Save' }));
    // A free-text qualification type with nothing typed for it must be specified first.
    expect(within(dialog()).getByText('Please specify the qualification type.')).toBeInTheDocument();
    await userEvent.type(box('Please specify the qualification type'), 'Non regulated provision');
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Save' }));

    expect(wizard.saveIlr).toHaveBeenCalledWith({ plrRecordChange: expect.objectContaining({
      action: 'edit', id: 'rec-2', expected: wizard.records[1],
      record: expect.objectContaining({ grade: 'Pass', subject: 'Business Management (Z0002074)', recordType: 'Imported' }),
    }) });
    expect(wizard.setSection).not.toHaveBeenCalled();
  });

  it('uploads a certificate for the entry, and takes it back if a new entry is cancelled', async () => {
    const saved = { id: 'f1', recordRef: '', filename: 'cert.pdf', contentType: 'application/pdf', sizeBytes: 4, uploadedAt: null };
    api.uploadPlrEvidence.mockImplementation(async (_k, _l, recordRef: string) => ({ ...saved, recordRef }));
    api.deletePlrEvidence.mockResolvedValue(undefined);
    render(<Plr />);
    await userEvent.click(screen.getByRole('button', { name: 'Add' }));

    const file = new File(['%PDF'], 'cert.pdf', { type: 'application/pdf' });
    await userEvent.upload(within(dialog()).getByLabelText('Certificate/Evidence'), file);
    expect(api.uploadPlrEvidence).toHaveBeenCalledWith('apprenticeship', '41', expect.any(String), file);
    expect(await within(dialog()).findByRole('button', { name: 'cert.pdf' })).toBeInTheDocument();

    await userEvent.click(within(dialog()).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(api.deletePlrEvidence).toHaveBeenCalledWith('apprenticeship', '41', 'f1'));
    expect(wizard.setSection).not.toHaveBeenCalled();
  });

  it('preserves stored certificates in the existing Admin edit modal', async () => {
    wizard.admin = true;
    wizard.records = [GCSE];
    api.fetchPlrEvidence.mockResolvedValue([
      { id: 'f9', recordRef: 'rec-1', filename: 'gcse-maths.pdf', contentType: 'application/pdf', sizeBytes: 4, uploadedAt: null },
    ]);
    render(<Plr />);
    await userEvent.click(screen.getByRole('button', { name: 'Edit Maths' }));
    expect(await screen.findByRole('button', { name: 'gcse-maths.pdf' })).toBeInTheDocument();
    expect(screen.getByText('20/08/2020')).toBeInTheDocument();
    expect(screen.getByText('1 - 1 of 1 items')).toBeInTheDocument();
  });

  it('requires confirmation before requesting a selected Admin deletion', async () => {
    wizard.admin = true;
    wizard.records = [GCSE];
    render(<Plr />);

    await userEvent.click(screen.getByRole('button', { name: 'Delete Maths' }));
    expect(wizard.saveIlr).not.toHaveBeenCalled();
    const confirm = screen.getByRole('dialog', { name: 'Delete personal learning record' });
    await userEvent.click(within(confirm).getByRole('button', { name: 'Delete' }));
    expect(wizard.saveIlr).toHaveBeenCalledWith({ plrRecordChange: { action: 'delete', id: GCSE.id, expected: GCSE } });
    expect(api.deletePlrEvidence).not.toHaveBeenCalled();
    expect(wizard.setSection).not.toHaveBeenCalled();
  });

  it('omits the Actions column for learners and keeps Add available', () => {
    wizard.records = [GCSE];
    render(<Plr />);
    const row = screen.getByText('Maths').closest('tr')!;
    expect(within(row).getAllByRole('cell')).toHaveLength(7);
    expect(within(row).getByRole('cell', { name: 'Manual' })).toBeInTheDocument();
    expect(within(row).queryByRole('button')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add' })).toBeInTheDocument();
  });

  it('keeps supplementary imported details with the qualification and shows missing values', () => {
    wizard.admin = true;
    wizard.records = [{ ...GCSE, recordType: 'Imported', placeOfStudy: '', awardDate: '', credits: null,
      grade: '', sourceSection: 'Qualifications', completionStatus: 'Completed' }];
    render(<Plr />);
    const row = within(screen.getByText('Maths').closest('tr')!);
    expect(row.getAllByRole('cell')[0]).toHaveTextContent('GCSE · Imported');
    expect(row.getByText('Qualifications · Completed')).toBeInTheDocument();
    expect(row.getAllByText('—')).toHaveLength(4);
    expect(row.getByRole('button', { name: 'Edit Maths' })).toBeInTheDocument();
    expect(row.getByRole('button', { name: 'Delete Maths' })).toBeInTheDocument();
  });

  it('keeps the edit modal and record intact when an Admin save fails', async () => {
    wizard.admin = true;
    wizard.records = [GCSE];
    wizard.saveIlr.mockRejectedValueOnce(new Error('This PLR record has changed. Reload before editing.'));
    render(<Plr />);
    await userEvent.click(screen.getByRole('button', { name: 'Edit Maths' }));
    await userEvent.click(within(dialog()).getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('This PLR record has changed');
    expect(dialog()).toBeInTheDocument();
    expect(wizard.setSection).not.toHaveBeenCalled();
  });

  it('keeps the confirmation and record intact when an Admin deletion fails', async () => {
    wizard.admin = true;
    wizard.records = [GCSE];
    wizard.saveIlr.mockRejectedValueOnce(new Error('PLR could not be saved.'));
    render(<Plr />);
    await userEvent.click(screen.getByRole('button', { name: 'Delete Maths' }));
    const confirm = screen.getByRole('dialog', { name: 'Delete personal learning record' });
    await userEvent.click(within(confirm).getByRole('button', { name: 'Delete' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('PLR could not be saved.');
    expect(confirm).toBeInTheDocument();
    expect(screen.getByText('Maths')).toBeInTheDocument();
    expect(api.deletePlrEvidence).not.toHaveBeenCalled();
  });

  for (const credits of [null, 0]) {
    it(`preserves ${credits === null ? 'missing' : 'explicit zero'} credits and other blank imported fields while editing`, async () => {
      wizard.admin = true;
      wizard.records = [{ ...GCSE, recordType: 'Imported', placeOfStudy: '', level: '', awardDate: '', grade: '', credits }];
      render(<Plr />);
      await userEvent.click(screen.getByRole('button', { name: 'Edit Maths' }));
      expect(box('Credits')).toHaveValue(credits === null ? '' : '0');
      await userEvent.type(box('Grade'), 'Reviewed');
      await userEvent.click(within(dialog()).getByRole('button', { name: 'Save' }));
      expect(wizard.saveIlr).toHaveBeenCalledWith({ plrRecordChange: expect.objectContaining({ record: expect.objectContaining({
        credits, placeOfStudy: '', level: '', awardDate: '', grade: 'Reviewed',
      }) }) });
    });
  }
});
