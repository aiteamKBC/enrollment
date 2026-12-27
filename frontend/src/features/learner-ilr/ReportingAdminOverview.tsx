import { useEffect, useState } from 'react';
import { ChevronDown, ChevronRight, Clock3, Coins, FileText, Layers3, Plus, ShieldCheck } from 'lucide-react';
import { fetchIlrOptions, searchLarsStandards, type IlrReferenceContext, type IlrReferenceField } from '@/features/ilr-reference';
import type { ReportingBatchPreview, ReportingProfile } from './reportingAdminApi';
import type { LearnerAdminPreview, LearnerEpisode } from './api';
import styles from './ReportingAdminOverview.module.css';

type Data = Record<string, unknown>;
type Aim = Data & { logical_aim_id: string; aim_type: string; learn_aim_ref: string; aim_seq_number: number };
type Episode = Data & { episode_id: string; episode_number: number; aims: Aim[] };
const rows = (value: unknown): Data[] => Array.isArray(value) ? value as Data[] : [];
const value = (item: unknown) => item === null || item === undefined || item === '' ? 'Not recorded' : String(item);
const date = (item: unknown) => typeof item === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(item)
  ? new Date(`${item}T12:00:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : value(item);
const money = (item: unknown) => item === null || item === undefined || item === '' ? 'Not recorded'
  : new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'GBP' }).format(Number(item));
const fact = (label: string, content: unknown, format: (value: unknown) => string = value) =>
  <div className={styles.fact} key={label}><dt>{label}</dt><dd>{format(content)}</dd></div>;

const approvedSource = (source: unknown) => ({
  approved_programme_dates: 'Approved Programme Dates',
  approved_programme: 'Approved Programme',
  approved_training_plan: 'Approved Training Plan',
  approved_learner_price: 'Approved Learner Price',
  finalised_rpl_report: 'Finalised RPL Report',
} as Record<string, string>)[String(source || '')] || '';

const dateFact = (label: string, content: unknown, provenance: unknown) => {
  const source = approvedSource((provenance && typeof provenance === 'object'
    ? (provenance as Data).source : null));
  return <div className={styles.fact} key={label}><dt>{label}</dt><dd>{date(content)}
    {source && <small className="block text-[11px] text-foreground-600">{source}</small>}</dd></div>;
};

const shortCompletionStatus: Record<string, string> = {
  '1': 'Continuing', '2': 'Completed', '3': 'Withdrawn', '6': 'Agreed break',
};

function ReferenceCode({ field, code, context, showCode = true, compactStatus = false }: {
  field: IlrReferenceField; code: unknown; context: IlrReferenceContext; showCode?: boolean; compactStatus?: boolean;
}) {
  const text = code === null || code === undefined ? '' : String(code);
  const [description, setDescription] = useState('');
  const contextKey = JSON.stringify(context);
  useEffect(() => {
    setDescription('');
    if (!text) return;
    const controller = new AbortController();
    fetchIlrOptions(field, { ...JSON.parse(contextKey) as IlrReferenceContext, existing_code: text }, controller.signal)
      .then(result => {
        const option = result.options.find(item => item.code === text);
        if (!controller.signal.aborted) setDescription(option?.source
          ? compactStatus && field === 'completion_status' ? shortCompletionStatus[text] || option.label : option.label
          : 'Description unavailable');
      })
      .catch(() => { if (!controller.signal.aborted) setDescription('Description unavailable'); });
    return () => controller.abort();
  }, [field, text, contextKey, compactStatus]);
  if (!text) return <>{showCode ? value(code) : 'Description unavailable'}</>;
  return <>{showCode && <>{text}{description ? ' — ' : ''}</>}{description}</>;
}

function StandardCode({ code, context }: { code: unknown; context: IlrReferenceContext }) {
  const text = code === null || code === undefined ? '' : String(code);
  const [title, setTitle] = useState('');
  useEffect(() => {
    setTitle('');
    if (!text || !context.start_date) return;
    const controller = new AbortController();
    searchLarsStandards(text, context.year, context.start_date, controller.signal)
      .then(result => {
        if (!controller.signal.aborted) setTitle(result.options.find(item => item.code === text)?.label || 'Title unavailable');
      })
      .catch(() => { if (!controller.signal.aborted) setTitle('Title unavailable'); });
    return () => controller.abort();
  }, [text, context.year, context.start_date]);
  return <>{value(code)}{title && ` — ${title}`}</>;
}

const codeFact = (label: string, field: IlrReferenceField, code: unknown, context: IlrReferenceContext) =>
  <div className={styles.fact} key={label}><dt>{label}</dt><dd><ReferenceCode field={field} code={code} context={context} /></dd></div>;

const aimContext = (aim: Aim, year: string): IlrReferenceContext => ({
  year, start_date: String(aim.start_date || ''), funding_model: String(aim.funding_model || ''),
  programme_type: String(aim.programme_type || ''), aim_type: aim.aim_type,
  completion_status: String(aim.completion_status || ''),
  english_maths_component: Boolean(aim.english_maths_component),
});

function recordLabel(row: Data, group: string) {
  if (group === 'financial_records') return `${value(row.type)}${row.code ? value(row.code) : ''}`;
  return [row.type, row.code, row.occurrence, row.value].filter(Boolean).map(String).join(' · ') || 'Record';
}

function RecordDescription({ row, group, context }: { row: Data; group: string; context: IlrReferenceContext }) {
  const type = String(row.type || '');
  const code = String(row.code || '');
  const field: IlrReferenceField = group === 'financial_records' ? 'financial_code'
    : group === 'hours_records' ? 'hours_code' : type ? 'fam_code' : 'provider_monitoring_occurrence';
  const typeField: IlrReferenceField = group === 'financial_records' ? 'financial_type'
    : group === 'hours_records' ? 'hours_type' : 'fam_type';
  const recordContext = { ...context, financial_type: type, hours_type: type, fam_type: type };
  return <>
    <div>{type && <><ReferenceCode field={typeField} code={type} context={context} showCode={false} />{' · '}</>}
      <ReferenceCode field={field} code={type ? code : row.occurrence} context={recordContext} showCode={false} /></div>
  </>;
}

function AimRecords({ aim, year, onEdit, editable }: { aim: Aim; year: string; onEdit: (target: string) => void; editable: boolean }) {
  const groups = [
    { key: 'financial_records', title: 'Financial records', icon: Coins, records: rows(aim.financial_records) },
    { key: 'hours_records', title: 'Hours records', icon: Clock3, records: rows(aim.hours_records) },
    { key: 'act_records', title: 'ACT records', icon: FileText, records: rows(aim.fam_records).filter(row => row.type === 'ACT') },
    { key: 'learning_support', title: 'Learning support', icon: ShieldCheck, records: rows(aim.fam_records).filter(row => row.type === 'LSF') },
    { key: 'delivery_monitoring', title: 'Delivery monitoring', icon: Layers3,
      records: [...rows(aim.fam_records).filter(row => row.type !== 'ACT' && row.type !== 'LSF'), ...rows(aim.provider_monitoring_records)] },
  ];
  const [selected, setSelected] = useState(groups[0].key);
  const active = groups.find(group => group.key === selected) || groups[0];
  const dated = selected === 'act_records' || selected === 'learning_support' || selected === 'delivery_monitoring';
  const valueTitle = selected === 'financial_records' ? 'Amount (£)' : selected === 'hours_records' ? 'Hours'
    : selected === 'delivery_monitoring' ? 'Value' : null;
  const addTitle: Record<string, string> = { financial_records: 'financial record', hours_records: 'hours record',
    act_records: 'apprenticeship contract type', learning_support: 'learning support funding',
    delivery_monitoring: 'delivery monitoring record' };
  return <div className={styles.records}>
    <div className={styles.recordTabs} role="tablist" aria-label={`${aim.learn_aim_ref} associated records`}>
      {groups.map(group => <button key={group.key} type="button" role="tab" aria-selected={selected === group.key}
        onClick={() => setSelected(group.key)} className={selected === group.key ? styles.recordTabActive : styles.recordTab}>
        <group.icon size={15} aria-hidden /> {group.title} ({group.records.length})</button>)}
    </div>
    <div role="tabpanel" className={styles.recordPanel}>
      <div className={styles.recordToolbar}><strong>{active.title}</strong><span className="flex flex-wrap gap-2">
        {(aim.aim_type === '1' || !['act_records', 'financial_records', 'hours_records'].includes(selected) || (selected === 'act_records' && Boolean(aim.english_maths_component))) && <button type="button" disabled={!editable} onClick={() => onEdit(`group:${aim.logical_aim_id}:${active.key}`)}>
          <Plus size={14} aria-hidden /> Add {addTitle[active.key]}</button>}
        {selected === 'delivery_monitoring' && <button type="button" disabled={!editable}
          onClick={() => onEdit(`group:${aim.logical_aim_id}:provider_monitoring_records`)}>
          <Plus size={14} aria-hidden /> Add provider specified</button>}
        {selected === 'delivery_monitoring' && <button type="button" disabled={!editable}
          onClick={() => onEdit(`group:${aim.logical_aim_id}:fam_records`)}>
          <Plus size={14} aria-hidden /> Add funding or restart record</button>}</span></div>
      {active.records.length ? <div className={styles.tableScroll}><table className={styles.recordTable}><thead><tr>
        <th>Type</th><th>Description</th><th>Evidence</th>{valueTitle && <th>{valueTitle}</th>}
        {dated ? <><th>Date From</th><th>Date To</th></> : selected === 'financial_records' && <th>Effective date</th>}
        <th>Actions</th>
      </tr></thead><tbody>{active.records.map((row, index) => <tr key={String(row.id || index)}>
        <th>{recordLabel(row, selected)}</th><td><RecordDescription row={row} group={selected} context={aimContext(aim, year)} /></td>
        <td>{approvedSource(row.source) && <strong className="block text-foreground-700">{approvedSource(row.source)}</strong>}{value(row.evidence)}</td>{valueTitle && <td>{selected === 'financial_records' ? money(row.amount)
          : value(selected === 'hours_records' ? row.amount : row.value)}</td>}
        {dated ? <><td>{date(row.date_from)}</td><td>{date(row.date_to)}</td></>
          : selected === 'financial_records' && <td>{date(row.date)}</td>}
        <td className={styles.rowActions}><button type="button" disabled={!editable} onClick={() => onEdit(`record:${String(row.id)}:edit`)} aria-label={`Edit ${active.title} record ${index + 1}`}>Edit</button>
          <button type="button" disabled={!editable || Boolean(aim.reported_at) || (!aim.logical_aim_id.startsWith('temp:') && row.state === 'reported')} onClick={() => onEdit(`record:${String(row.id)}:remove`)} aria-label={`Remove ${active.title} record ${index + 1}`}>Remove</button></td>
      </tr>)}</tbody></table></div> : <p className={styles.empty}>No {active.title.toLowerCase()} recorded for this aim.</p>}
    </div>
  </div>;
}

function AimCard({ aim, episode, year, open, onToggle, onEdit, editable, source }: { aim: Aim; episode: Episode; year: string; open: boolean;
  onToggle: () => void; onEdit: (target: string) => void; editable: boolean; source?: string }) {
  const context = aimContext(aim, year);
  return <article className={styles.aim} id={`reporting-overview-aim-${aim.logical_aim_id}`}>
    <div className={styles.aimHeader}><button type="button" className={styles.aimToggle} aria-expanded={open} onClick={onToggle}>
      {open ? <ChevronDown size={17} aria-hidden /> : <ChevronRight size={17} aria-hidden />}
      <strong>{aim.aim_type === '1' ? 'Programme Aim' : 'Component Aim'} – {value(aim.learn_aim_ref)}</strong>
      <span className={styles.chip}>Type {value(aim.aim_type)} · {aim.aim_type === '1' ? 'Programme' : 'Component'} aim</span>
      {aim.completion_status && <span className={styles.status}><ReferenceCode field="completion_status" code={aim.completion_status} context={context} compactStatus /></span>}
      <span className={styles.status}>{source || (aim.reported_at ? 'Previously reported' : `Episode ${episode.episode_number}`)}</span></button>
      <div className={styles.headingActions}><button type="button" className={styles.smallAction} disabled={!editable} onClick={() => onEdit(aim.logical_aim_id)}>Edit</button>
        <button type="button" className={styles.smallAction} disabled={!editable || Boolean(aim.reported_at)} onClick={() => onEdit(`aim-remove:${aim.logical_aim_id}`)}>Remove</button></div></div>
    {open && <><div className={styles.aimColumns}>
      <section><h4><Clock3 size={17} aria-hidden /> Learning start information</h4><dl>
        {codeFact('Aim type', 'aim_type', aim.aim_type, context)}
        <div className={styles.fact}><dt>Standard code</dt><dd><StandardCode code={aim.standard_code} context={context} /></dd></div>
        {dateFact('Learning start date', aim.start_date, (aim.field_provenance as Data | undefined)?.start_date)}
        {dateFact('Planned end date', aim.planned_end_date, (aim.field_provenance as Data | undefined)?.planned_end_date)}{fact('Original start date', aim.original_start_date, date)}
        {fact('Assessment organisation', aim.assessment_organisation)}</dl></section>
      <section><h4><Coins size={17} aria-hidden /> Funding & monitoring</h4><dl>
        {codeFact('Funding model', 'funding_model', aim.funding_model, context)}
        {codeFact('Programme type', 'programme_type', aim.programme_type, context)}
        {codeFact('Source of funding', 'fam_code', aim.source_of_funding, { ...context, fam_type: 'SOF' })}
        {codeFact('Completion status', 'completion_status', aim.completion_status, context)}
        {fact('Restart (RES1)', aim.restart_indicator === undefined ? null : aim.restart_indicator ? 'Yes' : 'No')}
        {codeFact('Enhanced funding', 'fam_code', rows(aim.fam_records).find(row => row.type === 'EEF')?.code,
          { ...context, fam_type: 'EEF' })}</dl></section>
      <section><h4><ShieldCheck size={17} aria-hidden /> Learning end information</h4><dl>
        {fact('Actual end date', aim.actual_end_date, date)}{codeFact('Outcome', 'outcome', aim.outcome, context)}
        {codeFact('Outcome grade', 'outcome_grade', aim.outcome_grade, context)}
        {codeFact('Withdrawal reason', 'withdrawal_reason', aim.withdrawal_reason, context)}
        {fact('Achievement date', aim.achievement_date, date)}</dl></section>
    </div><AimRecords aim={aim} year={year} onEdit={onEdit} editable={editable} /></>}
  </article>;
}

export function ReportingAdminOverview({ profile, preview, baseEpisodes = [], ukprn, batchPreview, identityEvidenceCount, onViewEvidence, onEdit }: {
  profile: ReportingProfile | null; preview?: LearnerAdminPreview | null; baseEpisodes?: LearnerEpisode[];
  ukprn: number | null; batchPreview: ReportingBatchPreview | null;
  identityEvidenceCount: number | null;
  onViewEvidence: () => void; onEdit: (target: string) => void;
}) {
  const snapshot = (profile?.open_draft?.snapshot || profile?.effective_snapshot || {}) as Data;
  const learner = (snapshot.learner || {}) as Data;
  const episodes = rows(snapshot.episodes) as Episode[];
  const reportedAims = episodes.flatMap(episode => rows(episode.aims).map(aim => ({ aim: aim as Aim, episode, source: undefined as string | undefined })));
  const baseAims = baseEpisodes.filter(episode => episode.collection_year === preview?.collection_year).flatMap(episode =>
    episode.aims.map(aim => ({ aim: { ...aim, logical_aim_id: aim.id } as unknown as Aim,
      episode: { episode_id: episode.id, episode_number: episode.episode_number, aims: [] } as Episode,
      source: 'Recorded base episode' })));
  const template = preview?.template?.snapshot;
  const proposed = preview?.proposed_aims;
  const templateAims = template ? [template.programme_aim, ...template.component_aims].map((item, index) => ({
    aim: { ...item, logical_aim_id: `template-${index}`, aim_type: index ? '3' : '1',
      aim_seq_number: index + 1, funding_model: template.funding_model, programme_type: template.programme_type,
      standard_code: template.standard_code, source_of_funding: template.source_of_funding } as Aim,
    episode: { episode_id: '', episode_number: 0, aims: [] } as Episode,
    source: 'Published template · proposed',
  })) : proposed ? [{ aim: { ...proposed.programme_aim, logical_aim_id: 'proposed-programme',
    aim_seq_number: 1 } as Aim, episode: { episode_id: '', episode_number: 0, aims: [] } as Episode,
    source: 'Pinned LARS · proposed' }] : [];
  const aims = reportedAims.length ? reportedAims : baseEpisodes.length ? baseAims : templateAims;
  const editable = Boolean(profile?.candidate || profile?.open_draft || (baseEpisodes.length === 1 && baseEpisodes[0].status === 'draft'));
  const postcodes = [...new Set(aims.map(({ aim }) => String(aim.delivery_postcode || '').trim().toUpperCase()).filter(Boolean))];
  const deliveryPostcode = postcodes.length === 1 ? postcodes[0] : postcodes.length > 1 ? 'Varies by aim' : null;
  const verification = profile?.identity_verification || preview?.identity_verification;
  const [opened, setOpened] = useState<string[]>([]);
  const allOpen = aims.length > 0 && aims.every(({ aim }) => opened.includes(aim.logical_aim_id));
  const isOpen = (aim: Aim) => opened.includes(aim.logical_aim_id) || (opened.length === 0 && aim.aim_type === '1');
  return <div className={styles.overview}>
    {!!preview?.warnings?.length && <section className="rounded-xl border border-violet-200 bg-violet-50 p-4 text-sm text-violet-950" aria-label="Programme and ILR reconciliation">
      <h3 className="font-semibold">Programme and ILR reconciliation</h3>
      <ul className="mt-2 list-disc space-y-1 pl-5">{preview.warnings.map(item => <li key={item}>{item}</li>)}</ul>
    </section>}
    <section className={styles.identity}><div className={styles.sectionHeading}><div><h3>Learner reporting identity</h3>
      <p>Core ILR identifiers and provider references for this learner.</p></div>
      <button type="button" className={styles.smallAction} onClick={() => onEdit('learner')}>Edit</button></div>
      <dl className={styles.identityFacts}>{fact('Qualification delivery location postcode', deliveryPostcode)}
        {fact('Permanent learner reference number', profile?.reference || preview?.identity.reference)}
        {fact('ULN', learner.uln || preview?.learner_fields.uln)}
        {fact('Provider UKPRN', profile?.provider_ukprn ?? preview?.reporting?.ukprn ?? ukprn)}
        {fact('Force Include in Batch', batchPreview?.learner_intent === 'force' ? preview?.collection_year || profile?.collection_year : null)}
        {fact('Exclude from Batch', batchPreview?.learner_intent === 'exclude' ? 'Yes' : batchPreview ? 'No' : null)}</dl>
      <div className={styles.verification}><h3><ShieldCheck size={18} aria-hidden /> ID verification</h3>
        <p>Verification status: <strong>{verification ? verification.verified ? 'Verified' : 'Not verified' : 'Not recorded'}</strong></p>
        <p>Verification date: {date(verification?.verification_date)}</p>
        <p>Verification details: {verification?.details?.trim() || 'Not recorded'}</p>
        <p>{identityEvidenceCount === null ? 'Eligibility evidence unavailable' : `${identityEvidenceCount} eligibility evidence file${identityEvidenceCount === 1 ? '' : 's'} on record`}
          {' \u00b7 '}{verification?.changed_at ? `Decision updated ${date(verification.changed_at.slice(0, 10))}` : 'Staff review required'}</p>
        <button type="button" onClick={onViewEvidence}>View details</button></div></section>
    <section className={styles.aimSection}><div className={styles.sectionHeading}><div><h3>Learning aims</h3>
      <p>Programme and component aims for this learner.</p></div><div className={styles.headingActions}>
      <button type="button" className={styles.primaryAction} disabled={!editable} onClick={() => onEdit('aims')}><Plus size={15} aria-hidden /> Add Aim</button>
      <button type="button" className={styles.smallAction} onClick={() => setOpened(allOpen ? ['__none__'] : aims.map(({ aim }) => aim.logical_aim_id))}>
        {allOpen ? 'Collapse all' : 'Expand all'}</button></div></div>
      {!editable && <p className={styles.readiness}>No editable learner episode is available.</p>}
      <div className={styles.aimList}>{aims.length ? aims.map(({ aim, episode, source }) => <AimCard key={aim.logical_aim_id} aim={aim} episode={episode} year={profile?.collection_year || preview?.collection_year || '2026-27'}
        editable={editable} source={source}
        open={isOpen(aim)} onToggle={() => setOpened(current => {
          const base = current.length ? current.filter(id => id !== '__none__') : aims.filter(item => item.aim.aim_type === '1').map(item => item.aim.logical_aim_id);
          const next = base.includes(aim.logical_aim_id) ? base.filter(id => id !== aim.logical_aim_id) : [...base, aim.logical_aim_id];
          return next.length ? next : ['__none__'];
        })}
        onEdit={onEdit} />) : <p className={styles.empty}>Programme and component aims: Not recorded. A reviewed programme template is needed before official reporting.</p>}</div>
    </section>
  </div>;
}
