import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Building2, Download, Pencil } from 'lucide-react';
import { WorkspaceShell } from '@/components/feature/WorkspaceShell';
import { AppIcon } from '@/components/feature/AppIcon';
import { DataPanel, Pager, StatusBadge } from '@/pages/admin/_shared/AdminPage';
import { roleNavMap } from '@/mocks/navigation';
import { exportOrganisations, listOrganisations, type OrganisationPage, type OrganisationRow } from '@/api/employers';
import { useToast } from '@/hooks/useToast.helpers';
import { CreateOrganisationModal } from '../components/CreateOrganisationModal';
import { btnPrimary, btnSecondary, inputClass } from '../components/ui';
import './organisations.css';

type Filters = {
  type: string;
  postcode: string;
  cityTown: string;
  status: string;
  contactName: string;
  contactEmail: string;
  includeMerged: boolean;
};
const EMPTY_FILTERS: Filters = {
  type: '', postcode: '', cityTown: '', status: '', contactName: '', contactEmail: '', includeMerged: false,
};
const sameFilters = (left: Filters, right: Filters) =>
  left.type === right.type && left.postcode === right.postcode
  && left.cityTown === right.cityTown && left.status === right.status
  && left.contactName === right.contactName && left.contactEmail === right.contactEmail
  && left.includeMerged === right.includeMerged;

export default function OrganisationsPage() {
  const { error: showError } = useToast();
  const [draft, setDraft] = useState<Filters>(EMPTY_FILTERS);
  const [applied, setApplied] = useState<Filters>(EMPTY_FILTERS);
  const [nameSearch, setNameSearch] = useState('');
  const [searchedName, setSearchedName] = useState('');
  const searchInputRef = useRef<HTMLInputElement>(null);
  const [page, setPage] = useState(1);
  const [reload, setReload] = useState(0);
  const [result, setResult] = useState<OrganisationPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editor, setEditor] = useState<'create' | OrganisationRow | null>(null);

  // Search the full paged directory, not just the currently loaded page.
  // A short debounce avoids a request for every keystroke.
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setPage(1);
      setSearchedName(nameSearch.trim());
    }, 200);
    return () => window.clearTimeout(timer);
  }, [nameSearch]);

  useEffect(() => {
    let current = true;
    setLoading(true);
    setError(null);
    listOrganisations({
      search: searchedName,
      ...applied,
      page,
    }).then((data) => {
      if (!current) return;
      const lastPage = Math.max(1, Math.ceil(data.count / data.pageSize));
      if (page > lastPage) {
        setPage(lastPage);
        return;
      }
      setResult(data);
    }).catch((reason: unknown) => {
      if (current) setError(reason instanceof Error ? reason.message : 'Could not load organisations.');
    }).finally(() => {
      if (current) setLoading(false);
    });
    return () => { current = false; };
  }, [applied, searchedName, page, reload]);

  const applyFilters = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const next = {
      ...draft,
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
      setNameSearch('');
      setSearchedName('');
      setDraft(EMPTY_FILTERS);
      setApplied(EMPTY_FILTERS);
      setPage(1);
    }
    setReload((value) => value + 1);
  };

  const downloadExport = async () => {
    setExporting(true);
    try {
      const workbook = await exportOrganisations({ search: searchedName, ...applied });
      const url = URL.createObjectURL(workbook);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'organisations.xlsx';
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (reason) {
      showError('Could not export organisations', reason instanceof Error ? reason.message : 'Try again shortly.');
    } finally {
      setExporting(false);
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
        <section className="od-hero" aria-labelledby="organisations-title">
          <svg className="od-hero-wave" viewBox="0 0 1600 120" preserveAspectRatio="none" aria-hidden="true">
            <defs><linearGradient id="organisations-wave-fill"><stop stopColor="#f5eafa" /><stop offset="1" stopColor="#dfc1f7" /></linearGradient></defs>
            <path fill="url(#organisations-wave-fill)" d="M0 0H800C940 0 930 120 1110 120C1340 120 1390 -25 1550 30Q1600 45 1600 80V120H0Z" />
            <path fill="none" stroke="#e9bd43" strokeWidth="1.5" d="M630 0H800C940 0 930 120 1110 120" />
          </svg>
          <div className="od-hero-copy">
            <span className="od-hero-icon" aria-hidden="true"><Building2 className="h-[1.2em] w-[1.2em]" strokeWidth={1.6} /></span>
            <div>
              <h1 id="organisations-title">Organisations</h1>
              <p>Find employing organisations and create a new organisation profile.</p>
            </div>
          </div>
          <img className="od-hero-image" src="/images/organisations-hero.webp" alt="" />
        </section>
        <div className="od-create-row">
          <button type="button" className={`${btnPrimary} od-button`} onClick={() => setEditor('create')}>
            <AppIcon className="ri-add-line" />Create organisation
          </button>
        </div>

        <form onSubmit={applyFilters} className="od-panel" aria-labelledby="organisations-filters-title">
          <div className="od-panel-heading">
            <span className="od-panel-icon" aria-hidden="true"><AppIcon className="ri-filter-3-line" /></span>
            <div>
              <h2 id="organisations-filters-title">Filter organisations</h2>
              <p>Narrow the list by type, status, location, or contact details.</p>
            </div>
          </div>
          <div className="od-filter-fields grid sm:grid-cols-2 lg:grid-cols-4">
            <label className="od-field">
              <span id="organisations-type-label">Type</span>
              <select aria-labelledby="organisations-type-label" className={`${inputClass} od-input`} value={draft.type} onChange={(event) => setDraft((value) => ({ ...value, type: event.target.value }))}>
                <option value="">All types</option>
                <option value="Employer">Employer</option>
                <option value="Training Provider">Training Provider</option>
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
              <button type="submit" className={`${btnPrimary} od-button`}><AppIcon className="ri-filter-3-line" />Apply filters</button>
            </div>
          </div>
        </form>

        <section className="od-panel od-directory" aria-labelledby="organisations-directory-title">
          <div className="od-panel-heading flex-wrap justify-between">
            <div className="flex items-center gap-3">
              <span className="od-panel-icon" aria-hidden="true"><Building2 size={19} strokeWidth={1.7} /></span>
              <h2 id="organisations-directory-title">Organisations ({result?.count ?? 0})</h2>
            </div>
            <div className="flex w-full items-center gap-2 sm:ml-auto sm:w-auto">
              <button
                type="button"
                className={`${btnSecondary} od-button od-button-secondary shrink-0 whitespace-nowrap`}
                onClick={downloadExport}
                disabled={exporting || loading || Boolean(error) || !result?.count || nameSearch.trim() !== searchedName}
              >
                <Download size={16} aria-hidden="true" />
                {exporting ? 'Exporting…' : 'Export'}
              </button>
              <div role="search" aria-label="Organisation directory" className="relative min-w-0 flex-1 sm:w-80 sm:flex-none">
                <label htmlFor="organisations-search" className="sr-only">Search organisation names</label>
                <AppIcon className="od-search-icon ri-search-line pointer-events-none absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  ref={searchInputRef}
                  id="organisations-search"
                  type="search"
                  value={nameSearch}
                  onChange={(event) => setNameSearch(event.target.value)}
                  placeholder="Search organisation names..."
                  aria-controls="organisations-directory-table"
                  className={`${inputClass} od-input od-search-input [&::-webkit-search-cancel-button]:appearance-none`}
                />
                {nameSearch && (
                  <button
                    type="button"
                    aria-label="Clear search"
                    onClick={() => { setNameSearch(''); searchInputRef.current?.focus(); }}
                    className="absolute right-1 top-1/2 flex h-8 w-8 -translate-y-1/2 items-center justify-center rounded-md text-foreground-400 hover:bg-background-100 hover:text-primary-600 focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-400"
                  >
                    <AppIcon className="ri-close-line" />
                  </button>
                )}
              </div>
            </div>
          </div>
          <DataPanel loading={loading} error={error} onRetry={() => setReload((value) => value + 1)} className="rounded-none border-0 shadow-none">
            {result?.results.length ? (
              <div className="relative overflow-x-auto">
                <table id="organisations-directory-table" className="od-table">
                  <colgroup>
                    <col className="od-name-column" /><col className="od-type-column" /><col className="od-status-column" /><col />
                    <col className="od-postcode-column" /><col className="od-contact-column" /><col className="od-action-column" />
                  </colgroup>
                  <thead>
                    <tr>
                      <th scope="col">Organisation</th>
                      <th scope="col">Type</th>
                      <th scope="col">Status</th>
                      <th scope="col">Full address</th>
                      <th scope="col">Postcode</th>
                      <th scope="col">Contact</th>
                      <th scope="col"><span className="sr-only">Actions</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.results.map((organisation) => (
                      <tr key={organisation.id}>
                        <td className="od-org-name">{organisation.name}</td>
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
                  </tbody>
                </table>
              </div>
            ) : <p className="od-empty">No organisations match your search or filters.</p>}
            {result && <div className="od-pager"><Pager page={page} pageSize={result.pageSize} count={result.count} onPage={setPage} /></div>}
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
