import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { btnPrimary, btnSecondary } from '@/pages/users/components/ui';
import { LearnerReadError, readLearnerJson } from '@/api/learnerRead';
import { RowsSkeleton } from '@/components/feature/Skeletons';
import { createLearnerEpisode, fetchLearnerEpisodes, type LearnerAdminPreview, type LearnerEpisode } from './api';
import { createReportingProfile, fetchReportingProfile, fetchReportingProviders, fetchQaState,
  fetchDiagnosticStatus, fetchReportingBatchPreview, generateDiagnosticXml, openReportingCorrection,
  fetchReportingSources, reconcileReportingSources, runReportingValidation, sealReportingCorrection, submitQaDecision,
  type DiagnosticStatus, type QaState, type ReportingBatchPreview, type ReportingProfile } from './reportingAdminApi';
import { ReportingReadiness } from './ReportingReadiness';
import { ReportingAdminOverview } from './ReportingAdminOverview';
import { ReportingActions } from './ReportingActions';
import { ReportingContextEditor } from './ReportingContextEditor';

const section = 'rounded-2xl border border-foreground-200/70 bg-background-50 p-4 shadow-sm sm:p-5';
const input = 'w-full rounded-xl border border-foreground-200 bg-background-50 px-3 py-2 text-[13px] text-foreground-900 focus:border-primary-400 focus:outline-none focus:ring-2 focus:ring-primary-100';

function FirstRevisionDialog({ needsEpisode, onClose, onCreate, busy, error }: {
  needsEpisode: boolean; onClose: () => void; onCreate: (date: string, reason: string) => Promise<void>;
  busy: boolean; error: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [date, setDate] = useState('');
  const [reason, setReason] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [commencementConfirmed, setCommencementConfirmed] = useState(false);
  useEffect(() => { const element = ref.current; element?.showModal(); return () => { if (element?.open) element.close(); }; }, []);
  return <dialog ref={ref} aria-label="Set up learner reporting revision" onCancel={onClose}
    className="w-[min(94vw,36rem)] rounded-2xl border border-foreground-200 bg-background-50 p-5 shadow-2xl backdrop:bg-foreground-900/40">
    <form onSubmit={event => { event.preventDefault(); if (needsEpisode && (!confirmed || !commencementConfirmed)) return;
      void onCreate(date, reason); }} className="space-y-4">
      <h3 className="font-heading text-[17px] font-semibold">Set up learner reporting revision</h3>
      {needsEpisode && <><p className="text-[12px] text-foreground-600">Confirm the placement and prior return history before creating the first programme episode.</p>
        <label className="block text-[12px] font-medium">Confirmed learning start date<input required type="date" className={`${input} mt-1`}
          value={date} onChange={event => setDate(event.target.value)} /></label>
        <label className="flex items-start gap-2 text-[12px]"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />
          I checked prior ILR returns and confirmed this is a new episode without previously reported aim identifiers.</label>
        <label className="flex items-start gap-2 text-[12px]"><input type="checkbox" checked={commencementConfirmed} onChange={event => setCommencementConfirmed(event.target.checked)} />
          I confirmed from the learner's evidence that learning actually commenced on the date above.</label></>}
      <label className="block text-[12px] font-medium">Reason and evidence of source review<textarea required className={`${input} mt-1`} rows={2}
        value={reason} onChange={event => setReason(event.target.value)} /></label>
      {error && <p role="alert" className="text-[12px] text-red-700">{error}</p>}
      <div className="flex justify-end gap-2"><button type="button" className={btnSecondary} onClick={onClose}>Cancel</button>
        <button className={btnPrimary} disabled={busy || !reason.trim() || (needsEpisode && (!date || !confirmed || !commencementConfirmed))}>Continue to review</button></div>
    </form>
  </dialog>;
}

export function ReportingAdmin({ learnerId, year = '2026-27', onViewEvidence = () => {}, onOpenIlr = () => {}, supplementary,
  preview = null, onboardingStatus, refreshKey = 0, onChanged = () => {}, baseEpisodes, episodesLoading = false, episodesLoaded = false }: {
  learnerId: string; year?: string; onViewEvidence?: () => void; onOpenIlr?: () => void;
  preview?: LearnerAdminPreview | null; onboardingStatus?: string; supplementary?: ReactNode;
  refreshKey?: number; onChanged?: () => void; baseEpisodes?: LearnerEpisode[]; episodesLoading?: boolean; episodesLoaded?: boolean;
}) {
  const [profile, setProfile] = useState<ReportingProfile | null>(null);
  const [accessDenied, setAccessDenied] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [providers, setProviders] = useState<{ id: string; legal_name: string; ukprn: number | null }[]>([]);
  const [providerId, setProviderId] = useState('');
  const [qaState, setQaState] = useState<QaState | null>(null);
  const [diagnosticStatus, setDiagnosticStatus] = useState<DiagnosticStatus | null>(null);
  const [batchPreview, setBatchPreview] = useState<ReportingBatchPreview | null>(null);
  const [identityEvidenceCount, setIdentityEvidenceCount] = useState<number | null>(null);
  const [showChecks, setShowChecks] = useState(false);
  const [target, setTarget] = useState<string | null>(null);
  const [showFirstRevision, setShowFirstRevision] = useState(false);
  const [fetchedEpisodes, setFetchedEpisodes] = useState<LearnerEpisode[] | null>(null);
  const fetchOwnEpisodes = baseEpisodes === undefined;
  const yearEpisodes = (baseEpisodes === undefined ? fetchedEpisodes : episodesLoaded ? baseEpisodes : null)
    ?.filter(episode => episode.collection_year === year);
  const hasBaseEpisode = yearEpisodes ? yearEpisodes.length > 0 : null;
  const baseEpisodeStart = yearEpisodes?.length === 1 ? yearEpisodes[0].learning_start_date : null;
  const entry = !profile?.candidate && !profile?.open_draft && yearEpisodes?.length === 1 && yearEpisodes[0].status === 'draft'
    ? yearEpisodes[0] : undefined;
  const needsCommencement = !hasBaseEpisode || Boolean(entry && !baseEpisodeStart);
  const episodeCreationKey = useRef(crypto.randomUUID());
  const reload = useCallback(async (signal?: AbortSignal) => {
    try {
      setQaState(null); setDiagnosticStatus(null);
      const result = await fetchReportingProfile(learnerId, year, signal);
      if (signal?.aborted) return;
      setProfile(result.profile); setBatchPreview(null); setAccessDenied(false); setError('');
      const batch = await fetchReportingBatchPreview(learnerId, year).catch(() => null);
      if (signal?.aborted) return;
      setBatchPreview(batch);
      if (result.profile?.candidate) {
        const diagnostic = await fetchDiagnosticStatus(learnerId, year).catch(() => null);
        if (signal?.aborted) return;
        const qa = diagnostic ?? await fetchQaState(learnerId, year).catch(() => null);
        if (signal?.aborted) return;
        const current = qa?.status && qa.candidate?.id === result.profile.candidate.id
          && qa.candidate.sha256 === result.profile.candidate.sha256;
        setDiagnosticStatus(current && !result.profile.open_draft ? diagnostic : null);
        setQaState(current && !result.profile.open_draft ? qa : null);
      }
      if (fetchOwnEpisodes) {
        try { const base = await fetchLearnerEpisodes(learnerId, signal, year); setFetchedEpisodes(base.episodes); }
        catch { setFetchedEpisodes(null); }
      }
      if (!result.profile) {
        try {
          const listed = await fetchReportingProviders(signal);
          const approved = listed.providers.filter(row => row.status === 'approved');
          setProviders(approved); setProviderId(approved.length === 1 ? approved[0].id : '');
        } catch { setProviders([]); setProviderId(''); }
      }
      try {
        const evidence = await readLearnerJson<{ results: unknown[] }>(
          `/enrolment_api/extended-ilr/apprenticeship/${encodeURIComponent(learnerId)}/eligibility-evidence/`, { signal });
        setIdentityEvidenceCount(evidence.results.length);
      } catch { setIdentityEvidenceCount(null); }
    } catch (value) {
      if (signal?.aborted) return;
      if (value instanceof LearnerReadError && value.status === 403) {
        setAccessDenied(true);
        setError('');
      } else {
        setError(value instanceof Error ? value.message : 'Reporting profile unavailable.');
      }
    } finally { if (!signal?.aborted) setLoading(false); }
  }, [learnerId, year, fetchOwnEpisodes]);
  useEffect(() => { const controller = new AbortController(); void reload(controller.signal); return () => controller.abort(); }, [reload, refreshKey]);
  async function createFirstRevision(date: string, reason: string) {
    if (hasBaseEpisode === null || (!profile && !providerId)) return;
    setBusy(true); setError('');
    try {
      let episodeDate = baseEpisodeStart;
      if (needsCommencement) {
        const episode = await createLearnerEpisode(learnerId, { collection_year: year, learning_start_date: date,
          history_basis: 'no_prior_return_confirmed', history_note: reason, idempotency_key: episodeCreationKey.current,
          actual_commencement_confirmed: true });
        episodeDate = episode.learning_start_date;
        episodeCreationKey.current = crypto.randomUUID();
      }
      let currentProfile = profile;
      if (!currentProfile) {
        if (!episodeDate) throw new Error('Multiple or incomplete episode dates need review before preparing a reporting revision.');
        currentProfile = await createReportingProfile(learnerId, year, providerId, episodeDate, reason);
      }
      await openReportingCorrection(learnerId, year, currentProfile, reason);
      await reload(); await onChanged(); setShowFirstRevision(false);
    } catch (value) {
      await reload(); await onChanged();
      setShowFirstRevision(false);
      setError(value instanceof Error ? value.message : 'Could not prepare the first reporting revision.');
    }
    finally { setBusy(false); }
  }
  async function validate() {
    setBusy(true); setError('');
    try {
      if (profile?.open_draft) {
        const draft = profile.open_draft;
        const sources = await fetchReportingSources(learnerId, year, draft.id);
        if (sources.proposals.some(item => item.changed)) {
          throw new Error('Authoritative learner sources changed. Review the source differences before preparing an export snapshot.');
        }
        const decisions = Object.fromEntries(sources.proposals.map(item => [item.field, 'keep_correction']));
        const reconciled = await reconcileReportingSources(learnerId, year, draft.id, draft.revision,
          sources, decisions, draft.reason);
        await sealReportingCorrection(learnerId, year, { ...profile, source_digest: sources.source_digest },
          draft.id, reconciled.revision, draft.reason);
      } else if (!profile?.candidate) {
        await onChanged(); setShowChecks(true); return;
      }
      await runReportingValidation(learnerId, year); await reload();
    }
    catch (value) { setError(value instanceof Error ? value.message : 'Validation could not run.'); }
    finally { setBusy(false); }
  }
  async function decide(decision: 'verified' | 'rejected', reason: string) {
    if (!qaState?.candidate) throw new Error('No sealed candidate is available.');
    setBusy(true);
    try { await submitQaDecision(learnerId, year, qaState.candidate, decision, reason); await reload(); }
    finally { setBusy(false); }
  }
  async function exportXml(reason: string) {
    if (!diagnosticStatus?.candidate) throw new Error('Seal a candidate first.');
    setBusy(true);
    try {
      const artifact = await generateDiagnosticXml(learnerId, year, diagnosticStatus.candidate, reason);
      setDiagnosticStatus(await fetchDiagnosticStatus(learnerId, year));
      return artifact;
    } finally { setBusy(false); }
  }
  function resolve(issue: NonNullable<QaState['validation']>['issues'][number]) {
    setTarget(issue.record_id ? `${issue.code === 'source_evidence' ? 'record-evidence' : 'record'}:${issue.record_id}:edit`
      : issue.aim_id || 'learner');
  }

  if (loading || (episodesLoading && !accessDenied && !error)) return <section className={section} role="status" aria-label="Loading learner reporting records"><RowsSkeleton rows={5} avatar={false} /></section>;
  if (accessDenied) return <section className={section} role="status">
    ILR administration requires an administrator account.
  </section>;
  const preparationReady = hasBaseEpisode !== null && (Boolean(profile) || Boolean(providerId && (needsCommencement || baseEpisodeStart)));
  const candidate = profile?.candidate;
  const ready = error || !yearEpisodes ? null
    : !candidate || profile?.open_draft ? false
    : qaState?.diagnostic_export_eligible;
  const startMismatchWarnings = preview?.warnings?.filter(message =>
    message.startsWith('The recorded ILR learning start differs')) || [];
  const showSetupIssues = showChecks || Boolean(preview?.missing?.length)
    || startMismatchWarnings.length > 0
    || Boolean(!profile && hasBaseEpisode && !baseEpisodeStart && !entry)
    || Boolean(!profile && !providerId);
  return <div className="space-y-4">
    <div className="flex flex-wrap items-center gap-3 text-[13px] font-semibold">
      Reporting readiness <ReportingReadiness ready={ready} learnerId={learnerId} year={year} />
    </div>
    {onboardingStatus && onboardingStatus.trim().toLowerCase() !== 'completed' &&
      <p role="status" className="rounded-xl border border-primary-200 bg-primary-50 px-4 py-2 text-[12px] text-foreground-700">
        Onboarding: <strong>{onboardingStatus}</strong>. You can edit and save ILR information now.
      </p>}
    <ReportingAdminOverview profile={profile} preview={preview} baseEpisodes={yearEpisodes || []}
      ukprn={profile?.provider_ukprn ?? null} batchPreview={batchPreview}
      identityEvidenceCount={identityEvidenceCount} onViewEvidence={onViewEvidence}
      onEdit={target => { if (profile?.candidate || profile?.open_draft || entry) setTarget(target); else if (target === 'learner') onOpenIlr(); }} />
    {!error && !profile?.candidate && showSetupIssues && <section className={section}>
      <h3 className="font-heading text-[15px] font-semibold">Reporting setup issues</h3>
      {showChecks && <div role="status" className="mt-2 text-sm"><strong>Validation findings</strong>
        <ul className="list-disc pl-5">{[...new Set([...(preview?.validation || []), ...(preview?.missing || [])])].map(item => <li key={item}>{item}</li>)}</ul></div>}
      {startMismatchWarnings.map(message => <p key={message} className="mt-2 text-[12px] text-amber-800">{message}</p>)}
      {preview?.missing?.length ? <details className="mt-2 text-[12px]"><summary className="cursor-pointer font-semibold text-primary-700">Programme and learner setup</summary>
        <ul className="mt-2 list-disc space-y-1 pl-5">{preview.missing.map(item => <li key={item}>{item}</li>)}</ul></details> : null}
      {!profile && hasBaseEpisode && !baseEpisodeStart && !entry && <p className="mt-2 text-[12px] text-amber-800">Multiple base episodes for this collection year need review before an initial reporting profile can be prepared.</p>}
      {!profile && !providerId && <p className="mt-2 text-[12px] text-amber-800">{providers.length > 1
        ? 'More than one reporting identity is approved. Review the reporting setup before preparing a revision.'
        : 'An approved reporting identity is required for official reporting. Existing ILR information remains available.'}</p>}</section>}
    <ReportingActions canValidateEntry={Boolean(entry || profile?.open_draft)} profile={profile} state={qaState} diagnostic={diagnosticStatus} busy={busy}
      learnerId={learnerId} year={year} history={supplementary} onRun={validate} onDecision={decide}
      onGenerate={exportXml} onResolve={resolve} onContinueDraft={() => setTarget('review')}
      canPrepare={preparationReady} onPrepare={() => setShowFirstRevision(true)} />
    {target && (profile || entry) && <ReportingContextEditor entry={entry} adminPreview={preview} key={target} target={target} profile={profile} learnerId={learnerId} year={year}
      onReload={async () => { await reload(); await onChanged(); }} onClose={() => setTarget(null)} />}
    {showFirstRevision && <FirstRevisionDialog needsEpisode={needsCommencement} onClose={() => setShowFirstRevision(false)}
      onCreate={createFirstRevision} busy={busy} error={error} />}
    {error && !showFirstRevision && <p role="alert" className="rounded-lg bg-red-50 p-3 text-[12px] text-red-800">{error}</p>}
  </div>;
}
