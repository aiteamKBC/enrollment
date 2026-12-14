import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Settings, Landmark, Trophy, ArrowUp, ArrowDown, Plus } from 'lucide-react';
import { request } from '@/features/programme-suitability/api';
import { ordered, isModuleGroup, selectableModules, type ModulesConfiguration, type ProgrammeModule, type ProgrammeModules, type CohortPathways } from '@/features/programme-suitability/modules/configuration';
import { newModule, moveOrdered } from '@/features/programme-suitability/modules/editorOps';
import { btnPrimary, btnSecondary, inputClass } from '@/pages/users/components/ui';
import { PathwayModuleName, type ModuleNameOption, type CohortModuleOption } from './PathwayModuleName';

export interface PathwayDraft {
  configuration: ModulesConfiguration; baseVersion: number | null; draftUpdatedAt: string | null; hasDraft: boolean;
  issues: string[]; publishable: boolean; moduleOptions?: CohortModuleOption[];
  published?: CohortPathways; publishedFingerprint?: string | null;
  publishedVersion?: number | null; publicationReviewRequired?: boolean; moduleNameOptions?: ModuleNameOption[];
}

function ModuleNames({ modules, pathId, options, moduleOptions, onChange }: { modules: ProgrammeModule[]; pathId: string; options?: ModuleNameOption[]; moduleOptions?: CohortModuleOption[]; onChange: (modules: ProgrammeModule[]) => void }) {
  const visible = ordered(modules).filter(m => m.active);
  const replace = (id: string, changes: Partial<ProgrammeModule>) => onChange(modules.map(m => m.id === id ? { ...m, ...changes } : m));
  const move = (index: number, delta: number) => {
    const sorted = ordered(modules);
    const from = sorted.findIndex(m => m.id === visible[index].id);
    const to = sorted.findIndex(m => m.id === visible[index + delta].id);
    onChange(moveOrdered(sorted, from, to - from));
  };
  return <div className="divide-y divide-purple-100">{visible.map((module, index) => {
    const arrows = <div className="flex shrink-0 flex-col gap-1 pt-1">
      <button type="button" aria-label={`Move ${module.title || 'module'} up`} title="Move up" disabled={index === 0}
        className="rounded-md p-1.5 text-purple-700 hover:bg-purple-100 disabled:opacity-25 disabled:hover:bg-transparent" onClick={() => move(index, -1)}><ArrowUp size={16} aria-hidden /></button>
      <button type="button" aria-label={`Move ${module.title || 'module'} down`} title="Move down" disabled={index === visible.length - 1}
        className="rounded-md p-1.5 text-purple-700 hover:bg-purple-100 disabled:opacity-25 disabled:hover:bg-transparent" onClick={() => move(index, 1)}><ArrowDown size={16} aria-hidden /></button>
    </div>;
    return isModuleGroup(module) ? <div key={module.id} className="py-4">
      <div className="mb-2 flex items-start justify-between gap-2"><h4 className="text-lg font-semibold">{module.title}</h4>{arrows}</div>
      <div className="pl-4"><ModuleNames modules={module.items ?? []} pathId={pathId} options={options} moduleOptions={moduleOptions} onChange={items => replace(module.id, { items })} /></div>
    </div> : <div key={module.id} className="flex items-start gap-2 py-4">
      <div className="min-w-0 flex-1">{moduleOptions && <p className="px-2 text-xs text-purple-800">{module.isMandatory ? 'Mandatory' : 'Optional'} · {module.credits ?? 0} credits</p>}<PathwayModuleName moduleOptions={moduleOptions} bindings={module.catalogueBindings} onBind={catalogueBindings => replace(module.id, { catalogueBindings })} value={module.title} label={`Module name ${module.id} in ${pathId}`} options={options} onChange={title => replace(module.id, { title })} /></div>
      {arrows}
    </div>;
  })}</div>;
}

function AddModule({ modules, onAdd, cohortScoped }: { cohortScoped?: boolean; modules: ProgrammeModule[]; onAdd: (module: ProgrammeModule) => void }) {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState('');
  const key = (value: string) => value.normalize('NFKC').trim().replace(/\s+/g, ' ').toLowerCase();
  const duplicate = !!title.trim() && selectableModules(modules).some(m => key(m.title) === key(title));
  const valid = !!title.trim() && !duplicate;
  const close = () => { setOpen(false); setTitle(''); };
  return <div className="mt-3 border-t border-purple-100 py-4">{open ? <div className="space-y-3 rounded-lg bg-purple-50 p-3">
    <label className="block text-sm">Module name<input autoFocus className={inputClass} maxLength={500} value={title} onChange={e => setTitle(e.target.value)} /></label>
    <p className="text-xs text-slate-600">{cohortScoped ? 'Adds an optional one-credit choice. The six-credit requirements remain unchanged.' : 'Included for every learner who selects this pathway.'}</p>
    {duplicate && <p role="alert" className="text-sm text-red-700">This module name is already in this pathway.</p>}
    <div className="flex flex-wrap gap-2"><button type="button" className={btnPrimary} disabled={!valid} onClick={() => {
      onAdd({ ...newModule(Math.max(-1, ...modules.map(m => m.order)) + 1), title: title.trim(), credits: cohortScoped ? 1 : 0, selectable: true, isMandatory: !cohortScoped });
      close();
    }}>Add</button><button type="button" className={btnSecondary} onClick={close}>Cancel</button></div>
  </div> : <button type="button" className={btnSecondary} onClick={() => setOpen(true)}><Plus size={16} aria-hidden />Add module</button>}</div>;
}

export function CatalogPathways({ programmeId, cohortId, cohortName, onDirtyChange }: { programmeId: string; cohortId?: string; cohortName?: string; onDirtyChange?: (dirty: boolean) => void }) {
  const [data, setData] = useState<PathwayDraft | null>(null);
  const [programme, setProgramme] = useState<ProgrammeModules | null>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [reviewPublished, setReviewPublished] = useState(false);
  const url = `/enrolment_api/programme-suitability/pathways/${programmeId}/${cohortId ? `cohorts/${cohortId}/` : ''}draft/`;
  useEffect(() => {
    let active = true;
    setData(null); setProgramme(null); setMessage(''); setDirty(false);
    void request<PathwayDraft>(url).then(result => {
      if (active) { setData(result); setProgramme(result.configuration.programmes.find(p => p.id === 'PCP_L6') ?? null); }
    }).catch(error => { if (active) setMessage(error.message); });
    return () => { active = false; };
  }, [url]);
  const updateModules = (pathId: string, modules: ProgrammeModule[]) => {
    if (!programme) return;
    setProgramme({ ...programme, pathways: programme.pathways.map(p => p.id === pathId ? { ...p, modules } : p) });
    setDirty(true); onDirtyChange?.(true);
  };
  return <section className="rounded-xl border border-purple-100 bg-white p-5" aria-label="PCP pathways configuration">
    <div className="mb-5 flex flex-wrap justify-between gap-3"><div><h2 className="text-xl font-semibold">Pathways <span className="ml-2 rounded-full bg-purple-100 px-3 py-1 text-xs">Draft</span></h2>
      <p className="mt-2 text-sm">{cohortId ? `Cohort: ${cohortName}. Map modules to scheduled curriculum in this cohort only.` : "Edit module names within the learner home cohort."}</p></div>
      <button type="button" className={btnPrimary} disabled={!dirty || busy} onClick={async () => {
        if (!data || !programme) return;
        setBusy(true); setMessage('');
        try {
          const saved = await request<PathwayDraft>(url, { programme, baseVersion: data.baseVersion, draftUpdatedAt: data.draftUpdatedAt });
          setData(saved); setProgramme(saved.configuration.programmes.find(p => p.id === 'PCP_L6')!); setDirty(false); onDirtyChange?.(false);
          setMessage('Draft saved. Learners still use the published version. Review and publish this saved draft in Enrolment Form Builder to make the changes available.');
        } catch (error) { setMessage(error instanceof Error ? error.message : 'Could not save draft.'); }
        finally { setBusy(false); }
      }}>{busy ? 'Saving…' : 'Save draft'}</button></div>
    <div className="mb-4 rounded-lg border border-purple-100 bg-purple-50 p-3 text-sm">
      <p><strong>Save draft</strong> keeps your edits for review. <strong>Publish</strong> makes the reviewed pathway settings available to eligible learners.</p>
      {data?.publicationReviewRequired && <p className="mt-2 text-amber-900">Your draft is older than the published settings. You can still save your edits here. In the review, compare your saved draft with the current version before publishing.</p>}
      {cohortId && data?.publicationReviewRequired && data.published && <details className="mt-3" onToggle={e => setReviewPublished(e.currentTarget.open)}>
        <summary className="cursor-pointer font-semibold">Compare current published cohort mappings</summary>
        <div className="mt-2 grid gap-3 xl:grid-cols-3">{data.published.pathways.map(path => <div key={path.id}>
          <h3 className="font-semibold">{path.title}</h3><ul>{selectableModules(path.modules).map(module => <li className="mt-2" key={module.id}>
            {module.title}: {module.catalogueBindings?.map(ref => data.moduleOptions?.find(o => o.moduleId === ref.moduleId)?.name ?? 'Previously mapped curriculum, now unavailable').filter((name, index, names) => names.indexOf(name) === index).join(', ') || 'Unmapped'}
          </li>)}</ul></div>)}</div>
        <button type="button" className={`${btnSecondary} mt-3`} disabled={busy || !reviewPublished} onClick={async () => {
          if (!programme) return;
          setBusy(true);
          try {
            const saved = await request<PathwayDraft>(url, { programme, baseVersion: data.baseVersion,
              draftUpdatedAt: data.draftUpdatedAt, reviewedPublishedFingerprint: data.publishedFingerprint });
            setData(saved); setProgramme(saved.configuration.programmes.find(p => p.id === 'PCP_L6')!);
            setDirty(false); onDirtyChange?.(false); setMessage('Draft retained against the reviewed cohort publication. Previous draft history is preserved. Nothing has been published.');
          } catch (error) { setMessage(error instanceof Error ? error.message : 'Could not save reviewed draft.'); }
          finally { setBusy(false); }
        }}>Keep my draft after this review</button>
      </details>}
      <p className="mt-2">Review this cohort’s saved draft in Enrolment Form Builder, then use “Publish changes”. Existing learner versions are preserved.</p>
      {data?.hasDraft && !dirty && !busy ? <Link className={`${btnSecondary} mt-3 inline-flex`} to="/users/wizard-builder?step=programme-suitability&programme=PCP_L6">Review and publish saved draft</Link>
        : <button type="button" className={`${btnSecondary} mt-3`} disabled>Save your draft before publication review</button>}
    </div>
    {message && <p role="status" className="my-3 rounded-lg bg-purple-50 p-3 text-sm">{message}</p>}
    {!!data?.issues.length && !dirty && <div role="alert" className="my-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm">
      <details><summary className="cursor-pointer font-semibold">Review before publication ({data.issues.length} issues)</summary><ul className="mt-2 list-disc space-y-1 pl-5">{data.issues.map((issue, i) => <li key={i}>{issue}</li>)}</ul></details>
    </div>}
    {!data && !message && <p role="status">Loading pathways…</p>}
    {programme && <fieldset disabled={busy} className="grid min-w-0 gap-4 xl:grid-cols-3">{programme.pathways.filter(p => p.active).map(path => {
      const Icon = path.id === 'chartered' ? Trophy : path.id === 'strategic' ? Landmark : Settings;
      return <section key={path.id} aria-label={path.title} className="min-w-0 overflow-hidden rounded-xl border border-purple-200">
        <header className={`flex items-center gap-3 p-5 text-white ${path.id === 'chartered' ? 'bg-[#94702f]' : 'bg-[#39157d]'}`}><Icon className="shrink-0" size={30} aria-hidden /><div><h3 className="text-lg font-semibold text-white">{path.title}</h3><p className="text-sm">{cohortId ? `6 credits · ${path.id === 'chartered' ? '5 mandatory + 1 optional selection' : '3 mandatory + 2 optional selections'}` : 'All modules included'}</p></div></header>
        <div className="px-3"><ModuleNames modules={path.modules} pathId={path.id} options={data?.moduleNameOptions} moduleOptions={data?.moduleOptions} onChange={modules => updateModules(path.id, modules)} />
          <AddModule cohortScoped={!!cohortId} modules={path.modules} onAdd={module => updateModules(path.id, [...path.modules, module])} /></div>
      </section>;
    })}</fieldset>}
  </section>;
}
