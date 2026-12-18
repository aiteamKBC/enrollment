import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Building2, Download, Pencil } from 'lucide-react';
import { Link } from 'react-router-dom';
import { WorkspaceShell } from '@/components/feature/WorkspaceShell';
import { SkeletonBlock, TableBodySkeleton } from '@/components/feature/Skeletons';
import { AppIcon } from '@/components/feature/AppIcon';
import { DataPanel, Pager, StatusBadge } from '@/pages/admin/_shared/AdminPage';
import { roleNavMap } from '@/mocks/navigation';
import { exportOrganisations, exportOrganisationsInBackground, fetchEmployerOptions, listOrganisations, peekEmployerOptions, peekOrganisations, type ExportJobStatus, type OrganisationPage, type OrganisationRow } from '@/api/employers';
import { useToast } from '@/hooks/useToast.helpers';
import { CreateOrganisationModal } from '../components/CreateOrganisationModal';
import { btnPrimary, btnSecondary, inputClass } from '../components/ui';
import { OrganisationBanner } from './OrganisationBanner';
import './organisations.css';

type Filters = {
  type: string;
  search: string;
  postcode: string;
  cityTown: string;
  status: string;
  categories: string[];
  contactName: string;
  contactEmail: string;
  includeMerged: boolean;
};
const EMPTY_FILTERS: Filters = {
  type: '', search: '', postcode: '', cityTown: '', status: '', categories: [], contactName: '', contactEmail: '', includeMerged: false,
};
const DIRECTORY_PAGE_SIZE = 5;
const sameFilters = (left: Filters, right: Filters) =>
  left.type === right.type && left.search === right.search && left.postcode === right.postcode
  && left.cityTown === right.cityTown && left.status === right.status
  && left.categories.length === right.categories.length && left.categories.every((category) => right.categories.includes(category))
  && left.contactName === right.contactName && left.contactEmail === right.contactEmail
  && left.includeMerged === right.includeMerged;

function CategoryFilter({ options, selected, onToggle }: {
  options: string[] | undefined;
  selected: string[];
  onToggle: (category: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const field = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const closeOutside = (event: PointerEvent) => {
      if (event.target instanceof Node && !field.current?.contains(event.target)) setOpen(false);
    };
    document.addEventListener('pointerdown', closeOutside);
    return () => document.removeEventListener('pointerdown', closeOutside);
  }, [open]);

  let summary = 'All categories';
  if (!options) summary = 'Loading categories…';
  else if (!options.length) summary = 'Categories unavailable';
  else if (selected.length) summary = selected.join(', ');

  return (
    <div className="od-field" ref={field} onKeyDown={(event) => {
      if (open && event.key === 'Escape') {
        event.stopPropagation();
        setOpen(false);
        trigger.current?.focus();
      }
    }}>
      <span id="organisations-category-label">Category</span>
      <div className="relative">
        <button type="button" ref={trigger} disabled={!options?.length}
          aria-labelledby="organisations-category-label organisations-category-summary"
          aria-expanded={open} aria-controls="organisations-category-options"
          className={`${inputClass} od-input flex cursor-pointer items-center justify-between gap-2 text-left disabled:cursor-default`}
          onClick={() => setOpen((value) => !value)}>
          <span id="organisations-category-summary" className="min-w-0 truncate">{summary}</span>
          <AppIcon className={`ri-arrow-down-s-line shrink-0 ${open ? 'rotate-180' : ''}`} />
        </button>
        <div id="organisations-category-options" role="group" aria-labelledby="organisations-category-label"
          hidden={!open}
          className="absolute inset-x-0 top-full z-20 mt-1 max-h-52 overflow-y-auto rounded-lg border border-foreground-200 bg-background-50 p-1 shadow-lg">
          {options?.map((category) => (
            <label key={category} className="od-checkbox flex min-h-10 w-full rounded-md px-2 py-1.5 font-normal hover:bg-background-100">
              <input type="checkbox" checked={selected.includes(category)} onChange={() => onToggle(category)} />
              {category}
            </label>
          ))}
        </div>
      </div>
    </div>
  );
}

function OrganisationsTable({ children, placeholder = false }: { children: ReactNode; placeholder?: boolean }) {
  return <div className="relative overflow-x-auto" aria-hidden={placeholder || undefined}>
    <table id={placeholder ? undefined : 'organisations-directory-table'} className="od-table">
      <colgroup>
        <col className="od-name-column" /><col className="od-type-column" /><col className="od-status-column" /><col />
        <col className="od-postcode-column" /><col className="od-contact-column" /><col className="od-action-column" />
      </colgroup>
      <thead><tr>
        <th scope="col">Organisation</th><th scope="col">Type</th><th scope="col">Status</th>
        <th scope="col">Full address</th><th scope="col">Postcode</th><th scope="col">Contact</th>
        <th scope="col"><span className="sr-only">Actions</span></th>
      </tr></thead>
      <tbody>{children}</tbody>
    </table>
  </div>;
}

export default function OrganisationsPage() {
  const { error: showError } = useToast();
  const [draft, setDraft] = useState<Filters>(EMPTY_FILTERS);
  const [applied, setApplied] = useState<Filters>(EMPTY_FILTERS);
  const [categories, setCategories] = useState<string[] | undefined>(() => peekEmployerOptions()?.category);
  const [page, setPage] = useState(1);
  const [reload, setReload] = useState(0);
  const [result, setResult] = useState<OrganisationPage | null>(() => peekOrganisations({ ...EMPTY_FILTERS, page: 1, pageSize: DIRECTORY_PAGE_SIZE }) ?? null);
  const [loadedKey, setLoadedKey] = useState(() => result ? JSON.stringify([EMPTY_FILTERS, 1, 0]) : '');
  const [loading, setLoading] = useState(() => !result);
  const [exporting, setExporting] = useState(false);
  const [exportState, setExportState] = useState<ExportJobStatus | null>(null);
  const exportAbort = useRef<AbortController | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editor, setEditor] = useState<'create' | OrganisationRow | null>(null);
  const directoryKey = JSON.stringify([applied, page, reload]);
  const query = { ...applied, page, pageSize: DIRECTORY_PAGE_SIZE };
  const cachedResult = peekOrganisations(query);
  const visibleResult = cachedResult ?? (loadedKey === directoryKey ? result : null);
  const pageLoading = !cachedResult && (loading || loadedKey !== directoryKey);
  const visibleError = loadedKey === directoryKey ? error : null;

  useEffect(() => () => exportAbort.current?.abort(), []);

  useEffect(() => {
    let current = true;
    fetchEmployerOptions().then((options) => {
      if (current) setCategories(options.category);
    }).catch(() => {
      if (current) setCategories([]);
    });
    return () => { current = false; };
  }, []);

  useEffect(() => {
    let current = true;
    const warm = peekOrganisations({ ...applied, page, pageSize: DIRECTORY_PAGE_SIZE });
    setLoading(!warm);
    setResult(warm ?? null);
    setLoadedKey(warm ? directoryKey : '');
    setError(null);
    listOrganisations({
      ...applied,
      page,
      pageSize: DIRECTORY_PAGE_SIZE,
    }).then((data) => {
      if (!current) return;
      const lastPage = Math.max(1, Math.ceil(data.count / data.pageSize));
      if (page > lastPage) {
        setPage(lastPage);
        return;
      }
      setResult(data);
      setLoadedKey(directoryKey);
    }).catch((reason: unknown) => {
      if (current) {
        setError(reason instanceof Error ? reason.message : 'Could not load organisations.');
        setLoadedKey(directoryKey);
      }
    }).finally(() => {
      if (current) setLoading(false);
    });
    return () => { current = false; };
  }, [applied, page, reload, directoryKey]);

  const applyFilters = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const next = {
      ...draft,
      search: draft.search.trim(),
      postcode: draft.postcode.trim(),
      cityTown: draft.cityTown.trim(),
      contactName: draft.contactName.trim(),
      contactEmail: draft.contactEmail.trim(),
    };
    if (sameFilters(next, applied)) return;
    setPage(1);
    setApplied(next);
  };

  const clearFilters = () => {
    setDraft(EMPTY_FILTERS);
    if (sameFilters(applied, EMPTY_FILTERS)) return;
    setApplied(EMPTY_FILTERS);
    setPage(1);
  };

  const afterSave = () => {
    if (editor === 'create') {
      setDraft(EMPTY_FILTERS);
      setApplied(EMPTY_FILTERS);
      setPage(1);
    }
    setReload((value) => value + 1);
  };

  const downloadExport = async () => {
    const controller = new AbortController();
    exportAbort.current = controller;
    setExporting(true);
    setExportState(null);
    try {
      const workbook = visibleResult?.backgroundExportEnabled && (visibleResult?.count ?? 0) > 5000
        ? await exportOrganisationsInBackground(applied, setExportState, controller.signal)
        : await exportOrganisations(applied);
      const url = URL.createObjectURL(workbook);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'organisations.xlsx';
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setExportState('completed');
    } catch (reason) {
      if (!controller.signal.aborted) {
        setExportState((current) => current === 'queued' || current === 'running' ? current : 'failed');
        showError('Could not export organisations', reason instanceof Error ? reason.message : 'Try again shortly.');
      }
    } finally {
      setExporting(false);
      exportAbort.current = null;
    }
  };

  return (
    <WorkspaceShell
      role="compliance"
      roleLabel={roleNavMap.apprentice.label}
      navItems={roleNavMap.apprentice.items}
      workspaceLabel={roleNavMap.apprentice.workspaceLabel}
      pageTitle="Organisations"
      pageSubtitle="Directory of employing organisations"
    >
      <div className="organisations-page admin-console-page min-w-0">
        <OrganisationBanner title="Organisations" subtitle="Find employing organisations and create a new organisation profile." />
        <div className="od-create-row">
          <button type="button" className={`${btnPrimary} od-button`} onClick={() => setEditor('create')}>
            <AppIcon className="ri-add-line" />Create organisation
          </button>
        </div>

        <form onSubmit={applyFilters} className="od-panel od-filter-panel" aria-labelledby="organisations-filters-title">
          <div className="od-panel-heading">
            <span className="od-panel-icon" aria-hidden="true"><AppIcon className="ri-filter-3-line" /></span>
            <div>
              <h2 id="organisations-filters-title">Filter organisations</h2>
            </div>
          </div>
          <div className="od-filter-fields grid sm:grid-cols-2 lg:grid-cols-4">
            <label className="od-field">
              Organisation name
              <input className={`${inputClass} od-input`} type="search" value={draft.search} onChange={(event) => setDraft((value) => ({ ...value, search: event.target.value }))} placeholder="Search organisation names…" />
            </label>
            <label className="od-field">
              <span id="organisations-type-label">Type</span>
              <select aria-labelledby="organisations-type-label" className={`${inputClass} od-input`} value={draft.type} onChange={(event) => setDraft((value) => ({ ...value, type: event.target.value }))}>
                <option value="">All types</option>
                <option value="Employer">Employer</option>
                <option value="Training Provider">Training Provider</option>
                <option value="Our Organisation">Our Organisation</option>
              </select>
            </label>
            <label className="od-field">
              <span id="organisations-status-label">Status</span>
              <select aria-labelledby="organisations-status-label" className={`${inputClass} od-input`} value={draft.status} onChange={(event) => setDraft((value) => ({ ...value, status: event.target.value }))}>
                <option value="">All statuses</option>
                <option value="Confirmed">Confirmed</option>
                <option value="Opportunity">Opportunity</option>
                <option value="Archived">Archived</option>
              </select>
            </label>
            <CategoryFilter options={categories} selected={draft.categories}
              onToggle={(category) => setDraft((value) => ({
                ...value,
                categories: value.categories.includes(category)
                  ? value.categories.filter((choice) => choice !== category)
                  : [...value.categories, category],
              }))} />
            <label className="od-field">
              City/Town
              <input className={`${inputClass} od-input`} type="search" value={draft.cityTown} onChange={(event) => setDraft((value) => ({ ...value, cityTown: event.target.value }))} placeholder="Search by city or town" />
            </label>
            <label className="od-field">
              Postcode
              <input className={`${inputClass} od-input`} value={draft.postcode} onChange={(event) => setDraft((value) => ({ ...value, postcode: event.target.value }))} placeholder="Search by postcode" />
            </label>
            <label className="od-field">
              Contact name
              <input className={`${inputClass} od-input`} type="search" value={draft.contactName} onChange={(event) => setDraft((value) => ({ ...value, contactName: event.target.value }))} placeholder="Search by contact name" />
            </label>
            <label className="od-field">
              Contact email
              <input className={`${inputClass} od-input`} type="search" inputMode="email" value={draft.contactEmail} onChange={(event) => setDraft((value) => ({ ...value, contactEmail: event.target.value }))} placeholder="Search by contact email" />
            </label>
          </div>
          <div className="od-filter-actions">
            <label className="od-checkbox">
              <input type="checkbox" checked={draft.includeMerged} onChange={(event) => setDraft((value) => ({ ...value, includeMerged: event.target.checked }))} />
              Include merged organisations
            </label>
            <div className="flex items-center gap-2">
              <button type="button" className={`${btnSecondary} od-button od-button-secondary`} onClick={clearFilters}>Clear all</button>
              <button type="submit" className={`${btnPrimary} od-button`}><AppIcon className="ri-search-line" />Search</button>
            </div>
          </div>
        </form>

        <section className="od-panel od-directory" aria-labelledby="organisations-directory-title">
          <div className="od-panel-heading flex-wrap justify-between">
            <div className="flex items-center gap-3">
              <span className="od-panel-icon" aria-hidden="true"><Building2 size={19} strokeWidth={1.7} /></span>
              <h2 id="organisations-directory-title">Organisations{visibleResult ? ` (${visibleResult.count})` : ''}</h2>
            </div>
            <button
              type="button"
              className={`${btnSecondary} od-button od-button-secondary ml-auto min-w-36 shrink-0 whitespace-nowrap`}
              onClick={downloadExport}
              disabled={exporting || exportState === 'queued' || exportState === 'running' || pageLoading || Boolean(visibleError) || !visibleResult?.count}
            >
              <Download size={16} aria-hidden="true" />
              <span aria-live="polite">{exportState === 'queued' ? 'Export queued…' : exportState === 'running' ? 'Preparing export…' : exporting ? 'Exporting…' : exportState === 'completed' ? 'Export complete' : exportState === 'failed' ? 'Retry export' : 'Export'}</span>
            </button>
          </div>
          <DataPanel loading={pageLoading} error={visibleError} onRetry={() => setReload((value) => value + 1)}
            className="rounded-none border-0 shadow-none aria-busy:!p-0" skeleton={<>
              <OrganisationsTable placeholder><TableBodySkeleton rows={DIRECTORY_PAGE_SIZE} columns={7} leading={false} /></OrganisationsTable>
              <div className="od-pager-placeholder" aria-hidden="true"><SkeletonBlock className="h-7 w-28" /></div>
            </>}>
            {visibleResult?.results.length ? (
              <OrganisationsTable>
                    {visibleResult.results.map((organisation) => (
                      <tr key={organisation.id}>
                        <td className="od-org-name">
                          <Link className="od-profile-link" to={`/users/organisations/${organisation.id}`}>
                            {organisation.name || 'Unnamed organisation'}
                          </Link>
                        </td>
                        <td>{organisation.type || '—'}</td>
                        <td className="od-status"><StatusBadge status={organisation.mergedIntoOrganisationId ? 'Merged' : organisation.status || 'Unknown'} tone={organisation.mergedIntoOrganisationId ? 'neutral' : organisation.status === 'Confirmed' ? 'ok' : organisation.status === 'Archived' ? 'neutral' : 'warn'} /></td>
                        <td>
                          {[
                            organisation.address1,
                            organisation.address2,
                            organisation.cityTown,
                            organisation.county,
                            organisation.postCode,
                            organisation.country,
                          ].map((part) => part?.trim()).filter(Boolean).join(', ') || '—'}
                        </td>
                        <td>{organisation.postCode || '—'}</td>
                        <td>
                          <span className="od-contact-name">{organisation.contactName || '—'}</span>
                          {organisation.contactEmail && <span className="od-contact-email">{organisation.contactEmail}</span>}
                        </td>
                        <td className="od-row-action">
                          {!organisation.mergedIntoOrganisationId && (
                            <button
                              type="button"
                              aria-label={`Edit ${organisation.name || 'organisation'}`}
                              title="Edit organisation"
                              className="od-icon-button"
                              onClick={() => setEditor(organisation)}
                            >
                              <Pencil size={16} aria-hidden="true" />
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
              </OrganisationsTable>
            ) : <p className="od-empty">No organisations match your search or filters.</p>}
            {visibleResult && <div className="od-pager"><Pager page={page} pageSize={visibleResult.pageSize} count={visibleResult.count} onPage={setPage} /></div>}
          </DataPanel>
        </section>
      </div>
      {editor && (
        <CreateOrganisationModal
          key={editor === 'create' ? 'create' : editor.id}
          organisation={editor === 'create' ? undefined : editor}
          onClose={() => setEditor(null)}
          onSaved={afterSave}
        />
      )}
    </WorkspaceShell>
  );
}
