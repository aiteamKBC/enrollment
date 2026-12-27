import { useEffect, useState, type ReactNode } from 'react';
import { CalendarDays, Info } from 'lucide-react';
import { fetchProgrammeDates, previewProgrammeDates, type ProgrammeDateDecision, type ProgrammeDatePreview, type ProgrammeDatesState } from '@/api/programmeDates';

export type DateDraft = {
  reportId: string;
  revision: number;
  reductions: { moduleId: string; reducedHours: string }[];
  deliverySelections: { moduleId: string; deliveryId: string }[];
};

function dateLabel(value?: string | null, fallback = 'Awaiting calculation') {
  if (!value) return fallback;
  const [year, month, day] = value.slice(0, 10).split('-').map(Number);
  return new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }).format(new Date(year, month - 1, day));
}

function durationLabel(days: number) {
  const weeks = Math.floor(days / 7);
  const extra = days % 7;
  return `${weeks} ${weeks === 1 ? 'week' : 'weeks'}${extra ? `, ${extra} ${extra === 1 ? 'day' : 'days'}` : ''}`;
}

export function ProgrammeDatesPanel({ learnerId, decision, onDecision, draft, refreshKey, children }: {
  learnerId: string;
  decision: ProgrammeDateDecision | null;
  onDecision: (value: ProgrammeDateDecision) => void;
  draft: DateDraft | null;
  refreshKey: number;
  children: (dates: ReactNode) => ReactNode;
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
  const unapprovedDateStatus = loadError ? 'Unavailable' : state ? 'Awaiting approval' : 'Loading…';
  const dateSummary = (
    <div className="ep-programme-dates" aria-label="Programme dates">
      {loadError && <p role="alert" className="ep-date-feedback">{loadError}</p>}
      <div className="ep-approved-date-grid">
        <div><CalendarDays size={21} aria-hidden="true" /><div><span>Official Start Date</span><strong>{approved ? dateLabel(state?.startDate, 'Not recorded') : unapprovedDateStatus}</strong></div></div>
        <div><CalendarDays size={21} aria-hidden="true" /><div><span>Practical Training End</span><strong>{approved ? dateLabel(endPractical, 'Not recorded') : unapprovedDateStatus}</strong></div></div>
        <div><CalendarDays size={21} aria-hidden="true" /><div><span>Apprenticeship End</span><strong>{approved ? dateLabel(endApprenticeship, 'Not recorded') : unapprovedDateStatus}</strong>{approved && <small>Includes EPA</small>}</div></div>
      </div>
      {state && !approved && <fieldset className="ep-date-choice">
        <legend>Official Start Date</legend>
        <label><input type="radio" name="official-start-source" disabled={!booked} checked={choice === 'verified_booking'} onChange={() => setSource('verified_booking')} /><span>Use the booked date {booked && <strong>({dateLabel(state?.provisionalStartDate)})</strong>}</span></label>
        <label><input type="radio" name="official-start-source" checked={choice === 'admin_selected'} onChange={() => setSource('admin_selected')} /><span>Choose a different start date</span></label>
        {choice === 'admin_selected' && <input type="date" aria-label="Different official Start Date" value={manualDate} onChange={event => { setManualDate(event.target.value); onDecision({ source: 'admin_selected', startDate: event.target.value }); }} />}
      </fieldset>}
      {!approved && calculated && <p className="ep-date-preview">Provisional after RPL: practical end {dateLabel(endPractical)}; apprenticeship end {dateLabel(endApprenticeship)}. Dates remain provisional until Finalise Report.</p>}
      {!approved && calculated && <p className="ep-date-rpl"><strong>After RPL</strong><span>Training: {durationLabel(calculated.practicalDurationDays)}</span><span>EPA: {calculated.epaPeriod} {calculated.epaUnit}</span><span>RPL: {calculated.nominalRemovedWeeks} weeks ({durationLabel(calculated.actualShorteningDays)} calendar shortening)</span></p>}
      {checking && <p role="status" className="ep-date-feedback">Updating date preview…</p>}
      {previewError && <p role="alert" className="ep-date-feedback">{previewError}</p>}
      {calculated?.scheduleLimited && <p className="ep-date-feedback"><Info size={15} aria-hidden="true" />The remaining approved delivery schedule limits the calendar shortening. Practical training cannot end before {dateLabel(calculated.lastRequiredActivityDate)}.</p>}
    </div>
  );

  return <>{children(dateSummary)}</>;
}
