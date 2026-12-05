import type { ReactNode } from 'react';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { AppIcon } from '@/components/feature/AppIcon';
import { fetchEnrolmentUsers, fetchUserDirectoryFacets, fetchUserDirectoryPage } from '@/api/enrolmentUsers';
import { fetchAttendanceModes, updateAttendanceMode } from '@/api/attendanceLectures';
import { importEnrolmentUsers, type LearnerImportResult } from '@/api/enrolmentUserImport';
import type { UserListRow } from './types';
import UsersListPage from './page';

vi.mock("@/hooks/useAuth.helpers", () => ({ useAuth: () => ({ isAdmin: true }) }));
vi.mock('@/components/feature/WorkspaceShell', () => ({ WorkspaceShell: ({ children }: { children: ReactNode }) => children }));
vi.mock('@/api/enrolmentUsers', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/enrolmentUsers')>(), fetchUserDirectoryPage: vi.fn(),
  fetchUserDirectoryFacets: vi.fn(), fetchEnrolmentUsers: vi.fn(),
}));
vi.mock('@/api/attendanceLectures', () => ({ fetchAttendanceModes: vi.fn(), updateAttendanceMode: vi.fn() }));
vi.mock('@/api/enrolmentUserImport', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/enrolmentUserImport')>(), importEnrolmentUsers: vi.fn(),
}));
vi.mock('@/api/staffUsers', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/staffUsers')>(), fetchStaffUsers: vi.fn(async () => []),
}));
vi.mock('@/api/employers', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/employers')>(), listEmployers: vi.fn(async () => ({ results: [] })),
}));
vi.mock('@/api/curriculum', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/curriculum')>(),
  fetchProgrammes: vi.fn(async () => []), fetchCohorts: vi.fn(async () => []), fetchGroups: vi.fn(async () => []),
}));

beforeEach(() => {
  vi.stubGlobal('AppIcon', AppIcon);
  vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('Unexpected request'); }));
});
afterEach(() => { cleanup(); vi.clearAllMocks(); vi.unstubAllGlobals(); });

it('refreshes the directory after importing the validated workbook', async () => {
  const learner: UserListRow = {
    id: '500', uuid: null, name: 'Imported Learner', type: 'User', source: 'commercial',
    email: 'imported@example.test', group: '', subscriptionStatus: 'FullUser',
    subscriptionVerified: true, learningPlan: false, hasAccount: true,
  };
  const result: LearnerImportResult = {
    count: 1, imported: 0, results: [], errors: [],
    preview: [{ row: 2, name: learner.name, email: learner.email, programme: '', cohort: '', group: '' }],
  };
  const page = { total: 0, results: [], page: 1, pageSize: 8, attendanceAvailable: false };
  const facets = { learners: 0, active: 0, caseOwners: [], types: [], placements: [] };
  vi.mocked(fetchUserDirectoryPage).mockResolvedValueOnce(page).mockResolvedValue({ ...page, total: 1, results: [learner] });
  vi.mocked(fetchUserDirectoryFacets).mockResolvedValueOnce(facets).mockResolvedValue({ ...facets, learners: 1 });
  vi.mocked(importEnrolmentUsers).mockResolvedValueOnce(result).mockResolvedValueOnce({ ...result, imported: 1, results: [learner] });
  render(<MemoryRouter><UsersListPage /></MemoryRouter>);
  await screen.findByText(/No users yet/);
  expect(screen.getByRole('button', { name: 'Download template' })).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Upload learners' }));
  const workbook = new File(['workbook'], 'learners.xlsx');
  fireEvent.change(screen.getByLabelText('Completed template'), { target: { files: [workbook] } });
  fireEvent.click(screen.getByRole('button', { name: 'Validate file' }));
  const save = await screen.findByRole('button', { name: 'Import 1 learners' });
  expect(fetchUserDirectoryPage).toHaveBeenCalledTimes(1);
  fireEvent.click(save);
  await screen.findByText('1 learner imported successfully.');
  fireEvent.click(screen.getByRole('button', { name: 'Done' }));
  await waitFor(() => expect(fetchUserDirectoryPage).toHaveBeenCalledTimes(2));
  expect(await screen.findByText('Imported Learner')).toBeInTheDocument();
  expect(screen.getByText('Showing 1 to 1 of 1 users')).toBeInTheDocument();
});

it('loads the full learner list only when opening bulk actions and applies selections across pages', async () => {
  const rows: UserListRow[] = Array.from({ length: 26 }, (_, index) => ({
    id: String(index + 1), uuid: null, name: `Learner ${index + 1}`, type: 'User', source: 'apprenticeship',
    email: `${index}@example.test`, group: '', subscriptionStatus: 'FullUser', subscriptionVerified: true, learningPlan: false,
  }));
  vi.mocked(fetchUserDirectoryPage).mockResolvedValue({ total: rows.length, results: rows.slice(0, 8), page: 1, pageSize: 8, attendanceAvailable: true });
  vi.mocked(fetchUserDirectoryFacets).mockResolvedValue({ learners: rows.length, active: 0, caseOwners: [], types: [], placements: [] });
  vi.mocked(fetchEnrolmentUsers).mockResolvedValue(rows);
  vi.mocked(fetchAttendanceModes).mockResolvedValue({ available: true, modes: {} });
  vi.mocked(updateAttendanceMode).mockResolvedValue({ mode: 'live' } as Awaited<ReturnType<typeof updateAttendanceMode>>);
  render(<MemoryRouter initialEntries={['/users']}><UsersListPage /></MemoryRouter>);
  await screen.findByText('Learner 1', { exact: true });
  expect(fetchEnrolmentUsers).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Bulk actions' }));
  const dialog = await screen.findByRole('dialog');
  const bulk = within(dialog);
  fireEvent.click(bulk.getByRole('checkbox', { name: 'Select Learner 1' }));
  fireEvent.click(bulk.getByRole('button', { name: 'Next page' }));
  fireEvent.click(bulk.getByRole('checkbox', { name: 'Select Learner 26' }));
  fireEvent.click(bulk.getByRole('button', { name: 'Apply to 2 selected' }));
  fireEvent.click(bulk.getByRole('button', { name: 'Confirm' }));
  await waitFor(() => expect(updateAttendanceMode).toHaveBeenCalledTimes(2));
  expect(vi.mocked(updateAttendanceMode).mock.calls.map(call => call.slice(0, 3)))
    .toEqual([['apprenticeship', '1', 'live'], ['apprenticeship', '26', 'live']]);
  expect(fetchEnrolmentUsers).toHaveBeenCalledOnce();
});
