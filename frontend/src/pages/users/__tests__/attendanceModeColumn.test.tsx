import type { ReactNode } from 'react';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { AppIcon } from '@/components/feature/AppIcon';
import { fetchEnrolmentUsersPage } from '@/api/enrolmentUsers';
import { fetchAttendanceModes } from '@/api/attendanceLectures';
import { fetchDirectorySupport } from '@/api/directorySupport';
import type { UserListRow } from '../types';
import UsersListPage from '../page';

const authState = vi.hoisted(() => ({ id: 1 }));
vi.mock("@/hooks/useAuth.helpers", () => ({ useAuth: () => ({ isAdmin: false, auth: { account: { id: authState.id } } }) }));
vi.mock('@/components/feature/WorkspaceShell', () => ({ WorkspaceShell: ({ children }: { children: ReactNode }) => children }));
vi.mock('@/api/enrolmentUsers', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/enrolmentUsers')>(), fetchEnrolmentUsersPage: vi.fn(),
}));
vi.mock('@/api/attendanceLectures', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/attendanceLectures')>(), fetchAttendanceModes: vi.fn(),
}));
vi.mock('@/api/directorySupport', () => ({ fetchDirectorySupport: vi.fn(async (query: { limit: number; attendanceMode?: string }) => ({
  count: query.attendanceMode ? 0 : 1, totalCount: 1, staffCount: query.attendanceMode ? 0 : 1, employerCount: 0,
  types: ['Tutor'], caseOwners: [],
  results: query.limit > 0 && !query.attendanceMode ? [{
    id: '7', uuid: null, name: 'Staff member', type: 'Tutor', source: 'staff', email: 'staff@example.test', group: '',
    subscriptionStatus: 'FullUser', subscriptionVerified: true, learningPlan: false, hasSignedIn: true,
  }] : [],
})) }));
const defaultSupport = vi.mocked(fetchDirectorySupport).getMockImplementation()!;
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
vi.mock('../components/CreateUserModal', () => ({
  CreateUserModal: ({ editing, onSaved }: { editing?: UserListRow; onSaved?: (row: UserListRow) => void }) => editing
    ? <button type="button" onClick={() => onSaved?.({ ...editing, name: 'Renamed learner' })}>Save synthetic learner</button>
    : null,
}));

const learner = (id: string, name: string): UserListRow => ({
  id, uuid: null, name, type: 'User', source: 'apprenticeship', email: `${id}@example.test`, group: '',
  subscriptionStatus: 'FullUser', subscriptionVerified: true, learningPlan: false, hasSignedIn: true,
  programmeStatus: 'Delivery',
});

beforeEach(() => {
  authState.id = 1;
  vi.mocked(fetchDirectorySupport).mockReset();
  vi.mocked(fetchDirectorySupport).mockImplementation(defaultSupport);
  vi.stubGlobal('AppIcon', AppIcon);
  vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('Unexpected request'); }));
  vi.mocked(fetchEnrolmentUsersPage).mockImplementation(async (query) => {
    const results = (query.type === 'Tutor' ? [] : [learner('11', 'Recorded learner'), learner('12', 'Live learner')])
      .filter((row) => !query.attendanceMode || (query.attendanceMode === 'lazy') === (row.id === '11'));
    return {
      count: results.length, results, totalCount: 2, activeCount: 0,
      facets: { programmes: [], caseOwners: [], types: ['User'], cohorts: [], groups: [] },
    };
  });
});
afterEach(() => { cleanup(); vi.clearAllMocks(); vi.unstubAllGlobals(); });

const view = () => render(<MemoryRouter initialEntries={['/users']}><UsersListPage /></MemoryRouter>);
const cellFor = async (name: string) => {
  const row = (await screen.findByText(name)).closest('tr')!;
  const column = screen.getAllByRole('columnheader').findIndex(h => h.textContent === 'Attendance mode');
  return within(row).getAllByRole('cell')[column];
};

it('shows each learner’s saved attendance mode, with no mode for staff', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: { 11: { mode: 'lazy', requestedMode: null } } });
  view();
  expect(await within(await cellFor('Recorded learner')).findByText('Recorded')).toBeInTheDocument();
  expect(within(await cellFor('Live learner')).getByText('Live Sessions')).toBeInTheDocument();
  expect(await cellFor('Staff member')).toHaveTextContent('—');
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
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: { 11: { mode: 'lazy', requestedMode: null } } });
  view();
  await within(await cellFor('Recorded learner')).findByText('Recorded');
  applyAttendanceFilter(mode);
  expect(await screen.findByText(shown)).toBeInTheDocument();
  await vi.waitFor(() => expect(screen.queryByText(hidden)).not.toBeInTheDocument());
  expect(screen.queryByText('Staff member')).not.toBeInTheDocument();
});

it('says why nothing is listed when the filter is set but the modes cannot load', async () => {
  vi.mocked(fetchAttendanceModes).mockRejectedValue(new Error('Forbidden'));
  view();
  await screen.findByText('Live learner');
  applyAttendanceFilter('live');
  expect(await screen.findByText(/Attendance modes could not be loaded/)).toBeInTheDocument();
  expect(screen.queryByText('Live learner')).not.toBeInTheDocument();
});

it('shows a dash rather than guessing a mode when the modes cannot load', async () => {
  vi.mocked(fetchAttendanceModes).mockRejectedValue(new Error('Forbidden'));
  view();
  const cell = await cellFor('Live learner');
  await vi.waitFor(() => expect(cell).toHaveTextContent('—'));
  expect(within(cell).queryByText('Live Sessions')).not.toBeInTheDocument();
});

it('makes unfiltered rows usable while their attendance cells are still loading', async () => {
  let finishModes!: (value: Awaited<ReturnType<typeof fetchAttendanceModes>>) => void;
  vi.mocked(fetchAttendanceModes).mockReturnValue(new Promise(resolve => { finishModes = resolve; }));
  view();
  const cell = await cellFor('Live learner');
  expect(cell).toHaveTextContent('…');
  expect(screen.getByText('Users (3)')).toBeInTheDocument();

  finishModes({ available: true, modes: {} });
  expect(await within(cell).findByText('Live Sessions')).toBeInTheDocument();
});

it('keeps attendance-filtered rows unavailable until their modes resolve', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValueOnce({ available: true, modes: {} });
  view();
  await within(await cellFor('Live learner')).findByText('Live Sessions');
  let finishModes!: (value: Awaited<ReturnType<typeof fetchAttendanceModes>>) => void;
  vi.mocked(fetchAttendanceModes).mockReturnValue(new Promise(resolve => { finishModes = resolve; }));

  applyAttendanceFilter('live');
  await vi.waitFor(() => expect(fetchAttendanceModes).toHaveBeenCalledTimes(2));
  expect(screen.queryByText('Live learner')).not.toBeInTheDocument();
  finishModes({ available: true, modes: {} });
  expect(await screen.findByText('Live learner')).toBeInTheDocument();
});

it('shows authorized learners while the support summary is still pending', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  let finish!: (value: Awaited<ReturnType<typeof fetchDirectorySupport>>) => void;
  vi.mocked(fetchDirectorySupport).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  view();
  expect(await screen.findByText('Live learner')).toBeInTheDocument();
  expect(screen.getByText('Users (—)')).toBeInTheDocument();
  expect(screen.getByRole('status')).toHaveTextContent('Loading staff and employer results');
  expect(within(screen.getByLabelText('User totals')).queryByText('Share unavailable')).not.toBeInTheDocument();
  expect(within(screen.getByLabelText('User totals')).getAllByText('Calculating share…').length).toBeGreaterThan(0);
  finish({ count: 1, totalCount: 1, staffCount: 1, employerCount: 0,
    types: ['Tutor'], caseOwners: [], results: [] });
  expect(await screen.findByText('Staff member')).toBeInTheDocument();
  expect(screen.getByText('Users (3)')).toBeInTheDocument();
});

it('keeps learner rows and retries when the support summary fails', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  vi.mocked(fetchDirectorySupport).mockRejectedValueOnce(new Error('Support offline'));
  view();
  expect(await screen.findByText('Live learner')).toBeInTheDocument();
  expect(await screen.findByRole('alert')).toHaveTextContent('Staff and employer results are unavailable');
  expect(within(screen.getByLabelText('User totals')).getAllByText('Share unavailable').length).toBeGreaterThan(0);
  expect(screen.getByText('Users (—)')).toBeInTheDocument();
  expect(screen.queryByText('Staff member')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Retry support results' }));
  expect(screen.getByText('Live learner')).toBeInTheDocument();
  expect(await screen.findByText('Staff member')).toBeInTheDocument();
  expect(screen.getByText('Users (3)')).toBeInTheDocument();
});

it('keeps learner rows but does not claim combined counts when the support slice fails', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  vi.mocked(fetchDirectorySupport).mockImplementationOnce(defaultSupport)
    .mockRejectedValueOnce(new Error('Slice offline'));
  view();
  expect(await screen.findByText('Live learner')).toBeInTheDocument();
  expect(await screen.findByRole('alert')).toHaveTextContent('Staff and employer results are unavailable');
  expect(screen.queryByText('Staff member')).not.toBeInTheDocument();
  expect(screen.getByText('Users (—)')).toBeInTheDocument();
});

it.each([401, 403])('keeps HTTP %s as a page-level authorization error', async status => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  vi.mocked(fetchDirectorySupport).mockRejectedValueOnce(Object.assign(new Error('Access denied'), { status }));
  view();
  expect(await screen.findByText('Access denied')).toBeInTheDocument();
  expect(screen.queryByText('Live learner')).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Retry support results' })).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
});

it('does not publish a later learner response after support denies the session', async () => {
  let finishLearners!: (value: Awaited<ReturnType<typeof fetchEnrolmentUsersPage>>) => void;
  vi.mocked(fetchEnrolmentUsersPage).mockImplementationOnce(() => new Promise(resolve => { finishLearners = resolve; }));
  vi.mocked(fetchDirectorySupport).mockRejectedValueOnce(Object.assign(new Error('Access denied'), { status: 403 }));
  view();
  expect(await screen.findByText('Access denied')).toBeInTheDocument();
  finishLearners({ count: 1, results: [learner('12', 'Live learner')], totalCount: 1, activeCount: 0,
    facets: { programmes: [], caseOwners: [], types: ['User'], cohorts: [], groups: [] } });
  await Promise.resolve();
  expect(screen.queryByText('Live learner')).not.toBeInTheDocument();
});

it('hides learners when the support slice reports a forbidden session', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  vi.mocked(fetchDirectorySupport).mockImplementationOnce(defaultSupport)
    .mockRejectedValueOnce(Object.assign(new Error('Access denied'), { status: 403 }));
  view();
  expect(await screen.findByText('Access denied')).toBeInTheDocument();
  expect(screen.queryByText('Live learner')).not.toBeInTheDocument();
  expect(screen.queryByText('Staff member')).not.toBeInTheDocument();
});

it('paginates only the known learner count during a support outage', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  vi.mocked(fetchDirectorySupport).mockRejectedValue(new Error('Support offline'));
  vi.mocked(fetchEnrolmentUsersPage).mockImplementation(async query => ({
    count: 10, totalCount: 10, activeCount: 0,
    results: Array.from({ length: Math.min(query.limit, 10 - query.offset) }, (_, index) =>
      learner(String(query.offset + index + 1), `Learner ${query.offset + index + 1}`)),
    facets: { programmes: [], caseOwners: [], types: ['User'], cohorts: [], groups: [] },
  }));
  view();
  expect(await screen.findByRole('alert')).toHaveTextContent('Staff and employer results are unavailable');
  expect(screen.getByRole('spinbutton', { name: 'Page number' })).toHaveAttribute('max', '2');
  fireEvent.click(screen.getByRole('button', { name: 'Next page' }));
  expect(await screen.findByText('Learner 9')).toBeInTheDocument();
  expect(screen.getByRole('spinbutton', { name: 'Page number' })).toHaveValue(2);
  expect(screen.getByText('Users (—)')).toBeInTheDocument();
});

it('does not reuse previous support rows or lose a selected staff filter after failure', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  view();
  expect(await screen.findByText('Staff member')).toBeInTheDocument();
  vi.mocked(fetchDirectorySupport).mockRejectedValueOnce(new Error('Support offline'));
  const type = screen.getByText('Type', { selector: 'label' }).nextElementSibling as HTMLSelectElement;
  fireEvent.change(type, { target: { value: 'Tutor' } });
  fireEvent.click(screen.getByRole('button', { name: 'Apply filters' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('Staff and employer results are unavailable');
  expect(type).toHaveValue('Tutor');
  expect(screen.queryByText('Staff member')).not.toBeInTheDocument();
  expect(screen.getByText('Users (—)')).toBeInTheDocument();
});

it('hides previous account rows and counts before a replacement support request fails', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  const rendered = view();
  expect(await screen.findByText('Staff member')).toBeInTheDocument();
  vi.mocked(fetchDirectorySupport).mockRejectedValueOnce(new Error('Support offline'));
  authState.id = 2;
  rendered.rerender(<MemoryRouter initialEntries={['/users']}><UsersListPage /></MemoryRouter>);
  expect(screen.queryByText('Staff member')).not.toBeInTheDocument();
  expect(await screen.findByRole('alert')).toHaveTextContent('Staff and employer results are unavailable');
  expect(screen.getByText('Users (—)')).toBeInTheDocument();
  expect(screen.getByText('Live learner')).toBeInTheDocument();
});

it('ignores an obsolete support slice after the filter changes', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  let finishSlice!: (value: Awaited<ReturnType<typeof fetchDirectorySupport>>) => void;
  vi.mocked(fetchDirectorySupport).mockImplementationOnce(defaultSupport)
    .mockImplementationOnce(() => new Promise(resolve => { finishSlice = resolve; }));
  view();
  await vi.waitFor(() => expect(fetchDirectorySupport).toHaveBeenCalledTimes(2));
  applyAttendanceFilter('live');
  expect(await screen.findByText('Live learner')).toBeInTheDocument();
  finishSlice({ count: 1, totalCount: 1, staffCount: 1, employerCount: 0,
    types: ['Tutor'], caseOwners: [], results: [] });
  await Promise.resolve();
  expect(screen.queryByText('Staff member')).not.toBeInTheDocument();
  expect(screen.getByText('Users (1)')).toBeInTheDocument();
});

it('keeps the current results while quick search is being typed, then hides them for the committed query', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  const normal = vi.mocked(fetchEnrolmentUsersPage).getMockImplementation()!;
  let finishSearch!: (value: Awaited<ReturnType<typeof fetchEnrolmentUsersPage>>) => void;
  vi.mocked(fetchEnrolmentUsersPage).mockImplementationOnce(normal)
    .mockImplementationOnce(() => new Promise(resolve => { finishSearch = resolve; }));
  view();
  expect(await screen.findByText('Recorded learner')).toBeInTheDocument();
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search users' }), { target: { value: 'renamed' } });
  expect(screen.getByText('Recorded learner')).toBeInTheDocument();
  expect(fetchEnrolmentUsersPage).toHaveBeenCalledTimes(1);
  await new Promise(resolve => setTimeout(resolve, 100));
  expect(fetchEnrolmentUsersPage).toHaveBeenCalledTimes(1);
  await vi.waitFor(() => expect(fetchEnrolmentUsersPage).toHaveBeenCalledTimes(2));
  expect(screen.queryByText('Recorded learner')).not.toBeInTheDocument();
  finishSearch({ count: 1, totalCount: 2, activeCount: 0,
    results: [learner('11', 'Renamed learner')],
    facets: { programmes: [], caseOwners: [], types: ['User'], cohorts: [], groups: [] },
  });
  expect(await screen.findByText('Renamed learner')).toBeInTheDocument();
});

it('shows an incompatible learner response as a page error without rendering directory rows', async () => {
  vi.mocked(fetchEnrolmentUsersPage).mockRejectedValue(new Error('The learner directory response is incompatible with this application version.'));
  view();
  expect(await screen.findByText(/learner directory response is incompatible/)).toBeInTheDocument();
  expect(screen.queryByText('Recorded learner')).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
});

it('cancels an uncommitted quick search when all filters are cleared', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  view();
  expect(await screen.findByText('Recorded learner')).toBeInTheDocument();
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search users' }), { target: { value: 'renamed' } });
  fireEvent.click(screen.getByRole('button', { name: 'Clear all' }));
  await new Promise(resolve => setTimeout(resolve, 220));
  expect(fetchEnrolmentUsersPage).toHaveBeenCalledTimes(1);
  expect(screen.getByRole('searchbox', { name: 'Search users' })).toHaveValue('');
  expect(screen.getByText('Recorded learner')).toBeInTheDocument();
});

it('keeps a confirmed edited learner visible during unfiltered revalidation', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  const normal = vi.mocked(fetchEnrolmentUsersPage).getMockImplementation()!;
  let finishRefresh!: (value: Awaited<ReturnType<typeof fetchEnrolmentUsersPage>>) => void;
  vi.mocked(fetchEnrolmentUsersPage).mockImplementationOnce(normal)
    .mockImplementationOnce(() => new Promise(resolve => { finishRefresh = resolve; }));
  view();
  expect(await screen.findByText('Recorded learner')).toBeInTheDocument();
  fireEvent.click(screen.getByTitle("Edit Recorded learner's details, placement and status"));
  fireEvent.click(screen.getByRole('button', { name: 'Save synthetic learner' }));
  expect(screen.getByText('Renamed learner')).toBeInTheDocument();
  expect(screen.queryByText('Loading user results…')).not.toBeInTheDocument();
  finishRefresh({ count: 2, totalCount: 2, activeCount: 0,
    results: [learner('11', 'Renamed learner'), learner('12', 'Live learner')],
    facets: { programmes: [], caseOwners: [], types: ['User'], cohorts: [], groups: [] },
  });
  expect(await screen.findByText('Renamed learner')).toBeInTheDocument();
});
