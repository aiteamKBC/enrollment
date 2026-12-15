import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { type IlrReferenceContext } from '@/features/ilr-reference';
import { btnPrimary, btnSecondary } from '@/pages/users/components/ui';
import { changesBetween, RecordDialog, recordDialogTitle, recordFields, type CorrectionChange, type Row } from './ReportingCorrectionEditor';
import { ReportingAimEditDialog, type NewEpisode } from './ReportingAimEditDialog';
import { ReportingIdentityDialog, type IdentityChanges } from './ReportingIdentityDialog';
import { fetchReportingSources, openReportingCorrection, reconcileReportingSources,
  saveReportingCorrection, sealReportingCorrection, saveReportingBatchDecision,
  saveReportingUlnSource, type ReportingProfile, type SourcePreview } from './reportingAdminApi';
import { saveAdminIdentity, addLearnerComponent, saveLearnerAim, removeLearnerComponent, mutateAimChild,
  type LearnerEpisode, type LearnerAdminPreview, type AimChildKind } from './api';
import { saveIdentityVerification } from './reportingAdminApi';

const input = 'w-full rounded-xl border border-foreground-200 bg-background-50 px-3 py-2 text-[13px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-500';
const label = 'block text-[12px] font-medium text-foreground-800';
const rows = (value: unknown): Row[] => Array.isArray(value) ? value as Row[] : [];
const text = (value: unknown) => value == null ? '' : String(value);
const display = (name: string) => name.replaceAll('_', ' ').replace(/\b\w/g, char => char.toUpperCase());
type Located = { episode: Row; aim: Row };
type RecordTarget = { group: string; row: Row | null; episodeId: string | null; aimId: string | null;
  initialType?: string; remove?: boolean; evidenceOnly?: boolean };
type Pending = { id: string; revision: number; snapshot: Row; before: Row };
const routineReasonPrefix = 'Routine ILR record:';

function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const element = ref.current; element?.showModal(); return () => { if (element?.open) element.close(); }; }, []);
  return <dialog ref={ref} aria-label={title} onCancel={onClose}
    className="w-[min(94vw,44rem)] max-h-[90vh] rounded-2xl border border-foreground-200 bg-background-50 p-0 shadow-2xl backdrop:bg-foreground-900/40">
    <div className="max-h-[90vh] overflow-y-auto p-5 sm:p-6">{children}</div>
  </dialog>;
}

export function ReportingContextEditor({ target, profile, entry, adminPreview, learnerId, year, onReload, onClose }: {
  target: string; profile: ReportingProfile | null; entry?: LearnerEpisode; adminPreview?: LearnerAdminPreview | null; learnerId: string; year: string;
  onReload: () => Promise<void>; onClose: () => void;
}) {
  const snapshot: Row = entry ? { learner: adminPreview?.learner_fields || {}, episodes: [{
    ...entry, episode_id: entry.id, fields: { learning_start_date: entry.learning_start_date },
    aims: entry.aims.map(aim => ({ ...aim, logical_aim_id: aim.id, parent_id: aim.parent_aim_id })),
  }] } : (profile?.open_draft?.snapshot || profile?.effective_snapshot || {});
  const episodes = rows(snapshot.episodes);
  const located = episodes.flatMap(episode => rows(episode.aims).map(aim => ({ episode, aim })));
  const findAim = (id: string): Located | undefined => located.find(item => item.aim.logical_aim_id === id);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState(target === 'review' ? profile?.open_draft?.reason || '' : '');
  const [routineRecordReview, setRoutineRecordReview] = useState(target === 'review'
    && Boolean(profile?.open_draft?.reason?.startsWith(routineReasonPrefix)));
  const [contextualEvidence, setContextualEvidence] = useState('');
  const [stage, setStage] = useState<'edit' | 'review'>(target === 'review' ? 'review' : 'edit');
  const [pending, setPending] = useState<Pending | null>(() => target === 'review' && profile?.open_draft
    ? { id: profile?.open_draft.id, revision: profile?.open_draft.revision,
      snapshot: profile?.open_draft.snapshot as Row, before: profile?.open_draft.before_snapshot as Row } : null);
  const [preview, setPreview] = useState<SourcePreview | null>(null);
  const [decisions, setDecisions] = useState<Record<string, string>>({});
  const [confirmed, setConfirmed] = useState(false);
  const [recordChoice, setRecordChoice] = useState<RecordTarget | null>(null);

  const parts = target.split(':');
  const aimTarget = parts[0] === 'group' || parts[0] === 'aim-remove' ? findAim(parts[1])
    : parts[0] === 'record' ? undefined : findAim(target);
  const defaultRecord = (() => {
    if (parts[0] === 'group' && aimTarget) {
      const group = ['act_records', 'learning_support', 'delivery_monitoring'].includes(parts[2]) ? 'fam_records' : parts[2];
      const initialType = parts[2] === 'act_records' ? 'ACT' : parts[2] === 'learning_support' ? 'LSF' : parts[2] === 'delivery_monitoring' ? 'LDM' : undefined;
      return { group, row: null, episodeId: text(aimTarget.episode.episode_id),
        aimId: text(aimTarget.aim.logical_aim_id), initialType };
    }
    if (parts[0] === 'record' || parts[0] === 'record-evidence') {
      for (const { episode, aim } of located) {
        for (const group of ['financial_records', 'hours_records', 'fam_records', 'provider_monitoring_records']) {
          const row = rows(aim[group]).find(item => text(item.id) === parts[1]);
          if (row) return { group, row, episodeId: text(episode.episode_id),
            aimId: text(aim.logical_aim_id), remove: parts[2] === 'remove', evidenceOnly: parts[0] === 'record-evidence' };
        }
      }
    }
    return null;
  })();
  const activeRecord = recordChoice || defaultRecord;
  const activeAim = aimTarget?.aim;
  const contextFor = (aim: Row): IlrReferenceContext => ({ year, start_date: text(aim.start_date) || (entry ? year.slice(0, 4) + '-08-01' : ''),
    funding_model: text(aim.funding_model), programme_type: text(aim.programme_type),
    aim_type: text(aim.aim_type), completion_status: text(aim.completion_status),
    standard_code: text(aim.standard_code), english_maths_component: Boolean(aim.english_maths_component) });
  const recordContext = activeRecord?.aimId ? contextFor(findAim(activeRecord.aimId)?.aim || {}) : undefined;

  useEffect(() => {
    if (target !== 'review' || !pending) return;
    const id = pending.id;
    fetchReportingSources(learnerId, year, id).then(result => {
      setPreview(result); setDecisions(Object.fromEntries(result.proposals.map(item => [item.field, 'keep_correction'])));
    }).catch(value => setError(value instanceof Error ? value.message : 'Could not compare current sources.'));
  // The review target is mounted for one draft; later edits use a fresh dialog.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function stageChange(change: CorrectionChange, changeReason: string, routine = false) {
    if (!changeReason.trim()) throw new Error('Record a reason and supporting evidence.');
    setBusy(true); setError('');
    try {
      if (entry) {
        const aim = entry.aims.find(row => row.id === change.aim_id);
        if (!aim) throw new Error('Reload the learner before editing this aim.');
        if (change.kind === 'aim_fields') {
          await saveLearnerAim(learnerId, entry.id, aim, (change.value as { fields: Row }).fields, changeReason);
        } else if (change.kind === 'aim_remove') {
          await removeLearnerComponent(learnerId, entry.id, aim, changeReason);
        } else {
          const groups: Record<string, AimChildKind> = { financial_records: 'financial', hours_records: 'hours',
            fam_records: 'fam', provider_monitoring_records: 'provider_monitoring' };
          const fields = Object.fromEntries(Object.entries((change.value || {}) as Row).filter(([field]) => field !== 'source'));
          await mutateAimChild(learnerId, aim, groups[change.field], change.kind === 'child_remove' ? 'delete'
            : change.record_id ? 'edit' : 'add', fields, changeReason, change.record_id || undefined);
        }
        await onReload(); onClose(); return;
      }
      if (!profile) return;
      const draft = profile.open_draft || await openReportingCorrection(learnerId, year, profile, changeReason);
      const draftId = 'draft_id' in draft ? draft.draft_id : draft.id;
      const revision = draft.revision;
      const before = (profile?.open_draft?.before_snapshot || profile.effective_snapshot || draft.snapshot || {}) as Row;
      const saved = await saveReportingCorrection(learnerId, year, draftId, revision, change, changeReason);
      setPending({ id: draftId, revision: saved.revision, snapshot: saved.snapshot as Row, before });
      setReason(changeReason);
      setRoutineRecordReview(routine && !profile?.open_draft);
      setRecordChoice(null);
      setConfirmed(false);
      setStage('review');
      await onReload();
      const compared = await fetchReportingSources(learnerId, year, draftId);
      setPreview(compared);
      setDecisions(Object.fromEntries(compared.proposals.map(item => [item.field, 'keep_correction'])));
    } catch (value) {
      await onReload();
      const message = value instanceof Error ? value.message : 'Correction could not be saved.';
      setError(message);
      throw value;
    } finally { setBusy(false); }
  }

  async function stageAimAdd(fields: Record<string, string>, changeReason: string, selectedId: string,
    newEpisode?: NewEpisode, continuingIds: string[] = []) {
    if (!changeReason.trim()) throw new Error('Record a reason and supporting evidence.');
    setBusy(true); setError('');
    try {
      if (entry) {
        const { funding_model, programme_type, standard_code, ...values } = fields;
        await addLearnerComponent(learnerId, entry.id, values, changeReason);
        await onReload(); onClose(); return;
      }
      if (!profile) return;
      const draft = profile.open_draft || await openReportingCorrection(learnerId, year, profile, changeReason);
      const draftId = 'draft_id' in draft ? draft.draft_id : draft.id;
      let revision = draft.revision;
      let currentSnapshot = draft.snapshot as Row;
      const before = (profile?.open_draft?.before_snapshot || profile.effective_snapshot || currentSnapshot) as Row;
      let destinationId = selectedId;
      if (newEpisode) {
        const created = await saveReportingCorrection(learnerId, year, draftId, revision, {
          kind: 'episode_add', episode_id: null, aim_id: null, record_id: null,
          field: 'episodes', value: newEpisode,
        }, changeReason);
        revision = created.revision; currentSnapshot = created.snapshot as Row;
        destinationId = text(rows(currentSnapshot.episodes).at(-1)?.episode_id);
      }
      const selected = rows(currentSnapshot.episodes).find(row => text(row.episode_id) === destinationId);
      const programme = rows(selected?.aims).find(row => row.aim_type === '1');
      if (!selected || (fields.aim_type === '3' && !programme))
        throw new Error('Choose an episode with a programme aim before adding a component.');
      const optional = ['delivery_postcode', 'assessment_organisation', 'original_start_date',
        'completion_status', 'actual_end_date', 'outcome', 'outcome_grade', 'withdrawal_reason',
        'achievement_date'];
      const value = {
        aim_type: fields.aim_type, learn_aim_ref: fields.aim_type === '1' ? 'ZPROG001' : fields.learn_aim_ref,
        parent_id: fields.aim_type === '3' ? text(programme?.logical_aim_id) : null,
        start_date: fields.start_date, planned_end_date: fields.planned_end_date,
        funding_model: fields.funding_model, programme_type: fields.programme_type,
        standard_code: fields.standard_code,
        ...Object.fromEntries(optional.filter(key => fields[key]).map(key => [key, fields[key]])),
      };
      const saved = await saveReportingCorrection(learnerId, year, draftId, revision, {
        kind: 'aim_add', episode_id: destinationId, aim_id: null, record_id: null,
        field: 'aims', value,
      }, changeReason);
      revision = saved.revision; currentSnapshot = saved.snapshot as Row;
      if (selected.transfer_of_id) {
        const prior = Array.isArray(selected.continuing_component_ids)
          ? selected.continuing_component_ids as string[] : [];
        if (JSON.stringify(prior) !== JSON.stringify(continuingIds)) {
          const linked = await saveReportingCorrection(learnerId, year, draftId, revision, {
            kind: 'episode_continuing', episode_id: destinationId, aim_id: null, record_id: null,
            field: 'continuing_component_ids', value: continuingIds,
          }, changeReason);
          revision = linked.revision; currentSnapshot = linked.snapshot as Row;
        }
      }
      setPending({ id: draftId, revision, snapshot: currentSnapshot, before });
      setReason(changeReason); setStage('review');
      await onReload();
      const compared = await fetchReportingSources(learnerId, year, draftId);
      setPreview(compared);
      setDecisions(Object.fromEntries(compared.proposals.map(item => [item.field, 'keep_correction'])));
    } catch (value) {
      await onReload();
      setError(value instanceof Error ? value.message : 'Aim could not be added.');
      throw value;
    } finally { setBusy(false); }
  }

  async function prepareSourceReview(reviewReason: string) {
    if (!reviewReason.trim()) return;
    setBusy(true); setError('');
    try {
      if (!profile) return;
      const draft = profile.open_draft || await openReportingCorrection(learnerId, year, profile, reviewReason);
      const draftId = 'draft_id' in draft ? draft.draft_id : draft.id;
      setPending({ id: draftId, revision: draft.revision, snapshot: draft.snapshot as Row,
        before: (profile?.open_draft?.before_snapshot || profile.effective_snapshot || draft.snapshot) as Row });
      setStage('review');
      await onReload();
      const compared = await fetchReportingSources(learnerId, year, draftId);
      setPreview(compared);
      setDecisions(Object.fromEntries(compared.proposals.map(item => [item.field, 'keep_correction'])));
    } catch (value) {
      setError(value instanceof Error ? value.message : 'Source comparison could not be prepared.');
      await onReload();
    } finally { setBusy(false); }
  }

  async function seal(event: FormEvent) {
    event.preventDefault();
    if (!profile || !pending || !preview || !confirmed || !reason.trim()) return;
    setBusy(true); setError('');
    try {
      const reconciled = await reconcileReportingSources(learnerId, year, pending.id, pending.revision,
        preview, decisions, reason);
      setPending({ ...pending, revision: reconciled.revision, snapshot: reconciled.snapshot as Row });
      await sealReportingCorrection(learnerId, year, { ...profile, source_digest: preview.source_digest },
        pending.id, reconciled.revision, reason);
      await onReload(); onClose();
    } catch (value) {
      setError(value instanceof Error ? value.message : 'Could not save this reporting revision.');
      await onReload();
    } finally { setBusy(false); }
  }

  if (stage === 'review' && !recordChoice) return <Dialog title="Review and save reporting revision" onClose={onClose}>
    <h3 className="font-heading text-[17px] font-semibold">Review and save reporting revision</h3>
    <p className="mt-1 text-[12px] text-foreground-600">The existing sealed revision remains unchanged until this complete learner revision is reviewed and saved.</p>
    {pending ? <form onSubmit={event => void seal(event)} className="mt-4 space-y-4">
      <div className="max-h-40 overflow-y-auto rounded-lg border border-foreground-200 p-3 text-[12px]">
        {changesBetween(pending.before, pending.snapshot).length ? changesBetween(pending.before, pending.snapshot).map((item, index) =>
          <p key={`${item.path}:${index}`} className="border-b border-foreground-100 py-1"><strong>{item.path}:</strong> {item.before} → {item.after}</p>)
          : <p>No draft changes recorded.</p>}
      </div>
      {!profile?.candidate && <button type="button" className={btnSecondary} disabled={busy}
        onClick={() => setRecordChoice({ group: 'prior_attainment_records',
          row: rows(pending.snapshot.prior_attainment_records)[0] || null, episodeId: null, aimId: null })}>
        {rows(pending.snapshot.prior_attainment_records).length ? 'Edit' : 'Add'} evidenced prior attainment
      </button>}
      {preview ? <div className="space-y-2"><h4 className="text-[13px] font-semibold">Current source comparison</h4>
        {preview.proposals.map(item => <div key={item.field} className="rounded-lg border border-foreground-100 p-2 text-[12px]">
          <strong>{display(item.field)}</strong> · {item.changed ? 'Changed since this revision' : 'Matches the reviewed source'}
          {item.changed && <><p className="mt-1 break-all">Recorded: {JSON.stringify(item.current)}</p>
            <p className="break-all">Current source: {JSON.stringify(item.source)}</p>
            <label className={`${label} mt-2`}>Decision<select className={`${input} mt-1`} value={decisions[item.field] || 'keep_correction'}
              onChange={event => setDecisions(current => ({ ...current, [item.field]: event.target.value }))}>
              <option value="keep_correction">Keep reviewed correction</option><option value="accept_source">Adopt current source</option>
            </select></label></>}</div>)}</div> : <button type="button" className={btnSecondary} disabled={busy}
          onClick={() => void fetchReportingSources(learnerId, year, pending.id).then(result => {
            setPreview(result); setDecisions(Object.fromEntries(result.proposals.map(item => [item.field, 'keep_correction'])));
            setError('');
          }).catch(value => setError(value instanceof Error ? value.message : 'Source review unavailable.'))}>Compare current sources</button>}
      {!routineRecordReview && <label className={label}>Reason and supporting evidence<textarea required className={`${input} mt-1`} rows={2}
        value={reason} onChange={event => setReason(event.target.value)} /></label>}
      <label className="flex items-start gap-2 text-[12px]"><input type="checkbox" className="mt-0.5 accent-primary-600" checked={confirmed}
        onChange={event => setConfirmed(event.target.checked)} />I reviewed all changes and the current source comparison.</label>
      {error && <p role="alert" className="text-[12px] text-red-700">{error}</p>}
      <div className="flex justify-end gap-2"><button type="button" className={btnSecondary} onClick={onClose}>Save draft for later</button>
        <button className={btnPrimary} disabled={busy || !preview || !confirmed || !reason.trim()}>Save reporting revision</button></div>
    </form> : <p className="mt-3 text-[12px]">No correction draft is open.</p>}
  </Dialog>;

  if (activeRecord?.evidenceOnly && activeRecord.row) return <Dialog title="Record source evidence" onClose={onClose}>
    <form onSubmit={event => { event.preventDefault(); void stageChange({
      kind: 'child_upsert', episode_id: activeRecord.episodeId, aim_id: activeRecord.aimId,
      record_id: text(activeRecord.row?.id), field: activeRecord.group,
      value: { ...Object.fromEntries(recordFields[activeRecord.group].map(field => [field, activeRecord.row?.[field] ?? ''])),
        evidence: contextualEvidence.trim() },
    }, reason).catch(() => {}); }} className="space-y-4">
      <h3 className="font-heading text-[17px] font-semibold">Record source evidence</h3>
      <p className="text-[12px]">Validation found that this value needs a supporting source reference. The existing ILR fields stay unchanged.</p>
      <label className={label}>Source evidence or document reference<textarea required className={`${input} mt-1`} rows={2}
        value={contextualEvidence} onChange={event => setContextualEvidence(event.target.value)} /></label>
      <label className={label}>Reason for evidence correction<textarea required className={`${input} mt-1`} rows={2}
        value={reason} onChange={event => setReason(event.target.value)} /></label>
      {error && <p role="alert" className="text-red-700">{error}</p>}
      <div className="flex justify-end gap-2"><button type="button" className={btnSecondary} onClick={onClose}>Cancel</button>
        <button className={btnPrimary} disabled={busy || !contextualEvidence.trim() || !reason.trim()}>Save evidence</button></div>
    </form>
  </Dialog>;

  if (activeRecord && !activeRecord.remove) return <RecordDialog administrative={Boolean(entry)} key={`${activeRecord.group}:${text(activeRecord.row?.id)}:${activeRecord.initialType || ''}`}
    group={activeRecord.group} row={activeRecord.row} context={recordContext} initialType={activeRecord.initialType}
    reportedFinancial={activeRecord.group === 'financial_records' && Boolean(activeRecord.aimId &&
      (findAim(activeRecord.aimId)?.aim.previously_reported || findAim(activeRecord.aimId)?.aim.reported_at))}
    requireReason onClose={onClose} onSaved={() => {}} onSave={async (values, editReason) => {
      const routine = activeRecord.group === 'financial_records' || activeRecord.group === 'hours_records'
        || (activeRecord.group === 'fam_records' && (activeRecord.initialType || text(activeRecord.row?.type)) === 'ACT');
      const changeReason = routine && !editReason.trim() ? `${routineReasonPrefix} ${activeRecord.row ? 'updated' : 'added'} ${recordDialogTitle(activeRecord.group,
        text(values.type))} ${text(values.type)}${text(values.code) ? ` ${text(values.code)}` : ''}` : editReason;
      await stageChange({ kind: activeRecord.aimId ? 'child_upsert' : 'learner_upsert',
        episode_id: activeRecord.episodeId, aim_id: activeRecord.aimId,
        record_id: activeRecord.row ? text(activeRecord.row.id) : null, field: activeRecord.group, value: values }, changeReason,
        routine && !editReason.trim());
    }} />;

  if (activeRecord?.remove) return <Dialog title="Remove reporting record" onClose={onClose}>
    <form onSubmit={event => { event.preventDefault(); void stageChange({ kind: activeRecord.aimId ? 'child_remove' : 'learner_remove',
      episode_id: activeRecord.episodeId, aim_id: activeRecord.aimId, record_id: text(activeRecord.row?.id),
      field: activeRecord.group, value: null }, reason).catch(() => {}); }} className="space-y-4">
      <h3 className="font-heading text-[17px] font-semibold">Remove {recordDialogTitle(activeRecord.group, text(activeRecord.row?.type))}</h3>
      <p className="text-[12px]">{entry ? 'Remove this ILR record?' : 'This creates a reviewed correction. Sealed historical records remain immutable.'}</p>
      <label className={label}>Reason and supporting evidence<textarea required className={`${input} mt-1`} rows={2}
        value={reason} onChange={event => setReason(event.target.value)} /></label>
      {error && <p role="alert" className="text-red-700">{error}</p>}
      <div className="flex justify-end gap-2"><button type="button" className={btnSecondary} onClick={onClose}>Cancel</button>
        <button className={btnPrimary} disabled={busy || !reason.trim()}>{entry ? 'Remove' : 'Continue to review'}</button></div>
    </form>
  </Dialog>;

  if (parts[0] === 'aim-remove' && activeAim) {
    const dependents = located.filter(item => item.aim.parent_id === activeAim.logical_aim_id);
    const linked = episodes.some(episode => Array.isArray(episode.continuing_component_ids)
      && episode.continuing_component_ids.includes(activeAim.logical_aim_id));
    const reported = Boolean(activeAim.previously_reported || activeAim.reported_at);
    return <Dialog title="Remove learning aim" onClose={onClose}>
      <form onSubmit={event => { event.preventDefault(); void stageChange({ kind: 'aim_remove',
        episode_id: text(aimTarget?.episode.episode_id), aim_id: text(activeAim.logical_aim_id),
        record_id: null, field: 'aims', value: null }, reason).catch(() => {}); }} className="space-y-4">
        <h3 className="font-heading text-[17px] font-semibold">Remove {activeAim.aim_type === '1' ? 'Programme' : 'Component'} Aim — {text(activeAim.learn_aim_ref)}</h3>
        <p className="text-[12px]">{entry ? 'This removes the aim and its unconfirmed records.' : 'This removes the aim only from a new reviewed reporting revision. Earlier revisions, audit history and stored XML remain unchanged.'}</p>
        {reported && <p role="status" className="text-[12px] text-amber-800">This aim has been previously reported and must remain in the year-to-date return. Use Edit to record the applicable withdrawal or correction.</p>}
        {dependents.length > 0 && <p role="status" className="text-[12px] text-amber-800">Remove its {dependents.length} dependent component aim{dependents.length === 1 ? '' : 's'} first.</p>}
        {linked && <p role="status" className="text-[12px] text-amber-800">This aim is linked to a transfer episode and cannot be removed.</p>}
        <label className={label}>Reason and supporting evidence<textarea required className={`${input} mt-1`} rows={2}
          value={reason} onChange={event => setReason(event.target.value)} /></label>
        {error && <p role="alert" className="text-[12px] text-red-700">{error}</p>}
        <div className="flex justify-end gap-2"><button type="button" className={btnSecondary} onClick={onClose}>Cancel</button>
          <button className={btnPrimary} disabled={busy || !reason.trim() || reported || dependents.length > 0 || linked}>{entry ? 'Remove' : 'Continue to review'}</button></div>
      </form>
    </Dialog>;
  }

  if (activeAim) return <ReportingAimEditDialog administrative={Boolean(entry)} aim={activeAim} episodeAims={rows(aimTarget?.episode.aims)}
    year={year} partnerUkprn={profile?.pm_ukprn}
    onEditFam={(type, row) => setRecordChoice({ group: 'fam_records', row,
      episodeId: text(aimTarget?.episode.episode_id), aimId: text(activeAim.logical_aim_id), initialType: type })}
    busy={busy} error={error} onClose={onClose} onSave={async (fields, editReason, administrativeError) => {
      await stageChange({ kind: 'aim_fields', episode_id: text(aimTarget?.episode.episode_id),
        aim_id: text(activeAim.logical_aim_id), record_id: null, field: 'all_aim_fields',
        value: { fields, basis: administrativeError ? 'administrative_error' : null } }, editReason);
    }} />;

  if (target === 'aims') return <ReportingAimEditDialog administrative={Boolean(entry)} aim={{}} year={year}
    creation={{ episodes, learner: (snapshot.learner || {}) as Row, onAdd: stageAimAdd }}
    busy={busy} error={error} onClose={onClose} partnerUkprn={profile?.pm_ukprn} />;

  if (target === 'learner') {
    const learner = (snapshot.learner || {}) as Row;
    const postcodeAims = located.filter(item => item.aim.delivery_postcode !== undefined);
    const currentPostcodes = [...new Set(postcodeAims.map(item => text(item.aim.delivery_postcode).trim().toUpperCase()))];
    const postcode = currentPostcodes[0] || '';
    async function saveIdentity(changes: IdentityChanges) {
      const newPostcode = changes.postcode !== postcode;
      const newUln = changes.uln !== text(learner.uln);
      if (newPostcode && currentPostcodes.length > 1) {
        setError('The aims have different delivery postcodes. Edit each aim separately to preserve its reporting location.');
        return;
      }
      if (entry) {
        setBusy(true); setError('');
        try {
          await saveAdminIdentity(learnerId, entry, { reason: changes.reason,
            ...(newUln ? { uln: changes.uln, expected_uln: text(learner.uln) } : {}),
            ...(newPostcode ? { postcode: changes.postcode } : {}),
            ...(changes.verificationChanged ? { verification: changes.verification } : {}) });
          await onReload(); onClose();
        } catch (e) { setError(e instanceof Error ? e.message : 'Could not save learner identity.'); }
        finally { setBusy(false); }
        return;
      }
      if (!profile) return;
      if ((newPostcode || newUln) && changes.inclusionChanged) {
        setError('Save the batch decision separately from source or reporting corrections so each audit action can be reviewed.');
        return;
      }
      if (changes.verificationChanged && (newPostcode || newUln || changes.inclusionChanged)) {
        setError('Save the ID verification decision separately so its audit history remains clear.');
        return;
      }
      setBusy(true); setError('');
      let sourceUpdated = false;
      try {
        if (changes.verificationChanged) {
          await saveIdentityVerification(learnerId, year, changes.verification, changes.reason);
          await onReload(); onClose();
          return;
        }
        if (changes.batchDecision) {
          await saveReportingBatchDecision(learnerId, year, changes.batchDecision, changes.reason);
        }
        if (newUln) {
          await saveReportingUlnSource(learnerId, text(learner.uln), changes.uln);
          sourceUpdated = true;
        }
        if (newPostcode) {
          const draft = profile?.open_draft || await openReportingCorrection(learnerId, year, profile, changes.reason);
          const draftId = 'draft_id' in draft ? draft.draft_id : draft.id;
          let revision = draft.revision;
          let savedSnapshot = draft.snapshot as Row;
          for (const { episode, aim } of postcodeAims) {
            const saved = await saveReportingCorrection(learnerId, year, draftId, revision, {
              kind: 'aim_fields', episode_id: text(episode.episode_id), aim_id: text(aim.logical_aim_id),
              record_id: null, field: 'all_aim_fields',
              value: { fields: { delivery_postcode: changes.postcode }, basis: null },
            }, changes.reason);
            revision = saved.revision;
            savedSnapshot = saved.snapshot as Row;
          }
          setPending({ id: draftId, revision, snapshot: savedSnapshot,
            before: (profile?.open_draft?.before_snapshot || profile.effective_snapshot || draft.snapshot) as Row });
          setReason(changes.reason); setStage('review');
          const compared = await fetchReportingSources(learnerId, year, draftId);
          setPreview(compared);
          setDecisions(Object.fromEntries(compared.proposals.map(item => [item.field, 'keep_correction'])));
        } else if (newUln) {
          await prepareSourceReview(changes.reason);
        }
        if (!newPostcode && !newUln) { await onReload(); onClose(); }
        else await onReload();
      } catch (value) {
        const detail = value instanceof Error ? value.message : 'Learner identity could not be saved.';
        setError(sourceUpdated ? `The ULN was saved in the authoritative source. Reporting review is still required: ${detail}` : detail);
        await onReload();
      } finally { setBusy(false); }
    }
    return <ReportingIdentityDialog learnerId={learnerId} year={year} entryUlnPermission={entry ? Boolean(adminPreview?.can_edit_uln) : undefined}
      reference={profile?.reference || adminPreview?.identity.reference || ''}
      ukprn={profile?.provider_ukprn ?? adminPreview?.reporting?.ukprn ?? null} postcode={postcode} uln={text(learner.uln)}
      verification={profile?.identity_verification || adminPreview?.identity_verification || { verified: false, verification_date: null, details: '' }}
      canEditVerification={entry ? adminPreview?.can_edit_identity_verification === true : profile?.can_edit_identity_verification === true}
      busy={busy} error={error} onClose={onClose} onSave={saveIdentity} />;
  }

  if (target === 'provider_learner_monitoring_records') {
    const group = 'provider_learner_monitoring_records';
    const existing = rows(snapshot[group]);
    return <Dialog title="Edit learner reporting details" onClose={onClose}>
      <h3 className="font-heading text-[17px] font-semibold">Edit learner reporting details</h3>
      <div className="mt-4 space-y-2"><button type="button" className={btnSecondary} onClick={() => setRecordChoice({
        group, row: null, episodeId: null, aimId: null })}>Add record</button>
        {existing.map(row => <div key={text(row.id)} className="flex items-center justify-between gap-2 rounded-lg border border-foreground-100 p-2 text-[12px]">
          <span>{[row.occurrence, row.value].filter(Boolean).map(text).join(' · ')}</span>
          <span className="flex gap-2"><button type="button" className={btnSecondary} onClick={() => setRecordChoice({ group, row, episodeId: null, aimId: null })}>Edit</button>
            <button type="button" className={btnSecondary} onClick={() => setRecordChoice({ group, row, episodeId: null, aimId: null, remove: true })}>Remove</button></span>
        </div>)}
        {error && <p role="alert" className="text-red-700">{error}</p>}
        <button type="button" className={btnSecondary} onClick={onClose}>Close</button></div>
    </Dialog>;
  }

  return <Dialog title="Reporting edit unavailable" onClose={onClose}>
    <p className="text-[13px]">This record is no longer in the current reporting revision. Reload and try again.</p>
    <button type="button" className={`${btnSecondary} mt-4`} onClick={onClose}>Close</button>
  </Dialog>;
}
