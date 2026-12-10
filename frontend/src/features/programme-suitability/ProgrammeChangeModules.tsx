import { useEffect, useRef, useState } from 'react';
import { useWizard } from '@/pages/users/wizard/WizardContext.helpers';
import { btnPrimary } from '@/pages/users/components/ui';
import { request } from './api';
import { reloadProgrammeWizard } from './programmeChangeApi';
import { ProgrammeModulesView } from './modules/ProgrammeModulesCard';
import { moduleSelectionComplete, selectionFingerprint, type ModulesConfiguration, type ProgrammeModuleSelection } from './modules/configuration';

interface Choices {
  configuration: ModulesConfiguration; configurationVersion: number | null;
  savedSelection: ProgrammeModuleSelection | null; selectionRevision: number; programmeChangeRevision: number;
  editable: boolean; available: boolean; reasons: string[];
  selectionComplete: boolean;
}

/** Existing PCP choice model and rules; deliberately no assignment control. */
export function ProgrammeChangeModules() {
  const { userId, suitability, readOnly, modules, saveIlr, registerPathwayNavigation } = useWizard();
  const enabled = suitability?.state?.selectedProgramme === 'PCP_L6' && suitability.selectionConfirmed && suitability.state.programmeSource === 'catalogue';
  const [data, setData] = useState<Choices | null>(null);
  const [selection, setSelection] = useState<ProgrammeModuleSelection>();
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const wholePathway = data?.configuration.programmes.find(p => p.id === 'PCP_L6')?.pathwaySelectionMode === 'whole_pathway';
  const saving = useRef(false);
  const [awaitingRefresh, setAwaitingRefresh] = useState(false);
  const url = `/enrolment_api/programme-suitability/apprenticeship/${userId}/pathway-choices/`;
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    void request<Choices>(url).then(result => {
      if (active) { setData(result); setSelection(result.savedSelection ?? undefined); }
    }).catch(reason => { if (active) setMessage(reason instanceof Error ? reason.message : 'Could not load pathway choices.'); });
    return () => { active = false; };
  }, [enabled, url]);
  const persist = async (targetSlug?: string, afterSave?: () => Promise<void>) => {
    if (!data) throw new Error('Pathway choices are still loading. Please retry.');
    if (awaitingRefresh) {
      // The academic preference already saved; retry only its Next receipt.
      // Sending the pre-change wizard draft again would fail generation checks.
      if (targetSlug) await afterSave?.();
      reloadProgrammeWizard(targetSlug);
      return true;
    }
    if (targetSlug && data.selectionComplete && selectionFingerprint(selection) === selectionFingerprint(data.savedSelection ?? undefined)) return false;
    if (readOnly || !data.editable) throw new Error(data.reasons.join(' ') || 'These pathway choices cannot be changed.');
    if (!selection || !moduleSelectionComplete(data.configuration, selection, data.configurationVersion)) {
      throw new Error(wholePathway ? 'Choose a pathway before continuing. All its modules are included.' : 'Choose a pathway and its required optional modules to reach six credits before continuing.');
    }
    if (saving.current) throw new Error('Your pathway preferences are being saved. Please wait.');
    saving.current = true; setBusy(true); setMessage('');
    try {
      // Drain earlier wizard saves before changing the assessment generation.
      // The reload then discards stale evidence/requests before loading KSBs.
      await saveIlr();
      const saved = await request<{ selection: ProgrammeModuleSelection; selectionRevision: number; changed: boolean }>(url,
        { ...selection, expectedRevision: data.selectionRevision, programmeChangeRevision: data.programmeChangeRevision });
      setSelection(saved.selection); setData({ ...data, savedSelection: saved.selection, selectionRevision: saved.selectionRevision, selectionComplete: true });
      modules?.retry(); setMessage('Pathway preferences saved. Complete Skills Radar for these modules.');
      if (saved.changed || targetSlug) setAwaitingRefresh(true);
      // The narrow progress write reads the newly committed programme generation;
      // never re-save the old wizard answers after changing pathway.
      if (targetSlug) await afterSave?.();
      if (saved.changed || targetSlug) reloadProgrammeWizard(targetSlug);
      return Boolean(saved.changed || targetSlug);
    } catch (reason) {
      setMessage(reason instanceof Error ? reason.message : 'Could not save pathway preferences.');
      throw reason;
    } finally { saving.current = false; setBusy(false); }
  };
  useEffect(() => {
    if (enabled && !readOnly) return registerPathwayNavigation?.(persist);
  }, [enabled, readOnly, data, selection, saveIlr, registerPathwayNavigation, modules?.retry, url, awaitingRefresh]);
  if (!enabled) return null;
  return <section className="mt-4" aria-label="PCP pathway preferences">
    <p className="mt-1 text-sm">{wholePathway ? 'Choose one pathway. All the modules listed in it are included.' : 'Choose using the published pathway and credit rules.'}</p>
    {data?.configuration.programmes.find(p => p.id === 'PCP_L6')?.catalogueCohortName && <p className="mb-3 font-semibold">Home cohort: {data.configuration.programmes.find(p => p.id === 'PCP_L6')?.catalogueCohortName}</p>}
    {data && <ProgrammeModulesView configuration={data.configuration} programmeId="PCP_L6" version={data.configurationVersion}
      selection={selection} onChange={setSelection} readOnly={readOnly || busy || awaitingRefresh || !data.editable} />}
    {data?.reasons.map(reason => <p key={reason} role="status" className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">{reason}</p>)}
    {data?.editable && !readOnly && <p className="mt-3 text-sm">{wholePathway ? 'Choose your pathway, then press Next to save.' : 'Choose your pathway and optional modules, then press Next to save.'} Skills Radar will use the matching Programme Structure modules and KSBs from your home cohort.</p>}
    {data?.editable && !readOnly && <button type="button" className={`${btnPrimary} mt-3`} disabled={busy || !selection || !moduleSelectionComplete(data.configuration, selection, data.configurationVersion)} onClick={async () => {
      try { await persist(); } catch { /* The inline error preserves the choices for retry. */ }
    }}>{busy ? 'Saving pathway preferences…' : 'Save pathway preferences'}</button>}
    {message && <p role="status" className="mt-2 text-sm">{message}</p>}
  </section>;
}
