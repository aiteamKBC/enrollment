import type { ReactNode } from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { AppIcon } from '@/components/feature/AppIcon';
import { fetchEnrolmentUsersPage, fetchLearnerDirectoryMetadata } from '@/api/enrolmentUsers';
import { fetchAttendanceModes } from '@/api/attendanceLectures';
import { fetchDirectorySupport, fetchSupportDirectoryMetadata } from '@/api/directorySupport';
import type { UserListRow } from '../types';
import UsersListPage from '../page';

const authState = vi.hoisted(() => ({ id: 1 }));
vi.mock("@/hooks/useAuth.helpers", () => ({ useAuth: () => ({ isAdmin: false, auth: { account: { id: authState.id } } }) }));
vi.mock('@/components/feature/WorkspaceShell', () => ({ WorkspaceShell: ({ children }: { children: ReactNode }) => children }));
vi.mock('@/api/enrolmentUsers', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/enrolmentUsers')>(), fetchEnrolmentUsersPage: vi.fn(), fetchLearnerDirectoryMetadata: vi.fn(),
}));
vi.mock('@/api/attendanceLectures', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/attendanceLectures')>(), fetchAttendanceModes: vi.fn(),
}));
vi.mock('@/api/directorySupport', () => ({ fetchSupportDirectoryMetadata: vi.fn(), fetchDirectorySupport: vi.fn(async (query: { limit: number; attendanceMode?: string; includeMetadata?: boolean }) => ({
  count: query.attendanceMode ? 0 : 1, staffCount: query.attendanceMode ? 0 : 1, employerCount: 0,
  ...(query.includeMetadata === false ? {} : { totalCount: 1, types: ['Tutor'], caseOwners: [] }),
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

const metadata = { totalCount: 2, activeCount: 0,
  facets: { programmes: [], caseOwners: [], types: ['User'], cohorts: [], groups: [] } };

beforeEach(() => {
  authState.id = 1;
  vi.mocked(fetchDirectorySupport).mockReset();
  vi.mocked(fetchDirectorySupport).mockImplementation(defaultSupport);
  vi.mocked(fetchLearnerDirectoryMetadata).mockReset().mockResolvedValue(metadata);
  vi.mocked(fetchSupportDirectoryMetadata).mockReset().mockResolvedValue({ totalCount: 1, types: ['Tutor'], caseOwners: [] });
  vi.stubGlobal('AppIcon', AppIcon);
  vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('Unexpected request'); }));
  vi.mocked(fetchEnrolmentUsersPage).mockImplementation(async (query) => {
    const results = (query.type === 'Tutor' ? [] : [learner('11', 'Recorded learner'), learner('12', 'Live learner')])
      .filter((row) => !query.attendanceMode || (query.attendanceMode === 'lazy') === (row.id === '11'));
    return {
      count: results.length, results, ...metadata,
    };
  });
});
afterEach(() => { cleanup(); vi.clearAllMocks(); vi.unstubAllGlobals(); });

const view = (path = '/users') => render(<MemoryRouter initialEntries={[path]}><UsersListPage /></MemoryRouter>);
it('loads the Users table without an attendance column or a separate attendance read', async () => {
  view();
  expect(screen.queryByText('Loading user results…')).not.toBeInTheDocument();
  expect(await screen.findByText('Staff member')).toBeInTheDocument();
  expect(screen.queryByText(/Showing .* users/)).not.toBeInTheDocument();
  expect(screen.queryByRole('columnheader', { name: 'Attendance mode' })).not.toBeInTheDocument();
  expect(fetchAttendanceModes).not.toHaveBeenCalled();
});

it('omits the Learning Plan column and requests rows without plan and invitation metadata', async () => {
  vi.mocked(fetchEnrolmentUsersPage).mockResolvedValue({
    ...metadata, count: 1,
    results: [{ ...learner('11', 'Example learner'), hasSignedIn: false, hasLearningPlan: true, programmeStatus: 'Active' }],
  });
  view();
  expect(await screen.findByText('Example learner')).toBeInTheDocument();
  expect(screen.queryByRole('columnheader', { name: 'Learning plan' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /learning plan|shift module|send invitation|copy set-password link/i })).not.toBeInTheDocument();
  expect(screen.getByTitle("Edit Example learner's details, placement and status")).toBeInTheDocument();
  expect(fetchEnrolmentUsersPage).toHaveBeenCalledWith(expect.objectContaining({ includeActionMetadata: false }), expect.any(AbortSignal));
  expect(fetchDirectorySupport).toHaveBeenCalledWith(expect.objectContaining({ includeActionMetadata: false }), expect.any(AbortSignal), expect.anything());
});

it.each(['Enter', 'Apply filters'])('applies the Name filter with %s', async (submit) => {
  const user = userEvent.setup();
  view();
  await screen.findByText('Staff member');
  vi.mocked(fetchEnrolmentUsersPage).mockResolvedValueOnce({
    ...metadata, count: 1, results: [learner('13', 'Morgan learner')],
  });

  await user.type(screen.getByRole('textbox', { name: 'Name' }), 'mo');
  expect(fetchEnrolmentUsersPage).toHaveBeenCalledTimes(1);
  if (submit === 'Enter') {
    await user.keyboard('{Enter}');
  } else {
    await user.click(screen.getByRole('button', { name: 'Apply filters' }));
  }

  expect(await screen.findByText('Morgan learner')).toBeInTheDocument();
  expect(fetchEnrolmentUsersPage).toHaveBeenCalledTimes(2);
  expect(fetchEnrolmentUsersPage).toHaveBeenLastCalledWith(expect.objectContaining({ name: 'mo', offset: 0 }), expect.any(AbortSignal));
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
  await screen.findByText('Staff member');
  applyAttendanceFilter(mode);
  expect(await screen.findByText(shown)).toBeInTheDocument();
  await vi.waitFor(() => expect(screen.queryByText(hidden)).not.toBeInTheDocument());
  expect(screen.queryByText('Staff member')).not.toBeInTheDocument();
  expect(fetchAttendanceModes).not.toHaveBeenCalled();
});

it('says why nothing is listed when the filter is set but the modes cannot load', async () => {
  view();
  await screen.findByText('Staff member');
  vi.mocked(fetchEnrolmentUsersPage).mockResolvedValueOnce({ count: 0, results: [], attendanceAvailable: false });
  applyAttendanceFilter('live');
  expect(await screen.findByText(/Attendance modes could not be loaded/)).toBeInTheDocument();
  expect(screen.queryByText('Live learner')).not.toBeInTheDocument();
});

it('shows authorized learners while the support summary is still pending', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  let finish!: (value: Awaited<ReturnType<typeof fetchDirectorySupport>>) => void;
  vi.mocked(fetchDirectorySupport).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  view();
  expect(screen.getByRole('heading', { name: 'Users' })).toBeInTheDocument();
  expect(await screen.findByText('Live learner')).toBeInTheDocument();
  expect(screen.queryByText(/Showing .* matching learner/)).not.toBeInTheDocument();
  expect(screen.getByRole('status')).toHaveTextContent('Loading staff and employer results');
  expect(within(screen.getByLabelText('User totals')).queryByText('Share unavailable')).not.toBeInTheDocument();
  expect(within(screen.getByLabelText('User totals')).getAllByText('Calculating share…').length).toBeGreaterThan(0);
  finish({ count: 1, totalCount: 1, staffCount: 1, employerCount: 0,
    types: ['Tutor'], caseOwners: [], results: [] });
  expect(await screen.findByText('Staff member')).toBeInTheDocument();
  expect(screen.getByText('Staff member')).toBeInTheDocument();
});

it('keeps learner rows and retries when the support summary fails', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  vi.mocked(fetchDirectorySupport).mockRejectedValueOnce(new Error('Support offline'));
  view();
  expect(await screen.findByText('Live learner')).toBeInTheDocument();
  expect(await screen.findByRole('alert')).toHaveTextContent('Staff and employer results are unavailable');
  expect(within(screen.getByLabelText('User totals')).getAllByText('Share unavailable').length).toBeGreaterThan(0);
  expect(screen.queryByText(/Showing .* matching learner/)).not.toBeInTheDocument();
  expect(screen.queryByText('Staff member')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Retry support results' }));
  expect(screen.getByText('Live learner')).toBeInTheDocument();
  expect(await screen.findByText('Staff member')).toBeInTheDocument();
  expect(screen.getByText('Staff member')).toBeInTheDocument();
});

it('keeps the support retry in the table footer during a search', async () => {
  vi.mocked(fetchDirectorySupport).mockRejectedValueOnce(new Error('Support offline'));
  view('/users?search=learner');

  const footer = await screen.findByRole('alert');
  expect(footer).toHaveTextContent('Staff and employer results are unavailable.');
  expect(footer).not.toHaveTextContent(/Showing|Loading user results/i);
  expect(screen.queryByText(/Staff and employer results are unavailable\. Learners remain available/)).not.toBeInTheDocument();
  fireEvent.click(within(footer).getByRole('button', { name: 'Retry support results' }));
  expect(await screen.findByText('Staff member')).toBeInTheDocument();
});

it('keeps learner rows but does not claim combined counts when the support slice fails', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  vi.mocked(fetchDirectorySupport).mockImplementationOnce(defaultSupport)
    .mockRejectedValueOnce(new Error('Slice offline'));
  view();
  expect(await screen.findByText('Live learner')).toBeInTheDocument();
  expect(await screen.findByRole('alert')).toHaveTextContent('Staff and employer results are unavailable');
  expect(screen.queryByText('Staff member')).not.toBeInTheDocument();
  expect(screen.queryByText(/Showing .* matching learner/)).not.toBeInTheDocument();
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
  expect(screen.queryByText(/Showing .* matching learner/)).not.toBeInTheDocument();
});

it('keeps the Users heading while jumping to the last page of a large directory', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  const total = 50001;
  vi.mocked(fetchEnrolmentUsersPage).mockImplementation(async ({ offset, limit }) => ({
    count: total, totalCount: total, activeCount: 0,
    results: Array.from({ length: Math.min(limit, total - offset) }, (_, index) =>
      learner(String(offset + index + 1), `Learner ${offset + index + 1}`)),
    facets: { programmes: [], caseOwners: [], types: ['User'], cohorts: [], groups: [] },
  }));

  view();
  expect(screen.getByRole('heading', { name: 'Users' })).toBeInTheDocument();
  expect(await screen.findByText('of 6251')).toBeInTheDocument();
  const totals = within(screen.getByLabelText('User totals'));
  fireEvent.click(screen.getByRole('button', { name: 'Last page' }));
  expect(screen.getByRole('heading', { name: 'Users' })).toBeInTheDocument();
  expect(totals.getByText('Across all roles')).toBeInTheDocument();
  expect(await screen.findByText('Staff member')).toBeInTheDocument();
  expect(screen.getByText('Learner 50001')).toBeInTheDocument();
  expect(screen.getByText('Staff member')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Next page' })).toBeDisabled();
  expect(fetchEnrolmentUsersPage).toHaveBeenLastCalledWith(expect.objectContaining({ includeMetadata: false, offset: 50000 }), expect.any(AbortSignal));
  expect(fetchDirectorySupport).toHaveBeenLastCalledWith(expect.objectContaining({ includeMetadata: false, offset: 0, limit: 7 }), expect.any(AbortSignal));
  fireEvent.click(screen.getByRole('button', { name: 'Previous page' }));
  expect(await screen.findByText('Learner 49993')).toBeInTheDocument();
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
  expect(screen.queryByText(/Showing .* matching learner/)).not.toBeInTheDocument();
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
  expect(fetchEnrolmentUsersPage).toHaveBeenLastCalledWith(expect.objectContaining({ includeMetadata: undefined }), expect.any(AbortSignal));
  expect(screen.queryByText(/Showing .* matching learner/)).not.toBeInTheDocument();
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
  expect(screen.getByText('of 1')).toBeInTheDocument();
});

it('keeps the current results while quick search is being typed, then hides them for the committed query', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  const normal = vi.mocked(fetchEnrolmentUsersPage).getMockImplementation()!;
  let finishSearch!: (value: Awaited<ReturnType<typeof fetchEnrolmentUsersPage>>) => void;
  vi.mocked(fetchEnrolmentUsersPage).mockImplementationOnce(normal)
    .mockImplementationOnce(() => new Promise(resolve => { finishSearch = resolve; }));
  view();
  expect(await screen.findByText('Recorded learner')).toBeInTheDocument();
  const totals = within(screen.getByLabelText('User totals'));
  expect(await totals.findByText('Across all roles')).toBeInTheDocument();
  let finishSupport!: (value: Awaited<ReturnType<typeof fetchDirectorySupport>>) => void;
  vi.mocked(fetchDirectorySupport).mockImplementationOnce(() => new Promise(resolve => { finishSupport = resolve; }));
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search users' }), { target: { value: 'renamed' } });
  expect(screen.getByText('Recorded learner')).toBeInTheDocument();
  expect(screen.queryByText(/Showing current results while search updates/)).not.toBeInTheDocument();
  expect(fetchEnrolmentUsersPage).toHaveBeenCalledTimes(1);
  await new Promise(resolve => setTimeout(resolve, 100));
  expect(fetchEnrolmentUsersPage).toHaveBeenCalledTimes(1);
  await vi.waitFor(() => expect(fetchEnrolmentUsersPage).toHaveBeenCalledTimes(2));
  expect(screen.queryByText('Recorded learner')).not.toBeInTheDocument();
  expect(screen.queryByText('Loading user results…')).not.toBeInTheDocument();
  expect(screen.queryByText(/Showing .* users/)).not.toBeInTheDocument();
  expect(screen.getByRole('heading', { name: 'Users' })).toBeInTheDocument();
  expect(totals.getByText('Across all roles')).toBeInTheDocument();
  expect(totals.queryByText('Updating staff and employer totals')).not.toBeInTheDocument();
  const search = expect.objectContaining({ search: 'renamed', searchBy: 'name', includeMetadata: false });
  expect(screen.getByRole('searchbox', { name: 'Search users' })).toHaveAttribute('placeholder', 'Search by name...');
  expect(fetchEnrolmentUsersPage).toHaveBeenLastCalledWith(search, expect.any(AbortSignal));
  expect(fetchDirectorySupport).toHaveBeenLastCalledWith(search, expect.any(AbortSignal), { revalidate: false });
  finishSearch({ count: 1, results: [learner('11', 'Renamed learner')] });
  expect(await screen.findByText('Renamed learner')).toBeInTheDocument();
  expect(screen.queryByText(/Showing .* matching learner/)).not.toBeInTheDocument();
  expect(screen.queryByText(/Loading staff and employer results/)).not.toBeInTheDocument();
  finishSupport({ count: 1, staffCount: 1, employerCount: 0, results: [] });
  expect(await screen.findByText('Staff member')).toBeInTheDocument();
  expect(totals.getByText('3')).toBeInTheDocument();
  expect(screen.getByRole('heading', { name: 'Users' })).toBeInTheDocument();
});

it('refreshes expired metadata independently and preserves valid results on failure', async () => {
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  view();
  expect(await screen.findByText('Staff member')).toBeInTheDocument();
  const realNow = Date.now;
  const clock = vi.spyOn(Date, 'now').mockImplementation(() => realNow() + 61_000);
  let rejectMetadata!: (reason: Error) => void;
  vi.mocked(fetchSupportDirectoryMetadata).mockImplementationOnce(() => new Promise((_, reject) => { rejectMetadata = reject; }));
  try {
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search users' }), { target: { value: 'learner' } });
    await vi.waitFor(() => expect(fetchEnrolmentUsersPage).toHaveBeenLastCalledWith(
      expect.objectContaining({ search: 'learner', includeMetadata: false }), expect.any(AbortSignal),
    ));
    expect(fetchDirectorySupport).toHaveBeenCalledWith(
      expect.objectContaining({ search: 'learner', limit: 0, includeMetadata: false }), expect.any(AbortSignal), { revalidate: false },
    );
    expect(await screen.findByText('Staff member')).toBeInTheDocument();
    expect(fetchLearnerDirectoryMetadata).toHaveBeenCalledTimes(1);
    expect(fetchSupportDirectoryMetadata).toHaveBeenCalledTimes(1);
    await act(async () => { rejectMetadata(new Error('Metadata unavailable')); });
    expect(screen.getByText('Staff member')).toBeInTheDocument();
    expect(within(screen.getByLabelText('User totals')).getByText('3')).toBeInTheDocument();
  } finally {
    clock.mockRestore();
  }
});

it('reuses exact count snapshots and visited pages until they expire', async () => {
  vi.mocked(fetchEnrolmentUsersPage).mockImplementation(async ({ offset, limit }) => ({
    ...metadata, count: 24, countToken: 'directory-count', countAsOf: Date.now(),
    results: Array.from({ length: limit }, (_, index) => learner(String(offset + index + 1), `Learner ${offset + index + 1}`)),
  }));
  view();
  await screen.findByText('of 4');
  expect(screen.queryByText(/Showing .* users/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Next page' }));
  await screen.findByText('of 4');
  expect(screen.queryByText(/Showing .* users/)).not.toBeInTheDocument();
  expect(fetchEnrolmentUsersPage).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 8, countToken: 'directory-count' }), expect.any(AbortSignal));
  fireEvent.click(screen.getByRole('button', { name: 'Next page' }));
  await screen.findByText('of 4');
  expect(screen.queryByText(/Showing .* users/)).not.toBeInTheDocument();
  expect(fetchEnrolmentUsersPage).toHaveBeenCalledTimes(3);
  const supportRequests = vi.mocked(fetchDirectorySupport).mock.calls.length;
  fireEvent.click(screen.getByRole('button', { name: 'First page' }));
  expect(screen.getByText('Learner 1')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Next page' }));
  expect(screen.getByText('Learner 9')).toBeInTheDocument();
  expect(fetchEnrolmentUsersPage).toHaveBeenCalledTimes(3);
  expect(fetchDirectorySupport).toHaveBeenCalledTimes(supportRequests);

  const now = Date.now;
  const clock = vi.spyOn(Date, 'now').mockImplementation(() => now() + 31_000);
  try {
    fireEvent.click(screen.getByRole('button', { name: 'First page' }));
    await screen.findByText('of 4');
    expect(screen.queryByText(/Showing .* users/)).not.toBeInTheDocument();
    expect(fetchEnrolmentUsersPage).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 0, countToken: undefined }), expect.any(AbortSignal));
    expect(fetchEnrolmentUsersPage).toHaveBeenCalledTimes(4);
  } finally {
    clock.mockRestore();
  }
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
  const totals = within(screen.getByLabelText('User totals'));
  expect(await totals.findByText('Across all roles')).toBeInTheDocument();
  fireEvent.click(screen.getByTitle("Edit Recorded learner's details, placement and status"));
  fireEvent.click(await screen.findByRole('button', { name: 'Save synthetic learner' }));
  expect(screen.getByText('Renamed learner')).toBeInTheDocument();
  expect(totals.getByText('Updating staff and employer totals')).toBeInTheDocument();
  expect(fetchDirectorySupport).toHaveBeenLastCalledWith(expect.objectContaining({ includeMetadata: false }), expect.any(AbortSignal), { revalidate: true });
  expect(screen.queryByText('Loading user results…')).not.toBeInTheDocument();
  finishRefresh({ count: 2, totalCount: 2, activeCount: 0,
    results: [learner('11', 'Renamed learner'), learner('12', 'Live learner')],
    facets: { programmes: [], caseOwners: [], types: ['User'], cohorts: [], groups: [] },
  });
  expect(await screen.findByText('Renamed learner')).toBeInTheDocument();
});
it('puts Name, Email and Case owner first and applies the two status filters independently', async () => {
  render(<MemoryRouter><UsersListPage /></MemoryRouter>);
  await screen.findByText('Live learner');
  const form = screen.getByRole('form', { name: 'Filter users' });
  const filter = within(form);
  const labels = Array.from(form.querySelectorAll('label')).slice(0, 3).map(label => label.textContent);
  expect(labels).toEqual(['Name', 'Email', 'Case owner']);
  const subscription = filter.getByLabelText('Subscription status');
  vi.spyOn(subscription, 'getBoundingClientRect').mockReturnValue(new DOMRect(12, 100, 160, 30));
  fireEvent.keyDown(subscription, { key: 'ArrowDown' });
  const options = screen.getByRole('group', { name: 'Subscription status' });
  expect(options.parentElement).toBe(document.body);
  fireEvent.click(within(options).getByRole('checkbox', { name: 'FullUser' }));
  fireEvent.click(within(options).getByRole('checkbox', { name: 'Invited' }));
  fireEvent.keyDown(within(options).getByRole('checkbox', { name: 'Invited' }), { key: 'Escape' });
  expect(subscription).toHaveFocus();
  expect(options).not.toBeInTheDocument();
  fireEvent.change(filter.getByLabelText('Status', { exact: true }), { target: { value: 'Active' } });
  fireEvent.click(filter.getByRole('button', { name: 'Apply filters' }));
  await waitFor(() => expect(fetchEnrolmentUsersPage).toHaveBeenLastCalledWith(
    expect.objectContaining({ statuses: ['FullUser', 'Invited'], programmeStatus: 'Active' }),
    expect.any(AbortSignal),
  ));
});
