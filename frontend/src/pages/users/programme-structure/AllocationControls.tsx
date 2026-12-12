import { useEffect, useRef, useState, type ReactNode } from 'react';
import { catalogRequest, programmePath, programmesPath, type Cohort, type Detail, type Group, type ProgrammeListRecord } from './catalogApi';

type Availability = { assigned: number | null; available: number | null; status: string; maximumCapacity: number;
  allocationPriority: number; acceptNewLearners: boolean; allocationEnabled: boolean };
type Report = { verified: boolean; verifiedAt: string | null; groups: {
  groupId: string; rosterKey: string; groupName: string; namedMembershipCount: number;
  verified: boolean; allocationEnabled: boolean;
  unresolvedLearnerIds: (number | null)[]; verifiedMembers: number[] | null; availability: Availability;
}[] };
type Allocation = { status: string; cohortId?: string | null; groupId?: string | null; reason?: string;
  curriculumChangeReview?: { status: string; changedFields: string[]; reason: string } | null;
  history: { event_type: string; actor: string; reason: string; before: { groupName?: string }; after: { groupName?: string }; created_at: string }[] };
const field = 'w-full rounded-lg border border-background-300 bg-white p-2 text-sm';
const button = 'rounded-lg bg-primary-700 px-3 py-2 text-sm font-semibold text-white disabled:opacity-50';
const panel = 'rounded-xl border border-background-200 bg-background-50 p-4 space-y-3';
const errorText = (error: unknown) => error instanceof Error ? error.message : 'The request failed.';

export function ReferenceCurriculumControls({ programmeId, cohort, groups, canEdit, onSaved }: {
  programmeId: string; cohort: Cohort; groups: Group[]; canEdit: boolean; onSaved: () => void;
}) {
  const [reference, setReference] = useState(cohort.reference_group ?? '');
  const [options, setOptions] = useState<{ referenceRequired: boolean; eligibleGroupIds: string[] }>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  useEffect(() => {
    setReference(cohort.reference_group ?? '');
    let active = true;
    catalogRequest<{ referenceRequired: boolean; eligibleGroupIds: string[] }>(
      `${programmePath(programmeId)}cohorts/${cohort.id}/intake/`,
    ).then(value => { if (active) setOptions(value); })
      .catch(error => { if (active) setMessage(errorText(error)); });
    return () => { active = false; };
  }, [programmeId, cohort.id, cohort.reference_group]);
  async function save() {
    setBusy(true); setMessage('');
    try {
      await catalogRequest(`${programmePath(programmeId)}cohorts/${cohort.id}/intake/`, {
        method: 'PATCH', data: { reference_group_id: reference || null },
      });
      setMessage('Reference curriculum saved.'); onSaved();
    } catch (error) { setMessage(errorText(error)); }
    finally { setBusy(false); }
  }
  if (!options?.referenceRequired) return null;
  return <section className={panel} aria-label="Reference curriculum settings">
    <h3 className="font-semibold">Reference curriculum needed</h3>
    <p className="text-sm text-foreground-600">Groups in this cohort have different pinned curricula. Choose which curriculum learners see before group assignment. This does not reserve a seat.</p>
    <label className="block max-w-md text-sm">Reference curriculum group<select className={field} value={reference} onChange={event => setReference(event.target.value)} disabled={!canEdit || busy}>
      <option value="">Select a group</option>{groups.filter(group => options.eligibleGroupIds.includes(group.id)).map(group => <option key={group.id} value={group.id}>{group.name}</option>)}
    </select></label>
    {canEdit && <button className={button} type="button" onClick={save} disabled={busy || !reference}>Save reference curriculum</button>}
    {message && <p role="status" className="text-sm">{message}</p>}
  </section>;
}

function groupNumber(name: string) {
  return Number(name.match(/^\s*(?:G|Group\s*)([1-9][0-9]*)\b/i)?.[1] ?? Number.MAX_SAFE_INTEGER);
}

function GroupCapacityRow({ programmeId, group, canEdit, preview, refreshKey, onSaved, onOpen, onVerify, renderSkillsCoach }: {
  programmeId: string; group: Group; canEdit: boolean; preview: boolean; refreshKey: number;
  onSaved: () => void; onOpen: () => void; onVerify: () => void;
  renderSkillsCoach?: (group: Group) => ReactNode;
}) {
  const [state, setState] = useState<Availability>();
  const [capacity, setCapacity] = useState(String(group.maximum_capacity ?? 20));
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const saving = useRef(false);
  const savedCapacity = useRef(String(group.maximum_capacity ?? 20));
  const path = `${programmePath(programmeId)}groups/${group.id}/allocation/`;
  useEffect(() => {
    if (preview) return;
    let active = true;
    catalogRequest<Availability>(path).then(value => {
      if (active) {
        setCapacity(current => current === savedCapacity.current ? String(value.maximumCapacity) : current);
        savedCapacity.current = String(value.maximumCapacity);
        setState(value);
      }
    }).catch(error => { if (active) setMessage(errorText(error)); });
    return () => { active = false; };
  }, [path, preview, refreshKey]);
  const verified = state?.available != null;
  const accepting = Boolean(state?.acceptNewLearners && state?.allocationEnabled);
  const capacityChanged = Boolean(state && capacity !== String(state.maximumCapacity));
  async function save(nextCapacity: number, nextAccept: boolean, commitCapacity = false) {
    if (saving.current) return;
    if (!Number.isInteger(nextCapacity) || nextCapacity < 1) {
      setMessage('Enter a positive whole number.'); return;
    }
    saving.current = true;
    setBusy(true); setMessage('');
    try {
      const value = await catalogRequest<Availability>(path, {
        method: 'PATCH', data: { maximum_capacity: nextCapacity, accept_new_learners: nextAccept },
      });
      savedCapacity.current = String(value.maximumCapacity);
      setState(value);
      if (commitCapacity) setCapacity(String(value.maximumCapacity));
      onSaved();
    } catch (error) { setMessage(errorText(error)); }
    finally { saving.current = false; setBusy(false); }
  }
  return <tr className="border-t border-background-200 align-middle">
    <td className="px-4 py-3"><button type="button" onClick={onOpen} className="font-semibold text-primary-700 hover:underline">{group.name}</button>
      {group.archived_at && <span className="ml-2 text-xs text-foreground-600">Archived</span>}
      {message && <p role="status" className="mt-1 max-w-48 text-xs text-red-700">{message}</p>}
    </td>
    <td className="whitespace-nowrap px-4 py-3"><span className={`rounded-full px-2 py-1 text-xs font-medium ${verified ? 'bg-emerald-100 text-emerald-800' : 'bg-amber-100 text-amber-800'}`}>
      {verified ? 'Verified' : 'Not verified'}</span></td>
    <td className="px-4 py-3"><div className="flex items-center gap-2"><input aria-label={`Maximum capacity for ${group.name}`} className="w-24 rounded-lg border border-background-300 bg-white px-2 py-1.5 tabular-nums"
      type="number" min={Math.max(1, state?.assigned ?? 1)} step="1" value={capacity}
      onChange={event => { setCapacity(event.target.value); setMessage(''); }}
      disabled={!canEdit || preview || busy || Boolean(group.archived_at)} />
      {capacityChanged && canEdit && !preview && !group.archived_at && <>
        <button type="button" className="text-sm font-semibold text-primary-700 hover:underline disabled:opacity-50"
          aria-label={`Save maximum capacity for ${group.name}`} disabled={busy}
          onClick={() => void save(Number(capacity), accepting, true)}>Save</button>
        <button type="button" className="text-sm text-foreground-600 hover:underline disabled:opacity-50"
          aria-label={`Cancel maximum capacity for ${group.name}`} disabled={busy}
          onClick={() => { setCapacity(String(state?.maximumCapacity ?? group.maximum_capacity ?? 20)); setMessage(''); }}>Cancel</button>
      </>}</div></td>
    <td className="whitespace-nowrap px-4 py-3 font-medium tabular-nums">{verified ? state?.assigned : 'Not verified'}</td>
    <td className="whitespace-nowrap px-4 py-3 font-semibold tabular-nums">{verified ? state?.available : 'Not verified'}</td>
    <td className="px-4 py-3"><label className="inline-flex items-center gap-2 whitespace-nowrap">
      <input aria-label={`Accept new learners for ${group.name}`} type="checkbox" className="h-4 w-4 accent-primary-700"
        checked={accepting} disabled={!canEdit || preview || busy || capacityChanged || !verified || Boolean(group.archived_at)}
        onChange={event => void save(state?.maximumCapacity ?? group.maximum_capacity ?? 20, event.target.checked)} />{accepting ? 'On' : 'Off'}
    </label></td>
    <td className="px-4 py-3">{renderSkillsCoach?.(group) ?? 'Unassigned'}</td>
    <td className="px-4 py-3">{!verified && canEdit && !preview && !group.archived_at
      ? <button type="button" className="text-sm font-semibold text-primary-700 hover:underline" onClick={onVerify}>Verify roster</button>
      : <button type="button" className="text-sm font-semibold text-primary-700 hover:underline" onClick={onOpen}>View group</button>}</td>
  </tr>;
}

export function GroupCapacityTable({ programmeId, cohortId, groups, canEdit, preview, onSaved, onOpenGroup, renderSkillsCoach }: {
  programmeId: string; cohortId: string; groups: Group[]; canEdit: boolean; preview: boolean;
  onSaved: () => void; onOpenGroup: (id: string) => void;
  renderSkillsCoach?: (group: Group) => ReactNode;
}) {
  const [verifyGroupId, setVerifyGroupId] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const ordered = [...groups].sort((left, right) => groupNumber(left.name) - groupNumber(right.name)
    || left.name.localeCompare(right.name, undefined, { numeric: true }) || left.id.localeCompare(right.id));
  return <div className="space-y-3">
    <div className="overflow-x-auto rounded-xl border border-background-200 bg-background-50">
      <table className="w-full min-w-[1100px] text-left text-sm">
        <thead className="bg-background-100 text-xs font-medium text-foreground-600"><tr>
          {['Group', 'Status', 'Maximum Capacity', 'Current Learners', 'Remaining Seats', 'Accept New Learners', 'Skills Coach', 'Actions'].map(label =>
            <th key={label} scope="col" className="whitespace-nowrap px-4 py-3 font-medium">{label}</th>)}
        </tr></thead>
        <tbody>{ordered.map(group => <GroupCapacityRow key={group.id} programmeId={programmeId} group={group}
          canEdit={canEdit} preview={preview} refreshKey={refreshKey} onSaved={onSaved}
          onOpen={() => onOpenGroup(group.id)} onVerify={() => setVerifyGroupId(group.id)} renderSkillsCoach={renderSkillsCoach} />)}</tbody>
      </table>
      {!ordered.length && <p className="p-4 text-sm text-foreground-600">No groups in this cohort. Add a group to schedule modules.</p>}
    </div>
    {verifyGroupId && <CohortMembershipControls programmeId={programmeId} cohortId={cohortId} groupId={verifyGroupId}
      canEdit={canEdit} onVerified={() => { setRefreshKey(value => value + 1); setVerifyGroupId(null); onSaved(); }}
      onClose={() => setVerifyGroupId(null)} />}
  </div>;
}

export function CohortMembershipControls({ programmeId, cohortId, groupId, canEdit, onVerified, onClose }: {
  programmeId: string; cohortId: string; groupId: string; canEdit: boolean;
  onVerified: () => void; onClose: () => void;
}) {
  const [report, setReport] = useState<Report>();
  const [members, setMembers] = useState<Record<string, string>>({});
  const [evidence, setEvidence] = useState('');
  const [selected, setSelected] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const path = `${programmePath(programmeId)}cohorts/${cohortId}/verify-memberships/`;
  useEffect(() => {
    if (!canEdit) return;
    let active = true;
    catalogRequest<Report>(path).then(value => {
      if (!active) return;
      setReport(value);
      setMembers(Object.fromEntries(value.groups.map(group => [group.rosterKey, (group.verifiedMembers ?? []).join(', ')])));
      setSelected(value.groups.find(group => group.groupId === groupId)?.rosterKey || '');
    }).catch(error => { if (active) setMessage(errorText(error)); });
    return () => { active = false; };
  }, [path, groupId, canEdit]);
  if (!canEdit) return null;
  async function verify() {
    setBusy(true); setMessage('');
    try {
      const roster = { [selected]: (members[selected] ?? '').split(',').map(value => value.trim()).filter(Boolean).map(Number) };
      const result = await catalogRequest<{ verified: boolean; unresolved: { learnerId: number | null; reason: string }[] }>(path, {
        method: 'POST', data: { members_by_group: roster, evidence },
      });
      if (result.verified) onVerified();
      else setMessage(`Unresolved placements: ${result.unresolved.map(item => `${item.learnerId ?? 'Unlinked profile'} (${item.reason})`).join(', ')}`);
    } catch (error) { setMessage(errorText(error)); }
    finally { setBusy(false); }
  }
  const current = report?.groups.find(group => group.rosterKey === selected);
  return <section className={panel} aria-label="Group occupancy verification">
    <h3 className="font-semibold">Group occupancy verification</h3>
    <p className="text-sm">Verify only groups intended for future enrolments. Existing assignments remain unchanged. A genuinely empty group may use an empty roster.</p>
    <div className="flex items-center justify-between gap-3"><p className="text-sm font-semibold">{current?.groupName ?? 'Loading group'}</p>
      <button type="button" className="text-sm text-primary-700 hover:underline" onClick={onClose}>Close</button></div>
    {current && <label className="block text-sm">Verified existing learner IDs
      <input className={field} value={members[selected] ?? ''} onChange={event => setMembers(values => ({ ...values, [selected]: event.target.value }))}
        placeholder="Leave blank only if this group is genuinely empty" />
      <span className="block text-xs text-foreground-600">{current.namedMembershipCount} existing profile or account candidates · {current.unresolvedLearnerIds.length} unresolved · stable key: {current.rosterKey}</span>
      {!!current.unresolvedLearnerIds.length && <span className="block text-xs text-foreground-600">Candidates to check: {current.unresolvedLearnerIds.map(id => id ?? 'Unlinked profile').join(', ')}</span>}
    </label>}
    <label className="block text-sm">Verification evidence<textarea className={field} value={evidence} onChange={event => setEvidence(event.target.value)} rows={2} /></label>
    <button className={button} type="button" onClick={verify} disabled={busy || !report || !selected || !evidence.trim()}>Verify selected group</button>
    {message && <p role="status" className="text-sm">{message}</p>}
  </section>;
}

export function LearnerAllocationControls({ learnerId, programmeName, cohortName, onChanged }: {
  learnerId: string; programmeName: string; cohortName: string; onChanged: () => void;
}) {
  const [allocation, setAllocation] = useState<Allocation>();
  const [detail, setDetail] = useState<Detail>();
  const [cohortId, setCohortId] = useState('');
  const [groupId, setGroupId] = useState('');
  const [reason, setReason] = useState('');
  const [availability, setAvailability] = useState<Record<string, Availability>>({});
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const path = `learners/${learnerId}/allocation/`;
  useEffect(() => {
    let active = true;
    Promise.all([catalogRequest<Allocation>(path), catalogRequest<{ programmes: ProgrammeListRecord[] }>(programmesPath)])
      .then(async ([record, listing]) => {
        if (!active) return;
        setAllocation(record);
        const programmes = listing.programmes.filter(item => item.name === programmeName);
        if (programmes.length !== 1) return;
        const next = await catalogRequest<Detail>(programmePath(programmes[0].id));
        if (active) {
          setDetail(next);
          setCohortId(next.cohorts.some(item => item.id === record.cohortId) ? record.cohortId ?? '' :
            next.cohorts.find(item => item.name === cohortName)?.id ?? '');
          setGroupId(next.groups.some(item => item.id === record.groupId) ? record.groupId ?? '' : '');
        }
      }).catch(error => { if (active) setMessage(errorText(error)); });
    return () => { active = false; };
  }, [path, programmeName, cohortName]);
  useEffect(() => {
    if (!detail || !cohortId) return;
    let active = true;
    Promise.all(detail.groups.filter(group => group.cohort_id === cohortId && !group.archived_at).map(async group =>
      [group.id, await catalogRequest<Availability>(`${programmePath(detail.programme.id)}groups/${group.id}/allocation/`)] as const))
      .then(rows => { if (active) setAvailability(Object.fromEntries(rows)); })
      .catch(error => { if (active) setMessage(errorText(error)); });
    return () => { active = false; };
  }, [detail, cohortId]);
  async function save(withdraw = false) {
    setBusy(true); setMessage('');
    try {
      const next = await catalogRequest<Allocation>(withdraw ? `${path}withdraw/` : path, {
        method: 'POST', data: withdraw ? { reason } : { cohort_id: cohortId, group_id: groupId || null, reason },
      });
      setAllocation(next); setGroupId(next.groupId ?? ''); setReason(''); setMessage(withdraw ? 'Learner withdrawn and seat released.' : 'Placement updated. Review dependent documents and assessments.');
      onChanged();
    } catch (error) { setMessage(errorText(error)); }
    finally { setBusy(false); }
  }
  return <section className={panel} aria-label="Learner allocation">
    <h3 className="font-semibold">Cohort and group allocation</h3>
    <p className="text-sm">Status: <strong>{allocation?.status?.replaceAll('_', ' ') ?? 'Loading'}</strong>{allocation?.reason ? ` · ${allocation.reason}` : ''}</p>
    {allocation?.curriculumChangeReview?.status === 'review_required' && <p className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm" role="status">
      Curriculum or programme dates changed. Review Skills Radar, Your Modules, RPL and Training Plans. Existing answers and signed documents were retained.
    </p>}
    {detail && <div className="grid gap-3 sm:grid-cols-2">
      <label className="text-sm">Cohort<select className={field} value={cohortId} onChange={event => { setCohortId(event.target.value); setGroupId(''); }}>
        <option value="">Select cohort</option>{detail.cohorts.filter(item => !item.archived_at).map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
      <label className="text-sm">Group<select className={field} value={groupId} onChange={event => setGroupId(event.target.value)}>
        <option value="">Awaiting Group Assignment</option>{detail.groups.filter(item => item.cohort_id === cohortId && !item.archived_at).map(item =>
          <option key={item.id} value={item.id}>{item.name} · {availability[item.id]?.available ?? 'Unverified'} seats · {availability[item.id]?.status ?? 'Checking'}</option>)}
      </select></label>
    </div>}
    <label className="block text-sm">Reason for change<textarea className={field} rows={2} value={reason} onChange={event => setReason(event.target.value)} /></label>
    <div className="flex flex-wrap gap-2">
      <button className={button} type="button" disabled={busy || !reason.trim() || !cohortId || !detail} onClick={() => save(false)}>Save placement</button>
      {allocation?.status === 'assigned' && <button className="rounded-lg border border-red-300 px-3 py-2 text-sm text-red-800" type="button" disabled={busy || !reason.trim()} onClick={() => save(true)}>Withdraw and release seat</button>}
    </div>
    {message && <p role="status" className="text-sm">{message}</p>}
    {!!allocation?.history?.length && <details><summary className="cursor-pointer text-sm font-medium">Assignment history</summary>
      <ul className="mt-2 space-y-1 text-sm">{allocation.history.map((event, index) => <li key={`${event.created_at}-${index}`}>
        {new Date(event.created_at).toLocaleString('en-GB')} · {event.event_type.replaceAll('_', ' ')} · {event.before.groupName ?? 'No group'} → {event.after.groupName ?? 'No group'} · {event.reason || event.actor}
      </li>)}</ul></details>}
  </section>;
}
