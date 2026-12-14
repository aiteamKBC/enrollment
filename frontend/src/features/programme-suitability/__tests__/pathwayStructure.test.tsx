import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import rules from './pcp-rules-defaults.json';
import { ProgrammeModulesView } from '../modules/ProgrammeModulesCard';
import { moduleSelectionComplete, selectableModules, type ModulesConfiguration, type ProgrammeModuleSelection, type ModulesState } from '../modules/configuration';
import { resolveCatalogueRadar } from '../skills-radar/catalogue/runtime';
import type { RadarCatalogue } from '../skills-radar/catalogue/types';
import { CatalogPathways, type PathwayDraft } from '@/pages/users/programme-structure/CatalogPathways';
import { MemoryRouter } from 'react-router-dom';
import { request } from '../api';

vi.mock('../api', () => ({ request: vi.fn() }));
const config = rules as ModulesConfiguration;
const paths = config.programmes.find(p => p.id === 'PCP_L6')!.pathways;
function chosen(pathId: string): ProgrammeModuleSelection {
  const path = paths.find(p => p.id === pathId)!;
  const items = selectableModules(path.modules);
  return { programme: 'PCP_L6', pathway: path.id, configurationVersion: 91,
    modulesByPathway: { [path.id]: [...items.filter(m => m.isMandatory).map(m => m.id), ...items.filter(m => !m.isMandatory).slice(0, path.requiredOptionalModulesCount!).map(m => m.id)] } };
}
function Cards() {
  const [value, setValue] = useState<ProgrammeModuleSelection>();
  return <ProgrammeModulesView configuration={config} programmeId="PCP_L6" version={91} selection={value} onChange={setValue} />;
}

describe('Programme Structure PCP pathways', () => {
  it('shows top-right single-choice controls and retains mandatory modules and credit rules', async () => {
    render(<Cards />);
    expect(screen.getByRole('heading', { name: 'Choose your pathway' })).toBeVisible();
    for (const path of paths) {
      await userEvent.click(screen.getByRole('radio', { name: path.title }));
      expect(screen.getAllByRole('radio').filter(r => (r as HTMLInputElement).checked)).toHaveLength(1);
      expect(screen.getByRole('radio', { name: path.title })).toHaveClass('right-4', 'top-5');
      const card = within(screen.getByRole('region', { name: path.title }));
      for (const module of selectableModules(path.modules).filter(m => m.isMandatory)) {
        expect(card.getByRole('checkbox', { name: module.title })).toBeChecked();
        expect(card.getByRole('checkbox', { name: module.title })).toBeDisabled();
      }
      expect(moduleSelectionComplete(config, chosen(path.id), 91)).toBe(true);
    }
  });

  it.each(paths.map(p => p.id))('scopes %s coverage to selected modules and keeps unmapped required KSBs', pathId => {
    const selection = chosen(pathId);
    const selectedIds = selection.modulesByPathway[pathId];
    const catalogue: RadarCatalogue = { programmeId: 'PCP_L6', version: 'frozen', publishedAt: null, source: 'programme_structure',
      records: [{ id: 'st0845-v1-1-K1', code: 'K1', kind: 'Knowledge', description: 'Mapped', catalogueKsbId: 'academic-ksb' },
        { id: 'st0845-v1-1-K2', code: 'K2', kind: 'Knowledge', description: 'Required but unmapped', catalogueKsbId: 'required-ksb' }],
      coverage: Object.fromEntries(paths.flatMap(p => selectableModules(p.modules).map(m => [`${p.id}:${m.id}`, ['academic-ksb']]))),
    };
    const state: ModulesState = { configuration: config, configurationVersion: 91, selectedProgramme: 'PCP_L6', savedSelection: selection, selectionComplete: true };
    const result = resolveCatalogueRadar(catalogue, state);
    expect(result.status).toBe('ready');
    expect(result.modules.map(m => m.id).sort()).toEqual([...selectedIds].sort());
    expect(result.questions).toHaveLength(2);
    expect(result.modules.every(m => m.questions.length === 1)).toBe(true);
    expect(result.message).toContain('1 required KSBs');
  });

  it('shows editable names and saves a draft without credit or manual identity controls', async () => {
    const value: PathwayDraft = { configuration: structuredClone(config), baseVersion: 27, draftUpdatedAt: null, hasDraft: false,
      issues: [], publishable: true };
    vi.mocked(request).mockResolvedValue(value);
    render(<MemoryRouter><CatalogPathways programmeId="pcp" /></MemoryRouter>);
    const name = await screen.findByRole('textbox', { name: 'Module name pmp in operational' });
    expect(name).toHaveValue('Project Management Professional (PMP)');
    expect(screen.queryByRole('combobox')).toBeNull();
    expect(screen.queryByText('Academic module mapping required')).toBeNull();
    expect(screen.getAllByRole('textbox')).toHaveLength(paths.reduce((count, p) => count + selectableModules(p.modules).length, 0));
    await userEvent.clear(name);
    await userEvent.type(name, 'Project Management in my cohort');
    await userEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    const saved = vi.mocked(request).mock.calls.find(call => call.length > 1)!;
    expect(saved[0]).toContain('/pathways/pcp/draft/');
    const body = saved[1] as { programme: { pathways: typeof paths }; baseVersion: number };
    expect(body.baseVersion).toBe(27);
    expect(body.programme.pathways[0].modules[0]).toEqual({ ...paths[0].modules[0], title: 'Project Management in my cohort' });
    expect(body.programme.pathways.slice(1)).toEqual(paths.slice(1));
    expect(body.programme.pathways[0].targetCredits).toBe(6);
    expect(screen.queryByRole('button', { name: /publish/i })).toBeNull();
  });

  it('uses cohort-specific module KSB coverage instead of the global template coverage', () => {
    const configuration = structuredClone(config);
    configuration.programmes.find(p => p.id === 'PCP_L6')!.cohortCoverage = { 'operational:pmp': ['cohort-ksb'] };
    const catalogue: RadarCatalogue = { programmeId: 'PCP_L6', version: 'published', publishedAt: null, source: 'programme_structure',
      records: [{ id: 'K1', code: 'K1', kind: 'Knowledge', description: 'This cohort', catalogueKsbId: 'cohort-ksb' },
        { id: 'K2', code: 'K2', kind: 'Knowledge', description: 'Other cohort', catalogueKsbId: 'other-ksb' }],
      coverage: { 'operational:pmp': ['other-ksb'] } };
    const result = resolveCatalogueRadar(catalogue, { configuration, configurationVersion: 91, selectedProgramme: 'PCP_L6', savedSelection: chosen('operational'), selectionComplete: true });
    expect(result.modules.find(m => m.id === 'pmp')!.questions.map(q => q.id)).toEqual(['K1']);
    expect(result.questions).toHaveLength(2);
  });

  it('adds a required module to each path and retains names and order after save/reload', async () => {
    let stored: PathwayDraft = { configuration: structuredClone(config), baseVersion: 27, draftUpdatedAt: null, hasDraft: false, issues: [], publishable: true };
    vi.mocked(request).mockImplementation(async (_url, data) => {
      if (data) {
        const body = data as { programme: typeof config.programmes[number] };
        stored = { ...stored, configuration: { ...stored.configuration, programmes: stored.configuration.programmes.map(p => p.id === 'PCP_L6' ? body.programme : p) }, hasDraft: true };
      }
      return structuredClone(stored);
    });
    const view = render(<MemoryRouter><CatalogPathways programmeId="pcp" /></MemoryRouter>);
    await screen.findByRole('textbox', { name: 'Module name pmp in operational' });
    for (const path of paths) {
      const card = within(screen.getByRole('region', { name: path.title }));
      const before = card.getAllByRole('textbox').map(input => (input as HTMLTextAreaElement).value);
      await userEvent.click(card.getByRole('button', { name: 'Add module' }));
      expect(card.getByRole('button', { name: 'Add' })).toBeDisabled();
      await userEvent.type(card.getByRole('textbox', { name: 'Module name' }), before[0]);
      expect(card.getByRole('alert')).toHaveTextContent('already in this pathway');
      await userEvent.clear(card.getByRole('textbox', { name: 'Module name' }));
      const title = `Extra ${path.id} module`;
      await userEvent.type(card.getByRole('textbox', { name: 'Module name' }), title);
      await userEvent.click(card.getByRole('button', { name: 'Add' }));
      expect(card.getByRole('button', { name: `Move ${title} down` })).toBeDisabled();
      await userEvent.click(card.getByRole('button', { name: `Move ${title} up` }));
      const titles = card.getAllByRole('textbox').map(input => (input as HTMLTextAreaElement).value);
      expect(titles.slice(-2)).toEqual([title, before.at(-1)]);
    }
    await userEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await screen.findByText(/Draft saved/);
    const saved = stored.configuration.programmes.find(p => p.id === 'PCP_L6')!;
    for (const path of saved.pathways) {
      const addition = path.modules.find(m => m.title === `Extra ${path.id} module`)!;
      expect(addition).toMatchObject({ isMandatory: true, selectable: true, credits: 0 });
      expect(path.targetCredits).toBe(6);
      expect(path.requiredOptionalModulesCount).toBe(paths.find(p => p.id === path.id)!.requiredOptionalModulesCount);
    }
    const order = screen.getAllByRole('textbox').map(input => (input as HTMLTextAreaElement).value);
    view.unmount();
    render(<MemoryRouter><CatalogPathways programmeId="pcp" /></MemoryRouter>);
    await screen.findByDisplayValue('Extra operational module');
    expect(screen.getAllByRole('textbox').map(input => (input as HTMLTextAreaElement).value)).toEqual(order);
  });

  it('moves nested modules within their group and cancels adding without changing the draft', async () => {
    const value: PathwayDraft = { configuration: structuredClone(config), baseVersion: 27, draftUpdatedAt: null, hasDraft: false, issues: [], publishable: true };
    vi.mocked(request).mockResolvedValue(value);
    render(<MemoryRouter><CatalogPathways programmeId="pcp" /></MemoryRouter>);
    await screen.findByRole('textbox', { name: 'Module name pmp in operational' });
    const card = within(screen.getByRole('region', { name: 'Chartered Pathway' }));
    await userEvent.click(card.getByRole('button', { name: 'Add module' }));
    await userEvent.type(card.getByRole('textbox', { name: 'Module name' }), 'Cancelled module');
    await userEvent.click(card.getByRole('button', { name: 'Cancel' }));
    expect(screen.getByRole('button', { name: 'Save draft' })).toBeDisabled();
    expect(card.getByRole('button', { name: 'Move Project Planning and Control up' })).toBeDisabled();
    await userEvent.click(card.getByRole('button', { name: 'Move Project Planning and Control down' }));
    expect(card.getAllByRole('textbox').slice(0, 2).map(input => (input as HTMLTextAreaElement).value)).toEqual(['Stakeholder Engagement and Communication', 'Project Planning and Control']);
    await userEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    const call = [...vi.mocked(request).mock.calls].reverse().find(call => call.length > 1)!;
    const body = call[1] as { programme: typeof config.programmes[number] };
    const group = body.programme.pathways.find(p => p.id === 'chartered')!.modules[0];
    expect(group.items![1]).toMatchObject({ id: 'pmo-planning-control', isMandatory: true, credits: 1 });
    expect(body.programme.pathways[0]).toEqual(paths[0]);
  });

  it('selects an exact Programme Structure name explicitly and preserves credits and identity', async () => {
    const value: PathwayDraft = { configuration: structuredClone(config), baseVersion: 8, publishedVersion: 27,
      publicationReviewRequired: true, draftUpdatedAt: 'old-draft-token', hasDraft: true, issues: [], publishable: false,
      moduleNameOptions: [{ name: 'Project Management Professional', cohorts: [{ id: 'feb', name: 'Feb 2027', groups: ['Group 1'] }] },
        { name: 'Risk Management', cohorts: [{ id: 'oct', name: 'October 2026', groups: ['G1'] }] }] };
    vi.mocked(request).mockImplementation(async (_url, data) => {
      if (data) {
        const body = data as { programme: typeof config.programmes[number] };
        value.configuration.programmes = value.configuration.programmes.map(p => p.id === 'PCP_L6' ? body.programme : p);
      }
      return structuredClone(value);
    });
    const page = render(<MemoryRouter><CatalogPathways programmeId="pcp" /></MemoryRouter>);
    const name = await screen.findByRole('textbox', { name: 'Module name pmp in operational' });
    expect(name).toHaveValue('Project Management Professional (PMP)'); // Never select a similar name automatically.
    const card = within(screen.getByRole('region', { name: 'Operational Pathway' }));
    await userEvent.click(card.getByRole('button', { name: 'Choose existing name for Project Management Professional (PMP)' }));
    await userEvent.type(card.getByRole('textbox', { name: 'Search modules or cohorts' }), 'Feb 2027');
    await userEvent.click(card.getByRole('button', { name: /Project Management Professional Feb 2027/ }));
    expect(name).toHaveValue('Project Management Professional');
    expect(card.getByText('Available in: Feb 2027')).toBeVisible();
    expect(screen.queryByRole('link', { name: 'Review and publish saved draft' })).toBeNull(); // Save edits first.
    await userEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await screen.findByText(/Draft saved\. Learners still use the published version/);
    expect(screen.getByRole('link', { name: 'Review and publish saved draft' })).toHaveAttribute('href', '/users/wizard-builder?step=programme-suitability&programme=PCP_L6');
    const saved = [...vi.mocked(request).mock.calls].reverse().find(call => call.length > 1)!;
    expect(saved[1]).toMatchObject({ baseVersion: 8, draftUpdatedAt: 'old-draft-token' });
    expect(value.configuration.programmes.find(p => p.id === 'PCP_L6')!.pathways[0].modules[0]).toEqual({ ...paths[0].modules[0], title: 'Project Management Professional' });
    expect(vi.mocked(request).mock.calls.some(call => call[0].includes('/publish/'))).toBe(false);
    page.unmount(); render(<MemoryRouter><CatalogPathways programmeId="pcp" /></MemoryRouter>);
    expect(await screen.findByRole('textbox', { name: 'Module name pmp in operational' })).toHaveValue('Project Management Professional');
  });
});
