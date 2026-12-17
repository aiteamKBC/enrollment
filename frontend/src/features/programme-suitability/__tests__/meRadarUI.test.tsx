import { useState } from 'react';
import { afterAll, beforeEach, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { KsbAssessment, RagLevel, SkillsRadarState } from '@/pages/users/types';
import type { WizardContextValue } from '@/pages/users/wizard/WizardContext.helpers';
import { COMPETENCE_LEVELS } from '@/mocks/enrolment-console';
import SkillsRadar from '@/pages/users/wizard/steps/SkillsRadar';
import { allocateMeQuestions } from '../skills-radar/marketingExecutive';
import source from '../skills-radar/marketing_executive_l4_ksb_full_mapping.json';
import { confirmedMe, meModules, meProfile } from './meRadarFixtures';

import { expectPublishedQuestionRows, radarProgress, selectRadarCategory, verifiedModule, savedRadar } from './radarUiAssertions';

const mock = vi.hoisted(() => ({ context: {} as WizardContextValue, profile: [] as typeof meProfile, write: vi.fn(), fetch: vi.fn() }));
vi.mock('@/pages/users/wizard/WizardContext.helpers', () => ({ useWizard: () => mock.context }));
vi.mock('@/api/curriculum', () => ({ peekKsbProfile: () => ({ results: mock.profile }), fetchKsbProfile: (...args: unknown[]) => mock.fetch(...args) }));
function Harness({ modules = meModules(), saved = {}, readOnly = false, radarImpact, programme = 'ME_L4' }: {
  modules?: ReturnType<typeof meModules>; saved?: Record<string, KsbAssessment>; readOnly?: boolean; radarImpact?: WizardContextValue['radarImpact']; programme?: 'ME_L4' | 'APM_L4';
}) {
  const [radar, setRadar] = useState<SkillsRadarState>({ standardId: 'standard:st0596-v1-0', assessments: saved });
  mock.context = { getStepState: () => undefined, setStepState: vi.fn(), registerStepLeaveGuard: () => () => {},
    board: { programme: { name: programme === 'ME_L4' ? 'Marketing Executive Level 4' : programme } }, draft: { skillsRadar: radar },
    suitability: { state: { ...confirmedMe, selectedProgramme: programme } }, modules: { data: modules, error: '' }, readOnly, radarImpact,
    saveRadarRatings: async (ratings: Record<string, RagLevel>) => {
      const value = savedRadar(radar, ratings);
      mock.write(value);
      setRadar(value);
    } } as unknown as WizardContextValue;
  return <SkillsRadar />;
}
beforeEach(() => {
  vi.clearAllMocks(); mock.profile = meProfile.map(question => ({ ...question,
    title: source.ksbs.find(ksb => ksb.code === question.codes[0])!.full_description }));
  vi.stubGlobal('AppIcon', ({ className }: { className?: string }) => <i className={className} />);
});
afterAll(() => vi.unstubAllGlobals());

it('uses persisted ratings for module screening without writing a new answer', () => {
  const modules = meModules();
  const module = allocateMeQuestions(meProfile, modules)[0];
  const first = mock.profile.find(question => question.id === module.questions[0].id)!;
  const saved: Record<string, KsbAssessment> = {
    [first.id]: { ksbId: first.id, level: 'expert', note: 'Saved', evidenceFiles: [], actionPlan: null },
  };
  const radarImpact = { ...verifiedModule('ME_L4', module.id, module.title, first, 'ST0596', '1.0', true),
    savedLevels: { [first.id]: 'expert' } };
  render(<Harness modules={modules} saved={saved} radarImpact={radarImpact} />);
  const card = screen.getByRole('heading', { name: module.title }).closest('article')!;
  expect(within(card).getByText('Potential Prior Learning')).toBeVisible();
  radarProgress(1, mock.profile);
  expect(mock.write).not.toHaveBeenCalled();
});

it('shows the published questions once in their categories and displays module status cards', () => {
  render(<Harness />);
  const cards = within(screen.getByRole('region', { name: 'Your prior knowledge by module' }));
  const groups = allocateMeQuestions(meProfile, meModules());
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
  await waitFor(() => expect(mock.write.mock.lastCall?.[0].assessments['st0596-v1-0-K1']).toMatchObject({ ksbId: 'st0596-v1-0-K1', level: 'champion', evidenceFiles: [] }));
  expect(within(screen.getByRole('dialog')).getByText((text) => text.includes(source.ksbs.find((item) => item.code === 'K2')!.full_description))).toBeVisible();
  radarProgress(1, mock.profile);
});

it('restores existing flat-layout ratings/notes/evidence/action plans under Marketing Technology (MarTech) without changing source wording', async () => {
  const answer: KsbAssessment = { ksbId: 'st0596-v1-0-S14', level: 'expert', note: 'Previous flat-layout note', evidenceFiles: ['old-me.pdf'], actionPlan: { text: 'Keep plan' } };
  render(<Harness saved={{ [answer.ksbId]: answer, historical: { ...answer, ksbId: 'historical' } }} />);
  expect(within(screen.getByRole('region', { name: 'Your prior knowledge by module' })).getByText('Marketing Technology (MarTech)')).toBeVisible();
  selectRadarCategory('S14');
  expect(screen.getByText('S14 Use appropriate technologies to deliver marketing outcomes e.g. digital/web analytics, social media, CRM.')).toBeVisible();
  radarProgress(1, mock.profile);
  await userEvent.click(screen.getByRole('button', { name: 'Edit S14' }));
  const dialog = within(screen.getByRole('dialog'));
  expect(dialog.queryByLabelText(/Add a note/)).toBeNull(); expect(dialog.queryByText('old-me.pdf')).toBeNull();
  expect(dialog.getByRole('radio', { name: /Expert/ })).toBeChecked();
  await userEvent.click(dialog.getByRole('button', { name: 'Cancel' })); expect(mock.write).not.toHaveBeenCalled();
});

it('reflects a published module name in the coverage summary and KSB cell', () => {
  const modules = meModules(); modules.configuration.programmes.find((item) => item.id === 'ME_L4')!.modules[0].title = 'Published impact name';
  modules.configuration.programmes.find((item) => item.id === 'ME_L4')!.modules[0].sessions = 22;
  const definition = modules.configuration.programmes.find(item => item.id === 'ME_L4')!;
  const question = mock.profile.find(item => item.codes[0] === 'K1')!;
  const radarImpact = verifiedModule('ME_L4', definition.modules[0].id, definition.modules[0].title,
    question, 'ST0596', '1.0');
  render(<Harness modules={modules} radarImpact={radarImpact} />);
  expect(within(screen.getByRole('region', { name: 'Your prior knowledge by module' })).getByText('Published impact name')).toBeVisible();
  const row = screen.getByText(`K1 ${question.title}`).closest('[role="row"]') as HTMLElement;
  expect(within(row).getAllByRole('cell')[1]).toHaveTextContent('Published impact name');
  const card = screen.getByRole('heading', { name: 'Published impact name' }).closest('article')!;
  expect(within(card).getByText('No indication yet')).toBeVisible();
  expect(screen.getByRole('button', { name: 'Answer K1' })).toBeVisible();
});

it('reports exact missing KSB codes without rendering a partial or flat fallback', () => {
  mock.profile = meProfile.filter((ksb) => ksb.codes[0] !== 'K6'); render(<Harness />);
  expect(screen.getByRole('alert')).toHaveTextContent('K6'); expect(screen.queryByRole('button', { name: /^Answer(?: |$)/ })).toBeNull();
});

it('preserves read-only staff review', async () => {
  render(<Harness readOnly />); await userEvent.click(screen.getByRole('button', { name: 'View K1' }));
  const dialog = within(screen.getByRole('dialog'));
  for (const radio of dialog.getAllByRole('radio')) expect(radio).toBeDisabled();
  expect(dialog.getByLabelText(/Add a note/)).toHaveAttribute('readonly'); expect(mock.write).not.toHaveBeenCalled();
});

it('does not reuse ME profile KSBs when the confirmed programme is APM', () => {
  render(<Harness programme="APM_L4" modules={{ ...meModules(), selectedProgramme: 'APM_L4' }} />);
  expect(screen.getByRole('alert')).toHaveTextContent('APM KSB configuration');
  expect(screen.queryByRole('button', { name: /^Answer(?: |$)/ })).toBeNull();
  expect(screen.queryByRole('region', { name: 'Your prior knowledge by module' })).toBeNull();
});
