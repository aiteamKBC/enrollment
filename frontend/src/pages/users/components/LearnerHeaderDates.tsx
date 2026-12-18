import { useEffect, useState } from 'react';
import { updateEnrolmentUser } from '@/api/enrolmentUsers';
import { DatePickerField } from '@/components/feature/DatePickerField';
import { confirmProgrammeDates, fetchProgrammeDates, type ProgrammeDatesState } from '@/api/programmeDates';
import { ukSessionDate, ukSessionTime } from '@/lib/firstSessionDisplay';

function displayDate(value: string) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  return match ? `${match[3]}/${match[2]}/${match[1]}` : value || 'Not recorded';
}

export function LearnerHeaderDates({ startDate = '', endDate = '' }: {
  startDate?: string;
  endDate?: string;
}) {
  return <dl className="grid w-full min-w-0 grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">
    {([['Start date', startDate], ['End date', endDate]] as const).map(([label, value]) =>
      <div key={label} className="flex min-w-0 flex-col gap-1.5">
        <dt className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">{label}</dt>
        <dd className="flex h-[42px] items-center text-[13px] font-semibold text-foreground-900">{displayDate(value)}</dd>
      </div>)}
  </dl>;
}

export function LearnerDatesEditor({ learnerId, startDate = '', endDate = '', onSaved }: {
  learnerId: string;
  startDate?: string;
  endDate?: string;
  onSaved: () => void;
}) {
  const [start, setStart] = useState(startDate);
  const [end, setEnd] = useState(endDate);
  const [saved, setSaved] = useState({ start: startDate, end: endDate });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [approval, setApproval] = useState<ProgrammeDatesState | null>(null);
  const [reason, setReason] = useState('');

  useEffect(() => {
    let active = true;
    void fetchProgrammeDates(learnerId).then(value => { if (active) setApproval(value); })
      .catch(() => { if (active) setApproval(null); });
    return () => { active = false; };
  }, [learnerId, startDate, endDate]);

  useEffect(() => {
    setStart(startDate);
    setEnd(endDate);
    setSaved({ start: startDate, end: endDate });
    setError('');
    setMessage('');
  }, [learnerId, startDate, endDate]);

  const invalidRange = Boolean(start && end && end < start);
  const dirty = start !== saved.start || end !== saved.end;

  return (
    <form className="min-w-0 max-w-full" onSubmit={async (event) => {
      event.preventDefault();
      if (!dirty || saving || invalidRange) return;
      setSaving(true);
      setError('');
      setMessage('');
      try {
        const board = await updateEnrolmentUser(learnerId, { learnerStartDate: start || null, learnerEndDate: end || null });
        const next = { start: board.programme.learnerStartDate || '', end: board.programme.learnerEndDate || '' };
        setStart(next.start);
        setEnd(next.end);
        setSaved(next);
        setMessage('Dates saved');
        setApproval(null);
        onSaved();
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Could not save dates. Please try again.');
      } finally {
        setSaving(false);
      }
    }}>
      <div className="flex flex-wrap items-end gap-3">
        <div className="flex min-w-0 flex-col gap-1.5">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Start date</span>
          <DatePickerField label="Start date" hideLabel value={start} max={end || '9999-12-31'} disabled={saving} onChange={value => { setStart(value); setMessage(''); setError(''); }} />
        </div>
        <div className="flex min-w-0 flex-col gap-1.5">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">End date</span>
          <DatePickerField label="End date" hideLabel value={end} min={start || undefined} max="9999-12-31" disabled={saving} error={invalidRange ? 'End date must be on or after start date.' : undefined} onChange={value => { setEnd(value); setMessage(''); setError(''); }} />
        </div>
        {dirty && <button type="submit" disabled={saving || invalidRange} className="inline-flex items-center gap-1.5 rounded-lg bg-violet-100 px-3 py-2 text-[12px] font-semibold text-violet-800 hover:bg-violet-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-500 focus-visible:ring-offset-2 disabled:opacity-60">
          <i className={saving ? 'ri-loader-4-line animate-spin' : 'ri-save-line'} aria-hidden="true" />
          {saving ? 'Saving…' : 'Save dates'}
        </button>}
      </div>
      {(invalidRange || error) && <p role="alert" className="mt-2 max-w-sm text-xs text-red-700">{invalidRange ? 'End date must be on or after start date.' : error}</p>}
      {message && <p role="status" className="mt-2 text-xs text-emerald-700">{message}</p>}
      {approval?.externalBooking && <section aria-label="Microsoft First Learning Session" className="mt-3 space-y-1 text-xs text-foreground-700">
        <p className="font-semibold">First Learning Session · {approval.externalBooking.displayStatus}</p>
        {approval.externalBookingStatus === 'confirmed' && <>
          <p>Skills Coach: {approval.externalBooking.skillsCoach}</p>
          <p>{ukSessionDate(approval.externalBooking.startsAt)} · {ukSessionTime(approval.externalBooking.startsAt)}–{ukSessionTime(approval.externalBooking.endsAt)} UK
            {approval.externalBooking.durationMinutes ? ` · ${approval.externalBooking.durationMinutes} minutes` : ''}</p>
          <p>Proposed Start Date: {displayDate(approval.provisionalStartDate || '')} · Official Start Date: {approval.confirmed ? 'Admin confirmed' : 'Pending Admin confirmation'}</p>
          {approval.externalBooking.meetingLink && <a href={approval.externalBooking.meetingLink} target="_blank" rel="noopener noreferrer" className="font-semibold text-primary-700 underline">Verified Teams meeting</a>}
        </>}
      </section>}
      {approval?.confirmed && approval.externalBookingStatus === 'confirmed' && approval.provisionalStartDate
        && approval.provisionalStartDate !== approval.startDate && <p role="alert" className="mt-2 text-xs text-amber-800">
          The First Learning Session now proposes a different date. Review it before changing the approved programme Start Date.
        </p>}
      {(approval?.planApproved || approval?.reviewReady) && <div className="mt-3 max-w-lg space-y-2 rounded-xl border border-violet-100 bg-violet-50 p-3 text-xs text-foreground-800">
        <p>{approval.confirmed ? 'Programme dates confirmed by Admin.' : 'Confirm these learner-specific programme dates after reviewing the suitable draft, provisional First Learning Session date and document previews. Final group allocation follows report finalisation.'}</p>
        {!approval.confirmed && !dirty && start && end && <>
          <label className="block font-semibold" htmlFor="programme-date-reason">Confirmation reason</label>
          <textarea id="programme-date-reason" value={reason} maxLength={2000} rows={2} disabled={saving}
            onChange={event => setReason(event.target.value)} className="w-full rounded-lg border border-violet-200 bg-white p-2 text-sm" />
          <button type="button" disabled={saving || !reason.trim()} className="rounded-lg bg-violet-700 px-3 py-2 font-semibold text-white disabled:opacity-50"
            onClick={async () => {
              setSaving(true); setError(''); setMessage('');
              try {
                const result = await confirmProgrammeDates(learnerId, start, end, reason.trim());
                setApproval(result); setReason(''); setMessage('Programme dates confirmed'); onSaved();
              } catch (err) { setError(err instanceof Error ? err.message : 'Could not confirm programme dates.'); }
              finally { setSaving(false); }
            }}>Confirm programme dates</button>
        </>}
      </div>}
    </form>
  );
}
