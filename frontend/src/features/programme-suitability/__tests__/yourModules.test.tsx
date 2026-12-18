import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { defaultLayout, layoutForLearner, resolveLayout, visibleSteps } from '@/pages/users/wizard/layout/resolve';
import { missingForStep } from '@/pages/users/wizard/validation';
import type { WizardDraft } from '@/pages/users/types';
import { bindImpactModules, screenModule, screeningRuleFromImpact, type BoundModule, type ModuleImpact } from '../skills-radar/moduleImpact';
import { deliveryOverlap, moduleResults, nextDeliveryOptions, permittedOfferings, reconcileProposal, type Offering, type YourModulesData } from '../your-modules/model';
import { invalidateCachedResource } from '@/api/cachedRequest';

const mock = vi.hoisted(() => ({ request: vi.fn(), cohortReview: vi.fn(), acknowledgeReview: vi.fn(), wizard: {} as any,
  cached: undefined as YourModulesData | undefined }));
vi.mock('../api', () => ({ request: mock.request, getCohortReview: mock.cohortReview, peekCohortReview: () => undefined,
  getYourModules: (_kind: string, learnerId: string) => mock.request(`/enrolment_api/programme-suitability/apprenticeship/${learnerId}/your-modules/`),
  peekYourModules: () => mock.cached, hasFreshYourModules: () => Boolean(mock.cached),
  acknowledgeCohortReview: mock.acknowledgeReview }));
vi.mock('@/features/personal-calendar/PersonalLearningCalendar', () => ({ PersonalLearningCalendar: () => null }));
vi.mock('@/pages/users/wizard/WizardContext.helpers', () => ({ useWizard: () => mock.wizard }));
import YourModules from '@/pages/users/wizard/steps/YourModules';

let data: YourModulesData;
let impact: ModuleImpact;
let bound: BoundModule[];
it('displays the persisted submitted proposal under review without reconciling or editing it', async () => {
  data.proposalStatus = 'under_review';
  data.submittedProposal = { contextKey: 'persisted-old-context', complete: true,
    selections: [{ moduleId: 'technology', deliveryId: 'technology-alternative' }] };
  render(<YourModules />);
  await screen.findByText('Training Plan Under Review');
  expect(screen.getByText('Your modules will be assigned once your assessor has reviewed and approved your training plan.')).toBeInTheDocument();
  const card = screen.getByTestId('offering-technology-alternative');
  expect(within(card).getByRole('radio')).toHaveAttribute('aria-checked', 'true');
  expect(within(card).getByRole('radio')).toBeDisabled();
  fireEvent.click(card);
  expect(mock.wizard.setSection).not.toHaveBeenCalledWith('yourModulesProposal', expect.anything());
  expect(screen.queryByText('One delivery option per module')).not.toBeInTheDocument();
});
it('shows the approved calendar without stale proposal warnings or selection controls', async () => {
  data.trainingPlanStatus = 'approved';
  data.submittedProposal = { contextKey: 'persisted-old-context', complete: true,
    selections: [{ moduleId: 'technology', deliveryId: 'technology-alternative' }] };
  render(<YourModules />);
  await screen.findByText('Training Plan Approved');
  expect(screen.getByText('Your approved deliveries and scheduled teaching sessions are shown below.')).toBeVisible();
  expect(screen.queryByText(/Potential prior learning:/)).not.toBeInTheDocument();
  expect(screen.queryByText(/Submitted proposal/)).not.toBeInTheDocument();
  expect(screen.queryByTestId('offering-technology-alternative')).not.toBeInTheDocument();
});
afterEach(() => vi.useRealTimers());
const offering = (id: string, moduleId: string, cohortId: string, start: string): Offering => ({
  id, moduleId, cohortId, programmeId: 'programme-uuid', cohortName: cohortId === 'home' ? 'February 2027' : 'October 2026',
  groupName: `Genuine group ${id}`, groupId: `group-${id}`, start, end: '2028-02-20',
  home: cohortId === 'home', extendsWindow: true,
});

beforeEach(() => {
  invalidateCachedResource('your-modules-proposal');
  vi.resetAllMocks();
  mock.cached = undefined;
  mock.cohortReview.mockResolvedValue(null);
  data = { status: 'ready', version: 7, selectedProgramme: 'ME_L4', programmeId: 'programme-uuid',
    programmeName: 'Confirmed programme', homeCohort: { id: 'home', name: 'February 2027', start: '2027-01-05', end: '2028-01-20' },
    evaluatedOn: '2026-11-27', modules: [
      { id: 'planning', name: 'Planning', weeks: 20, revisionIds: ['revision-planning'] },
      { id: 'social', name: 'Social Media', weeks: 14, revisionIds: ['revision-social'] },
      { id: 'technology', name: 'Technology', weeks: 15, revisionIds: ['revision-technology'] },
    ], offerings: [
      offering('planning-home', 'planning', 'home', '2027-02-01'), offering('planning-alternative', 'planning', 'early', '2027-03-01'),
      offering('social-home', 'social', 'home', '2027-06-01'), offering('social-first', 'social', 'early', '2027-01-05'),
      { ...offering('social-last', 'social', 'later', '2028-01-20'), cohortName: 'June 2027' },
      offering('technology-home', 'technology', 'home', '2027-09-01'), offering('technology-alternative', 'technology', 'later', '2027-10-01'),
    ] };
  data.proposalContext = { contextKey: 'synthetic-context', screening: { planning: 'none', social: 'potential', technology: 'none' },
    excludedModuleIds: ['social'], fixedModuleIds: ['planning'], selectableModuleIds: ['technology'],
    scheduleReady: true, selectionKnown: true };
  for (const item of data.offerings ?? []) item.end = item.moduleId === 'planning' ? '2027-06-20'
    : item.moduleId === 'social' ? '2027-09-26' : '2028-01-04';
  for (const item of data.offerings ?? []) if (item.end < item.start) item.end = item.start;
  impact = { status: 'ready', programmeId: 'ME_L4', minimumQualifyingRating: 5, maximumQualifyingRating: 9,
    minimumHighRatedHardKsbs: 2, savedLevels: { 'question-1': 'mastery', 'question-2': 'consistently' },
    modules: data.modules.map(module => ({ id: `academic-${module.id}`, name: module.name,
      status: 'ready', catalogueModuleId: module.id, revisionId: `revision-${module.id}`, ksbs: [1, 2].map(index => ({
        id: `ksb-${index}`, code: `K${index}`, description: `Synthetic ${index}`, kind: 'Knowledge', standard: 'ST0596', standardVersion: '1.0',
        weight: { total_weight: '10', hard_weight: module.id === 'social' ? '10' : '0', hard_count: module.id === 'social' ? 1 : 0, mapping_count: 1 },
      })) })) };
  bound = impact.modules.map(module => ({ id: module.id, title: module.name, impact: module,
    questions: module.ksbs.map((ksb, index) => ({ id: `question-${index + 1}`, codes: [ksb.code] } as any)) }));
  mock.wizard = { userId: '41', isCommercial: false, ilrSavedAt: '', radarImpact: impact, radarBoundModules: bound,
    board: { programme: { name: 'ME_L4', cohort: 'home' } }, registerStepLeaveGuard: () => () => {},
    draft: {
      yourModulesProposal: null,
      skillsRadar: { assessments: Object.fromEntries(
        Object.entries(impact.savedLevels!).map(([id, level]) => [id, { level }]),
      ) },
    },
    readOnly: false,
    retryRadarImpact: vi.fn(), suitability: { state: { selectedProgramme: 'ME_L4', recommendedProgramme: 'MM_L6' } },
    setSection: vi.fn(), saveIlr: vi.fn(), saveModules: vi.fn() };
  mock.request.mockResolvedValue(data);
});

it('renders an immediate revisit from the module snapshot while the refresh is pending', () => {
  mock.cached = data;
  mock.request.mockImplementation(() => new Promise(() => {}));
  mock.cohortReview.mockImplementation(() => new Promise(() => {}));
  render(<YourModules />);
  expect(screen.getByTestId('offering-planning-home')).toBeVisible();
  expect(screen.getByText('Checking current module information…')).toBeVisible();
  for (const radio of screen.getAllByRole('radio')) expect(radio).toBeDisabled();
  expect(mock.request).toHaveBeenCalledTimes(1);
});

it('requires an explicit review of the new cohort before Finish can continue', async () => {
  const marker = { status: 'pending', reason: 'intake_window_closed',
    previous: { cohortId: 'old', cohortName: 'October 2026' },
    current: { cohortId: 'home', cohortName: 'February 2027' },
    skillsRadarReviewed: true, yourModulesReviewed: false };
  mock.cohortReview.mockResolvedValue(marker);
  mock.acknowledgeReview.mockResolvedValue({ ...marker, status: 'reviewed', yourModulesReviewed: true });
  render(<YourModules />);
  const confirmation = await screen.findByRole('button', { name: 'Confirm Your Modules review' });
  expect(confirmation).toBeEnabled();
  expect(screen.getByText(/Your cohort changed from October 2026 to February 2027/)).toBeInTheDocument();
  fireEvent.click(confirmation);
  await waitFor(() => expect(mock.acknowledgeReview).toHaveBeenCalledWith('41', 'yourModules', 'home'));
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Confirm Your Modules review' })).toBeNull());
});

it('registers Your Modules immediately after Skills Radar and before Inclusion', () => {
  const steps = visibleSteps(layoutForLearner(defaultLayout(), false));
  expect(steps.some(step => step.slug === 'personal-details')).toBe(false);
  const radarIndex = steps.findIndex(step => step.slug === 'skills-radar');
  expect(steps.slice(radarIndex, radarIndex + 3).map(step => step.slug)).toEqual(['skills-radar', 'your-modules', 'inclusion']);
});

it.each(['none', 'unavailable'] as const)('keeps the home schedule with no proposal or extra confirmation for %s screening', async result => {
  data.proposalContext = { ...data.proposalContext!, screening: { planning: result, social: result, technology: result },
    excludedModuleIds: [], fixedModuleIds: ['planning', 'social', 'technology'], selectableModuleIds: [] };
  render(<YourModules />);
  await screen.findByTestId('offering-social-home');
  expect(screen.getByTestId('offering-planning-home')).toBeVisible();
  expect(screen.getByTestId('offering-technology-home')).toBeVisible();
  expect(screen.queryByTestId('offering-technology-alternative')).not.toBeInTheDocument();
  expect(screen.queryByTestId('offering-social-first')).not.toBeInTheDocument();
  expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
  expect(screen.queryByText(/Choose your module order/)).not.toBeInTheDocument();
  expect(screen.queryByText(/formal Training Plan until RPL/)).not.toBeInTheDocument();
  expect(mock.wizard.setSection).not.toHaveBeenCalledWith('yourModulesProposal', expect.anything());
});

it('gates Your Modules only when verified screening requires the alternative workflow', () => {
  const layout = defaultLayout();
  const index = visibleSteps(layout).findIndex(step => step.slug === 'your-modules');
  expect(missingForStep(index, {} as WizardDraft, layout)).toEqual(['Review Your Modules and continue']);
  expect(missingForStep(index, { yourModulesSelectionRequired: false } as WizardDraft, layout)).toEqual(['Review Your Modules and continue']);
  expect(missingForStep(index, { yourModulesSelectionRequired: true } as WizardDraft, layout))
    .toContain('Choose and save the remaining modules and deliveries');
  expect(missingForStep(index, { yourModulesSelectionRequired: true,
    yourModulesProposal: { contextKey: 'verified', selections: [], complete: true } } as WizardDraft, layout)).toEqual(['Review Your Modules and continue']);
  expect(missingForStep(index, { completedContentSteps: { 'your-modules': true }, yourModulesSelectionRequired: true,
    yourModulesProposal: { contextKey: 'verified', selections: [], complete: true } } as unknown as WizardDraft, layout)).toEqual([]);
});

it('keeps old pinned journeys and their progress denominator unchanged until explicitly enabled and published', () => {
  const old = defaultLayout(); old.steps = old.steps.filter(step => step.slug !== 'your-modules');
  const original = structuredClone(old);
  const resolved = resolveLayout(old);
  expect(visibleSteps(layoutForLearner(resolved, false)).map(step => step.slug)).not.toContain('your-modules');
  expect(resolved.steps.find(step => step.slug === 'your-modules')?.hidden).toBe(true);
  expect(old).toEqual(original);
  resolved.steps.find(step => step.slug === 'your-modules')!.hidden = false;
  expect(visibleSteps(layoutForLearner(resolveLayout(resolved), false)).map(step => step.slug)).toContain('your-modules');
});

it('reuses the exact existing module-level calculator with saved answers and configured thresholds', () => {
  const result = moduleResults(data, impact, bound);
  const record = bound[1].impact!;
  const answers = Object.fromEntries(Object.entries(impact.savedLevels!).map(([id, level]) => [id, { ksbId: id, level, evidenceFiles: [], actionPlan: null }])) as any;
  expect(result.results.get('social')).toBe(screenModule(record, answers, new Map([['K1', 'question-1'], ['K2', 'question-2']]), screeningRuleFromImpact(impact)).status);
  expect([...result.results.values()]).toEqual(['none', 'potential', 'none']);
  impact.minimumHighRatedHardKsbs = 3;
  expect(moduleResults(data, impact, bound).results.get('social')).toBe('none');
});

it('preserves a potential indication from Skills Radar even when another saved KSB is unrated', () => {
  bound[1].impact!.ksbs.push({ ...bound[1].impact!.ksbs[0], id: 'unrated-ksb', code: 'K3' });
  expect(moduleResults(data, impact, bound).results.get('social')).toBe('potential');
});

it('shows only home schedules when no module is flagged', () => {
  for (const module of data.modules) expect(permittedOfferings(data, module.id, false).map(row => row.cohortId)).toEqual(['home']);
});

it('allows eligible alternatives for every applicable module when any module has a verified indication', () => {
  const { modules, results } = moduleResults(data, impact, bound);
  const allowAlternatives = modules.some(module => results.get(module.id) === 'potential');
  expect(permittedOfferings(data, 'planning', allowAlternatives).map(row => row.id)).toEqual(['planning-home', 'planning-alternative']);
  expect(permittedOfferings(data, 'social', allowAlternatives).map(row => row.id)).toEqual(['social-home', 'social-first', 'social-last']);
  expect(permittedOfferings(data, 'technology', allowAlternatives).map(row => row.id)).toEqual(['technology-home', 'technology-alternative']);
});

it.each(['2027-01-05', '2027-02-01', '2028-01-20'])('includes an alternative starting on %s using actual inclusive dates, not the cohort label', start => {
  data.offerings = [offering('boundary', 'social', 'alternative', start)];
  data.offerings[0].end = start;
  expect(permittedOfferings(data, 'social', true)).toHaveLength(1);
});

it.each(['2027-01-04', '2028-01-21'])('excludes alternatives starting outside the home window: %s', start => {
  data.offerings = [offering('outside', 'social', 'alternative', start)];
  expect(permittedOfferings(data, 'social', true)).toEqual([]);
});

it('excludes already-started alternatives but preserves started home teaching', () => {
  data.evaluatedOn = '2027-06-02';
  expect(permittedOfferings(data, 'social', true).map(row => row.id)).toEqual(['social-home', 'social-last']);
});

it('requires stable programme and module identities rather than similar module names', () => {
  impact.programmeId = 'MM_L6';
  expect(moduleResults(data, impact, bound).results.get('social')).toBe('unavailable');
  impact.programmeId = 'ME_L4';
  bound[1].impact!.catalogueModuleId = 'unrelated-module';
  expect(moduleResults(data, impact, bound).results.get('social')).toBe('unavailable');
  data.offerings!.push({ ...offering('foreign', 'social', 'alternative', '2027-03-01'), programmeId: 'another-programme' });
  expect(permittedOfferings(data, 'social', true).some(row => row.id === 'foreign')).toBe(false);
});

it('offers the home delivery after a middle exclusion and persists a completed valid choice', () => {
  const context = data.proposalContext!;
  expect(nextDeliveryOptions(data, context, []).map(item => item.id)).toEqual(['technology-home', 'technology-alternative']);
  const proposal = reconcileProposal(data, context, { contextKey: context.contextKey,
    selections: [{ moduleId: 'technology', deliveryId: 'technology-home' }], complete: false });
  expect(proposal.complete).toBe(true);
  expect(proposal.selections).toHaveLength(1);
});

it('supports either order after first exclusion and clears a later overlapping choice', () => {
  const context = { ...data.proposalContext!, excludedModuleIds: ['planning'], fixedModuleIds: [],
    selectableModuleIds: ['social', 'technology'] };
  expect(new Set(nextDeliveryOptions(data, context, []).map(item => item.moduleId))).toEqual(new Set(['social', 'technology']));
  const proposal = reconcileProposal(data, context, { contextKey: context.contextKey,
    selections: [{ moduleId: 'technology', deliveryId: 'technology-home' },
      { moduleId: 'social', deliveryId: 'social-home' }], complete: true });
  expect(proposal.selections).toEqual([{ moduleId: 'technology', deliveryId: 'technology-home' }]);
  expect(proposal.complete).toBe(false);
});

it('rejects unmapped catalogue alternatives and clears a saved choice when its context changes', () => {
  data.offerings!.push({ ...offering('unmapped', 'other-module', 'early', '2027-10-10'), academicModuleId: null });
  const context = data.proposalContext!;
  expect(nextDeliveryOptions(data, context, []).some(item => item.id === 'unmapped')).toBe(false);
  const proposal = reconcileProposal(data, context, { contextKey: 'old-context',
    selections: [{ moduleId: 'technology', deliveryId: 'technology-home' }], complete: true });
  expect(proposal.selections).toEqual([]);
  expect(proposal.complete).toBe(false);
});

it('selects a real delivery from the timeline through the same saved wizard proposal', async () => {
  render(<YourModules />);
  const block = await screen.findByTestId('offering-technology-home');
  fireEvent.click(within(block).getByRole('radio'));
  expect(mock.wizard.setSection).toHaveBeenCalledWith('yourModulesProposal', {
    contextKey: 'synthetic-context',
    selections: [{ moduleId: 'technology', deliveryId: 'technology-home' }],
    complete: true,
  });
});

it('refreshes changed saved Radar levels but does not refetch for selection-only saves', async () => {
  mock.wizard.ilrSavedAt = 'first';
  mock.wizard.draft.skillsRadar = { assessments: { K1: { level: 'never' } } };
  mock.wizard.radarImpact = { ...impact, savedLevels: { K1: 'never' } };
  const view = render(<YourModules />);
  await screen.findByRole('table', { name: '' });
  expect(mock.request).toHaveBeenCalledOnce();
  mock.wizard.draft.skillsRadar.assessments.K1.level = 'mastery';
  view.rerender(<YourModules />);
  expect(mock.request).toHaveBeenCalledOnce();
  mock.wizard.ilrSavedAt = 'second';
  mock.wizard.savedRadarAssessments = { K1: { level: 'mastery' } };
  view.rerender(<YourModules />);
  await waitFor(() => expect(mock.request).toHaveBeenCalledTimes(2));
  await screen.findByRole('table', { name: '' });
  mock.wizard.ilrSavedAt = 'third';
  view.rerender(<YourModules />);
  expect(mock.request).toHaveBeenCalledTimes(2);
});

it('explains when all later real deliveries overlap a fixed module', async () => {
  data.offerings = data.offerings!.filter(item => item.moduleId !== 'technology');
  render(<YourModules />);
  expect(await screen.findByText(/No suitable delivery is available/)).toBeVisible();
  expect(screen.getByText('0 of 1 remaining modules selected')).toBeVisible();
});

it('uses the current verified screening after a revision change and removes provisional RPL from the proposed schedule', async () => {
  data.modules[1].revisionIds = ['older-published-revision'];
  bound[1].impact!.revisionId = 'new-home-revision';
  render(<YourModules />);
  const table = await screen.findByRole('table', { name: '' });
  expect(within(table).queryByText('Social Media')).not.toBeInTheDocument();
  expect(screen.getByText(/Potential prior learning: Social Media/)).toBeVisible();
  expect(screen.queryByTestId('offering-social-home')).not.toBeInTheDocument();
  expect(screen.queryByTestId('offering-planning-alternative')).not.toBeInTheDocument();
  expect(screen.getByTestId('offering-planning-home')).toBeVisible();
});

it('does not offer unverified other-cohort module identities as substitutes', async () => {
  data.alternativeModules = [{ id: 'new-instance', name: 'Current other-cohort module', weeks: 8 }];
  data.offerings!.push(offering('new-delivery', 'new-instance', 'early', '2027-05-01'));
  const view = render(<YourModules />);
  const table = await screen.findByRole('table', { name: '' });
  expect(within(table).queryByText('Current other-cohort module')).not.toBeInTheDocument();
  expect(screen.queryByTestId('offering-new-delivery')).not.toBeInTheDocument();
  expect(within(table).queryByText('Social Media')).not.toBeInTheDocument();
  view.rerender(<YourModules />);
  expect(screen.queryByTestId('offering-new-delivery')).not.toBeInTheDocument();
  expect(screen.queryByTestId('offering-social-home')).not.toBeInTheDocument();
});

it('keeps current other-cohort instances inside the same programme and date window', async () => {
  data.alternativeModules = [{ id: 'new-instance', name: 'Current other-cohort module', weeks: 8 }];
  data.offerings!.push(
    offering('outside', 'new-instance', 'early', '2027-01-04'),
    offering('past', 'new-instance', 'early', '2027-02-01'),
    { ...offering('foreign', 'new-instance', 'early', '2027-05-01'), programmeId: 'other-programme' });
  data.evaluatedOn = '2027-04-01';
  render(<YourModules />);
  await screen.findByRole('table', { name: '' });
  for (const id of ['outside', 'past', 'foreign']) expect(screen.queryByTestId(`offering-${id}`)).not.toBeInTheDocument();
});

it('does not expand saved PCP elective choices to unverified other-cohort instances', async () => {
  data.requiresModuleSelection = true;
  data.alternativeModules = [{ id: 'unselected', name: 'Unselected elective', weeks: 8 }];
  data.offerings!.push(offering('unselected', 'unselected', 'early', '2027-05-01'));
  render(<YourModules />);
  await screen.findByRole('table', { name: '' });
  expect(screen.queryByTestId('offering-unselected')).not.toBeInTheDocument();
});

it('does not convert unavailable Skills Radar metadata into a negative indication', () => {
  const result = moduleResults(data, null, []);
  expect([...result.results.values()]).toEqual(['unavailable', 'unavailable', 'unavailable']);
  expect(permittedOfferings(data, 'social', false).map(row => row.id)).toEqual(['social-home']);
});

it('keeps saved PCP pathway scope and does not invent optional module choices', () => {
  data.requiresModuleSelection = true;
  impact.modules = impact.modules.slice(0, 2);
  const result = moduleResults(data, impact, [bound[0], bound[1]]);
  expect(result.selectionKnown).toBe(true);
  expect(result.modules.map(module => module.id)).toEqual(['planning', 'social']);
  expect(moduleResults(data, null, []).selectionKnown).toBe(false);
});

it('renders remaining modules, fixed home delivery and selectable later delivery without allocating', async () => {
  const before = structuredClone(data);
  render(<YourModules />);
  const moduleTable = await screen.findByRole('table', { name: '' });
  expect(moduleTable).toBeVisible();
  expect(within(moduleTable).queryByText('Social Media')).not.toBeInTheDocument();
  expect(screen.getByText(/Potential prior learning: Social Media/)).toBeVisible();
  expect(screen.getAllByText('No prior-learning indication')).toHaveLength(2);
  expect(screen.queryByTestId('offering-social-first')).not.toBeInTheDocument();
  expect(screen.queryByTestId('offering-social-last')).not.toBeInTheDocument();
  expect(screen.getByTestId('offering-planning-home')).toHaveTextContent('Fixed');
  expect(screen.queryByTestId('offering-planning-alternative')).not.toBeInTheDocument();
  expect(screen.getByTestId('offering-technology-alternative')).toBeVisible();
  expect(screen.getByTestId('offering-technology-home')).toHaveTextContent('Select delivery');
  expect(screen.queryByText(/Genuine group/)).not.toBeInTheDocument();
  expect(mock.request).toHaveBeenCalledExactlyOnceWith('/enrolment_api/programme-suitability/apprenticeship/41/your-modules/');
  await waitFor(() => expect(mock.wizard.setSection).toHaveBeenCalledWith('yourModulesProposal', expect.objectContaining({ complete: false })));
  expect(mock.wizard.saveIlr).not.toHaveBeenCalled();
  expect(mock.wizard.saveModules).not.toHaveBeenCalled();
  expect(data).toEqual(before);
});

it('revalidates a saved proposal when the server context changes after Skills Radar edits', async () => {
  const view = render(<YourModules />);
  expect(await screen.findByTestId('offering-technology-home')).toBeVisible();
  data.proposalContext = { ...data.proposalContext!, contextKey: 'new-context', screening: { planning: 'none', social: 'none', technology: 'none' },
    excludedModuleIds: [], fixedModuleIds: ['planning', 'social', 'technology'], selectableModuleIds: [] };
  mock.request.mockResolvedValue(data);
  view.unmount();
  render(<YourModules />);
  await screen.findByTestId('offering-social-home');
  expect(screen.getAllByText('No prior-learning indication')).toHaveLength(3);
  expect(screen.queryByText(/Potential prior learning/)).not.toBeInTheDocument();
  expect(screen.queryByRole('combobox', { name: /Select the next module/ })).not.toBeInTheDocument();
});

it('keeps the loaded step on focus, visibility and ordinary saves, and fetches again on re-entry', async () => {
  const view = render(<YourModules />);
  await screen.findByRole('table', { name: '' });
  fireEvent(window, new Event('focus'));
  fireEvent(document, new Event('visibilitychange'));
  fireEvent(window, new Event('online'));
  mock.wizard.ilrSavedAt = 'new-save';
  view.rerender(<YourModules />);
  expect(mock.request).toHaveBeenCalledTimes(1);
  expect(screen.queryByTestId('offering-social-home')).not.toBeInTheDocument();
  expect(screen.queryByText(/Loading Your Modules/)).not.toBeInTheDocument();
  view.unmount();
  mock.request.mockResolvedValue({ ...data, programmeName: 'Updated Programme Structure name' });
  render(<YourModules />);
  expect(await screen.findByText(/Updated Programme Structure name/)).toBeVisible();
  expect(mock.request).toHaveBeenCalledTimes(2);
});

it('preserves verified Potential Prior Learning and alternatives during saving without adding wait messages or timers', async () => {
  vi.useFakeTimers();
  mock.wizard.ilrSaving = true;
  render(<YourModules />);
  await act(async () => { await vi.advanceTimersByTimeAsync(0); });
  expect(screen.getByRole('table', { name: '' })).toBeVisible();
  expect(screen.getByText(/Potential prior learning: Social Media/)).toBeVisible();
  expect(screen.getByTestId('offering-technology-home')).toBeVisible();
  await act(async () => { await vi.advanceTimersByTimeAsync(65_000); });
  expect(screen.getByText(/Potential prior learning: Social Media/)).toBeVisible();
  expect(screen.getByTestId('offering-technology-home')).toBeVisible();
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  expect(screen.queryByText(/waiting for|until saving completes/i)).not.toBeInTheDocument();
  expect(mock.request).toHaveBeenCalledTimes(1);
  expect(screen.queryByText(/Loading Your Modules/)).not.toBeInTheDocument();
});

it('ignores a late response from a step that has already been left', async () => {
  let finishOldRead!: (value: YourModulesData) => void;
  mock.request.mockImplementationOnce(() => new Promise(resolve => { finishOldRead = resolve; }));
  const first = render(<YourModules />);
  first.unmount();
  mock.wizard.suitability.state.selectedProgramme = 'MM_L6';
  mock.request.mockResolvedValue({ ...data, selectedProgramme: 'MM_L6' });
  render(<YourModules />);
  expect(await screen.findByRole('table', { name: '' })).toBeVisible();
  expect(mock.request).toHaveBeenCalledTimes(2);
  await act(async () => { finishOldRead({ ...data, programmeName: 'Previous step response' }); });
  expect(screen.queryByText(/Previous step response/)).not.toBeInTheDocument();
});

it('keeps individual results accurate when one verified indication opens alternatives for an unavailable module', async () => {
  data.proposalContext!.screening.technology = 'unavailable';
  render(<YourModules />);
  const table = await screen.findByRole('table', { name: '' });
  expect(within(table).getByText('Technology').closest('tr')).toHaveTextContent('Skills Radar result unavailable');
  expect(screen.getByText(/Potential prior learning: Social Media/)).toBeVisible();
  expect(screen.getByTestId('offering-technology-alternative')).toBeVisible();
  expect(screen.getByText(/An unavailable result is not a negative assessment/)).toBeVisible();
});

it('shows accurate missing schedules and unpublished prerequisites without fake data', async () => {
  data.offerings = [];
  const view = render(<YourModules />);
  expect(await screen.findAllByText(/No published schedule is available/)).toHaveLength(1);
  view.unmount();
  mock.request.mockResolvedValue({ status: 'unavailable', modules: [], message: 'Your permanent home cohort has not been saved.' });
  render(<YourModules />);
  expect(await screen.findByText('Your permanent home cohort has not been saved.')).toBeVisible();
  expect(screen.queryByRole('table')).not.toBeInTheDocument();
});

it('isolates load errors with Retry and supports Admin and Student learner contexts', async () => {
  mock.request.mockRejectedValueOnce(new Error('Synthetic Programme Structure failure'));
  render(<YourModules />);
  expect(await screen.findByRole('alert')).toHaveTextContent('Synthetic Programme Structure failure');
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
  expect(await screen.findByRole('table', { name: '' })).toBeVisible();
  expect(mock.wizard.retryRadarImpact).toHaveBeenCalledOnce();
});

it('rejects an unverified question binding through the existing binder', () => {
  const guarded = bindImpactModules(bound, [], impact, 'ME_L4', 'standard:st0596-v1-0');
  expect(moduleResults(data, impact, guarded).results.get('social')).toBe('unavailable');
});


it.each([
  ['2027-06-10','2027-06-20',true],
  ['2027-01-01','2027-02-28',true],
  ['2027-01-01','2027-03-01',false],
  ['2028-01-01','2028-02-29',true],
  ['2028-01-01','2028-03-01',false],
  ['2027-12-31','2028-02-28',true],
  ['2027-12-31','2028-02-29',false],
] as const)('uses calendar months for inclusive overlap %s to %s', (start,end,allowed) => {
  const interval = {...data.offerings![0],start,end};
  expect(deliveryOverlap(interval,interval)?.allowed).toBe(allowed);
});

it('selects an unverified cross-identity candidate on the timeline, locks its alternative and restores it on deselection', async () => {
  const alternative = data.offerings!.find(item => item.id === 'technology-alternative')!;
  Object.assign(alternative, {moduleId:'another-catalogue-id',academicModuleId:null,requiredModuleId:'technology',
    equivalence:'unverified',revisionId:'another-revision',start:'2027-06-10',end:'2027-09-15'});
  data.alternativeModules=[{id:'another-catalogue-id',name:'Technology alternative',weeks:14}];
  const view=render(<YourModules />);
  const card=await screen.findByTestId('offering-technology-alternative');
  expect(within(card).getByRole('radio')).toBeEnabled();
  expect(card).toHaveTextContent('11-day overlap');
  expect(card).toHaveTextContent('Academic equivalence pending assessor review');
  expect(screen.getByTestId('offering-planning-home')).not.toHaveAttribute('role','radio');
  expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
  fireEvent.click(within(card).getByRole('radio'));
  const saved=mock.wizard.setSection.mock.calls.filter(([key]: [string])=>key==='yourModulesProposal').at(-1)![1];
  expect(saved).toMatchObject({complete:true,selections:[{moduleId:'technology',deliveryId:alternative.id}]});
  mock.wizard.draft.yourModulesProposal=saved;view.rerender(<YourModules />);
  expect(within(card).getByRole('radio')).toHaveAttribute('aria-checked','true');
  await waitFor(() => expect(mock.wizard.saveIlr).toHaveBeenCalledOnce());
  expect(within(screen.getByTestId('offering-technology-home')).getByRole('radio')).toBeDisabled();
  fireEvent.click(screen.getByTestId('offering-technology-home'));
  expect(mock.wizard.draft.yourModulesProposal).toEqual(saved);
  view.unmount();render(<YourModules />);
  const restored=await screen.findByTestId('offering-technology-alternative');
  expect(within(restored).getByRole('radio')).toHaveAttribute('aria-checked','true');
  fireEvent.click(within(restored).getByRole('radio'));
  const cleared=mock.wizard.setSection.mock.calls.filter(([key]:[string])=>key==='yourModulesProposal').at(-1)![1];
  expect(cleared).toMatchObject({complete:false,selections:[]});
});

it('checks every previous interval and retains only the valid prefix after an earlier choice changes', () => {
  const context={...data.proposalContext!,fixedModuleIds:[],excludedModuleIds:['social'],selectableModuleIds:['planning','technology']};
  data.offerings!.find(item=>item.id==='planning-home')!.end='2027-12-31';
  const first={moduleId:'planning',deliveryId:'planning-home'};
  expect(nextDeliveryOptions(data,context,[first]).map(item=>item.id)).not.toContain('technology-home');
  const proposal=reconcileProposal(data,context,{contextKey:context.contextKey,complete:true,selections:[first,
    {moduleId:'technology',deliveryId:'technology-home'}]});
  expect(proposal.selections).toEqual([first]);
  expect(proposal.complete).toBe(false);
});
