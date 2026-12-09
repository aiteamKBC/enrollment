import { useEffect, useState, type ReactNode } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { AppIcon } from '@/components/feature/AppIcon';
import { WorkspaceShell } from '@/components/feature/WorkspaceShell';
import { deleteOrganisation, fetchOrganisationProfile, type OrganisationProfile, type OrganisationRow } from '@/api/employers';
import { useToast } from '@/hooks/useToast.helpers';
import { roleNavMap } from '@/mocks/navigation';
import { DataPanel, Pager, StatusBadge } from '@/pages/admin/_shared/AdminPage';
import { CreateOrganisationModal } from '../components/CreateOrganisationModal';
import { Modal } from '../components/Modal';
import { btnDestructive, btnPrimary, btnSecondary } from '../components/ui';
import { OrganisationBanner } from './OrganisationBanner';
import './organisations.css';

const directoryPath = '/users/organisations';
const contactTypes = {
  EMPLOYER_REPRESENTATIVE: 'Employer representative',
  LINE_MANAGER: 'Line manager',
  BOTH: 'Representative and line manager',
};

function ProfilePanel({ id, title, icon, action, children }: {
  id: string;
  title: string;
  icon: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="od-panel" aria-labelledby={id}>
      <div className="od-panel-heading flex-wrap">
        <span className="od-panel-icon" aria-hidden="true"><AppIcon className={icon} /></span>
        <h2 id={id}>{title}</h2>
        {action && <div className="ml-auto">{action}</div>}
      </div>
      {children}
    </section>
  );
}

function webAddress(value: string) {
  // Only allow ordinary web URLs from the stored website and logo fields.
  if (/^https?:\/\//i.test(value)) return value;
  if (/^www\./i.test(value)) return `https://${value}`;
  return undefined;
}

function OrganisationDetails({ organisation, onEdit }: { organisation: OrganisationRow; onEdit?: () => void }) {
  const website = webAddress(organisation.website);
  const logo = webAddress(organisation.logoUrl);
  const address = [
    organisation.address1, organisation.address2, organisation.cityTown,
    organisation.county, organisation.postCode, organisation.country,
  ].filter(Boolean).join(', ');
  const fields = [
    ['Full address', address],
    ['Website', website ? <a href={website} className="od-profile-link" target="_blank" rel="noreferrer">{organisation.website}</a> : organisation.website],
    ['Category', organisation.category],
    ['Reference number', organisation.referenceNumber],
    ['EDRS/ERN number', organisation.edrsErnNumber],
    ['Apprenticeship agreement ID', organisation.apprenticeshipAgreementId],
    ['Levy status', organisation.levyStatus],
    ['Approx. number of employees', organisation.approxNoOfEmployees?.toLocaleString('en-GB')],
  ] as const;

  return (
    <ProfilePanel id="organisation-details" title="Organisation details" icon="ri-building-2-line" action={onEdit && (
      <button type="button" className={`${btnPrimary} od-button`} onClick={onEdit}>
        <AppIcon className="ri-pencil-line" aria-hidden="true" /> Edit organisation
      </button>
    )}>
      <div className="od-profile-overview">
        {logo && <img className="od-profile-logo" src={logo} alt="Organisation logo" referrerPolicy="no-referrer" />}
        <dl className="od-profile-fields">
          {fields.map(([label, value]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{value || '—'}</dd>
            </div>
          ))}
        </dl>
      </div>
    </ProfilePanel>
  );
}

function Contacts({ contacts }: { contacts: OrganisationProfile['contacts'] }) {
  return (
    <ProfilePanel id="organisation-contacts" title={`Contacts (${contacts.length})`} icon="ri-contacts-book-2-line">
      {contacts.length ? (
        <div className="overflow-x-auto">
          <table className="od-table od-profile-table" aria-labelledby="organisation-contacts">
            <thead><tr>
              <th scope="col">Name</th><th scope="col">Contact type</th><th scope="col">Job title</th>
              <th scope="col">Email</th><th scope="col">Phone</th>
            </tr></thead>
            <tbody>
              {contacts.map((contact) => (
                <tr key={contact.id}>
                  <td>
                    <span className="od-contact-name">{contact.name || '—'}</span>
                    {contact.isPrimary && <span className="od-contact-email">Primary contact</span>}
                  </td>
                  <td>{contactTypes[contact.type] || '—'}</td>
                  <td>{contact.role || '—'}</td>
                  <td>{contact.email || '—'}</td>
                  <td>{contact.phone || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p className="od-empty">No contacts are linked to this organisation.</p>}
    </ProfilePanel>
  );
}

function Learners({ learners, loading, error, onPage, onRetry }: {
  learners: OrganisationProfile['learners'];
  loading: boolean;
  error: string | null;
  onPage: (page: number) => void;
  onRetry: () => void;
}) {
  return (
    <ProfilePanel id="organisation-learners" title={`Learners (${learners.count})`} icon="ri-graduation-cap-line">
      <DataPanel loading={loading} error={error} onRetry={onRetry} skeleton={<p className="od-empty" role="status">Loading learners…</p>}>
        {learners.count ? (
          <>
            <div className="overflow-x-auto">
              <table className="od-table od-profile-table" aria-labelledby="organisation-learners">
                <thead><tr>
                  <th scope="col">Learner</th><th scope="col">Programme</th><th scope="col">Status</th>
                  <th scope="col">Representative</th><th scope="col">Line manager</th>
                </tr></thead>
                <tbody>
                  {learners.results.map((learner) => (
                    <tr key={learner.id}>
                      <td>
                        <Link className="od-profile-link od-contact-name" to={`/users/${learner.id}${learner.source === 'commercial' ? '?source=commercial' : ''}`}>
                          {learner.name || 'Unnamed learner'}
                        </Link>
                        <span className="od-contact-email">{learner.source === 'commercial' ? 'Commercial' : 'Apprenticeship'}</span>
                      </td>
                      <td>{learner.programme || '—'}</td>
                      <td>{learner.status || '—'}</td>
                      <td>{learner.representativeName || '—'}</td>
                      <td>{learner.lineManagerName || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="od-pager">
              <Pager page={learners.page} pageSize={learners.pageSize} count={learners.count} onPage={onPage} />
            </div>
          </>
        ) : <p className="od-empty">No learners are linked to this organisation.</p>}
      </DataPanel>
    </ProfilePanel>
  );
}

function DeleteOrganisationDialog({ organisation, onClose }: { organisation: OrganisationRow; onClose: () => void }) {
  const navigate = useNavigate();
  const { success } = useToast();
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const confirmDelete = async () => {
    setDeleting(true);
    setError(null);
    try {
      await deleteOrganisation(organisation.id);
      success('Organisation deleted', organisation.name);
      navigate(directoryPath, { replace: true });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not delete this organisation.');
      setDeleting(false);
    }
  };

  return (
    <Modal title="Delete organisation?" size="max-w-md" onClose={onClose} dismissible={!deleting} footer={
      <div className="flex flex-wrap justify-end gap-2">
        <button type="button" className={btnSecondary} onClick={onClose} disabled={deleting}>Cancel</button>
        <button type="button" className={btnDestructive} onClick={confirmDelete} disabled={deleting}>
          {deleting ? 'Deleting…' : 'Delete organisation'}
        </button>
      </div>
    }>
      <div className="flex items-start gap-3 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-900">
        <AppIcon className="ri-error-warning-line mt-0.5 text-lg" aria-hidden="true" />
        <p>You’re about to permanently delete <strong>{organisation.name || 'this organisation'}</strong>. This action cannot be undone.</p>
      </div>
      {error && <p role="alert" className="mt-3 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{error}</p>}
    </Modal>
  );
}

function OrganisationProfileView({ organisationId }: { organisationId: string }) {
  const [profile, setProfile] = useState<OrganisationProfile | null>(null);
  const [page, setPage] = useState(1);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [dialog, setDialog] = useState<'edit' | 'delete' | null>(null);
  const reload = () => setRevision((value) => value + 1);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    fetchOrganisationProfile(organisationId, page, controller.signal).then((result) => {
      if (!controller.signal.aborted) setProfile(result);
    }).catch((reason: unknown) => {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : 'Could not load this organisation.');
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [organisationId, page, revision]);

  const organisation = profile?.organisation;
  const title = organisation?.name || (organisation ? 'Unnamed organisation' : 'Organisation profile');
  const mergedInto = organisation?.mergedIntoOrganisationId;

  return (
    <WorkspaceShell
      role="compliance"
      roleLabel={roleNavMap.apprentice.label}
      navItems={roleNavMap.apprentice.items}
      workspaceLabel={roleNavMap.apprentice.workspaceLabel}
      pageTitle={title}
    >
      <div className="organisations-page admin-console-page od-profile min-w-0">
        <Link className="od-profile-link od-back-link" to={directoryPath}>
          <AppIcon className="ri-arrow-left-line" aria-hidden="true" /> Back to organisations
        </Link>
        <OrganisationBanner title={title} subtitle={organisation && (
          <span className="od-profile-status">
            <span>{organisation.type}</span>
            <StatusBadge status={mergedInto ? 'Merged' : organisation.status || 'Unknown'}
              tone={mergedInto || organisation.status === 'Archived' ? 'neutral' : organisation.status === 'Confirmed' ? 'ok' : 'warn'} />
          </span>
        )} />
        <DataPanel loading={loading && !profile} error={profile ? null : error} onRetry={reload}>
          {profile && organisation && (
            <>
              {mergedInto && (
                <div className="od-profile-merged">
                  This organisation was merged. <Link className="od-profile-link" to={`${directoryPath}/${mergedInto}`}>Open the target organisation</Link>
                </div>
              )}
              <OrganisationDetails organisation={organisation} onEdit={mergedInto ? undefined : () => setDialog('edit')} />
              <Contacts contacts={profile.contacts} />
              <Learners learners={profile.learners} loading={loading} error={error} onPage={setPage} onRetry={reload} />
              {profile.canDelete && !mergedInto && (
                <div className="od-profile-delete">
                  <button type="button" className={`${btnDestructive} od-button`} onClick={() => setDialog('delete')}>
                    <AppIcon className="ri-delete-bin-line" aria-hidden="true" /> Delete organisation
                  </button>
                </div>
              )}
              {dialog === 'edit' && <CreateOrganisationModal organisation={organisation} onSaved={reload} onClose={() => setDialog(null)} />}
              {dialog === 'delete' && <DeleteOrganisationDialog organisation={organisation} onClose={() => setDialog(null)} />}
            </>
          )}
        </DataPanel>
      </div>
    </WorkspaceShell>
  );
}

export default function OrganisationProfilePage() {
  const { organisationId = '' } = useParams();
  return <OrganisationProfileView key={organisationId} organisationId={organisationId} />;
}
