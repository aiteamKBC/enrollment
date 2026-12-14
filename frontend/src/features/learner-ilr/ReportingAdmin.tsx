import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { btnPrimary, btnSecondary } from '@/pages/users/components/ui';
import { readLearnerJson } from '@/api/learnerRead';
import { RowsSkeleton } from '@/components/feature/Skeletons';
import { createLearnerEpisode, fetchLearnerEpisodes } from './api';
import { createReportingProfile, fetchReportingProfile, fetchReportingProviders, fetchQaState,
  fetchDiagnosticStatus, fetchReportingBatchPreview, generateDiagnosticXml, openReportingCorrection,
  runReportingValidation, submitQaDecision,
  type DiagnosticStatus, type QaState, type ReportingBatchPreview, type ReportingProfile } from './reportingAdminApi';
import { ReportingAdminOverview } from './ReportingAdminOverview';
import { ReportingActions } from './ReportingActions';
import { ReportingContextEditor } from './ReportingContextEditor';

const section = 'rounded-2xl border border-foreground-200/70 bg-background-50 p-4 shadow-sm sm:p-5';
const input = 'w-full rounded-xl border border-foreground-200 bg-background-50 px-3 py-2 text-[13px] text-foreground-900 focus:border-primary-400 focus:outline-none focus:ring-2 focus:ring-primary-100';

function ProfileSetupDialog({ providers, providerId, setProviderId, onClose, onCreate, busy, error }: {
  providers: { id: string; legal_name: string; ukprn: number | null }[];
  providerId: string; setProviderId: (id: string) => void; onClose: () => void;
  onCreate: (date: string, reason: string) => Promise<void>; busy: boolean; error: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [date, setDate] = useState('');
  const [reason, setReason] = useState('');
  useEffect(() => { const element = ref.current; element?.showModal(); return () => { if (element?.open) element.close(); }; }, []);
  return <dialog ref={ref} aria-label="Start learner reporting" onCancel={onClose}
    className="w-[min(94vw,36rem)] rounded-2xl border border-foreground-200 bg-background-50 p-5 shadow-2xl backdrop:bg-foreground-900/40">
    <form onSubmit={event => { event.preventDefault(); void onCreate(date, reason); }} className="space-y-4">
      <h3 className="font-heading text-[17px] font-semibold">Start learner reporting</h3>
      <p className="text-[12px] text-foreground-600">Choose the approved provider and confirm the reporting date before opening this learner's reporting record.</p>
      <label className="block text-[12px] font-medium">Contracted provider<select className={`${input} mt-1`} value={providerId}
        onChange={event => setProviderId(event.target.value)}>{providers.map(row => <option key={row.id} value={row.id}>{row.legal_name} · {row.ukprn}</option>)}</select></label>
      <label className="block text-[12px] font-medium">Reporting date<input required type="date" className={`${input} mt-1`}
        value={date} onChange={event => setDate(event.target.value)} /></label>
      <label className="block text-[12px] font-medium">Reason and source review<textarea required className={`${input} mt-1`} rows={2}
        value={reason} onChange={event => setReason(event.target.value)} /></label>
      {error && <p role="alert" className="text-[12px] text-red-700">{error}</p>}
      <div className="flex justify-end gap-2"><button type="button" className={btnSecondary} onClick={onClose}>Cancel</button>
        <button className={btnPrimary} disabled={busy || !providerId || !date || !reason.trim()}>Start reporting</button></div>
    </form>
  </dialog>;
}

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

export function ReportingAdmin({ learnerId, year = '2026-27', onViewEvidence = () => {}, supplementary }: {
  learnerId: string; year?: string; onViewEvidence?: () => void; supplementary?: ReactNode;
}) {
  const [profile, setProfile] = useState<ReportingProfile | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [providers, setProviders] = useState<{ id: string; legal_name: string; ukprn: number | null }[]>([]);
  const [providerId, setProviderId] = useState('');
  const [qaState, setQaState] = useState<QaState | null>(null);
  const [diagnosticStatus, setDiagnosticStatus] = useState<DiagnosticStatus | null>(null);
  const [batchPreview, setBatchPreview] = useState<ReportingBatchPreview | null>(null);
  const [identityEvidenceCount, setIdentityEvidenceCount] = useState<number | null>(null);
  const [target, setTarget] = useState<string | null>(null);
  const [showSetup, setShowSetup] = useState(false);
  const [showFirstRevision, setShowFirstRevision] = useState(false);
  const [hasBaseEpisode, setHasBaseEpisode] = useState<boolean | null>(null);
  const episodeCreationKey = useRef(crypto.randomUUID());
  const reload = useCallback(async (signal?: AbortSignal) => {
    try {
      const result = await fetchReportingProfile(learnerId, year, signal);
      if (signal?.aborted) return;
      setProfile(result.profile); setBatchPreview(null); setUnavailable(false); setError('');
      if (result.profile?.candidate) {
        try { setQaState(await fetchQaState(learnerId, year)); } catch { setQaState(null); }
        try { setDiagnosticStatus(await fetchDiagnosticStatus(learnerId, year)); } catch { setDiagnosticStatus(null); }
        try { setBatchPreview(await fetchReportingBatchPreview(learnerId, year)); } catch { setBatchPreview(null); }
      } else { setQaState(null); setDiagnosticStatus(null); }
      if (result.profile && !result.profile.candidate) {
        try { const base = await fetchLearnerEpisodes(learnerId, signal); setHasBaseEpisode(base.episodes.length > 0); }
        catch { setHasBaseEpisode(null); }
      }
      try {
        const listed = await fetchReportingProviders(signal);
        const approved = listed.providers.filter(row => row.status === 'approved');
        setProviders(approved); setProviderId(current => current || approved[0]?.id || '');
      } catch { setProviders([]); }
      try {
        const evidence = await readLearnerJson<{ results: unknown[] }>(
          `/enrolment_api/extended-ilr/apprenticeship/${encodeURIComponent(learnerId)}/eligibility-evidence/`, { signal });
        setIdentityEvidenceCount(evidence.results.length);
      } catch { setIdentityEvidenceCount(null); }
    } catch (value) {
      if (signal?.aborted) return;
      const detail = value instanceof Error ? value.message : 'Reporting profile unavailable.';
      if (detail.includes('not enabled')) setUnavailable(true); else setError(detail);
    } finally { if (!signal?.aborted) setLoading(false); }
  }, [learnerId, year]);
  useEffect(() => { const controller = new AbortController(); void reload(controller.signal); return () => controller.abort(); }, [reload]);

  async function create(date: string, reason: string) {
    setBusy(true); setError('');
    try {
      await createReportingProfile(learnerId, year, providerId, date, reason);
      await reload(); setShowSetup(false); setMessage('Learner reporting profile created.');
    } catch (value) { setError(value instanceof Error ? value.message : 'Could not start learner reporting.'); }
    finally { setBusy(false); }
  }
  async function createFirstRevision(date: string, reason: string) {
    if (!profile || hasBaseEpisode === null) return;
    setBusy(true); setError('');
    try {
      if (!hasBaseEpisode) {
        await createLearnerEpisode(learnerId, { collection_year: year, learning_start_date: date,
          history_basis: 'no_prior_return_confirmed', history_note: reason, idempotency_key: episodeCreationKey.current,
          actual_commencement_confirmed: true });
        episodeCreationKey.current = crypto.randomUUID();
      }
      await openReportingCorrection(learnerId, year, profile, reason);
      await reload(); setShowFirstRevision(false); setTarget('review');
    } catch (value) { setError(value instanceof Error ? value.message : 'Could not prepare the first reporting revision.'); await reload(); }
    finally { setBusy(false); }
  }
  async function validate() {
    setBusy(true); setError('');
    try { await runReportingValidation(learnerId, year); await reload(); }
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

  if (loading) return <section className={section} role="status" aria-label="Loading learner reporting records"><RowsSkeleton rows={5} avatar={false} /></section>;
  if (unavailable) return <section className={section}>Reporting persistence is awaiting deployment approval.</section>;
  return <div className="space-y-4">
    {!profile?.candidate && <section className={section}><div className="flex flex-wrap items-center justify-between gap-3"><div>
      <h3 className="font-heading text-[15px] font-semibold">Learner reporting</h3>
      <p className="mt-1 text-[12px] text-foreground-600">{profile ? 'No sealed reporting revision yet.' : 'Reporting has not been started for this learner.'}</p></div>
      {!profile ? <button type="button" className={btnPrimary} disabled={!providers.length}
        onClick={() => setShowSetup(true)}>Start reporting</button>
        : <button type="button" className={btnPrimary} disabled={hasBaseEpisode === null}
          onClick={() => profile.open_draft ? setTarget('review') : setShowFirstRevision(true)}>
          {profile.open_draft ? 'Continue revision' : 'Set up learning aims'}</button>}</div>
      {!profile && !providers.length && <p className="mt-2 text-[12px] text-amber-800">No approved provider identity is available.</p>}</section>}
    {profile?.candidate && profile.effective_snapshot && <ReportingAdminOverview profile={profile}
      ukprn={providers.find(row => row.id === profile.provider_id)?.ukprn || null}
      batchPreview={batchPreview}
      identityEvidenceCount={identityEvidenceCount} onViewEvidence={onViewEvidence} onEdit={setTarget} />}
    {profile && <ReportingActions profile={profile} state={qaState} diagnostic={diagnosticStatus} busy={busy}
      learnerId={learnerId} year={year} history={supplementary} onRun={validate} onDecision={decide}
      onGenerate={exportXml} onResolve={resolve} onContinueDraft={() => setTarget('review')} />}
    {target && profile && <ReportingContextEditor key={target} target={target} profile={profile} learnerId={learnerId} year={year}
      onReload={() => reload()} onClose={() => setTarget(null)} />}
    {showSetup && <ProfileSetupDialog providers={providers} providerId={providerId} setProviderId={setProviderId}
      onClose={() => setShowSetup(false)} onCreate={create} busy={busy} error={error} />}
    {showFirstRevision && <FirstRevisionDialog needsEpisode={!hasBaseEpisode} onClose={() => setShowFirstRevision(false)}
      onCreate={createFirstRevision} busy={busy} error={error} />}
    {message && <p role="status" className="rounded-lg bg-emerald-50 p-3 text-[12px] text-emerald-900">{message}</p>}
    {error && !showSetup && <p role="alert" className="rounded-lg bg-red-50 p-3 text-[12px] text-red-800">{error}</p>}
  </div>;
}
