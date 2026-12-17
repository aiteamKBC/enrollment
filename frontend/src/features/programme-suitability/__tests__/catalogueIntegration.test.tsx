import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { ToastProvider } from '@/hooks/useToast';
import { WizardShell } from '@/pages/users/wizard/WizardShell';
import { defaultLayout } from '@/pages/users/wizard/layout/resolve';
import { WizardProvider } from '@/pages/users/wizard/WizardContext';
import { SCREENING_RULE_CHANGED } from '../skills-radar/catalogue/screeningRefresh';
import { useWizard } from '@/pages/users/wizard/WizardContext.helpers';
import { RadarResultError } from '@/pages/users/wizard/RadarNavigation';
import SkillsRadar from '@/pages/users/wizard/steps/SkillsRadar';
import { BUILTIN_ITEMS } from '@/pages/users/wizard/layout/registry';
import type { EnrolmentBoard, KsbAssessment } from '@/pages/users/types';
import type { ProgrammeId } from '../types';
import { addedCatalogue, catalogueIndex, catalogues } from './catalogueFixtures';
import { confirmedMe } from './meRadarFixtures';
import { confirmedMm } from './mmRadarFixtures';
import { confirmedApm } from './apmRadarFixtures';
import { confirmedPcp, pcpModules } from './pcpRadarFixtures';

const api = vi.hoisted(() => ({ read: vi.fn(), write: vi.fn(), saveRatings: vi.fn(), profile: vi.fn(), layout: vi.fn(), assessment: vi.fn(), radar: vi.fn(), impact: vi.fn(), modules: vi.fn(), request: vi.fn(), cohortReview: vi.fn(), acknowledgeReview: vi.fn() }));
vi.mock('@/api/extendedIlr', () => ({ fetchExtendedIlr: api.read, peekExtendedIlr: () => undefined, saveExtendedIlr: api.write, saveSkillsRadarRatings: api.saveRatings }));
vi.mock('@/api/curriculum', () => ({ fetchKsbProfile: api.profile, peekKsbProfile: () => undefined }));
vi.mock('@/api/enrolmentDocuments', () => ({ uploadEnrolmentDocument: vi.fn() }));
vi.mock('@/api/wizardInclusion', () => ({ fetchInclusionStatus: vi.fn(async () => ({ applicable: false, completed: false })) }));
vi.mock('@/api/wizardLayout', () => ({ peekWizardLayout: () => undefined, fetchWizardLayout: api.layout }));
vi.mock('../api', () => ({ peekCohortReview: () => undefined, invalidateWizardLearningReads: vi.fn(), invalidateYourModules: vi.fn(),
  getYourModules: api.request, peekYourModules: () => undefined, hasFreshYourModules: () => false,
  request: api.request, getAssessment: api.assessment, peekAssessment: () => undefined, primeAssessment: vi.fn(), prefetchAssessmentSecurity: async () => ({ csrfToken: 'synthetic' }), getCohortReview: api.cohortReview, acknowledgeCohortReview: api.acknowledgeReview }));
vi.mock('../modules/api', () => ({ getModules: api.modules, saveModuleSelection: vi.fn() }));
vi.mock('../skills-radar/catalogue/api', () => ({ getLearnerCatalogue: api.radar, getModuleImpact: api.impact }));
const board = { user: { id: '41', name: 'Synthetic learner' }, contact: { email: '', phone: '', dob: '' },
  programme: { name: 'Marketing Executive Level 4', onboardingStatus: 'In progress' } } as EnrolmentBoard;
const confirmed = { ME_L4: confirmedMe, MM_L6: confirmedMm, APM_L4: confirmedApm, PCP_L6: confirmedPcp };
let latest: ReturnType<typeof useWizard>;
function Observe() { latest = useWizard(); return <button onClick={() => { void latest.saveIlr(); }}>Save answers</button>; }
const page = (readOnly = false) => <WizardProvider userId="41" board={board} readOnlyLearnerSteps={readOnly}><SkillsRadar /><Observe /></WizardProvider>;
function setup(pid: ProgrammeId, updated = true) {
  const catalogue = updated ? addedCatalogue(pid) : catalogues()[pid];
  api.assessment.mockResolvedValue(confirmed[pid]);
  api.modules.mockResolvedValue({ ...pcpModules(), selectedProgramme: pid });
  api.radar.mockResolvedValue({ programmeId: pid, catalogue, token: `signed:${pid}`, pinned: !updated });
  return catalogue;
}
beforeEach(() => {
  // Reset queued one-time responses as well as call counts before setting defaults.
  for (const mock of Object.values(api)) mock.mockReset();
  vi.stubGlobal('AppIcon', ({ className }: { className?: string }) => <i className={className} />);
  const index = catalogueIndex(); index.catalogues.ME_L4 = addedCatalogue();
  api.layout.mockResolvedValue({ version: 11, layout: { steps: [], programmeModules: index.modules, skillsRadarCatalogues: index.catalogues, programmeSuitability: confirmedMe.configuration } });
  api.read.mockResolvedValue({ answers: null, draft: null, meta: { updatedAt: '' } });
  api.write.mockResolvedValue({ meta: { updatedAt: 'saved' } });
  api.saveRatings.mockImplementation(async (_kind, _id, ratings: Record<string, string>) => ({
    meta: { updatedAt: 'autosaved' }, draft: { skillsRadar: { assessments: Object.fromEntries(Object.entries(ratings).map(
      ([ksbId, level]) => [ksbId, { ksbId, level, evidenceFiles: [], actionPlan: null }])) } },
  }));
  api.impact.mockResolvedValue({ status: 'unavailable', modules: [], reason: 'cohort_assignment_unavailable' });
  api.request.mockResolvedValue({ status: 'unavailable', modules: [], message: 'Synthetic schedule pending' });
  api.cohortReview.mockResolvedValue(null);
  setup('ME_L4');
});
afterAll(() => vi.unstubAllGlobals());

it('shows saved question progress while coverage is pending and allows coverage to be retried', async () => {
  const catalogue = setup('ME_L4');
  const assessments = Object.fromEntries(catalogue.records.map(({ id }) => [id, { ksbId: id, level: 'champion' }]));
  api.read.mockResolvedValue({ answers: null, draft: { skillsRadar: { assessments } }, meta: { updatedAt: 'saved' } });
  let failCoverage!: (error: Error) => void;
  api.modules.mockImplementationOnce(() => new Promise((_, reject) => { failCoverage = reject; }));
  render(page());
  await waitFor(() => expect(latest.ready).toBe(true));
  expect(latest.radarImpactLoading).toBe(true);
  expect(await screen.findByText(`${catalogue.records.length} of ${catalogue.records.length}`)).toBeVisible();
  await act(async () => failCoverage(new Error('Module coverage timed out')));
  expect(latest.ready).toBe(true);
  expect(latest.radarImpactLoading).toBe(false);
  expect(latest.radarImpactError).toBe('Module coverage timed out');
  await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
  await waitFor(() => expect(latest.radarImpactError).toBe(''));
  expect(api.modules).toHaveBeenCalledTimes(2);
  expect(api.saveRatings).not.toHaveBeenCalled();
  expect(api.write).not.toHaveBeenCalled();
});

it('retries the module result without resaving an already persisted rating', async () => {
  const catalogue = setup('ME_L4');
  const ksbId = catalogue.records[0].id;
  render(page());
  await waitFor(() => expect(latest.ready).toBe(true));
  const ratings = { [ksbId]: 'champion' as const };
  await act(async () => {
    await expect(latest.saveRadarRatings(ratings, true)).rejects.toBeInstanceOf(RadarResultError);
  });
  expect(latest.savedRadarAssessments?.[ksbId]?.level).toBe('champion');
  const reads = api.impact.mock.calls.length;
  await act(async () => { await latest.saveRadarRatings(ratings, true); });
  expect(api.saveRatings).toHaveBeenCalledOnce();
  expect(api.impact).toHaveBeenCalledTimes(reads + 1);
});

function Journey() {
  const [index, setIndex] = useState(0);
  return <><WizardShell currentIndex={index} mode="staff" onNavigateStep={setIndex} onFinish={async () => {}} /><Observe /></>;
}

it('refreshes learning data only when entering Skills Radar or Your Modules, without rereading answers', async () => {
  const index = catalogueIndex();
  api.layout.mockResolvedValue({ version: 11, layout: { ...defaultLayout(), programmeModules: index.modules,
    skillsRadarCatalogues: index.catalogues, programmeSuitability: confirmedMe.configuration } });
  render(<ToastProvider><WizardProvider userId="41" board={board}><Journey /></WizardProvider></ToastProvider>);
  await waitFor(() => expect(latest.ready).toBe(true));
  const initial = { impact: api.impact.mock.calls.length, modules: api.modules.mock.calls.length, radar: api.radar.mock.calls.length, answers: api.read.mock.calls.length };
  act(() => { window.dispatchEvent(new Event('focus')); document.dispatchEvent(new Event('visibilitychange')); window.dispatchEvent(new Event('online')); });
  expect(latest.ready).toBe(true);
  expect(api.impact).toHaveBeenCalledTimes(initial.impact);
  expect(api.modules).toHaveBeenCalledTimes(initial.modules);
  await userEvent.click(screen.getByRole('tab', { name: 'Skills Radar' }));
  await waitFor(() => expect(latest.ready).toBe(true));
  expect(api.impact).toHaveBeenCalledTimes(initial.impact + 1);
  expect(api.modules).toHaveBeenCalledTimes(initial.modules + 1);
  expect(api.radar).toHaveBeenCalledTimes(initial.radar + 1);
  await userEvent.click(screen.getByRole('tab', { name: 'Welcome' }));
  expect(api.impact).toHaveBeenCalledTimes(initial.impact + 1);
  await userEvent.click(screen.getByRole('tab', { name: 'Your Modules' }));
  await screen.findByText('Synthetic schedule pending');
  await waitFor(() => expect(latest.ready).toBe(true));
  expect(api.impact).toHaveBeenCalledTimes(initial.impact + 2);
  expect(api.request).toHaveBeenCalledTimes(1);
  await userEvent.click(screen.getByRole('tab', { name: 'Welcome' }));
  await userEvent.click(screen.getByRole('tab', { name: 'Your Modules' }));
  await waitFor(() => expect(api.request).toHaveBeenCalledTimes(2));
  expect(api.read).toHaveBeenCalledTimes(initial.answers);
});

it.each(['learner', 'staff'] as const)('keeps %s progress and saved answers visible during delayed step-only refreshes', async (mode) => {
  const clock = vi.spyOn(Date, 'now').mockReturnValue(Date.now());
  onTestFinished(() => clock.mockRestore());
  const index = catalogueIndex();
  api.layout.mockResolvedValue({ version: 11, layout: { ...defaultLayout(), programmeModules: index.modules,
    skillsRadarCatalogues: index.catalogues, programmeSuitability: confirmedMe.configuration } });
  function StepRefreshJourney() {
    const { steps } = useWizard();
    const [stepId, setStepId] = useState('introduction');
    const currentIndex = steps.findIndex(step => step.slug === stepId);
    if (currentIndex < 0) throw new Error(`Missing wizard step in refresh test: ${stepId}`);
    return <>
      <button onClick={() => setStepId('introduction')}>Open unrelated step</button>
      <button onClick={() => setStepId('skills-radar')}>Open Skills Radar step</button>
      <button onClick={() => setStepId('your-modules')}>Open Your Modules step</button>
      <WizardShell currentIndex={currentIndex} mode={mode} onNavigateStep={target => setStepId(steps[target].slug)} onFinish={async () => {}} />
      <Observe />
    </>;
  }
  render(<ToastProvider><WizardProvider userId="41" board={board}><StepRefreshJourney /></WizardProvider></ToastProvider>);
  await waitFor(() => expect(latest.ready).toBe(true));
  const rail = within(screen.getByRole('navigation', { name: 'Enrolment progress' }));
  const progress = rail.getByText(/of \d+ required steps complete/).textContent;
  const tabStatuses = screen.getAllByRole('tab', { name: /Welcome|Before You Begin|ILR|Policies/ })
    .map(tab => tab.textContent?.endsWith('Complete'));
  const answers = structuredClone(latest.draft.skillsRadar.assessments);
  const initialReads = api.read.mock.calls.length;
  const initialImpactReads = api.impact.mock.calls.length;
  const lastImpact = latest.radarImpact;
  for (const label of ['Open Skills Radar step', 'Open Your Modules step', 'Open Skills Radar step', 'Open Your Modules step']) {
    await userEvent.click(screen.getByRole('button', { name: 'Open unrelated step' }));
    let finishImpact!: (value: unknown) => void;
    let finishModules!: (value: unknown) => void;
    let finishCatalogue!: (value: unknown) => void;
    api.impact.mockImplementationOnce(() => new Promise(resolve => { finishImpact = resolve; }));
    api.modules.mockImplementationOnce(() => new Promise(resolve => { finishModules = resolve; }));
    api.radar.mockImplementationOnce(() => new Promise(resolve => { finishCatalogue = resolve; }));
    const previousReads = api.impact.mock.calls.length;
    // Exercise a real refresh after the 30-second re-entry cache expires.
    clock.mockReturnValue(Date.now() + 30_001);
    await userEvent.click(screen.getByRole('button', { name: label }));
    await waitFor(() => expect(api.impact).toHaveBeenCalledTimes(previousReads + 1));
    act(() => latest.refreshLearningStep());
    expect(api.impact).toHaveBeenCalledTimes(previousReads + 1);
    // Requests are still pending: checking only after resolution misses the
    // progress reset reported by the learner.
    expect(latest.ready).toBe(true);
    expect(latest.radarImpact).toBe(lastImpact);
    expect(screen.queryByText(/Loading your answers/)).not.toBeInTheDocument();
    expect(rail.getByText(progress!)).toBeVisible();
    expect(screen.getAllByRole('tab', { name: /Welcome|Before You Begin|ILR|Policies/ })
      .map(tab => tab.textContent?.endsWith('Complete'))).toEqual(tabStatuses);
    expect(latest.draft.skillsRadar.assessments).toEqual(answers);
    expect(api.read).toHaveBeenCalledTimes(initialReads);
    await act(async () => {
      finishImpact(lastImpact);
      finishModules({ ...pcpModules(), selectedProgramme: 'ME_L4' });
      finishCatalogue({ programmeId: 'ME_L4', catalogue: addedCatalogue(), token: 'signed:ME_L4', pinned: false });
    });
    expect(latest.ready).toBe(true);
  }
  expect(api.impact).toHaveBeenCalledTimes(initialImpactReads + 4);
});

it('does not invalidate learning data or readiness after saving an unrelated wizard field', async () => {
  render(page());
  await waitFor(() => expect(latest.ready).toBe(true));
  const count = api.impact.mock.calls.length;
  act(() => latest.setSection('cvJob', { ...latest.draft.cvJob, experienceText: 'Unsaved synthetic CV' }));
  await userEvent.click(screen.getByRole('button', { name: 'Save answers' }));
  await waitFor(() => expect(latest.ilrSavedAt).toBe('saved'));
  expect(api.impact).toHaveBeenCalledTimes(count);
  expect(latest.ready).toBe(true);
  expect(latest.draft.cvJob.experienceText).toBe('Unsaved synthetic CV');
});

it('omits the read-only ratings when staff save another wizard section', async () => {
  const record = setup('ME_L4').records[0];
  api.read.mockResolvedValue({ answers: null, draft: { skillsRadar: { assessments: {
    [record.id]: { ksbId: record.id, level: 'mastery', evidenceFiles: [], actionPlan: null },
  } } }, meta: { updatedAt: '' } });
  render(page(true));
  await waitFor(() => expect(latest.ready).toBe(true));
  expect(latest.draft.skillsRadar.assessments[record.id].level).toBe('mastery');
  act(() => latest.setSection('cvJob', { ...latest.draft.cvJob, experienceText: 'Staff review' }));
  await userEvent.click(screen.getByRole('button', { name: 'Save answers' }));
  await waitFor(() => expect(api.write).toHaveBeenCalledOnce());
  expect(api.write.mock.calls[0][3]).not.toHaveProperty('skillsRadar');
});

it('refreshes learning data on entry without waiting for unrelated queued saves or adding a second refresh after save', async () => {
  const index = catalogueIndex();
  api.layout.mockResolvedValue({ version: 11, layout: { ...defaultLayout(), programmeModules: index.modules,
    skillsRadarCatalogues: index.catalogues, programmeSuitability: confirmedMe.configuration } });
  render(<ToastProvider><WizardProvider userId="41" board={board}><Journey /></WizardProvider></ToastProvider>);
  await waitFor(() => expect(latest.ready).toBe(true));
  let finishSave!: (value: unknown) => void;
  api.write.mockImplementationOnce(() => new Promise(resolve => { finishSave = resolve; }));
  act(() => latest.setSection('cvJob', { ...latest.draft.cvJob, experienceText: 'Preserve this queued answer' }));
  let saving!: Promise<void>;
  act(() => { saving = latest.saveIlr(); });
  await waitFor(() => expect(api.write).toHaveBeenCalledTimes(1));
  const previousImpactReads = api.impact.mock.calls.length;
  await userEvent.click(screen.getByRole('tab', { name: 'Your Modules' }));
  await screen.findByText('Synthetic schedule pending');
  expect(api.request).toHaveBeenCalledTimes(1);
  expect(api.impact).toHaveBeenCalledTimes(previousImpactReads + 1);
  await act(async () => { finishSave({ meta: { updatedAt: 'queued-save-complete' } }); await saving; });
  await screen.findByText('Synthetic schedule pending');
  expect(api.request).toHaveBeenCalledTimes(1);
  expect(api.impact).toHaveBeenCalledTimes(previousImpactReads + 1);
  expect(latest.draft.cvJob.experienceText).toBe('Preserve this queued answer');
});

it('refreshes only the module impact after a screening rule save in the same tab', async () => {
  render(page());
  await screen.findByRole('region', { name: 'Your prior knowledge by module' });
  await waitFor(() => expect(api.impact).toHaveBeenCalled());
  const impactRequests = api.impact.mock.calls.length;
  const catalogueRequests = api.radar.mock.calls.length;
  act(() => window.dispatchEvent(new Event(SCREENING_RULE_CHANGED)));
  await waitFor(() => expect(api.impact).toHaveBeenCalledTimes(impactRequests + 1));
  expect(api.radar).toHaveBeenCalledTimes(catalogueRequests);
});

it.each(['ME_L4', 'MM_L6', 'APM_L4', 'PCP_L6'] as ProgrammeId[])('renders a new imported %s catalogue with dynamic module/global progress and no curriculum fallback', async (pid) => {
  const catalogue = setup(pid);
  render(page());
  await screen.findByRole('region', { name: 'Your prior knowledge by module' });
  await waitFor(() => expect(latest.draft.skillsRadar.programmeKsbIds).toHaveLength(catalogue.records.length));
  expect(screen.getByText(`0 of ${catalogue.records.length}`)).toBeVisible();
  expect(BUILTIN_ITEMS['block.skillsRadar'].missing!(latest.draft, true)).toEqual([`${catalogue.records.length} competencies not yet rated`]);
  expect(within(screen.getByRole('region', { name: 'Your prior knowledge by module' })).getAllByRole('article').length).toBeGreaterThan(0);
  let visibleTotal = 0;
  for (const label of ['Knowledge', 'Skills', 'Behaviours']) {
    await userEvent.click(screen.getByRole('tab', { name: label }));
    visibleTotal += screen.queryAllByRole('button', { name: /^Answer [KSB]\d+$/ }).length;
  }
  expect(visibleTotal).toBe(catalogue.records.length);
  expect(api.profile).not.toHaveBeenCalled(); expect(api.write).not.toHaveBeenCalled();
});

it('keeps published KSB questions even when the current local module coverage excludes one', async () => {
  const catalogue = setup('ME_L4');
  const modules = ['marketing-impact', 'social-media', 'martech'].map((id) => ({
    id, name: id, status: 'ready', ksbs: catalogue.records.filter((record) => record.code !== 'K99' &&
      (record.moduleKeys ?? (record.moduleKey ? [record.moduleKey] : [])).includes(id)).map((record) => ({
      id: record.id, code: record.code, description: record.description, kind: record.kind,
      standard: 'ST0596', standardVersion: '1.0', weight: { total_weight: '40', mapping_count: 1 },
    })),
  }));
  api.impact.mockResolvedValue({ status: 'ready', programmeId: 'ME_L4', modules, savedLevels: {} });
  render(page());
  await waitFor(() => expect(latest.draft.skillsRadar.programmeKsbIds).toHaveLength(34));
  expect(latest.draft.skillsRadar.programmeKsbIds).toContain('radar:ME_L4:K99');
  await userEvent.click(screen.getByRole('tab', { name: 'Knowledge' }));
  expect(screen.getByRole('button', { name: 'Answer K99' })).toBeVisible();
  expect(catalogue.records).toHaveLength(34);
});

it('keeps pinned 33-question history after a 34-question publication, refresh and staff read-only View', async () => {
  const old = setup('ME_L4', false);
  const ratings: Record<string, KsbAssessment> = Object.fromEntries(old.records.map((r) => [r.id, { ksbId: r.id, level: 'rarely', note: 'Historical note', evidenceFiles: ['old-proof.pdf'], actionPlan: { text: 'Keep' } }]));
  api.read.mockResolvedValue({ answers: null, draft: { skillsRadar: { standardId: '', catalogueVersions: { ME_L4: old.version }, assessments: ratings } }, meta: { updatedAt: 'old-save' } });
  const first = render(page());
  await screen.findByText('33 of 33');
  await waitFor(() => expect(latest.draft.skillsRadar.programmeKsbIds).toHaveLength(33));
  expect(BUILTIN_ITEMS['block.skillsRadar'].missing!(latest.draft, true)).toEqual([]);
  expect(latest.draft.skillsRadar.assessments).toEqual(ratings);
  first.unmount();
  render(page(true));
  await screen.findByText('33 of 33');
  await userEvent.click(screen.getAllByRole('button', { name: /^View [KSB]\d+$/ })[0]);
  const dialog = within(screen.getByRole('dialog'));
  expect(dialog.getByLabelText(/Add a note/)).toHaveValue('Historical note');
  expect(dialog.getByText('old-proof.pdf')).toBeVisible();
  expect(dialog.getAllByRole('radio')).toHaveLength(9);
  dialog.getAllByRole('radio').forEach((r) => expect(r).toBeDisabled());
  expect(api.write).not.toHaveBeenCalled();
});

it('uses the existing Answer modal and saves signed version metadata without changing prior evidence or other wizard answers', async () => {
  const catalogue = setup('ME_L4'); const existing = catalogue.records[0];
  const answer = { ksbId: existing.id, level: 'rarely', note: 'Keep prior note', evidenceFiles: ['keep.pdf'], actionPlan: { text: 'Keep plan' } };
  const originalCv = { experienceText: 'Saved CV' };
  let storedDraft: Record<string, unknown> = {
    skillsRadar: { standardId: '', assessments: { [existing.id]: answer } },
    cvJob: originalCv,
  };
  let updatedAt = 'old';
  const readStoredDraft = () => ({ answers: null, draft: structuredClone(storedDraft), meta: { updatedAt } });
  api.read.mockImplementation(async () => readStoredDraft());
  // Model the API contract so a fresh mount reads the result of this save.
  api.write.mockImplementationOnce(async (_kind, _id, _answers, incoming: Record<string, unknown>, options?: { mergeDraft?: boolean }) => {
    storedDraft = options?.mergeDraft ? { ...storedDraft, ...structuredClone(incoming) } : structuredClone(incoming);
    updatedAt = 'saved';
    return readStoredDraft();
  });
  const first = render(page());
  await screen.findByText(`1 of ${catalogue.records.length}`);
  const next = catalogue.records[1];
  const newAnswer: KsbAssessment = { ...answer, ksbId: next.id, level: 'occasionally' };
  act(() => latest.setSection('skillsRadar', { ...latest.draft.skillsRadar, assessments: { ...latest.draft.skillsRadar.assessments, [next.id]: newAnswer } }));
  await userEvent.click(screen.getByRole('button', { name: 'Save answers' }));
  await waitFor(() => expect(latest.ilrSavedAt).toBe('saved'));
  expect(api.write).toHaveBeenCalledTimes(1);
  const [, , answers, saved, options] = api.write.mock.calls[0];
  expect(options).toMatchObject({ mergeDraft: true });
  expect(answers).toBeUndefined();
  expect(Object.keys(saved)).toEqual(['skillsRadar']);
  expect(saved).not.toHaveProperty('cvJob');
  expect(saved.skillsRadar.catalogueToken).toBe('signed:ME_L4');
  expect(saved.skillsRadar.assessments[existing.id]).toEqual(answer);
  expect(saved.skillsRadar.assessments[next.id]).toEqual(newAnswer);
  expect(saved.skillsRadar).not.toHaveProperty('programmeKsbIds');

  const readsBeforeReload = api.read.mock.calls.length;
  first.unmount();
  render(page());
  await screen.findByText(`2 of ${catalogue.records.length}`);
  expect(api.read).toHaveBeenCalledTimes(readsBeforeReload + 1);
  expect(latest.draft.cvJob).toMatchObject(originalCv);
  expect(latest.draft.skillsRadar.assessments[existing.id]).toEqual(answer);
  expect(latest.draft.skillsRadar.assessments[next.id]).toEqual(newAnswer);
  await userEvent.click(screen.getByRole('button', { name: 'Continue assessment' }));
  const dialog = within(screen.getByRole('dialog'));
  expect(dialog.getAllByRole('radio')).toHaveLength(9);
  await userEvent.click(dialog.getAllByRole('radio')[0]);
  await userEvent.click(dialog.getByRole('button', { name: 'Confirm & next' }));
  expect(screen.getByRole('dialog')).toBeVisible();
  await waitFor(() => expect(api.saveRatings).toHaveBeenCalledOnce());
  expect(api.saveRatings).toHaveBeenCalledWith('apprenticeship', '41',
    expect.objectContaining({ [catalogue.records[2].id]: 'champion' }),
    expect.objectContaining({ catalogueToken: 'signed:ME_L4', layoutVersion: 11 }));
});

it('failed version loads block completion, rather than silently accepting a legacy list with the wrong denominator', async () => {
  api.radar.mockRejectedValue(new Error('Could not load the saved Skills Radar version.'));
  render(page());
  await screen.findByText('Could not load the saved Skills Radar version.');
  expect(BUILTIN_ITEMS['block.skillsRadar'].missing!(latest.draft, true)).toEqual(['Could not load the saved Skills Radar version.']);
  expect(api.profile).not.toHaveBeenCalled(); expect(api.write).not.toHaveBeenCalled();
});

it.each(['ME_L4', 'MM_L6', 'APM_L4', 'PCP_L6'] as ProgrammeId[])(
  'consumes Suitability’s exact embedded curriculum for %s without another mapping request', async pid => {
    const catalogue = setup(pid, false);
    const code = catalogue.records[0].code;
    const prefix = catalogue.records[0].id.match(/^(.+)-[KSB]\d+$/)![1];
    const version = prefix.match(/^(.+)-v(.+)$/)!;
    api.modules.mockResolvedValue({ ...pcpModules(), selectedProgramme: pid, curriculumCoverage: {
      status: 'ready', programmeId: pid, coverageScope: 'cohort', ...{
        minimumQualifyingRating: 5, maximumQualifyingRating: 9, minimumHighRatedHardKsbs: 2 },
      modules: [{ id: 'stable-uuid', name: 'Verified current curriculum', status: 'ready', revisionId: 'pinned-uuid', ksbs: [{
        id: 'ksb-uuid', code, description: 'Pinned question', kind: 'Knowledge', standard: version[1],
        standardVersion: version[2].replaceAll('-', '.'),
        weight: { total_weight: '40', hard_weight: '40', hard_count: 1, mapping_count: 1 },
      }] }], savedLevels: {},
    } });
    render(page(true));
    await waitFor(() => expect(latest.radarImpact?.status).toBe('ready'));
    const row = screen.getByRole('button', { name: `View ${code}` }).closest('[role=row]')!;
    expect(row).toHaveTextContent('Verified current curriculum');
    expect(latest.radarCatalogue?.grouping?.questions).toHaveLength(catalogue.records.length);
    expect(api.impact).not.toHaveBeenCalled();
    expect(api.write).not.toHaveBeenCalled();
  });

it('refreshes the shared modules and removes previous coverage after a confirmed programme change', async () => {
  function state(pid: ProgrammeId, name: string) {
    const record = catalogues()[pid].records[0];
    const version = record.id.match(/^(.+)-v(.+)-[KSB]\d+$/)!;
    return { ...pcpModules(), selectedProgramme: pid, curriculumCoverage: {
      status: 'ready', coverageScope: 'cohort', programmeId: pid, savedLevels: {}, modules: [{
        id: `uuid-${pid}`, name, status: 'ready', revisionId: `pin-${pid}`, ksbs: [{ id: `ksb-${pid}`,
          code: record.code, description: record.description, kind: record.kind, standard: version[1],
          standardVersion: version[2].replaceAll('-', '.'),
          weight: { total_weight: '40', hard_weight: '40', hard_count: 1, mapping_count: 1 } }],
      }] } };
  }
  setup('ME_L4', false);
  api.modules.mockResolvedValue(state('ME_L4', 'Previous verified module'));
  render(page(true));
  await waitFor(() => expect(latest.radarImpact?.programmeId).toBe('ME_L4'));
  expect(screen.getAllByText('Previous verified module').length).toBeGreaterThan(0);
  api.modules.mockResolvedValue(state('MM_L6', 'New verified module'));
  api.radar.mockResolvedValue({ programmeId: 'MM_L6', catalogue: catalogues().MM_L6, token: 'new-token', pinned: false });
  act(() => latest.suitability.accept(confirmedMm));
  await waitFor(() => expect(latest.radarImpact?.programmeId).toBe('MM_L6'));
  expect(screen.queryByText('Previous verified module')).toBeNull();
  expect(screen.getAllByText('New verified module').length).toBeGreaterThan(0);
  expect(api.modules).toHaveBeenCalledTimes(2);
  expect(api.impact).not.toHaveBeenCalled();
  expect(api.write).not.toHaveBeenCalled();
});
