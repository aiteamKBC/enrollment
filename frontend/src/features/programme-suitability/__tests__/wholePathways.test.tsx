import { useState } from 'react';
import { beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ProgrammeModulesView } from '../modules/ProgrammeModulesCard';
import { ModulesAdmin } from '../modules/ModulesAdmin';
import { configurationErrors, moduleSelectionComplete, selectableModules, type ModulesConfiguration, type ProgrammeModuleSelection } from '../modules/configuration';
import { wholePathwayFixture } from './wholePathwayFixture';
import legacy from './pcp-rules-defaults.json';
vi.mock('../modules/api', () => ({ getModuleDefaults: vi.fn(), getModulesDraft: vi.fn(), saveModulesDraft: vi.fn() }));
import { getModuleDefaults, getModulesDraft, saveModulesDraft } from '../modules/api';
const source = wholePathwayFixture();
let selection: ProgrammeModuleSelection | undefined;
function Cards() {
  const [value, select] = useState<ProgrammeModuleSelection>(); selection = value;
  return <ProgrammeModulesView configuration={source} programmeId="PCP_L6" selection={value} onChange={select} version={27} />;
}
let edited: ModulesConfiguration;
function Builder() {
  const [value, change] = useState<ModulesConfiguration>({ ...structuredClone(legacy) as ModulesConfiguration,
    programmes: (legacy as ModulesConfiguration).programmes.map(p => ({ ...structuredClone(p), ...(p.id === 'ME_L4' ? { title: 'Keep current marketing edit' } : {}) })) });
  edited = value;
  return <ModulesAdmin value={value} version={27} onChange={change} />;
}
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(getModulesDraft).mockResolvedValue({ configuration: structuredClone(source), baseVersion: 8 });
  vi.mocked(getModuleDefaults).mockResolvedValue({ configuration: structuredClone(legacy) as ModulesConfiguration });
});
it('selects complete pathways with radios only, including every module and no six-credit restriction', async () => {
  render(<Cards />);
  for (const path of source.programmes.find(p => p.id === 'PCP_L6')!.pathways) {
    await userEvent.click(screen.getByRole('radio', { name: path.title }));
    expect(selection!.modulesByPathway[path.id]).toEqual(selectableModules(path.modules).map(m => m.id));
    expect(moduleSelectionComplete(source, selection, 27)).toBe(true);
    expect(screen.getAllByRole('radio').filter(r => (r as HTMLInputElement).checked)).toHaveLength(1);
  }
  expect(screen.queryByRole('checkbox')).toBeNull();
  expect(screen.queryByText(/optional modules|Target credits|Select 6 credits|Selected credits/)).toBeNull();
  expect(configurationErrors(source)).toEqual([]);
});
it('preserves current PCP settings instead of auto-importing an outdated global draft', async () => {
  render(<Builder />);
  await screen.findByText(/previous programme modules draft is preserved/);
  expect(edited.programmes.find(p => p.id === 'PCP_L6')).toEqual((legacy as ModulesConfiguration).programmes.find(p => p.id === 'PCP_L6'));
  expect(edited.programmes[0].title).toBe('Keep current marketing edit');
  expect(saveModulesDraft).not.toHaveBeenCalled();
});
it('returning to the builder does not overwrite published PCP with an older private draft', async () => {
  render(<Builder />);
  await screen.findByText(/previous programme modules draft is preserved/);
  const before = structuredClone(edited);
  const updated = structuredClone(source);
  updated.programmes.find(p => p.id === 'PCP_L6')!.pathways[0].modules[0].title = 'Old draft name';
  vi.mocked(getModulesDraft).mockResolvedValue({ configuration: updated, baseVersion: 8 });
  fireEvent(window, new Event('focus'));
  await waitFor(() => expect(getModulesDraft).toHaveBeenCalledTimes(2));
  expect(edited).toEqual(before);
  expect(saveModulesDraft).not.toHaveBeenCalled();
});
