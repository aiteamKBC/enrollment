import { useEffect, useRef, useState } from 'react';
import { LoaderCircle } from 'lucide-react';
import { SelectMenu } from '@/components/feature/SelectField';
import { catalogRequest, programmePath } from './catalogApi';
import { useAssignmentStaff } from './useAssignmentStaff';
import { notifyStaffAssignmentChanged } from '@/api/staffDirectoryEvents';

export type AssignmentPerson = { id: string; name: string; email: string; staffId: number | null; eligible: boolean; issue: string };
export type StaffAssignment = { selected: AssignmentPerson | null; revision: number; recordUnavailable: boolean; legacyStaffId: string | null };

export function StaffAssignmentControl({ programmeId, recordId, resource, canEdit, label, summary = false }: {
  programmeId: string; recordId: string; resource: 'groups' | 'deliveries'; canEdit: boolean; label: string; summary?: boolean;
}) {
  const kind = resource === 'groups' ? 'coach' : 'tutor';
  const path = `${programmePath(programmeId)}${resource}/${recordId}/staff-assignment/`;
  const [saved, setSaved] = useState<StaffAssignment>();
  const directory = useAssignmentStaff(kind);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  const saving = useRef(false);
  useEffect(() => {
    const abort = new AbortController();
    setLoading(true); setError('');
    catalogRequest<StaffAssignment>(path, { signal: abort.signal })
      .then(assignment => { if (!abort.signal.aborted) setSaved(assignment); })
      .catch(reason => { if (!abort.signal.aborted) setError(reason instanceof Error ? reason.message : 'Could not load assignment.'); })
      .finally(() => { if (!abort.signal.aborted) setLoading(false); });
    return () => abort.abort();
  }, [path, retry]);
  async function save(value: string) {
    if (!saved || saving.current) return;
    saving.current = true; setBusy(true); setMessage(''); setError('');
    try {
      const result = await catalogRequest<StaffAssignment>(path, { method: 'PATCH', data: { staff_id: value || null, revision: saved.revision } });
      notifyStaffAssignmentChanged();
      setSaved(result); setMessage('Saved');
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Assignment was not saved.'); }
    finally { saving.current = false; setBusy(false); }
  }
  const options = directory.people ?? [];
  const selected = saved?.selected ? options.find(person => person.id === saved.selected?.id)
    ?? (directory.people ? { ...saved.selected, eligible: false, issue: 'Assigned account is no longer eligible for this role' } : saved.selected) : null;
  const all = selected ? [selected, ...options.filter(person => person.id !== selected.id)] : options;
  const initialStaffLoading = directory.people === null && directory.loading;
  const disabled = loading || busy || !saved || saved.recordUnavailable || initialStaffLoading;
  const failure = error || directory.error;
  return <div className="w-full min-w-0 max-w-xs space-y-1 text-sm" aria-label={label}>
    {canEdit && !summary ? <div className="relative" aria-busy={initialStaffLoading}><SelectMenu ariaLabel={label} value={selected?.id ?? ''} onChange={value => void save(value)}
      onOpen={() => { void directory.refresh(); }}
      options={all.map(person => ({ value: person.id, label: person.name, description: person.email || 'No email',
        disabled: !person.eligible, meta: person.eligible ? undefined : 'Unavailable' }))}
      searchable clearable size="sm" menuMinWidth={320} placeholder="Unassigned" searchPlaceholder={kind === 'coach' ? 'Search Skills Coaches by name' : 'Search Tutor accounts by name'}
      emptyMessage={kind === 'coach' ? 'No matching Skills Coaches.' : 'No matching Tutor accounts.'} disabled={disabled}
      triggerClassName="!h-10 !rounded-lg !border-purple-200 !bg-white !text-sm" />
      {initialStaffLoading && <span role="status" className="pointer-events-none absolute right-8 top-3 text-primary-700">
        <LoaderCircle size={14} className="animate-spin" aria-hidden /><span className="sr-only">Loading staff options</span>
      </span>}</div>
      : <span className="font-medium">{loading ? 'Loading assignment…' : selected?.name ?? 'Unassigned'}</span>}
    {selected && <span className="block break-words text-xs text-foreground-600">{selected.email}</span>}
    {selected && !selected.eligible && <p role="status" className="text-xs text-amber-800">{selected.issue === 'Coach access required'
      ? 'Grant Coach access in Staff management. Assignment retained.'
      : `${selected.issue}. Assignment retained.`}</p>}
    {saved?.recordUnavailable && <p role="status" className="text-xs text-amber-800">Record archived or unavailable. Assignment retained.</p>}
    {saved?.legacyStaffId && <p className="text-xs text-foreground-600">Previous/source assignment retained separately.</p>}
    {busy && <p role="status" className="text-xs text-primary-700">Saving…</p>}
    {message && <p role="status" className="text-xs text-emerald-800">{message}</p>}
    {failure && <div className="text-xs text-red-800"><p role="alert">{failure}</p>
      <button type="button" className="mt-1 font-semibold underline" disabled={busy} onClick={() => { void directory.refresh(true); setRetry(v => v + 1); }}>Retry assignment</button></div>}
  </div>;
}
