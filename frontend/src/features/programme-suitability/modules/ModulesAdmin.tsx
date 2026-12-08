import { useEffect, useState } from 'react';
import { btnPrimary, btnSecondary, inputClass } from '@/pages/users/components/ui';
import type { ProgrammeId } from '../types';
import { configurationErrors, type ModulesConfiguration, type ProgrammeModuleSelection, type ProgrammeModules, type CohortPathwayDraft } from './configuration';
import { getModuleDefaults, getModulesDraft, saveModulesDraft } from './api';
import { ModuleRowsEditor } from './ModuleRowEditor';
import { PathwayEditor } from './PathwayEditor';
import { ProgrammeModulesView } from './ProgrammeModulesCard';
import { applyPcpDefaults } from './upgrade';

export function ModulesAdmin({ value, version, onChange }: {
  value?: ModulesConfiguration; version: number | null; onChange: (config: ModulesConfiguration) => void;
}) {
  const [seed, setSeed] = useState<ModulesConfiguration | null>(null);
  const [draft, setDraft] = useState<{ configuration: ModulesConfiguration; baseVersion: number | null } | null>(null);
  const [selected, select] = useState<ProgrammeId>(() => new URLSearchParams(window.location.search).get('programme') === 'PCP_L6' ? 'PCP_L6' : 'ME_L4');
  const [preview, showPreview] = useState(false);
  const [testSelection, testSelect] = useState<ProgrammeModuleSelection>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const cataloguePcp = !!value?.programmes.find(p => p.id === 'PCP_L6')?.catalogueBindingsVersion;
  const legacyDraft = !cataloguePcp && !draft?.configuration.programmes.find(p => p.id === 'PCP_L6')?.catalogueBindingsVersion;
  const needsDefaults = value === undefined || (value.schemaVersion === 1 && !cataloguePcp);
  const [cohortDrafts, setCohortDrafts] = useState<CohortPathwayDraft[]>([]);
  const [reviewCohort, setReviewCohort] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    if (needsDefaults) getModuleDefaults().then((data) => { if (active) setSeed(data.configuration); }).catch((e: Error) => { if (active) setError(e.message); });
    const loadPathways = () => getModulesDraft().then(data => {
      if (!active) return;
      setCohortDrafts(data.cohortDrafts ?? []);
      if (data.configuration) setDraft({ configuration: data.configuration, baseVersion: data.baseVersion });
      // Never replace published PCP settings with a legacy global draft.
    }).catch((e: Error) => { if (active) setError(e.message); });
    void loadPathways();
    window.addEventListener('focus', loadPathways);
    return () => { active = false; window.removeEventListener('focus', loadPathways); };
  }, [needsDefaults]);
  const config = value ?? seed;
  const programme = config?.programmes.find((p) => p.id === selected);
  const wholePathway = programme?.pathwaySelectionMode === 'whole_pathway';
  const errors = config ? configurationErrors(config) : [];
  const patch = (changes: Partial<ProgrammeModules>) => {
    if (config) onChange({ ...config, programmes: config.programmes.map((p) => p.id === selected ? { ...p, ...changes } : p) });
    setMessage('');
  };
  return <section aria-label="Programme Modules configuration" className="m-5 space-y-4 rounded-xl border border-primary-200 bg-background-50 p-4">
    <h3 className="text-lg font-semibold">Programme Modules</h3>
    <p className="text-sm text-foreground-600">Review cohort pathway drafts from Programme Structure before publishing. Existing learners retain their saved configuration version.</p>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    {!config && !error && <p role="status">Loading modules configuration…</p>}
    {draft && <div className="rounded-lg border border-primary-200 p-3 text-sm">
      <p>A previous programme modules draft is preserved (base version {draft.baseVersion}). PCP cohort reviews do not load or replace its historical programme-level settings.</p>
      <button type="button" className={`${btnSecondary} mt-2`} onClick={() => {
        if (!config) return;
        if (legacyDraft) { onChange(structuredClone(draft.configuration)); setMessage('Saved draft restored for review.'); return; }
        onChange({ ...config, programmes: config.programmes.map(p => p.id === 'PCP_L6' ? p : structuredClone(draft.configuration.programmes.find(d => d.id === p.id) ?? p)) });
        setMessage('Non-PCP modules restored for review. PCP cohort settings and historical configuration are preserved.');
      }}>{legacyDraft ? 'Load saved modules draft' : 'Review saved non-PCP modules'}</button>
    </div>}
    {selected === 'PCP_L6' && config && <div className="space-y-3" aria-label="Cohort pathway publication review">
      <p className="text-sm">Configure pathways in Programme Structure ? PCP ? Cohorts ? your cohort ? Pathways. Include each reviewed cohort below, then use the wizard?s Publish changes button.</p>
      {!cohortDrafts.length && <p className="text-sm">No saved cohort drafts yet. Historical programme-level settings remain unchanged.</p>}
      {cohortDrafts.map(d => <section key={d.record.cohortId} className="rounded-lg border border-purple-200 p-3">
        <h4 className="font-semibold">{d.record.cohortName}</h4>
        <p className="text-xs">Draft base version {d.baseVersion} ? Current wizard version {version}</p>
        {d.conflict && <p role="alert" className="text-sm text-amber-800">This cohort was published after this draft began. Review the current cohort publication before including it.</p>}
        {d.alreadyPublished && <p className="text-sm">This draft matches the published cohort settings.</p>}
        <button type="button" className={`${btnSecondary} mt-2`} onClick={() => { setReviewCohort(reviewCohort === d.record.cohortId ? null : d.record.cohortId); testSelect(undefined); }}>Review {d.record.cohortName}</button>
        {reviewCohort === d.record.cohortId && <div className="mt-3 space-y-3">
          <ProgrammeModulesView configuration={{ ...config, programmes: config.programmes.map(p => p.id === 'PCP_L6' ? { ...p, pathwaySelectionMode: undefined, pathways: d.record.pathways } : p) }} programmeId="PCP_L6" version={version} selection={testSelection} onChange={testSelect} />
          <p className="text-xs">Module identity mappings are validated again before publication. Missing or foreign mappings block publication.</p>
          <button type="button" className={btnPrimary} disabled={d.conflict || d.alreadyPublished} onClick={() => {
            onChange({ ...config, programmes: config.programmes.map(p => p.id === 'PCP_L6' ? {
              ...p, cohortPathwaysVersion: 1, cohortPathways: [...(p.cohortPathways ?? []).filter(c => c.cohortId !== d.record.cohortId), structuredClone(d.record)],
            } : p) });
            setMessage(`${d.record.cohortName} included for publication review. No settings have been published.`);
          }}>Include this cohort in publication review</button>
        </div>}
      </section>)}
    </div>}
    {config && programme && <>
      {!cataloguePcp && config.schemaVersion === 1 && seed && <div className="rounded-lg border border-primary-200 p-3 text-sm">
        <p>This publication keeps the earlier PCP selection rules. Apply the new defaults to this draft, review the settings, then publish.</p>
        <button type="button" className={`${btnSecondary} mt-2`} onClick={() => onChange(applyPcpDefaults(config, seed))}>Apply PCP mandatory-module defaults to draft</button>
      </div>}
      <div className="flex flex-wrap items-end gap-3">
        <label className="min-w-60 text-sm">Programme<select aria-label="Programme" className={inputClass} value={selected} onChange={(e) => { select(e.target.value as ProgrammeId); testSelect(undefined); }}>
          {config.programmes.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
        </select></label>
        {!wholePathway && <button type="button" className={btnSecondary} onClick={() => showPreview((open) => !open)}>{preview ? 'Close modules preview' : 'Preview Changes'}</button>}
        {!wholePathway && <button type="button" className={btnPrimary} disabled={busy || errors.length > 0} onClick={() => {
          setBusy(true); setError(''); void saveModulesDraft(config, version).then((data) => {
            setDraft(data); setMessage('Modules draft saved. Published modules have not changed.');
          }).catch((e: Error) => setError(e.message)).finally(() => setBusy(false));
        }}>{busy ? 'Saving draft…' : 'Save Draft'}</button>}
      </div>
      {errors.length > 0 && <ul role="alert" className="list-inside list-disc text-sm text-red-700">{errors.map((item) => <li key={item}>{item}</li>)}</ul>}
      {message && <p role="status" className="text-sm text-primary-700">{message}</p>}
      {(preview && (selected !== 'PCP_L6' || !cataloguePcp)) && <div aria-label="Modules draft preview" role="region" className="rounded-xl border border-dashed border-primary-300 p-3">
        <p className="text-sm text-foreground-600">Draft preview. Pathway and module test choices stay in this preview.</p>
        <ProgrammeModulesView configuration={config} programmeId={selected} selection={testSelection} onChange={testSelect} version={version} />
      </div>}
      {selected === 'PCP_L6'
        ? programme.catalogueBindingsVersion
          ? <p className="rounded-lg border border-purple-200 bg-purple-50 p-4 text-sm">Pathways come from Programme Structure → PCP → Pathways. Edit names, add modules and change their order there. Every module in a selected pathway is included.</p>
          : <PathwayEditor pathways={programme.pathways} onChange={(pathways) => patch({ pathways })} />
        : <ModuleRowsEditor items={programme.modules} onChange={(modules) => patch({ modules })} />}
    </>}
  </section>;
}
