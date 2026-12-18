import { useEffect, useRef, useState } from 'react';
import { CardGridSkeleton } from '@/components/feature/Skeletons';
import { Link } from 'react-router-dom';
import { ArrowUpRight, Check, Copy, Filter, Link2, Pencil, Plus, Search, Trash2 } from 'lucide-react';
import styles from './directory.module.css';
import { BookingOptionIcon, DirectoryHero } from './directoryPresentation';
import { matchesCoachFilter, type CoachFilter } from './directoryData';
import { AdminPage } from '../_shared/AdminPage';
import { bookingTypes, coachPagePath, deleteCoach, emptyLinks, listCoaches, saveCoach, type BookingLinks, type DirectoryCoach } from '@/api/coachBookingDirectory';
import { fetchCoachOptions, type CoachOption } from '@/api/staffUsers';

const button = styles.button;
const primary = `${styles.button} ${styles.primary}`;
export default function CoachDirectoryPage({ workspaceRole = "admin" }: { workspaceRole?: "admin" | "compliance" | "curriculum" }) {
  const [coaches, setCoaches] = useState<DirectoryCoach[]>([]);
  const [version, setVersion] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [search, setSearch] = useState('');
  const [coachFilter, setCoachFilter] = useState<CoachFilter>('all');
  const [coachOptions, setCoachOptions] = useState<CoachOption[]>([]);
  const [editing, setEditing] = useState<{ id?: number; version?: number; name: string; links: BookingLinks;
    staffUuid: string | null; staffEmail?: string; bookingIssue?: string; internalFirstSessionEnabled: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const nameInput = useRef<HTMLInputElement>(null);
  const editorOpen = editing !== null;
  useEffect(() => { if (editorOpen) nameInput.current?.focus(); }, [editorOpen]);
  useEffect(() => { fetchCoachOptions().then(setCoachOptions).catch(() => setCoachOptions([])); }, []);
  useEffect(() => {
    const controller = new AbortController(); setLoading(true); setError('');
    listCoaches(controller.signal).then(data => setCoaches(data.coaches))
      .catch(reason => { if (!controller.signal.aborted) setError(reason.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [version]);
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => { if (editing) { event.preventDefault(); event.returnValue = ''; } };
    window.addEventListener('beforeunload', warn); return () => window.removeEventListener('beforeunload', warn);
  }, [editing]);
  async function submit(event: React.FormEvent) {
    event.preventDefault(); if (!editing || busy) return;
    setBusy(true); setError(''); setNotice('');
    try { await saveCoach(editing); setEditing(null); setVersion(value => value + 1); setNotice('Coach saved. The public booking page is up to date.'); }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not save coach.'); }
    finally { setBusy(false); }
  }
  async function remove(coach: DirectoryCoach) {
    if (!window.confirm(`Permanently remove ${coach.name} from the booking directory? Their public LMS booking page will stop working. This does not delete their LMS account or cancel existing bookings.`)) return;
    setBusy(true); setError('');
    try { await deleteCoach(coach); setVersion(value => value + 1); setNotice('Coach removed from the directory.'); }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not remove coach.'); }
    finally { setBusy(false); }
  }
  async function copy(slug: string) {
    try { await navigator.clipboard.writeText(new URL(coachPagePath(slug), window.location.origin).href); setNotice('Public booking page link copied.'); }
    catch { setError('Could not copy the link. Open the booking page and copy its address.'); }
  }
  return <AdminPage workspaceRole={workspaceRole} title="Coach directory" subtitle="Manage coach booking pages" icon="ri-team-line" heroTitle="Coach directory"
    heroBlurb="Manage public booking links for each coach. Super admins, enrolment and curriculum staff can add, edit or remove coaches."
    stats={[{ label: 'Coaches', value: coaches.length }]}
>
    <div className={styles.directory}>
    <DirectoryHero coaches={loading || error ? null : coaches} />
    <div className={styles.toolbar}>
      <label className={styles.search}><Search size={19} aria-hidden="true" /><input aria-label="Search coaches" placeholder="Search coaches by name..." value={search} onChange={event => setSearch(event.target.value)} /></label>
      <label className={styles.filter}><Filter size={18} aria-hidden="true" /><select aria-label="Filter coaches" value={coachFilter} onChange={event => setCoachFilter(event.target.value as CoachFilter)}><option value="all">All coaches ({coaches.length})</option><option value="with-links">With booking links</option><option value="without-links">Without booking links</option></select></label>
      <div className={styles.addCoach}><button className={primary} disabled={Boolean(editing) || busy} onClick={() => setEditing({ name: '', links: emptyLinks(), staffUuid: null, internalFirstSessionEnabled: false })}><Plus size={18} aria-hidden="true" />Add coach</button></div>
    </div>
    {error && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-4 text-red-800">{error}<button className={`${button} ml-4`} disabled={busy} onClick={() => setVersion(value => value + 1)}>Reload directory</button></div>}
    {notice && <p role="status" className="rounded-xl bg-green-50 p-4 text-green-900">{notice}</p>}
    {editing && <form aria-label="Coach editor" onSubmit={submit} className={styles.editor}>
      <div className={styles.editorHeading}><span className={styles.headingIcon}><Pencil size={22} aria-hidden="true" /></span><h2>{editing.id ? 'Edit coach' : 'Add coach'}</h2></div>
      <p className="text-sm text-foreground-500">Session links appear on this coach's public booking page. Leave a link blank to keep that option unavailable.</p>
      <label className="block text-sm font-semibold">Coach name<input ref={nameInput} required maxLength={255} disabled={busy} value={editing.name} onChange={event => setEditing({ ...editing, name: event.target.value })} className="mt-2 block w-full rounded-xl border p-3" /></label>
      <div className="rounded-xl border border-purple-200 bg-purple-50/50 p-4 space-y-3">
        <label className="block text-sm font-semibold">Skills Coach account
          <select value={editing.staffUuid || ''} disabled={busy} onChange={event => setEditing({ ...editing, staffUuid: event.target.value || null, staffEmail: undefined, bookingIssue: undefined, internalFirstSessionEnabled: event.target.value ? editing.internalFirstSessionEnabled : false })} className="mt-2 block w-full rounded-xl border bg-white p-3">
            <option value="">No linked account</option>
            {editing.staffUuid && !coachOptions.some(option => option.id === editing.staffUuid) && <option value={editing.staffUuid}>Current account (Coach access required)</option>}
            {coachOptions.map(option => <option key={option.id} value={option.id}>{option.name} · {option.email}</option>)}
          </select>
        </label>
        <p className="text-xs text-foreground-600">Internal booking uses the linked account’s current Outlook mailbox: {coachOptions.find(option => option.id === editing.staffUuid)?.email || editing.staffEmail || 'No mailbox selected'}.</p>
        {editing.bookingIssue && <p role="status" className="text-xs text-amber-800">{editing.bookingIssue}. Grant Coach access in Staff management before enabling bookings.</p>}
        <label className="flex items-center gap-2 text-sm font-medium"><input type="checkbox" checked={editing.internalFirstSessionEnabled} disabled={busy || !editing.staffUuid || Boolean(editing.bookingIssue)} onChange={event => setEditing({ ...editing, internalFirstSessionEnabled: event.target.checked })} />Enable internal First Learning Session booking</label>
        <p className="text-xs text-foreground-600">This internal setting is separate from the public First session link. A configured mailbox does not verify Microsoft connectivity or change learner booking eligibility.</p>
      </div>
      <div className="grid gap-5 md:grid-cols-2">{bookingTypes.map(type => <label key={type.key} className="block text-sm font-semibold">{type.label} URL<input aria-label={`${type.label} URL`} type="url" maxLength={2048} disabled={busy} value={editing.links[type.key]} onChange={event => setEditing({ ...editing, links: { ...editing.links, [type.key]: event.target.value } })} placeholder="https://..." className="mt-2 block w-full rounded-xl border p-3" />{type.key === 'first_session' && <span className="mt-1 block text-xs font-normal text-foreground-600">A new public First session link requires an eligible linked Skills Coach. Confirm the provider's service assigns that coach; the provider supplies available times and confirms appointments.</span>}</label>)}</div>
      <div className="flex justify-end gap-3"><button type="button" className={button} disabled={busy} onClick={() => { if (window.confirm('Discard changes to this coach?')) setEditing(null); }}>Cancel</button><button className={primary} disabled={busy}>{busy ? 'Saving...' : 'Save coach'}</button></div>
    </form>}
    <section className={styles.panel}>
      {loading ? <CardGridSkeleton count={4} /> : <div className={styles.grid}>{coaches.filter(coach => coach.name.toLowerCase().includes(search.toLowerCase()) && matchesCoachFilter(coach, coachFilter)).map(coach => <article key={coach.id} className={styles.card}>
        <div className={styles.cardHeading}><span className={styles.avatar} aria-hidden="true">{coach.name.trim().split(/\s+/).slice(0, 2).map(part => part[0]).join('')}</span><div><h3>{coach.name}</h3><p>{coach.staffEmail || 'No linked Skills Coach'} · {bookingTypes.filter(type => coach.links[type.key]).length} booking options</p></div><span className={styles.publicBadge}><Check size={12} aria-hidden="true" />Public page</span></div>
        <p className="px-4 text-xs text-foreground-600">Internal booking: {coach.bookingReadiness === 'ready' ? 'Ready' : coach.bookingReadiness === 'disabled' ? 'Disabled' : 'Incomplete'} · Microsoft appointment creation not verified</p>
        {coach.bookingIssue && <p className="px-4 text-xs text-amber-800">{coach.bookingIssue}</p>}
        <div className={styles.pageAddress}><Link2 size={15} aria-hidden="true" /><span>{coachPagePath(coach.slug)}</span><button type="button" className={styles.addressCopy} aria-label={`Copy booking page link for ${coach.name}`} title="Copy booking page link" onClick={() => void copy(coach.slug)}><Copy size={16} aria-hidden="true" /></button></div>
        <ul className={styles.sessions} aria-label={`Booking options for ${coach.name}`}>{bookingTypes.map(type => <li key={type.key} data-available={Boolean(coach.links[type.key])}><BookingOptionIcon type={type.key} /><span className={styles.availability}>{coach.links[type.key] ? <Check size={13} aria-hidden="true" /> : <span aria-hidden="true">–</span>}</span>{type.label}<span className={styles.srOnly}>{coach.links[type.key] ? ': Available' : ': Not available'}</span></li>)}</ul>
        <p className="px-4 text-xs text-foreground-600">Public First session: {coach.links.first_session ? 'Booking link configured; appointment availability is set by the provider.' : 'Add a booking link to make this option available.'}</p>

        <div className={styles.cardActions}><Link className={`${primary} ${styles.openPage}`} to={coachPagePath(coach.slug)} target="_blank" rel="noopener noreferrer">Open booking page<ArrowUpRight size={18} aria-hidden="true" /></Link><button className={button} onClick={() => void copy(coach.slug)}><Copy size={15} aria-hidden="true" />Copy link</button><button className={button} disabled={busy || Boolean(editing)} onClick={() => { setEditing({ ...coach, name: coach.pageName || coach.name, staffUuid: coach.staffUuid || null, internalFirstSessionEnabled: coach.internalFirstSessionEnabled || false, links: { ...emptyLinks(), ...coach.links } }); setNotice(''); }}><Pencil size={15} aria-hidden="true" />Edit</button><button className={`${button} ${styles.remove}`} disabled={busy || Boolean(editing)} onClick={() => void remove(coach)}><Trash2 size={15} aria-hidden="true" />Remove</button></div>
      </article>)}</div>}
      {!loading && !coaches.some(coach => coach.name.toLowerCase().includes(search.toLowerCase()) && matchesCoachFilter(coach, coachFilter)) && <p className={styles.empty}>No coaches found.</p>}
    </section>
    </div>
  </AdminPage>;
}
