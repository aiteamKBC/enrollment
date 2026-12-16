import { useCallback, useEffect, useRef, useState } from 'react';
import type { EnrolmentBoard } from '@/pages/users/types';
import { EmploymentStatusCard } from '@/pages/users/components/EmploymentStatusCard';
import { EducationLevelDateCard } from '@/pages/users/components/EducationLevelDateCard';
import { WizardProvider } from '@/pages/users/wizard/WizardContext';
import { useWizard } from '@/pages/users/wizard/WizardContext.helpers';
import IlrLearnerDetails from '@/pages/users/wizard/steps/IlrLearnerDetails';
import ExtendedIlr from '@/pages/users/wizard/steps/Ilr';
import { btnPrimary, btnSecondary } from '@/pages/users/components/ui';
import { fetchLearnerEpisodes, type LearnerAdminPreview, type LearnerEpisode } from './api';
import { ReportingAdmin } from './ReportingAdmin';
import { FormSkeleton, SkeletonRegion } from '@/components/feature/Skeletons';

type EditTab = 'ilr' | 'admin' | 'extended';
const section = 'rounded-2xl border border-foreground-200/70 bg-background-50 p-4 shadow-sm sm:p-5';
const ukDate = (value?: string | null) => value && /^\d{4}-\d{2}-\d{2}$/.test(value)
  ? new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${value}T12:00:00Z`))
  : value || '';

function WizardSectionContent({ tab }: { tab: 'ilr' | 'extended' }) {
  const { hydrated, saveIlr, ilrSaving, ilrSavedAt, ilrLegacyReadOnly, ilrFinalisedAt } = useWizard();
  const [feedback, setFeedback] = useState('');
  return <div className={section}>
    <div className="mb-5 flex flex-wrap items-center justify-between gap-3 border-b border-foreground-100 pb-4">
      <div><h3 className="font-heading text-[16px] font-semibold text-foreground-900">{tab === 'ilr' ? 'ILR learner details' : 'Extended ILR'}</h3>
        <p className="mt-1 text-[12px] text-foreground-600">Saved with the existing enrolment ILR record and validation.</p></div>
      <button type="button" className={btnPrimary} disabled={!hydrated || ilrSaving || Boolean(ilrFinalisedAt || ilrLegacyReadOnly)} onClick={async () => {
        setFeedback('');
        try { await saveIlr(); setFeedback('Saved to the existing ILR record.'); }
        catch (error) { setFeedback(error instanceof Error ? error.message : 'Could not save the ILR record.'); }
      }}>{ilrSaving ? 'Saving…' : 'Save ILR details'}</button>
    </div>
    {feedback && <p role="status" className="mb-4 text-[12px] text-foreground-700">{feedback}</p>}
    {ilrSavedAt && <p className="mb-4 text-[11px] text-foreground-500">Last saved {new Date(ilrSavedAt).toLocaleString()}</p>}
    {ilrFinalisedAt || ilrLegacyReadOnly ? <p className="mb-4 rounded-lg bg-amber-50 p-3 text-[12px] text-amber-900">This signed ILR is protected. Its existing values remain available to review.</p> : null}
    {!hydrated ? <SkeletonRegion label="Loading ILR answers"><FormSkeleton fields={6} /></SkeletonRegion>
      : <fieldset disabled={Boolean(ilrFinalisedAt || ilrLegacyReadOnly)} className="min-w-0">
        {tab === 'ilr' ? <IlrLearnerDetails /> : <ExtendedIlr />}
      </fieldset>}
  </div>;
}

function BaseHistory({ episodes }: { episodes: LearnerEpisode[] }) {
  return <section className="space-y-3 text-[12px]"><h4 className="font-heading text-[14px] font-semibold">Learner episode history</h4>
    <p className="text-foreground-600">Official validation and XML use the sealed reporting revision.</p>
    {episodes.length ? episodes.map(episode => <div key={episode.id} className="rounded-lg border border-foreground-100 p-3">
      <strong>Episode {episode.episode_number} · {episode.collection_year}</strong>
      <p className="mt-1">Start {ukDate(episode.learning_start_date) || 'not recorded'} · {episode.status} · Template version {episode.template_version_number ?? 'not recorded'}</p>
      <ul className="mt-2 space-y-1">{episode.aims.map(aim => <li key={aim.id}>
        {aim.aim_type === '1' ? 'Programme' : 'Component'} aim {aim.aim_seq_number} · {aim.learn_aim_ref}
        {aim.learn_aim_title ? ` · ${aim.learn_aim_title}` : ''}
      </li>)}</ul>
      {episode.history.length > 0 && <details className="mt-2"><summary className="cursor-pointer font-semibold">Source events ({episode.history.length})</summary>
        <ol className="mt-2 space-y-1">{episode.history.map((event, index) => <li key={`${event.occurred_at}:${index}`}>
          {event.event_type.replaceAll('_', ' ')} · {new Date(event.occurred_at).toLocaleString('en-GB')} · {event.actor} · {event.reason}
        </li>)}</ol></details>}</div>) : <p>No base episode has been recorded.</p>}
  </section>;
}

function ReadOnlyHistory({ episodes }: { episodes: LearnerEpisode[] }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const element = ref.current; if (open) element?.showModal();
    return () => { if (element?.open) element.close(); }; }, [open]);
  return <section className={section}><button type="button" className={btnSecondary}
    onClick={() => setOpen(true)}>Show History</button>
    {open && <dialog ref={ref} aria-label="Reporting history" onCancel={() => setOpen(false)}
      className="w-[min(94vw,44rem)] max-h-[90vh] rounded-2xl border border-foreground-200 bg-background-50 p-0 shadow-2xl backdrop:bg-foreground-900/40">
      <div className="max-h-[90vh] overflow-y-auto p-5 sm:p-6"><div className="mb-4 flex justify-end">
        <button type="button" className={btnSecondary} onClick={() => setOpen(false)}>Close</button></div>
        <BaseHistory episodes={episodes} /></div>
    </dialog>}
  </section>;
}

export function AdminPanel({ learnerId, canEditAdmin, onViewEvidence, onOpenIlr, onboardingStatus, sourceKey }: { learnerId: string;
  canEditAdmin: boolean; onViewEvidence: () => void; onOpenIlr: () => void; onboardingStatus: string;
  sourceKey: string }) {
  const [episodes, setEpisodes] = useState<LearnerEpisode[]>([]);
  const [preview, setPreview] = useState<LearnerAdminPreview | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshKey, setRefreshKey] = useState(0);
  const [error, setError] = useState('');
  const reload = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    try { const result = await fetchLearnerEpisodes(learnerId, signal, '2026-27', canEditAdmin);
      if (!signal?.aborted) { setEpisodes(result.episodes); setPreview(result.preview || null); setError(''); } }
    catch (value) { if (!signal?.aborted) { setPreview(null); setEpisodes([]);
      setError(value instanceof Error ? value.message : 'Base episode history unavailable.'); } }
    finally { if (!signal?.aborted) setLoading(false); }
  }, [learnerId, canEditAdmin]);
  useEffect(() => { const controller = new AbortController(); void reload(controller.signal); return () => controller.abort(); }, [reload, sourceKey]);
  useEffect(() => {
    const whenVisible = () => { if (document.visibilityState === 'visible') {
      setRefreshKey(value => value + 1); void reload();
    } };
    document.addEventListener('visibilitychange', whenVisible);
    return () => document.removeEventListener('visibilitychange', whenVisible);
  }, [reload]);
  const history = <BaseHistory episodes={episodes} />;
  return canEditAdmin ? <div className="space-y-4">
    {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-[12px] text-red-800">{error}</p>}
    <ReportingAdmin key={sourceKey} learnerId={learnerId} onViewEvidence={onViewEvidence} supplementary={history}
      onOpenIlr={onOpenIlr} preview={preview} onboardingStatus={onboardingStatus}
      refreshKey={refreshKey} onChanged={() => reload()} baseEpisodes={episodes} episodesLoading={loading} episodesLoaded={!loading && !error} />
  </div>
    : error ? <section className={section}>{error}</section> : <ReadOnlyHistory episodes={episodes} />;
}

export function LearnerIlrProfile({ board, canEditAdmin = false }: {
  board: EnrolmentBoard; canEditAdmin?: boolean;
}) {
  const [tab, setTab] = useState<EditTab>('ilr');
  const sourceKey = [board.programme.name, board.programme.cohort, board.programme.status,
    board.programme.onboardingStatus, board.programme.learnerStartDate, board.programme.learnerEndDate,
    board.programme.startDate, board.programme.endDate, board.trainingPlanReview?.reportId].join('|');
  return <div className="space-y-4"><div className="flex items-center gap-2 rounded-xl border border-foreground-200 bg-background-100 p-1.5"><div role="tablist" aria-label="ILR sections" className="flex min-w-0 flex-1 gap-1 overflow-x-auto">
      {([['ilr', 'ILR'], ['admin', 'Admin'], ['extended', 'Extended ILR']] as const).map(([id, title]) => <button key={id} type="button" role="tab" aria-selected={tab === id}
        onClick={() => setTab(id)} className={`shrink-0 rounded-lg px-4 py-2 text-[13px] font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-500 ${tab === id ? 'bg-primary-700 text-white shadow-sm' : 'text-foreground-600 hover:text-foreground-900'}`}>{title}</button>)}</div>
      </div>
      <div role="tabpanel" className={tab === 'admin' ? 'min-w-0' : 'hidden'}>{tab === 'admin' && <AdminPanel learnerId={board.user.id}
        canEditAdmin={canEditAdmin} onViewEvidence={() => setTab('extended')} onOpenIlr={() => setTab('ilr')}
        onboardingStatus={board.programme.onboardingStatus} sourceKey={sourceKey} />}</div>
      <WizardProvider userId={board.user.id} board={board} readOnlyLearnerSteps>
        <div role="tabpanel" className={tab === 'admin' ? 'hidden' : 'min-w-0'}>{tab !== 'admin' && <>
          <WizardSectionContent tab={tab} />
          {tab === 'ilr' && canEditAdmin && <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-2">
            <EducationLevelDateCard kind="apprenticeship" learnerId={board.user.id} />
            <EmploymentStatusCard kind="apprenticeship" learnerId={board.user.id} />
          </div>}
        </>}</div>
      </WizardProvider>
  </div>;
}
