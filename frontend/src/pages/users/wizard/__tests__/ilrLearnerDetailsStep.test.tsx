/**
 * ILR Learner Details: record values shown read-only, the ILR questions the
 * record cannot answer, and what the step requires before the learner moves on.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AppIcon } from '@/components/feature/AppIcon';
import type { IlrLearnerDetails as Details, WizardDraft } from '../../types';
import { WIZARD_STEPS } from '../../types';
import { ilrDetailsMissing, missingForStep, maxReachableStep } from '../validation';
import { DEFAULT_LAYOUT } from '../layout/resolve';
import { signatureDeclaration } from '../signatureDeclaration';
import { HEALTH_CONDITIONS } from '../ilrHealthOptions';
import { StepErrorsContext } from '../stepErrors.helpers';
import { clearAllCachedResources } from '@/api/cachedRequest';

const RECORD = {
  familyName: 'Learner', givenNames: 'Test', dateOfBirth: '1991-06-12', currentPostcode: 'BR8 7EU',
  addressLine1: '1 Waterton', addressLine2: '', addressLine3: 'Swanley', addressLine4: 'Kent',
  telephone: '01002331985', email: 'learner@example.test', nationalInsuranceNumber: '', legalSex: '',
};
const fetchIlrLearnerRecord = vi.fn();
vi.mock('@/api/ilrLearnerRecord', () => ({ fetchIlrLearnerRecord: (...a: unknown[]) => fetchIlrLearnerRecord(...a) }));
const authState = vi.hoisted(() => ({ role: 'learner', isAdmin: false }));
vi.mock('@/hooks/useAuth.helpers', () => ({ useAuth: () => ({ auth: { account: { role: authState.role } }, isAdmin: authState.isAdmin }) }));

const BLANK: Details = {
  yearsAtAddress: null, sinceBirth: null, postcodePriorToEnrolment: '', niNumber: '', niApplied: null,
  legalSex: '', pronouns: '', ethnicity: '', longTermDisability: null, highestQualification: '',
  employmentStatus: '', fullTimeEducation: null, stateBenefits: '', signature: null, signatureDate: '',
};
/** Every required answer the learner gives, except the signature. */
const ANSWERED: Details = {
  ...BLANK, yearsAtAddress: 3, pronouns: 'she/her', postcodePriorToEnrolment: 'BR8 7EU', niNumber: 'AB 12 34 56 C', legalSex: 'Female', ethnicity: 'Irish',
  longTermDisability: false, highestQualification: 'Full level 3', employmentStatus: 'In paid employment',
  employmentStartDate: '2024-01-15', jobTitle: 'Marketing Assistant', selfEmployed: false,
  fullTimeEducation: false, workingHoursPerWeek: '37.5', stateBenefits: 'None',
};
const wizard = vi.hoisted(() => ({
  details: {} as Record<string, unknown>,
  personalSignature: undefined as string | undefined,
  title: undefined as string | undefined,
  dob: '1991-06-12',
  commercial: false,
  finalisedAt: undefined as string | undefined,
  setSection: vi.fn(),
}));
const ilrFieldPolicy = { version: 1, fields: Object.fromEntries(['firstName', 'lastName', 'dob', 'email', 'phone', 'country', 'currentPostcode', 'addressLine1', 'addressLine2', 'addressLine3', 'addressLine4'].map(key => [`personalDetails.${key}`, { source: 'eligibility', readOnly: true }])) };
const verifyIlr = vi.hoisted(() => vi.fn());
vi.mock('@/api/extendedIlr', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/extendedIlr')>(),
  fetchExtendedIlr: verifyIlr,
}));
vi.mock("../WizardContext.helpers", async (importOriginal) => ({
  ...(await importOriginal<typeof import('../WizardContext')>()),
  useWizard: () => ({
    userId: '41',
    isCommercial: wizard.commercial,
    draft: { ilrDetails: wizard.details, personalDetails: { signature: wizard.personalSignature, title: wizard.title, dob: wizard.dob } },
    setSection: wizard.setSection,
    board: { contact: { savedSignature: undefined } },
    ilrFinalisedAt: wizard.finalisedAt,
    ilrFieldPolicy,
    readOnly: false,
  }),
}));

import IlrLearnerDetails from '../steps/IlrLearnerDetails';
import { ageFromDob } from "../WizardContext.helpers";

beforeEach(() => {
  clearAllCachedResources();
  vi.clearAllMocks();
  vi.stubGlobal('AppIcon', AppIcon);
  wizard.details = { ...BLANK };
  wizard.personalSignature = undefined;
  wizard.title = undefined;
  wizard.dob = '1991-06-12';
  wizard.commercial = false;
  wizard.finalisedAt = undefined;
  authState.role = 'learner';
  authState.isAdmin = false;
  fetchIlrLearnerRecord.mockResolvedValue(RECORD);
  verifyIlr.mockResolvedValue({ meta: { ilrFieldPolicy } });
});

describe('ILR Learner Details step', () => {
  it('shows coded employment options without changing their saved values or exposing admin dates to learners', async () => {
    wizard.details = { ...ANSWERED, dateLevelAppliesFrom: '2026-09-01', dateStatusApplies: '2026-09-02' };
    render(<IlrLearnerDetails />);
    const select = await screen.findByDisplayValue('10 - In paid employment');
    expect(Array.from(select.querySelectorAll('option')).map(option => [option.value, option.textContent])).toContainEqual([
      'In paid employment', '10 - In paid employment',
    ]);
    expect(screen.queryByText('Date Level Applies From')).not.toBeInTheDocument();
    expect(screen.queryByText('Date Status Applies')).not.toBeInTheDocument();
  });
  it('shows separate saved admin effective dates next to the existing fields', async () => {
    authState.role = 'admin';
    authState.isAdmin = true;
    wizard.details = { ...ANSWERED, dateLevelAppliesFrom: '2026-09-01', dateStatusApplies: '2026-09-02' };
    render(<IlrLearnerDetails />);
    expect(await screen.findByText('Date Level Applies From')).toBeInTheDocument();
    expect(screen.getByText('Date Status Applies')).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Date Level Applies From' })).toHaveValue('01/09/2026');
    expect(screen.getByRole('combobox', { name: 'Date Status Applies' })).toHaveValue('02/09/2026');
    expect(screen.getByRole('combobox', { name: 'Start date with Employer' })).toHaveValue('15/01/2024');
  });
  it('keeps staff-owned identity read-only while preserving the original learner signature', async () => {
    wizard.title = 'Ms';
    wizard.personalSignature = 'data:image/png;base64,AAAA';
    wizard.details = { ...ANSWERED };
    wizard.finalisedAt = '2026-11-04T12:00:00Z';
    render(<IlrLearnerDetails />);
    expect(await screen.findByText(/can no longer make changes/i)).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: /^Title/ })).toBeDisabled();
    expect(screen.getAllByDisplayValue('BR8 7EU')[0]).toHaveAttribute('readonly');
    expect(screen.getByRole('spinbutton', { name: 'Years at this address' })).toBeDisabled();
    expect(screen.getByRole('spinbutton', { name: 'Working hours per week' })).toHaveAttribute('readonly');
    expect(screen.getByRole('textbox', { name: /pronouns/i })).toHaveAttribute('readonly');
    expect(screen.getByRole('combobox', { name: 'Ethnicity' })).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Re-sign' })).not.toBeInTheDocument();
    expect(wizard.setSection).not.toHaveBeenCalled();
  });
  it('offers the existing Title choices and saves through the existing personal-details contract', async () => {
    authState.role = 'admin'; authState.isAdmin = true;
    wizard.title = '';
    render(<IlrLearnerDetails />);
    const select = await screen.findByRole('combobox', { name: /^Title/ });
    await userEvent.selectOptions(select, 'Ms');
    expect(wizard.setSection).toHaveBeenLastCalledWith('personalDetails', expect.objectContaining({ title: 'Ms' }));
    expect(Array.from(select.querySelectorAll('option')).map(option => option.value)).toEqual(['', 'Mr', 'Mrs', 'Miss', 'Ms', 'Mx', 'Dr', 'Prof']);
  });
  it('shows address placeholders and stars only on lines 1 and 3', async () => {
    authState.role = 'admin'; authState.isAdmin = true;
    fetchIlrLearnerRecord.mockResolvedValue({ ...RECORD, addressLine1: '', addressLine2: '', addressLine3: '', addressLine4: '' });
    render(<IlrLearnerDetails />);
    for (const placeholder of ['Street Address', 'Address Line 2', 'Town or City', 'County']) {
      expect(await screen.findByPlaceholderText(placeholder)).toHaveValue('');
      expect(screen.getByPlaceholderText(placeholder)).toHaveClass('text-foreground-900');
    }
    for (const [label, required] of [['Current address line 1', true], ['Current address line 2', false],
      ['Current address line 3', true], ['Current address line 4', false]] as const) {
      expect(Boolean(screen.getByText(label).querySelector('span.text-red-500'))).toBe(required);
    }
    fireEvent.change(screen.getByPlaceholderText('Town or City'), { target: { value: 'Canterbury' } });
    expect(wizard.setSection).toHaveBeenLastCalledWith('personalDetails', expect.objectContaining({ addressLine3: 'Canterbury' }));
  });
  it('highlights a missing Town or City answer at its own input', async () => {
    authState.role = 'admin'; authState.isAdmin = true;
    fetchIlrLearnerRecord.mockResolvedValue({ ...RECORD, addressLine3: '' });
    render(<StepErrorsContext.Provider value={{ show: true, missing: ['Address line 3'] }}>
      <IlrLearnerDetails />
    </StepErrorsContext.Provider>);
    const town = await screen.findByPlaceholderText('Town or City');
    expect(town).toHaveAttribute('aria-invalid', 'true');
    expect(town).toHaveClass('!border-red-500');
    expect(screen.getByText('Please enter current address line 3.')).toBeInTheDocument();
  });
  it('retains a historical Title outside the current list', async () => {
    authState.role = 'admin'; authState.isAdmin = true;
    wizard.title = 'Reverend';
    render(<IlrLearnerDetails />);
    expect(await screen.findByRole('combobox', { name: /^Title/ })).toHaveValue('Reverend');
  });
  it('protects all staff-owned identity and residential fields before signing', async () => {
    render(<IlrLearnerDetails />);

    expect(fetchIlrLearnerRecord).toHaveBeenCalledWith('apprenticeship', '41');
    expect(await screen.findByDisplayValue('1 Waterton')).toHaveAttribute('readonly');
    expect(screen.getByDisplayValue('12/06/1991')).toBeDisabled();
    expect(screen.getByDisplayValue('learner@example.test')).toHaveAttribute('readonly');
    expect(screen.getByDisplayValue('Swanley')).toHaveAttribute('readonly');
  });

  it('allows an administrator to enter a missing date of birth', async () => {
    authState.role = 'admin'; authState.isAdmin = true;
    wizard.dob = '';
    fetchIlrLearnerRecord.mockResolvedValue({ ...RECORD, dateOfBirth: '' });
    render(<IlrLearnerDetails />);
    const input = await screen.findByRole('combobox', { name: /Date of birth/ });
    expect(input).not.toBeDisabled();
    expect(input).toBeRequired();
    fireEvent.change(input, { target: { value: '12/06/1991' } });
    fireEvent.blur(input);
    await waitFor(() => expect(wizard.setSection).toHaveBeenCalledWith('personalDetails', expect.objectContaining({
      dob: '1991-06-12', age: ageFromDob('1991-06-12'),
    })));
  });

  it('keeps a missing date of birth locked for a signed learner pending administrator correction', async () => {
    wizard.dob = '';
    wizard.finalisedAt = '2026-11-04T12:00:00Z';
    fetchIlrLearnerRecord.mockResolvedValue({ ...RECORD, dateOfBirth: '' });
    render(<IlrLearnerDetails />);
    expect(await screen.findByRole('combobox', { name: /Date of birth/ })).toBeDisabled();
  });

  it('keeps a missing commercial telephone number staff-managed', async () => {
    wizard.commercial = true;
    fetchIlrLearnerRecord.mockResolvedValue({ ...RECORD, telephone: '' });
    render(<IlrLearnerDetails />);
    await screen.findByDisplayValue('Learner');
    const telephone = screen.getByText('Telephone number').parentElement?.querySelector('input');
    expect(telephone).toBeTruthy();
    expect(telephone).toHaveAttribute('readonly');
  });

  it('shows server-provided identity without autosaving defaults on opening', async () => {
    render(<IlrLearnerDetails />);
    expect(await screen.findByDisplayValue('BR8 7EU')).toHaveAttribute('readonly');
    expect(wizard.setSection).not.toHaveBeenCalled();
  });

  it('does not offer an old prior postcode for editing', async () => {
    wizard.details = { ...BLANK, postcodePriorToEnrolment: 'CT1 1AA' };
    render(<IlrLearnerDetails />);
    await screen.findByDisplayValue('1 Waterton');
    expect(screen.queryByDisplayValue('CT1 1AA')).not.toBeInTheDocument();
    expect(wizard.setSection).not.toHaveBeenCalled();
  });

  it('shows NI application guidance without offering a confirmation alternative', async () => {
    render(<IlrLearnerDetails />);
    await screen.findByDisplayValue('1 Waterton');
    expect(screen.getByText(/apply for one by phoning/i)).toBeInTheDocument();
    expect(screen.queryByRole('checkbox', { name: /confirm that you have done so/i })).not.toBeInTheDocument();
    cleanup();
    wizard.details = { ...ANSWERED };
    render(<IlrLearnerDetails />);
    await screen.findByDisplayValue('1 Waterton');
    expect(screen.queryByText(/apply for one by phoning/i)).not.toBeInTheDocument();
  });

  it('shows a short NI validation message without an example', async () => {
    wizard.details = { ...ANSWERED, niNumber: 'QQ123456C' };
    render(<IlrLearnerDetails />);
    await screen.findByDisplayValue('1 Waterton');
    expect(screen.getByText('Enter a valid National Insurance number')).toBeInTheDocument();
    expect(screen.queryByText(/for example AB 12 34 56 C/i)).not.toBeInTheDocument();
  });

  it('fills the years with the learner’s age when they have lived there since birth', async () => {
    render(<IlrLearnerDetails />);
    await screen.findByDisplayValue('1 Waterton');

    await userEvent.click(screen.getByRole('checkbox', { name: /since birth/i }));

    expect(wizard.setSection).toHaveBeenLastCalledWith('ilrDetails', expect.objectContaining({
      sinceBirth: true, yearsAtAddress: ageFromDob('1991-06-12'),
    }));
  });

  it('shows the worked-out age locked and greyed while Since birth is ticked', async () => {
    const age = ageFromDob('1991-06-12')!;
    wizard.details = { ...BLANK, sinceBirth: true, yearsAtAddress: age, postcodePriorToEnrolment: 'BR8 7EU' };
    render(<IlrLearnerDetails />);
    await screen.findByDisplayValue('1 Waterton');

    const years = screen.getByRole('spinbutton', { name: /years at this address/i });
    expect(years).toBeDisabled();
    expect(years).toHaveValue(age);
    expect(years.className).toContain('disabled:!bg-background-200');
    // Already in step with the age, so nothing needs writing.
    expect(wizard.setSection).not.toHaveBeenCalled();
  });

  it('shows only the retained mark and does not silently repurpose a historical signature', async () => {
    wizard.personalSignature = 'data:image/png;base64,PERSONAL';
    wizard.details = { ...ANSWERED };
    render(<IlrLearnerDetails />);
    await screen.findByDisplayValue('1 Waterton');

    expect(wizard.setSection).not.toHaveBeenCalled();
    expect(screen.getAllByRole('img', { name: 'Your signature' })).toHaveLength(1);
    expect(screen.queryByText('Learner signature')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /confirm signature for this declaration/i })).toBeInTheDocument();
  });

  it('records combined consent only when the learner explicitly confirms, without copying to the retired field', async () => {
    wizard.personalSignature = 'data:image/png;base64,PERSONAL';
    wizard.details = { ...ANSWERED };
    render(<IlrLearnerDetails />);
    await screen.findByDisplayValue('1 Waterton');

    await userEvent.click(screen.getByRole('button', { name: /confirm signature for this declaration/i }));

    expect(wizard.setSection).toHaveBeenCalledWith('personalDetails', expect.objectContaining({
      signature: 'data:image/png;base64,PERSONAL',
      signatureDeclaration: { text: signatureDeclaration(), confirmedAt: expect.any(String) },
    }));
  });

  it('keeps question completion validation independent of the single signature', async () => {
    wizard.personalSignature = 'data:image/png;base64,PERSONAL';
    wizard.details = { ...ANSWERED, ethnicity: '', fullTimeEducation: null };
    render(<IlrLearnerDetails />);
    await screen.findByDisplayValue('1 Waterton');

    const draft = { ilrDetails: wizard.details, personalDetails: { firstName: 'Test', lastName: 'Learner', email: 'learner@example.test', title: 'Ms', dob: wizard.dob, currentPostcode: 'BR8 7EU',
      country: 'United Kingdom', addressLine1: '1 Waterton', addressLine3: 'Swanley', phone: '07123456789', signature: wizard.personalSignature } } as unknown as WizardDraft;
    const missing = missingForStep(WIZARD_STEPS.findIndex(step => step.slug === 'ilr-details'), draft);
    expect(missing).toEqual(['Ethnicity', 'Full-time education or training', 'Your signature']);
    expect(wizard.setSection).not.toHaveBeenCalled();
  });

  it('requires all visible learner questions before the signature', async () => {
    wizard.personalSignature = 'data:image/png;base64,PERSONAL';
    wizard.details = { ...ANSWERED, pronouns: '', yearsAtAddress: null, sinceBirth: null };
    render(<IlrLearnerDetails />);
    await screen.findByDisplayValue('1 Waterton');

    const draft = { ilrDetails: wizard.details, personalDetails: { dob: wizard.dob, currentPostcode: 'BR8 7EU' } } as unknown as WizardDraft;
    expect(missingForStep(WIZARD_STEPS.findIndex(step => step.slug === 'ilr-details'), draft)).toContain('How long have you been at this address (years)?');
    expect(missingForStep(WIZARD_STEPS.findIndex(step => step.slug === 'ilr-details'), draft)).not.toContain('What pronouns do you use?');
  });

  it('still offers the drawing pad when no signature is saved', async () => {
    wizard.details = { ...ANSWERED };
    render(<IlrLearnerDetails />);
    await screen.findByDisplayValue('1 Waterton');

    expect(screen.getAllByRole('button', { name: /^click to sign$/i })).toHaveLength(1);
    expect(screen.queryByRole('button', { name: /saved signature/i })).not.toBeInTheDocument();
  });

  it('marks the ILR’s required questions', async () => {
    render(<IlrLearnerDetails />);
    await screen.findByDisplayValue('1 Waterton');

    expect(screen.getByText('What pronouns do you use?').querySelector('span.text-red-500')).toBeNull();
    // Each Yes/No renders its question twice (visible text + fieldset legend).
    expect(screen.getAllByText(/long-term disability, health problem or any learning difficulties\? \*/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/full-time education or training\? \*/).length).toBeGreaterThan(0);
    expect(screen.getByText(/I certify that the information contained on this form is correct/)).toBeInTheDocument();
    expect(screen.getByText(/confirm the ILR accuracy declaration and authorise this signature/)).toBeInTheDocument();
  });
});

describe('ILR follow-up questions', () => {
  const renderWith = async (details: Partial<Details>) => {
    wizard.details = { ...ANSWERED, ...details };
    render(<IlrLearnerDetails />);
    await screen.findByDisplayValue('1 Waterton');
  };

  it('asks about the job only when in paid employment', async () => {
    await renderWith({ employmentStatus: 'In paid employment' });

    expect(screen.getByText('Start date with Employer')).toBeInTheDocument();
    expect(screen.getByText('Job title')).toBeInTheDocument();
    expect(screen.getAllByText(/Are you self employed\? \*/).length).toBeGreaterThan(0);
    expect(screen.queryByText('Length of unemployment')).not.toBeInTheDocument();
  });

  it.each([
    'Not in paid employment, looking for work and available to start work',
    'Not in paid employment, not looking for work and/or not available to start work',
  ])('asks about unemployment for “%s”', async (status) => {
    await renderWith({ employmentStatus: status });

    expect(screen.getByText('Length of unemployment')).toBeInTheDocument();
    expect(screen.getAllByText(/Do you volunteer\? \*/).length).toBeGreaterThan(0);
    expect(screen.queryByText('Start date with Employer')).not.toBeInTheDocument();
  });

  it('asks nothing extra when employment is not known', async () => {
    await renderWith({ employmentStatus: 'Not known / not provided' });

    expect(screen.queryByText('Start date with Employer')).not.toBeInTheDocument();
    expect(screen.queryByText('Length of unemployment')).not.toBeInTheDocument();
  });

  it('asks for unemployment length and clears the job answers when moving out of paid employment', async () => {
    const user = userEvent.setup();
    await renderWith({ employmentStatus: 'In paid employment', employmentStartDate: '2024-01-15', jobTitle: 'Assistant', selfEmployed: false });

    // The Status dropdown, found by the answer it currently shows.
    await user.selectOptions(screen.getByDisplayValue('10 - In paid employment'), 'Not in paid employment, looking for work and available to start work');

    expect(wizard.setSection).toHaveBeenLastCalledWith('ilrDetails', expect.objectContaining({
      employmentStatus: 'Not in paid employment, looking for work and available to start work',
      employmentStartDate: '', jobTitle: '', selfEmployed: null,
      lengthOfUnemployment: '',
    }));
  });

  it('clears the claim answer when the benefit goes back to None', async () => {
    const user = userEvent.setup();
    await renderWith({ stateBenefits: 'Universal Credit', benefitClaimBasis: 'In my own right' });

    await user.selectOptions(screen.getByDisplayValue('Universal Credit'), 'None');

    expect(wizard.setSection).toHaveBeenLastCalledWith('ilrDetails', expect.objectContaining({ stateBenefits: 'None', benefitClaimBasis: '' }));
  });

  it('asks for the expected leaving date only when in full-time education', async () => {
    await renderWith({ fullTimeEducation: true });
    expect(screen.getByText('Please provide expected leaving date')).toBeInTheDocument();
    cleanup();
    await renderWith({ fullTimeEducation: false });
    expect(screen.queryByText('Please provide expected leaving date')).not.toBeInTheDocument();
  });

  it('asks how a benefit is claimed for every option except None', async () => {
    await renderWith({ stateBenefits: 'Universal Credit' });
    expect(screen.getByText(/in your own right or as part of a joint claim/)).toBeInTheDocument();
    cleanup();
    await renderWith({ stateBenefits: 'None' });
    expect(screen.queryByText(/in your own right or as part of a joint claim/)).not.toBeInTheDocument();
  });
});

describe('Apprenticeship ILR health and hours', () => {
  const show = async (details: Partial<Details>) => {
    wizard.details = { ...ANSWERED, ...details };
    render(<IlrLearnerDetails />);
    await screen.findByDisplayValue('1 Waterton');
  };

  it('shows optional support details for an ordinary disclosed health condition and restores the saved text', async () => {
    await show({ longTermDisability: true, healthConditionCodes: ['12'], primaryHealthConditionCode: '12', additionalSupportDetails: 'Quiet room' });
    const support = screen.getByRole('textbox', { name: /If you require any additional support/ });
    expect(support).toHaveValue('Quiet room');
    expect(support).not.toBeRequired();
    expect(support.closest('div')?.querySelector('.text-red-500')).toBeNull();
  });

  it('shows the coded conditions and ADHD for Yes and filters them by search', async () => {
    await show({ longTermDisability: true });
    const list = document.querySelector('[aria-label="Health condition options"]') as HTMLElement;
    expect(HEALTH_CONDITIONS).toHaveLength(23);
    expect(within(list).getAllByRole('checkbox')).toHaveLength(23);
    expect(within(list).getByRole('checkbox', { name: /Asperger’s syndrome/ })).toBeInTheDocument();
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search health conditions' }), 'dys');
    expect(within(list).getAllByRole('checkbox')).toHaveLength(3);
    expect(within(list).getByRole('checkbox', { name: 'Dyslexia' })).toBeInTheDocument();
  });

  it('records ADHD separately from the primary reporting category', async () => {
    await show({ longTermDisability: true });
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search health conditions' }), 'adhd');
    await userEvent.click(screen.getByRole('checkbox', { name: 'ADHD' }));
    expect(wizard.setSection).toHaveBeenLastCalledWith('ilrDetails', expect.objectContaining({ healthConditionCodes: ['ADHD'] }));

    const adhdOnly = { ...ANSWERED, longTermDisability: true, healthConditionCodes: ['ADHD'] };
    expect(ilrDetailsMissing({ ilrDetails: adhdOnly, personalDetails: {} } as WizardDraft)).toContain('Health conditions');
    cleanup();
    await show({ ...adhdOnly, healthConditionCodes: ['ADHD', '8'], primaryHealthConditionCode: '8' });
    expect(screen.getByRole('checkbox', { name: 'ADHD' })).toBeChecked();
    const primary = screen.getByRole('combobox', { name: /Which of these do you consider/ });
    expect(primary).toHaveValue('8');
    expect(within(primary).queryByRole('option', { name: 'ADHD' })).not.toBeInTheDocument();
  });

  it('adds multiple codes without duplication and removes a selected chip', async () => {
    await show({ longTermDisability: true, healthConditionCodes: ['12', '13'], primaryHealthConditionCode: '12' });
    expect(screen.getByRole('button', { name: 'Remove Dyslexia' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Remove Dyslexia' }));
    expect(wizard.setSection).toHaveBeenLastCalledWith('ilrDetails', expect.objectContaining({
      healthConditionCodes: ['13'], primaryHealthConditionCode: '',
    }));
    await userEvent.click(screen.getByRole('checkbox', { name: 'Dyscalculia' }));
    expect(wizard.setSection).toHaveBeenLastCalledWith('ilrDetails', expect.objectContaining({ healthConditionCodes: ['12'] }));
  });

  it('restricts primary choices to selected conditions and shows support details for Other', async () => {
    await show({ longTermDisability: true, healthConditionCodes: ['12', '93'], primaryHealthConditionCode: '12' });
    const primary = screen.getByRole('combobox', { name: /Which of these do you consider/ });
    expect(Array.from(primary.querySelectorAll('option')).map(option => option.value)).toEqual(['', '12', '93']);
    expect(screen.getByRole('textbox', { name: /additional support/i })).toBeInTheDocument();
  });

  it('treats nondisclosure as exclusive and hides primary and support questions', async () => {
    await show({ longTermDisability: true, healthConditionCodes: ['98'] });
    expect(screen.queryByRole('combobox', { name: /Which of these do you consider/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: /additional support/i })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('checkbox', { name: 'Dyslexia' }));
    expect(wizard.setSection).toHaveBeenLastCalledWith('ilrDetails', expect.objectContaining({ healthConditionCodes: ['12'] }));
  });

  it('clears dependent answers when Health changes to No', async () => {
    await show({ longTermDisability: true, healthConditionCodes: ['93'], primaryHealthConditionCode: '93', additionalSupportDetails: 'Quiet room' });
    await userEvent.click(within(screen.getByRole('group', { name: /long-term disability/i })).getByRole('radio', { name: 'No' }));
    expect(wizard.setSection).toHaveBeenLastCalledWith('ilrDetails', expect.objectContaining({
      longTermDisability: false, healthConditionCodes: [], primaryHealthConditionCode: '', additionalSupportDetails: '',
    }));
    cleanup();
    await show({ longTermDisability: false });
    expect(screen.queryByRole('searchbox', { name: 'Search health conditions' })).not.toBeInTheDocument();
  });

  it('requires decimal hours for paid work only and clears them when employment changes', async () => {
    await show({ employmentStatus: 'In paid employment', workingHoursPerWeek: '37.5' });
    const hours = screen.getByRole('spinbutton', { name: 'Working hours per week' });
    expect(hours).toHaveValue(37.5);
    fireEvent.change(hours, { target: { value: '24.25' } });
    expect(wizard.setSection).toHaveBeenLastCalledWith('ilrDetails', expect.objectContaining({ workingHoursPerWeek: '24.25' }));
    await userEvent.selectOptions(screen.getByDisplayValue('10 - In paid employment'), 'Not known / not provided');
    expect(wizard.setSection).toHaveBeenLastCalledWith('ilrDetails', expect.objectContaining({ workingHoursPerWeek: '' }));
  });

  it('locks an Eligibility answer while leaving an empty ILR answer editable', async () => {
    wizard.details = { ...ANSWERED, workingHoursPerWeek: '' };
    verifyIlr.mockResolvedValue({ meta: { ilrFieldPolicy: { version: 1, fields: {
      'ilrDetails.employmentStatus': { source: 'eligibility', readOnly: true },
      'ilrDetails.workingHoursPerWeek': { source: 'learner', readOnly: false },
    } } } });
    render(<IlrLearnerDetails />);
    expect(await screen.findByDisplayValue('10 - In paid employment')).toBeDisabled();
    const hours = screen.getByRole('spinbutton', { name: 'Working hours per week' });
    expect(hours).not.toHaveAttribute('readonly');
    fireEvent.change(hours, { target: { value: '37.5' } });
    expect(wizard.setSection).toHaveBeenCalledWith('ilrDetails', expect.objectContaining({ workingHoursPerWeek: '37.5' }));
  });
});

describe('ILR Learner Details completeness', () => {
  const index = WIZARD_STEPS.findIndex((s) => s.slug === 'ilr-details');
  const draftWith = (details: Partial<Details> | undefined) =>
    ({ personalDetails: { firstName: 'Test', lastName: 'Learner', email: 'learner@example.test', title: 'Ms', dob: '1991-06-12', currentPostcode: 'CT1 1AA', country: 'United Kingdom',
      addressLine1: '1 High Street', addressLine3: 'Canterbury', phone: '07123456789', signature: 'data:image/png;base64,SAVED',
      signatureDeclaration: { text: signatureDeclaration(), confirmedAt: '2026-11-03T10:00:00Z' } },
      ilrDetails: details === undefined ? undefined : { ...BLANK, ...details } }) as unknown as WizardDraft;
  const complete: Partial<Details> = {
    yearsAtAddress: 3, pronouns: 'she/her', stateBenefits: 'None',
    postcodePriorToEnrolment: 'CT1 1AA', niNumber: 'AB 12 34 56 C', legalSex: 'Female', ethnicity: 'Irish',
    longTermDisability: false, highestQualification: 'Full level 3', employmentStatus: 'In paid employment',
    employmentStartDate: '2024-01-15', jobTitle: 'Marketing Assistant', selfEmployed: false,
    fullTimeEducation: false, workingHoursPerWeek: '37.5',
  };
  it('requires Title at ILR even when the draft has no title key', () => {
    const draft = draftWith(complete);
    expect(missingForStep(index, draft)).toEqual([]);
    draft.personalDetails.title = '';
    expect(missingForStep(index, draft)).toEqual(['Title']);
    delete draft.personalDetails.title;
    expect(missingForStep(index, draft)).toEqual(['Title']);
    draft.personalDetails.title = 'Ms';
    expect(missingForStep(index, draft)).toEqual([]);
    expect(missingForStep(0, { ...draft, personalDetails: { ...draft.personalDetails, title: '' } })).toEqual([]);
  });

  it('is named ILR and follows Before You Begin, ahead of Extended ILR and CV/Job Description', () => {
    const slugs = WIZARD_STEPS.map((s) => s.slug);
    expect(WIZARD_STEPS[index].label).toBe('ILR');
    expect(slugs.slice(slugs.indexOf('before-you-begin'), slugs.indexOf('cv-job') + 1))
      .toEqual(['before-you-begin', 'ilr-details', 'ilr', 'programme-suitability', 'cv-job']);
  });

  it('is complete once every required answer is given', () => {
    expect(missingForStep(index, draftWith(complete))).toEqual([]);
  });

  it('uses the same field requirements for direct links and waits for saved finalisation', () => {
    const layout = { ...DEFAULT_LAYOUT, steps: DEFAULT_LAYOUT.steps.filter(step => step.slug === 'ilr-details' || step.slug === 'ilr')
      .map(step => step.slug === 'ilr' ? { ...step, items: [] } : step) };
    const value = draftWith(complete);
    expect(maxReachableStep(value, 2, layout, false)).toBe(0);
    expect(maxReachableStep(value, 2, layout, true)).toBe(1);
    value.ilrDetails.yearsAtAddress = null;
    value.ilrDetails.sinceBirth = false;
    expect(maxReachableStep(value, 2, layout, true)).toBe(0);
  });

  it('requires address lines 1 and 3 but accepts empty lines 2 and 4', () => {
    const draft = draftWith(complete);
    draft.personalDetails.addressLine2 = '';
    draft.personalDetails.addressLine4 = '';
    expect(missingForStep(index, draft)).toEqual([]);
    draft.personalDetails.addressLine3 = '   ';
    expect(missingForStep(index, draft)).toContain('Address line 3');
    draft.personalDetails.addressLine3 = 'Canterbury';
    draft.personalDetails.addressLine1 = '';
    expect(missingForStep(index, draft)).toContain('Address line 1');
  });

  it('blocks an empty, impossible, or non-past date of birth', () => {
    const draft = draftWith(complete);
    draft.personalDetails.dob = '';
    expect(missingForStep(index, draft)).toContain('Date of birth');
    draft.personalDetails.dob = '1991-02-30';
    expect(missingForStep(index, draft)).toContain('Date of birth — enter a valid date in the past');
    draft.personalDetails.dob = '2099-01-01';
    expect(missingForStep(index, draft)).toContain('Date of birth — enter a valid date in the past');
  });

  it('names every unanswered required question', () => {
    const draft = draftWith({});
    draft.personalDetails.currentPostcode = '';
    expect(missingForStep(index, draft)).toEqual([
      'Current postcode',
      'How long have you been at this address (years)?',
      'National Insurance number',
      'Legal Sex',
      'Ethnicity',
      'Long-term disability, health problem or learning difficulty',
      'Highest qualification achieved',
      'Employment status',
      'Full-time education or training',
      'State benefits',
    ]);
  });

  it('requires the start date only from learners in paid employment', () => {
    expect(missingForStep(index, draftWith({ ...complete, employmentStatus: 'In paid employment', employmentStartDate: '' })))
      .toEqual(['Start date with employer']);
    expect(missingForStep(index, draftWith({ ...complete, employmentStatus: 'In paid employment', employmentStartDate: '2024-01-15' })))
      .toEqual([]);
    expect(missingForStep(index, draftWith({ ...complete, employmentStatus: 'Not known / not provided' }))).toEqual([]);
  });

  it.each([
    [{ yearsAtAddress: null, sinceBirth: null }, 'How long have you been at this address (years)?'],
    [{ jobTitle: '' }, 'Job title'],
    [{ selfEmployed: null }, 'Are you self employed?'],
    [{ stateBenefits: '' }, 'State benefits'],
    [{ fullTimeEducation: true, expectedLeavingDate: '' }, 'Expected leaving date'],
    [{ stateBenefits: 'Universal Credit', benefitClaimBasis: '' }, 'Benefit claim basis'],
  ] as const)('requires the applicable answer %s', (changes, label) => {
    expect(missingForStep(index, draftWith({ ...complete, ...(changes as Partial<Details>) }))).toContain(label);
  });

  it('requires unemployment answers only for learners outside paid employment', () => {
    const unemployed = { ...complete, employmentStatus: 'Not in paid employment, looking for work and available to start work',
      workingHoursPerWeek: '', lengthOfUnemployment: '', volunteers: null };
    expect(missingForStep(index, draftWith(unemployed))).toEqual(['Length of unemployment', 'Do you volunteer?']);
    expect(missingForStep(index, draftWith({ ...unemployed, lengthOfUnemployment: 'Learner has been unemployed for less than 6 months', volunteers: false }))).toEqual([]);
  });

  it('requires an NI number even if an old draft recorded an application confirmation', () => {
    expect(missingForStep(index, draftWith({ ...complete, niNumber: '', niApplied: true }))).toEqual(['National Insurance number']);
  });

  it('rejects a malformed NI number', () => {
    expect(missingForStep(index, draftWith({ ...complete, niNumber: 'QQ123456C' }))).toEqual([
      'National Insurance number — enter a valid National Insurance number',
    ]);
  });

  it('treats a draft saved before this step existed as outstanding', () => {
    expect(missingForStep(index, draftWith(undefined))).not.toEqual([]);
  });
});
