import { useState } from 'react';
import { afterAll, beforeEach, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { KsbAssessment, RagLevel, SkillsRadarState } from '@/pages/users/types';
import type { WizardContextValue } from '@/pages/users/wizard/WizardContext.helpers';
import SkillsRadar from '@/pages/users/wizard/steps/SkillsRadar';
import { allocatePcpQuestions } from '../skills-radar/allocation';
import source from '../skills-radar/pcp_l6_ksb_full_descriptions_and_mapping.json';
import { confirmedPcp, pcpModules, pcpProfile } from './pcpRadarFixtures';

import { expectPublishedQuestionRows, radarProgress, selectRadarCategory, savedRadar } from './radarUiAssertions';

const mock = vi.hoisted(() => ({ context: {} as WizardContextValue, profile: [] as typeof pcpProfile, write: vi.fn(), fetch: vi.fn() }));
vi.mock('@/pages/users/wizard/WizardContext.helpers', () => ({ useWizard: () => mock.context }));
vi.mock('@/api/curriculum', () => ({ peekKsbProfile: () => ({ results: mock.profile }), fetchKsbProfile: (...args: unknown[]) => mock.fetch(...args) }));

function Harness({ modules = pcpModules(), saved = {}, readOnly = false }: { modules?: ReturnType<typeof pcpModules>; saved?: Record<string, KsbAssessment>; readOnly?: boolean }) {
  const [radar, setRadar] = useState<SkillsRadarState>({ standardId: 'standard:st0845-v1-1', assessments: saved });
  mock.context = { getStepState: () => undefined, setStepState: vi.fn(), registerStepLeaveGuard: () => () => {},
    board: { programme: { name: 'Project Controls Professional Level 6' } }, draft: { skillsRadar: radar,
    programmeModules: { programme: 'PCP_L6', pathway: 'chartered' } }, suitability: { state: confirmedPcp }, modules: { data: modules, error: '' }, readOnly,
    saveRadarRatings: async (ratings: Record<string, RagLevel>) => {
      const value = savedRadar(radar, ratings);
      mock.write(value);
      setRadar(value);
    } } as unknown as WizardContextValue;
  return <SkillsRadar />;
}

beforeEach(() => {
  vi.clearAllMocks(); mock.profile = pcpProfile.map(question => ({ ...question,
    title: source.ksbs.find(ksb => ksb.code === question.codes[0])!.full_description }));
  vi.stubGlobal('AppIcon', ({ className }: { className?: string }) => <i className={className} />);
});
afterAll(() => vi.unstubAllGlobals());

it('shows the published questions once in their categories and displays module status cards', () => {
  render(<Harness />);
  const cards = within(screen.getByRole('region', { name: 'Your prior knowledge by module' }));
  const groups = allocatePcpQuestions(pcpProfile, pcpModules());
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

it('reuses the 9-option popup without new note/evidence and advances to the next question', async () => {
  render(<Harness />);
  await userEvent.click(screen.getByRole('button', { name: 'Answer K1' }));
  const dialog = within(screen.getByRole('dialog'));
  expect(dialog.getByText(new RegExp(source.ksbs[0].full_description))).toBeVisible();
  expect(dialog.getAllByRole('radio')).toHaveLength(9);
  await userEvent.click(dialog.getByRole('radio', { name: /Champion/ }));
  expect(dialog.getByRole('button', { name: /Confirm & next/i })).toBeEnabled();
  expect(dialog.queryByLabelText(/Add a note/)).toBeNull();
  expect(screen.getByRole('dialog').querySelector('input[type="file"]')).toBeNull();
  await userEvent.click(dialog.getByRole('button', { name: /Confirm & next/i }));
  await waitFor(() => expect(mock.write.mock.lastCall?.[0].assessments['st0845-v1-1-K1']).toMatchObject({ level: 'champion', evidenceFiles: [] }));
  expect(within(screen.getByRole('dialog')).getByText(mock.profile.find(question => question.codes[0] === 'K2')!.title, { exact: false })).toBeVisible();
});

it('keeps an answered redistributed KSB attached to its profile ID across module changes and preserves the saved rating', async () => {
  const finance = source.ksbs.find((k) => k.original_owner_group_by_pathway.operational === 'FINANCE')!;
  const id = `st0845-v1-1-${finance.code}`;
  const answer: KsbAssessment = { ksbId: id, level: 'expert', note: 'Saved before regrouping', evidenceFiles: ['historical.pdf'], actionPlan: { text: 'Keep plan' } };
  const saved = { [id]: answer, 'old-profile-id': { ...answer, ksbId: 'old-profile-id' } };
  const firstState = pcpModules();
  const view = render(<Harness saved={saved} modules={firstState} />);
  const owner = allocatePcpQuestions(pcpProfile, firstState).find((group) => group.questions.some((ksb) => ksb.id === id))!;
  const nav = within(screen.getByRole('region', { name: 'Your prior knowledge by module' }));
  expect(nav.getByText(owner.title)).toBeVisible();
  selectRadarCategory(finance.code);
  await userEvent.click(screen.getByRole('button', { name: `Edit ${finance.code}` }));
  expect(screen.queryByLabelText(/Add a note/)).toBeNull();
  expect(within(screen.getByRole('dialog')).queryByText('historical.pdf')).toBeNull();
  view.rerender(<Harness saved={saved} modules={pcpModules('operational', ['earned-value', 'pmi-sp'])} />);
  expect(within(screen.getByRole('dialog')).queryByLabelText(/Add a note/)).toBeNull();
  expect(within(screen.getByRole('dialog')).getByText((text) => text.includes(finance.full_description))).toBeVisible();
  expect(within(screen.getByRole('dialog')).getByRole('radio', { name: /Expert/ })).toBeChecked();
  radarProgress(1, mock.profile);
  await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }));
  expect(mock.write).not.toHaveBeenCalled();
});

it.each(['portfolio', 'earned-value'])('renders the four Chartered child modules and only selected %s optional', (optional) => {
  render(<Harness modules={pcpModules('chartered', [optional])} />);
  const cards = within(screen.getByRole('region', { name: 'Your prior knowledge by module' }));
  for (const module of allocatePcpQuestions(pcpProfile, pcpModules('chartered', [optional]))) {
    expect(cards.getByRole('heading', { name: module.title })).toBeVisible();
  }
  expect(screen.queryByText('Certified PMO Professional Level 6')).toBeNull();
  expect(within(screen.getByRole('region', { name: 'Your prior knowledge by module' })).getByText(optional === 'portfolio' ? 'Portfolio Management (APMG)' : 'Earned Value Management (APMG)')).toBeVisible();
  expect(screen.queryByText(optional === 'portfolio' ? 'Earned Value Management (APMG)' : 'Portfolio Management (APMG)')).toBeNull();
});

it('reports missing profile codes and never falls back to bare-code questions or permits answers before saved module selection', () => {
  mock.profile = pcpProfile.filter((ksb) => ksb.codes[0] !== 'K6');
  const view = render(<Harness />);
  expect(screen.getByRole('alert')).toHaveTextContent('K6');
  expect(screen.queryByRole('button', { name: /Answer K/ })).toBeNull();
  view.rerender(<Harness modules={{ ...pcpModules(), selectionComplete: false }} />);
  expect(screen.getByRole('alert')).toHaveTextContent('Complete and save your PCP module selection');
});

it('keeps the learner assessment read-only for staff review', async () => {
  render(<Harness readOnly />);
  await userEvent.click(screen.getByRole('button', { name: 'View K1' }));
  const dialog = within(screen.getByRole('dialog'));
  for (const radio of dialog.getAllByRole('radio')) expect(radio).toBeDisabled();
  expect(dialog.getByLabelText(/Add a note/)).toHaveAttribute('readonly');
  expect(mock.write).not.toHaveBeenCalled();
});

it('saves the last rating in a category and allows the learner to choose the next category', async () => {
  const last = mock.profile.filter(question => question.codes[0].startsWith('K'))
    .sort((a, b) => Number(a.codes[0].slice(1)) - Number(b.codes[0].slice(1))).at(-1)!;
  render(<Harness />);
  await userEvent.click(screen.getByRole('button', { name: `Answer ${last.codes[0]}` }));
  const dialog = within(screen.getByRole('dialog'));
  await userEvent.click(dialog.getByRole('radio', { name: /Never/ }));
  await userEvent.click(dialog.getByRole('button', { name: 'Confirm' }));
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  radarProgress(1, mock.profile);
  await waitFor(() => expect(mock.write).toHaveBeenCalledOnce());
  await waitFor(() => expect(mock.write.mock.lastCall?.[0].assessments[last.id]).toMatchObject({ ksbId: last.id, level: 'never' }));
  selectRadarCategory('S1');
  expect(screen.getByRole('button', { name: 'Answer S1' })).toBeVisible();
});

it('continues at the first unanswered KSB without an answer write', async () => {
  const groups = allocatePcpQuestions(pcpProfile, pcpModules());
  const saved = Object.fromEntries(groups[0].questions.map((ksb) => [ksb.id, { ksbId: ksb.id, level: 'never' as const, note: '', evidenceFiles: [], actionPlan: null }]));
  render(<Harness saved={saved} />);
  expect(within(screen.getByRole('region', { name: 'Your prior knowledge by module' })).getByText(groups[1].title)).toBeVisible();
  await userEvent.click(screen.getByRole('button', { name: 'Continue assessment' }));
  const firstUnanswered = mock.profile.find(question => !saved[question.id])!;
  expect(within(screen.getByRole('dialog')).getByText(firstUnanswered.title, { exact: false })).toBeVisible();
  radarProgress(Object.keys(saved).length, mock.profile);
  expect(mock.write).not.toHaveBeenCalled();
});
