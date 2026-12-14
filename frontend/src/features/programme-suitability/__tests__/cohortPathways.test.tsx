import { useState } from 'react';
import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen, within, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { CatalogPathways, type PathwayDraft } from '@/pages/users/programme-structure/CatalogPathways';
import { MemoryRouter } from 'react-router-dom';
import { catalogueView, catalogueSearch, sections } from '@/pages/users/programme-structure/catalogNavigation';
import { request } from '../api';
import { ModulesAdmin } from '../modules/ModulesAdmin';
import { getModulesDraft, getModuleDefaults } from '../modules/api';
import type { ModulesConfiguration, CohortPathwayDraft } from '../modules/configuration';
import rules from './pcp-rules-defaults.json';

vi.mock('../api', () => ({ request: vi.fn() }));
vi.mock('../modules/api', () => ({ getModulesDraft: vi.fn(), getModuleDefaults: vi.fn(), saveModulesDraft: vi.fn() }));
const config = () => {
  const value = structuredClone(rules) as ModulesConfiguration;
  Object.assign(value.programmes.find(p => p.id === 'PCP_L6')!, { catalogueBindingsVersion: 1, catalogueMatching: 'cohort_identity', catalogueCohortId: 'feb' });
  return value;
};
const draft = (): PathwayDraft => ({ configuration: config(), baseVersion: 28, draftUpdatedAt: null, hasDraft: false, issues: [], publishable: false,
  moduleOptions: [{ moduleId: 'academic-pmp', name: 'PMP actual academic title', bindings: [{ moduleId: 'academic-pmp', revisionId: 'revision' }],
    deliveries: [{ id: 'delivery1', cohortId: 'feb', cohort: 'Feb 2027', groupId: 'g1', group: 'Group 1' }, { id: 'delivery2', cohortId: 'feb', cohort: 'Feb 2027', groupId: 'g2', group: 'Group 2' }] }] });
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(request).mockResolvedValue(draft());
  vi.mocked(getModulesDraft).mockResolvedValue({ configuration: null, baseVersion: null, cohortDrafts: [] });
  vi.mocked(getModuleDefaults).mockResolvedValue({ configuration: config() });
});
it('moves navigation under a cohort with groups as default and no programme pathways tab', () => {
  expect(sections.map(([id]) => id)).not.toContain('pathways');
  const view = catalogueView('?programme=pcp&cohort=feb&tab=cohorts&cohortTab=pathways');
  expect(view.cohortTab).toBe('pathways');
  expect(catalogueSearch(view)).toContain('cohortTab=pathways');
  expect(catalogueView('?programme=pcp&cohort=feb').cohortTab).toBeUndefined();
  expect(catalogueView('?programme=pcp&cohortTab=pathways').cohortTab).toBeUndefined();
  expect(catalogueView('?programme=pcp&cohort=feb&group=g1&cohortTab=pathways').cohortTab).toBeUndefined();
});
it('shows six-credit rules and saves explicit scoped identities without replacing editable labels', async () => {
  render(<MemoryRouter><CatalogPathways programmeId="pcp" cohortId="feb" cohortName="Feb 2027" /></MemoryRouter>);
  const region = await screen.findByRole('region', { name: 'Operational Pathway' });
  expect(screen.getByText(/Cohort: Feb 2027/)).toBeVisible();
  expect(within(region).getByText('6 credits · 3 mandatory + 2 optional selections')).toBeVisible();
  await userEvent.click(within(region).getByRole('button', { name: 'Map Project Management Professional (PMP) from this cohort' }));
  expect(screen.queryByText('October 2026')).toBeNull();
  expect(screen.getByText('Group 1, Group 2 · 2 deliveries')).toBeVisible();
  await userEvent.click(screen.getByText('PMP actual academic title', { exact: true }));
  expect(within(region).getByRole('textbox', { name: 'Module name pmp in operational' })).toHaveValue('Project Management Professional (PMP)');
  await userEvent.click(screen.getByRole('button', { name: 'Save draft' }));
  const save = vi.mocked(request).mock.calls.find(c => c.length > 1)!;
  expect(save[0]).toBe('/enrolment_api/programme-suitability/pathways/pcp/cohorts/feb/draft/');
  expect((save[1] as any).programme.pathways[0].modules[0].catalogueBindings).toEqual([{ moduleId: 'academic-pmp', revisionId: 'revision' }]);
  expect((save[1] as any).programme.catalogueCohortId).toBe('feb');
});
it('displays unmapped empty cohorts without other cohort fallback', async () => {
  vi.mocked(request).mockResolvedValue({ ...draft(), moduleOptions: [] });
  render(<MemoryRouter><CatalogPathways programmeId="pcp" cohortId="feb" cohortName="Feb 2027" /></MemoryRouter>);
  const region = await screen.findByRole('region', { name: 'Operational Pathway' });
  await userEvent.click(within(region).getByRole('button', { name: 'Map Project Management Professional (PMP) from this cohort' }));
  expect(screen.getByText(/No suitable scheduled module in this cohort/)).toBeVisible();
});
it('reviews one cohort draft without loading legacy PCP or replacing another cohort or marketing edits', async () => {
  const initial = config();
  const original = initial.programmes.find(p => p.id === 'PCP_L6')!;
  const other = { programmeId: 'pcp', cohortId: 'oct', cohortName: 'October 2026', pathways: structuredClone(original.pathways) };
  original.cohortPathways = [other]; original.cohortPathwaysVersion = 1;
  initial.programmes[0].title = 'Unrelated marketing edit';
  const cohortDraft: CohortPathwayDraft = { record: { ...other, cohortId: 'feb', cohortName: 'Feb 2027', baseFingerprint: null }, baseVersion: 27, updatedAt: 'stamp', conflict: false, alreadyPublished: false };
  vi.mocked(getModulesDraft).mockResolvedValue({ configuration: config(), baseVersion: 8, cohortDrafts: [cohortDraft] });
  let latest = initial;
  function Builder() { const [value, change] = useState(initial); latest = value; return <ModulesAdmin value={value} version={28} onChange={change} />; }
  render(<Builder />);
  await userEvent.selectOptions(screen.getByLabelText('Programme'), 'PCP_L6');
  await userEvent.click(await screen.findByRole('button', { name: 'Review Feb 2027' }));
  expect(latest).toEqual(initial);
  await userEvent.click(screen.getByRole('button', { name: 'Include this cohort in publication review' }));
  await waitFor(() => expect(latest.programmes.find(p => p.id === 'PCP_L6')!.cohortPathways).toHaveLength(2));
  expect(latest.programmes[0].title).toBe('Unrelated marketing edit');
  expect(latest.programmes.find(p => p.id === 'PCP_L6')!.pathways).toEqual(original.pathways);
  expect(latest.programmes.find(p => p.id === 'PCP_L6')!.cohortPathways![0]).toEqual(other);
});
