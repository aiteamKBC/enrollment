/**
 * The learner may not run ahead of their own answers.
 *
 * Covers the three ways forward through the wizard (step tabs, the tab-bar
 * arrow, the footer Next) plus the guarantee that forward navigation waits for
 * a successful save. Staff
 * are deliberately not gated, so that is asserted too — a regression there would
 * stop the enrolment team correcting a single field on a half-filled record.
 */
import { describe, it, expect, beforeAll, beforeEach, afterEach, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ReactNode } from 'react';
import { signatureDeclaration } from '../signatureDeclaration';
import { FieldValidationError } from '@/api/fieldValidation';

const fetchExtendedIlr = vi.fn();
const saveExtendedIlr = vi.fn();
const beginIlrCorrection = vi.fn();
const fetchPublishedLayout = vi.fn();
const fetchContractStatus = vi.fn();
const checkCvAnswers = vi.fn();

vi.mock('@/api/cvAnswerReview', () => ({ checkCvAnswers: (...args: unknown[]) => checkCvAnswers(...args) }));
vi.mock('@/api/extendedIlr', () => ({
  fetchExtendedIlr: async (...args: unknown[]) => { const res = await fetchExtendedIlr(...args); return { ...res, meta: { ...res.meta, ilrFieldPolicy: res.meta?.ilrFieldPolicy ?? { version: 1, fields: {} } } }; },
  saveExtendedIlr: async (...args: unknown[]) => { const res = await saveExtendedIlr(...args); return { ...res, meta: { ...res.meta, ilrFieldPolicy: res.meta?.ilrFieldPolicy ?? { version: 1, fields: {} } } }; },
  beginIlrCorrection: (...args: unknown[]) => beginIlrCorrection(...args),
  // The provider reads the cache synchronously to hydrate on its first frame.
  // Undefined here so these tests keep exercising the async path they were
  // written for; the primed path has its own coverage in the api tests.
  peekExtendedIlr: () => undefined,
}));
vi.mock('@/api/enrolmentDocuments', () => ({ uploadEnrolmentDocument: vi.fn() }));
vi.mock('@/api/wizardLayout', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/api/wizardLayout')>(),
  peekWizardLayout: () => undefined,
  fetchWizardLayout: (...args: unknown[]) => fetchPublishedLayout(...args),
}));
vi.mock('@/api/contractOnboarding', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/api/contractOnboarding')>(),
  fetchContractOnboarding: (...args: unknown[]) => fetchContractStatus(...args),
}));
// The Inclusion step's status comes from the Safeguarding database; not answered yet.
vi.mock('@/api/wizardInclusion', () => ({
  fetchInclusionStatus: vi.fn(async () => ({ applicable: true, completed: false, respondedAt: null })),
  SAFEGUARDING_URL: 'https://safeguarding.example/',
}));

// The wizard seeds an unrated row per programme competency, so the Skills Radar
// counts as outstanding even on a step the learner has never opened.
const fetchKsbProfile = vi.fn();
vi.mock('@/api/curriculum', () => ({
  fetchKsbProfile: (...args: unknown[]) => fetchKsbProfile(...args),
  // Cold cache, so the seeding effect still goes through fetchKsbProfile — the
  // second-wave timing these tests assert on.
  peekKsbProfile: () => undefined,
}));

import { ToastProvider } from '@/hooks/useToast';
import { AuthContext, type RbacContextValue } from '@/hooks/useAuth.helpers';
import { fetchInclusionStatus } from '@/api/wizardInclusion';
import { WizardProvider } from '../WizardContext';
import { useWizard } from '../WizardContext.helpers';
import { WizardShell } from '../WizardShell';
import { defaultLayout } from '../layout/resolve';
import type { EnrolmentBoard, IlrForm, IlrLearnerDetails, PersonalDetails } from '../../types';

// Only the branches the wizard reads are populated; the board type is far wider
// than anything under test here.
const BOARD = {
  user: { id: '20', name: 'Test Learner', reference: 'REF20', owner: '' },
  contact: { email: '', phone: '', dob: '', groupMembership: '', hasMandate: false },
  programme: { name: 'Test Programme', cohort: '', type: '', status: 'Onboarding', startDate: '', endDate: '', enrolledAt: '', enrolledBy: '', onboardingStatus: 'In progress' },
} as unknown as EnrolmentBoard;

const COMPLETE_PERSONAL_DETAILS: PersonalDetails = {
  title: 'Ms',
  firstName: 'Test',
  lastName: 'Learner',
  email: 'test@example.com',
  phone: '07123456789',
  address: '1 High Street, Kent',
  country: 'United Kingdom',
  addressLine1: '1 High Street',
  addressLine3: 'Canterbury',
  currentPostcode: 'CT1 1AA',
  dob: '2000-01-01',
  age: 26,
  sex: 'Female',
  signature: 'data:image/png;base64,AAAA',
  signatureDeclaration: { text: signatureDeclaration(), confirmedAt: '2026-11-03T10:00:00Z' },
};

const COMPLETE_ILR_DETAILS: IlrLearnerDetails = {
  yearsAtAddress: 3, sinceBirth: false, postcodePriorToEnrolment: 'CT1 1AA', niNumber: 'AB 12 34 56 C', niApplied: null,
  legalSex: 'Female', pronouns: 'she/her', ethnicity: 'Irish', longTermDisability: false, highestQualification: 'Full level 3',
  employmentStatus: 'In paid employment', employmentStartDate: '2024-01-15', jobTitle: 'Marketing Assistant', selfEmployed: false,
  fullTimeEducation: false, workingHoursPerWeek: '37.5', stateBenefits: 'None',
  signature: 'data:image/png;base64,AAAA', signatureDate: '2026-09-27',
};

/** Every Extended ILR answer the learner can give, filled in. */
const COMPLETE_EXTENDED_ILR: IlrForm = {
  contact: { byPost: false, byPhone: true, byEmail: true, byWhatsApp: false },
  nextOfKin: { fullName: 'Next Of Kin', relationship: 'Parent', email: 'kin@example.com', phone: '07123456780', sameAddressAsLearner: true },
  eligibility: {
    employedInEngland: true, countryOfResidence: 'United Kingdom', ukEeaNational: true, nationality: 'British', residencyStatus: 'UK Citizen',
    residentPrev3Years: true, yearsInUk: undefined, requiresWorkPermit: null, evidenceDescription: 'Synthetic identification evidence', evidenceFiles: [],
  },
  employer: {
    organisationName: 'Employer Ltd', postcode: 'CT1 1AA', address: '1 Office Park', city: 'Canterbury',
    lineManagerName: 'Line Manager', lineManagerEmail: 'manager@example.com', lineManagerPhone: '07123456781',
  },
  otherTraining: { attended12m: false, completedWhen: '' },
  circumstances: { caringResponsibilities: 'None', other: 'None', careLeaver: false },
  understanding: { programmeUnderstanding: 'Marketing', careerProgression: 'Manager' },
  additionalInformation: { jobRoleRelevance: 'Marketing assistant', residenceNotForFullTimeEducation: 'Yes', residenceForFullTimeEducation: false, ehcp: 'No', otherNames: '' },
  additional: { aged16to18: false, aged19to24: false },
  media: { consent: true },
  declarations: {
    plrShared: true, dfeContact: true, epaoDetails: true, kbcHoldsCerts: true, infoAccurate: true,
    over50PercentEngland: true, atLeast50PercentEngland: true, wageRateBand: 'Band 1', knownByOtherName: false, plrAccessAware: true,
  },
  learnerSignature: { firstNames: 'Test', surname: 'Learner', date: '2026-09-27', signatureUrl: 'data:image/png;base64,AAAA' },
  providerSignature: { printName: '', date: '' },
} as IlrForm;

function renderShell(mode: 'learner' | 'staff', onNavigateStep = vi.fn(), children?: ReactNode, currentIndex = 2, publishedContract = false) {
  const layout = defaultLayout();
  layout.steps.find((step) => step.slug === 'personal-details')!.hidden = true;
  if (publishedContract) {
    layout.steps.find((step) => step.slug === 'contract-of-services')!.hidden = false;
    fetchPublishedLayout.mockResolvedValue({ layout, version: 7 });
  }
  render(
    <ToastProvider>
      <AuthContext.Provider value={{ auth: { account: { role: mode === 'staff' ? 'staff' : 'learner' } } } as unknown as RbacContextValue}>
        <WizardProvider userId="20" board={BOARD} layout={publishedContract ? undefined : layout}>
          {/* This fixture explicitly removes Personal Details, so ILR is step 3. */}
          <WizardShell currentIndex={currentIndex} mode={mode} onNavigateStep={onNavigateStep} onFinish={vi.fn()} />
          {children}
        </WizardProvider>
      </AuthContext.Provider>
    </ToastProvider>
  );
  return onNavigateStep;
}

/** Gating only applies once the saved answers have loaded. */
const waitForHydration = () => waitFor(() => expect(fetchExtendedIlr).toHaveBeenCalled());

beforeAll(() => {
  // AppIcon is injected app-wide by unplugin-auto-import, which the test config
  // deliberately leaves out; the components under test render it unqualified.
  (globalThis as Record<string, unknown>).AppIcon = ({ className }: { className?: string }) => <i className={className} />;
});

beforeEach(() => {
  vi.clearAllMocks();
  beginIlrCorrection.mockReset();
  fetchPublishedLayout.mockResolvedValue({ layout: null, version: null });
  // This fixture opens on ILR, after the learner continued past both guidance pages.
  fetchExtendedIlr.mockResolvedValue({ answers: null, draft: {
    completedContentSteps: { introduction: true, 'before-you-begin': true },
  }, meta: { updatedAt: '' } });
  saveExtendedIlr.mockResolvedValue({ meta: { updatedAt: '2026-08-10T00:00:00Z' } });
  // No authored competencies by default — a learner cannot be blocked on a step
  // their programme gives them nothing to answer.
  fetchKsbProfile.mockResolvedValue({ results: [] });
});
afterEach(() => vi.unstubAllEnvs());

describe('learner step gating', () => {
  it('does not wait for the optional Inclusion status service before opening the wizard', async () => {
    let controls!: ReturnType<typeof useWizard>;
    function Probe() { controls = useWizard(); return null; }
    vi.mocked(fetchInclusionStatus).mockImplementationOnce(() => new Promise(() => {}));
    renderShell('learner', vi.fn(), <Probe />);
    await waitFor(() => expect(fetchInclusionStatus).toHaveBeenCalled());
    await waitFor(() => expect(controls.ready).toBe(true));
    expect(controls.inclusionCheck.checking).toBe(true);
  });

  it('never opens a learner correction or changes a finalised ILR', async () => {
    let controls!: ReturnType<typeof useWizard>;
    function Probe() { controls = useWizard(); return null; }
    fetchExtendedIlr.mockResolvedValue({ answers: COMPLETE_EXTENDED_ILR,
      draft: { personalDetails: COMPLETE_PERSONAL_DETAILS, ilrDetails: COMPLETE_ILR_DETAILS },
      meta: { updatedAt: 'saved', ilrFinalisedAt: '2026-11-03T10:00:00Z' } });
    renderShell('learner', vi.fn(), <Probe />);
    await waitFor(() => expect(controls.ready).toBe(true));
    const years = await screen.findByRole('spinbutton', { name: 'Years at this address' }, { timeout: 5000 });
    expect(years).toBeDisabled();
    await act(async () => controls.setSection('ilrDetails', { ...COMPLETE_ILR_DETAILS, yearsAtAddress: 12 }));
    expect(controls.draft.ilrDetails.yearsAtAddress).toBe(3);
    expect(controls.draft.personalDetails.signature).toBe(COMPLETE_PERSONAL_DETAILS.signature);
    expect(controls.ilrFinalisedAt).toBe('2026-11-03T10:00:00Z');
    expect(beginIlrCorrection).not.toHaveBeenCalled();
    expect(saveExtendedIlr).not.toHaveBeenCalled();
  });

  it('keeps first-time answers editable after a failed finalisation and locks only after retry succeeds', async () => {
    let controls!: ReturnType<typeof useWizard>;
    function Probe() { controls = useWizard(); return null; }
    fetchExtendedIlr.mockResolvedValue({ answers: COMPLETE_EXTENDED_ILR,
      draft: { personalDetails: COMPLETE_PERSONAL_DETAILS, ilrDetails: COMPLETE_ILR_DETAILS,
        completedContentSteps: { introduction: true, 'before-you-begin': true } }, meta: { updatedAt: 'draft' } });
    const navigate = renderShell('learner', vi.fn(), <Probe />);
    await waitFor(() => expect(controls.ready).toBe(true));
    await screen.findByRole('spinbutton', { name: 'Years at this address' }, { timeout: 5000 });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled());
    saveExtendedIlr.mockRejectedValueOnce(new Error('Synthetic save failure'));
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => expect(saveExtendedIlr).toHaveBeenCalledTimes(1));
    expect(navigate).not.toHaveBeenCalled();
    expect(controls.ilrFinalisedAt).toBe('');
    expect(screen.getByRole('spinbutton', { name: 'Years at this address' })).toBeEnabled();
    saveExtendedIlr.mockResolvedValueOnce({ meta: { updatedAt: 'saved', ilrFinalisedAt: '2026-12-15T12:00:00Z' } });
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(3));
    expect(screen.getByRole('spinbutton', { name: 'Years at this address' })).toBeDisabled();
    expect(beginIlrCorrection).not.toHaveBeenCalled();
  });

  it('requires all first-time ILR answers and a signature before Next then permanently locks the saved answers', async () => {
    let controls!: ReturnType<typeof useWizard>;
    function Probe() { controls = useWizard(); return null; }
    fetchExtendedIlr.mockResolvedValue({ answers: COMPLETE_EXTENDED_ILR,
      draft: { personalDetails: { ...COMPLETE_PERSONAL_DETAILS, signature: '', signatureDeclaration: null },
        ilrDetails: { ...COMPLETE_ILR_DETAILS, yearsAtAddress: null, sinceBirth: false },
        completedContentSteps: { introduction: true, 'before-you-begin': true } }, meta: { updatedAt: 'draft' } });
    const navigate = renderShell('learner', vi.fn(), <Probe />);
    await waitFor(() => expect(controls.ready).toBe(true));
    const years = await screen.findByRole('spinbutton', { name: 'Years at this address' }, { timeout: 5000 });
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(navigate).not.toHaveBeenCalled(); expect(saveExtendedIlr).not.toHaveBeenCalled();
    expect(years).toBeEnabled(); fireEvent.change(years, { target: { value: '3' } });
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(saveExtendedIlr).not.toHaveBeenCalled();
    await act(async () => controls.setSection('personalDetails', { ...COMPLETE_PERSONAL_DETAILS,
      signatureDeclaration: { text: signatureDeclaration(), confirmedAt: '2026-12-15T12:00:00Z' } }));
    saveExtendedIlr.mockResolvedValueOnce({ meta: { updatedAt: 'signed', ilrFinalisedAt: '2026-12-15T12:00:01Z' } });
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(3));
    expect(saveExtendedIlr).toHaveBeenCalledWith('apprenticeship', '20', undefined,
      expect.objectContaining({ ilrDetails: expect.objectContaining({ yearsAtAddress: 3 }) }),
      expect.objectContaining({ finalizeIlr: true }));
    await waitFor(() => {
      expect(within(screen.getByRole('tab', { name: 'ILR' })).getByText('Complete')).toBeInTheDocument();
    }, { timeout: 5000 });
    expect(years).toBeDisabled(); expect(screen.queryByRole('button', { name: 'Re-sign' })).not.toBeInTheDocument();
    const before = controls.draft.personalDetails;
    await act(async () => controls.setSection('personalDetails', { ...before, title: 'Dr' }));
    expect(controls.draft.personalDetails).toEqual(before);
    expect(beginIlrCorrection).not.toHaveBeenCalled();
  });

  it('counts only the two reviewed guidance pages for a newly created learner', async () => {
    renderShell('learner');
    await waitFor(() => expect(screen.getAllByText('2 of 12 required steps complete')[0]).toBeInTheDocument());
    expect(within(screen.getByRole('navigation', { name: 'Enrolment progress' })).getByText('17%')).toBeInTheDocument();
    for (const name of ['Personal Learning Record', 'Skills Radar', 'Your Modules', 'Inclusion, optional']) {
      const tab = screen.getByRole('tab', { name });
      expect(within(tab).getByText('Locked')).toBeInTheDocument();
      expect(within(tab).queryByText('Complete')).not.toBeInTheDocument();
    }
  });

  it('keeps Skills Radar and PLR/ULN controls in the same staff provider', async () => {
    let controls!: ReturnType<typeof useWizard>;
    function Probe() { controls = useWizard(); return null; }
    fetchExtendedIlr.mockResolvedValue({ answers: null, draft: { plr: { uln: '', records: [] } },
      meta: { updatedAt: '', canEditUln: true } });
    render(<AuthContext.Provider value={{ auth: { account: { role: 'admin' } } } as unknown as RbacContextValue}>
      <WizardProvider userId="20" board={BOARD} readOnlyLearnerSteps><Probe /></WizardProvider>
    </AuthContext.Provider>);
    await waitFor(() => expect(controls.canEditUln).toBe(true));
    expect(controls.importPlrPdf).toEqual(expect.any(Function));
    expect(controls.plrCheck).toEqual(expect.objectContaining({ checking: false, refresh: expect.any(Function) }));
    expect(controls.retryRadarImpact).toEqual(expect.any(Function));
    expect(controls.radarImpact).toBeNull();
  });

  it('keeps the final three tabs locked while earlier learner steps are incomplete', async () => {
    renderShell('learner');
    await waitForHydration();
    for (const name of ['Policies', 'Initial Assessments', 'What Happens Now?']) {
      await waitFor(() => expect(screen.getByRole('tab', { name })).toHaveAttribute('aria-disabled', 'true'));
    }
    expect(saveExtendedIlr).not.toHaveBeenCalled();
  });

  it('temporarily allows ILR to Extended ILR navigation without answers only in local preview', async () => {
    vi.stubEnv('DEV', true);
    vi.stubEnv('MODE', 'eligibility-local');
    vi.stubEnv('VITE_LOCAL_ILR_NAVIGATION_PREVIEW', '1');
    const navigate = renderShell('learner');
    await waitForHydration();
    await waitFor(() => expect(screen.getByRole('tab', {name:'Extended ILR'})).not.toHaveAttribute('aria-disabled','true'));
    await waitFor(() => expect(screen.getByRole('tab', {name:'Policies'})).toHaveAttribute('aria-disabled','true'));
    await userEvent.click(screen.getByRole('button', {name:'Next'}));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(3));
    expect(saveExtendedIlr).toHaveBeenCalled();
  });

  it('blocks Next on an unfinished step and names what is missing', async () => {
    const onNavigateStep = renderShell('learner');
    await waitForHydration();

    await userEvent.click(screen.getByRole('button', { name: 'Next' }));

    expect(await screen.findByText(/Please complete this step before continuing/i)).toBeInTheDocument();
    // Listed by field name — the same label the form shows.
    expect(screen.getAllByRole('listitem').map((li) => li.textContent)).toContain('Legal Sex');
    expect(onNavigateStep).not.toHaveBeenCalled();
    expect(saveExtendedIlr).not.toHaveBeenCalled();
  });

  it('refreshes staff-corrected identity without revising a completed signed ILR', async () => {
    let controls!: ReturnType<typeof useWizard>;
    function Probe() { controls = useWizard(); return null; }
    fetchExtendedIlr.mockResolvedValue({ answers: COMPLETE_EXTENDED_ILR,
      draft: { personalDetails: COMPLETE_PERSONAL_DETAILS, ilrDetails: COMPLETE_ILR_DETAILS,
        completedContentSteps: { introduction: true, 'before-you-begin': true } },
      meta: { updatedAt: 'saved', ilrFinalisedAt: '2026-11-03T10:00:00Z' } });
    renderShell('learner', vi.fn(), <Probe />);
    await waitFor(() => expect(controls.ready).toBe(true));
    const signature = controls.draft.personalDetails.signature;
    await act(async () => controls.applyLearnerRecord?.({
      ilrFieldPolicy: { version: 1, fields: Object.fromEntries(['firstName','lastName','dob','title','country','currentPostcode','phone','email','addressLine1','addressLine2','addressLine3','addressLine4'].map(key => [`personalDetails.${key}`, { source: 'administrator' as const, readOnly: true }])) },
      familyName: 'Corrected', givenNames: 'Current Learner', dateOfBirth: '1992-07-13', title: 'Ms',
      country: 'United Kingdom', currentPostcode: 'CT1 1AA', addressLine1: '2 Corrected Street',
      addressLine2: '', addressLine3: 'Canterbury', addressLine4: '', telephone: '07987654321',
      email: 'current@example.test', nationalInsuranceNumber: '', legalSex: 'Female',
    }));
    expect(controls.draft.personalDetails.firstName).toBe('Current Learner');
    expect(controls.draft.personalDetails.dob).toBe('1992-07-13');
    expect(controls.draft.personalDetails.signature).toBe(signature);
    expect(controls.ilrFinalisedAt).toBe('2026-11-03T10:00:00Z');
    expect(beginIlrCorrection).not.toHaveBeenCalled();
    expect(saveExtendedIlr).not.toHaveBeenCalled();
  });

  it('requires a missing first-time Title and allows the learner to complete it', async () => {
    fetchExtendedIlr.mockResolvedValue({ answers: null,
      draft: { personalDetails: { ...COMPLETE_PERSONAL_DETAILS, title: '' }, ilrDetails: COMPLETE_ILR_DETAILS },
      meta: { updatedAt: 'saved' } });
    const navigate = renderShell('learner');
    const title = await screen.findByRole('combobox', { name: 'Title' });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled());
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(navigate).not.toHaveBeenCalled();
      expect(title).toHaveAttribute('aria-invalid', 'true');
    expect(title).toBeEnabled();
    expect(screen.getByText(/Please complete this step before continuing/i)).toBeInTheDocument();
    expect(saveExtendedIlr).not.toHaveBeenCalled();
    await userEvent.selectOptions(title, 'Ms');
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(3));
  });

  it('blocks the tab-bar arrow on an unfinished step', async () => {
    const onNavigateStep = renderShell('learner');
    await waitForHydration();

    await userEvent.click(screen.getByRole('button', { name: 'Next step' }));

    expect(await screen.findByText(/Please complete this step before continuing/i)).toBeInTheDocument();
    expect(onNavigateStep).not.toHaveBeenCalled();
  });

  it('locks the tabs of steps that are still out of reach', async () => {
    const onNavigateStep = renderShell('learner');
    await waitFor(() => expect(screen.getByRole('tab', { name: 'Policies' })).toHaveAttribute('aria-disabled', 'true'));

    await userEvent.click(screen.getByRole('tab', { name: 'Policies' }));
    expect(onNavigateStep).not.toHaveBeenCalled();
  });

  it('always allows going back to an earlier step, saving what was typed', async () => {
    fetchExtendedIlr.mockResolvedValueOnce({ answers: null, draft: null, meta: { updatedAt: '' } });
    const onNavigateStep = renderShell('learner');
    await waitForHydration();

    await userEvent.click(screen.getByRole('tab', { name: 'Welcome' }));
    expect(onNavigateStep).toHaveBeenCalledWith(0);
    // Backwards saves but never blocks — the learner has no Save button of their own.
    await waitFor(() => expect(saveExtendedIlr).toHaveBeenCalled());
  });

  it('gives the learner no Save progress button — Next is the save', async () => {
    renderShell('learner');
    await waitForHydration();

    expect(screen.queryByRole('button', { name: /Save progress/i })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Next' })).toBeInTheDocument();
  });

  it('waits for ILR and its signatures to save before moving on', async () => {
    fetchExtendedIlr.mockResolvedValue({
      answers: null,
      draft: { personalDetails: COMPLETE_PERSONAL_DETAILS, ilrDetails: COMPLETE_ILR_DETAILS },
      meta: { updatedAt: '2026-08-01T00:00:00Z' },
    });
    const onNavigateStep = renderShell('learner');
    await screen.findByDisplayValue('15/01/2024');

    // Something the learner actually changed — a save is only owed on answers
    // that differ from what was hydrated (see the no-op test below).
    // Found by its hydrated value — the wizard's labels aren't wired to their
    // inputs with htmlFor, so getByLabelText doesn't reach them.
    fireEvent.change(screen.getByDisplayValue('15/01/2024'), { target: { value: '16/01/2024' } });

    // Held open so the write is still in flight when the move is asserted: the
    // learner must not be made to wait for the network to read the next step.
    let release!: () => void;
    saveExtendedIlr.mockImplementationOnce(
      () => new Promise((resolve) => { release = () => resolve({ meta: { updatedAt: '2026-08-02T00:00:00Z' } }); })
    );

    await userEvent.click(screen.getByRole('button', { name: 'Next' }));

    expect(onNavigateStep).not.toHaveBeenCalled();
    expect(saveExtendedIlr).toHaveBeenCalled();
    release();
    await waitFor(() => expect(onNavigateStep).toHaveBeenCalledWith(3));
  });

  it('keeps the learner on ILR when its signature save fails', async () => {
    // A failed signature save keeps the learner on the same step.
    fetchExtendedIlr.mockResolvedValue({
      answers: null,
      draft: { personalDetails: COMPLETE_PERSONAL_DETAILS, ilrDetails: COMPLETE_ILR_DETAILS },
      meta: { updatedAt: '2026-08-01T00:00:00Z' },
    });
    saveExtendedIlr.mockRejectedValue(new Error('network down'));
    const onNavigateStep = renderShell('learner');
    await screen.findByDisplayValue('15/01/2024');

    fireEvent.change(screen.getByDisplayValue('15/01/2024'), { target: { value: '16/01/2024' } });
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));

    await waitFor(() => expect(saveExtendedIlr).toHaveBeenCalledTimes(1));
    expect(onNavigateStep).not.toHaveBeenCalled();
  });

  it('shows a backend field rejection inline and keeps Next on the current step', async () => {
    fetchExtendedIlr.mockResolvedValue({ answers: null,
      draft: { personalDetails: COMPLETE_PERSONAL_DETAILS, ilrDetails: COMPLETE_ILR_DETAILS },
      meta: { updatedAt: '2026-08-01T00:00:00Z' } });
    saveExtendedIlr.mockRejectedValueOnce(new FieldValidationError('Correct the highlighted answers', {
      'ild.stateBenefits': 'Choose a valid state benefit',
    }));
    const navigate = renderShell('learner');
    await screen.findByDisplayValue('15/01/2024');

    await userEvent.click(screen.getByRole('button', { name: 'Next' }));

    expect(await screen.findByText('Choose a valid state benefit.')).toBeInTheDocument();
    expect(screen.getByDisplayValue('None')).toHaveAttribute('aria-invalid', 'true');
    expect(navigate).not.toHaveBeenCalled();
    await userEvent.selectOptions(screen.getByDisplayValue('None'), 'Universal Credit');
    expect(screen.queryByText('Choose a valid state benefit.')).not.toBeInTheDocument();
  });

  it('records Sign + Next even when the completed ILR was already saved as a draft', async () => {
    fetchExtendedIlr.mockResolvedValue({
      answers: null,
      draft: { personalDetails: COMPLETE_PERSONAL_DETAILS, ilrDetails: COMPLETE_ILR_DETAILS },
      meta: { updatedAt: '2026-08-01T00:00:00Z' },
    });
    const onNavigateStep = renderShell('learner');
    await screen.findByDisplayValue('15/01/2024');

    await userEvent.click(screen.getByRole('button', { name: 'Next' }));

    await waitFor(() => expect(onNavigateStep).toHaveBeenCalledWith(3));
    expect(saveExtendedIlr).toHaveBeenCalledWith(
      'apprenticeship', '20', undefined, expect.anything(),
      expect.objectContaining({ finalizeIlr: true }),
    );
  });

  it('still saves an untouched draft that has never been stored', async () => {
    // Nothing hydrated means no row exists yet: the first move forward has to
    // create it, or a learner who fills in nothing is never written at all.
    fetchExtendedIlr.mockResolvedValueOnce({ answers: null, draft: null, meta: { updatedAt: '' } });
    const onNavigateStep = renderShell('learner');
    await waitForHydration();

    await userEvent.click(screen.getByRole('tab', { name: 'Welcome' }));

    expect(onNavigateStep).toHaveBeenCalledWith(0);
    await waitFor(() => expect(saveExtendedIlr).toHaveBeenCalled());
  });

  it('keeps the Skills Radar blocking even though its step has never been opened', async () => {
    fetchKsbProfile.mockResolvedValue({
      results: [{ id: 'ksb-1', codes: ['K1'], title: 'A competency', theme: 'Theme', kind: 'Knowledge' }],
    });
    fetchExtendedIlr.mockResolvedValue({
      answers: COMPLETE_EXTENDED_ILR,
      draft: {
        personalDetails: COMPLETE_PERSONAL_DETAILS,
        ilrDetails: COMPLETE_ILR_DETAILS,
        // CV/Job Description and the PLR now come before the Skills Radar.
        cvJob: {
          pmQualifications: '', experienceText: 'N/A', functionalSkillsEnrol: 'No, I would prefer to opt out',
          highestQualification: 'BA (Hons)', highestQualificationField: 'Business', hasFieldQualification: false,
          highestFieldQualification: '', gcseEnglish: true, gcseMaths: true,
        },
        plr: { uln: '1234567890', records: [] },
        completedContentSteps: { plr: true, 'programme-suitability': true },
      },
      meta: { updatedAt: '2026-08-01T00:00:00Z' },
    });
    const onNavigateStep = renderShell('learner');

    // Every step before the Skills Radar is finished, so it opens — but its
    // unrated competencies hold back everything beyond it.
    await waitFor(() => expect(screen.getByRole('tab', { name: 'Policies' })).toHaveAttribute('aria-disabled', 'true'));
    expect(screen.getByRole('tab', { name: 'Skills Radar' })).not.toHaveAttribute('aria-disabled');

    await userEvent.click(screen.getByRole('tab', { name: 'Policies' }));
    expect(onNavigateStep).not.toHaveBeenCalled();
  });

  it('records an empty PLR as reviewed only when the learner presses Next', async () => {
    fetchExtendedIlr.mockResolvedValue({
      answers: COMPLETE_EXTENDED_ILR,
      draft: {
        personalDetails: COMPLETE_PERSONAL_DETAILS,
        ilrDetails: COMPLETE_ILR_DETAILS,
        cvJob: {
          pmQualifications: '', experienceText: 'N/A', functionalSkillsEnrol: 'No, I would prefer to opt out',
          highestQualification: 'BA (Hons)', highestQualificationField: 'Business', hasFieldQualification: false,
          highestFieldQualification: '', gcseEnglish: true, gcseMaths: true,
        },
        plr: { uln: '', records: [] },
        completedContentSteps: { introduction: true, 'before-you-begin': true, 'programme-suitability': true },
      },
      meta: { updatedAt: '2026-08-01T00:00:00Z', ilrFinalisedAt: '2026-08-01T00:00:00Z' },
    });
    const onNavigateStep = renderShell('learner', vi.fn(), undefined, 6);
    await waitFor(() => expect(screen.getByRole('tab', { name: 'Skills Radar' })).toHaveAttribute('aria-disabled', 'true'));
    expect(within(screen.getByRole('tab', { name: 'Personal Learning Record' })).getByText('In progress')).toBeInTheDocument();

    await waitFor(() => expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled());
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));

    await waitFor(() => expect(onNavigateStep).toHaveBeenCalledWith(7));
    await waitFor(() => expect(saveExtendedIlr).toHaveBeenCalledWith(
      'apprenticeship', '20', undefined, expect.objectContaining({
        completedContentSteps: expect.objectContaining({ plr: true }),
      }), expect.anything(),
    ));
    expect(within(screen.getByRole('tab', { name: 'Personal Learning Record' })).getByText('Complete')).toBeInTheDocument();
  });

  it('checks a CV answer on blur and reuses the current verdict on Next', async () => {
    fetchExtendedIlr.mockResolvedValue({
      answers: COMPLETE_EXTENDED_ILR,
      draft: {
        personalDetails: COMPLETE_PERSONAL_DETAILS,
        ilrDetails: COMPLETE_ILR_DETAILS,
        cvJob: {
          programmeUnderstanding: 'Campaign planning', careerProgression: 'Manage campaigns',
          jobRoleRelevance: 'lkokopkoklk', experienceText: 'I schedule email campaigns.',
          functionalSkillsEnrol: 'No, I would prefer to opt out', highestQualification: 'BA',
          highestQualificationField: 'Business', hasFieldQualification: false, gcseEnglish: false, gcseMaths: false,
        },
        completedContentSteps: { introduction: true, 'before-you-begin': true, 'programme-suitability': true },
      },
      meta: { updatedAt: '2026-08-01T00:00:00Z', ilrFinalisedAt: '2026-08-01T00:00:00Z' },
    });
    let resolveReview!: (result: unknown) => void;
    const invalid = { jobRoleRelevance: { level: 'error', message: 'Enter a clear answer.' } };
    checkCvAnswers.mockReturnValueOnce(new Promise(resolve => { resolveReview = resolve; }))
      .mockResolvedValueOnce({ feedback: invalid });
    const navigate = renderShell('learner', vi.fn(), undefined, 5);
    const field = await screen.findByRole('textbox', { name: /please explain how your current job role relates/i });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled());
    await userEvent.click(field);
    await userEvent.tab();
    expect(await screen.findByText('Checking answer…')).toBeInTheDocument();
    expect(checkCvAnswers).toHaveBeenCalledTimes(1);
    expect(checkCvAnswers.mock.calls[0][5]).toEqual({ fieldKey: 'jobRoleRelevance' });

    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(checkCvAnswers).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: 'Next' })).toHaveAttribute('aria-busy', 'true');
    expect(navigate).not.toHaveBeenCalled();
    await act(async () => resolveReview({ feedback: invalid, reviewToken: 'first-review' }));
    await waitFor(() => expect(checkCvAnswers.mock.calls[1][5]).toEqual({ reviewTokens: { jobRoleRelevance: 'first-review' } }));
    expect(await screen.findByText('Enter a clear answer.')).toBeInTheDocument();
    expect(field).toHaveAttribute('aria-invalid', 'true');
    expect(saveExtendedIlr).not.toHaveBeenCalled();

    let resolveOlderAnswer!: (result: unknown) => void;
    checkCvAnswers.mockReturnValueOnce(new Promise(resolve => { resolveOlderAnswer = resolve; }));
    fireEvent.change(field, { target: { value: 'I work on something.' } });
    fireEvent.blur(field);
    fireEvent.blur(field);
    expect(checkCvAnswers).toHaveBeenCalledTimes(3);
    fireEvent.change(field, { target: { value: 'My role includes scheduling email campaigns.' } });
    await act(async () => resolveOlderAnswer({ feedback: invalid, reviewToken: 'outdated-review' }));
    expect(screen.queryByText('Enter a clear answer.')).not.toBeInTheDocument();
    checkCvAnswers.mockResolvedValueOnce({ feedback: {}, reviewToken: 'corrected-review' })
      .mockResolvedValueOnce({ feedback: { careerProgression: { level: 'warning', message: 'Add a career goal.' } } });
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(6));
    expect(checkCvAnswers.mock.calls[3][5]).toEqual({ fieldKey: 'jobRoleRelevance' });
    expect(checkCvAnswers.mock.calls[4][5]).toEqual({ reviewTokens: { jobRoleRelevance: 'corrected-review' } });
  });

  it('allows deferring Inclusion without claiming it is complete', async () => {
    const everythingBefore = {
      answers: COMPLETE_EXTENDED_ILR,
      draft: {
        personalDetails: COMPLETE_PERSONAL_DETAILS,
        ilrDetails: COMPLETE_ILR_DETAILS,
        cvJob: {
          pmQualifications: '', experienceText: 'N/A', functionalSkillsEnrol: 'No, I would prefer to opt out',
          highestQualification: 'BA (Hons)', highestQualificationField: 'Business', hasFieldQualification: false,
          highestFieldQualification: '', gcseEnglish: true, gcseMaths: true,
        },
        plr: { uln: '1234567890', records: [] },
        completedContentSteps: { plr: true, 'programme-suitability': true, 'skills-radar': true, 'your-modules': true },
      },
      meta: { updatedAt: '2026-08-01T00:00:00Z', ilrFinalisedAt: '2026-08-01T00:00:00Z' },
    };
    fetchExtendedIlr.mockResolvedValue(everythingBefore);
    const onNavigateStep = renderShell('learner');

    // The learner may proceed, but the external assessment remains outstanding.
    await waitFor(() => expect(screen.getByRole('tab', { name: 'Policies' })).not.toHaveAttribute('aria-disabled'));
    expect(screen.getByRole('tab', { name: 'Inclusion, optional' })).not.toHaveAttribute('aria-disabled');
    expect(within(screen.getByRole('tab', { name: 'Inclusion, optional' })).queryByText('Complete')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('tab', { name: 'Policies' }));
    await waitFor(() => expect(onNavigateStep).toHaveBeenCalledWith(10));
  });

  it('opens the Policies once the inclusion assessment has been answered', async () => {
    vi.mocked(fetchInclusionStatus).mockResolvedValueOnce({ applicable: true, completed: true, respondedAt: '2026-10-15T09:30:00Z' });
    fetchExtendedIlr.mockResolvedValue({
      answers: COMPLETE_EXTENDED_ILR,
      draft: {
        personalDetails: COMPLETE_PERSONAL_DETAILS,
        ilrDetails: COMPLETE_ILR_DETAILS,
        cvJob: {
          pmQualifications: '', experienceText: 'N/A', functionalSkillsEnrol: 'No, I would prefer to opt out',
          highestQualification: 'BA (Hons)', highestQualificationField: 'Business', hasFieldQualification: false,
          highestFieldQualification: '', gcseEnglish: true, gcseMaths: true,
        },
        plr: { uln: '1234567890', records: [] },
        completedContentSteps: { 'programme-suitability': true, plr: true, 'skills-radar': true, 'your-modules': true },
      },
      meta: { updatedAt: '2026-08-01T00:00:00Z', ilrFinalisedAt: '2026-08-01T00:00:00Z' },
    });
    const onNavigateStep = renderShell('learner');

    // A completed external response counts once the draft and status settle.
    await waitFor(() => expect(within(screen.getByRole('tab', { name: 'Inclusion, optional' })).getByText('Complete')).toBeInTheDocument());
    expect(screen.queryByText('0 of 12 required steps complete')).toBeNull();
    expect(screen.getByRole('tab', { name: 'Policies' })).not.toHaveAttribute('aria-disabled');
    await userEvent.click(screen.getByRole('tab', { name: 'Policies' }));
    await waitFor(() => expect(onNavigateStep).toHaveBeenCalledWith(10));
  });

  it('claims no progress until the saved answers have loaded', async () => {
    // The draft starts as a blank seeded form, so measuring completeness before
    // hydration reported a returning learner's finished steps as "Not started"
    // and then jumped the total up as the answers (and the seeded KSB rows)
    // landed — the flicker looked like progress had been lost.
    let release!: () => void;
    fetchExtendedIlr.mockImplementationOnce(
      () => new Promise((resolve) => {
        release = () => resolve({
          answers: null,
          draft: { personalDetails: COMPLETE_PERSONAL_DETAILS, ilrDetails: COMPLETE_ILR_DETAILS },
          meta: { updatedAt: '2026-08-01T00:00:00Z', ilrFinalisedAt: '2026-08-01T00:00:00Z' },
        });
      })
    );

    renderShell('learner');

    // Still in flight: no percentage, no step counted, nothing called unstarted.
    expect(within(screen.getByRole('navigation', { name: 'Enrolment progress' })).getByText('—')).toBeInTheDocument();
    expect(screen.getByText(/Loading your answers/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled();
    expect(screen.queryByText(/steps complete/i)).not.toBeInTheDocument();
    expect(screen.queryByText('Not started')).not.toBeInTheDocument();

    release();

    // Prefilled/signed answers count, while empty content steps remain outstanding.
    await waitFor(() => expect(screen.getAllByText(/3 of 12 required steps complete/i)[0]).toBeInTheDocument());
    expect(within(screen.getByRole('navigation', { name: 'Enrolment progress' })).getByText('25%')).toBeInTheDocument();
  });

  it('claims no progress until the programme competencies have seeded either', async () => {
    // The second async wave, and the one the first fix missed. Competencies are
    // fetched *after* hydration, and an unseeded Skills Radar has nothing unrated
    // in it — so between the two the step counted as complete and the total
    // ticked up a second time (the 3-of-8 → 4-of-8 jump in the bug report; one
    // lower now that Next Steps is no longer counted before it is reached).
    fetchExtendedIlr.mockResolvedValue({
      answers: null,
      draft: { personalDetails: COMPLETE_PERSONAL_DETAILS, ilrDetails: COMPLETE_ILR_DETAILS },
      meta: { updatedAt: '2026-08-01T00:00:00Z', ilrFinalisedAt: '2026-08-01T00:00:00Z' },
    });
    let releaseKsbs!: () => void;
    fetchKsbProfile.mockImplementationOnce(
      () => new Promise((resolve) => {
        releaseKsbs = () => resolve({
          results: [{ id: 'ksb-1', codes: ['K1'], title: 'A competency', theme: 'Theme', kind: 'Knowledge' }],
        });
      })
    );

    renderShell('learner');

    // Hydration has landed, but the competencies have not: nothing may be
    // claimed yet, least of all a Skills Radar that only looks finished because
    // its rows don't exist. Waited on the KSB request rather than hydration —
    // the seeding effect only runs once hydration has released it.
    await waitFor(() => expect(fetchKsbProfile).toHaveBeenCalled());
    expect(screen.getByText(/Loading your answers/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled();
    expect(screen.queryByText(/steps complete/i)).not.toBeInTheDocument();

    releaseKsbs();

    // Now measurable: the unrated Skills Radar and unreviewed pages stay outstanding.
    await waitFor(() => expect(screen.getAllByText(/3 of 12 required steps complete/i)[0]).toBeInTheDocument());
    expect(screen.queryByText(/4 of 12 required steps complete/i)).not.toBeInTheDocument();
  });

  it('shows only confirmed steps while Contract verification is pending or fails, then settles after retry', async () => {
    let fail!: (reason: Error) => void;
    fetchContractStatus.mockImplementationOnce(() => new Promise((_, reject) => { fail = reject; }));
    fetchContractStatus.mockResolvedValueOnce({ required: true, complete: true });
    fetchExtendedIlr.mockResolvedValue({ answers: null, draft: {
      completedContentSteps: { introduction: true, 'before-you-begin': true, 'initial-assessments': true },
    }, meta: { updatedAt: '' } });
    renderShell('learner', vi.fn(), undefined, 2, true);

    const progress = within(await screen.findByRole('navigation', { name: 'Enrolment progress' }));
    expect(await progress.findByText('Verifying Contract status…')).toBeInTheDocument();
    expect(progress.queryByText(/^\d+%$/)).not.toBeInTheDocument();
    const provisional = (await progress.findByText(/^\d+ of \d+ required steps confirmed$/)).textContent!;
    const [, confirmed, total] = provisional.match(/^(\d+) of (\d+)/)!;
    expect(within(progress.getByRole('tab', { name: 'Initial Assessments' })).getByText('Complete')).toBeInTheDocument();

    await act(async () => fail(new Error('Contract status check timed out.')));
    expect(await progress.findByText('Contract status unavailable.')).toBeInTheDocument();
    expect(progress.queryByText(/^\d+%$/)).not.toBeInTheDocument();
    await userEvent.click(progress.getByRole('button', { name: 'Retry' }));

    expect(await progress.findByText(`${confirmed} of ${total} required steps complete`)).toBeInTheDocument();
    expect(fetchContractStatus).toHaveBeenCalledTimes(2);
    expect(saveExtendedIlr).not.toHaveBeenCalled();
  });

  it('does not gate the staff wizard, and keeps its Save progress button', async () => {
    const onNavigateStep = renderShell('staff');
    await waitForHydration();

    expect(screen.getByRole('button', { name: /Save progress/i })).toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', { name: 'Policies' }));
    // Policies sits after the Inclusion step.
    await waitFor(() => expect(onNavigateStep).toHaveBeenCalledWith(10));
  });
});
