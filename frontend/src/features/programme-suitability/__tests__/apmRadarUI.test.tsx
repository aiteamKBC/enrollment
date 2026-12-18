import { useState } from 'react';
import { afterAll, beforeEach, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { KsbAssessment, RagLevel, SkillsRadarState } from '@/pages/users/types';
import type { WizardContextValue } from '@/pages/users/wizard/WizardContext.helpers';
import { COMPETENCE_LEVELS } from '@/mocks/enrolment-console';
import SkillsRadar from '@/pages/users/wizard/steps/SkillsRadar';
import { allocateApmQuestions } from '../skills-radar/associateProjectManager';
import source from '../skills-radar/associate_project_manager_l4_ksb_full_mapping.json';
import { confirmedApm, apmModules, apmProfile } from './apmRadarFixtures';

import { expectPublishedQuestionRows, radarProgress, selectRadarCategory, verifiedModule, savedRadar } from './radarUiAssertions';

const mock = vi.hoisted(() => ({ context: {} as WizardContextValue, profile: [] as typeof apmProfile, write: vi.fn(), fetch: vi.fn() }));
vi.mock('@/pages/users/wizard/WizardContext.helpers', () => ({ useWizard: () => mock.context }));
vi.mock('@/api/curriculum', () => ({ peekKsbProfile: () => ({ results: mock.profile }), fetchKsbProfile: (...args: unknown[]) => mock.fetch(...args) }));
function Harness({ modules = apmModules(), saved = {}, readOnly = false, radarImpact, programme = 'APM_L4' }: {
  modules?: ReturnType<typeof apmModules>; saved?: Record<string, KsbAssessment>; readOnly?: boolean; radarImpact?: WizardContextValue['radarImpact']; programme?: 'APM_L4';
}) {
  const [radar, setRadar] = useState<SkillsRadarState>({ standardId: 'standard:st0310-v1-5', assessments: saved });
  mock.context = { getStepState: () => undefined, setStepState: vi.fn(), registerStepLeaveGuard: () => () => {},
    board: { programme: { name: programme === 'APM_L4' ? 'Associate Project Manager Level 4' : programme } }, draft: { skillsRadar: radar },
    suitability: { state: { ...confirmedApm, selectedProgramme: programme } }, modules: { data: modules, error: '' }, readOnly, radarImpact,
    saveRadarRatings: async (ratings: Record<string, RagLevel>) => {
      const value = savedRadar(radar, ratings);
      mock.write(value);
      setRadar(value);
    } } as unknown as WizardContextValue;
  return <SkillsRadar />;
}
beforeEach(() => {
  vi.clearAllMocks(); mock.profile = apmProfile.map(question => ({ ...question,
    title: source.ksbs.find(ksb => ksb.code === question.codes[0])!.full_description }));
  vi.stubGlobal('AppIcon', ({ className }: { className?: string }) => <i className={className} />);
});
afterAll(() => vi.unstubAllGlobals());

it('shows the published questions once in their categories and displays module status cards', () => {
  render(<Harness />);
  const cards = within(screen.getByRole('region', { name: 'Your prior knowledge by module' }));
  const groups = allocateApmQuestions(apmProfile, apmModules());
  for (const group of groups) {
    const card = cards.getByRole('heading', { name: group.title }).closest('article')!;
    expect(within(card).getByText('Not available yet')).toBeVisible();
  }
  expectPublishedQuestionRows(mock.profile);
  radarProgress(0, mock.profile);
  for (const heading of ['SKILL DESCRIPTION', 'COVERED BY MODULES', 'ANSWER']) {
    expect(screen.getByRole('columnheader', { name: heading })).toBeVisible();
  }
  expect(screen.queryByRole('radio')).toBeNull();
  expect(mock.write).not.toHaveBeenCalled();
  expect(mock.fetch).not.toHaveBeenCalled();
});

it('uses all nine ratings without new notes or evidence and advances to the next question', async () => {
  render(<Harness />);
  await userEvent.click(screen.getByRole('button', { name: 'Answer K1' }));
  const dialog = within(screen.getByRole('dialog'));
  expect(dialog.getAllByRole('radio')).toHaveLength(9);
  for (const level of COMPETENCE_LEVELS) {
    const radio = dialog.getByRole('radio', { name: new RegExp(level.label) });
    await userEvent.click(radio); expect(radio).toBeChecked();
  }
  await userEvent.click(dialog.getByRole('radio', { name: /Champion/ }));
  expect(dialog.getByRole('button', { name: /Confirm & next/i })).toBeEnabled();
  expect(dialog.queryByLabelText(/Add a note/)).toBeNull();
  expect(screen.getByRole('dialog').querySelector('input[type="file"]')).toBeNull();
  expect(mock.write).not.toHaveBeenCalled();
  await userEvent.click(dialog.getByRole('button', { name: /Confirm & next/i }));
  await waitFor(() => expect(mock.write.mock.lastCall?.[0].assessments['st0310-v1-5-K1']).toMatchObject({ ksbId: 'st0310-v1-5-K1', level: 'champion', evidenceFiles: [] }));
  expect(within(screen.getByRole('dialog')).getByText((text) => text.includes(source.ksbs.find((item) => item.code === 'K2')!.full_description))).toBeVisible();
  radarProgress(1, mock.profile);
}, 15000);

it('restores existing flat-layout ratings/notes/evidence/action plans under Project Management Professional without changing source wording', async () => {
  const answer: KsbAssessment = { ksbId: 'st0310-v1-5-S14', level: 'expert', note: 'Previous flat-layout note', evidenceFiles: ['old-apm.pdf'], actionPlan: { text: 'Keep plan' } };
  render(<Harness saved={{ [answer.ksbId]: answer, historical: { ...answer, ksbId: 'historical' } }} />);
  expect(within(screen.getByRole('region', { name: 'Your prior knowledge by module' })).getByText('Project Management Professional')).toBeVisible();
  selectRadarCategory('S14');
  expect(screen.getByText('S14 Identify and monitor project risks and issues; and plan and implement responses to them.')).toBeVisible();
  radarProgress(1, mock.profile);
  await userEvent.click(screen.getByRole('button', { name: 'Edit S14' }));
  const dialog = within(screen.getByRole('dialog'));
  expect(dialog.queryByLabelText(/Add a note/)).toBeNull(); expect(dialog.queryByText('old-apm.pdf')).toBeNull();
  expect(dialog.getByRole('radio', { name: /Expert/ })).toBeChecked();
  await userEvent.click(dialog.getByRole('button', { name: 'Cancel' })); expect(mock.write).not.toHaveBeenCalled();
});

it('reflects a published module name in the coverage summary and KSB cell', () => {
  const modules = apmModules(); modules.configuration.programmes.find((item) => item.id === 'APM_L4')!.modules[0].title = 'Published PMP name';
  modules.configuration.programmes.find((item) => item.id === 'APM_L4')!.modules[0].sessions = 22;
  const definition = modules.configuration.programmes.find(item => item.id === 'APM_L4')!;
  const question = mock.profile.find(item => item.codes[0] === 'K1')!;
  const radarImpact = verifiedModule('APM_L4', definition.modules[0].id, definition.modules[0].title,
    question, 'ST0310', '1.5');
  render(<Harness modules={modules} radarImpact={radarImpact} />);
  expect(within(screen.getByRole('region', { name: 'Your prior knowledge by module' })).getByText('Published PMP name')).toBeVisible();
  const row = screen.getByText(`K1 ${question.title}`).closest('[role="row"]') as HTMLElement;
  expect(within(row).getAllByRole('cell')[1]).toHaveTextContent('Published PMP name');
  const card = screen.getByRole('heading', { name: 'Published PMP name' }).closest('article')!;
  expect(within(card).getByText('No indication yet')).toBeVisible();
  expect(screen.getByRole('button', { name: 'Answer K1' })).toBeVisible();
});

it('reports exact missing KSB codes without rendering a partial or flat fallback', () => {
  mock.profile = apmProfile.filter((ksb) => ksb.codes[0] !== 'K6'); render(<Harness />);
  expect(screen.getByRole('alert')).toHaveTextContent('K6'); expect(screen.queryByRole('button', { name: /^Answer(?: |$)/ })).toBeNull();
});

it('preserves read-only staff review', async () => {
  render(<Harness readOnly />); await userEvent.click(screen.getByRole('button', { name: 'View K1' }));
  const dialog = within(screen.getByRole('dialog'));
  for (const radio of dialog.getAllByRole('radio')) expect(radio).toBeDisabled();
  expect(dialog.getByLabelText(/Add a note/)).toHaveAttribute('readonly'); expect(mock.write).not.toHaveBeenCalled();
});

it('keeps overlapping K1 responses scoped to the APM profile and preserves a historical PCP answer', async () => {
  const own: KsbAssessment = { ksbId: 'st0310-v1-5-K1', level: 'rarely', note: 'APM K1 note', evidenceFiles: ['apm.pdf'], actionPlan: null };
  const foreign: KsbAssessment = { ksbId: 'st0845-v1-1-K1', level: 'expert', note: 'Historical PCP K1', evidenceFiles: ['pcp.pdf'], actionPlan: { text: 'Keep historical plan' } };
  render(<Harness saved={{ [own.ksbId]: own, [foreign.ksbId]: foreign }} />);
  radarProgress(1, mock.profile);
  await userEvent.click(screen.getByRole('button', { name: 'Edit K1' }));
  const dialog = within(screen.getByRole('dialog'));
  expect(dialog.queryByLabelText(/Add a note/)).toBeNull();
  expect(dialog.getByRole('radio', { name: /Rarely/ })).toBeChecked();
  expect(dialog.queryByText('pcp.pdf')).toBeNull();
  await userEvent.click(dialog.getByRole('radio', { name: /Frequently/ }));
  await userEvent.click(dialog.getByRole('button', { name: /Confirm & next/i }));
  await waitFor(() => expect(mock.write).toHaveBeenCalledOnce());
  const saved = mock.write.mock.lastCall![0].assessments;
  expect(saved[own.ksbId]).toMatchObject({ level: 'frequently', note: 'APM K1 note', evidenceFiles: ['apm.pdf'] });
  expect(saved[foreign.ksbId]).toEqual(foreign);
});
