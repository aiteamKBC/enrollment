import { DELIVERY_STATUS, PLAN_EDITABLE_STATUSES, isLearnerRow, uniqueDirectoryRows, type DirectoryRow } from './page.helpers';
import { WorkspaceMetricContent } from '@/components/ui/WorkspaceMetricContent';
import { useMemo, useRef, useState, useEffect, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { useLocation, useNavigate } from 'react-router-dom';
import { UsersRouteFrame } from '@/router/UsersRouteFrame';
import { AppIcon } from '@/components/feature/AppIcon';
import { AdminPageHeader } from '@/pages/admin/_shared/AdminPage';
import { useAuth } from "@/hooks/useAuth.helpers";
import { useListQueryState } from '@/hooks/useListQueryState';
import { fetchEnrolmentUsers, fetchEnrolmentUsersPage, fetchLearnerDirectoryOptions, STATUS_OPTIONS, TYPE_OPTIONS, PROGRAMME_STATUS_OPTIONS, type LearnerDirectoryFacets } from '@/api/enrolmentUsers';
import { type StaffUserRow } from '@/api/staffUsers';
import { fetchProgrammes, fetchCohorts, fetchGroups, peekProgrammes, peekCohorts, peekGroups } from '@/api/curriculum';
import { type EmployerRow } from '@/api/employers';
import { fetchDirectorySupport } from '@/api/directorySupport';
import { fetchAttendanceModes, type SavedAttendanceMode } from '@/api/attendanceLectures';
import type { UserListRow, UsersFilter } from './types';
import { StatusBadge, Pagination, inputClass, btnPrimary, btnSecondary } from './components/ui';
import { SendInvitationButton } from './components/SendInvitationButton';
import { CopyInvitationLinkButton } from './components/CopyInvitationLinkButton';
import { CreateUserModal } from './components/CreateUserModal';
import { DownloadLearnerTemplateButton } from './components/DownloadLearnerTemplateButton';
import { ImportLearnersModal } from './components/ImportLearnersModal';
import { CreateStaffModal } from './components/CreateStaffModal';
import { CreateEmployerModal } from './components/CreateEmployerModal';
import { EditStaffModal } from './components/EditStaffModal';
import { LearningPlanModal } from './components/LearningPlanModal';
import { ShiftModuleModal } from './components/ShiftModuleModal';
import { BulkAttendanceModeModal } from './components/BulkAttendanceModeModal';
import { SkeletonBlock, TableBodySkeleton } from '@/components/feature/Skeletons';
import { useDelayedSkeleton } from '@/components/feature/useDelayedSkeleton';
import { UsersPortalFilterIcon, UsersPortalHeroShape } from '@/components/feature/UsersPortalVisuals';
import './usersPortal.css';

const PAGE_SIZE = 8;
// Shifting a learner between modules is for learners already being taught: they
// have a plan and have started on it. Not Delivery — nothing has begun there, so
// the plan itself is still the thing to edit — and not Withdrawn or Completed,
// where there is no remaining delivery to move.
const SHIFT_STATUSES: string[] = ['Active', 'On break'];
type SummaryFilter = 'all' | 'learners' | 'admins' | 'employers' | 'active';

function employerToRow(e: EmployerRow): DirectoryRow {
  return {
    id: e.id,
    uuid: null,
    name: e.name,
    type: 'Employer',
    email: e.email,
    group: e.employerGroupNames.join(', '),
    subscriptionStatus: '',
    subscriptionVerified: false,
    learningPlan: false,
    programmeStatus: '',
    source: 'employer',
    // Kept whole so the edit modal can prefill without a refetch.
    employer: e,
  };
}

const EMPTY_FILTER: UsersFilter = {
  userName: '', groups: [], email: '', statuses: [], type: 'all', programme: '', cohort: '',
  programmeStatus: '', niNumber: '', caseOwner: 'any', attendanceMode: '', page: 1, pageSize: PAGE_SIZE,
};
const DIRECTORY_QUERY_DEFAULTS = {
  search: '', summary: 'all', page: 1, name: '', email: '', groups: '', statuses: '',
  type: 'all', programme: '', cohort: '', programmeStatus: '', caseOwner: 'any', attendanceMode: '',
};
const EMPTY_FACETS: LearnerDirectoryFacets = {
  programmes: [], caseOwners: [], types: [], cohorts: [], groups: [],
};
const encodeFilterList = (values?: string[]) => (values || []).join('~');
const decodeFilterList = (value: string) => value ? value.split('~').filter(Boolean) : [];

function initials(name: string) {
  return name.split(' ').filter(Boolean).map((w) => w[0]).slice(0, 2).join('').toUpperCase();
}

function MultiSelect({ label, placeholder, options, selected, onChange, disabled = false }: { label: string; placeholder: string; options: string[]; selected: string[]; onChange: (next: string[]) => void; disabled?: boolean }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onDoc = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener('mousedown', onDoc);
    return () => document.removeEventListener('mousedown', onDoc);
  }, []);
  // A filter that becomes disabled while its list is open would otherwise leave
  // the panel hanging over the card with nothing behind it.
  useEffect(() => { if (disabled) setOpen(false); }, [disabled]);
  const toggle = (opt: string) => onChange(selected.includes(opt) ? selected.filter((s) => s !== opt) : [...selected, opt]);
  return (
    <div>
      <label className="block text-[12px] font-semibold text-foreground-800 mb-1">{label}</label>
      <div className="relative" ref={ref}>
        <button
          type="button"
          disabled={disabled}
          onClick={() => setOpen((o) => !o)}
          className={`${inputClass} text-left flex items-center justify-between ${disabled ? 'cursor-not-allowed opacity-60' : 'cursor-pointer'}`}
        >
          <span className={selected.length ? 'text-foreground-900 truncate' : 'text-foreground-300'}>{selected.length ? selected.join(', ') : placeholder}</span>
          <AppIcon className="ri-arrow-down-s-line text-foreground-400 shrink-0" />
        </button>
        {open && !disabled && (
          <div className="absolute z-20 mt-1 w-full bg-background-50 border border-foreground-200 rounded-lg shadow-lg max-h-56 overflow-y-auto py-1">
            {options.length === 0 && <p className="px-3 py-1.5 text-[12px] text-foreground-300">No options</p>}
            {options.map((opt) => (
              <label key={opt} className="flex items-center gap-2 px-3 py-1.5 text-[12px] text-foreground-700 hover:bg-background-100 cursor-pointer">
                <input type="checkbox" checked={selected.includes(opt)} onChange={() => toggle(opt)} className="accent-primary-500" />{opt}
              </label>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function TextFilter({ label, value, onChange, placeholder }: { label: string; value: string; onChange: (v: string) => void; placeholder?: string }) {
  return (
    <div>
      <label className="block text-[12px] font-semibold text-foreground-800 mb-1">{label}</label>
      <input className={inputClass} placeholder={placeholder} value={value} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}

function SelectFilter({ label, value, options, onChange, disabled = false }: { label: string; value: string; options: { value: string; label: string }[]; onChange: (v: string) => void; disabled?: boolean }) {
  return (
    <div>
      <label className="block text-[12px] font-semibold text-foreground-800 mb-1">{label}</label>
      <select className={`${inputClass} ${disabled ? 'cursor-not-allowed opacity-60' : 'cursor-pointer'}`} disabled={disabled} value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    </div>
  );
}

function UserMetricCard({ icon, label, value, detail, onClick, active = false, loading = false }: { icon: string; label: string; value: ReactNode; detail: ReactNode; onClick?: () => void; active?: boolean; loading?: boolean }) {
  const surface = `card-premium flex min-h-[88px] items-center gap-3 rounded-xl border border-foreground-200/60 bg-background-50 px-3.5 py-3 text-left transition ${active ? 'ring-2 ring-primary-300' : 'hover:bg-primary-100/60'} ${onClick ? 'cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-400' : ''}`;
  const content = <WorkspaceMetricContent label={label} value={value} note={detail} icon={icon} />;

  return onClick ? <button type="button" onClick={onClick} aria-pressed={active} aria-busy={loading} className={surface}>{content}</button> : <div aria-busy={loading} className={surface}>{content}</div>;
}

function ActiveProgrammeCard({ active, total, loading, totalPending, skeletonVisible, onClick, selected = false }: { active: number | null; total: number | null; loading: boolean; totalPending: boolean; skeletonVisible: boolean; onClick?: () => void; selected?: boolean }) {
  const percentage = active === null || total === null ? null : total > 0 ? Math.round((active / total) * 100) : 0;

  const content = (
    <>
      <span className="up-active-icon" aria-hidden="true"><AppIcon name="ri-bar-chart-line" /></span>
      <div className="min-w-0">
        <p className="text-[13px] font-semibold text-foreground-800">Active on programme</p>
        <p className="mt-3 min-h-7 text-[28px] font-semibold leading-none tracking-tight text-foreground-950">{loading ? skeletonVisible ? <SkeletonBlock className="h-7 w-12" /> : null : active ?? '—'}</p>
        <p className="mt-1 min-h-4 text-[12px] text-foreground-500">{loading ? skeletonVisible ? <SkeletonBlock className="h-3 w-24" /> : null : percentage === null ? totalPending ? 'Calculating share…' : 'Share unavailable' : `${percentage}% of learners`}</p>
      </div>
      <div className="flex shrink-0 items-center">
        <div
          className="flex h-16 w-16 items-center justify-center rounded-full"
          style={{ background: `conic-gradient(#35b98a ${percentage ?? 0}%, var(--enrolment-ring-track, #ebeaf1) 0)` }}
        >
          <div className="flex h-12 w-12 items-center justify-center rounded-full bg-white text-[16px] font-semibold text-foreground-700">
            {loading || totalPending ? skeletonVisible ? <SkeletonBlock className="h-4 w-8" /> : null : percentage === null ? '—' : `${percentage}%`}
          </div>
        </div>
      </div>
    </>
  );

  const surface = `flex min-h-[112px] items-center justify-between gap-3 rounded-xl border border-primary-200/40 bg-primary-50/60 p-4 text-left transition ${selected ? 'ring-2 ring-primary-300' : 'hover:bg-primary-100/60'} ${onClick ? 'cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-400' : ''}`;
  return onClick ? <button type="button" onClick={onClick} aria-pressed={selected} className={surface}>{content}</button> : <div className={surface}>{content}</div>;
}

/** A learner with no saved attendance mode is on Live Sessions. */
function rowAttendanceMode(modes: Record<string, SavedAttendanceMode>, row: Pick<DirectoryRow, 'id'>): 'live' | 'lazy' {
  return modes[row.id]?.mode === 'lazy' ? 'lazy' : 'live';
}

export function UsersDirectoryContent() {
  const { isAdmin, auth } = useAuth();
  const accountId = auth?.account?.id ?? null;
  const location = useLocation();
  const navigate = useNavigate();
  const { state: query, setValues: setQueryValues, reset: resetQuery } = useListQueryState(DIRECTORY_QUERY_DEFAULTS);
  const applied = useMemo<UsersFilter>(() => ({
    ...EMPTY_FILTER,
    userName: String(query.name), email: String(query.email),
    groups: decodeFilterList(String(query.groups)), statuses: decodeFilterList(String(query.statuses)),
    type: String(query.type) as UsersFilter['type'], programme: String(query.programme),
    cohort: String(query.cohort), programmeStatus: String(query.programmeStatus),
    caseOwner: String(query.caseOwner),
    attendanceMode: String(query.attendanceMode) as UsersFilter['attendanceMode'],
  }), [query.attendanceMode, query.caseOwner, query.cohort, query.email, query.groups, query.name, query.programme, query.programmeStatus, query.statuses, query.type]);
  const [draft, setDraft] = useState<UsersFilter>(applied);
  const quickSearch = String(query.search);
  const [searchDraft, setSearchDraft] = useState(quickSearch);
  const searchTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const ownSearchCommit = useRef<string | null>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const page = Number(query.page);
  const [createOpen, setCreateOpen] = useState(false);
  const [createModalOpen, setCreateModalOpen] = useState(false);
  const [importModalOpen, setImportModalOpen] = useState(false);
  const [bulkOpen, setBulkOpen] = useState(false);
  const [createAdminOpen, setCreateAdminOpen] = useState(false);
  const [createEmployerOpen, setCreateEmployerOpen] = useState(false);
  const createRef = useRef<HTMLDivElement>(null);
  const createBtnRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  // Viewport coords for the portalled Create menu, measured from the button.
  const [menuPos, setMenuPos] = useState<{ top: number; right: number } | null>(null);

  const [rows, setRows] = useState<DirectoryRow[]>([]);
  const [filteredCount, setFilteredCount] = useState(0);
  const [learnerFilteredCount, setLearnerFilteredCount] = useState(0);
  const [learnerCount, setLearnerCount] = useState(0);
  const [totalCount, setTotalCount] = useState<number | null>(null);
  const [activeCount, setActiveCount] = useState(0);
  const [statsAccountId, setStatsAccountId] = useState<number | null>(null);
  const [facets, setFacets] = useState<LearnerDirectoryFacets>(EMPTY_FACETS);
  const [scopedFacets, setScopedFacets] = useState<LearnerDirectoryFacets | null>(null);
  const [scopedFacetsKey, setScopedFacetsKey] = useState('');
  const [supportingTypes, setSupportingTypes] = useState<string[]>([]);
  const [supportingCaseOwners, setSupportingCaseOwners] = useState<string[]>([]);
  const [supportState, setSupportState] = useState<'pending' | 'ready' | 'unavailable'>('pending');
  const [refreshing, setRefreshing] = useState(false);
  const requestVersion = useRef(0);
  const pageController = useRef<AbortController | null>(null);
  const [bulkRows, setBulkRows] = useState<UserListRow[]>([]);
  const [bulkLoading, setBulkLoading] = useState(false);
  const [bulkError, setBulkError] = useState('');
  // Saved attendance modes keyed by learner id; a learner with no entry is on
  // Live Sessions. null while loading; 'failed' shows a dash, not a guess.
  const [attendanceModes, setAttendanceModes] = useState<Record<string, SavedAttendanceMode> | 'failed' | null>(null);
  const summaryFilter = String(query.summary) as SummaryFilter;
  // The curriculum lookups behind the programme -> cohort -> group filters. They
  // come from curriculum.cohort_authoring_details, the same source the create
  // form picks from, so a filter can only offer combinations that really exist.
  const [programmes, setProgrammes] = useState<string[]>(() => peekProgrammes?.() || []);
  const [cohorts, setCohorts] = useState<string[]>([]);
  const [cascadeGroups, setCascadeGroups] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadedKey, setLoadedKey] = useState('');
  const [skeletonRequestKey, setSkeletonRequestKey] = useState('');
  const [error, setError] = useState<string | null>(null);
  // The staff row currently being edited, if any.
  const [editStaff, setEditStaff] = useState<StaffUserRow | null>(null);
  // The learner whose details form is open. Staff and employers each have their
  // own edit modal already; this is the learner's, and it is the same form that
  // creates one.
  const [editLearner, setEditLearner] = useState<UserListRow | null>(null);
  // Likewise for employer contacts.
  const [editEmployer, setEditEmployer] = useState<EmployerRow | null>(null);
  // The learner whose learning plan is open, if any. Only offered once a learner
  // reaches Delivery — before that their modules aren't settled.
  const [planFor, setPlanFor] = useState<UserListRow | null>(null);
  // The learner being shifted between modules, if any. Gated like editing the
  // plan: it rewrites the plan, so it is a Delivery-stage action.
  const [shiftFor, setShiftFor] = useState<UserListRow | null>(null);

  const directoryKey = JSON.stringify({ accountId, page, quickSearch, summaryFilter, applied });
  const pageLoading = loading || loadedKey !== directoryKey;
  const skeletonVisible = useDelayedSkeleton(pageLoading && skeletonRequestKey === directoryKey, directoryKey);
  const fetchRows = (showSkeleton: boolean, invalidateTotals = false) => {
    const sameQueryRefresh = !showSkeleton && loadedKey === directoryKey;
    const version = ++requestVersion.current;
    pageController.current?.abort();
    const controller = new AbortController();
    pageController.current = controller;
    if (showSkeleton) {
      setSkeletonRequestKey(directoryKey);
      setLoading(true);
    }
    setRefreshing(sameQueryRefresh);
    if (showSkeleton) setAttendanceModes(null);
    setError(null);
    setSupportState('pending');
    if (invalidateTotals || statsAccountId !== accountId) {
      setTotalCount(null);
      setStatsAccountId(null);
    }
    if (showSkeleton) {
      setFacets(EMPTY_FACETS);
      setSupportingTypes([]);
      setSupportingCaseOwners([]);
    }
    const start = (page - 1) * PAGE_SIZE;
    const filters = {
      search: quickSearch, summary: summaryFilter,
      name: applied.userName, email: applied.email, groups: applied.groups,
      statuses: applied.statuses, type: applied.type, programme: applied.programme,
      cohort: applied.cohort, programmeStatus: applied.programmeStatus,
      caseOwner: applied.caseOwner, attendanceMode: applied.attendanceMode,
    };
    const learnersRequest = fetchEnrolmentUsersPage({
      ...filters, limit: PAGE_SIZE, offset: start,
    }, controller.signal);
    const current = () => version === requestVersion.current && !controller.signal.aborted;
    let supportDenied = false;
    let refreshedLearnerRows: DirectoryRow[] | null = null;
    let refreshedLearnerCount = 0;
    const supportFailed = (reason: unknown) => {
      if (!current()) return;
      const status = reason && typeof reason === 'object' && 'status' in reason ? reason.status : null;
      if (status === 401 || status === 403) {
        supportDenied = true;
        setRows([]);
        setFilteredCount(0);
        setLearnerFilteredCount(0);
        setLearnerCount(0);
        setActiveCount(0);
        setStatsAccountId(null);
        setTotalCount(null);
        setFacets(EMPTY_FACETS);
        setScopedFacets(null);
        setSupportingTypes([]);
        setSupportingCaseOwners([]);
        setError(reason instanceof Error ? reason.message : 'Access to the directory was denied.');
        setLoadedKey(directoryKey);
        setLoading(false);
        setRefreshing(false);
        return;
      }
      if (sameQueryRefresh && refreshedLearnerRows) {
        setRows(refreshedLearnerRows);
        setFilteredCount(refreshedLearnerCount);
      }
      setSupportState('unavailable');
      setRefreshing(false);
    };
    // A support summary is auxiliary. Capture its failure so it cannot reject
    // the learner read, and keep it parallel with the learner request. Refuse
    // a denied session immediately, even if the learner response is pending.
    const supportRequest = fetchDirectorySupport({ ...filters, limit: 0, offset: 0 }, controller.signal).then(
      support => ({ support, failure: null }),
      failure => {
        const status = failure && typeof failure === 'object' && 'status' in failure ? failure.status : null;
        if (status === 401 || status === 403) supportFailed(failure);
        return { support: null, failure };
      },
    );
    void learnersRequest.then(async learners => {
      if (!current() || supportDenied) return;
      // Attendance is still required before an attendance-filtered learner page
      // can be shown. On an unfiltered page, only its column waits for modes.
      const ids = learners.results.filter(isLearnerRow).map(row => row.id);
      const modesRequest = ids.length
        ? fetchAttendanceModes(controller.signal, ids).catch(() => ({ available: false, modes: {} }))
        : Promise.resolve({ available: true, modes: {} });
      const modes = applied.attendanceMode ? await modesRequest : null;
      if (!current() || supportDenied) return;
      const modesFailed = Boolean(applied.attendanceMode && !modes?.available);
      if (modes) setAttendanceModes(modesFailed ? 'failed' : modes.modes);
      else void modesRequest.then(result => {
        if (current()) setAttendanceModes(result.available ? result.modes : 'failed');
      });
      const learnerRows = modesFailed ? [] : learners.results;
      const learnerFilteredCount = modesFailed ? 0 : learners.count;
      refreshedLearnerRows = learnerRows;
      refreshedLearnerCount = learnerFilteredCount;
      if (!sameQueryRefresh) {
        setRows(learnerRows);
        setFilteredCount(learnerFilteredCount);
      }
      setLearnerFilteredCount(learnerFilteredCount);
      setLearnerCount(learners.totalCount);
      setActiveCount(learners.activeCount);
      setStatsAccountId(accountId);
      setFacets(learners.facets);
      setLoadedKey(directoryKey);
      setLoading(false);

      const { support, failure } = await supportRequest;
      if (!current()) return;
      if (failure) { if (!supportDenied) supportFailed(failure); return; }
      if (!support) return;
      try {
        const remaining = PAGE_SIZE - learners.results.length;
        const supportRows = remaining > 0 && support.count > 0
          ? (await fetchDirectorySupport({
              ...filters, limit: remaining, offset: Math.max(0, start - learners.count),
            }, controller.signal)).results
          : [];
        if (!current()) return;
        setRows(uniqueDirectoryRows([...learnerRows, ...supportRows]));
        setFilteredCount(learnerFilteredCount + support.count);
        setTotalCount(learners.totalCount + support.totalCount);
        setSupportingTypes(support.types);
        setSupportingCaseOwners(support.caseOwners);
        setSupportState('ready');
        setRefreshing(false);
      } catch (reason) {
        supportFailed(reason);
      }
    }).catch((reason: Error) => {
      if (!current()) return;
      setRows([]);
      setStatsAccountId(null);
      setTotalCount(null);
      setError(reason.message);
      setLoadedKey(directoryKey);
      setLoading(false);
      setRefreshing(false);
    });
  };
  const load = () => fetchRows(true, true);
  const refreshInPlace = () => fetchRows(false);

  useEffect(() => {
    setLoading(true);
    // The quick-search URL is committed only after typing settles. Every
    // committed query starts its read immediately, before the skeleton timer.
    fetchRows(true);
    return () => { requestVersion.current += 1; pageController.current?.abort(); };
    // The key contains every applied URL filter; draft edits do not reload rows.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [directoryKey]);

  useEffect(() => {
    if (ownSearchCommit.current === quickSearch) {
      ownSearchCommit.current = null;
      return;
    }
    if (searchTimer.current) clearTimeout(searchTimer.current);
    searchTimer.current = null;
    setSearchDraft(quickSearch);
  }, [quickSearch]);

  useEffect(() => () => {
    if (searchTimer.current) clearTimeout(searchTimer.current);
  }, []);

  useEffect(() => setDraft(applied), [applied]);

  useEffect(() => {
    setScopedFacets(null);
    const key = JSON.stringify({ accountId, programme: draft.programme, cohort: draft.cohort });
    setScopedFacetsKey('');
    if (!draft.programme) return;
    const controller = new AbortController();
    fetchLearnerDirectoryOptions(draft.programme, draft.cohort, controller.signal)
      .then(result => {
        if (!controller.signal.aborted) {
          setScopedFacets(result);
          setScopedFacetsKey(key);
        }
      }).catch(() => undefined);
    return () => controller.abort();
  }, [accountId, draft.programme, draft.cohort]);

  // Catalogue lookup is supplementary; the paged directory also supplies
  // saved programme names for learners on other pages.
  useEffect(() => {
    let cancelled = false;
    setProgrammes(peekProgrammes?.() || []);
    fetchProgrammes()
      .then((rows) => { if (!cancelled) setProgrammes(rows); })
      .catch(() => { if (!cancelled) setProgrammes([]); });
    return () => { cancelled = true; };
  }, [accountId]);

  // Cohorts belong to a programme and groups to a cohort. Clear old options
  // when a parent changes so a previous selection cannot appear in the new scope.
  useEffect(() => {
    let cancelled = false;
    setCohorts(draft.programme ? peekCohorts?.(draft.programme) || [] : []);
    if (!draft.programme) return;
    fetchCohorts(draft.programme)
      .then((rows) => { if (!cancelled) setCohorts(rows); })
      .catch(() => { if (!cancelled) setCohorts([]); });
    return () => { cancelled = true; };
  }, [accountId, draft.programme]);

  useEffect(() => {
    let cancelled = false;
    setCascadeGroups(draft.programme && draft.cohort ? peekGroups?.(draft.programme, draft.cohort) || [] : []);
    if (!draft.programme || !draft.cohort) return;
    fetchGroups(draft.programme, draft.cohort)
      .then((rows) => { if (!cancelled) setCascadeGroups(rows); })
      .catch(() => { if (!cancelled) setCascadeGroups([]); });
    return () => { cancelled = true; };
  }, [accountId, draft.programme, draft.cohort]);

  // The menu lives in a portal, so an outside-click test has to exempt it too.
  useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      const t = e.target as Node;
      if (createRef.current?.contains(t) || menuRef.current?.contains(t)) return;
      setCreateOpen(false);
    };
    document.addEventListener('mousedown', onDoc);
    return () => document.removeEventListener('mousedown', onDoc);
  }, []);

  // Anchor the portalled menu under the button, and keep it there while the
  // page scrolls or resizes (fixed positioning doesn't follow the anchor).
  useEffect(() => {
    if (!createOpen) { setMenuPos(null); return; }
    const place = () => {
      const r = createBtnRef.current?.getBoundingClientRect();
      if (r) setMenuPos({ top: r.bottom + 6, right: window.innerWidth - r.right });
    };
    place();
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    return () => {
      window.removeEventListener('resize', place);
      window.removeEventListener('scroll', place, true);
    };
  }, [createOpen]);

  // Include saved learner programme names beyond the visible page alongside
  // the curriculum catalogue, including names from older imports.
  const currentFacets = loadedKey === directoryKey && !error ? facets : EMPTY_FACETS;
  const currentScopedFacets = !error && scopedFacetsKey === JSON.stringify({
    accountId, programme: draft.programme, cohort: draft.cohort,
  }) ? scopedFacets : null;
  const currentSupportTypes = loadedKey === directoryKey && !error && (supportState === 'ready' || refreshing) ? supportingTypes : EMPTY_FACETS.types;
  const currentSupportOwners = loadedKey === directoryKey && !error && (supportState === 'ready' || refreshing) ? supportingCaseOwners : EMPTY_FACETS.caseOwners;
  const currentProgrammes = loadedKey === directoryKey && !error ? programmes : EMPTY_FACETS.programmes;
  const currentCohorts = loadedKey === directoryKey && !error ? cohorts : EMPTY_FACETS.cohorts;
  const currentGroups = loadedKey === directoryKey && !error ? cascadeGroups : EMPTY_FACETS.groups;
  const programmeOptions = useMemo(
    () => Array.from(new Set([...currentProgrammes, ...currentFacets.programmes, ...(draft.programme ? [draft.programme] : [])])).sort(),
    [currentProgrammes, currentFacets.programmes, draft.programme],
  );
  // The server supplies owners from all learners, including later pages.
  const caseOwnerOptions = useMemo(
    () => Array.from(new Set([...currentFacets.caseOwners, ...currentSupportOwners,
      ...(draft.caseOwner && draft.caseOwner !== 'any' ? [draft.caseOwner] : [])])).sort(),
    [currentFacets.caseOwners, currentSupportOwners, draft.caseOwner],
  );
  const cohortOptions = useMemo(
    () => Array.from(new Set([
      ...currentCohorts,
      ...(currentScopedFacets?.cohorts ?? []),
      ...(draft.cohort ? [draft.cohort] : []),
    ])).sort(),
    [currentCohorts, currentScopedFacets, draft.cohort],
  );
  // Offer catalogue groups and saved learner groups in the chosen scope;
  // employer company names do not belong in this learner filter.
  const groupOptions = useMemo(() => {
    if (!draft.programme) return [];
    return Array.from(new Set([...currentGroups, ...(currentScopedFacets?.groups ?? []), ...(draft.groups ?? [])])).sort();
  }, [currentGroups, currentScopedFacets, draft.programme, draft.groups]);
  // Staff types remain available even when their rows are beyond this page.
  const typeOptions = useMemo(
    () => Array.from(new Set([...TYPE_OPTIONS, ...currentFacets.types, ...currentSupportTypes,
      ...(draft.type && draft.type !== 'all' ? [draft.type] : [])])).sort(),
    [currentFacets.types, currentSupportTypes, draft.type],
  );

  const totalPages = Math.max(1, Math.ceil(filteredCount / PAGE_SIZE));
  const pageRows = rows;
  const showingStart = filteredCount ? (page - 1) * PAGE_SIZE + 1 : 0;
  const showingEnd = filteredCount ? Math.min(page * PAGE_SIZE, filteredCount) : 0;

  // Count by source: a learner whose Type has been set to Referrer or Caseowner
  // is still a learner.
  const learners = learnerCount;
  const active = activeCount;
  const metricsReady = !error && statsAccountId !== null && statsAccountId === accountId;
  const knownTotal = metricsReady ? totalCount : null;
  const metricPending = !error && !metricsReady;
  const totalPending = !error && supportState === 'pending' && knownTotal === null;
  const metricPlaceholder = skeletonVisible ? <SkeletonBlock className="h-6 w-12" /> : <span aria-hidden="true" className="inline-block h-6 w-12" />;
  const notePlaceholder = skeletonVisible ? <SkeletonBlock className="h-3 w-24" /> : <span className="inline-block h-3 w-24" />;

  // Choosing a programme or cohort invalidates the levels below it, so a stale
  // cohort/group can't survive into a search for a different programme.
  const set = (patch: Partial<UsersFilter>) =>
    setDraft((d) => ({
      ...d,
      ...('programme' in patch ? { cohort: '', groups: [] } : {}),
      ...('cohort' in patch ? { groups: [] } : {}),
      ...patch,
    }));
  const cancelPendingQuickSearch = () => {
    if (searchTimer.current) clearTimeout(searchTimer.current);
    searchTimer.current = null;
  };
  const search = () => {
    cancelPendingQuickSearch();
    ownSearchCommit.current = searchDraft;
    setQueryValues({
    search: searchDraft,
    name: draft.userName || '', email: draft.email || '', groups: encodeFilterList(draft.groups),
    statuses: encodeFilterList(draft.statuses), type: draft.type || 'all', programme: draft.programme || '',
    cohort: draft.cohort || '', programmeStatus: draft.programmeStatus || '',
    caseOwner: draft.caseOwner || 'any',
    attendanceMode: draft.attendanceMode || '',
    }, { resetPage: true });
  };
  const updateQuickSearch = (value: string, immediate = false) => {
    setSearchDraft(value);
    cancelPendingQuickSearch();
    if (immediate) {
      ownSearchCommit.current = value;
      setQueryValues({ search: value }, { resetPage: true });
      return;
    }
    searchTimer.current = setTimeout(() => {
      ownSearchCommit.current = value;
      searchTimer.current = null;
      setQueryValues({ search: value }, { resetPage: true });
    }, 180);
  };
  const reset = () => {
    cancelPendingQuickSearch();
    ownSearchCommit.current = '';
    setSearchDraft('');
    setDraft(EMPTY_FILTER);
    resetQuery();
  };
  const selectSummary = (next: SummaryFilter) => {
    cancelPendingQuickSearch();
    ownSearchCommit.current = searchDraft;
    setQueryValues({ summary: next, search: searchDraft }, { resetPage: true });
  };
  // Commercial and apprenticeship ids come from different tables and overlap,
  // so every row action carries the row's source.
  const q = (row: UserListRow) => (row.source === 'commercial' ? '?source=commercial' : '');
  // Staff and employers live in their own tables and have no learner
  // profile/wizard, so their rows aren't links — routing one to /users/<id>
  // would read a learner record with a colliding id.
  const isNonLearner = (row: UserListRow) => !isLearnerRow(row);

  const openUser = (row: UserListRow) => {
    if (isNonLearner(row)) return;
    navigate(`/users/${row.id}${q(row)}`);
  };

  // Staff enter the same Dashboard that learners use as their home page.
  const openLearnerPage = (row: UserListRow) => {
    if (isNonLearner(row)) return;
    const kind = row.source === 'commercial' ? 'commercial' : 'apprenticeship';
    navigate(`/workspace/learner/${kind}/${row.id}`);
  };

  // Staff/admin rows have no profile page — editing their details in place is
  // the only way to correct an email, phone or position after creation.
  const openStaffEdit = (row: DirectoryRow) => setEditStaff(row as StaffUserRow);

  // Patch the edited row in place rather than refetching the whole directory,
  // so the table doesn't flash back to its loading state on every save.
  const applyStaffUpdate = (updated: StaffUserRow) => {
    setRows((prev) =>
      prev.map((r) =>
        r.source === 'staff' && r.id === updated.id ? { ...updated, source: 'staff' as const } : r,
      ),
    );
    refreshInPlace();
  };

  // Patch the confirmed learner edit immediately. The server then revalidates
  // derived fields such as subscription verification and programme status.
  // Filtered views reload before showing rows whose eligibility may change.
  const applyLearnerUpdate = (updated: UserListRow) => {
    setRows((prev) =>
      prev.map((r) => (r.source === updated.source && r.id === updated.id ? { ...r, ...updated } : r)),
    );
    const unfiltered = summaryFilter === 'all' && !quickSearch && !applied.userName && !applied.email
      && !applied.groups?.length && !applied.statuses?.length && applied.type === 'all'
      && !applied.programme && !applied.cohort && !applied.programmeStatus
      && (!applied.caseOwner || applied.caseOwner === 'any') && !applied.attendanceMode;
    // With no filters, an edit cannot remove this learner from the id-ordered
    // page. Keep the confirmed patch visible while the server-derived fields
    // refresh; filtered pages still reload before showing eligibility.
    if (unfiltered) refreshInPlace();
    else load();
  };

  const applyLearnerImport = () => {
    // The server decides which imported learners belong on the current page.
    setQueryValues({ page: 1 });
    load();
  };

  // Employers have no profile page either, so the row's Edit action is their
  // only edit surface — same arrangement as staff.
  const applyEmployerUpdate = (updated: EmployerRow) => {
    setRows((prev) =>
      prev.map((r) => (r.source === 'employer' && r.id === updated.id ? employerToRow(updated) : r)),
    );
    refreshInPlace();
  };

  const openBulk = async () => {
    setBulkError('');
    setBulkLoading(true);
    try {
      // The bulk window offers select-all across every learner. Its legacy
      // full list is fetched only when an administrator opens that window.
      setBulkRows(await fetchEnrolmentUsers());
      setBulkOpen(true);
    } catch (error) {
      setBulkError(error instanceof Error ? error.message : 'Could not load learners for bulk actions.');
    } finally {
      setBulkLoading(false);
    }
  };

  return (
    <>
      <div className="admin-console-page enrolment-users-page up-page min-w-0 space-y-4 p-3 md:space-y-5 md:p-6">
        <div className="up-hero">
        <UsersPortalHeroShape />
        <AdminPageHeader
          title="User Management"
          description="Manage learners, administrators and employers across all programmes."
          icon="ri-group-line"
          eyebrow={isAdmin ? 'Administration' : 'Enrolment'}
          actions={
            <div className="flex flex-wrap items-start gap-2">
              <DownloadLearnerTemplateButton />
              <button type="button" className={btnSecondary} onClick={() => setImportModalOpen(true)}>
                <AppIcon className="ri-upload-2-line" />Upload learners
              </button>
              {/* Admin-only: the attendance mode endpoint rejects writes from any other role. */}
              {isAdmin && (
                <button type="button" className={btnSecondary} onClick={openBulk} disabled={pageLoading || bulkLoading}>
                  <AppIcon className="ri-checkbox-multiple-line" />{bulkLoading ? 'Loading learners…' : 'Bulk actions'}
                </button>
              )}
              {bulkError && <span role="alert" className="text-[12px] text-red-600">{bulkError}</span>}
            <div ref={createRef} className="relative">
              <button
                type="button"
                ref={createBtnRef}
                onClick={() => setCreateOpen((o) => !o)}
                className={btnPrimary}
              >
                <AppIcon className="ri-add-line" />Create user<AppIcon className="ri-arrow-down-s-line" />
              </button>
              {createOpen && menuPos && createPortal(
                <div
                  ref={menuRef}
                  style={{ top: menuPos.top, right: menuPos.right }}
                  className="fixed z-[200] w-56 rounded-xl border border-foreground-200 bg-background-50 py-1.5 shadow-xl"
                >
                  <button className="w-full cursor-pointer px-3 py-2 text-left text-[13px] text-foreground-700 hover:bg-background-100" onClick={() => { setCreateOpen(false); setCreateModalOpen(true); }}><AppIcon className="ri-user-add-line mr-2 text-foreground-400" />Create user</button>
                  {isAdmin && <button className="w-full cursor-pointer px-3 py-2 text-left text-[13px] text-foreground-700 hover:bg-background-100" onClick={() => { setCreateOpen(false); setCreateAdminOpen(true); }}><AppIcon className="ri-shield-user-line mr-2 text-foreground-400" />Create admin</button>}
                  <button className="w-full cursor-pointer px-3 py-2 text-left text-[13px] text-foreground-700 hover:bg-background-100" onClick={() => { setCreateOpen(false); setCreateEmployerOpen(true); }}><AppIcon className="ri-briefcase-line mr-2 text-foreground-400" />Create line manager contact</button>
                </div>,
                document.body,
              )}
            </div>
            </div>
          }
        />

        </div>
        <div aria-label="User totals" className="up-metrics grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
          <UserMetricCard icon="ri-group-line" label="Total users" loading={totalPending} value={totalPending ? metricPlaceholder : knownTotal ?? '—'} detail={totalPending ? notePlaceholder : error ? 'Could not load totals' : knownTotal === null ? 'Staff and employer totals unavailable' : supportState === 'unavailable' ? 'Last known total · update failed' : supportState === 'pending' ? 'Updating staff and employer totals' : 'Across all roles'} active={summaryFilter === 'all'} onClick={() => selectSummary('all')} />
          <UserMetricCard icon="ri-graduation-cap-line" label="Learners" loading={metricPending} value={metricPending ? metricPlaceholder : metricsReady ? learners : '—'} detail={metricPending ? notePlaceholder : error ? 'Could not load learners' : knownTotal === null ? supportState === 'pending' ? 'Calculating share…' : 'Share unavailable' : `${knownTotal ? Math.round((learners / knownTotal) * 100) : 0}% of total${supportState === 'unavailable' ? ' · last known' : ''}`} active={summaryFilter === 'learners'} onClick={() => selectSummary('learners')} />
          <ActiveProgrammeCard active={metricsReady ? active : null} total={knownTotal} loading={metricPending} totalPending={totalPending} skeletonVisible={skeletonVisible} selected={summaryFilter === 'active'} onClick={() => selectSummary('active')} />
        </div>

        {/* Filter card */}
        <div className="up-filters overflow-hidden rounded-2xl border border-foreground-100 bg-background-50 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 md:px-5">
            <div className="flex items-center gap-3">
              <span className="flex h-9 w-9 items-center justify-center rounded-xl border border-primary-100 bg-primary-50 text-primary-600"><UsersPortalFilterIcon /></span>
              <div>
                <h2 className="text-[14px] font-semibold text-foreground-900">Filter users</h2>
                <p className="mt-0.5 text-[11px] text-foreground-400">Use filters to refine the user list.</p>
              </div>
            </div>
            <button type="button" className="hidden items-center gap-1.5 rounded-lg border border-foreground-100 px-3 py-2 text-[12px] font-medium text-foreground-600 transition hover:border-primary-200 hover:text-primary-700 sm:inline-flex"><AppIcon className="ri-star-line" />Save view</button>
          </div>
          <div className="border-t border-foreground-100 p-4 md:p-5">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <TextFilter label="Name" placeholder="Search by name..." value={draft.userName ?? ''} onChange={(v) => set({ userName: v })} />
            {/* Programme -> cohort -> group, same gate as the Cohort filter: a
                group only means something inside a programme. */}
            <MultiSelect
              label="Group"
              placeholder={
                !draft.programme
                  ? 'Select a programme first'
                  : draft.cohort
                    ? 'Select groups in this cohort'
                    : 'Select groups in this programme'
              }
              options={groupOptions}
              selected={draft.groups ?? []}
              onChange={(v) => set({ groups: v })}
              disabled={!draft.programme}
            />
            <TextFilter label="Email" placeholder="Enter email" value={draft.email ?? ''} onChange={(v) => set({ email: v })} />
            <MultiSelect label="Status" placeholder="Select statuses" options={STATUS_OPTIONS} selected={draft.statuses ?? []} onChange={(v) => set({ statuses: v })} />
            <SelectFilter label="Type" value={draft.type ?? 'all'} onChange={(v) => set({ type: v as UsersFilter['type'] })} options={[{ value: 'all', label: '--All--' }, ...typeOptions.map((t) => ({ value: t, label: t }))]} />
            <SelectFilter label="Programme" value={draft.programme ?? ''} onChange={(v) => set({ programme: v })} options={[{ value: '', label: '--All--' }, ...programmeOptions.map((p) => ({ value: p, label: p }))]} />
            {/* Single-select on purpose: the group lookup takes one programme and
                one cohort, so this is what narrows the Group list below. */}
            <SelectFilter
              label="Cohort"
              value={draft.cohort ?? ''}
              onChange={(v) => set({ cohort: v })}
              disabled={!draft.programme}
              options={draft.programme
                ? [{ value: '', label: '--All--' }, ...cohortOptions.map((c) => ({ value: c, label: c }))]
                : [{ value: '', label: 'Select a programme first' }]}
            />
            <SelectFilter label="Programme status" value={draft.programmeStatus ?? ''} onChange={(v) => set({ programmeStatus: v })} options={[{ value: '', label: '--All--' }, ...PROGRAMME_STATUS_OPTIONS.map((s) => ({ value: s, label: s }))]} />
            <TextFilter label="NI number" value={draft.niNumber ?? ''} onChange={(v) => set({ niNumber: v })} />
            <SelectFilter label="Case owner" value={draft.caseOwner ?? 'any'} onChange={(v) => set({ caseOwner: v })} options={[{ value: 'any', label: 'Any' }, ...caseOwnerOptions.map((c) => ({ value: c, label: c }))]} />
            <SelectFilter label="Attendance mode" value={draft.attendanceMode ?? ''} onChange={(v) => set({ attendanceMode: v as UsersFilter['attendanceMode'] })} options={[{ value: '', label: '--All--' }, { value: 'live', label: 'Live Sessions' }, { value: 'lazy', label: 'Recorded' }]} />
          </div>
          <div className="mt-5 flex items-center justify-end gap-4 lg:col-span-4">
            <button type="button" className="text-[12px] font-medium text-foreground-600 transition hover:text-primary-700" onClick={reset}>Clear all</button>
            <button type="button" className={btnPrimary} onClick={search}><UsersPortalFilterIcon />Apply filters</button>
          </div>
          </div>
        </div>

        {!pageLoading && !error && supportState !== 'ready' && !refreshing && (
          <div role={supportState === 'unavailable' ? 'alert' : 'status'} className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-[12px] text-amber-900">
            {supportState === 'pending'
              ? 'Loading staff and employer results. Learner results are available below.'
              : knownTotal === null ? 'Staff and employer results are unavailable. Learners remain available; user totals and results are incomplete.' : 'Staff and employer results are unavailable. Learners remain available; the total shown is the last known value.'}
            {supportState === 'unavailable' && (
              <button type="button" className="ml-3 font-semibold underline" onClick={refreshInPlace}>Retry support results</button>
            )}
          </div>
        )}

        {/* Results table */}
        <div className="admin-cool-table overflow-hidden rounded-2xl border border-foreground-100 bg-background-50 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 md:px-5">
            <div className="flex items-center gap-3">
              <span className="flex h-9 w-9 items-center justify-center rounded-xl border border-primary-100 bg-primary-50 text-primary-600"><AppIcon className="ri-group-line" /></span>
              <div className="flex items-center gap-2">
                <h2 className="text-[15px] font-semibold text-foreground-900">Users ({pageLoading ? '…' : supportState === 'ready' || refreshing ? filteredCount : '—'})</h2>
                {searchDraft !== quickSearch && <span role="status" className="text-[11px] text-foreground-500">Showing current results while search updates…</span>}
                {refreshing && <span role="status" className="text-[11px] text-foreground-500">Updating…</span>}
              </div>
            </div>
            <div role="search" aria-label="User directory" className="relative order-last w-full sm:order-none sm:ml-auto sm:w-80">
              <label htmlFor="users-search" className="sr-only">Search users</label>
              <AppIcon className="ri-search-line pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-foreground-400" />
              <input
                ref={searchInputRef}
                id="users-search"
                type="search"
                value={searchDraft}
                onChange={(event) => updateQuickSearch(event.target.value)}
                placeholder="Search name, email, group or programme..."
                aria-controls="users-directory-table"
                className={`${inputClass} pl-9 pr-9 [&::-webkit-search-cancel-button]:appearance-none`}
              />
              {searchDraft && (
                <button
                  type="button"
                  aria-label="Clear search"
                  onClick={() => { updateQuickSearch('', true); searchInputRef.current?.focus(); }}
                  className="absolute right-1 top-1/2 flex h-8 w-8 -translate-y-1/2 items-center justify-center rounded-md text-foreground-400 hover:bg-background-100 hover:text-primary-600 focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-400"
                >
                  <AppIcon className="ri-close-line" />
                </button>
              )}
            </div>
            <div className="flex items-center gap-2">
              <button type="button" className="hidden items-center gap-1.5 rounded-lg border border-foreground-100 px-3 py-2 text-[12px] font-medium text-foreground-600 transition hover:border-primary-200 hover:text-primary-700 sm:inline-flex"><AppIcon className="ri-layout-column-line" />Columns</button>
              <button type="button" className="inline-flex items-center gap-1.5 rounded-lg border border-foreground-100 px-3 py-2 text-[12px] font-medium text-foreground-600 transition hover:border-primary-200 hover:text-primary-700"><AppIcon className="ri-download-line" />Export<AppIcon className="ri-arrow-down-s-line" /></button>
            </div>
          </div>
          <div className="overflow-x-auto">
            <table id="users-directory-table" className="w-full text-[13px]">
              <colgroup>
                <col style={{ width: '10.6%' }} /><col style={{ width: '4.2%' }} />
                <col style={{ width: '11%' }} /><col style={{ width: '8.1%' }} />
                <col style={{ width: '5.5%' }} /><col style={{ width: '10%' }} />
                <col style={{ width: '6.9%' }} /><col style={{ width: '20.8%' }} />
                <col style={{ width: '6.1%' }} /><col style={{ width: '6.4%' }} />
                <col style={{ width: '10.4%' }} />
              </colgroup>
              <thead>
                <tr className="border-b border-foreground-200/70 bg-background-100/50">
                  {['User', 'Type', 'Email', 'Programme', 'Cohort', 'Group', 'Subscription status', 'Learning plan', 'Programme status', 'Attendance mode', 'Actions'].map((h) => (
                    <th key={h} className="text-left py-3 px-3 text-[11px] font-semibold text-foreground-500 uppercase tracking-wider whitespace-nowrap">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {/* Skeleton rows, not a spinner in a merged cell: the table keeps
                    its column widths and height, so the header stops jumping when
                    the first page of users lands. */}
                {pageLoading && (skeletonVisible ? <TableBodySkeleton rows={8} columns={11} variant="users" /> : <tr aria-hidden="true"><td colSpan={11}><div className="h-[304px]" /></td></tr>)}
                {!pageLoading && error && (
                  <tr><td colSpan={11} className="py-10 text-center text-[13px]">
                    <p className="text-red-600 mb-2"><AppIcon className="ri-error-warning-line mr-1.5" />{error}</p>
                    <button className={btnSecondary} onClick={load}><AppIcon className="ri-refresh-line" />Retry</button>
                  </td></tr>
                )}
                {!pageLoading && !error && pageRows.map((row, i) => {
                  const isLearner = isLearnerRow(row);
                  const isStaff = row.source === 'staff';
                  const isEmployer = row.source === 'employer';
                  // Neither has a learner record, so their name never routes to
                  // one. Staff open their edit modal in place; an employer opens
                  // their own side page, which is where their learners and the
                  // documents they must sign live.
                  const openInPlace = isStaff
                    ? () => openStaffEdit(row)
                    : isEmployer
                      ? () => navigate(`/employers/${row.id}`, { state: { employerReturnTo: `${location.pathname}${location.search}${location.hash}` } })
                      : null;
                  return (
                  <tr key={`${row.source ?? 'apprenticeship'}-${row.id}`} className={`border-b border-foreground-100 hover:bg-primary-50/30 transition-smooth ${i % 2 === 1 ? 'bg-background-100/20' : ''}`}>
                    <td className="py-2.5 px-3">
                      {openInPlace ? (
                        <button onClick={openInPlace} className="flex items-center gap-2.5 cursor-pointer group text-left">
                          <span className="w-8 h-8 rounded-lg flex items-center justify-center text-[11px] font-semibold shrink-0 bg-secondary-100 text-secondary-700">{initials(row.name)}</span>
                          <span className="text-secondary-700 group-hover:underline font-medium">{row.name}</span>
                        </button>
                      ) : (
                        <button onClick={() => openUser(row)} className="flex items-center gap-2.5 cursor-pointer group text-left">
                          <span className={`w-8 h-8 rounded-lg flex items-center justify-center text-[11px] font-semibold shrink-0 ${isLearner ? 'bg-primary-100 text-primary-700' : 'bg-secondary-100 text-secondary-700'}`}>{initials(row.name)}</span>
                          <span className="text-primary-600 group-hover:text-primary-700 group-hover:underline font-medium">{row.name}</span>
                        </button>
                      )}
                    </td>
                    <td className="py-2.5 px-3">
                      <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full border ${isLearner ? 'bg-primary-50 text-primary-700 border-primary-200/50' : 'bg-secondary-50 text-secondary-700 border-secondary-200/50'}`}>{row.type}</span>
                    </td>
                    <td className="py-2.5 px-3 text-foreground-600 max-w-[220px] break-words">{row.email}</td>
                    {/* Learners only: staff, admins and employers have no
                        programme, so a dash is more honest than an empty cell. */}
                    <td className="py-2.5 px-3 text-foreground-600 max-w-[180px] break-words">
                      {isLearner && row.programme
                        ? row.programme
                        : <span className="text-foreground-300">—</span>}
                    </td>
                    {/* Learners only, same as Programme: the cohort hangs off
                        the programme, so a row without one has no cohort. */}
                    <td className="py-2.5 px-3 text-foreground-600 whitespace-nowrap">
                      {isLearner && row.cohort
                        ? row.cohort
                        : <span className="text-foreground-300">—</span>}
                    </td>
                    <td className="py-2.5 px-3 text-foreground-600">{row.group}</td>
                    <td className="py-2.5 px-3 whitespace-nowrap">
                      <span className="text-foreground-700">{row.subscriptionStatus}</span>
                      {row.subscriptionStatus ? (row.subscriptionVerified ? <AppIcon className="ri-checkbox-circle-fill text-emerald-500 ml-1.5 align-middle" title="Verified" /> : <AppIcon className="ri-close-circle-fill text-red-500 ml-1.5 align-middle" title="Unverified" />) : null}
                    </td>
                    <td className="py-2.5 px-3 text-center">
                      <span className="flex flex-wrap items-center justify-center gap-2">
                        {isLearner && PLAN_EDITABLE_STATUSES.includes(row.programmeStatus || '') ? (
                          <button
                            onClick={() => setPlanFor(row)}
                            title={`${row.hasLearningPlan ? 'Edit' : 'Add'} ${row.name}'s learning plan`}
                            className="inline-flex max-w-full items-center gap-1 rounded-lg border border-foreground-200 px-2 py-1 text-[11px] font-medium text-foreground-600 transition-smooth hover:border-primary-300 hover:bg-primary-50/60 hover:text-primary-700 cursor-pointer whitespace-nowrap"
                          >
                            <AppIcon className={`ri-${row.hasLearningPlan ? 'edit' : 'add'}-line shrink-0 text-[12px]`} />
                            <span className="truncate">{row.hasLearningPlan ? 'Edit learning plan' : 'Add learning plan'}</span>
                          </button>
                        ) : isLearner && row.learningPlan ? (
                          // Past planning — the plan is fixed, so this opens the
                          // same modal read-only rather than routing to the
                          // learner's record, which is not their plan.
                          <button
                            onClick={() => setPlanFor(row)}
                            title={`View ${row.name}'s learning plan`}
                            className="text-primary-600 hover:underline cursor-pointer"
                          >
                            Learning plan
                          </button>
                        ) : null}
                        {/* Which modules a learner takes is settled in the plan;
                            moving them off one part-way through delivery is a
                            separate job, so it is a separate action — and only
                            once they are being taught. */}
                        {isLearner && row.hasLearningPlan
                          && SHIFT_STATUSES.includes(row.programmeStatus || '') && (
                          <button
                            onClick={() => setShiftFor(row)}
                            title={`Shift ${row.name} from one module to another`}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-foreground-200 px-2.5 py-1 text-[12px] font-medium text-foreground-600 transition-smooth hover:border-primary-300 hover:bg-primary-50/60 hover:text-primary-700 cursor-pointer whitespace-nowrap"
                          >
                            <AppIcon className="ri-arrow-left-right-line" />
                            Shift module
                          </button>
                        )}
                        {/* Creating somebody no longer emails them, so the
                            invitation is sent from here (or from Accounts once
                            they have an account row). Hidden once they have
                            signed in — at that point a password reset is the
                            applicable action, not an invitation. */}
                        {!row.hasSignedIn && (
                          <SendInvitationButton
                            subjectType={isStaff ? 'staff' : isEmployer ? 'employer' : 'learner'}
                            subjectId={Number(row.id)}
                            name={row.name}
                            email={row.email}
                            onSent={load}
                          />
                        )}
                        {/* For learners whose employer blocks our email: staff
                            send the same single-use link another way. */}
                        {!row.hasSignedIn && isLearner && (
                          <CopyInvitationLinkButton subjectId={Number(row.id)} name={row.name} onIssued={refreshInPlace} />
                        )}
                      </span>
                    </td>
                    <td className="py-2.5 px-3">{isLearner && row.programmeStatus ? <StatusBadge status={row.programmeStatus} /> : null}</td>
                    <td className="py-2.5 px-3 whitespace-nowrap">
                      {!isLearner || attendanceModes === 'failed'
                        ? <span className="text-foreground-300">—</span>
                        : attendanceModes === null
                          ? <span className="text-foreground-300">…</span>
                          : rowAttendanceMode(attendanceModes, row) === 'lazy'
                            ? <span className="rounded-full border border-primary-200 bg-primary-50 px-2 py-0.5 text-[11px] font-semibold text-primary-700">Recorded</span>
                            : <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">Live Sessions</span>}
                    </td>
                    <td className="py-2.5 px-3 text-center">
                      {openInPlace ? (
                        <span className="flex items-center justify-center gap-2">
                          <button
                            onClick={openInPlace}
                            title={isEmployer ? `Open ${row.name}'s employer page` : `Edit ${row.name}'s details`}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-foreground-200 px-2.5 py-1 text-[12px] font-medium text-foreground-600 transition-smooth hover:border-primary-300 hover:bg-primary-50/60 hover:text-primary-700 cursor-pointer whitespace-nowrap"
                          >
                            {isEmployer
                              ? <><AppIcon className="ri-external-link-line text-[13px]" />View</>
                              : <><AppIcon className="ri-edit-line text-[13px]" />Edit</>}
                          </button>
                          {/* An employer's own details are still editable — the
                              primary action is now their page, so this is a
                              secondary link rather than the main button. */}
                          {isEmployer && row.employer && (
                            <button
                              onClick={() => setEditEmployer(row.employer!)}
                              title={`Edit ${row.name}'s details`}
                              className="text-[12px] text-foreground-400 hover:text-primary-600 hover:underline cursor-pointer whitespace-nowrap"
                            >
                              Edit
                            </button>
                          )}
                        </span>
                      ) : isLearner ? (
                        <span className="flex items-center justify-center gap-2">
                          <button
                            onClick={() => openLearnerPage(row)}
                            title={`Open ${row.name}'s learner page`}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-foreground-200 px-2.5 py-1 text-[12px] font-medium text-foreground-600 transition-smooth hover:border-primary-300 hover:bg-primary-50/60 hover:text-primary-700 cursor-pointer whitespace-nowrap"
                          >
                            <AppIcon className="ri-external-link-line text-[13px]" />View
                          </button>
                          {/* The columns of this table — group, programme and
                              both statuses — are fields on the learner record,
                              so they are corrected in the record's own form
                              rather than in the cells. Secondary to View, which
                              is where the learner's work lives. */}
                          <button
                            onClick={() => setEditLearner(row)}
                            title={`Edit ${row.name}'s details, placement and status`}
                            className="text-[12px] text-foreground-400 hover:text-primary-600 hover:underline cursor-pointer whitespace-nowrap"
                          >
                            Edit
                          </button>
                        </span>
                      ) : null}
                    </td>
                  </tr>
                  );
                })}
                {!pageLoading && !error && pageRows.length === 0 && <tr><td colSpan={11} className="py-10 text-center text-[13px] text-foreground-400">{applied.attendanceMode && attendanceModes === 'failed' ? 'Attendance modes could not be loaded, so the attendance mode filter cannot be applied.' : supportState !== 'ready' ? 'No matching learners on this page. Staff and employer results are still loading or unavailable.' : totalCount === 0 ? 'No users yet. Use “Create” to add the first learner.' : 'No users match your filters.'}</td></tr>}
              </tbody>
            </table>
          </div>
          <div className="flex flex-col items-center justify-between gap-3 border-t border-foreground-100 px-5 py-2.5 sm:flex-row">
            <p className="text-[11px] text-foreground-500">{(supportState === 'ready' || refreshing) && !pageLoading && !error
              ? `Showing ${showingStart} to ${showingEnd} of ${filteredCount} users`
              : !pageLoading && !error
                ? `Showing ${pageRows.length} matching learner${pageRows.length === 1 ? '' : 's'} on this page; staff and employer results ${supportState === 'pending' ? 'loading' : 'unavailable'}`
                : 'Loading user results…'}</p>
            {!pageLoading && !error && page <= totalPages && <Pagination page={page} totalPages={totalPages} onChange={nextPage => setQueryValues({ page: nextPage }, { replace: false })} />}
            {!pageLoading && !error && supportState === 'unavailable' && page > totalPages && (
              <button type="button" className={btnSecondary} onClick={() => setQueryValues({ page: 1 }, { replace: false })}>Back to learner pages</button>
            )}
            <label className="hidden items-center gap-2 text-[11px] text-foreground-500 sm:flex">
              Rows per page
              <select className="rounded-lg border border-foreground-200 bg-background-50 px-2 py-1 text-[11px] text-foreground-700" value={PAGE_SIZE} aria-label="Rows per page" onChange={() => undefined}>
                <option value={PAGE_SIZE}>{PAGE_SIZE}</option>
              </select>
            </label>
          </div>
        </div>
      </div>

      {createModalOpen && <CreateUserModal onClose={() => setCreateModalOpen(false)} onCreated={load} />}
      {importModalOpen && <ImportLearnersModal onClose={() => setImportModalOpen(false)} onImported={applyLearnerImport} />}
      {bulkOpen && <BulkAttendanceModeModal rows={bulkRows} onClose={() => { setBulkOpen(false); refreshInPlace(); }} />}
      {createAdminOpen && <CreateStaffModal onClose={() => setCreateAdminOpen(false)} onCreated={load} />}
      {editStaff && <EditStaffModal row={editStaff} canManageAccess={isAdmin} onClose={() => setEditStaff(null)} onSaved={applyStaffUpdate} />}
      {/* The create form again, in edit mode — one form per record, so the
          fields cannot drift apart between adding a learner and correcting one. */}
      {editLearner && (
        <CreateUserModal
          editing={editLearner}
          onClose={() => setEditLearner(null)}
          onCreated={load}
          onSaved={applyLearnerUpdate}
        />
      )}
      {shiftFor && (
        <ShiftModuleModal
          learnerId={shiftFor.id}
          learnerName={shiftFor.name}
          onClose={() => setShiftFor(null)}
          onSaved={load}
        />
      )}
      {planFor && (
        <LearningPlanModal
          learnerId={planFor.id}
          learnerName={planFor.name}
          readOnly={!PLAN_EDITABLE_STATUSES.includes(planFor.programmeStatus || '')}
          // An active learner already has progress against these modules, so
          // the modal warns before a removal orphans it.
          hasStarted={planFor.programmeStatus !== DELIVERY_STATUS}
          onClose={() => setPlanFor(null)}
          onSaved={load}
        />
      )}
      {createEmployerOpen && <CreateEmployerModal onClose={() => setCreateEmployerOpen(false)} onCreated={load} />}
      {editEmployer && (
        <CreateEmployerModal
          row={editEmployer}
          onClose={() => setEditEmployer(null)}
          onCreated={applyEmployerUpdate}
        />
      )}
    </>
  );
}

export default function UsersListPage() {
  return <UsersRouteFrame><UsersDirectoryContent /></UsersRouteFrame>;
}
