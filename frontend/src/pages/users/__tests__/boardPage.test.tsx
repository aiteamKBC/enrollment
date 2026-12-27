/**
 * The Enrolment Details board: a header and four tabs showing only what is
 * wired — stored data and working actions. Panels whose data nothing writes any
 * more appear only for learners who have some; the hard-coded and dead ones are
 * gone.
 */
import type { ReactNode } from 'react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import type { EnrolmentBoard, FsBlock } from '../types';
import { fetchLearnerCoach, updateLearnerCoach } from '@/api/coach';
import { fetchCoachOptions } from '@/api/staffUsers';
import { clearAllCachedResources } from '@/api/cachedRequest';

vi.mock('@/components/feature/WorkspaceShell', () => ({ WorkspaceShell: ({ children }: { children: ReactNode }) => children }));
const toast = vi.hoisted(() => ({ info: vi.fn(), success: vi.fn(), error: vi.fn() }));
vi.mock("@/hooks/useToast.helpers", () => ({ useToast: () => toast }));
const authState = vi.hoisted(() => ({ isAdmin: true }));
vi.mock("@/hooks/useAuth.helpers", () => ({ useAuth: () => ({ isAdmin: authState.isAdmin, auth: { user: { fullName: 'Staff Member' } } }) }));
vi.mock('../components/LearnerHeaderDates', () => ({
  LearnerHeaderDates: () => <div>Learner dates</div>,
  LearnerDatesEditor: () => <div>Staff learner dates editor</div>,
}));
const firstSessionMount = vi.hoisted(() => vi.fn());
vi.mock('../components/FirstSessionReschedule', () => ({
  FirstSessionReschedule: ({ display }: { display?: string }) => {
    firstSessionMount(display);
    return <div>First-session booking content</div>;
  },
}));
const api = vi.hoisted(() => ({
  fetchEnrolmentBoard: vi.fn(),
  fetchCommercialBoard: vi.fn(),
  updateEnrolmentUser: vi.fn(),
  deleteEnrolmentUser: vi.fn(),
  finishEnrolment: vi.fn(),
  uploadEnrolmentDocument: vi.fn(),
  fetchInitialAssessments: vi.fn(),
  fetchFunctionalSkillsExemptions: vi.fn(),
  fetchEvidence: vi.fn(),
}));
vi.mock('@/api/bksb', async (original) => ({
  ...(await original<typeof import('@/api/bksb')>()), fetchInitialAssessments: api.fetchInitialAssessments,
}));
vi.mock('@/api/evidence', async (original) => ({
  ...(await original<typeof import('@/api/evidence')>()), fetchEvidence: api.fetchEvidence,
}));
vi.mock('@/api/enrolmentUsers', async (original) => ({
  ...(await original<typeof import('@/api/enrolmentUsers')>()),
  fetchEnrolmentBoard: api.fetchEnrolmentBoard,
  updateEnrolmentUser: api.updateEnrolmentUser,
  deleteEnrolmentUser: api.deleteEnrolmentUser,
  finishEnrolment: api.finishEnrolment,
  fetchFunctionalSkillsExemptions: api.fetchFunctionalSkillsExemptions,
}));
vi.mock('@/api/commercialUsers', () => ({ fetchCommercialBoard: api.fetchCommercialBoard }));
vi.mock('@/api/enrolmentDocuments', async (original) => ({
  ...(await original<typeof import('@/api/enrolmentDocuments')>()),
  fetchEnrolmentDocuments: vi.fn(async () => []),
  getEnrolmentDocumentUrl: vi.fn(),
  uploadEnrolmentDocument: api.uploadEnrolmentDocument,
}));
vi.mock('@/api/apprenticeshipAgreement', () => ({ fetchAgreement: vi.fn(async () => null), issueAgreement: vi.fn() }));
vi.mock('@/api/ilrDocument', () => ({ fetchIlrDocument: vi.fn(async () => null), issueIlrDocument: vi.fn(), signIlrDocument: vi.fn() }));
vi.mock('@/api/trainingPlanDocument', () => ({ fetchTrainingPlanDocument: vi.fn(async () => null), issueTrainingPlanDocument: vi.fn(), signTrainingPlanDocument: vi.fn() }));
vi.mock('@/api/writtenAgreement', () => ({ fetchWrittenAgreement: vi.fn(async () => null), issueWrittenAgreement: vi.fn(), signWrittenAgreement: vi.fn() }));
const reviews = vi.hoisted(() => ({ fetchOnboardingReviewSlots: vi.fn(), prepareOnboardingReview: vi.fn(), issueOnboardingReview: vi.fn(), cancelRplReviewDraft: vi.fn(), fetchReviewForm: vi.fn() }));
vi.mock('@/api/reviewForm', async (original) => ({ ...(await original<typeof import('@/api/reviewForm')>()), ...reviews }));
vi.mock('@/api/coach', () => ({ fetchLearnerCoach: vi.fn(async () => { throw new Error('not active'); }), updateLearnerCoach: vi.fn() }));
vi.mock('@/api/staffUsers', () => ({ fetchCaseOwners: vi.fn(async () => ['Case Owner']), fetchCoachOptions: vi.fn(async () => []) }));
const rplApi = vi.hoisted(() => ({ fetch: vi.fn(), save: vi.fn(), generate: vi.fn(), issued: vi.fn(async () => ({ documents: [] })) }));
vi.mock('@/api/suitabilityRplReport', () => ({
  fetchSuitabilityRplReport: rplApi.fetch,
  saveSuitabilityRplReport: rplApi.save,
  generateSuitabilityRplJustification: rplApi.generate,
  fetchSuitabilityRplIssuedDocuments: rplApi.issued,
}));

import BoardPage from '../BoardPage';

const NO_FS: FsBlock = { assessments: [], exempt: false, evidence: [] };

function makeBoard(overrides: Partial<EnrolmentBoard> = {}): EnrolmentBoard {
  return {
    user: { id: '20', name: 'Sam Example', reference: 'Example Org', owner: 'Case Owner', employer: 'Example Ltd' },
    learnerTeam: {
      caseOwner: { name: 'Case Owner', email: 'owner@example.test' },
      skillsCoach: { name: 'Skills Coach', email: 'coach@example.test' },
    },
    employmentDetails: {
      organisation: { name: 'Example Ltd', address: '1 Business Street, London', postcode: 'SW1A 1AA' },
      employerRepresentative: { name: 'Robin Representative', email: 'robin@example.test' },
      lineManager: { name: 'Pat Manager', email: 'pat@example.test', phone: '020 7000 0000' },
    },
    contact: { email: 'sam@example.test', phone: '07000 000000', dob: '01/01/2000', groupMembership: 'Group A', hasMandate: false, address: '1 Example Street' },
    activity: { aptemUsage: '00:00', daysTillNextReporting: 0, logins: 0, tasksAddedByUser: 0, uncompletedTasks: 0, adviceItemsAccessed: 0, actionPlans: 'No plans created' },
    programme: {
      type: 'Delivery', name: 'Marketing Executive Level 4', cohort: 'Cohort A', status: 'Onboarding',
      startDate: '01/09/2026', endDate: '01/09/2027', enrolledAt: '01/08/2026', enrolledBy: 'Staff Member', onboardingStatus: 'In progress',
    },
    subProgrammes: [],
    aims: [{ aimRef: 'FS', qualification: 'Functional Skills — Maths', startDate: '', endDate: '', exempt: false }],
    previousProgrammes: [],
    functionalSkills: { english: NO_FS, maths: NO_FS, ict: NO_FS },
    managedJobs: [],
    tracker: [],
    milestones: [],
    notes: [{ id: 'n1', text: 'Career progression: Marketing manager in two years', administrator: 'Sam Example', dateTime: '01/08/2026' }],
    courseProgress: [],
    contacts: [{ id: 'c1', name: 'Alex Manager', type: 'Line manager', phone: '', email: 'alex@example.test', role: 'Manager', notes: '' }],
    activities: [
      { id: 'a1', date: '01/08/2026', timeAndStatus: 'Completed', event: 'Signed the ILR' },
      { id: 'a2', date: '02/08/2026', timeAndStatus: 'Submitted', event: 'Uploaded a CV' },
    ],
    complianceDocuments: [],
    reviewDocuments: [],
    documents: [],
    competencies: [{ id: 'k1', name: 'K1 — self-assessed', version: 'expert' }],
    subscription: { startDate: '', endDate: '', status: 'Active' },
    auditTrail: [],
    trainingPlan: [],
    ...overrides,
  } as unknown as EnrolmentBoard;
}

let location = '';
function Where() {
  const loc = useLocation();
  location = `${loc.pathname}${loc.search}`;
  return null;
}

function renderBoard(path = '/users/20') {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/users/:userId" element={<><BoardPage /><Where /></>} />
        <Route path="/users/:userId/reviews/:eventKey" element={<Where />} />
        <Route path="/users/:userId/wizard/:stepSlug" element={<Where />} />
        <Route path="/users" element={<p>Users directory</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

const tab = (name: RegExp) => screen.getByRole('tab', { name });

beforeAll(() => {
  (globalThis as Record<string, unknown>).AppIcon = ({ className }: { className?: string }) => <i className={className} />;
});
const unsigned = { signature: '', name: '', signedAt: null, signed: false };
const SIGNATURES = { learner: unsigned, admin: unsigned, signable: false };
const notIssued = (type: string, label: string) => ({ type, label, issued: false });

beforeEach(() => {
  clearAllCachedResources();
  api.fetchInitialAssessments.mockResolvedValue({ enabled: true, assessments: [] });
  api.fetchFunctionalSkillsExemptions.mockResolvedValue({ english: { status: 'NOT_EXEMPT' }, maths: { status: 'NOT_EXEMPT' } });
  api.fetchEvidence.mockResolvedValue([]);
  authState.isAdmin = true;
  rplApi.fetch.mockResolvedValue({
    report: null,
    aiEnabled: false,
    history: [],
    sourceVersions: {},
    context: { key: 'synthetic', programmeId: 'ME-L4', programmeName: 'Marketing Executive Level 4', enrolmentReference: 'SYN-20', practicalStartDate: '2026-09-01' },
    evidence: {
      learner: { id: '20', name: 'Sam Example', reference: 'SYN-20', employer: 'Example Ltd', jobTitle: 'Marketing Assistant', responsibilities: [] },
      programme: { id: 'ME-L4', name: 'Marketing Executive Level 4', level: '4', startDate: '2026-09-01' },
      programmeUnderstanding: [{ question: 'Question one', answer: 'Answer one' }, { question: 'Question two', answer: 'Answer two' }],
      programmeSuitability: { status: 'available', responses: [] },
      skillsRadar: { status: 'available', scaleMaximum: 9, catalogueVersion: '1', items: [{ id: 'k1', code: 'K1', kind: 'knowledge', description: 'Synthetic score', level: 'capable', score: 5, moduleKey: 'module-a' }] },
      evidence: { cv: { status: 'provided', experience: 'Synthetic experience', documents: [] }, qualifications: { status: 'provided', items: [{ label: 'Highest qualification', value: 'Level 3 Diploma', source: 'ILR learner details' }], documents: [] }, plr: { status: 'not_available', message: 'Not available - integration not implemented' } },
      trainingPlan: { available: true, source: 'authoritative_training_plan', plannedHours: 100, modules: [{ moduleId: 'module-a', title: 'Saved module', plannedHours: 100, ksbCodes: ['K1'] }], message: '' },
      limitations: [], capturedAt: '2026-11-05T12:00:00Z',
    },
  });
  reviews.fetchOnboardingReviewSlots.mockResolvedValue({
    programme: 'Marketing Executive Level 4', allIssued: false, allCompleted: false,
    reviews: [
      { type: 'eligibility-review', label: 'Eligibility Review & FS Discussion', issued: true, eventKey: 'review:apprenticeship:20:eligibility-review', started: true, completed: false, sectionsDone: 2, sectionsTotal: 4, signatures: SIGNATURES },
      { type: 'uln-privacy', label: 'ULN Privacy Notice & Learner Acknowledgement', issued: true, issuedAt: '2026-10-15T12:52:00Z', completedAt: '2026-10-15T13:05:00Z', eventKey: 'review:apprenticeship:20:uln-privacy', started: true, completed: true, sectionsDone: 2, sectionsTotal: 2, signatures: SIGNATURES },
      notIssued('workspace', 'RPL And Experience'),
    ],
  });
  api.fetchEnrolmentBoard.mockResolvedValue(makeBoard());
  api.fetchCommercialBoard.mockResolvedValue(makeBoard());
});
afterEach(() => { cleanup(); vi.clearAllMocks(); vi.restoreAllMocks(); });

describe('the enrolment board', () => {
  it('keeps the approved overview order and the lower sections for administrators', async () => {
    renderBoard();
    const summary = await screen.findByRole('group', { name: 'Learner summary' });
    const status = within(summary).getByRole('group', { name: 'Programme Status' });
    const programme = await screen.findByRole('region', { name: 'Programme' });
    expect(summary.children).toHaveLength(5);
    expect(status).toContainElement(screen.getByRole('combobox', { name: 'Status' }));
    expect(screen.queryByRole('region', { name: 'First Learning Session' })).not.toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Programme Status' })).not.toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: /Skills & progress/ })).not.toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'First Learning Session' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'First Learning Session' })).not.toBeInTheDocument();
    expect(programme).toHaveTextContent('Official Start Date');
    expect(programme).toHaveTextContent('Practical Training End');
    expect(programme).toHaveTextContent('Apprenticeship End');
    const team = screen.getByRole('region', { name: 'Learner Team' });
    const employer = screen.getByRole('region', { name: 'Employer & Manager' });
    const organisation = within(employer).getByRole('region', { name: 'Organisation' });
    expect(organisation).toHaveTextContent('Address');
    expect(organisation).toHaveTextContent('1 Business Street, London');
    expect(organisation).toHaveTextContent('Postcode');
    expect(organisation).toHaveTextContent('SW1A 1AA');
    expect(screen.getByRole('region', { name: 'Contact details' }).parentElement).toContainElement(team);
    const support = programme.parentElement?.parentElement?.nextElementSibling;
    expect(support).toContainElement(employer);
    expect(support).toContainElement(screen.getByRole('region', { name: 'Functional Skills' }));
    const contacts = screen.getByRole('region', { name: 'Contacts' });
    expect(contacts).toBeInTheDocument();
    expect(Array.from(contacts.querySelectorAll('tbody td'), item => item.getAttribute('data-label'))).toEqual([
      'Name', 'Type', 'Phone', 'Email', 'Role', 'Notes',
    ]);
    expect(screen.queryByRole('region', { name: 'Programme & Dates' })).not.toBeInTheDocument();
    expect(screen.queryByText('Edit learner dates')).not.toBeInTheDocument();
    cleanup();
    authState.isAdmin = false;
    renderBoard();
    await screen.findByRole('region', { name: 'Learner overview' });
    expect(screen.queryByRole('region', { name: 'Programme & Dates' })).not.toBeInTheDocument();
  });

  it('keeps Programme Status editable and saves through the existing action in the summary strip', async () => {
    api.updateEnrolmentUser.mockResolvedValue({});
    renderBoard();
    const summary = await screen.findByRole('group', { name: 'Learner summary' });
    const status = within(summary).getByRole('group', { name: 'Programme Status' });
    const selector = within(status).getByRole('combobox', { name: 'Status' });
    fireEvent.change(selector, { target: { value: 'Ready to enrol' } });
    fireEvent.click(within(status).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.updateEnrolmentUser).toHaveBeenCalledWith('20', { programmeStatus: 'Ready to enrol' }));
    await waitFor(() => expect(within(status).queryByRole('button', { name: 'Save' })).not.toBeInTheDocument());
    expect(selector).toHaveValue('Ready to enrol');
  });

  it('keeps the next learner hidden until their own board settles, even if the prior read finishes late', async () => {
    let resolveOld!: (value: EnrolmentBoard) => void;
    let resolveNew!: (value: EnrolmentBoard) => void;
    const oldRead = new Promise<EnrolmentBoard>(resolve => { resolveOld = resolve; });
    const newRead = new Promise<EnrolmentBoard>(resolve => { resolveNew = resolve; });
    api.fetchEnrolmentBoard.mockImplementation((id: string) => id === '20' ? oldRead : newRead);
    function SwitchLearner() {
      const navigate = useNavigate();
      return <button onClick={() => navigate('/users/21')}>Switch learner</button>;
    }
    render(<MemoryRouter initialEntries={['/users/20']}><SwitchLearner /><Routes>
      <Route path="/users/:userId" element={<BoardPage />} />
    </Routes></MemoryRouter>);
    expect(screen.getByRole('status', { name: 'Loading profile' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Switch learner' }));
    await act(async () => resolveOld(makeBoard()));
    expect(screen.queryByRole('heading', { name: 'Sam Example' })).toBeNull();
    expect(screen.getByRole('status', { name: 'Loading profile' })).toBeTruthy();
    await act(async () => resolveNew(makeBoard({ user: { ...makeBoard().user, id: '21', name: 'New Learner' } })));
    expect(await screen.findByRole('heading', { name: 'New Learner' })).toBeTruthy();
    expect(api.fetchEnrolmentBoard).toHaveBeenCalledTimes(2);
  });

  it.each([
    ['provisional', 'Feb 2027', 'Not assigned yet', 'Provisional cohort'],
    ['assigned', 'Feb 2027', 'G1', 'Cohort'],
    ['assigned', 'June 2027', 'G2', 'Cohort'],
    ['awaiting_group', 'June 2027', 'Awaiting Group Assignment', 'Cohort'],
    ['withdrawn', 'June 2027', 'No group (withdrawn)', 'Cohort'],
  ] as const)('shows %s allocation placement on the learner profile', async (allocationStatus, cohort, group, cohortLabel) => {
    const original = makeBoard();
    api.fetchEnrolmentBoard.mockResolvedValue(makeBoard({
      programme: { ...original.programme, cohort, allocationStatus },
      contact: { ...original.contact, groupMembership: group },
    }));
    renderBoard();
    const header = await screen.findByRole('region', { name: 'Learner overview' });
    expect(within(header).getAllByText(cohortLabel).length).toBeGreaterThan(0);
    expect(within(header).getAllByText(cohort).length).toBeGreaterThan(0);
    expect(within(header).getByText(`Group: ${group}`)).toBeVisible();
    const programme = screen.getByRole('region', { name: 'Programme' });
    expect(within(programme).getByText(group)).toBeVisible();
  });

  it('keeps a historical learner group without an allocation status', async () => {
    renderBoard();
    const header = await screen.findByRole('region', { name: 'Learner overview' });
    expect(within(header).getByText('Group: Group A')).toBeVisible();
    expect(within(header).queryByText('Provisional cohort')).not.toBeInTheDocument();
  });

  it('shows the active badge only for an active learner and uses the saved enrolment date in the hero', async () => {
    const board = makeBoard();
    api.fetchEnrolmentBoard.mockResolvedValue(makeBoard({ programme: { ...board.programme, status: 'Active', enrolledAt: '18/07/2026' } }));
    renderBoard();
    await screen.findByRole('heading', { name: 'Sam Example' });
    const header = screen.getByRole('region', { name: 'Learner overview' });
    expect(within(header).getByText('Active learner')).toBeInTheDocument();
    expect(within(header).getByText('18/07/2026')).toBeInTheDocument();
    expect(header.querySelector('.ep-hero-artwork')).toHaveAttribute('src', '/images/enrolment-details/enrolment-details-hero.png');
  });

  it('does not infer an active badge or an enrolment date from cohort dates', async () => {
    const board = makeBoard();
    api.fetchEnrolmentBoard.mockResolvedValue(makeBoard({ programme: { ...board.programme, enrolledAt: '' } }));
    renderBoard();
    await screen.findByRole('heading', { name: 'Sam Example' });
    const header = screen.getByRole('region', { name: 'Learner overview' });
    expect(within(header).queryByText('Active learner')).not.toBeInTheDocument();
    const enrolment = within(header).getByText('Enrolment').parentElement;
    expect(enrolment).toHaveTextContent('\u2014');
    expect(enrolment).not.toHaveTextContent(board.programme.startDate);
  });

  it('does not flash a report-evidence error while the initial report request is pending', async () => {
    let resolveReport!: (value: unknown) => void;
    rplApi.fetch.mockReturnValueOnce(new Promise((resolve) => { resolveReport = resolve; }));
    renderBoard('/users/20?tab=suitability-rpl');
    await screen.findByRole('heading', { name: 'Sam Example' });
    expect(await screen.findByRole('status', { name: 'Loading report evidence' })).toBeVisible();
    expect(screen.queryByText('The report evidence is unavailable.')).not.toBeInTheDocument();
    resolveReport({ report: null, aiEnabled: false, history: [], sourceVersions: {}, context: { key: 'synthetic', programmeId: 'ME-L4', programmeName: 'Marketing Executive Level 4', enrolmentReference: 'SYN-20', practicalStartDate: '2026-09-01' }, evidence: { learner: { id: '20', name: 'Sam Example', reference: 'SYN-20', employer: '', jobTitle: '', responsibilities: [] }, programme: { id: 'ME-L4', name: 'Marketing Executive Level 4', level: '4', startDate: '' }, programmeUnderstanding: [], programmeSuitability: { status: 'available', responses: [] }, skillsRadar: { status: 'available', scaleMaximum: 9, catalogueVersion: '', items: [] }, evidence: { cv: { status: 'not_provided', experience: '', documents: [] }, qualifications: { status: 'not_provided', items: [], documents: [] }, plr: { status: 'not_available', message: 'Not available' } }, trainingPlan: { available: false, source: 'authoritative_training_plan', plannedHours: null, modules: [], message: '' }, limitations: [], capturedAt: '' } });
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Suitability assessment' })).toBeVisible());
    expect(screen.queryByText('The report evidence is unavailable.')).not.toBeInTheDocument();
  });

  it('reports a blocked Review handover after saving the new skills coach assignment', async () => {
    const newId = '11111111-1111-4111-8111-111111111111';
    const oldId = '22222222-2222-4222-8222-222222222222';
    const booking = { status: 'incomplete' as const, internalEnabled: false, mailbox: '', connectivity: 'not_verified' as const };
    vi.mocked(fetchLearnerCoach).mockResolvedValueOnce({ coachName: 'Previous Coach', coachEmail: 'old@example.invalid', source: 'individual', staffUuid: oldId,
      groupDefault: null, groupName: '', mappingStatus: 'verified', bookingReviewRequired: false, booking });
    vi.mocked(fetchCoachOptions).mockResolvedValueOnce([{ id: newId, name: 'New Coach', email: 'new@example.invalid' }]);
    vi.mocked(updateLearnerCoach).mockResolvedValueOnce({ coachName: 'New Coach', coachEmail: 'new@example.invalid', source: 'individual', staffUuid: newId,
      groupDefault: null, groupName: '', mappingStatus: 'verified', bookingReviewRequired: true, booking,
      reviewHandover: { transferred: [], unchanged: [], historical: [], uninitialized: [],
        blocked: [{ reviewId: 'imported-review:synthetic', code: 'booking_handover_required' }] } });
    renderBoard();
    expect(await screen.findByRole('option', { name: 'Previous Coach (current assignment)' })).toBeDisabled();
    fireEvent.change(await screen.findByRole('combobox', { name: 'Skills Coach' }), { target: { value: newId } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText(/Skills coach assignment saved.*Existing meeting bookings need a separate handover/)).toBeVisible();
    expect(screen.getByRole('combobox', { name: 'Skills Coach' })).toHaveValue(newId);
    expect(updateLearnerCoach).toHaveBeenCalledWith('20', { mode: 'individual', staffUuid: newId });
    expect(vi.mocked(updateLearnerCoach).mock.calls[0][1]).not.toHaveProperty('caseOwner');
  });

  it('shows inherited assignment and can explicitly unassign then restore the group default', async () => {
    const staffUuid = '33333333-3333-4333-8333-333333333333';
    const inherited = { coachName: 'Group Coach', coachEmail: 'group@example.test', source: 'inherit' as const,
      staffUuid, groupDefault: { staffUuid, name: 'Group Coach', email: 'group@example.test' },
      groupName: 'Group A', mappingStatus: 'verified', bookingReviewRequired: false,
      booking: { status: 'incomplete' as const, internalEnabled: false, mailbox: 'group@example.test', connectivity: 'not_verified' as const } };
    vi.mocked(fetchLearnerCoach).mockResolvedValueOnce(inherited);
    vi.mocked(updateLearnerCoach).mockResolvedValueOnce({ ...inherited, source: 'unassigned', staffUuid: null,
      coachName: '', coachEmail: '' }).mockResolvedValueOnce(inherited);
    renderBoard();
    const select = await screen.findByRole('combobox', { name: 'Skills Coach' });
    await waitFor(() => expect(select).toHaveValue('__inherit__'));
    expect(screen.getByText(/Inherited from group/)).toBeVisible();
    fireEvent.change(select, { target: { value: '__unassigned__' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(select).toHaveValue('__unassigned__'));
    expect(updateLearnerCoach).toHaveBeenCalledWith('20', { mode: 'unassigned' });
    fireEvent.change(select, { target: { value: '__inherit__' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(select).toHaveValue('__inherit__'));
    expect(updateLearnerCoach).toHaveBeenCalledWith('20', { mode: 'inherit' });
  });

  it('shows the provisional selection without presenting it as a confirmed group', async () => {
    const staffUuid = '44444444-4444-4444-8444-444444444444';
    vi.mocked(fetchLearnerCoach).mockResolvedValueOnce({
      coachName: 'Coach A', coachEmail: 'coach@example.test', source: 'provisional', staffUuid,
      groupDefault: null, groupName: '', selectionGroupName: 'G2', mappingStatus: 'verified',
      bookingReviewRequired: false, assignmentIssue: '', groupCoachMismatch: false,
      booking: { status: 'disabled', internalEnabled: false, mailbox: 'coach@example.test',
        connectivity: 'not_verified', externalUrl: 'https://bookings.cloud.microsoft/book/example/s/test' },
    });
    vi.mocked(fetchCoachOptions).mockResolvedValueOnce([{ id: staffUuid, name: 'Coach A', email: 'coach@example.test' }]);
    renderBoard();
    await waitFor(() => expect(screen.getByRole('combobox', { name: 'Skills Coach' })).toHaveValue(staffUuid));
    expect(screen.getByText(/Automatically assigned from cohort/)).toBeVisible();
    expect(screen.getByText(/Selection based on G2; no group seat reserved/)).toBeVisible();
    expect(screen.getByText('Microsoft Bookings link configured')).toBeVisible();
  });

  it('opens on the overview with the wired panels only', async () => {
    renderBoard();
    expect(await screen.findByRole('heading', { name: 'Sam Example' })).toBeInTheDocument();
    expect(tab(/Overview/)).toHaveAttribute('aria-selected', 'true');
    for (const name of ['Contact details', 'Programme', 'Learner Team', 'Employer & Manager', 'Contacts', 'Functional Skills']) {
      expect(screen.getByRole('region', { name })).toBeInTheDocument();
    }
    expect(screen.queryByRole('region', { name: 'Potential Prior Learning' })).not.toBeInTheDocument();
    expect(tab(/Suitability & RPL Report/)).toBeInTheDocument();
    const columns = document.querySelector('.ep-overview-columns');
    expect(columns?.nextElementSibling).toHaveClass('ep-overview-support');
    const header = screen.getByRole('region', { name: 'Learner overview' });
    expect(within(header).getAllByText('Case Owner')).toHaveLength(2);
    expect(within(header).getAllByText('Skills Coach')).toHaveLength(2);
    expect(within(header).queryByText('Employer')).not.toBeInTheDocument();
    expect(within(screen.getByRole('region', { name: 'Learner Team' })).getByRole('combobox', { name: 'Case Owner' })).toHaveValue('Case Owner');
    expect(within(screen.getByRole('region', { name: 'Learner Team' })).getAllByText('Skills Coach').length).toBeGreaterThan(0);
    const employment = screen.getByRole('region', { name: 'Employer & Manager' });
    expect(within(employment).getByText('Example Ltd')).toBeInTheDocument();
    expect(within(employment).getByText('1 Business Street, London')).toBeInTheDocument();
    expect(within(employment).getByText('SW1A 1AA')).toBeInTheDocument();
    expect(within(employment).getByText('Robin Representative')).toBeInTheDocument();
    expect(within(employment).getByText('Pat Manager')).toBeInTheDocument();
    expect(within(screen.getByRole('region', { name: 'Contact details' })).queryByText('Employer')).not.toBeInTheDocument();
    // Hard-coded, always-empty or dead: gone.
    for (const gone of [/Activity Summary/i, /Course progress/i, /Audit trail/i, /mandate/i, /add new note/i, /add contact/i, /Previous programmes/i, /Number of logins/i]) {
      expect(screen.queryByText(gone)).not.toBeInTheDocument();
    }
    // Subscription status alone is the learner's record status, not subscription data.
    expect(screen.queryByRole('region', { name: 'Subscription' })).not.toBeInTheDocument();
  });

  it('shows both missing learner-team assignments as Not assigned', async () => {
    api.fetchEnrolmentBoard.mockResolvedValue(makeBoard({ learnerTeam: { caseOwner: null, skillsCoach: null } }));
    renderBoard();
    const header = await screen.findByRole('region', { name: 'Learner overview' });
    expect(within(header).getAllByText('Not assigned')).toHaveLength(2);
    const team = await screen.findByRole('region', { name: 'Learner Team' });
    expect(within(team).getAllByText('Not assigned').length).toBeGreaterThanOrEqual(2);
  });

  it('displays Case Owner and Skills Coach independently in the header', async () => {
    api.fetchEnrolmentBoard.mockResolvedValue(makeBoard({
      learnerTeam: {
        caseOwner: { name: 'Alex Administrator', email: 'alex.admin@example.test' },
        skillsCoach: { name: 'Jamie Coach', email: 'jamie.coach@example.test' },
      },
    }));
    renderBoard();
    const header = await screen.findByRole('region', { name: 'Learner overview' });
    expect(within(header).getByText('Alex Administrator')).toBeInTheDocument();
    expect(within(header).getByText('Jamie Coach')).toBeInTheDocument();
  });

  it('renders explicit empty employment values without inventing employer data', async () => {
    api.fetchEnrolmentBoard.mockResolvedValue(makeBoard({
      user: { id: '20', name: 'Sam Example', reference: 'Example Org', owner: '', employer: 'Legacy Header Employer' },
      employmentDetails: { organisation: null, employerRepresentative: null, lineManager: null },
    }));
    renderBoard();
    const employment = await screen.findByRole('region', { name: 'Employer & Manager' });
    expect(within(employment).getAllByText('Not recorded')).toHaveLength(8);
    expect(screen.queryByText('Legacy Header Employer')).not.toBeInTheDocument();
  });

  it('does not repeat the authoritative manager in Contacts when identity matches safely', async () => {
    api.fetchEnrolmentBoard.mockResolvedValue(makeBoard({
      contacts: [
        { id: 'manager', name: 'Pat Manager', type: 'Line manager', phone: '020 7000 0000', email: 'pat@example.test', role: 'Manager', notes: '' },
        { id: 'kin', name: 'Alex Relative', type: 'Next of kin', phone: '', email: 'alex@example.test', role: 'Sibling', notes: '' },
      ],
    }));
    renderBoard();
    const contacts = await screen.findByRole('region', { name: 'Contacts' });
    expect(within(contacts).queryByText('Pat Manager')).not.toBeInTheDocument();
    expect(within(contacts).getByText('Alex Relative')).toBeInTheDocument();
  });

  it('updates the Case Owner without submitting Skills Coach fields', async () => {
    api.updateEnrolmentUser.mockResolvedValue(makeBoard({
      learnerTeam: {
        caseOwner: { name: 'New Owner', email: 'new-owner@example.test' },
        skillsCoach: { name: 'Skills Coach', email: 'coach@example.test' },
      },
    }));
    renderBoard();
    const team = await screen.findByRole('region', { name: 'Learner Team' });
    fireEvent.change(within(team).getByRole('combobox', { name: 'Case Owner' }), { target: { value: '' } });
    fireEvent.click(within(team).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.updateEnrolmentUser).toHaveBeenCalledWith('20', { caseOwner: '' }));
    expect(api.updateEnrolmentUser.mock.calls[0][1]).not.toHaveProperty('coachName');
  });

  it('shows saved Functional Skills on the Overview and keeps the snapshot across tab changes', async () => {
    api.fetchInitialAssessments.mockResolvedValueOnce({ enabled: true, assessments: [
      { subject: 'english', status: 'completed', level: 'Level 2', assessmentDate: '2026-11-01' },
      { subject: 'maths', status: 'completed', level: 'Level 1' },
    ] });
    api.fetchFunctionalSkillsExemptions.mockResolvedValueOnce({ english: { status: 'NOT_EXEMPT' }, maths: { status: 'OPT_OUT' } });
    api.fetchEvidence.mockImplementation(async (_kind, _id, { sectionRef }) => sectionRef === 'functional-skills:maths'
      ? [{ id: 'e1', filename: 'Maths certificate.pdf', status: 'approved' }] : []);
    renderBoard();
    const fs = await screen.findByRole('region', { name: 'Functional Skills' });
    const english = within(within(fs).getByRole('region', { name: 'English' }));
    const maths = within(within(fs).getByRole('region', { name: 'Maths' }));
    expect(await english.findByText('Level 2')).toBeVisible();
    expect(english.getByText('1 Nov 2026')).toBeVisible();
    expect(await maths.findByText('Opt out')).toBeVisible();
    expect(await maths.findByRole('button', { name: 'View Maths certificate.pdf' })).toBeEnabled();
    expect(within(fs).queryByRole('button', { name: 'Open Initial Assessments' })).not.toBeInTheDocument();

    fireEvent.click(tab(/^Modules$/));
    expect(screen.queryByRole('region', { name: 'Functional Skills' })).not.toBeInTheDocument();
    fireEvent.click(tab(/^Overview$/));
    expect(maths.getByText('Maths certificate.pdf')).toBeVisible();
    expect(api.fetchInitialAssessments).toHaveBeenCalledExactlyOnceWith('apprenticeship', '20', { source: 'saved' });
    expect(api.fetchFunctionalSkillsExemptions).toHaveBeenCalledTimes(1);
    expect(api.fetchEvidence).toHaveBeenCalledTimes(2);
  });

  it('switches tabs from the keyboard and keeps the tab in the address', async () => {
    renderBoard();
    await screen.findByRole('heading', { name: 'Sam Example' });
    tab(/Overview/).focus();
    fireEvent.keyDown(tab(/Overview/), { key: 'ArrowRight' });
    expect(tab(/^Modules$/)).toHaveAttribute('aria-selected', 'true');
    expect(tab(/^Modules$/)).toHaveFocus();
    expect(location).toBe('/users/20?tab=modules');
    fireEvent.keyDown(tab(/^Modules$/), { key: 'ArrowRight' });
    expect(tab(/Suitability & RPL Report/)).toHaveAttribute('aria-selected', 'true');
    expect(tab(/Suitability & RPL Report/)).toHaveFocus();
    fireEvent.click(tab(/^Activity/));
    expect(location).toBe('/users/20?tab=activity');
    expect(screen.getByRole('region', { name: 'Activity timeline' })).toBeVisible();
  });

  it('does not reopen the Skills & progress tab from an Admin direct link', async () => {
    renderBoard('/users/20?tab=skills');
    expect(await screen.findByRole('region', { name: 'Learner overview' })).toBeInTheDocument();
    expect(location).toBe('/users/20?tab=skills');
    expect(screen.queryByRole('tab', { name: /Skills & progress/ })).not.toBeInTheDocument();
    expect(tab(/^Overview$/)).toHaveAttribute('aria-selected', 'true');
  });

  it('lazy-loads the First Learning Session tab with the approved Admin tabs', async () => {
    renderBoard();
    await screen.findByRole('region', { name: 'Learner overview' });
    expect(firstSessionMount).not.toHaveBeenCalled();
    const tabs = within(screen.getByRole('tablist', { name: 'Learner sections' })).getAllByRole('tab');
    expect(tabs.map(item => item.textContent?.trim())).toEqual([
      'Overview', 'Modules', 'Suitability & RPL Report', 'ILR', 'Documents', 'First Learning Session', 'Activity2',
    ]);
    fireEvent.click(tab(/^First Learning Session$/));
    expect(location).toBe('/users/20?tab=first-session');
    expect(await screen.findByRole('region', { name: 'First Learning Session' })).toBeInTheDocument();
    await waitFor(() => expect(firstSessionMount).toHaveBeenCalledWith('tab'));
    expect(screen.queryByRole('region', { name: 'Contact details' })).not.toBeInTheDocument();
  });

  it('opens the First Learning Session tab directly on refresh', async () => {
    renderBoard('/users/20?tab=first-session');
    expect(await screen.findByRole('region', { name: 'First Learning Session' })).toBeInTheDocument();
    expect(tab(/^First Learning Session$/)).toHaveAttribute('aria-selected', 'true');
    expect(location).toBe('/users/20?tab=first-session');
  });

  it('keeps Skills & progress data available to a non-admin viewer', async () => {
    authState.isAdmin = false;
    renderBoard('/users/20?tab=skills');
    const competencies = await screen.findByRole('region', { name: 'Competencies' });
    expect(tab(/Skills & progress/)).toHaveAttribute('aria-selected', 'true');
    expect(within(competencies).getByText('K1 — self-assessed')).toBeInTheDocument();
    expect(within(competencies).getByText(/Expert/)).toHaveTextContent('Expert·7');
    expect(screen.getByRole('region', { name: 'Aims and qualifications' })).toBeInTheDocument();
  });

  it('shows the dynamic report tab only to administrators', async () => {
    renderBoard('/users/20?tab=suitability-rpl');
    const heading = await screen.findByRole('heading', { name: 'Suitability & RPL Report' });
    expect(heading).toBeVisible();
    expect(heading).toHaveClass('text-white');
    expect(rplApi.fetch).toHaveBeenCalledWith('apprenticeship', '20', expect.any(AbortSignal));
    expect(screen.queryByText('Learner and programme evidence')).not.toBeInTheDocument();
    expect(screen.getByRole('complementary', { name: 'Report status and version history' })).toBeVisible();
    expect(screen.getByRole('heading', { name: 'Report status' })).toBeVisible();
    expect(screen.getByRole('heading', { name: 'Version history' })).toBeVisible();
    expect(screen.getByText('Signatures available after issue')).toBeVisible();
    expect(screen.getAllByText('Not issued')).toHaveLength(3);
    expect(screen.getByRole('button', { name: 'Preview PDF' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Download draft' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Save draft' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Finalise report' })).toBeEnabled();
    expect(screen.queryByRole('button', { name: /Sign as assessor/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Create amended version/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Reload' })).not.toBeInTheDocument();
    expect(screen.queryByText(/Section 06 includes assessor, learner and employer \/ line manager/)).not.toBeInTheDocument();
    expect(screen.getAllByText(/If an AI draft is not acceptable, edit or replace it first/)).toHaveLength(1);
    cleanup();

    authState.isAdmin = false;
    renderBoard('/users/20?tab=suitability-rpl');
    await screen.findByRole('heading', { name: 'Sam Example' });
    expect(screen.queryByRole('tab', { name: /Suitability & RPL Report/ })).not.toBeInTheDocument();
    expect(tab(/Overview/)).toHaveAttribute('aria-selected', 'true');
  });

  it('loads the report with the commercial learner context', async () => {
    renderBoard('/users/20?source=commercial&tab=suitability-rpl');
    expect(await screen.findByRole('heading', { name: 'Suitability & RPL Report' })).toBeVisible();
    expect(rplApi.fetch).toHaveBeenCalledWith('commercial', '20', expect.any(AbortSignal));
  });

  it('keeps the legacy Active check for commercial learners only', async () => {
    renderBoard('/users/20');
    await screen.findByRole('heading', { name: 'Sam Example' });
    expect(screen.queryByRole('button', { name: 'Check enrolment status' })).not.toBeInTheDocument();
    cleanup();
    renderBoard('/users/20?source=commercial');
    await screen.findByRole('heading', { name: 'Sam Example' });
    expect(screen.getByRole('button', { name: 'Check enrolment status' })).toBeVisible();
  });

  it('shows older imported data only for learners who have it', async () => {
    authState.isAdmin = false;
    api.fetchEnrolmentBoard.mockResolvedValue(makeBoard({
      milestones: [{ id: 'm1', programme: 'Marketing', description: 'Gateway', date: '01/06/2027', empWksLeft: '4', alwWksLeft: '2', status: 'Due', claimed: 'No' }],
      subscription: { startDate: '01/09/2026', endDate: '01/09/2027', status: 'Active' },
    }));
    renderBoard('/users/20?tab=skills');
    expect(await screen.findByRole('region', { name: 'Milestones' })).toHaveTextContent('Gateway');
    fireEvent.click(tab(/Overview/));
    expect(screen.getByRole('region', { name: 'Subscription' })).toBeInTheDocument();
  });

  it('has no Documents tab for a commercial learner', async () => {
    renderBoard('/users/20?source=commercial');
    await screen.findByRole('heading', { name: 'Sam Example' });
    expect(api.fetchCommercialBoard).toHaveBeenCalledWith('20');
    expect(screen.queryByRole('tab', { name: /Documents/ })).not.toBeInTheDocument();
  });

  it('filters the activity timeline', async () => {
    renderBoard('/users/20?tab=activity');
    await screen.findByRole('region', { name: 'Activity timeline' });
    expect(screen.getByText('2 of 2')).toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText('Search activities…'), { target: { value: 'cv' } });
    expect(screen.getByText('1 of 2')).toBeInTheDocument();
    expect(screen.getByText('Uploaded a CV')).toBeInTheDocument();
    expect(screen.queryByText('Signed the ILR')).not.toBeInTheDocument();
  });

  it('uploads a signed PDF and stays on the Documents tab while the board reloads', async () => {
    api.uploadEnrolmentDocument.mockResolvedValue({});
    renderBoard('/users/20?tab=documents');
    await screen.findByRole('region', { name: 'Uploaded documents' });
    const file = new File(['%PDF'], 'signed.pdf', { type: 'application/pdf' });
    await act(async () => {
      fireEvent.change(screen.getByLabelText('Signed PDF to upload'), { target: { files: [file] } });
    });
    await waitFor(() => expect(api.uploadEnrolmentDocument).toHaveBeenCalledWith(
      'apprenticeship', '20', 'extended-ilr', file, 'signed.pdf', { signed: true, learnerName: 'Sam Example' },
    ));
    await waitFor(() => expect(api.fetchEnrolmentBoard).toHaveBeenCalledTimes(2));
    expect(tab(/Documents/)).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('region', { name: 'Uploaded documents' })).toBeInTheDocument();
  });

  it('prepares an enrolment review without issuing it from Review documents', async () => {
    reviews.prepareOnboardingReview.mockResolvedValue({
      programme: 'Marketing Executive Level 4', allIssued: false, allCompleted: false,
      reviews: [
        { type: 'workspace', label: 'RPL And Experience', issued: false, draft: true, eventKey: 'review:apprenticeship:20:workspace', started: false, completed: false, sectionsDone: 0, sectionsTotal: 4, signatures: SIGNATURES },
      ],
    });
    renderBoard('/users/20?tab=documents');
    const panel = await screen.findByRole('region', { name: 'Review documents' });
    expect(await within(panel).findByText('in progress 2/4')).toBeInTheDocument();
    expect(within(panel).getByText('RPL And Experience not issued yet')).toBeInTheDocument();
    // A finished review shows when it was completed (UK time).
    expect(within(panel).getByText('Completed 15 Oct 2026, 14:05')).toBeInTheDocument();
    expect(within(panel).getAllByText(/^Completed /)).toHaveLength(1);
    fireEvent.click(within(panel).getByRole('button', { name: /Issue review/ }));
    await waitFor(() => expect(reviews.prepareOnboardingReview).toHaveBeenCalledWith('apprenticeship', '20', 'workspace'));
    expect(reviews.prepareOnboardingReview).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(location).toBe('/users/20/reviews/review%3Aapprenticeship%3A20%3Aworkspace?admin=1'));
    // Nothing to book: no dates, times or booking controls.
    expect(within(panel).queryByText(/book/i)).not.toBeInTheDocument();
  });

  it.each(['Continue', 'View'])('keeps the learner identity when opening an issued review with %s', async label => {
    renderBoard('/users/20?tab=documents');
    const panel = await screen.findByRole('region', { name: 'Review documents' });
    await within(panel).findByText('in progress 2/4');
    fireEvent.click(within(panel).getByRole('button', { name: label }));
    const type = label === 'Continue' ? 'eligibility-review' : 'uln-privacy';
    expect(location).toBe(`/users/20/reviews/${encodeURIComponent(`review:apprenticeship:20:${type}`)}?admin=1`);
  });

  it.each(['eligibility-review', 'workspace', 'training-plan', 'uln-privacy'])(
    'shows exactly one Continue for an unfinished %s draft and preserves its destination', async type => {
      const eventKey = `review:apprenticeship:20:${type}`;
      reviews.fetchOnboardingReviewSlots.mockResolvedValue({
        programme: '', allIssued: false, allCompleted: false,
        reviews: [{ type, label: 'Selected Review', issued: false, draft: true, completed: false, eventKey }],
      });
      renderBoard('/users/20?tab=documents');
      const panel = await screen.findByRole('region', { name: 'Review documents' });
      await within(panel).findByText('Selected Review in preparation');
      const actions = within(panel).getAllByRole('button', { name: 'Continue' });
      expect(actions).toHaveLength(1);
      expect(within(panel).queryByRole('button', { name: /Issue review/i })).not.toBeInTheDocument();
      expect(within(panel).queryAllByRole('button', { name: 'Cancel' })).toHaveLength(type === 'workspace' ? 1 : 0);
      expect(within(panel).queryByRole('button', { name: 'Refresh from Wizard' })).not.toBeInTheDocument();
      fireEvent.click(actions[0]);
      expect(location).toBe(`/users/20/reviews/${encodeURIComponent(eventKey)}?admin=1`);
      expect(reviews.prepareOnboardingReview).not.toHaveBeenCalled();
      expect(reviews.issueOnboardingReview).not.toHaveBeenCalled();
    },
  );

  it('keeps Continue and Issue Review as separate actions for a completed draft', async () => {
    reviews.fetchOnboardingReviewSlots.mockResolvedValue({
      programme: '', allIssued: false, allCompleted: false,
      reviews: [{ type: 'workspace', label: 'Selected Review', issued: false, draft: true, completed: true, eventKey: 'ready-review' }],
    });
    renderBoard('/users/20?tab=documents');
    const panel = await screen.findByRole('region', { name: 'Review documents' });
    await within(panel).findByText('Selected Review ready to issue');
    expect(within(panel).getAllByRole('button', { name: 'Continue' })).toHaveLength(1);
    expect(within(panel).getByRole('button', { name: 'Issue Review' })).toBeInTheDocument();
    expect(within(panel).getByRole('button', { name: 'Cancel' })).toBeInTheDocument();
    expect(within(panel).queryByRole('button', { name: 'Refresh from Wizard' })).not.toBeInTheDocument();
  });

  it('cancels only the selected RPL draft then offers a fresh Issue without reloading the board', async () => {
    const slots = { programme: '', allIssued: false, allCompleted: false,
      reviews: [{ type: 'workspace', label: 'RPL And Experience', issued: false, draft: true,
        completed: false, eventKey: 'review:apprenticeship:20:workspace' }] };
    reviews.fetchOnboardingReviewSlots.mockResolvedValue(slots);
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    let finish!: (value: unknown) => void;
    reviews.cancelRplReviewDraft.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
    renderBoard('/users/20?tab=documents');
    const panel = await screen.findByRole('region', { name: 'Review documents' });
    const button = await within(panel).findByRole('button', { name: 'Cancel' });
    fireEvent.click(button);
    expect(window.confirm).toHaveBeenCalledTimes(1);
    expect(within(panel).getByRole('button', { name: 'Cancelling…' })).toBeDisabled();
    fireEvent.click(button);
    expect(reviews.cancelRplReviewDraft).toHaveBeenCalledExactlyOnceWith('apprenticeship', '20', slots.reviews[0].eventKey);
    await act(async () => { finish({ ...slots, reviews: [notIssued('workspace', 'RPL And Experience')] }); });
    expect(within(panel).getByRole('status')).toHaveTextContent('RPL draft cancelled.');
    expect(within(panel).queryByRole('button', { name: 'Continue' })).not.toBeInTheDocument();
    expect(within(panel).queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument();
    expect(location).toBe('/users/20?tab=documents');
    expect(reviews.fetchOnboardingReviewSlots).toHaveBeenCalledTimes(1);
    expect(api.fetchEnrolmentBoard).toHaveBeenCalledTimes(1);
    expect(reviews.prepareOnboardingReview).not.toHaveBeenCalled();
    expect(reviews.issueOnboardingReview).not.toHaveBeenCalled();
    reviews.prepareOnboardingReview.mockResolvedValue({ ...slots, reviews: [{ ...slots.reviews[0], eventKey: 'fresh-rpl-draft' }] });
    fireEvent.click(within(panel).getByRole('button', { name: 'Issue review' }));
    await waitFor(() => expect(location).toBe('/users/20/reviews/fresh-rpl-draft?admin=1'));
    expect(reviews.prepareOnboardingReview).toHaveBeenCalledExactlyOnceWith('apprenticeship', '20', 'workspace');
    expect(reviews.issueOnboardingReview).not.toHaveBeenCalled();
  });

  it('keeps the draft and Continue available after cancellation fails', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    reviews.fetchOnboardingReviewSlots.mockResolvedValue({ programme: '', allIssued: false, allCompleted: false,
      reviews: [{ type: 'workspace', label: 'RPL And Experience', issued: false, draft: true,
        completed: false, eventKey: 'rpl-draft' }] });
    reviews.cancelRplReviewDraft.mockRejectedValue(new Error('Could not cancel this RPL draft. Please retry.'));
    renderBoard('/users/20?tab=documents');
    const panel = await screen.findByRole('region', { name: 'Review documents' });
    fireEvent.click(await within(panel).findByRole('button', { name: 'Cancel' }));
    expect(await within(panel).findByRole('alert')).toHaveTextContent('Could not cancel this RPL draft. Please retry.');
    expect(within(panel).getByText('RPL And Experience in preparation')).toBeVisible();
    expect(within(panel).getByRole('button', { name: 'Cancel' })).toBeEnabled();
    expect(within(panel).getByRole('button', { name: 'Continue' })).toBeVisible();
    expect(reviews.fetchOnboardingReviewSlots).toHaveBeenCalledTimes(1);
    expect(location).toBe('/users/20?tab=documents');
  });

  it('keeps the draft when cancellation confirmation is dismissed and Continue does not modify it', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    reviews.fetchOnboardingReviewSlots.mockResolvedValue({ programme: '', allIssued: false, allCompleted: false,
      reviews: [{ type: 'workspace', label: 'RPL And Experience', issued: false, draft: true,
        completed: false, eventKey: 'rpl-draft' }] });
    renderBoard('/users/20?tab=documents');
    const panel = await screen.findByRole('region', { name: 'Review documents' });
    fireEvent.click(await within(panel).findByRole('button', { name: 'Cancel' }));
    expect(reviews.cancelRplReviewDraft).not.toHaveBeenCalled();
    fireEvent.click(within(panel).getByRole('button', { name: 'Continue' }));
    expect(location).toBe('/users/20/reviews/rpl-draft?admin=1');
    expect(reviews.prepareOnboardingReview).not.toHaveBeenCalled();
    expect(reviews.cancelRplReviewDraft).not.toHaveBeenCalled();
  });

  it.each([
    { issued: false, draft: false, completed: false },
    { issued: true, draft: false, completed: false },
    { issued: true, draft: false, completed: true },
  ])('does not offer Cancel for RPL outside an unissued draft: %j', async state => {
    reviews.fetchOnboardingReviewSlots.mockResolvedValue({ programme: '', allIssued: false, allCompleted: false,
      reviews: [{ type: 'workspace', label: 'RPL And Experience', eventKey: 'rpl-review', ...state }] });
    renderBoard('/users/20?tab=documents');
    const panel = await screen.findByRole('region', { name: 'Review documents' });
    await within(panel).findByText(/RPL And Experience/);
    expect(within(panel).queryByRole('button', { name: 'Refresh from Wizard' })).not.toBeInTheDocument();
    expect(within(panel).queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument();
  });

  it('does not offer Cancel to a non-admin viewer', async () => {
    authState.isAdmin = false;
    reviews.fetchOnboardingReviewSlots.mockResolvedValue({ programme: '', allIssued: false, allCompleted: false,
      reviews: [{ type: 'workspace', label: 'RPL And Experience', issued: false, draft: true,
        completed: false, eventKey: 'rpl-draft' }] });
    renderBoard('/users/20?tab=documents');
    const panel = await screen.findByRole('region', { name: 'Review documents' });
    await within(panel).findByText('RPL And Experience in preparation');
    expect(within(panel).queryByRole('button', { name: 'Refresh from Wizard' })).not.toBeInTheDocument();
    expect(within(panel).queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument();
  });

  it('shows the same live LMS assignment on the learner profile', async () => {
    const board = makeBoard();
    board.programme.homeCohort = { status: 'resolved', source: 'lms', programmeId: 'ME_L4',
      cohortId: 'lms-home', name: 'Live cohort', groupId: 'g1', groupName: 'Live group', layoutVersion: null,
      lmsModules: [{ id: 'lms-m1', title: 'Live module', sessions: 16, start: null, end: null }] };
    api.fetchEnrolmentBoard.mockResolvedValue(board);
    renderBoard('/users/20');
    await screen.findByRole('heading', { name: 'Sam Example' });
    expect(screen.getAllByRole('tab').map(t => t.textContent?.replace(/\d+$/, '').trim())).toEqual([
      'Overview', 'Modules', 'Suitability & RPL Report', 'ILR', 'Documents', 'First Learning Session', 'Activity',
    ]);
    expect(screen.queryByRole('region', { name: 'Assigned LMS modules' })).not.toBeInTheDocument();
    fireEvent.click(tab(/^Modules$/));
    const panel = await screen.findByRole('region', { name: 'Assigned LMS modules' });
    expect(screen.getAllByRole('region', { name: 'Assigned LMS modules' })).toHaveLength(1);
    expect(location).toBe('/users/20?tab=modules');
    expect(within(panel).getByText('Live module')).toBeVisible();
    expect(within(panel).getByText('Cohort: Live cohort · Group: Live group')).toBeVisible();
    expect(api.fetchEnrolmentBoard).toHaveBeenCalledTimes(1);
    fireEvent.click(tab(/^Overview$/));
    expect(screen.queryByRole('region', { name: 'Assigned LMS modules' })).not.toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Contact details' })).toBeVisible();
  });

  it('opens the learner ILR interface directly from profile navigation', async () => {
    api.fetchEnrolmentBoard.mockResolvedValue(makeBoard());
    renderBoard('/users/20');
    await screen.findByRole('heading', { name: 'Sam Example' });
    expect(screen.queryByRole('heading', { name: 'Education Level' })).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Employment Status' })).not.toBeInTheDocument();
    fireEvent.click(tab(/^ILR$/));
    expect(location).toBe('/users/20?tab=ilr');
    const sections = await screen.findByRole('tablist', { name: 'ILR sections' }, { timeout: 10000 });
    expect(within(sections).getAllByRole('tab').map(row => row.textContent)).toEqual(['ILR', 'Admin', 'Extended ILR']);
    expect(within(sections).getByRole('tab', { name: 'ILR' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('heading', { name: 'ILR learner details' })).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Edit ILR' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Close Edit ILR' })).not.toBeInTheDocument();
  });

  it('shows pending assessor approval without representing cohort curriculum as assigned', async () => {
    const board = makeBoard();
    board.trainingPlanReview = { status: 'awaiting_assessment', modules: [] };
    board.contact.groupMembership = 'G1';
    board.programme.homeCohort = { status: 'resolved', source: 'lms', programmeId: 'ME_L4',
      cohortId: 'home', name: 'Home', layoutVersion: null,
      lmsModules: [{ id: 'baseline', title: 'Unapproved baseline module', sessions: 1,
        start: '2027-02-01', end: '2027-03-01' }] };
    api.fetchEnrolmentBoard.mockResolvedValue(board);
    renderBoard('/users/20?tab=modules');
    expect(await screen.findByText('Training Plan Under Review')).toBeVisible();
    expect(screen.getByText('Your modules will be assigned once your assessor has reviewed and approved your training plan.')).toBeVisible();
    expect(screen.queryByText('Unapproved baseline module')).not.toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Official Training Plan' })).toHaveTextContent('G1');
  });

  it('shows only the approved persisted delivery plan including its actual cohort and hours', async () => {
    const board = makeBoard();
    board.programme.cohort = 'Feb 2027';
    board.contact.groupMembership = 'G1';
    board.trainingPlanReview = { status: 'approved', reportId: 12, modules: [{ moduleId: 'approved',
      moduleTitle: 'Approved delivery', weeks: [], cohortName: 'Alternative cohort', groupName: 'G2',
      startDate: '2027-06-10', endDate: '2027-09-15', hours: 98.26 }, { moduleId: 'fixed',
      moduleTitle: 'Fixed home module', weeks: [], cohortName: 'Feb 2027', groupName: 'G1',
      startDate: '2027-02-01', endDate: '2027-06-20', hours: 138 }] };
    api.fetchEnrolmentBoard.mockResolvedValue(board);
    renderBoard('/users/20?tab=modules');
    expect(await screen.findByText('Approved Training Plan')).toBeVisible();
    const panel = screen.getByRole('region', { name: 'Official Training Plan' });
    expect(panel).toHaveTextContent('Alternative cohort');
    expect(panel).toHaveTextContent('98.26 hours');
    expect(panel).toHaveTextContent('138 hours');
    expect(panel).toHaveTextContent('Cohort: Feb 2027');
    expect(panel).toHaveTextContent('Group: G1');
    expect(panel.querySelectorAll('tbody tr')).toHaveLength(2);
    expect(panel).toHaveTextContent('2027-06-10');
    expect(screen.queryByText('Training Plan Under Review')).not.toBeInTheDocument();
  });

  it.each(['ME_L4', 'MM_L6', 'APM_L4', 'PCP_L6'] as const)('opens Modules directly using only the current learner\'s returned %s assignment', async programmeId => {
    const board = makeBoard();
    board.programme.homeCohort = { status: 'resolved', source: 'lms', programmeId,
      cohortId: 'saved-home', name: 'Saved cohort', groupId: 'saved-group', groupName: 'Assigned group', layoutVersion: null,
      lmsModules: [{ id: 'confirmed-offering', title: 'Confirmed learner module', weeks: 16, sessions: 99,
        groupName: 'Assigned group', start: '2027-02-01', end: '2027-06-20' }] };
    api.fetchEnrolmentBoard.mockResolvedValue(board);
    renderBoard('/users/20?tab=modules');
    const panel = await screen.findByRole('region', { name: 'Assigned LMS modules' });
    expect(tab(/^Modules$/)).toHaveAttribute('aria-selected', 'true');
    expect(panel).toHaveTextContent('Confirmed learner module');
    expect(panel).toHaveTextContent('Cohort: Saved cohort · Group: Assigned group');
    expect(within(panel).getAllByRole('columnheader').map(h => h.textContent)).toEqual(['Module', 'Group', 'Duration (weeks)', 'Start', 'End']);
    expect(within(panel).getByText('16')).toBeVisible();
    expect(within(panel).getByText('2027-02-01')).toBeVisible();
    expect(within(panel).getByText('2027-06-20')).toBeVisible();
    expect(api.fetchEnrolmentBoard).toHaveBeenCalledWith('20');
    expect(within(panel).queryByRole('button')).toBeNull();
  });

  it.each(['empty', 'unavailable'])('preserves the existing %s module state in the new tab', async state => {
    const board = makeBoard();
    board.programme.homeCohort = { status: state === 'empty' ? 'resolved' : 'pending', source: 'lms', programmeId: 'ME_L4',
      cohortId: 'saved-home', name: 'Saved cohort', groupId: 'g1', groupName: 'Group 1', layoutVersion: null,
      reason: state === 'unavailable' ? 'lms_unavailable' : undefined, lmsModules: [] };
    api.fetchEnrolmentBoard.mockResolvedValue(board);
    renderBoard('/users/20?tab=modules');
    const panel = await screen.findByRole('region', { name: 'Assigned LMS modules' });
    expect(panel).toHaveTextContent(state === 'empty' ? 'No LMS modules are available' : 'LMS data is temporarily unavailable');
    expect(within(panel).queryByRole('table')).toBeNull();
  });

  it('does not render the removed destructive actions', async () => {
    renderBoard();
    await screen.findByRole('heading', { name: 'Sam Example' });
    expect(screen.queryByRole('button', { name: 'Withdraw from programme' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Delete user account' })).not.toBeInTheDocument();
  });

});
