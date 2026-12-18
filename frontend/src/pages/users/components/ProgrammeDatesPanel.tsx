import { useEffect, useState } from 'react';
import { CalendarDays, Check, Clock3, GraduationCap, Info, Medal } from 'lucide-react';
import { fetchProgrammeDates, previewProgrammeDates, type ProgrammeDateDecision, type ProgrammeDatePreview, type ProgrammeDatesState } from '@/api/programmeDates';
import { FirstSessionReschedule } from './FirstSessionReschedule';

export type DateDraft = {
  reportId: string;
  revision: number;
  reductions: { moduleId: string; reducedHours: string }[];
  deliverySelections: { moduleId: string; deliveryId: string }[];
};

function dateLabel(value?: string | null) {
  if (!value) return 'Awaiting calculation';
  const [year, month, day] = value.slice(0, 10).split('-').map(Number);
  return new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }).format(new Date(year, month - 1, day));
}

function bookingLabel(value?: string | null) {
  if (!value) return 'Time unavailable';
  return new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Europe/London' }).format(new Date(value));
}

function durationLabel(days: number) {
  const weeks = Math.floor(days / 7);
  const extra = days % 7;
  return `${weeks} ${weeks === 1 ? 'week' : 'weeks'}${extra ? `, ${extra} ${extra === 1 ? 'day' : 'days'}` : ''}`;
}

const card = 'min-w-0 rounded-xl border border-primary-100 bg-primary-50/40 p-4';

export function ProgrammeDatesPanel({ learnerId, onboardingStatus, confirmedStartDate, decision, onDecision, draft, refreshKey, onMoved }: {
  learnerId: string;
  onboardingStatus: string;
  confirmedStartDate: string;
  decision: ProgrammeDateDecision | null;
  onDecision: (value: ProgrammeDateDecision) => void;
  draft: DateDraft | null;
  refreshKey: number;
  onMoved: () => void;
}) {
  const [state, setState] = useState<ProgrammeDatesState | null>(null);
  const [loadError, setLoadError] = useState('');
  const [preview, setPreview] = useState<ProgrammeDatePreview | null>(null);
  const [previewError, setPreviewError] = useState('');
  const [checking, setChecking] = useState(false);
  const [choice, setChoice] = useState<'verified_booking' | 'admin_selected'>('verified_booking');
  const [manualDate, setManualDate] = useState('');

  useEffect(() => {
    let active = true;
    setLoadError('');
    fetchProgrammeDates(learnerId).then(result => {
      if (!active) return;
      setState(result);
      setPreview(result.preview || null);
      setPreviewError(result.previewError || '');
      const booked = result.externalBookingStatus === 'confirmed' && !!result.provisionalStartDate && !!result.externalBooking?.appointmentId;
      if (result.confirmed) {
        setChoice(result.approval.startSource === 'verified_booking' ? 'verified_booking' : 'admin_selected');
        setManualDate(result.startDate);
      } else if (booked) {
        setChoice('verified_booking');
        onDecision({ source: 'verified_booking', startDate: result.provisionalStartDate!,
          bookingAppointmentId: result.externalBooking!.appointmentId! });
      } else {
        setChoice('admin_selected');
        setManualDate(result.startDate || '');
        onDecision({ source: 'admin_selected', startDate: result.startDate || '' });
      }
    }).catch(error => { if (active) setLoadError(error instanceof Error ? error.message : 'Could not load programme dates.'); });
    return () => { active = false; };
  }, [learnerId, refreshKey, onDecision]);

  useEffect(() => {
    if (!state || state.confirmed || !decision?.startDate) return;
    if (!draft) {
      if (decision.startDate !== (state.startDate || state.provisionalStartDate)) setPreview(null);
      return;
    }
    let active = true;
    setPreview(null);
    setChecking(true);
    const timer = window.setTimeout(() => {
      setPreviewError('');
      previewProgrammeDates(learnerId, { ...draft, startDate: decision.startDate })
        .then(result => { if (active) setPreview(result); })
        .catch(error => { if (active) { setPreview(null); setPreviewError(error instanceof Error ? error.message : 'Could not calculate dates.'); } })
        .finally(() => { if (active) setChecking(false); });
    }, 250);
    return () => { active = false; window.clearTimeout(timer); };
  }, [learnerId, state, decision?.startDate, draft]);

  const setSource = (source: 'verified_booking' | 'admin_selected') => {
    setChoice(source);
    onDecision({ source, startDate: source === 'verified_booking' ? state?.provisionalStartDate || '' : manualDate,
      ...(source === 'verified_booking' ? { bookingAppointmentId: state?.externalBooking?.appointmentId || '' } : {}) });
  };
  const booked = state?.externalBookingStatus === 'confirmed' && !!state.externalBooking?.appointmentId;
  const approved = state?.confirmed;
  const calculated = approved ? state.approval.calculation as ProgrammeDatePreview | undefined : preview;
  const endPractical = approved ? state.practicalTrainingEndDate : calculated?.practicalTrainingEndDate;
  const endApprenticeship = approved ? state.apprenticeshipEndDate : calculated?.apprenticeshipEndDate;
  const selectedStart = approved ? state.startDate : decision?.startDate;

  return <section aria-labelledby="programme-dates-title" className="rounded-[22px] border border-primary-100 bg-white p-4 shadow-sm sm:p-5">
    <header className="mb-4 flex flex-wrap items-center justify-between gap-3">
      <div className="flex items-center gap-3"><span className="rounded-xl bg-primary-50 p-2.5 text-primary-700"><CalendarDays size={21} /></span>
        <h2 id="programme-dates-title" className="font-heading text-xl font-bold text-primary-950">Programme &amp; Dates</h2></div>
      <span className="rounded-full border border-primary-200 bg-primary-50 px-3 py-1.5 text-xs font-semibold text-primary-900">Onboarding: {onboardingStatus || 'In progress'}</span>
    </header>
    {loadError && <p role="alert" className="mb-4 text-sm text-red-700">{loadError}</p>}
    <div className="grid gap-3 lg:grid-cols-[1fr_1.1fr_1.35fr]">
      <div className={card}><div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-sm font-bold text-primary-950">First Learning Session</h3>
        <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${booked ? 'bg-emerald-100 text-emerald-800' : 'bg-amber-100 text-amber-900'}`}>{booked ? '✓ Verified' : state?.externalBooking?.displayStatus || 'Awaiting booking'}</span></div>
        <p className="mt-3 flex items-center gap-2 text-sm font-semibold"><CalendarDays size={15} className="shrink-0 text-primary-700" />{dateLabel(state?.provisionalStartDate)}</p>
        <p className="mt-1.5 flex items-center gap-2 text-sm"><Clock3 size={15} className="shrink-0 text-primary-700" />{booked ? `${bookingLabel(state?.externalBooking?.startsAt)}–${bookingLabel(state?.externalBooking?.endsAt)} UK` : 'Booking time not verified'}</p>
        <p className="mt-1.5 text-sm text-foreground-700">with <strong>{state?.externalBooking?.skillsCoach || 'coach not verified'}</strong></p>
        <details className="mt-2 text-xs text-primary-800"><summary className="cursor-pointer font-semibold">Booking details and rescheduling</summary><div className="mt-2"><FirstSessionReschedule kind="apprenticeship" learnerId={learnerId} confirmedStartDate={confirmedStartDate} onMoved={onMoved} /></div></details>
      </div>
      <fieldset className={`${card} min-w-0`} disabled={!!approved}><legend className="sr-only">Official Start Date</legend><h3 className="text-sm font-bold text-primary-950">Official Start Date <span aria-hidden="true">*</span></h3>
        <label className="mt-3 flex cursor-pointer items-start gap-2 rounded-lg border border-primary-200 bg-white px-3 py-2 text-sm"><input type="radio" name="official-start-source" className="mt-0.5 accent-primary-700" disabled={!booked} checked={choice === 'verified_booking'} onChange={() => setSource('verified_booking')} /><span>Use the booked date {booked && <strong>({dateLabel(state?.provisionalStartDate)})</strong>}</span></label>
        <label className="mt-2 flex cursor-pointer items-start gap-2 rounded-lg border border-primary-100 bg-white px-3 py-2 text-sm"><input type="radio" name="official-start-source" className="mt-0.5 accent-primary-700" checked={choice === 'admin_selected'} onChange={() => setSource('admin_selected')} /><span>Choose a different start date</span></label>
        {choice === 'admin_selected' && <input type="date" aria-label="Different official Start Date" className="mt-2 w-full rounded-lg border border-foreground-200 px-3 py-2 text-sm" value={manualDate} onChange={event => { setManualDate(event.target.value); onDecision({ source: 'admin_selected', startDate: event.target.value }); }} />}
        {approved && <p className="mt-2 text-xs text-emerald-800"><Check size={13} className="mr-1 inline" />Confirmed: {dateLabel(selectedStart)}</p>}
      </fieldset>
      <div className="grid min-w-0 gap-3 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2"><div className={card}><div className="flex items-center gap-2 text-sm font-semibold text-primary-900"><GraduationCap size={17} /><h3>Practical Training End</h3></div><p className="mt-3 text-xl font-bold text-primary-950">{dateLabel(endPractical)}</p></div>
        <div className={card}><div className="flex items-center gap-2 text-sm font-semibold text-primary-900"><Medal size={17} /><h3>Apprenticeship End</h3></div><p className="mt-3 text-xl font-bold text-primary-950">{dateLabel(endApprenticeship)}</p><span className="text-xs text-foreground-600">Includes EPA</span></div></div>
    </div>
    {calculated && <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-primary-100 pt-3 text-xs text-foreground-600"><span className="font-semibold text-primary-900">After RPL</span><span>Training: {durationLabel(calculated.practicalDurationDays)}</span><span>EPA: {calculated.epaPeriod} {calculated.epaUnit}</span><span>RPL: {calculated.nominalRemovedWeeks} weeks ({durationLabel(calculated.actualShorteningDays)} calendar shortening)</span></div>}
    {checking && <p role="status" className="mt-3 text-xs text-primary-700">Updating date preview…</p>}
    {previewError && <p role="alert" className="mt-3 rounded-xl bg-amber-50 px-3 py-2 text-xs text-amber-900">{previewError}</p>}
    {calculated?.scheduleLimited && <p className="mt-3 flex items-start gap-2 rounded-xl bg-primary-50 px-3 py-2 text-xs text-primary-900"><Info size={15} className="shrink-0" />The remaining approved delivery schedule limits the calendar shortening. Practical training cannot end before {dateLabel(calculated.lastRequiredActivityDate)}.</p>}
    {!approved && calculated && <p className="mt-2 text-xs text-foreground-600">Dates remain provisional until Finalise Report.</p>}
  </section>;
}
