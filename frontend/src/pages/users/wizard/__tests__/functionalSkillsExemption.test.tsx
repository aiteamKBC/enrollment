import { useState } from 'react';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { FunctionalSkillsStatus } from '@/api/enrolmentUsers';
import type { EvidenceRecord } from '@/api/evidence';
import { clearAllCachedResources } from '@/api/cachedRequest';
import { FunctionalSkillsExemption } from '../steps/FunctionalSkillsExemption';

const api = vi.hoisted(() => ({
  updateFunctionalSkillsStatus: vi.fn(),
  fetchEvidence: vi.fn<(_kind: string, _id: string, opts: { sectionRef: string }) => Promise<Partial<EvidenceRecord>[]>>(),
  uploadEvidence: vi.fn(),
  getEvidenceDownloadUrl: vi.fn(),
  deleteEvidence: vi.fn(),
}));

vi.mock('@/api/enrolmentUsers', () => ({ updateFunctionalSkillsStatus: api.updateFunctionalSkillsStatus }));
vi.mock('@/api/evidence', () => ({
  fetchEvidence: api.fetchEvidence,
  uploadEvidence: api.uploadEvidence,
  getEvidenceDownloadUrl: api.getEvidenceDownloadUrl,
  deleteEvidence: api.deleteEvidence,
}));

function StaffExemptions({ initialEnglish }: { initialEnglish: FunctionalSkillsStatus }) {
  const [statuses, setStatuses] = useState({ english: initialEnglish, maths: 'NOT_EXEMPT' as FunctionalSkillsStatus });
  return <section aria-label="Functional Skills">
    {(['english', 'maths'] as const).map(subject => (
      <FunctionalSkillsExemption key={subject} subject={subject} kind="apprenticeship" learnerId="20"
        persistedStatus={statuses[subject]} onSaved={(key, status) => setStatuses(current => ({ ...current, [key]: status }))} />
    ))}
  </section>;
}

function renderExemptions(initialEnglish: FunctionalSkillsStatus = 'NOT_EXEMPT') {
  return render(<StaffExemptions initialEnglish={initialEnglish} />);
}

beforeEach(() => {
  clearAllCachedResources();
  api.fetchEvidence.mockResolvedValue([]);
  api.updateFunctionalSkillsStatus.mockResolvedValue({});
});
afterEach(() => { cleanup(); vi.resetAllMocks(); vi.restoreAllMocks(); });

describe('Functional Skills exemptions in the profile wizard', () => {
  it('keeps status changes local until Save changes and restores them with Cancel', async () => {
    renderExemptions();
    const fs = await screen.findByRole('region', { name: 'Functional Skills' });
    await waitFor(() => expect(within(fs).queryByText('Loading evidence…')).not.toBeInTheDocument());
    const statuses = within(fs).getAllByRole('combobox', { name: 'Exemption status' });
    fireEvent.change(statuses[0], { target: { value: 'EXEMPT' } });
    expect(api.updateFunctionalSkillsStatus).not.toHaveBeenCalled();
    expect(within(fs).getByRole('button', { name: 'Save changes' })).toBeInTheDocument();
    fireEvent.click(within(fs).getByRole('button', { name: 'Cancel' }));
    expect(statuses[0]).toHaveValue('NOT_EXEMPT');
    expect(within(fs).queryByRole('button', { name: 'Save changes' })).not.toBeInTheDocument();
  });

  it('uploads draft evidence without automatically saving the selected status', async () => {
    const evidence = { id: 'e6', filename: 'maths-certificate.pdf', contentType: 'application/pdf', sizeBytes: 10, status: 'approved', scanResult: 'clean', sectionRef: 'functional-skills:english', uploadedAt: '2026-11-03T12:00:00Z', trainingPlanDetails: null };
    let englishFetches = 0;
    api.fetchEvidence.mockImplementation(async (_kind, _id, opts) => opts?.sectionRef === 'functional-skills:english' && englishFetches++ > 0 ? [evidence] : []);
    api.uploadEvidence.mockResolvedValue({ id: 'e6', status: 'approved', scanResult: 'clean', filename: evidence.filename, sectionRef: evidence.sectionRef });
    renderExemptions();
    const fs = await screen.findByRole('region', { name: 'Functional Skills' });
    const status = within(fs).getAllByRole('combobox', { name: 'Exemption status' })[0];
    fireEvent.change(status, { target: { value: 'EXEMPT' } });
    const file = new File(['certificate'], evidence.filename, { type: 'application/pdf' });
    fireEvent.change(within(fs).getByLabelText('Add file'), { target: { files: [file] } });
    await waitFor(() => expect(api.uploadEvidence).toHaveBeenCalledWith('apprenticeship', '20', file, 'functional-skills:english'));
    expect(api.updateFunctionalSkillsStatus).not.toHaveBeenCalled();
    expect(await within(fs).findByText(evidence.filename)).toBeInTheDocument();
    expect(within(fs).getByRole('button', { name: 'Save changes' })).toBeEnabled();
  });

  it('preserves the draft and keeps Save changes available when status saving fails', async () => {
    api.updateFunctionalSkillsStatus.mockRejectedValue(new Error('Status service unavailable'));
    renderExemptions('EXEMPT');
    const fs = await screen.findByRole('region', { name: 'Functional Skills' });
    const status = within(fs).getAllByRole('combobox', { name: 'Exemption status' })[0];
    fireEvent.change(status, { target: { value: 'NOT_EXEMPT' } });
    fireEvent.click(within(fs).getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(within(fs).getByText('Status service unavailable')).toBeInTheDocument());
    expect(status).toHaveValue('NOT_EXEMPT');
    expect(within(fs).getByRole('button', { name: 'Save changes' })).toBeInTheDocument();
  });

  it('treats an empty Functional Skills evidence response as an empty state', async () => {
    renderExemptions();
    const fs = await screen.findByRole('region', { name: 'Functional Skills' });
    expect(await within(fs).findAllByText('No evidence uploaded')).toHaveLength(2);
    expect(within(fs).queryByText('Could not load evidence.')).not.toBeInTheDocument();
    expect(within(fs).queryByText('+ Add file')).not.toBeInTheDocument();
  });

  it('loads English and Maths evidence independently', async () => {
    const english = { id: 'e3', filename: 'english.pdf', contentType: 'application/pdf', sizeBytes: 10, status: 'approved', scanResult: 'clean', sectionRef: 'functional-skills:english', uploadedAt: '2026-11-01T12:00:00Z', trainingPlanDetails: null };
    const maths = { id: 'e4', filename: 'maths.pdf', contentType: 'application/pdf', sizeBytes: 10, status: 'approved', scanResult: 'clean', sectionRef: 'functional-skills:maths', uploadedAt: '2026-11-02T12:00:00Z', trainingPlanDetails: null };
    api.fetchEvidence.mockImplementation(async (_kind, _id, opts) => opts?.sectionRef === 'functional-skills:english' ? [english] : [maths]);
    renderExemptions();
    const fs = await screen.findByRole('region', { name: 'Functional Skills' });
    expect(await within(fs).findByText('english.pdf')).toBeInTheDocument();
    expect(await within(fs).findByText('maths.pdf')).toBeInTheDocument();
    expect(api.fetchEvidence).toHaveBeenCalledWith('apprenticeship', '20', { sectionRef: 'functional-skills:english' });
    expect(api.fetchEvidence).toHaveBeenCalledWith('apprenticeship', '20', { sectionRef: 'functional-skills:maths' });
  });

  it('keeps existing evidence visible when a status changes to Not Exempt', async () => {
    const english = { id: 'e5', filename: 'certificate.pdf', contentType: 'application/pdf', sizeBytes: 10, status: 'approved', scanResult: 'clean', sectionRef: 'functional-skills:english', uploadedAt: '2026-11-01T12:00:00Z', trainingPlanDetails: null };
    api.fetchEvidence.mockImplementation(async (_kind, _id, opts) => opts?.sectionRef === 'functional-skills:english' ? [english] : []);
    renderExemptions('EXEMPT');
    const fs = await screen.findByRole('region', { name: 'Functional Skills' });
    await within(fs).findByText('certificate.pdf');
    const statuses = within(fs).getAllByRole('combobox', { name: 'Exemption status' });
    fireEvent.change(statuses[0], { target: { value: 'NOT_EXEMPT' } });
    expect(api.updateFunctionalSkillsStatus).not.toHaveBeenCalled();
    fireEvent.click(within(fs).getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(api.updateFunctionalSkillsStatus).toHaveBeenCalledWith('20', 'english', 'NOT_EXEMPT', []));
    expect(within(fs).getByText('certificate.pdf')).toBeInTheDocument();
    expect(within(fs).getByText('No evidence uploaded')).toBeInTheDocument();
    expect(within(fs).getByText('Status saved.')).toBeInTheDocument();
  });

  it('confirms and refreshes after deleting evidence under Not Exempt', async () => {
    const evidence = { id: 'e1', filename: 'maths.pdf', contentType: 'application/pdf', sizeBytes: 10, status: 'approved', scanResult: 'clean', sectionRef: 'functional-skills:maths', uploadedAt: '2026-11-01T12:00:00Z', trainingPlanDetails: null };
    let deleted = false;
    api.fetchEvidence.mockImplementation(async (_kind, _id, opts) => opts?.sectionRef === 'functional-skills:maths' && !deleted ? [evidence] : []);
    api.deleteEvidence.mockImplementation(async () => { deleted = true; });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderExemptions();
    const fs = await screen.findByRole('region', { name: 'Functional Skills' });
    const del = (await within(fs).findAllByRole('button', { name: 'Delete maths.pdf' }))[0];
    fireEvent.click(del);
    await waitFor(() => expect(api.deleteEvidence).toHaveBeenCalledWith('apprenticeship', '20', 'e1'));
    expect(window.confirm).toHaveBeenCalledWith('Delete maths.pdf?');
    await waitFor(() => expect(within(fs).queryByText('maths.pdf')).not.toBeInTheDocument());
  });

  it('keeps the file visible when evidence deletion fails', async () => {
    const evidence = { id: 'e7', filename: 'keep-me.pdf', contentType: 'application/pdf', sizeBytes: 10, status: 'approved', scanResult: 'clean', sectionRef: 'functional-skills:maths', uploadedAt: '2026-11-01T12:00:00Z', trainingPlanDetails: null };
    api.fetchEvidence.mockImplementation(async (_kind, _id, opts) => opts?.sectionRef === 'functional-skills:maths' ? [evidence] : []);
    api.deleteEvidence.mockRejectedValue(new Error('Delete failed'));
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderExemptions();
    const fs = await screen.findByRole('region', { name: 'Functional Skills' });
    fireEvent.click((await within(fs).findAllByRole('button', { name: 'Delete keep-me.pdf' }))[0]);
    await waitFor(() => expect(within(fs).getByText('Delete failed')).toBeInTheDocument());
    expect(within(fs).getByText('keep-me.pdf')).toBeInTheDocument();
  });

  it('prevents deleting the last required evidence file', async () => {
    const evidence = { id: 'e2', filename: 'english.pdf', contentType: 'application/pdf', sizeBytes: 10, status: 'approved', scanResult: 'clean', sectionRef: 'functional-skills:english', uploadedAt: '2026-11-01T12:00:00Z', trainingPlanDetails: null };
    api.fetchEvidence.mockResolvedValue([evidence]);
    renderExemptions('EXEMPT');
    const fs = await screen.findByRole('region', { name: 'Functional Skills' });
    const del = (await within(fs).findAllByRole('button', { name: 'Delete english.pdf' }))[0];
    fireEvent.click(del);
    expect(api.deleteEvidence).not.toHaveBeenCalled();
    expect(within(fs).getByText(/Change the exemption status/)).toBeInTheDocument();
  });
});
