import { useEffect, useRef, useState, type FormEvent, type MouseEvent } from 'react';
import { Pencil, Plus, Trash2 } from 'lucide-react';
import { SelectField } from '@/components/feature/SelectField';
import { fetchIlrReleases, IlrReferenceFieldControl, LarsAimField } from '@/features/ilr-reference';
import { fetchProgrammeIlrTemplate, fetchProgrammeIlrVersion, preflightProgrammeIlrTemplate,
  publishProgrammeIlrTemplate, saveProgrammeIlrDraft, searchLarsStandards,
  type ProgrammeIlrAimDefault, type ProgrammeIlrTemplate, type LarsStandardOption,
  type ProgrammeIlrPublishedVersion, type TemplatePreflightResult } from '@/features/ilr-reference/template';
import { btnPrimary, btnSecondary } from '@/pages/users/components/ui';
import type { Programme } from './catalogApi';
import { catalogueFocus, catalogueInput } from './catalogControls';

const panel = 'rounded-xl border border-background-200 bg-background-50 p-4 sm:p-5';
const startingDraft = (): ProgrammeIlrTemplate => ({
  collection_year: '', funding_model: '', programme_type: '', standard_code: '', source_of_funding: '',
  effective_from: '', effective_to: '',
  programme_aim: { aim_type: '1', learn_aim_ref: 'ZPROG001', fam_defaults: [] },
  component_aims: [], delivery_monitoring_defaults: [],
});

function fieldError(validation: TemplatePreflightResult | null, path: string) {
  return validation?.issues.find(issue => issue.path === path && issue.severity === 'error')?.message;
}

function DateInput({ label, value, onChange, error, disabled }: { label: string; value: string; onChange: (value: string) => void; error?: string; disabled?: boolean }) {
  return <label className="block space-y-1 text-sm font-medium">{label}
    <input type="date" value={value} disabled={disabled} onChange={event => onChange(event.target.value)} className={catalogueInput} aria-invalid={Boolean(error)} />
    {error && <span className="block text-xs text-red-700" role="alert">{error}</span>}
  </label>;
}

function StandardSearch({ template, onSelect, disabled }: { template: ProgrammeIlrTemplate; onSelect: (value: string) => void; disabled?: boolean }) {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<LarsStandardOption[]>([]);
  const [error, setError] = useState('');
  useEffect(() => {
    if (query.trim().length < 2 || !template.collection_year || !template.effective_from) {
      setResults([]); return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      searchLarsStandards(query, template.collection_year, template.effective_from, controller.signal)
        .then(response => setResults(response.options))
        .catch(failure => { if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : 'LARS search unavailable.'); });
    }, 250);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [query, template.collection_year, template.effective_from]);
  return <div className="space-y-2 sm:col-span-2">
    <label className="block space-y-1 text-sm font-medium">Apprenticeship standard
      <input type="search" value={query} disabled={disabled} onChange={event => { setQuery(event.target.value); setError(''); }}
        placeholder="Search LARS by standard code or title" className={catalogueInput} />
    </label>
    {template.standard_code && <p className="text-xs text-foreground-600">Selected standard: {template.standard_code}</p>}
    {error && <p className="text-xs text-red-700" role="alert">{error}</p>}
    {results.length > 0 && <ul aria-label="Matching apprenticeship standards" className="max-h-48 overflow-y-auto rounded-lg border border-background-200">
      {results.map(row => <li key={row.code}><button type="button" disabled={disabled} onClick={() => { onSelect(row.code); setQuery(row.label); setResults([]); }}
        className={`w-full px-3 py-2 text-left text-sm hover:bg-background-100 ${catalogueFocus}`}>
        <span className="font-medium">{row.code}</span> · {row.label}
      </button></li>)}
    </ul>}
  </div>;
}

function AimDialog({ aim, mode, template, onSave, onClose }: {
  aim: ProgrammeIlrAimDefault; mode: 'programme' | 'component'; template: ProgrammeIlrTemplate;
  onSave: (aim: ProgrammeIlrAimDefault) => void; onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [working, setWorking] = useState(aim);
  const [error, setError] = useState('');
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => { if (element?.open) element.close(); };
  }, []);
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!working.learn_aim_ref.trim()) { setError('Choose a learning aim from LARS.'); return; }
    onSave(working);
    dialog.current?.close();
  }
  return <dialog ref={dialog} onClose={onClose} aria-labelledby="ilr-aim-dialog-title"
    className="w-[min(94vw,42rem)] max-h-[90vh] rounded-xl border border-background-200 bg-background-50 p-0 text-foreground-900 shadow-xl backdrop:bg-foreground-950/50">
    <form onSubmit={submit} className="flex max-h-[90vh] flex-col">
      <div className="border-b border-background-200 px-4 py-4 sm:px-6">
        <h3 id="ilr-aim-dialog-title" className="text-base font-semibold">{mode === 'programme' ? 'Edit Programme Aim' : 'Add/Edit Component Aim'}</h3>
        <p className="mt-1 text-sm text-foreground-600">These are defaults for future learner episodes.</p>
      </div>
      <div className="space-y-5 overflow-y-auto px-4 py-5 sm:px-6">
        <p className="text-sm">Aim Type <strong>{working.aim_type}</strong> · FM {template.funding_model || 'not selected'} · Programme Type {template.programme_type || 'not selected'}</p>
        {mode === 'programme' ? <p className="rounded-lg bg-background-100 px-3 py-2 text-sm">Official programme aim reference: <strong>ZPROG001</strong></p>
          : <LarsAimField context={{ year: template.collection_year, funding_model: template.funding_model,
              start_date: template.effective_from, standard_code: template.standard_code }}
            value={working.learn_aim_ref} onChange={value => { setWorking(current => ({ ...current, learn_aim_ref: value })); setError(''); }} />}
        {mode === 'component' && <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={working.english_maths_component === true}
            onChange={event => setWorking(current => ({ ...current, english_maths_component: event.target.checked,
              fam_defaults: event.target.checked ? current.fam_defaults : [] }))} className="accent-primary-600" />
          English/maths component (requires ACT)
        </label>}
        {(mode === 'programme' || working.english_maths_component) && <div className="space-y-2">
          <h4 className="text-sm font-semibold">Apprenticeship Contract Type default</h4>
          <IlrReferenceFieldControl field="fam_code" context={{ year: template.collection_year,
            funding_model: template.funding_model, programme_type: template.programme_type,
            aim_type: working.aim_type, start_date: template.effective_from, fam_type: 'ACT', template_default: true }}
            label="ACT code" value={working.fam_defaults.find(row => row.type === 'ACT')?.code || ''}
            onChange={value => setWorking(current => ({ ...current, fam_defaults: value ? [{ type: 'ACT', code: value }] : [] }))} />
          <p className="text-xs text-foreground-600">The learner-specific date from is set when an aim is created.</p>
        </div>}
        {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      </div>
      <div className="flex justify-end gap-2 border-t border-background-200 px-4 py-4 sm:px-6">
        <button type="button" className={`${btnSecondary} ${catalogueFocus}`} onClick={() => dialog.current?.close()}>Cancel</button>
        <button type="submit" className={`${btnPrimary} ${catalogueFocus}`}>Save aim to draft</button>
      </div>
    </form>
  </dialog>;
}

export function IlrConfiguration({ programme, canEdit, onDirtyChange }: {
  programme: Programme; canEdit: boolean; onDirtyChange: (dirty: boolean) => void;
}) {
  const [draft, setDraft] = useState(startingDraft);
  const [releases, setReleases] = useState<string[]>([]);
  const [releaseError, setReleaseError] = useState('');
  const [validation, setValidation] = useState<TemplatePreflightResult | null>(null);
  const [checking, setChecking] = useState(false);
  const [persistenceAvailable, setPersistenceAvailable] = useState(false);
  const [revision, setRevision] = useState(0);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [versions, setVersions] = useState<ProgrammeIlrPublishedVersion[]>([]);
  const [selectedVersion, setSelectedVersion] = useState<ProgrammeIlrTemplate | null>(null);
  const [feedback, setFeedback] = useState('');
  const publicationKey = useRef<string | null>(null);
  const [dialog, setDialog] = useState<{ mode: 'programme' | 'component'; index?: number; aim: ProgrammeIlrAimDefault } | null>(null);
  const trigger = useRef<HTMLButtonElement | null>(null);
  const cleanup = useRef(onDirtyChange);
  cleanup.current = onDirtyChange;
  useEffect(() => () => cleanup.current(false), []);
  useEffect(() => {
    const controller = new AbortController();
    fetchIlrReleases(controller.signal).then(response => {
      setReleases(response.releases.map(row => row.year));
      if (response.releases.length === 1) setDraft(current => current.collection_year ? current : { ...current, collection_year: response.releases[0].year });
    }).catch(failure => { if (!controller.signal.aborted) setReleaseError(failure instanceof Error ? failure.message : 'Reference releases unavailable.'); });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!draft.collection_year) return;
    const controller = new AbortController();
    fetchProgrammeIlrTemplate(programme.id, draft.collection_year, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      setPersistenceAvailable(true);
      setRevision(result.draft?.revision ?? 0);
      setVersions(result.versions);
      if (result.draft && !dirty) setDraft(result.draft.template as ProgrammeIlrTemplate);
    }).catch(failure => {
      if (controller.signal.aborted) return;
      setPersistenceAvailable(false);
      if (typeof failure !== 'object' || failure === null || !('status' in failure) || failure.status !== 503)
        setReleaseError(failure instanceof Error ? failure.message : 'Could not load ILR configuration.');
    });
    return () => controller.abort();
  // A year change selects a different draft; field edits never trigger a reload.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [programme.id, draft.collection_year]);

  function change<K extends keyof ProgrammeIlrTemplate>(key: K, value: ProgrammeIlrTemplate[K]) {
    setDraft(current => ({ ...current, [key]: value }));
    setValidation(null);
    setDirty(true);
    setFeedback('');
    publicationKey.current = null;
    onDirtyChange(true);
  }
  function openAim(event: MouseEvent<HTMLButtonElement>, mode: 'programme' | 'component', index?: number) {
    trigger.current = event.currentTarget;
    const aim = mode === 'programme' ? draft.programme_aim : index !== undefined ? draft.component_aims[index] :
      { aim_type: '3' as const, learn_aim_ref: '', english_maths_component: false, fam_defaults: [] };
    setDialog({ mode, index, aim: { ...aim, fam_defaults: aim.fam_defaults.map(row => ({ ...row })) } });
  }
  async function check(stage: 'draft' | 'publish') {
    setChecking(true);
    try { setValidation(await preflightProgrammeIlrTemplate(draft, stage)); setFeedback(''); }
    catch (failure) { setReleaseError(failure instanceof Error ? failure.message : 'Could not validate this configuration.'); }
    finally { setChecking(false); }
  }
  async function save() {
    setBusy(true);
    try {
      const result = await saveProgrammeIlrDraft(programme.id, draft.collection_year, revision, draft);
      setDraft(result.template as ProgrammeIlrTemplate);
      setRevision(result.revision);
      setValidation(result.validation);
      setDirty(false);
      onDirtyChange(false);
      setFeedback('Draft saved.');
      publicationKey.current = null;
    } catch (failure) { setReleaseError(failure instanceof Error ? failure.message : 'Could not save draft. Reload to resolve a revision conflict.'); }
    finally { setBusy(false); }
  }
  async function publish() {
    if (!validation?.snapshot_sha256 || !validation.publishable || dirty || revision === 0) return;
    setBusy(true);
    try {
      publicationKey.current ??= crypto.randomUUID();
      const result = await publishProgrammeIlrTemplate(
        programme.id, draft.collection_year, revision, validation.snapshot_sha256, publicationKey.current,
      );
      setVersions(current => [result, ...current.filter(row => row.id !== result.id)]);
      setValidation(null);
      setFeedback(`Published version ${result.number}.`);
      publicationKey.current = null;
    } catch (failure) { setReleaseError(failure instanceof Error ? failure.message : 'Could not publish version.'); }
    finally { setBusy(false); }
  }
  async function viewVersion(version: ProgrammeIlrPublishedVersion) {
    try {
      const result = await fetchProgrammeIlrVersion(programme.id, version.collection_year, version.id);
      setSelectedVersion(result.snapshot);
    } catch (failure) { setReleaseError(failure instanceof Error ? failure.message : 'Could not load version.'); }
  }
  const context = { year: draft.collection_year, start_date: draft.effective_from,
    funding_model: draft.funding_model, programme_type: draft.programme_type };
  return <div className="space-y-4" aria-label={`ILR Configuration for ${programme.name}`}>
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div><h2 className="text-lg font-semibold">ILR Configuration</h2>
        <p className="mt-1 text-sm text-foreground-600">Reporting defaults for future learner programme episodes.</p></div>
      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={!canEdit || !persistenceAvailable || !dirty || busy} onClick={() => void save()}
          className={`${btnSecondary} ${catalogueFocus}`} title={persistenceAvailable ? undefined : 'Programme ILR persistence is not enabled'}>Save draft</button>
        <button type="button" disabled={!canEdit || checking || busy} onClick={() => void check('publish')}
          className={`${btnPrimary} ${catalogueFocus}`}>{checking ? 'Checking…' : 'Review & publish'}</button>
        {persistenceAvailable && validation?.stage === 'publish' && validation.publishable && !dirty && revision > 0 &&
          <button type="button" disabled={busy} onClick={() => void publish()} className={`${btnPrimary} ${catalogueFocus}`}>Publish version</button>}
      </div>
    </div>
    <p className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900" role="status">
      {persistenceAvailable ? 'Changes to this configuration affect future learner programme episodes only. Save a draft, review it, then publish a version.' :
        'This configuration is an unsaved working copy. Draft saving and publication require the reviewed database migration; no learner ILR is changed here.'}
    </p>
    {feedback && <p role="status" className="text-sm text-green-800">{feedback}</p>}
    {releaseError && <p role="alert" className="text-sm text-red-700">{releaseError}</p>}
    <section className={panel} aria-labelledby="ilr-reporting-defaults-title">
      <h3 id="ilr-reporting-defaults-title" className="font-semibold">Reporting defaults</h3>
      <div className="mt-4 grid gap-4 sm:grid-cols-2">
        <SelectField label="Collection year" value={draft.collection_year} onChange={value => change('collection_year', value)}
          options={releases.map(year => ({ value: year, label: year }))} disabled={!canEdit || !releases.length} error={fieldError(validation, 'collection_year')} />
        <IlrReferenceFieldControl field="funding_model" context={context} label="Funding model" value={draft.funding_model}
          onChange={value => change('funding_model', value)} disabled={!canEdit} error={fieldError(validation, 'funding_model')} />
        <IlrReferenceFieldControl field="programme_type" context={context} label="Programme type" value={draft.programme_type}
          onChange={value => change('programme_type', value)} disabled={!canEdit || !draft.funding_model} error={fieldError(validation, 'programme_type')} />
        <IlrReferenceFieldControl field="fam_code" context={{ ...context, fam_type: 'SOF' }} label="Default source of funding" value={draft.source_of_funding}
          onChange={value => change('source_of_funding', value)} disabled={!canEdit || !draft.funding_model}
          error={fieldError(validation, 'source_of_funding')} />
        <DateInput label="Effective from" value={draft.effective_from} onChange={value => change('effective_from', value)} error={fieldError(validation, 'effective_from')} disabled={!canEdit} />
        <DateInput label="Effective to (optional)" value={draft.effective_to || ''} onChange={value => change('effective_to', value)} error={fieldError(validation, 'effective_to')} disabled={!canEdit} />
        <StandardSearch template={draft} onSelect={value => change('standard_code', value)} disabled={!canEdit} />
        {fieldError(validation, 'standard_code') && <p className="text-xs text-red-700 sm:col-span-2" role="alert">{fieldError(validation, 'standard_code')}</p>}
      </div>
      <div className="mt-5 border-t border-background-200 pt-4">
        <h4 className="text-sm font-semibold">Delivery and monitoring defaults</h4>
        <p className="mt-1 text-sm text-foreground-600">Only programme-wide LDM 356 is publishable in this phase. Evidence must establish that this programme is delivered to the provider’s own employees.</p>
        {draft.delivery_monitoring_defaults.map((row, index) => <div key={index} className="mt-3 grid gap-3 sm:grid-cols-[1fr_2fr_auto] sm:items-end">
          <IlrReferenceFieldControl field="fam_code" context={{ ...context, fam_type: 'LDM', template_default: true }} label="LDM code" value={row.code}
            onChange={code => change('delivery_monitoring_defaults', draft.delivery_monitoring_defaults.map((item, i) => i === index ? { ...item, code } : item))} disabled={!canEdit} />
          <label className="block space-y-1 text-sm font-medium">Eligibility evidence
            <input className={catalogueInput} disabled={!canEdit} value={row.initiative_evidence} onChange={event => change('delivery_monitoring_defaults',
              draft.delivery_monitoring_defaults.map((item, i) => i === index ? { ...item, initiative_evidence: event.target.value } : item))} />
          </label>
          <button type="button" disabled={!canEdit} className={`${btnSecondary} ${catalogueFocus}`}
            onClick={() => change('delivery_monitoring_defaults', draft.delivery_monitoring_defaults.filter((_, i) => i !== index))}>Remove</button>
        </div>)}
        {canEdit && !draft.delivery_monitoring_defaults.length && <button type="button" className={`${btnSecondary} ${catalogueFocus} mt-3`}
          onClick={() => change('delivery_monitoring_defaults', [{ type: 'LDM', code: '', scope: 'programme', initiative_evidence: '' }])}>
          <Plus size={15} aria-hidden /> Add monitoring default
        </button>}
      </div>
    </section>
    <section className={panel} aria-labelledby="ilr-programme-aim-title">
      <div className="flex items-start justify-between gap-3"><div><h3 id="ilr-programme-aim-title" className="font-semibold">Programme Aim</h3>
        <p className="mt-1 text-sm text-foreground-600">Type 1 · {draft.programme_aim.learn_aim_ref || 'Choose a reference'} · ACT {draft.programme_aim.fam_defaults[0]?.code || 'not selected'}</p></div>
        {canEdit && <button type="button" className={`${btnSecondary} ${catalogueFocus}`} onClick={event => openAim(event, 'programme')}><Pencil size={15} aria-hidden /> Edit</button>}
      </div>
      {fieldError(validation, 'programme_aim.fam_defaults') && <p className="mt-2 text-xs text-red-700" role="alert">{fieldError(validation, 'programme_aim.fam_defaults')}</p>}
    </section>
    <section className={panel} aria-labelledby="ilr-component-aims-title">
      <div className="flex flex-wrap items-start justify-between gap-3"><div><h3 id="ilr-component-aims-title" className="font-semibold">Component Aims</h3>
        <p className="mt-1 text-sm text-foreground-600">Choose each reportable learning aim from LARS. Curriculum modules and KSBs are not added automatically.</p></div>
        {canEdit && <button type="button" className={`${btnSecondary} ${catalogueFocus}`} onClick={event => openAim(event, 'component')}><Plus size={15} aria-hidden /> Add component aim</button>}
      </div>
      {!draft.component_aims.length ? <p className="mt-4 text-sm text-foreground-600">No component aims in this working copy. Add at least one before publication.</p>
        : <ul className="mt-4 divide-y divide-background-200">{draft.component_aims.map((aim, index) => <li key={aim.id || index} className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0">
          <div><p className="text-sm font-semibold">{aim.learn_aim_ref || 'Learning aim not selected'}</p>
            <p className="mt-1 text-xs text-foreground-600">Type 3{aim.english_maths_component ? ' · English/maths' : ''}{aim.fam_defaults[0] ? ` · ACT ${aim.fam_defaults[0].code}` : ''}</p></div>
          {canEdit && <div className="flex gap-2"><button type="button" className={`${btnSecondary} ${catalogueFocus}`} onClick={event => openAim(event, 'component', index)}>Edit</button>
            <button type="button" className={`${btnSecondary} ${catalogueFocus}`} onClick={() => {
              if (window.confirm('Remove this component aim from the unsaved draft?')) change('component_aims', draft.component_aims.filter((_, i) => i !== index));
            }}><Trash2 size={14} aria-hidden /> Remove</button></div>}
          {fieldError(validation, `component_aims.${index}.learn_aim_ref`) && <p className="w-full text-xs text-red-700" role="alert">{fieldError(validation, `component_aims.${index}.learn_aim_ref`)}</p>}
        </li>)}</ul>}
    </section>
    <section className={panel} aria-labelledby="ilr-validation-title"><h3 id="ilr-validation-title" className="font-semibold">Validation</h3>
      <div className="mt-3 flex flex-wrap items-center gap-3"><button type="button" disabled={!canEdit || checking} onClick={() => void check('draft')}
        className={`${btnSecondary} ${catalogueFocus}`}>Check working copy</button>
        <p className="text-sm text-foreground-600">Drafts may be incomplete; invalid supplied codes must be corrected.</p></div>
      {validation && <div className="mt-4" role="status"><p className="text-sm font-medium">{validation.stage === 'publish' && validation.publishable
        ? persistenceAvailable ? 'Preflight passed. Publish the saved draft when ready.' : 'Preflight passed. Publication remains unavailable until the reviewed database migration is applied.'
        : `${validation.issues.length} validation item${validation.issues.length === 1 ? '' : 's'} found.`}</p>
        {validation.issues.length > 0 && <ul className="mt-2 space-y-1 text-sm">{validation.issues.map((issue, index) => <li key={`${issue.path}-${index}`} className={issue.severity === 'error' ? 'text-red-700' : 'text-amber-800'}>
          {issue.path}: {issue.message}</li>)}</ul>}</div>}
    </section>
    <section className={panel} aria-labelledby="ilr-version-history-title"><h3 id="ilr-version-history-title" className="font-semibold">Version history</h3>
      {versions.length ? <ul className="mt-3 divide-y divide-background-200">{versions.map(version => <li key={version.id} className="flex flex-wrap items-center justify-between gap-3 py-2">
        <span className="text-sm">Version {version.number} · {version.collection_year} · effective {version.effective_from}</span>
        <button type="button" className={`${btnSecondary} ${catalogueFocus}`} onClick={() => void viewVersion(version)}>View version {version.number}</button>
      </li>)}</ul> : <p className="mt-3 text-sm text-foreground-600">No published ILR template versions are available.</p>}
      {selectedVersion && <div className="mt-3 rounded-lg border border-background-200 p-3 text-sm" role="status">
        <p className="font-medium">Published snapshot</p>
        <p>FM {selectedVersion.funding_model} · Programme type {selectedVersion.programme_type} · SOF {selectedVersion.source_of_funding}</p>
        <p>Programme aim {selectedVersion.programme_aim.learn_aim_ref} · {selectedVersion.component_aims.length} component aim(s)</p>
      </div>}
    </section>
    {dialog && <AimDialog key={`${dialog.mode}:${dialog.index ?? 'new'}`} aim={dialog.aim} mode={dialog.mode} template={draft}
      onClose={() => { setDialog(null); trigger.current?.focus(); }} onSave={aim => {
        if (dialog.mode === 'programme') change('programme_aim', aim);
        else if (dialog.index === undefined) change('component_aims', [...draft.component_aims, aim]);
        else change('component_aims', draft.component_aims.map((row, i) => i === dialog.index ? aim : row));
      }} />}
  </div>;
}
