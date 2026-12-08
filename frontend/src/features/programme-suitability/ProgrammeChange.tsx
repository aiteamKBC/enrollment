import { useEffect, useRef, useState } from 'react';
import { btnPrimary, btnSecondary } from '@/pages/users/components/ui';
import { changeProgramme, getProgrammeChange, reloadProgrammeWizard, type ProgrammeChangePreview } from './programmeChangeApi';
import type { ProgrammeId } from './types';

export function ProgrammeChangeControl({ userId, isCommercial, readOnly, confirmed }: {
  userId: string; isCommercial: boolean; readOnly: boolean; confirmed: boolean;
}) {
  const [open, setOpen] = useState(false);
  if (readOnly || isCommercial || !confirmed) return null;
  return <>
    <button type="button" className={btnSecondary} onClick={() => setOpen(true)}>Change Programme</button>
    {open && <ProgrammeChangeDialog learnerId={userId} onClose={() => setOpen(false)} onChanged={reloadProgrammeWizard} />}
  </>;
}

export function ProgrammeChangeDialog({ learnerId, onClose, onChanged }: {
  learnerId: string; onClose: () => void; onChanged: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const sending = useRef(false);
  const requestId = useRef(crypto.randomUUID());
  const [data, setData] = useState<ProgrammeChangePreview | null>(null);
  const [selected, setSelected] = useState<ProgrammeId | ''>('');
  const [acknowledged, setAcknowledged] = useState(false);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  useEffect(() => { ref.current?.showModal(); }, []);
  useEffect(() => {
    let active = true;
    setData(null); setError('');
    void getProgrammeChange(learnerId).then(result => {
      if (active) { setData(result); setSelected(result.currentProgramme); }
    }).catch(reason => { if (active) setError(reason instanceof Error ? reason.message : 'Could not load programme change options.'); });
    return () => { active = false; };
  }, [learnerId, retry]);
  const name = (id: string) => data?.options.find(option => option.id === id)?.name ?? id;
  const same = selected === data?.currentProgramme;
  const alternative = !same && selected !== data?.recommendedProgramme;
  const confirm = async () => {
    if (!data || sending.current || !data.allowed || !selected) return;
    if (same) { onClose(); return; }
    if (!acknowledged || (alternative && !reason.trim())) return;
    sending.current = true; setBusy(true); setError('');
    try {
      await changeProgramme(learnerId, data, selected, requestId.current, alternative ? reason.trim() : undefined);
      onChanged();
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'The programme could not be changed.'); }
    finally { sending.current = false; setBusy(false); }
  };
  return <dialog ref={ref} aria-labelledby="programme-change-title" className="w-[min(94vw,40rem)] max-h-[90vh] rounded-2xl border border-purple-200 bg-white p-6 shadow-xl backdrop:bg-black/40"
    onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}>
    <h2 id="programme-change-title" className="text-xl font-semibold text-purple-950">Change Programme</h2>
    <p className="mt-2 text-sm">Your original assessment answers, scores and recommendation will be preserved.</p>
    {!data && !error && <p role="status" className="mt-4">Checking your programme options and enrolment status…</p>}
    {data && <>
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <div className="rounded-xl border border-purple-200 bg-purple-50 p-3"><p className="text-xs font-semibold text-purple-700">Recommended</p><p className="mt-1 font-medium">{name(data.recommendedProgramme ?? '') || 'Admissions review required'}</p></div>
        <div className="rounded-xl border border-purple-200 p-3"><p className="text-xs font-semibold text-purple-700">Current Programme</p><p className="mt-1 font-medium">{name(data.currentProgramme)}</p></div>
      </div>
      {!data.allowed ? <div role="alert" className="mt-4 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm">
        {data.reasons.map(reason => <p key={reason} className="mb-2">{reason}</p>)}<p>{data.message}</p>
      </div> : <>
        <fieldset className="mt-4 space-y-2" disabled={busy}>
          <legend className="mb-2 font-semibold">Choose an eligible programme</legend>
          {data.options.map(option => <label key={option.id} className="flex cursor-pointer gap-3 rounded-xl border border-purple-200 p-3 text-sm">
            <input type="radio" name="programme-change" value={option.id} checked={selected === option.id} disabled={!option.available} onChange={() => { setSelected(option.id); setAcknowledged(false); }} />
            <span><strong>{option.name}</strong>{option.id === data.recommendedProgramme && <span className="ml-2 text-xs text-purple-700">Recommended</span>}{option.id === data.currentProgramme && <span className="ml-2 text-xs text-purple-700">Current Programme</span>}
              <span className="mt-1 block text-xs text-foreground-500">{!option.available ? 'Unavailable in Programme Structure' : option.cohort ? `Cohort: ${option.cohort.name}` : `Cohort assignment pending: ${option.targetIntake ?? 'admissions review'}`}</span>
            </span>
          </label>)}
        </fieldset>
        {alternative && <label className="mt-3 block text-sm">Reason for choosing this alternative
          <textarea className="mt-1 w-full rounded-lg border border-purple-200 p-2" rows={2} maxLength={1000} value={reason} disabled={busy} onChange={event => setReason(event.target.value)} />
        </label>}
        <div className="mt-4 rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm">
          <p className="font-semibold">Programme-dependent steps must be completed again</p>
          <p className="mt-1">Skills Radar, Your Modules and delivery choices, coaching and Progress Review preferences will be reset. Old answers and preferences remain in history. Programme understanding, job-role relevance and programme-field qualification answers must be reviewed again.</p>
          <p className="mt-2">Your new cohort is calculated from the original assessment submission date. If the matching cohort is missing or ambiguous, admissions must resolve it before scheduling.</p>
        </div>
        <label className="mt-4 flex gap-2 text-sm"><input type="checkbox" checked={acknowledged} disabled={busy || same} onChange={event => setAcknowledged(event.target.checked)} />I understand that I must complete the programme-dependent steps and choose new meeting preferences.</label>
      </>}
    </>}
    {error && <div role="alert" className="mt-3 text-sm text-red-700"><p>{error}</p><button type="button" className="mt-2 underline" disabled={busy} onClick={() => { requestId.current = crypto.randomUUID(); setRetry(value => value + 1); }}>Reload change options</button></div>}
    <div className="mt-5 flex justify-end gap-2">
      <button type="button" className={btnSecondary} disabled={busy} onClick={onClose}>Cancel</button>
      {data?.allowed && <button type="button" className={btnPrimary} disabled={busy || !selected || (!same && (!acknowledged || (alternative && !reason.trim())))} onClick={() => { void confirm(); }}>{busy ? 'Changing programme…' : 'Confirm programme change'}</button>}
    </div>
  </dialog>;
}
