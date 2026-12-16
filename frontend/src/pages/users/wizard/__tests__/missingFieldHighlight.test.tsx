/** Validation is exercised in the actual ILR step, never the retired Personal Details step. */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { WizardProvider } from '../WizardContext';
import { WizardShell } from '../WizardShell';
import { defaultLayout } from '../layout/resolve';
import { ToastProvider } from '@/hooks/useToast';
import { AuthContext, type RbacContextValue } from '@/hooks/useAuth.helpers';
import { AppIcon } from '@/components/feature/AppIcon';
import type { EnrolmentBoard } from '../../types';
import type { IlrFieldPolicy } from '@/api/ilrLearnerRecord';
import { requiredMessage } from '../stepErrors.helpers';

const api = vi.hoisted(() => ({ read: vi.fn(), write: vi.fn(), record: vi.fn() }));
vi.mock('@/api/extendedIlr', () => ({ fetchExtendedIlr: api.read, peekExtendedIlr: () => undefined, saveExtendedIlr: api.write }));
vi.mock('@/api/ilrLearnerRecord', () => ({ fetchIlrLearnerRecord: api.record }));
vi.mock('@/api/enrolmentDocuments', () => ({ uploadEnrolmentDocument: vi.fn() }));
vi.mock('@/api/curriculum', () => ({ fetchKsbProfile: vi.fn(async () => ({ results: [] })), peekKsbProfile: () => undefined }));

const RECORD = { givenNames: 'Test', familyName: 'Learner', title: '', email: 'learner@example.test',
  telephone: '07123456789', dateOfBirth: '1991-06-12', country: 'United Kingdom',
  addressLine1: '1 High Street', addressLine2: '', addressLine3: 'Canterbury', addressLine4: '',
  currentPostcode: 'CT1 1AA', legalSex: '', nationalInsuranceNumber: '' };
const BOARD = { user: { id: '20', name: 'Test Learner' }, contact: { email: RECORD.email, phone: RECORD.telephone, dob: RECORD.dateOfBirth },
  programme: { name: 'Test Programme', onboardingStatus: 'In progress' } } as EnrolmentBoard;
const PERSONAL = { firstName: 'Test', lastName: 'Learner', title: '', dob: RECORD.dateOfBirth,
  email: RECORD.email, phone: RECORD.telephone, country: RECORD.country, currentPostcode: RECORD.currentPostcode,
  addressLine1: RECORD.addressLine1, addressLine2: '', addressLine3: RECORD.addressLine3, addressLine4: '' };
let policy: IlrFieldPolicy;
let personal: typeof PERSONAL;
let details: Record<string, unknown>;

function renderIlr(mode: 'learner' | 'staff' = 'learner') {
  const onNavigateStep = vi.fn();
  const layout = defaultLayout();
  layout.steps = layout.steps.filter(step => ['introduction', 'before-you-begin', 'personal-details', 'ilr-details', 'ilr'].includes(step.slug));
  // Even an old published version explicitly exposing this step cannot restore it.
  layout.steps.find(step => step.slug === 'personal-details')!.hidden = false;
  render(<AuthContext.Provider value={{ auth: { account: { role: mode === 'staff' ? 'admin' : 'learner' } }, isAdmin: mode === 'staff' } as unknown as RbacContextValue}>
    <ToastProvider><WizardProvider userId="20" board={BOARD} layout={layout} readOnlyLearnerSteps={mode === 'staff'}>
      <WizardShell currentIndex={2} mode={mode} onNavigateStep={onNavigateStep} onFinish={vi.fn()} />
    </WizardProvider></ToastProvider>
  </AuthContext.Provider>);
  return onNavigateStep;
}
const box = (name: string) => screen.findByLabelText(name, {}, { timeout: 5000 });
async function next() {
  await waitFor(() => expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled(), { timeout: 5000 });
  await userEvent.click(screen.getByRole('button', { name: 'Next' }));
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal('AppIcon', AppIcon);
  policy = { version: 1, fields: Object.fromEntries(['firstName','lastName','dob','email','phone','country','currentPostcode','addressLine1','addressLine3']
    .map(name => [`personalDetails.${name}`, { source: 'eligibility' as const, readOnly: true }])) };
  personal = { ...PERSONAL }; details = {};
  api.read.mockImplementation(async () => ({ answers: null, draft: { personalDetails: personal, ilrDetails: details,
    completedContentSteps: { introduction: true, 'before-you-begin': true } }, meta: { updatedAt: '', ilrFieldPolicy: policy } }));
  api.record.mockImplementation(async () => ({ ...RECORD, telephone: personal.phone, ilrFieldPolicy: policy }));
  api.write.mockResolvedValue({ meta: { updatedAt: 'saved', ilrFieldPolicy: policy } });
});

describe('actual learner ILR validation', () => {
  it('does not show validation errors before Next and never exposes the retired step', async () => {
    renderIlr();
    expect(await box('Title')).not.toHaveAttribute('aria-invalid');
    expect(screen.queryByRole('tab', { name: 'Personal Details' })).not.toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'ILR' })).toBeInTheDocument();
  });

  it('allows a missing first-time Title while protecting prefilled identity', async () => {
    const navigate = renderIlr();
    await waitFor(() => expect(screen.getByLabelText('Title')).toBeEnabled());
    expect(await box('Current address line 1')).toHaveAttribute('readonly');
    await next();
    expect(await box('Title')).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByText('Please sign here.')).toBeInTheDocument();
    expect(navigate).not.toHaveBeenCalled();
    expect(api.write).not.toHaveBeenCalled();
  });

  it('scrolls to and focuses the first editable invalid answer after Next', async () => {
    const scroll = vi.fn(); HTMLElement.prototype.scrollIntoView = scroll;
    renderIlr(); await box('Title'); await next();
    const first = document.querySelector<HTMLElement>('[aria-invalid="true"]')!;
    await waitFor(() => expect(first).toHaveFocus());
    expect(scroll).toHaveBeenCalledWith({ block: 'center', behavior: 'smooth' });
  });

  it('does not let typing overwrite an Eligibility-prefilled address', async () => {
    renderIlr(); const address = await box('Current address line 1');
    await userEvent.type(address, 'replacement');
    expect(address).toHaveValue('1 High Street');
    expect(address).not.toHaveAttribute('aria-invalid');
  });

  it('clears missing-field feedback when a permitted first-time answer is completed', async () => {
    renderIlr(); await box('Title'); await next();
    await userEvent.selectOptions(await box('Title'), 'Ms');
    expect(await box('Title')).not.toHaveAttribute('aria-invalid');
    expect(screen.getByText('Please sign here.')).toBeInTheDocument();
  });

  it('validates an editable missing telephone and permits correcting it before signing', async () => {
    personal.phone = ''; delete policy.fields['personalDetails.phone'];
    renderIlr(); const phone = await box('Telephone number');
    await waitFor(() => expect(phone).not.toHaveAttribute('readonly'));
    await userEvent.type(phone, 'w'); await next();
    expect(phone).toHaveAttribute('aria-invalid', 'true');
    await userEvent.clear(phone); await userEvent.type(phone, '07123456789');
    expect(phone).not.toHaveAttribute('aria-invalid');
    await userEvent.clear(phone); await userEvent.type(phone, '07987654321');
    expect(phone).toHaveValue('07987654321');
  });

  it('requires a missing identity answer in ILR and keeps it editable before finalisation', async () => {
    personal.lastName = ''; delete policy.fields['personalDetails.lastName'];
    const navigate = renderIlr(); const familyName = await box('Family name');
    await waitFor(() => expect(familyName).not.toHaveAttribute('readonly'));
    await next();
    expect(familyName).toHaveAttribute('aria-invalid', 'true');
    expect(navigate).not.toHaveBeenCalled();
    await userEvent.type(familyName, 'New surname');
    expect(familyName).not.toHaveAttribute('aria-invalid');
    await userEvent.clear(familyName); await userEvent.type(familyName, 'Corrected surname');
    expect(familyName).toHaveValue('Corrected surname');
  });

  it('protects prefilled employment and education without disabling missing follow-up answers', async () => {
    details = { employmentStatus: 'In paid employment', employmentStartDate: '2026-01-01', jobTitle: 'Analyst', fullTimeEducation: false };
    for (const name of Object.keys(details)) policy.fields[`ilrDetails.${name}`] = { source: 'eligibility', readOnly: true };
    renderIlr();
    expect(await box('Status')).toBeDisabled();
    expect(await box('Job title')).toHaveAttribute('readonly');
    expect(await box('Start date with Employer')).toBeDisabled();
    const education = screen.getByRole('group', { name: /full-time education/i });
    expect(education.querySelector('input')).toBeDisabled();
    expect(screen.getByRole('group', { name: /self employed/i }).querySelector('input')).toBeEnabled();
  });

  it('does not apply learner navigation gating to an authorised Admin review', async () => {
    const navigate = renderIlr('staff'); await box('Title'); await next();
    expect(navigate).toHaveBeenCalledWith(3);
  });
});

describe('requiredMessage', () => {
  it('names the field and preserves question-specific prompts', () => {
    expect(requiredMessage('Line Manager name', 'enter')).toBe('Please enter line manager name.');
    expect(requiredMessage('ULN', 'enter')).toBe('Please enter ULN.');
    expect(requiredMessage('Please state your nationality', 'select')).toBe('Please select an option.');
    expect(requiredMessage('Do you have any caring responsibilities?', 'enter')).toBe('Please answer this question.');
  });
});
