import type { ReactNode } from 'react';
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { AppIcon } from '@/components/feature/AppIcon';
import { fetchEnrolmentUsers, fetchUserDirectoryPage } from '@/api/enrolmentUsers';
import { fetchStaffUsers } from '@/api/staffUsers';
import type { UserListRow } from '../types';
import UsersListPage from '../page';

vi.mock("@/hooks/useAuth.helpers", () => ({ useAuth: () => ({ isAdmin: false }) }));
vi.mock('@/components/feature/WorkspaceShell', () => ({ WorkspaceShell: ({ children }: { children: ReactNode }) => children }));
vi.mock('@/api/enrolmentUsers', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/enrolmentUsers')>(), fetchEnrolmentUsers: vi.fn(), fetchUserDirectoryPage: vi.fn(),
  fetchUserDirectoryFacets: vi.fn(async () => ({ learners: 2, active: 0, caseOwners: [], types: [], placements: [] })),
}));
vi.mock('@/api/staffUsers', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/staffUsers')>(),
  fetchStaffUsers: vi.fn(async () => [{
    id: '7', uuid: null, name: 'Staff member', type: 'Tutor', email: 'staff@example.test', group: '',
    subscriptionStatus: 'FullUser', subscriptionVerified: true, learningPlan: false, hasSignedIn: true,
  }]),
}));
vi.mock('@/api/employers', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/employers')>(), listEmployers: vi.fn(async () => ({ results: [] })),
}));
vi.mock('@/api/curriculum', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/curriculum')>(),
  fetchProgrammes: vi.fn(async () => []), fetchCohorts: vi.fn(async () => []), fetchGroups: vi.fn(async () => []),
}));

const learner = (id: string, name: string): UserListRow => ({
  id, uuid: null, name, type: 'User', source: 'apprenticeship', email: `${id}@example.test`, group: '',
  subscriptionStatus: 'FullUser', subscriptionVerified: true, learningPlan: false, hasSignedIn: true,
  programmeStatus: 'Delivery',
});

beforeEach(() => {
  vi.stubGlobal('AppIcon', AppIcon);
  vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('Unexpected request'); }));
  mockAttendance(true);
});
afterEach(() => { cleanup(); vi.clearAllMocks(); vi.unstubAllGlobals(); });

const view = () => render(<MemoryRouter initialEntries={['/users']}><UsersListPage /></MemoryRouter>);
const cellFor = async (name: string) => {
  const row = (await screen.findByText(name)).closest('tr')!;
  const column = screen.getAllByRole('columnheader').findIndex(h => h.textContent === 'Attendance mode');
  return within(row).getAllByRole('cell')[column];
};

function mockAttendance(available: boolean) {
  vi.mocked(fetchUserDirectoryPage).mockImplementation(async ({ page, pageSize, filters }) => {
    const rows = [learner('11', 'Recorded learner'), learner('12', 'Live learner')].map((row, index) => ({
      ...row, attendanceMode: available ? index === 0 ? 'lazy' as const : 'live' as const : null,
    }));
    const results = filters.attendanceMode ? rows.filter(row => row.attendanceMode === filters.attendanceMode) : rows;
    return { results, total: results.length, page, pageSize, attendanceAvailable: available };
  });
}

it('shows each learner’s saved attendance mode, with no mode for staff', async () => {
  view();
  expect(await within(await cellFor('Recorded learner')).findByText('Recorded')).toBeInTheDocument();
  expect(within(await cellFor('Live learner')).getByText('Live Sessions')).toBeInTheDocument();
  expect(await cellFor('Staff member')).toHaveTextContent('—');
});

it('shows learner rows before staff finish and waits to report mixed totals', async () => {
  let finish: (value: Awaited<ReturnType<typeof fetchStaffUsers>>) => void = () => {};
  vi.mocked(fetchStaffUsers).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  view();
  expect(await screen.findByText('Recorded learner')).toBeVisible();
  expect(screen.getByRole('status')).toHaveTextContent('Loading directory totals');
  expect(screen.queryByText('Staff member')).not.toBeInTheDocument();
  finish([{
    ...learner('7', 'Staff member'), source: 'staff', type: 'Tutor',
  } as Awaited<ReturnType<typeof fetchStaffUsers>>[number]]);
  expect(await screen.findByText('Staff member')).toBeVisible();
  expect(screen.getByRole('status')).toHaveTextContent('Showing 1 to 3 of 3 users');
  expect(fetchEnrolmentUsers).not.toHaveBeenCalled();
});

it('keeps learner rows visible and disables export when an ancillary source fails', async () => {
  vi.mocked(fetchStaffUsers).mockRejectedValueOnce(new Error('Synthetic outage'));
  view();
  expect(await screen.findByText('Recorded learner')).toBeVisible();
  expect(await screen.findByText('Some staff or employer records could not be loaded.')).toBeVisible();
  expect(screen.getByRole('button', { name: 'Export' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Retry directory' }));
  expect(await screen.findByText('Staff member')).toBeVisible();
  expect(screen.getByRole('button', { name: 'Export' })).toBeEnabled();
});

it('keeps previous rows while typing, submits on Enter and discards an older response', async () => {
  let finishOld!: (value: Awaited<ReturnType<typeof fetchUserDirectoryPage>>) => void;
  const old = new Promise<Awaited<ReturnType<typeof fetchUserDirectoryPage>>>(resolve => { finishOld = resolve; });
  const original = vi.mocked(fetchUserDirectoryPage).getMockImplementation()!;
  vi.mocked(fetchUserDirectoryPage).mockImplementation((query, signal) => {
    if (query.search === 'Old') return old;
    if (query.search === 'Current') return Promise.resolve({
      page: 1, pageSize: 8, total: 1, attendanceAvailable: true, results: [learner('20', 'Current learner')],
    });
    return original(query, signal);
  });
  view();
  await screen.findByText('Recorded learner');
  const input = screen.getByRole('searchbox', { name: 'Search users' });
  fireEvent.change(input, { target: { value: 'Old' } });
  expect(screen.getByText('Recorded learner')).toBeVisible();
  expect(screen.getByRole('table')).toHaveAttribute('aria-busy', 'true');
  expect(screen.getByRole('button', { name: 'Export' })).toBeDisabled();
  fireEvent.keyDown(input, { key: 'Enter' });
  const oldCall = vi.mocked(fetchUserDirectoryPage).mock.calls.find(([query]) => query.search === 'Old');
  expect(oldCall).toBeDefined();
  fireEvent.change(input, { target: { value: 'Current' } });
  fireEvent.keyDown(input, { key: 'Enter' });
  expect(await screen.findByText('Current learner')).toBeVisible();
  expect(oldCall?.[1]?.aborted).toBe(true);
  await act(async () => finishOld({ page: 1, pageSize: 8, total: 1, attendanceAvailable: true, results: [learner('21', 'Old learner')] }));
  expect(screen.queryByText('Old learner')).toBeNull();
  expect(screen.getByText('Current learner')).toBeVisible();
});

it.each(['another-tab', 'count', 'duplicate'] as const)('refuses to publish a partial export after %s changes', async (change) => {
  const rows = Array.from({ length: 201 }, (_, index) => learner(String(index + 1), `Learner ${index + 1}`));
  let complete!: () => void;
  vi.mocked(fetchUserDirectoryPage).mockImplementation(async ({ page, pageSize }) => {
    if (pageSize === 200 && page === 2) {
      await new Promise<void>(resolve => { complete = resolve; });
      return { page, pageSize, total: change === 'count' ? 202 : 201, attendanceAvailable: true,
        results: [change === 'duplicate' ? rows[0] : rows[200]] };
    }
    return { page, pageSize, total: 201, results: rows.slice(0, pageSize), attendanceAvailable: true };
  });
  const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  try {
    view();
    await screen.findByRole('heading', { name: 'Users (202)' });
    fireEvent.click(screen.getByRole('button', { name: 'Export' }));
    await vi.waitFor(() => expect(complete).toBeDefined());
    if (change === 'another-tab') {
      act(() => window.dispatchEvent(new StorageEvent('storage', { key: 'kbc_directory_changed', newValue: 'synthetic' })));
    }
    await act(async () => complete());
    expect(await screen.findByRole('alert')).toHaveTextContent('The matching learners changed. Retry the export.');
    expect(download).not.toHaveBeenCalled();
  } finally {
    download.mockRestore();
  }
});

const applyAttendanceFilter = (value: 'live' | 'lazy') => {
  const select = screen.getByText('Attendance mode', { selector: 'label' }).nextElementSibling as HTMLSelectElement;
  fireEvent.change(select, { target: { value } });
  fireEvent.click(screen.getByRole('button', { name: 'Apply filters' }));
};

it.each([
  ['lazy', 'Recorded learner', 'Live learner'],
  ['live', 'Live learner', 'Recorded learner'],
] as const)('filters the directory to %s learners only', async (mode, shown, hidden) => {
  view();
  await within(await cellFor('Recorded learner')).findByText('Recorded');
  applyAttendanceFilter(mode);
  expect(await screen.findByText(shown)).toBeInTheDocument();
  expect(screen.queryByText(hidden)).not.toBeInTheDocument();
  expect(screen.queryByText('Staff member')).not.toBeInTheDocument();
});

it('says why nothing is listed when the filter is set but the modes cannot load', async () => {
  mockAttendance(false);
  view();
  await screen.findByText('Live learner');
  applyAttendanceFilter('live');
  expect(await screen.findByText(/Attendance modes could not be loaded/)).toBeInTheDocument();
  expect(screen.queryByText('Live learner')).not.toBeInTheDocument();
});

it('shows a dash rather than guessing a mode when the modes cannot load', async () => {
  mockAttendance(false);
  view();
  const cell = await cellFor('Live learner');
  await vi.waitFor(() => expect(cell).toHaveTextContent('—'));
  expect(within(cell).queryByText('Live Sessions')).not.toBeInTheDocument();
});

it('keeps learner and staff order across pages and exports every filtered page', async () => {
  const rows = Array.from({ length: 205 }, (_, index) => learner(String(index + 1), `Learner ${index + 1}`));
  vi.mocked(fetchUserDirectoryPage).mockImplementation(async ({ page, pageSize }) => ({
    results: rows.slice((page - 1) * pageSize, page * pageSize), total: rows.length, page, pageSize, attendanceAvailable: true,
  }));
  const createObjectURL = vi.fn<(blob: Blob) => string>(() => 'blob:synthetic');
  vi.stubGlobal('URL', Object.assign(class extends URL {}, { createObjectURL, revokeObjectURL: vi.fn() }));
  const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  try {
    render(<MemoryRouter initialEntries={['/users?page=26']}><UsersListPage /></MemoryRouter>);
    expect(await screen.findByText('Staff member')).toBeVisible();
    expect(screen.getByRole('status')).toHaveTextContent('Showing 201 to 206 of 206 users');
    expect(screen.getAllByRole('row').slice(1).map(row => within(row).getAllByRole('cell')[0].textContent))
      .toEqual(expect.arrayContaining([expect.stringContaining('Learner 201'), expect.stringContaining('Learner 205')]));
    expect(screen.getAllByRole('row').at(-1)).toHaveTextContent('Staff member');
    expect(screen.queryByText('Learner 200', { exact: true })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Export' }));
    await vi.waitFor(() => expect(download).toHaveBeenCalledOnce());
    expect(fetchUserDirectoryPage).toHaveBeenCalledWith(expect.objectContaining({ page: 1, pageSize: 200 }), expect.any(AbortSignal));
    expect(fetchUserDirectoryPage).toHaveBeenCalledWith(expect.objectContaining({ page: 2, pageSize: 200 }), expect.any(AbortSignal));
    const csv = await new Promise<string>(resolve => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.readAsText(createObjectURL.mock.calls[0][0]);
    });
    expect(csv).toContain('"Learner 1"');
    expect(csv).toContain('"Learner 205"');
    expect(csv.trimEnd().split('\r\n').at(-1)).toContain('"Staff member"');
    expect(fetchEnrolmentUsers).not.toHaveBeenCalled();
  } finally {
    download.mockRestore();
  }
});
