import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { fetchIlrOptions, IlrReferenceFieldControl, searchLarsAims, searchLarsStandards,
  type IlrReferenceContext, type IlrReferenceField } from '@/features/ilr-reference';
import { btnPrimary, btnSecondary } from '@/pages/users/components/ui';
import { RowsSkeleton } from '@/components/feature/Skeletons';
import type { Row } from './ReportingCorrectionEditor';

const input = 'w-full rounded-xl border border-foreground-200 bg-background-50 px-3 py-2 text-[13px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-500';
const label = 'block text-[12px] font-medium text-foreground-800';
const text = (value: unknown) => value == null ? '' : String(value);
const section = 'min-w-0 rounded-xl border border-foreground-200 bg-background-50 p-3 sm:p-4';
const head = 'mb-3 border-b border-primary-100 bg-primary-50 px-3 py-2 text-[13px] font-semibold text-primary-900';
const editable = ['aim_type', 'learn_aim_ref', 'funding_model', 'programme_type', 'standard_code', 'delivery_postcode',
  'assessment_organisation', 'start_date', 'planned_end_date', 'original_start_date', 'completion_status',
  'actual_end_date', 'outcome', 'outcome_grade', 'withdrawal_reason', 'achievement_date'] as const;

export type NewEpisode = { mode: 'restart' | 'transfer'; predecessor_id: string; learning_start_date: string };
export type AimCreation = { episodes: Row[]; learner: Row;
  onAdd: (fields: Record<string, string>, reason: string, episodeId: string,
    newEpisode?: NewEpisode, continuingIds?: string[]) => Promise<void> };

function creationDefaults(episode: Row | undefined, episodes: Row[], learner: Row): Record<string, string> {
  const selectedProgramme = (Array.isArray(episode?.aims) ? episode.aims as Row[] : []).find(row => row.aim_type === '1');
  const predecessor = episodes.find(row => row.episode_id === (episode?.restart_of_id || episode?.transfer_of_id));
  const predecessorProgramme = (Array.isArray(predecessor?.aims) ? predecessor.aims as Row[] : []).find(row => row.aim_type === '1');
  const source = selectedProgramme || predecessorProgramme;
  const aimType = selectedProgramme ? '3' : '1';
  return { aim_type: aimType, learn_aim_ref: aimType === '1' ? 'ZPROG001' : '',
    funding_model: text(source?.funding_model) || '36', programme_type: text(source?.programme_type) || '25',
    standard_code: text(source?.standard_code),
    delivery_postcode: text(source?.delivery_postcode) || text(learner.postcode),
    assessment_organisation: aimType === '1' ? text(source?.assessment_organisation) : '',
    start_date: text((episode?.fields as Row | undefined)?.learning_start_date) || '',
    planned_end_date: '', original_start_date: '', completion_status: '1', actual_end_date: '',
    outcome: '', outcome_grade: '', withdrawal_reason: '', achievement_date: '' };
}

/** One searchable LARS control: typing and choosing happen in the same field. */
function AimReferenceSelector({ value, title, context, onChange }: {
  value: string; title?: string; context: IlrReferenceContext; onChange: (code: string) => void;
}) {
  const listId = useId();
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState('');
  const [selectedTitle, setSelectedTitle] = useState(title || '');
  const [options, setOptions] = useState<{ code: string; label: string }[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const contextKey = JSON.stringify(context);
  useEffect(() => {
    if (!value || selectedTitle || !context.start_date) return;
    const controller = new AbortController();
    searchLarsAims(value, context, controller.signal).then(result => {
      if (!controller.signal.aborted) setSelectedTitle(result.options.find(row => row.code === value)?.label || '');
    }).catch(() => {});
    return () => controller.abort();
  // Current code and effective search context identify this lookup.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value, contextKey, selectedTitle]);
  useEffect(() => {
    if (query.trim().length < 2 || !context.start_date || !context.funding_model) { setOptions([]); return; }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setLoading(true); setError('');
      searchLarsAims(query, context, controller.signal)
        .then(result => { if (!controller.signal.aborted) setOptions(result.options); })
        .catch(reason => { if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : 'LARS search unavailable.'); })
        .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    }, 250);
    return () => { window.clearTimeout(timer); controller.abort(); };
  // Query and search context are the request identity.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query, contextKey]);
  const choose = (row: { code: string; label: string }) => {
    onChange(row.code); setSelectedTitle(row.label); setQuery(''); setOptions([]);
  };
  return <div><label className={label}>Learning aim reference
    <input ref={inputRef} type="search" role="combobox" aria-autocomplete="list"
      aria-expanded={query.length >= 2 && !loading} aria-controls={listId}
      className={`${input} mt-1`} value={query || (value ? `${value}${selectedTitle ? ` — ${selectedTitle}` : ''}` : '')}
      onFocus={event => event.currentTarget.select()}
      onChange={event => { setQuery(event.target.value); setSelectedTitle(''); onChange(''); }}
      onKeyDown={event => {
        if (event.key === 'Enter' && query) {
          event.preventDefault();
          if (options.length) choose(options[0]);
        }
        if (event.key === 'ArrowDown' && options.length) {
          event.preventDefault(); listRef.current?.querySelector('button')?.focus();
        }
        if (event.key === 'Escape' && query) { event.preventDefault(); setQuery(''); setOptions([]); }
      }}
      placeholder={context.start_date ? 'Search LARS code or title' : 'Enter a learning start date first'}
      disabled={!context.start_date || !context.funding_model} /></label>
    {loading && <div role="status" aria-label="Searching official LARS aims" className="mt-1 rounded-xl border border-foreground-200 bg-background-50 p-3"><RowsSkeleton rows={3} avatar={false} /></div>}
    {error && <p role="alert" className="mt-1 text-[11px] text-red-700">{error}</p>}
    {query.length >= 2 && !loading && <div ref={listRef} id={listId} role="listbox"
      className="mt-1 max-h-40 overflow-y-auto rounded-xl border border-foreground-200 bg-background-50 shadow-lg">
      {options.length ? options.map(row => <button key={row.code} type="button" role="option"
        aria-selected={row.code === value} className="block w-full px-3 py-2 text-left text-[12px] hover:bg-primary-50"
        onClick={() => choose(row)} onKeyDown={event => {
          if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            const buttons = Array.from(listRef.current?.querySelectorAll('button') || []);
            const current = buttons.indexOf(event.currentTarget);
            (buttons[current + (event.key === 'ArrowDown' ? 1 : -1)] ||
              (event.key === 'ArrowUp' ? inputRef.current : null))?.focus();
          }
          if (event.key === 'Escape') { setQuery(''); setOptions([]); }
        }}>
        {row.code} — {row.label}</button>)
        : <p className="p-3 text-[11px] text-foreground-600">No applicable LARS aims match this search.</p>}
    </div>}
    <p className="mt-1 text-[11px] text-foreground-600">Filtered by collection year, learning date, funding model and standard.</p>
  </div>;
}

function StandardSelector({ code, year, startDate, onChange }: {
  code: string; year: string; startDate: string; onChange: (code: string) => void;
}) {
  const [query, setQuery] = useState('');
  const [options, setOptions] = useState<{ code: string; label: string }[]>([]);
  const [selectedTitle, setSelectedTitle] = useState('');
  const [error, setError] = useState('');
  useEffect(() => {
    if (!code || !startDate) return;
    const controller = new AbortController();
    searchLarsStandards(code, year, startDate, controller.signal).then(result => {
      if (!controller.signal.aborted) setSelectedTitle(result.options.find(row => row.code === code)?.label || '');
    }).catch(() => { if (!controller.signal.aborted) setSelectedTitle('Title unavailable'); });
    return () => controller.abort();
  }, [code, year, startDate]);
  useEffect(() => {
    if (query.trim().length < 2 || !startDate) { setOptions([]); return; }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      searchLarsStandards(query, year, startDate, controller.signal)
        .then(result => { if (!controller.signal.aborted) setOptions(result.options); })
        .catch(value => { if (!controller.signal.aborted) setError(value instanceof Error ? value.message : 'LARS search unavailable.'); });
    }, 250);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [query, year, startDate]);
  return <div><label className={label}>Apprenticeship standard code and title
    <input type="search" className={`${input} mt-1`} value={query} onChange={event => { setQuery(event.target.value); setError(''); }}
      placeholder="Search code or title" /></label>
    <p className="mt-1 text-[11px] text-foreground-600">Selected: {code || 'Not recorded'}{selectedTitle && ` — ${selectedTitle}`}</p>
    {options.length > 0 && <ul className="mt-1 max-h-28 overflow-y-auto rounded-lg border border-foreground-200">
      {options.map(item => <li key={item.code}><button type="button" className="w-full px-2 py-1 text-left text-[12px] hover:bg-primary-50"
        onClick={() => { onChange(item.code); setSelectedTitle(item.label); setQuery(''); setOptions([]); }}>
        {item.code} — {item.label}</button></li>)}</ul>}
    {error && <p role="alert" className="text-[11px] text-red-700">{error}</p>}</div>;
}

function FamValue({ type, records, context }: { type: string; records: Row[]; context: IlrReferenceContext }) {
  const selected = records.filter(row => row.type === type);
  const codes = selected.map(row => text(row.code)).join(',');
  const [descriptions, setDescriptions] = useState<Record<string, string>>({});
  const contextKey = JSON.stringify(context);
  useEffect(() => {
    if (!codes) return;
    const controller = new AbortController();
    fetchIlrOptions('fam_code', { ...JSON.parse(contextKey) as IlrReferenceContext,
      fam_type: type, existing_code: text(selected[0]?.code) }, controller.signal)
      .then(result => { if (!controller.signal.aborted) setDescriptions(Object.fromEntries(result.options.map(row => [row.code, row.label]))); })
      .catch(() => {});
    return () => controller.abort();
  // Code and context are the request identity; selected rows are recreated with the snapshot.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [codes, contextKey, type]);
  return <>{selected.length ? selected.map(row => `${text(row.code)}${descriptions[text(row.code)] ? ` — ${descriptions[text(row.code)]}` : ''}`).join(', ') : 'Not recorded'}</>;
}

export function ReportingAimEditDialog({ administrative = false, aim, episodeAims = [], creation, year, onClose, onSave, onEditFam, error, busy, partnerUkprn }: {
  aim: Row; year: string; onClose: () => void;
  administrative?: boolean; episodeAims?: Row[];
  creation?: AimCreation;
  onSave?: (fields: Record<string, string>, reason: string, administrativeError: boolean) => Promise<void>;
  error: string; busy: boolean; partnerUkprn?: number | null;
  onEditFam?: (type: string, row: Row | null) => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [episodeId, setEpisodeId] = useState(() => creation?.episodes.length === 1
    ? text(creation.episodes[0].episode_id) : '');
  const [newEpisode, setNewEpisode] = useState<NewEpisode>({ mode: 'restart',
    predecessor_id: text(creation?.episodes.at(-1)?.episode_id), learning_start_date: '' });
  const [continuingIds, setContinuingIds] = useState<string[]>(() => creation?.episodes.length === 1
    && Array.isArray(creation.episodes[0].continuing_component_ids)
    ? creation.episodes[0].continuing_component_ids as string[] : []);
  const selectedEpisode = creation?.episodes.find(row => text(row.episode_id) === episodeId);
  const activeEpisode = episodeId === '__new__'
    ? { aims: [], restart_of_id: newEpisode.mode === 'restart' ? newEpisode.predecessor_id : null,
      transfer_of_id: newEpisode.mode === 'transfer' ? newEpisode.predecessor_id : null,
      fields: { learning_start_date: newEpisode.learning_start_date } } : selectedEpisode;
  const activeAims = creation ? (Array.isArray(activeEpisode?.aims) ? activeEpisode.aims as Row[] : []) : episodeAims;
  const [values, setValues] = useState<Record<string, string>>(() => creation
    ? { ...creationDefaults(creation.episodes.length === 1 ? creation.episodes[0] : undefined,
      creation.episodes, creation.learner), ...(administrative ? { start_date: '' } : {}) }
    : Object.fromEntries(editable.map(field => [field, text(aim[field])])));
  const [reason, setReason] = useState('');
  const [administrativeError, setAdministrativeError] = useState(false);
  const [localError, setLocalError] = useState('');
  const [lifecycleNotice, setLifecycleNotice] = useState('');
  useEffect(() => { const element = ref.current; element?.showModal(); return () => { if (element?.open) element.close(); }; }, []);
  const set = (field: string, value: string) => {
      const next = { ...values, [field]: value };
      const cleared: string[] = [];
      const clear = (name: string) => { if (next[name]) { next[name] = ''; cleared.push(name.replaceAll('_', ' ')); } };
      if (field === 'aim_type' && value !== values.aim_type) {
        next.learn_aim_ref = value === '1' ? 'ZPROG001' : '';
      }
      if (field === 'completion_status') {
        if (value === '1') {
          for (const name of ['actual_end_date', 'outcome', 'outcome_grade', 'withdrawal_reason', 'achievement_date']) clear(name);
        } else {
          if (value !== '3') clear('withdrawal_reason');
          if (value === '3' || value === '6') {
            if (next.outcome === '1' || next.outcome === '8') {
              clear('outcome');
              clear('outcome_grade');
            }
            if (next.outcome === '3' && next.outcome_grade &&
                !['FL', 'U', 'N', 'X', 'Y'].includes(next.outcome_grade)) clear('outcome_grade');
            clear('achievement_date');
          }
        }
      }
      if (field === 'outcome') {
        if (!value || value === '8') clear('outcome_grade');
        if (value === '1' && ['FL', 'U', 'N', 'X', 'Y'].includes(next.outcome_grade)) clear('outcome_grade');
        if (value === '3' && next.outcome_grade && !['FL', 'U', 'N', 'X', 'Y'].includes(next.outcome_grade)) clear('outcome_grade');
        if (value !== '1') clear('achievement_date');
      }
      setLifecycleNotice(cleared.length ? `No longer applicable: ${cleared.join(', ')}. The cleared values will be reviewed with this correction.` : '');
      setValues(next);
  };
  const changed = Object.fromEntries(editable.filter(field => values[field] !== text(aim[field]))
    .map(field => [field, values[field]]));
  const originalDatesChanged = !administrative && !creation && ['start_date', 'planned_end_date', 'original_start_date'].some(field => changed[field] !== undefined);
  const reportedReferenceChanged = !creation && Boolean(aim.previously_reported || aim.reported_at)
    && changed.learn_aim_ref !== undefined;
  const needsAdministrativeError = originalDatesChanged || reportedReferenceChanged;
  const context: IlrReferenceContext = { year, start_date: values.start_date || (administrative ? year.slice(0, 4) + '-08-01' : ''), funding_model: values.funding_model,
    programme_type: values.programme_type, aim_type: values.aim_type,
    completion_status: values.completion_status, standard_code: values.standard_code,
    outcome: values.outcome || '__not_returned__', learn_aim_ref: values.learn_aim_ref,
    english_maths_component: Boolean(aim.english_maths_component) };
  const provisional = Boolean(creation) || (text(aim.logical_aim_id).startsWith('temp:') && !aim.previously_reported);
  const otherAims = activeAims.filter(row => row.logical_aim_id !== aim.logical_aim_id);
  const anotherProgramme = otherAims.find(row => row.aim_type === '1');
  const dependentComponents = otherAims.some(row => row.parent_id === aim.logical_aim_id);
  const sealedReason = 'Aim type is a permanent reporting identity. Correct a reported aim through its status and end facts, then add a replacement aim in the same reviewed draft where the official rules require one.';
  const aimTypeRestrictions: Record<string, string> = {};
  if (values.aim_type !== '1' && (!provisional || anotherProgramme))
    aimTypeRestrictions['1'] = !provisional ? sealedReason : 'This episode already has a programme aim.';
  if (values.aim_type !== '3' && (!provisional || !anotherProgramme || dependentComponents))
    aimTypeRestrictions['3'] = !provisional ? sealedReason
      : !anotherProgramme ? 'A component requires another programme aim in this episode.'
        : 'Other component aims already depend on this programme aim.';
  const applicability = (name: string): string => {
    if (administrative && ['programme_type', 'funding_model'].includes(name)) return 'Set by the apprenticeship funding rules.';
    if (administrative && name === 'assessment_organisation' && values.aim_type !== '1') return 'Programme aim only.';
    if (name === 'outcome' && values.completion_status === '1') return 'Continuing aims do not return an outcome.';
    if (name === 'outcome_grade' && (!values.outcome || values.outcome === '8'))
      return 'OutGrade_04: an outcome grade is unavailable until a final outcome is recorded.';
    if (name === 'withdrawal_reason' && values.completion_status !== '3')
      return 'Withdrawal reason applies only when completion status is Withdrawn (3).';
    if (name === 'actual_end_date' && values.completion_status === '1')
      return 'An actual end date applies when learning has ended or paused.';
    if (name === 'achievement_date' && !(values.aim_type === '1' && values.funding_model === '36'
        && values.programme_type === '25' && values.completion_status === '2' && values.outcome === '1'))
      return 'Achievement date applies to an achieved apprenticeship programme aim.';
    return '';
  };
  const fam = Array.isArray(aim.fam_records) ? aim.fam_records as Row[] : [];
  const field = (name: string, title: string, kind: 'text' | 'date' | IlrReferenceField = 'text') => {
    const reason = applicability(name) || (name === 'original_start_date' && aim.previously_reported
      ? 'The original start date of a previously reported aim is protected. A reviewed replacement or historical reconciliation is required.' : '');
    return kind === 'text' || kind === 'date' ? <div key={name}><label className={label}>{title}
      <input type={kind} lang={kind === 'date' ? 'en-GB' : undefined}
        className={`${input} mt-1`} value={values[name] || ''}
        disabled={Boolean(reason)}
        onChange={event => set(name, event.target.value)} /></label>
      {reason && <p className="mt-1 text-[11px] text-foreground-600">{reason}</p>}</div>
      : <IlrReferenceFieldControl key={name} field={kind} context={context} label={title}
        value={values[name] || ''} onChange={value => set(name, value)}
        disabled={Boolean(reason)} helper={reason || undefined} />;
  };
  async function submit(event: FormEvent) {
    event.preventDefault(); setLocalError('');
    if (creation) {
      if (!episodeId || (episodeId === '__new__' && (!newEpisode.predecessor_id || !newEpisode.learning_start_date))) {
        setLocalError('Select a programme episode and its learning start date.'); return;
      }
      if (!values.learn_aim_ref || (!administrative && (!values.start_date || !values.planned_end_date)) || !values.aim_type) {
        setLocalError(administrative ? 'Choose an official learning aim.' : 'Choose an official learning aim and enter its start and planned end dates.'); return;
      }
      try { await creation.onAdd(values, reason, episodeId,
        episodeId === '__new__' ? newEpisode : undefined, continuingIds); }
      catch (value) { setLocalError(value instanceof Error ? value.message : 'Aim could not be added.'); }
      return;
    }
    if (!Object.keys(changed).length) { setLocalError('Change at least one field before saving.'); return; }
    if (values.aim_type === '3' && !values.learn_aim_ref) {
      setLocalError('Choose an official LARS component aim before saving.'); return;
    }
    if (needsAdministrativeError && !administrativeError) { setLocalError('Confirm the documented administrative error.'); return; }
    try { await onSave?.(changed, reason, administrativeError); }
    catch (value) { setLocalError(value instanceof Error ? value.message : 'Aim changes could not be saved.'); }
  }
  const title = `${aim.aim_type === '1' ? 'Programme' : 'Component'} Aim`;
  const dialogTitle = creation ? 'Add Learning Aim' : `Edit ${title}`;
  const predecessor = creation?.episodes.find(row => row.episode_id === activeEpisode?.transfer_of_id);
  const predecessorComponents = (Array.isArray(predecessor?.aims) ? predecessor.aims as Row[] : [])
    .filter(row => row.aim_type === '3');
  return <dialog ref={ref} aria-label={dialogTitle} onCancel={onClose}
    className="w-[min(96vw,72rem)] max-h-[94vh] rounded-2xl border border-foreground-200 bg-background-50 p-0 shadow-2xl backdrop:bg-foreground-900/50">
    <form onSubmit={event => void submit(event)} className="flex max-h-[94vh] flex-col">
      <header className="flex items-center justify-between gap-3 border-b border-foreground-100 px-5 py-4">
        <h3 className="font-heading text-[19px] font-semibold">{creation ? 'Add Learning Aim' : `Edit ${title} — ${text(aim.learn_aim_ref)}`}</h3>
        <button type="button" className={btnSecondary} onClick={onClose} aria-label="Close aim editor">×</button></header>
      {creation && !administrative && <div className="grid gap-3 border-b border-foreground-100 px-4 py-3 sm:grid-cols-3">
        <label className={label}>Programme episode<select className={`${input} mt-1`} value={episodeId}
          onChange={event => {
            const id = event.target.value; setEpisodeId(id);
            const episode = creation.episodes.find(row => text(row.episode_id) === id);
            setContinuingIds(Array.isArray(episode?.continuing_component_ids)
              ? episode.continuing_component_ids as string[] : []);
            setValues(creationDefaults(id === '__new__' ? {
              restart_of_id: newEpisode.predecessor_id, fields: { learning_start_date: newEpisode.learning_start_date }, aims: [],
            } : episode, creation.episodes, creation.learner));
          }}><option value="">Select an episode</option>{creation.episodes.map(row =>
            <option key={text(row.episode_id)} value={text(row.episode_id)}>Episode {text(row.episode_number)}</option>)}
          <option value="__new__">New restart or transfer episode</option></select></label>
        {episodeId === '__new__' && <><label className={label}>Episode reason<select className={`${input} mt-1`}
          value={newEpisode.mode} onChange={event => setNewEpisode({ ...newEpisode,
            mode: event.target.value as 'restart' | 'transfer' })}>
          <option value="restart">Restart after agreed break</option><option value="transfer">Transfer</option></select></label>
          <label className={label}>Prior episode<select className={`${input} mt-1`} value={newEpisode.predecessor_id}
            onChange={event => {
              const predecessorId = event.target.value;
              setNewEpisode({ ...newEpisode, predecessor_id: predecessorId });
              setValues(creationDefaults({ restart_of_id: predecessorId,
                fields: { learning_start_date: newEpisode.learning_start_date }, aims: [] },
              creation.episodes, creation.learner));
            }}>
            {creation.episodes.map(row => <option key={text(row.episode_id)} value={text(row.episode_id)}>
              Episode {text(row.episode_number)}</option>)}</select></label>
          <label className={label}>New episode start date<input type="date" className={`${input} mt-1`}
            value={newEpisode.learning_start_date} onChange={event => {
              setNewEpisode({ ...newEpisode, learning_start_date: event.target.value });
              if (!values.start_date || values.start_date === newEpisode.learning_start_date)
                setValues({ ...values, start_date: event.target.value });
            }} /></label></>}
      </div>}
      <div className="grid min-h-0 min-w-0 grid-cols-1 gap-3 overflow-y-auto p-4 md:grid-cols-3">
        <section className={section}><h4 className={head}>Learning start information</h4><div className="space-y-2">
          {values.aim_type === '1'
            ? <div className={label}>Learning aim reference<p className="font-semibold">{text(values.learn_aim_ref)}{values.learn_aim_ref === text(aim.learn_aim_ref) && aim.learn_aim_title ? ` — ${aim.learn_aim_title}` : ''}</p>
              <p className="text-[11px] font-normal text-foreground-600">Official apprenticeship programme reference</p></div>
            : <AimReferenceSelector context={context} value={values.learn_aim_ref}
                title={text(aim.learn_aim_title)} onChange={value => set('learn_aim_ref', value)} />}
          <IlrReferenceFieldControl field="aim_type" context={context} label="Aim type"
            value={values.aim_type} onChange={value => set("aim_type", value)}
            optionRestrictions={aimTypeRestrictions}
            helper={creation ? 'Available aim types follow the programme and component structure of this episode.'
              : provisional ? 'Only a provisional aim can change type, and its episode must retain a valid programme and component structure.' : sealedReason} />
          {field('funding_model', 'Funding model', 'funding_model')}
          {(values.aim_type === '1' || values.programme_type) && field('programme_type', 'Programme type', 'programme_type')}
          {field('delivery_postcode', 'Delivery location postcode')}
          {field('start_date', 'Learning start date', 'date')}
          {field('planned_end_date', 'Learning planned end date', 'date')}
          {field('original_start_date', 'Original learning start date', 'date')}
          {(values.aim_type === '1' || values.assessment_organisation || values.standard_code) && <>{field('assessment_organisation', 'Assessment organisation')}
            {administrative ? <div className={label}>Standard code<p>{values.standard_code || 'From Programme Structure'}</p></div> : <StandardSelector code={values.standard_code} year={year} startDate={context.start_date || ''}
              onChange={value => set('standard_code', value)} />}</>}
          {partnerUkprn && <div className={label}>Partner UKPRN<p>{partnerUkprn}</p></div>}
        </div></section>
        <section className={section}><h4 className={head}>Learning delivery funding and monitoring</h4><div className="space-y-3">
          {field('completion_status', 'Completion status', 'completion_status')}
          <div className={label}>Source of funding<p><FamValue type="SOF" records={fam} context={context} /></p>
            {!creation && onEditFam && <button type="button" className="text-[11px] font-semibold text-primary-700 underline"
              onClick={() => onEditFam('SOF', fam.find(row => row.type === 'SOF') || null)}>{fam.some(row => row.type === 'SOF') ? 'Edit' : 'Add'} source of funding</button>}</div>
          {values.aim_type === '1' && <div className={label}>Restart (RES1)<p>{fam.some(row => row.type === 'RES' && text(row.code) === '1') ? 'Yes' : 'No'}</p>
            {!creation && onEditFam && <button type="button" className="text-[11px] font-semibold text-primary-700 underline"
              onClick={() => onEditFam('RES', fam.find(row => row.type === 'RES') || null)}>{fam.some(row => row.type === 'RES') ? 'Edit' : 'Add'} restart monitoring</button>}</div>}
          {fam.some(row => row.type === 'EEF') && <div className={label}>Eligibility for enhanced funding<p><FamValue type="EEF" records={fam} context={context} /></p>
            {!creation && onEditFam && <button type="button" className="text-[11px] font-semibold text-primary-700 underline"
              onClick={() => onEditFam('EEF', fam.find(row => row.type === 'EEF') || null)}>Edit enhanced funding</button>}</div>}
          <p className="text-[11px] text-foreground-600">{creation
            ? 'Add evidenced delivery FAM records in the aim’s record tabs after saving.'
            : 'Edit delivery FAM records in the aim’s record tabs.'}</p>
        </div></section>
        <section className={section}><h4 className={head}>Learning end information</h4><div className="space-y-2">
          {field('actual_end_date', 'Learning actual end date', 'date')}
          {field('outcome', 'Outcome', 'outcome')}
          {field('outcome_grade', 'Outcome grade', 'outcome_grade')}
          {field('withdrawal_reason', 'Withdrawal reason', 'withdrawal_reason')}
          {field('achievement_date', 'Achievement date', 'date')}
        </div></section>
      </div>
      <footer className="space-y-2 border-t border-foreground-100 p-4">
        {creation && predecessorComponents.length > 0 && <fieldset className="text-[12px]">
          <legend className="font-semibold">Continuing components from the prior episode</legend>
          {predecessorComponents.map(row => <label key={text(row.logical_aim_id)} className="mr-4 inline-flex items-center gap-1">
            <input type="checkbox" checked={continuingIds.includes(text(row.logical_aim_id))}
              onChange={event => setContinuingIds(current => event.target.checked
                ? [...current, text(row.logical_aim_id)] : current.filter(id => id !== row.logical_aim_id))} />
            {text(row.learn_aim_ref)}</label>)}
        </fieldset>}
        {lifecycleNotice && <p role="status" className="text-[11px] text-amber-800">{lifecycleNotice}</p>}
        {needsAdministrativeError && <label className="flex items-start gap-2 text-[12px]"><input type="checkbox" checked={administrativeError}
          onChange={event => setAdministrativeError(event.target.checked)} />I confirm this is a documented administrative error in the original reporting data.</label>}
        <label className={label}>Reason and supporting evidence<textarea required className={`${input} mt-1`} rows={2}
          value={reason} onChange={event => setReason(event.target.value)} /></label>
        {(error || localError) && <p role="alert" className="text-[12px] text-red-700">{error || localError}</p>}
        <div className="flex justify-end gap-2"><button type="button" className={btnSecondary} onClick={onClose}>Cancel</button>
          <button className={btnPrimary} disabled={busy || !reason.trim() || (needsAdministrativeError && !administrativeError)}>
            {creation ? 'Add Aim' : 'Save Changes'}</button></div>
      </footer>
    </form>
  </dialog>;
}
