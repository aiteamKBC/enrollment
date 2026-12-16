/** Current ILR journey: custom answers follow the same finalisation as built-ins. */
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthContext, type RbacContextValue } from '@/hooks/useAuth.helpers';
import { ToastProvider } from '@/hooks/useToast';
import { AppIcon } from '@/components/feature/AppIcon';
import { WizardProvider } from '../WizardContext';
import { useWizard } from '../WizardContext.helpers';
import { WizardShell } from '../WizardShell';
import { defaultLayout } from '../layout/resolve';
import { signatureDeclaration } from '../signatureDeclaration';
import type { LayoutItem } from '../layout/types';
import type { EnrolmentBoard, IlrLearnerDetails, PersonalDetails } from '../../types';

const api = vi.hoisted(() => ({ read: vi.fn(), write: vi.fn(), record: vi.fn(), files: vi.fn() }));
vi.mock('@/api/extendedIlr', () => ({ fetchExtendedIlr: api.read, peekExtendedIlr: () => undefined, saveExtendedIlr: api.write }));
vi.mock('@/api/ilrLearnerRecord', () => ({ fetchIlrLearnerRecord: api.record }));
vi.mock('@/api/curriculum', () => ({ fetchKsbProfile: vi.fn(async () => ({ results: [] })), peekKsbProfile: () => undefined }));
vi.mock('@/api/enrolmentDocuments', () => ({ uploadEnrolmentDocument: vi.fn() }));
vi.mock('@/api/wizardLayout', async (original) => ({ ...await original<typeof import('@/api/wizardLayout')>(), fetchCustomUploads: api.files }));

const STAMP = '2026-12-15T12:00:00Z';
const PERSONAL: PersonalDetails = {
  firstName: 'Fictional', lastName: 'Learner', title: 'Ms', dob: '1991-06-12', email: 'learner@example.test',
  phone: '07123456789', country: 'United Kingdom', currentPostcode: 'CT1 1AA',
  address: '1 Example Street, Canterbury', sex: 'Female', addressLine1: '1 Example Street', addressLine3: 'Canterbury',
  signature: 'data:image/png;base64,AAAA', signatureDeclaration: { text: signatureDeclaration(), confirmedAt: STAMP },
};
const DETAILS: IlrLearnerDetails = {
  yearsAtAddress: 3, sinceBirth: false, postcodePriorToEnrolment: 'CT1 1AA', niNumber: 'AB123456C', niApplied: null,
  legalSex: 'Female', pronouns: '', ethnicity: 'Irish',
  longTermDisability: false, highestQualification: 'Full level 3', employmentStatus: 'In paid employment',
  employmentStartDate: '2024-01-15', jobTitle: 'Analyst', selfEmployed: false, fullTimeEducation: false,
  workingHoursPerWeek: '37.5', stateBenefits: 'None',
};
const BOARD = { user: { id: '20', name: 'Fictional Learner' },
  contact: { email: PERSONAL.email, phone: PERSONAL.phone, dob: PERSONAL.dob },
  programme: { name: 'Test Programme', onboardingStatus: 'In progress' } } as EnrolmentBoard;
const ITEMS: LayoutItem[] = [
  { key: 'note', label: 'Custom note', type: 'single_line' },
  { key: 'long-note', label: 'Custom explanation', type: 'multi_line' },
  { key: 'count', label: 'Custom count', type: 'number' },
  { key: 'choice', label: 'Custom choice', type: 'dropdown', options: ['One', 'Two'] },
  { key: 'radio', label: 'Custom radio', type: 'radio', options: ['Radio one', 'Radio two'] },
  { key: 'checkbox', label: 'Custom checkbox', type: 'checkbox', options: ['Check one', 'Check two'] },
  { key: 'file', label: 'Custom document', type: 'upload' },
].map(item => ({ ...item, builtin: false, hidden: false, required: false } as LayoutItem));
const ANSWERS = { note: 'Current corrected answer', 'long-note': 'Explanation', count: '2', choice: 'One',
  radio: 'Radio one', checkbox: ['Check one'], file: [] };
let controls: ReturnType<typeof useWizard>;
let finalised: string;
function Probe() { controls = useWizard(); return null; }
function renderIlr(admin = false) {
  const layout = defaultLayout();
  layout.steps = layout.steps.filter(step => ['introduction', 'before-you-begin', 'ilr-details', 'ilr'].includes(step.slug));
  layout.steps.find(step => step.slug === 'ilr-details')!.items.push(...ITEMS);
  const navigate = vi.fn();
  render(<AuthContext.Provider value={{ auth: { account: { role: admin ? 'admin' : 'learner' } }, isAdmin: admin } as unknown as RbacContextValue}>
    <ToastProvider><WizardProvider userId="20" board={BOARD} layout={layout} readOnlyLearnerSteps={admin}>
      <WizardShell currentIndex={2} mode={admin ? 'staff' : 'learner'} onNavigateStep={navigate} onFinish={vi.fn()} />
      <Probe />
    </WizardProvider></ToastProvider>
  </AuthContext.Provider>);
  return navigate;
}
function customControls() {
  return ITEMS.map(item => {
    const field = document.querySelector<HTMLElement>(item.type === 'upload'
      ? 'input[type="file"]' : item.type === 'radio' ? 'input[name="radio"]'
      : item.type === 'checkbox' ? 'input[name="checkbox-Check one"]' : `[aria-label="${item.label}"]`);
    // Text controls use label-for rather than aria-label.
    return field ?? screen.getByLabelText(item.label!);
  });
}
beforeEach(() => {
  vi.clearAllMocks(); vi.stubGlobal('AppIcon', AppIcon); finalised = '';
  const policy = { version: 1, fields: {} };
  api.read.mockImplementation(async () => ({ answers: null, draft: { personalDetails: { ...PERSONAL }, ilrDetails: { ...DETAILS },
    custom: structuredClone(ANSWERS), completedContentSteps: { introduction: true, 'before-you-begin': true } },
    meta: { updatedAt: 'current', ilrFinalisedAt: finalised, ilrFieldPolicy: policy } }));
  api.record.mockResolvedValue({ givenNames: PERSONAL.firstName, familyName: PERSONAL.lastName, title: PERSONAL.title,
    email: PERSONAL.email, telephone: PERSONAL.phone, dateOfBirth: PERSONAL.dob, country: PERSONAL.country,
    addressLine1: PERSONAL.addressLine1, addressLine3: PERSONAL.addressLine3, currentPostcode: PERSONAL.currentPostcode,
    ilrFieldPolicy: policy });
  api.files.mockResolvedValue([]);
  api.write.mockResolvedValue({ meta: { updatedAt: 'saved', ilrFinalisedAt: STAMP, ilrFieldPolicy: policy } });
});

describe('current custom ILR answers', () => {
  it('keeps every answer control editable until a successful save, then permanently locks it', async () => {
    const navigate = renderIlr();
    await screen.findByLabelText('Custom note', {}, { timeout: 5000 });
    await waitFor(() => expect(controls.ready).toBe(true));
    await waitFor(() => customControls().forEach(field => expect(field).toBeEnabled()));
    await userEvent.clear(screen.getByLabelText('Custom note'));
    await userEvent.type(screen.getByLabelText('Custom note'), 'Learner answer');
    api.write.mockRejectedValueOnce(new Error('Synthetic failed save'));
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => expect(api.write).toHaveBeenCalledTimes(1));
    expect(navigate).not.toHaveBeenCalled();
    customControls().forEach(field => expect(field).toBeEnabled());
    expect(controls.ilrFinalisedAt).toBe('');
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(3));
    customControls().forEach(field => expect(field).toBeDisabled());
    await act(async () => controls.setCustom('note', 'Forbidden subsequent edit'));
    expect(controls.draft.custom.note).toBe('Learner answer');
    expect(controls.ilrFinalisedAt).toBe(STAMP);
  });

  it('shows Admin-corrected answers to the signed learner and permits Next without changing signing evidence', async () => {
    finalised = STAMP;
    const navigate = renderIlr();
    expect(await screen.findByLabelText('Custom note', {}, { timeout: 5000 })).toHaveValue('Current corrected answer');
    await waitFor(() => expect(controls.ready).toBe(true));
    customControls().forEach(field => expect(field).toBeDisabled());
    await act(async () => {
      controls.setCustom('note', 'Forbidden');
      controls.setSection('ilrDetails', { ...DETAILS, jobTitle: 'Forbidden' });
    });
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(3));
    expect(controls.draft.custom.note).toBe('Current corrected answer');
    expect(controls.draft.ilrDetails.jobTitle).toBe('Analyst');
    expect(controls.draft.personalDetails.signature).toBe(PERSONAL.signature);
    expect(controls.draft.personalDetails.signatureDeclaration).toEqual(PERSONAL.signatureDeclaration);
    expect(controls.ilrFinalisedAt).toBe(STAMP);
    expect(within(screen.getByRole('tab', { name: 'ILR' })).getByText('Complete')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Re-sign' })).not.toBeInTheDocument();
    expect(api.write).not.toHaveBeenCalled();
  });

  it('allows an authenticated Admin to correct a completed custom answer without replacing the original signature', async () => {
    finalised = STAMP; renderIlr(true);
    const input = await screen.findByLabelText('Custom note', {}, { timeout: 5000 });
    await waitFor(() => expect(controls.ready).toBe(true));
    expect(input).toBeEnabled();
    await userEvent.clear(input); await userEvent.type(input, 'Admin correction');
    await act(async () => controls.saveIlr());
    expect(api.write).toHaveBeenCalledWith('apprenticeship', '20', undefined,
      expect.objectContaining({ custom: expect.objectContaining({ note: 'Admin correction' }) }), expect.anything());
    expect(controls.draft.personalDetails.signature).toBe(PERSONAL.signature);
    expect(controls.ilrFinalisedAt).toBe(STAMP);
  });
});
