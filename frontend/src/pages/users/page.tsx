import { isLearnerRow, uniqueDirectoryRows, type DirectoryRow } from './page.helpers';
import { LEARNER_STATUS_LABELS } from '@/lib/learnerStatusLabels';
import { WorkspaceMetricContent } from '@/components/ui/WorkspaceMetricContent';
import { lazy, Suspense, useId, useMemo, useRef, useState, useEffect, useLayoutEffect, type CSSProperties, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { useLocation, useNavigate } from 'react-router-dom';
import { UsersRouteFrame } from '@/router/UsersRouteFrame';
import { AppIcon } from '@/components/feature/AppIcon';
import { AdminPageHeader } from '@/pages/admin/_shared/AdminPage';
import { useAuth } from "@/hooks/useAuth.helpers";
import { useListQueryState } from '@/hooks/useListQueryState';
import { fetchEnrolmentUsers, fetchEnrolmentUsersPage, fetchLearnerDirectoryMetadata, fetchLearnerDirectoryOptions, STATUS_OPTIONS, TYPE_OPTIONS, PROGRAMME_STATUS_OPTIONS, type LearnerDirectoryFacets } from '@/api/enrolmentUsers';
import { type StaffUserRow } from '@/api/staffUsers';
import { fetchProgrammes, fetchCohorts, fetchGroups, peekProgrammes, peekCohorts, peekGroups } from '@/api/curriculum';
import { type EmployerRow } from '@/api/employers';
import { fetchDirectorySupport, fetchSupportDirectoryMetadata } from '@/api/directorySupport';
import type { UserListRow, UsersFilter } from './types';
import { StatusBadge, Pagination, inputClass, btnPrimary, btnSecondary } from './components/ui';
import { DownloadLearnerTemplateButton } from './components/DownloadLearnerTemplateButton';
import { Modal } from './components/Modal';
import { SkeletonBlock, TableBodySkeleton } from '@/components/feature/Skeletons';
import { useDelayedSkeleton } from '@/components/feature/useDelayedSkeleton';
import { UsersPortalFilterIcon, UsersPortalHeroShape } from '@/components/feature/UsersPortalVisuals';
import './usersPortal.css';

const PAGE_SIZE = 8;
const DIRECTORY_METADATA_TTL_MS = 60_000;
const DIRECTORY_PAGE_TTL_MS = 30_000;

const loadCreateUserModal = () => import('./components/CreateUserModal').then(({ CreateUserModal }) => ({ default: CreateUserModal }));
const loadImportLearnersModal = () => import('./components/ImportLearnersModal').then(({ ImportLearnersModal }) => ({ default: ImportLearnersModal }));
const CreateUserModal = lazy(loadCreateUserModal);
const ImportLearnersModal = lazy(loadImportLearnersModal);
const CreateStaffModal = lazy(() => import('./components/CreateStaffModal').then(({ CreateStaffModal }) => ({ default: CreateStaffModal })));
const CreateEmployerModal = lazy(() => import('./components/CreateEmployerModal').then(({ CreateEmployerModal }) => ({ default: CreateEmployerModal })));
const EditStaffModal = lazy(() => import('./components/EditStaffModal').then(({ EditStaffModal }) => ({ default: EditStaffModal })));
const BulkAttendanceModeModal = lazy(() => import('./components/BulkAttendanceModeModal').then(({ BulkAttendanceModeModal }) => ({ default: BulkAttendanceModeModal })));

type DirectoryPageSnapshot = { rows: DirectoryRow[]; count: number; attendanceUnavailable: boolean; expiresAt: number };
type DirectoryCountSnapshot = { token: string; asOf: number; count: number };

function isDirectoryDenied(reason: unknown) {
  return !!reason && typeof reason === 'object' && 'status' in reason && (reason.status === 401 || reason.status === 403);
}

function cacheDirectoryEntry<T>(cache: Map<string, T>, key: string, entry: T) {
  cache.delete(key);
  if (cache.size >= 32) cache.delete(cache.keys().next().value!);
  cache.set(key, entry);
}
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
  const id = useId();
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState<CSSProperties>({});
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const expanded = open && !disabled;

  useLayoutEffect(() => {
    if (!expanded) return;
    const reposition = () => {
      const bounds = trigger.current?.getBoundingClientRect();
      if (!bounds) return;
      if (bounds.bottom <= 0 || bounds.top >= window.innerHeight) {
        setOpen(false);
        return;
      }
      const margin = 8;
      const gap = 2;
      const preferredHeight = Math.min(panel.current?.scrollHeight ?? 224, 224);
      const below = Math.max(0, window.innerHeight - bounds.bottom - gap - margin);
      const above = Math.max(0, bounds.top - gap - margin);
      const openAbove = below < preferredHeight && above > below;
      setPosition({
        left: bounds.left,
        width: bounds.width,
        maxHeight: Math.min(preferredHeight + 2, openAbove ? above : below),
        ...(openAbove ? { bottom: window.innerHeight - bounds.top + gap } : { top: bounds.bottom + gap }),
      });
    };
    reposition();
    window.addEventListener('resize', reposition);
    window.addEventListener('scroll', reposition, true);
    return () => {
      window.removeEventListener('resize', reposition);
      window.removeEventListener('scroll', reposition, true);
    };
  }, [expanded, options.length]);

  useEffect(() => {
    if (!expanded) return;
    const dismissOutside = (event: Event) => {
      if (!(event.target instanceof Node)) return;
      if (!trigger.current?.contains(event.target) && !panel.current?.contains(event.target)) setOpen(false);
    };
    panel.current?.querySelector('input')?.focus({ preventScroll: true });
    document.addEventListener('pointerdown', dismissOutside);
    document.addEventListener('focusin', dismissOutside);
    return () => {
      document.removeEventListener('pointerdown', dismissOutside);
      document.removeEventListener('focusin', dismissOutside);
    };
  }, [expanded]);

  useEffect(() => { if (disabled) setOpen(false); }, [disabled]);
  const toggle = (opt: string) => onChange(selected.includes(opt) ? selected.filter(value => value !== opt) : [...selected, opt]);

  return (
    <div onKeyDown={event => {
      if (event.key === 'Escape' && expanded) {
        event.preventDefault();
        setOpen(false);
        trigger.current?.focus();
      }
      if (event.key === 'Tab' && panel.current?.contains(event.target as Node)) {
        const choices = panel.current.querySelectorAll('input');
        const edge = event.shiftKey ? choices[0] : choices[choices.length - 1];
        if (event.target === edge) {
          // Move back into the form's tab order when leaving the portal.
          if (event.shiftKey) event.preventDefault();
          setOpen(false);
          trigger.current?.focus();
        }
      }
    }}>
      <label id={`${id}-label`} htmlFor={id} className="block text-[12px] font-semibold text-foreground-800 mb-1">{label}</label>
      <button
        type="button"
        id={id}
        ref={trigger}
        aria-expanded={expanded}
        aria-controls={expanded ? `${id}-options` : undefined}
        disabled={disabled}
        onClick={() => setOpen(value => !value)}
        onKeyDown={event => {
          if (event.key === 'ArrowDown' && !expanded) {
            event.preventDefault();
            setOpen(true);
          }
        }}
        className={`${inputClass} up-filter-multiselect text-left ${disabled ? 'cursor-not-allowed opacity-60' : 'cursor-pointer'}`}
      >
        <span className="min-w-0 flex-1 truncate">{selected.length ? selected.join(', ') : placeholder}</span>
        <AppIcon className="ri-arrow-down-s-line shrink-0" aria-hidden="true" />
      </button>
      {expanded && createPortal(
        <div
          id={`${id}-options`}
          ref={panel}
          role="group"
          aria-labelledby={`${id}-label`}
          style={position}
          className="up-filter-options fixed z-[10050] overflow-y-auto rounded-md border border-foreground-200 bg-background-50 shadow-lg"
        >
          {options.length === 0 && <p className="px-3 py-1.5 text-foreground-500">No options</p>}
          {options.map(option => (
            <label key={option} className="flex min-h-6 cursor-pointer items-center gap-2 px-3 py-1 text-foreground-700 hover:bg-background-100 focus-within:bg-background-100">
              <input type="checkbox" checked={selected.includes(option)} onChange={() => toggle(option)} className="accent-primary-500" />
              {option}
            </label>
          ))}
        </div>,
        document.body,
      )}
    </div>
  );
}

function TextFilter({ field, label, value, onChange, placeholder }: { field: 'name' | 'email' | 'ni-number'; label: string; value: string; onChange: (v: string) => void; placeholder?: string }) {
  const id = useId();
  return (
    <div data-user-filter={field}>
      <label htmlFor={id} className="block text-[12px] font-semibold text-foreground-800 mb-1">{label}</label>
      <input id={id} className={inputClass} placeholder={placeholder} value={value} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}

function SelectFilter({ label, value, options, onChange, disabled = false }: { label: string; value: string; options: { value: string; label: string }[]; onChange: (v: string) => void; disabled?: boolean }) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="block text-[12px] font-semibold text-foreground-800 mb-1">{label}</label>
      <select id={id} className={`${inputClass} ${disabled ? 'cursor-not-allowed opacity-60' : 'cursor-pointer'}`} disabled={disabled} value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    </div>
  );
}

function UserMetricCard({ icon, label, value, detail, aside, onClick, active = false, loading = false }: { icon: string; label: string; value: ReactNode; detail: ReactNode; aside?: ReactNode; onClick?: () => void; active?: boolean; loading?: boolean }) {
  const surface = `card-premium flex min-h-[88px] items-center gap-3 rounded-xl border border-foreground-200/60 bg-background-50 px-3.5 py-3 text-left transition ${active ? 'ring-2 ring-primary-300' : 'hover:bg-primary-100/60'} ${onClick ? 'cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-400' : ''}`;
  const content = (
    <>
      <WorkspaceMetricContent label={label} value={value} note={detail} icon={icon} />
      {aside}
    </>
  );

  return onClick ? <button type="button" onClick={onClick} aria-pressed={active} aria-busy={loading} className={surface}>{content}</button> : <div aria-busy={loading} className={surface}>{content}</div>;
}

function ActiveProgrammeCard({ active, learners, loading, skeletonVisible, onClick, selected }: {
  active: number | null;
  learners: number | null;
  loading: boolean;
  skeletonVisible: boolean;
  onClick: () => void;
  selected: boolean;
}) {
  const percentage = active === null || learners === null ? null : learners > 0 ? Math.round((active / learners) * 100) : 0;
  const pendingValue = skeletonVisible ? <SkeletonBlock className="h-6 w-12" /> : <span className="inline-block h-6 w-12" />;
  const pendingNote = skeletonVisible ? <SkeletonBlock className="h-3 w-24" /> : <span className="inline-block h-3 w-24" />;
  return (
    <UserMetricCard
      label="Active on programme"
      icon="ri-bar-chart-line"
      value={loading ? pendingValue : active ?? '—'}
      detail={loading ? pendingNote : percentage === null ? 'Share unavailable' : `${percentage}% of learners`}
      loading={loading}
      active={selected}
      onClick={onClick}
      aside={
        <div
          aria-hidden="true"
          className="flex h-14 w-14 shrink-0 items-center justify-center rounded-full"
          style={{ background: `conic-gradient(#35b98a ${percentage ?? 0}%, var(--enrolment-ring-track, #ebeaf1) 0)` }}
        >
          <div className="flex h-11 w-11 items-center justify-center rounded-full bg-white text-[16px] font-semibold text-foreground-700">
            {loading ? skeletonVisible && <SkeletonBlock className="h-4 w-8" /> : percentage === null ? '—' : `${percentage}%`}
          </div>
        </div>
      }
    />
  );
}

export function UsersDirectoryContent() {
  const { isAdmin, auth } = useAuth();
  const account = auth?.account;
  const accountId = account?.id ?? null;
  const accountScope = JSON.stringify([accountId, isAdmin, account?.role, account?.subjectType, account?.subjectId,
    account?.access, account?.accesses, account?.permissions, account?.organisationIds]);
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
  const [loadedCount, setFilteredCount] = useState(0);
  const [learnerCount, setLearnerCount] = useState(0);
  const [totalCount, setTotalCount] = useState<number | null>(null);
  const [activeCount, setActiveCount] = useState(0);
  const [statsScope, setStatsScope] = useState('');
  const metadataFreshUntil = useRef(0);
  const metadataController = useRef<AbortController | null>(null);
  const pageSnapshots = useRef(new Map<string, DirectoryPageSnapshot>());
  const countSnapshots = useRef(new Map<string, DirectoryCountSnapshot>());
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
  const [attendanceUnavailable, setAttendanceUnavailable] = useState(false);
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

  const countKey = JSON.stringify({ accountScope, searchBy: 'name', quickSearch: quickSearch.trim(), summaryFilter, applied: { ...applied, page: undefined, pageSize: undefined }, order: 'learner-id,staff-name,employer-name' });
  const directoryKey = JSON.stringify([countKey, page, PAGE_SIZE]);
  const cachedPage = pageSnapshots.current.get(directoryKey);
  const freshPage = !error && cachedPage && cachedPage.expiresAt > Date.now() ? cachedPage : undefined;
  const displayCachedPage = loadedKey !== directoryKey ? freshPage : undefined;
  const filteredCount = displayCachedPage?.count ?? loadedCount;
  const pageLoading = !displayCachedPage && (loading || loadedKey !== directoryKey);
  const visibleSupportState = displayCachedPage ? 'ready' : supportState;
  const skeletonVisible = useDelayedSkeleton(pageLoading && skeletonRequestKey === directoryKey, directoryKey);
  const currentDirectoryKey = useRef(directoryKey);

  const denyDirectory = (reason: unknown) => {
    requestVersion.current += 1;
    pageController.current?.abort();
    metadataController.current?.abort();
    pageSnapshots.current.clear();
    countSnapshots.current.clear();
    metadataFreshUntil.current = 0;
    setRows([]);
    setFilteredCount(0);
    setStatsScope('');
    setTotalCount(null);
    setFacets(EMPTY_FACETS);
    setScopedFacets(null);
    setSupportingTypes([]);
    setSupportingCaseOwners([]);
    setError(reason instanceof Error ? reason.message : 'Access to the directory was denied.');
    setLoadedKey(currentDirectoryKey.current);
    setLoading(false);
    setRefreshing(false);
  };

  const refreshMetadata = (force: boolean) => {
    if (force) metadataController.current?.abort();
    else if (metadataController.current || Date.now() < metadataFreshUntil.current) return;
    const controller = new AbortController();
    metadataController.current = controller;
    const refreshKey = force ? `${Date.now()}-${requestVersion.current}` : undefined;
    void Promise.allSettled([
      fetchLearnerDirectoryMetadata(controller.signal, refreshKey), fetchSupportDirectoryMetadata(controller.signal, refreshKey),
    ]).then(([learner, support]) => {
      if (controller.signal.aborted) return;
      const denied = [learner, support].find(result => result.status === 'rejected' && isDirectoryDenied(result.reason));
      if (denied?.status === 'rejected') { denyDirectory(denied.reason); return; }
      const complete = learner.status === 'fulfilled' && !!learner.value.facets && support.status === 'fulfilled' && Array.isArray(support.value.types);
      metadataFreshUntil.current = Date.now() + (complete ? DIRECTORY_METADATA_TTL_MS : 15_000);
      if (complete) {
        setLearnerCount(learner.value.totalCount);
        setActiveCount(learner.value.activeCount);
        setFacets(learner.value.facets);
        setStatsScope(accountScope);
        setSupportingTypes(support.value.types);
        setSupportingCaseOwners(support.value.caseOwners);
        setTotalCount(learner.value.totalCount + support.value.totalCount);
      }
    }).finally(() => {
      if (metadataController.current === controller) metadataController.current = null;
    });
  };
  const fetchRows = (showSkeleton: boolean, invalidateTotals = false) => {
    const sameQueryRefresh = !showSkeleton && loadedKey === directoryKey;
    const revalidateMetadata = !showSkeleton || invalidateTotals;
    const accountChanged = statsScope !== accountScope;
    const includeMetadata = accountChanged || (revalidateMetadata && totalCount === null);
    currentDirectoryKey.current = directoryKey;
    const version = ++requestVersion.current;
    pageController.current?.abort();
    if (revalidateMetadata) {
      pageSnapshots.current.clear();
      countSnapshots.current.clear();
      metadataController.current?.abort();
      metadataController.current = null;
      metadataFreshUntil.current = 0;
    }
    if (!revalidateMetadata && freshPage) {
      setRows(freshPage.rows);
      setFilteredCount(freshPage.count);
      setAttendanceUnavailable(freshPage.attendanceUnavailable);
      setSupportState('ready');
      setRefreshing(false);
      setLoadedKey(directoryKey);
      setLoading(false);
      if (!includeMetadata) refreshMetadata(false);
      return;
    }
    const controller = new AbortController();
    pageController.current = controller;
    if (showSkeleton) {
      setSkeletonRequestKey(directoryKey);
      setLoading(true);
    }
    setRefreshing(sameQueryRefresh);
    setAttendanceUnavailable(false);
    setError(null);
    setSupportState('pending');
    if (accountChanged) {
      setTotalCount(null);
      setStatsScope('');
      setFacets(EMPTY_FACETS);
      setSupportingTypes([]);
      setSupportingCaseOwners([]);
    }
    const start = (page - 1) * PAGE_SIZE;
    const filters = {
      search: quickSearch.trim(), searchBy: 'name' as const, summary: summaryFilter,
      includeActionMetadata: false,
      name: applied.userName, email: applied.email, groups: applied.groups,
      statuses: applied.statuses, type: applied.type, programme: applied.programme,
      cohort: applied.cohort, programmeStatus: applied.programmeStatus,
      caseOwner: applied.caseOwner, attendanceMode: applied.attendanceMode,
    };
    const savedCount = countSnapshots.current.get(countKey);
    const learnersRequest = fetchEnrolmentUsersPage({
      ...filters, limit: PAGE_SIZE, offset: start, includeMetadata: includeMetadata ? undefined : false,
      countToken: savedCount && Date.now() < savedCount.asOf + DIRECTORY_PAGE_TTL_MS ? savedCount.token : undefined,
    }, controller.signal);
    const current = () => version === requestVersion.current && !controller.signal.aborted;
    let refreshedLearnerRows: DirectoryRow[] | null = null;
    let refreshedLearnerCount = 0;
    const supportFailed = (reason: unknown) => {
      if (!current()) return;
      if (isDirectoryDenied(reason)) { denyDirectory(reason); return; }
      if (sameQueryRefresh && refreshedLearnerRows) {
        setRows(refreshedLearnerRows);
        setFilteredCount(refreshedLearnerCount);
      }
      setSupportState('unavailable');
      setRefreshing(false);
      if (!includeMetadata) refreshMetadata(revalidateMetadata);
    };
    // A support summary is auxiliary. Capture its failure so it cannot reject
    // the learner read, and keep it parallel with the learner request. Refuse
    // a denied session immediately, even if the learner response is pending.
    const supportRequest = fetchDirectorySupport({
      ...filters, limit: 0, offset: 0, includeMetadata: includeMetadata ? undefined : false,
    }, controller.signal, { revalidate: revalidateMetadata || includeMetadata }).then(
      support => ({ support, failure: null }),
      failure => {
        if (isDirectoryDenied(failure)) supportFailed(failure);
        return { support: null, failure };
      },
    );
    void learnersRequest.then(async learners => {
      if (!current()) return;
      const attendanceUnavailable = learners.attendanceAvailable === false;
      setAttendanceUnavailable(attendanceUnavailable);
      const learnerRows = learners.results;
      const learnerFilteredCount = learners.count;
      if (savedCount && learnerFilteredCount !== savedCount.count) pageSnapshots.current.clear();
      if (learners.countToken && learners.countAsOf) {
        cacheDirectoryEntry(countSnapshots.current, countKey, { token: learners.countToken, asOf: learners.countAsOf, count: learnerFilteredCount });
      } else countSnapshots.current.delete(countKey);
      refreshedLearnerRows = learnerRows;
      refreshedLearnerCount = learnerFilteredCount;
      if (!sameQueryRefresh) {
        setRows(learnerRows);
        setFilteredCount(learnerFilteredCount);
      }
      if (includeMetadata && 'totalCount' in learners) {
        setLearnerCount(learners.totalCount);
        setActiveCount(learners.activeCount);
        setStatsScope(accountScope);
        setFacets(learners.facets);
      }
      setLoadedKey(directoryKey);
      setLoading(false);

      const { support, failure } = await supportRequest;
      if (!current()) return;
      if (failure) { supportFailed(failure); return; }
      if (!support) return;
      try {
        const remaining = PAGE_SIZE - learners.results.length;
        const supportRows = remaining > 0 && support.count > 0
          ? (await fetchDirectorySupport({
              ...filters, limit: remaining, offset: Math.max(0, start - learners.count), includeMetadata: false,
            }, controller.signal)).results
          : [];
        if (!current()) return;
        const combinedRows = uniqueDirectoryRows([...learnerRows, ...supportRows]);
        const combinedCount = learnerFilteredCount + support.count;
        const expiresAt = Math.min(Date.now(), learners.countAsOf ?? Date.now()) + DIRECTORY_PAGE_TTL_MS;
        const lastPage = Math.max(1, Math.ceil(combinedCount / PAGE_SIZE));
        if (page > lastPage) setQueryValues({ page: lastPage });
        else if (!attendanceUnavailable) {
          cacheDirectoryEntry(pageSnapshots.current, directoryKey, { rows: combinedRows, count: combinedCount, attendanceUnavailable, expiresAt });
        }
        setRows(combinedRows);
        setFilteredCount(combinedCount);
        if (includeMetadata && 'totalCount' in learners && 'totalCount' in support) {
          metadataFreshUntil.current = Date.now() + DIRECTORY_METADATA_TTL_MS;
          setTotalCount(learners.totalCount + support.totalCount);
          setSupportingTypes(support.types);
          setSupportingCaseOwners(support.caseOwners);
        }
        setSupportState('ready');
        setRefreshing(false);
        // Refresh the cards and filter options after both result requests have settled.
        if (!includeMetadata) refreshMetadata(revalidateMetadata);
      } catch (reason) {
        supportFailed(reason);
      }
    }).catch((reason: Error) => {
      if (!current()) return;
      if (isDirectoryDenied(reason)) { denyDirectory(reason); return; }
      setRows([]);
      setError(reason.message);
      setLoadedKey(directoryKey);
      setLoading(false);
      setRefreshing(false);
    });
  };
  const load = () => fetchRows(true, true);
  const refreshInPlace = () => fetchRows(false);

  useEffect(() => {
    pageSnapshots.current.clear();
    countSnapshots.current.clear();
    metadataFreshUntil.current = 0;
    return () => {
      metadataController.current?.abort();
      metadataController.current = null;
    };
  }, [accountScope]);

  useEffect(() => {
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
  const metricsReady = !error && accountId !== null && statsScope === accountScope;
  const currentFacets = metricsReady ? facets : EMPTY_FACETS;
  const currentScopedFacets = !error && scopedFacetsKey === JSON.stringify({
    accountId, programme: draft.programme, cohort: draft.cohort,
  }) ? scopedFacets : null;
  const currentSupportTypes = metricsReady ? supportingTypes : EMPTY_FACETS.types;
  const currentSupportOwners = metricsReady ? supportingCaseOwners : EMPTY_FACETS.caseOwners;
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
  const pageRows = displayCachedPage?.rows ?? rows;

  // Count by source: a learner whose Type has been set to Referrer or Caseowner
  // is still a learner.
  const learners = learnerCount;
  const active = activeCount;
  const knownTotal = metricsReady ? totalCount : null;
  const metricPending = !error && !metricsReady;
  const totalPending = !error && supportState === 'pending' && knownTotal === null;
  const totalRefreshing = refreshing && supportState === 'pending';
  const hasSearch = Boolean(quickSearch.trim() || searchDraft.trim());
  const showSupportStatus = !pageLoading && !error && !refreshing;
  const showSupportError = showSupportStatus && visibleSupportState === 'unavailable';
  const showSupportPendingNotice = showSupportStatus && visibleSupportState === 'pending' && knownTotal === null;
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
  const applyFilters = () => {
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
      setBulkRows(await fetchEnrolmentUsers(undefined, { includeActionMetadata: false }));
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
              <button type="button" className={btnSecondary} onPointerEnter={() => { void loadImportLearnersModal().catch(() => {}); }} onClick={() => setImportModalOpen(true)}>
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
                  <button className="w-full cursor-pointer px-3 py-2 text-left text-[13px] text-foreground-700 hover:bg-background-100" onPointerEnter={() => { void loadCreateUserModal().catch(() => {}); }} onClick={() => { setCreateOpen(false); setCreateModalOpen(true); }}><AppIcon className="ri-user-add-line mr-2 text-foreground-400" />Create user</button>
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
          <UserMetricCard icon="ri-group-line" label="Total users" loading={totalPending} value={totalPending ? metricPlaceholder : knownTotal ?? '—'} detail={totalPending ? notePlaceholder : error ? 'Could not load totals' : knownTotal === null ? 'Staff and employer totals unavailable' : supportState === 'unavailable' ? 'Last known total · update failed' : totalRefreshing ? 'Updating staff and employer totals' : 'Across all roles'} active={summaryFilter === 'all'} onClick={() => selectSummary('all')} />
          <UserMetricCard icon="ri-graduation-cap-line" label="Learners" loading={metricPending} value={metricPending ? metricPlaceholder : metricsReady ? learners : '—'} detail={metricPending ? notePlaceholder : error ? 'Could not load learners' : knownTotal === null ? supportState === 'pending' ? 'Calculating share…' : 'Share unavailable' : `${knownTotal ? Math.round((learners / knownTotal) * 100) : 0}% of total${supportState === 'unavailable' ? ' · last known' : ''}`} active={summaryFilter === 'learners'} onClick={() => selectSummary('learners')} />
          <ActiveProgrammeCard active={metricsReady ? active : null} learners={metricsReady ? learners : null} loading={metricPending} skeletonVisible={skeletonVisible} selected={summaryFilter === 'active'} onClick={() => selectSummary('active')} />
        </div>

        {/* Filter card */}
        <div className="up-filters overflow-hidden rounded-2xl border border-foreground-100 bg-background-50 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 md:px-5">
            <div className="flex items-center gap-3">
              <span className="flex h-9 w-9 items-center justify-center rounded-xl border border-primary-100 bg-primary-50 text-primary-600"><UsersPortalFilterIcon /></span>
              <div>
                <h2 id="users-filter-heading" className="text-[14px] font-semibold text-foreground-900">Filter users</h2>
                <p className="mt-0.5 text-[11px] text-foreground-400">Use filters to refine the user list.</p>
              </div>
            </div>
            <button type="button" className="hidden items-center gap-1.5 rounded-lg border border-foreground-100 px-3 py-2 text-[12px] font-medium text-foreground-600 transition hover:border-primary-200 hover:text-primary-700 sm:inline-flex"><AppIcon className="ri-star-line" />Save view</button>
          </div>
          <form aria-labelledby="users-filter-heading" className="border-t border-foreground-100 p-4 md:p-5" onSubmit={(event) => {
            event.preventDefault();
            applyFilters();
          }}>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {/* Users filter order follows these controls, on desktop and mobile. */}
            <TextFilter field="name" label="Name" placeholder="Search by name..." value={draft.userName ?? ''} onChange={(v) => set({ userName: v })} />
            <TextFilter field="email" label="Email" placeholder="Enter email" value={draft.email ?? ''} onChange={(v) => set({ email: v })} />
            <SelectFilter label="Case owner" value={draft.caseOwner ?? 'any'} onChange={(v) => set({ caseOwner: v })} options={[{ value: 'any', label: 'Any' }, ...caseOwnerOptions.map((c) => ({ value: c, label: c }))]} />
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
            <MultiSelect label={LEARNER_STATUS_LABELS.subscription} placeholder="Select subscription statuses" options={STATUS_OPTIONS} selected={draft.statuses ?? []} onChange={(v) => set({ statuses: v })} />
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
            <SelectFilter label={LEARNER_STATUS_LABELS.programme} value={draft.programmeStatus ?? ''} onChange={(v) => set({ programmeStatus: v })} options={[{ value: '', label: '--All--' }, ...PROGRAMME_STATUS_OPTIONS.map((s) => ({ value: s, label: s }))]} />
            <TextFilter field="ni-number" label="NI number" value={draft.niNumber ?? ''} onChange={(v) => set({ niNumber: v })} />
            <SelectFilter label="Attendance mode" value={draft.attendanceMode ?? ''} onChange={(v) => set({ attendanceMode: v as UsersFilter['attendanceMode'] })} options={[{ value: '', label: '--All--' }, { value: 'live', label: 'Live Sessions' }, { value: 'lazy', label: 'Recorded' }]} />
          </div>
          <div className="mt-5 flex items-center justify-end gap-4 lg:col-span-4">
            <button type="button" className="text-[12px] font-medium text-foreground-600 transition hover:text-primary-700" onClick={reset}>Clear all</button>
            <button type="submit" className={btnPrimary}><UsersPortalFilterIcon />Apply filters</button>
          </div>
          </form>
        </div>

        {!hasSearch && (showSupportError || showSupportPendingNotice) && (
          <div role={showSupportError ? 'alert' : 'status'} className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-[12px] text-amber-900">
            {supportState === 'pending'
              ? 'Loading staff and employer results. Learner results are available below.'
              : knownTotal === null ? 'Staff and employer results are unavailable. Learners remain available; user totals and results are incomplete.' : 'Staff and employer results are unavailable. Learners remain available; the total shown is the last known value.'}
            {showSupportError && (
              <button type="button" className="ml-3 font-semibold underline" onClick={refreshInPlace}>Retry support results</button>
            )}
          </div>
        )}

        {/* Results table */}
        <div className="admin-cool-table overflow-hidden rounded-2xl border border-foreground-100 bg-background-50 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 md:px-5">
            <div className="flex items-center gap-3 max-sm:min-w-[min(100%,9.5rem)]">
              <span className="flex h-9 w-9 items-center justify-center rounded-xl border border-primary-100 bg-primary-50 text-primary-600"><AppIcon className="ri-group-line" /></span>
              <div className="flex items-center gap-2">
                <h2 className="text-[15px] font-semibold text-foreground-900">Users</h2>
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
                placeholder="Search by name..."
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
              <button type="button" className="inline-flex items-center gap-1.5 rounded-lg border border-foreground-100 px-3 py-2 text-[12px] font-medium text-foreground-600 transition hover:border-primary-200 hover:text-primary-700"><AppIcon className="ri-download-line" />Export<AppIcon className="ri-arrow-down-s-line" /></button>
            </div>
          </div>
          <div className="overflow-x-auto">
            <table id="users-directory-table" className="w-full text-[13px]">
              <colgroup>
                <col style={{ width: '14%' }} /><col style={{ width: '7%' }} />
                <col style={{ width: '19%' }} /><col style={{ width: '13%' }} />
                <col style={{ width: '8%' }} /><col style={{ width: '11%' }} />
                <col style={{ width: '11%' }} /><col style={{ width: '10%' }} />
                <col style={{ width: '7%' }} />
              </colgroup>
              <thead>
                <tr className="border-b border-foreground-200/70 bg-background-100/50">
                  {['User', 'Type', 'Email', 'Programme', 'Cohort', 'Group', LEARNER_STATUS_LABELS.subscription, LEARNER_STATUS_LABELS.programme, 'Actions'].map((h) => (
                    <th key={h} className="text-left py-3 px-3 text-[11px] font-semibold text-foreground-500 uppercase tracking-wider whitespace-nowrap">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody aria-busy={pageLoading}>
                {/* Skeleton rows, not a spinner in a merged cell: the table keeps
                    its column widths and height, so the header stops jumping when
                    the first page of users lands. */}
                {pageLoading && (skeletonVisible ? <TableBodySkeleton rows={8} columns={9} variant="users" /> : <tr aria-hidden="true"><td colSpan={9}><div className="h-[304px]" /></td></tr>)}
                {!pageLoading && error && (
                  <tr><td colSpan={9} className="py-10 text-center text-[13px]">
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
                    <td className="py-2.5 px-3">{isLearner && row.programmeStatus ? <StatusBadge status={row.programmeStatus} /> : null}</td>
                    <td className="py-2.5 px-3 text-center">
                      {isStaff ? (
                        <button
                          onClick={() => openStaffEdit(row)}
                          title={`Edit ${row.name}'s details`}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-foreground-200 px-2.5 py-1 text-[12px] font-medium text-foreground-600 transition-smooth hover:border-primary-300 hover:bg-primary-50/60 hover:text-primary-700 cursor-pointer whitespace-nowrap"
                        >
                          <AppIcon className="ri-edit-line text-[13px]" />Edit
                        </button>
                      ) : isEmployer && row.employer ? (
                        <button
                          onClick={() => setEditEmployer(row.employer!)}
                          title={`Edit ${row.name}'s details`}
                          className="text-[12px] text-foreground-400 hover:text-primary-600 hover:underline cursor-pointer whitespace-nowrap"
                        >
                          Edit
                        </button>
                      ) : isLearner ? (
                        <button
                          onClick={() => setEditLearner(row)}
                          title={`Edit ${row.name}'s details, placement and status`}
                          className="text-[12px] text-foreground-400 hover:text-primary-600 hover:underline cursor-pointer whitespace-nowrap"
                        >
                          Edit
                        </button>
                      ) : null}
                    </td>
                  </tr>
                  );
                })}
                {!pageLoading && !error && pageRows.length === 0 && <tr><td colSpan={9} className="py-10 text-center text-[13px] text-foreground-400">{(displayCachedPage?.attendanceUnavailable ?? attendanceUnavailable) ? 'Attendance modes could not be loaded, so the attendance mode filter cannot be applied.' : visibleSupportState !== 'ready' ? 'No matching learners on this page. Staff and employer results are still loading or unavailable.' : totalCount === 0 ? 'No users yet. Use “Create” to add the first learner.' : 'No users match your filters.'}</td></tr>}
              </tbody>
            </table>
          </div>
          <div className="grid min-h-14 items-center gap-3 border-t border-foreground-100 px-5 py-2.5 sm:grid-cols-[1fr_auto_1fr]">
            {hasSearch && showSupportError ? (
              <p role="alert" className="text-[11px] text-foreground-500">
                Staff and employer results are unavailable.
                <button type="button" className="ml-2 font-semibold underline" onClick={refreshInPlace}>Retry support results</button>
              </p>
            ) : <div aria-hidden="true" className="hidden sm:block" />}
            <div className="justify-self-center">
              {!pageLoading && !error && page <= totalPages && <Pagination page={page} totalPages={totalPages} onChange={nextPage => setQueryValues({ page: nextPage }, { replace: false })} />}
              {!pageLoading && !error && supportState === 'unavailable' && page > totalPages && (
                <button type="button" className={btnSecondary} onClick={() => setQueryValues({ page: 1 }, { replace: false })}>Back to learner pages</button>
              )}
            </div>
            <label className="hidden items-center gap-2 text-[11px] text-foreground-500 sm:flex sm:justify-self-end">
              Rows per page
              <select className="rounded-lg border border-foreground-200 bg-background-50 px-2 py-1 text-[11px] text-foreground-700" value={PAGE_SIZE} aria-label="Rows per page" onChange={() => undefined}>
                <option value={PAGE_SIZE}>{PAGE_SIZE}</option>
              </select>
            </label>
          </div>
        </div>
      </div>

      <Suspense fallback={<Modal title="Loading user management" onClose={() => {
        setCreateModalOpen(false); setImportModalOpen(false); setBulkOpen(false); setCreateAdminOpen(false);
        setEditStaff(null); setEditLearner(null);
        setCreateEmployerOpen(false); setEditEmployer(null);
      }}><p role="status" className="text-sm text-foreground-500">Loading dialog…</p></Modal>}>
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
      {createEmployerOpen && <CreateEmployerModal onClose={() => setCreateEmployerOpen(false)} onCreated={load} />}
      {editEmployer && (
        <CreateEmployerModal
          row={editEmployer}
          onClose={() => setEditEmployer(null)}
          onCreated={applyEmployerUpdate}
        />
      )}
      </Suspense>
    </>
  );
}

export default function UsersListPage() {
  return <UsersRouteFrame><UsersDirectoryContent /></UsersRouteFrame>;
}
