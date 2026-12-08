import { Fragment, Suspense, lazy, useId, useState } from 'react';
import { useWizard } from '@/pages/users/wizard/WizardContext.helpers';
import { btnSecondary } from '@/pages/users/components/ui';
import { completion, selectionConfirmed } from '../useSuitability';
import type { ProgrammeId } from '../types';
import { ordered, isModuleGroup, selectableModules, selectedModuleIds, mandatoryIds, pathwaySelectionError, selectionFingerprint, moduleSelectionComplete, type ProgrammeModule, type ProgrammeModuleSelection, type ModulesConfiguration, type HomeCohort } from './configuration';
import { useModuleSelectionSave } from './useModuleSelectionSave';
import { useModulesConfiguration } from './useModulesConfiguration';
import { schedulingPreviewEnabled } from './schedulingPreviewMode';
import type { ScheduleContext } from './useModuleSchedules';
import { LmsAssignedModules } from './LmsAssignedModules';
import { CohortModuleConfirmation } from './CohortModuleConfirmation';
import { Settings, Landmark, Trophy } from 'lucide-react';

const SchedulingTimeline = lazy(() => import('./ModuleSchedulingPreview'));

function ModuleTable({ modules, selected = [], disabled = true, limitReached = false, onToggle, durationUnit = 'sessions', wholePathway = false }: {
  modules: ProgrammeModule[]; selected?: string[]; disabled?: boolean; limitReached?: boolean; onToggle?: (id: string) => void;
  durationUnit?: 'sessions' | 'weeks';
  wholePathway?: boolean;
}) {
  const tableId = useId();
  // Keep group row headers scoped to their own children, not later root modules.
  const sections: ProgrammeModule[][] = [];
  for (const item of ordered(modules).filter((module) => module.active)) {
    const previous = sections[sections.length - 1];
    if (!previous || isModuleGroup(item) || isModuleGroup(previous[0])) sections.push([item]);
    else previous.push(item);
  }
  const rows = (items: ProgrammeModule[], nested = false) => ordered(items).filter((item) => item.active).map((item) => <Fragment key={item.id}>
    {isModuleGroup(item) ? <tr className="border-t border-foreground-200 bg-primary-50/50">
      <th id={`${tableId}-${item.id}`} scope="rowgroup" colSpan={2} className="py-3 pl-5 pr-3 font-semibold text-foreground-800">
        {item.title}{item.description && <span className="mt-1 block text-xs font-normal text-foreground-600">{item.description}</span>}
      </th>
    </tr> :
    <tr className="border-t border-foreground-100 align-top">
      <td className={`py-3 pr-3 ${nested ? 'pl-5' : ''}`}>
        <label className={`flex items-start gap-2 ${nested ? 'ml-3 border-l-2 border-primary-200 pl-3' : ''}`}>
          {item.selectable && onToggle && <input type="checkbox" className="mt-1 shrink-0 accent-primary-500" disabled={disabled || item.isMandatory || (limitReached && !selected.includes(item.id))}
            aria-label={item.title} checked={selected.includes(item.id)} onChange={() => onToggle(item.id)} />}
          <span className="min-w-0 [overflow-wrap:anywhere]">{item.title}
            {item.isMandatory && !wholePathway && <span className="ml-2 inline-block rounded bg-primary-100 px-1.5 py-0.5 text-xs font-medium text-primary-800">Mandatory</span>}
            {item.description && <span className="mt-1 block text-xs font-normal text-foreground-600">{item.description}</span>}
            {item.credits !== undefined && !wholePathway && <span className="mt-1 block text-xs font-normal text-foreground-500">{item.credits} {item.credits === 1 ? 'credit' : 'credits'}</span>}
          </span>
        </label>
      </td>
      <td className="py-3 text-right text-foreground-600">{item[durationUnit] == null ? '—' : `${item[durationUnit]} ${durationUnit === 'weeks' ? 'Weeks' : 'Sessions'}`}</td>
    </tr>}
    {item.items && rows(item.items, true)}
  </Fragment>);
  return <table className="w-full text-left text-sm">
    <thead><tr><th scope="col" className="pb-2 pr-3 font-medium">Module</th><th scope="col" className="pb-2 text-right font-medium">{durationUnit === 'weeks' ? 'Weeks' : 'Sessions'}</th></tr></thead>
    {sections.map((section, index) => <tbody key={section[0].id}
      aria-labelledby={isModuleGroup(section[0]) ? `${tableId}-${section[0].id}` : undefined}
      className={index > 0 && isModuleGroup(sections[index - 1][0])
        ? '[&>tr:first-child>td]:border-t-2 [&>tr:first-child>td]:border-primary-200 [&>tr:first-child>td]:pt-5' : undefined}>
      {rows(section)}
    </tbody>)}
  </table>;
}

/** Shared by real learner rendering and a fully local administration preview. */
export function ProgrammeModulesView({ configuration, programmeId, selection, onChange, readOnly = false, version, homeCohort, showHomeCohort = false, schedulingPreview = false, scheduleContext, catalogueView = false, cohortName }: {
  configuration: ModulesConfiguration; programmeId: ProgrammeId; selection?: ProgrammeModuleSelection;
  onChange?: (next: ProgrammeModuleSelection) => void; readOnly?: boolean; version?: number | null;
  homeCohort?: HomeCohort; showHomeCohort?: boolean;
  schedulingPreview?: boolean;
  scheduleContext?: ScheduleContext;
  catalogueView?: boolean;
  cohortName?: string | null;
}) {
  const programme = configuration.programmes.find((p) => p.id === programmeId);
  if (!programme) return null;
  const pcp = programmeId === 'PCP_L6';
  const wholePathway = programme.pathwaySelectionMode === 'whole_pathway';
  const liveLmsModules = showHomeCohort && homeCohort?.programmeId === programmeId && homeCohort.source === 'lms';
  const showSchedulingPreview = import.meta.env.DEV && schedulingPreview;
  const paths = ordered(programme.pathways).filter((p) => p.active);
  const columns = paths.length === 1 ? '' : paths.length === 2 || paths.length === 4 ? 'lg:grid-cols-2' : 'lg:grid-cols-3';
  return <section aria-label="Programme Modules" className={`mt-6 rounded-xl border border-primary-200 bg-background-50 p-4 md:p-5 ${pcp ? 'max-w-7xl' : 'max-w-3xl'}`}>
    <h3 className="text-lg font-semibold">{pcp && !catalogueView ? 'Choose your pathway' : 'Programme Modules'}</h3>
    <p className="mt-1 text-sm text-foreground-600">These are the modules for your selected programme.</p>
    <p className="mb-5 mt-2 text-sm font-semibold text-primary-700"><span>{programme.title}</span>{catalogueView && <span className="ml-2 inline-block">· Cohort: {cohortName || 'Not assigned'}</span>}</p>
    {!catalogueView && liveLmsModules && <LmsAssignedModules home={homeCohort} />}
    {catalogueView ? (programme.modules.length ? <ModuleTable modules={programme.modules} durationUnit="weeks" /> : <p role="status" className="text-sm text-foreground-600">No modules have been added to this programme yet.</p>) : showSchedulingPreview ? <Suspense fallback={<p role="status">Loading scheduling preview…</p>}><SchedulingTimeline programme={programme} selection={selection} homeCohort={homeCohort} samplePreview /></Suspense> : !pcp ? (liveLmsModules ? null : <ModuleTable modules={programme.modules} />) : <div role="radiogroup" aria-label="Project Controls Professional pathway" className={`grid gap-4 ${columns}`}>
      {paths.map((pathway) => {
        const Icon = pathway.id === 'chartered' ? Trophy : pathway.id === 'strategic' ? Landmark : Settings;
        const active = selection?.programme === 'PCP_L6' && selection.pathway === pathway.id;
        const selected = selectedModuleIds(selection, pathway);
        const mandatory = mandatoryIds(pathway);
        const optionalCount = selected.filter((id) => !mandatory.includes(id)).length;
        const selectionError = active && !readOnly ? pathwaySelectionError(pathway, selected) : '';
        const credits = selectableModules(pathway.modules).filter((m) => selected.includes(m.id)).reduce((total, m) => total + (m.credits ?? 0), 0);
        const toggleOptional = (id: string) => {
          if (mandatory.includes(id) || (!selected.includes(id) && pathway.requiredOptionalModulesCount != null && optionalCount >= pathway.requiredOptionalModulesCount)) return;
          onChange?.({ programme: 'PCP_L6', pathway: pathway.id, configurationVersion: version,
            modulesByPathway: { ...(selection?.modulesByPathway ?? {}),
              [pathway.id]: selected.includes(id) ? selected.filter((key) => key !== id) : [...selected, id] } });
        };
        return <section key={pathway.id} aria-label={pathway.title}
          className={`min-w-0 rounded-xl border p-4 ${active ? 'border-primary-400 bg-primary-50/50' : 'border-foreground-200 bg-background-50'}`}>
          <label className={`relative -mx-4 -mt-4 flex min-h-28 items-start gap-3 rounded-t-xl p-4 pr-12 text-base font-semibold text-white ${pathway.id === 'chartered' ? 'bg-[#94702f]' : 'bg-[#39157d]'}`}>
            <Icon className="mt-1 shrink-0" aria-hidden /><span>{pathway.title}</span>
            <input type="radio" name="pcp-module-pathway" aria-label={pathway.title} className="absolute right-4 top-5 h-5 w-5 accent-purple-500" checked={active}
              disabled={readOnly || !onChange} onChange={() => onChange?.({ programme: 'PCP_L6', pathway: pathway.id, configurationVersion: version,
                modulesByPathway: { ...(selection?.programme === 'PCP_L6' ? selection.modulesByPathway ?? {} : {}),
                  [pathway.id]: wholePathway ? mandatory : [...new Set([...(selection?.modulesByPathway[pathway.id] ?? []), ...mandatory])] } })} />
          </label>
          {pathway.description && <p className="mt-2 rounded-lg bg-primary-50/50 p-3 text-sm leading-relaxed text-foreground-600">{pathway.description}</p>}
          {pathway.subtitle && !wholePathway && <p className="mt-2 text-xs text-foreground-600">{pathway.subtitle}</p>}
          {pathway.recognition && <p className="mt-2 rounded bg-primary-50 p-2 text-xs text-primary-700">{pathway.recognition}</p>}
          {wholePathway && <p className="mt-2 text-sm">All modules in this pathway are included.</p>}
          {!wholePathway && pathway.targetCredits !== null && <p className="mt-2 text-xs text-foreground-600">Target credits: {pathway.targetCredits}</p>}
          {!wholePathway && pathway.requiredOptionalModulesCount != null && <p className="mt-2 text-xs text-foreground-600">Select exactly {pathway.requiredOptionalModulesCount} optional modules.</p>}
          {!wholePathway && active && <p className="mt-2 text-xs font-medium text-primary-700">Selected credits: {credits}</p>}
          {selectionError && <p role="status" className="mt-2 text-xs text-amber-800">{selectionError}</p>}
          <div className="mt-4"><ModuleTable modules={pathway.modules} selected={selected} disabled={!active || readOnly || !onChange || !pathway.allowModuleSelection}
            limitReached={pathway.requiredOptionalModulesCount != null && optionalCount >= pathway.requiredOptionalModulesCount}
            onToggle={wholePathway ? undefined : toggleOptional} wholePathway={wholePathway} /></div>
        </section>;
      })}
      {paths.length === 0 && <p className="text-sm text-foreground-600">No pathways are currently available.</p>}
    </div>}
    {!catalogueView && showHomeCohort && !showSchedulingPreview && <div className="mt-6 border-t border-primary-100 pt-5" data-module-timeline>
      <Suspense fallback={<p role="status">Loading module timeline…</p>}><SchedulingTimeline programme={programme} selection={selection} homeCohort={homeCohort} scheduleContext={scheduleContext} /></Suspense>
    </div>}
  </section>;
}

function SavedModules({ configuration, programmeId, version, previewOnly = false, homeCohort }: { configuration: ModulesConfiguration; programmeId: ProgrammeId; version: number | null; previewOnly?: boolean; homeCohort?: HomeCohort }) {
  const { readOnly, hydrated, userId, isCommercial } = useWizard();
  const { selection, status, error, update, retry } = useModuleSelectionSave();
  const [cohortConfirmed, setCohortConfirmed] = useState(false);
  const [cohortConfirming, setCohortConfirming] = useState(false);
  const path = configuration.programmes.find((p) => p.id === programmeId)?.pathways.find((p) => p.id === selection?.pathway);
  const reviewed: ProgrammeModuleSelection | undefined = selection && path ? { ...selection, configurationVersion: version,
    modulesByPathway: { ...selection.modulesByPathway, [path.id]: selectedModuleIds(selection, path) } } : undefined;
  const canSaveReview = reviewed && moduleSelectionComplete(configuration, reviewed, version) && selectionFingerprint(reviewed) !== selectionFingerprint(selection);
  return <>
    {selection && selection.configurationVersion !== version && !(version === 0 && selection.configurationVersion === undefined) &&
      <p role="status" className="mt-4 text-sm text-amber-800">Published module settings have changed. Review your choices and save them before continuing.</p>}
    <ProgrammeModulesView configuration={configuration} programmeId={programmeId} version={version} selection={selection} homeCohort={homeCohort} showHomeCohort={!previewOnly}
      onChange={previewOnly ? undefined : programmeId === 'PCP_L6' ? update : undefined} readOnly={previewOnly || readOnly || !hydrated || cohortConfirmed || cohortConfirming}
      scheduleContext={previewOnly ? undefined : { id: userId, kind: isCommercial ? 'commercial' : 'apprenticeship' }} />
    {!readOnly && canSaveReview && <button type="button" className={`${btnSecondary} mt-3`} disabled={status === 'saving' || !hydrated}
      onClick={() => update(reviewed)}>Save reviewed module selection</button>}
    {!previewOnly && !readOnly && programmeId === 'PCP_L6' && <p role="status" aria-live="polite" className="mt-3 text-xs text-foreground-600">
      {status === 'saving' ? 'Saving…' : status === 'saved' ? 'All changes saved.' : status === 'error' ? 'Unable to save changes. Retry.' : 'Choose a pathway, then choose your modules. Your choices save automatically.'}
    </p>}
    {status === 'error' && <div role="alert" className="mt-3 text-sm text-red-700"><p>{error}</p>
      <button type="button" className={`${btnSecondary} mt-2`} onClick={retry}>Retry saving module choices</button>
    </div>}
    {!previewOnly && programmeId === 'PCP_L6' && selection && moduleSelectionComplete(configuration, selection, version) &&
      <CohortModuleConfirmation context={{ id: userId, kind: isCommercial ? 'commercial' : 'apprenticeship' }}
        selection={selection} saving={status === 'saving' || status === 'error'} readOnly={readOnly || !hydrated}
        onConfirmed={setCohortConfirmed} onBusy={setCohortConfirming} />}
  </>;
}

export function ProgrammeModulesCard() {
  const { suitability, userId, isCommercial, modules, draft } = useWizard();
  const state = suitability?.state;
  const confirmed = selectionConfirmed(state ?? null);
  const resolvedProgramme = state?.selectedProgramme || modules?.data?.selectedProgramme;
  const preview = Boolean(resolvedProgramme && completion(state) === 'SUBMITTED');
  const fallback = useModulesConfiguration(isCommercial ? 'commercial' : 'apprenticeship', userId, (confirmed || preview) && !modules);
  const { data, error, retry } = modules ?? fallback;
  if (!resolvedProgramme) return null;
  if (!confirmed && !preview) return <p role="status" className="mt-6 text-sm text-foreground-600">Confirm your programme selection to load its modules.</p>;
  if (error) return <div role="alert" className="mt-6 text-sm text-red-700">{error}<button type="button" className={`${btnSecondary} ml-3`} onClick={retry}>Retry loading modules</button></div>;
  if (!data) return <p role="status" className="mt-6 text-sm">Loading programme modules…</p>;
  if (data.source === 'programme_catalogue') {
    if (resolvedProgramme === 'PCP_L6') return null;
    if (!data.catalogueProgramme || data.catalogueProgramme.id !== resolvedProgramme) return <div role="alert" className="mt-6 text-sm text-red-700">
      The selected programme could not be loaded from Programme Structure.
      <button type="button" className={`${btnSecondary} ml-3`} onClick={retry}>Retry loading modules</button>
    </div>;
    return <ProgrammeModulesView configuration={{ schemaVersion: 1, programmes: [data.catalogueProgramme] }}
      programmeId={resolvedProgramme} cohortName={data.assignedCohortName} catalogueView readOnly />;
  }
  // Bypass the save-queue component entirely: sample session clicks cannot enqueue writes.
  if (confirmed && schedulingPreviewEnabled()) return <ProgrammeModulesView configuration={data.configuration} programmeId={resolvedProgramme}
    version={data.configurationVersion} selection={draft.programmeModules} homeCohort={data.homeCohort} showHomeCohort schedulingPreview readOnly />;
  return <SavedModules key={userId} configuration={data.configuration} programmeId={resolvedProgramme} version={data.configurationVersion} previewOnly={!confirmed} homeCohort={data.homeCohort} />;
}
