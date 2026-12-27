import { useEffect, useState } from 'react';
import { DatePickerField } from '@/components/feature/DatePickerField';
import {
  fetchLearnerCalendarEvents,
  fetchLearnerFirstSession,
  rescheduleLearnerCalendarSession,
  type LearnerCalendarEvent,
  type LearnerFirstSession,
} from '@/api/learnerCalendar';
import type { LearnerKind } from '@/api/learnerDetail';
import { ukSessionDate, ukSessionTime } from '@/lib/firstSessionDisplay';

// ============================================================================
// Move a learner's first session, from the enrolment header.
//
// The learner may book this after submission with an assigned Skills Coach.
// Older records can still have a case-owner booking from enrolment creation.
//
// Only *before* the day: once the session has happened, moving it would
// rewrite history. An apprentice booking stays separate from confirmed
// programme dates. A past session is shown read-only.
// ============================================================================

/** The hours a first session may start, matching the create form and
 *  COLLEGE_DAY_START/COLLEGE_LAST_SLOT_START in coach_availability.py. */
const HOURS = Array.from({ length: 8 }, (_, i) => i + 9);
const MINUTES = Array.from({ length: 60 }, (_, i) => i);

/** Today in UK time — the college's day, not the viewer's.
 *
 *  Staff working from another country must not be able to move a session that
 *  has already started in Kent, nor be blocked from one that has not. */
function ukToday(): string {
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Europe/London',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(new Date());
}

/** "2:37 PM" — the 24-hour value is what gets booked, this is for reading. */
function clockLabel(time: string): string {
  const [hour, minute] = time.split(':').map(Number);
  const suffix = hour < 12 ? 'AM' : 'PM';
  return `${hour % 12 === 0 ? 12 : hour % 12}:${String(minute).padStart(2, '0')} ${suffix}`;
}

function dayLabel(date: string): string {
  const parsed = new Date(`${date}T12:00:00`);
  if (Number.isNaN(parsed.getTime())) return date;
  return parsed.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}

/** The learner's booked first session, or null. Cancelled rows are ignored:
 *  they are a session that is no longer happening, not one to move. */
function firstSessionOf(events: LearnerCalendarEvent[]): LearnerCalendarEvent | null {
  return (
    events.find(
      event =>
        event.source === 'first-session' &&
        event.status === 'scheduled' &&
        Boolean(event.scheduledDate),
    ) ?? null
  );
}

export function FirstSessionReschedule({ kind, learnerId, confirmedStartDate = '', onMoved, display = 'inline' }: {
  kind: LearnerKind;
  learnerId: string;
  confirmedStartDate?: string;
  /** Refresh the header and booking state after a move. */
  onMoved?: () => void;
  display?: 'inline' | 'tab';
}) {
  const isTab = display === 'tab';
  const [session, setSession] = useState<LearnerCalendarEvent | null>(null);
  const [external, setExternal] = useState<LearnerFirstSession | null>(null);
  const [loading, setLoading] = useState(true);
  const [externalLoading, setExternalLoading] = useState(kind === 'apprenticeship');
  const [calendarReadError, setCalendarReadError] = useState('');
  const [externalReadError, setExternalReadError] = useState('');
  const [reloadKey, setReloadKey] = useState(0);
  const [open, setOpen] = useState(false);
  const [date, setDate] = useState('');
  const [time, setTime] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setExternalLoading(kind === 'apprenticeship');
    setSession(null);
    setExternal(null);
    setCalendarReadError('');
    setExternalReadError('');
    setOpen(false);
    setError('');
    setMessage('');
    fetchLearnerCalendarEvents(kind, learnerId)
      .then(result => { if (!cancelled) setSession(firstSessionOf(result.events)); })
      // A calendar that cannot be read is not an error worth shouting about in
      // the header: the rest of the enrolment record is still usable, and the
      // session can still be moved from the learner's own calendar.
      .catch(reason => { if (!cancelled) {
        setSession(null);
        setCalendarReadError(reason instanceof Error ? reason.message : 'Could not load the first-session calendar.');
      } })
      .finally(() => { if (!cancelled) setLoading(false); });
    if (kind === 'apprenticeship') void fetchLearnerFirstSession(kind, learnerId)
      .then(result => { if (!cancelled) setExternal(result); })
      .catch(reason => { if (!cancelled) {
        setExternal(null);
        setExternalReadError(reason instanceof Error ? reason.message : 'Could not load the First Learning Session.');
      } })
      .finally(() => { if (!cancelled) setExternalLoading(false); });
    return () => { cancelled = true; };
  }, [kind, learnerId, reloadKey]);

  if (loading || (isTab && externalLoading)) return isTab ? <p role="status" className="text-sm text-foreground-600">Loading First Learning Session…</p> : null;
  if (!session?.scheduledDate && external?.externalBookingUrl) {
    const appointment = external.externalAppointment;
    const confirmed = external.bookingStatus === 'confirmed' && appointment?.startsAt;
    const bookedTime = confirmed ? ukSessionTime(appointment.startsAt) : '';
    const bookedEndTime = confirmed ? ukSessionTime(appointment.endsAt) : '';
    const bookingLabel = confirmed ? 'Verified' : external.bookingStatus === 'review_required' ? 'Review required'
      : external.bookingStatus === 'not-booked' ? 'Not booked' : 'Pending';
    if (isTab) return <div className="min-w-0 space-y-4 text-sm text-foreground-700">
      <div className="flex flex-wrap items-center gap-3">
        <span role="status" className={`rounded-full px-3 py-1 text-xs font-semibold ${confirmed ? 'bg-emerald-100 text-emerald-800' : 'bg-amber-100 text-amber-900'}`}>
          {bookingLabel}
        </span>
        <span>{appointment?.displayStatus || (confirmed ? 'Booking confirmed' : external.bookingStatus === 'not-booked' ? 'Awaiting booking' : 'Awaiting booking verification')}</span>
      </div>
      <dl className="grid min-w-0 gap-3 rounded-xl border border-primary-100 bg-primary-50/40 p-4 sm:grid-cols-2 lg:grid-cols-3">
        <div className="min-w-0"><dt className="text-xs font-semibold text-foreground-600">Confirmed date</dt><dd className="mt-1 font-medium">{confirmed ? ukSessionDate(appointment.startsAt) : 'Awaiting verification'}</dd></div>
        <div className="min-w-0"><dt className="text-xs font-semibold text-foreground-600">UK-local time</dt><dd className="mt-1 font-medium">{bookedTime ? `${bookedTime}${bookedEndTime ? `–${bookedEndTime}` : ''} UK` : 'Awaiting verification'}</dd></div>
        <div className="min-w-0"><dt className="text-xs font-semibold text-foreground-600">Skills Coach</dt><dd className="mt-1 font-medium break-words">{external.skillsCoach?.name || 'Not assigned'}</dd></div>
      </dl>
      {confirmed && appointment.meetingLink && <a href={appointment.meetingLink} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center font-semibold text-primary-700 underline">Verified Teams meeting</a>}
      {external.bookingIssue && <p role="alert" className="text-amber-900">{external.bookingIssue}</p>}
      <details className="rounded-xl border border-primary-100 bg-white p-4">
        <summary className="cursor-pointer font-semibold text-primary-900">Booking details and rescheduling</summary>
        <div className="mt-3 space-y-2 text-sm">
          {appointment?.appointmentId && <p>Microsoft Bookings appointment: <span className="break-all">{appointment.appointmentId}</span></p>}
          {confirmed && appointment.durationMinutes && <p>Duration: {appointment.durationMinutes} minutes</p>}
          {confirmed && <p>Proposed Start Date: {external.provisionalStartDate || 'Pending'} · Official Start Date: {external.adminStartDateApproval === 'approved' ? 'Admin confirmed' : 'Pending Admin confirmation'}</p>}
          <p>Manage changes in Microsoft Bookings; this application does not move its appointment.</p>
          <a href={external.externalBookingUrl} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center font-semibold text-primary-700 underline">Open Microsoft Bookings</a>
        </div>
      </details>
      <p className="text-xs text-foreground-600">This is the First Learning Session. MCM and Progress Review reservations are separate calendar activities.</p>
    </div>;
    return <section aria-label="Microsoft First Learning Session" className="min-w-0 text-xs text-foreground-700">
      <p className="font-semibold">First Learning Session · {appointment?.displayStatus || 'Awaiting booking'}</p>
      {confirmed && <>
        <p className="mt-1">{external.skillsCoach?.name} · {ukSessionDate(appointment.startsAt)} · {ukSessionTime(appointment.startsAt)}–{ukSessionTime(appointment.endsAt)} UK
          {appointment.durationMinutes ? ` · ${appointment.durationMinutes} minutes` : ''}</p>
        <p>Proposed Start Date: {external.provisionalStartDate || 'Pending'} · Official Start Date: {external.adminStartDateApproval === 'approved' ? 'Admin confirmed' : 'Pending Admin confirmation'}</p>
        {appointment.meetingLink && <a href={appointment.meetingLink} target="_blank" rel="noopener noreferrer" className="font-semibold text-primary-700 underline">Verified Teams meeting</a>}
      </>}
      <p className="mt-1">Manage changes in Microsoft Bookings; this application does not move its appointment.</p>
    </section>;
  }
  if (!session?.scheduledDate) {
    if (!isTab) return null;
    const unavailable = Boolean(externalReadError || calendarReadError || external?.bookingIssue || !external?.externalBookingUrl);
    return <div className="space-y-4 text-sm text-foreground-700">
      <span role="status" className="inline-flex rounded-full bg-amber-100 px-3 py-1 text-xs font-semibold text-amber-900">
        {unavailable ? 'Unavailable' : external?.bookingStatus === 'review_required' ? 'Review required' : external?.bookingStatus === 'pending' ? 'Pending' : 'Not booked'}
      </span>
      <p>{external?.bookingIssue || externalReadError || calendarReadError || 'No First Learning Session has been verified yet.'}</p>
      {external?.skillsCoach?.name && <p>Skills Coach: <strong>{external.skillsCoach.name}</strong></p>}
      {(externalReadError || calendarReadError) && <button type="button" className="font-semibold text-primary-700 underline" onClick={() => setReloadKey(value => value + 1)}>Retry booking details</button>}
      <p className="text-xs text-foreground-600">MCM and Progress Review reservations are separate calendar activities.</p>
    </div>;
  }

  const scheduledDate = session.scheduledDate;
  const scheduledTime = (session.scheduledTime || '').slice(0, 5);
  // Compared as ISO strings in UK time: the session is in the past only once
  // its whole day has gone, so a session later today can still be moved.
  const past = scheduledDate < ukToday();
  const when = `${dayLabel(scheduledDate)}${scheduledTime ? ` at ${clockLabel(scheduledTime)}` : ''}`;

  const start = () => {
    setDate(scheduledDate);
    setTime(scheduledTime || '09:00');
    setError('');
    setMessage('');
    setOpen(true);
  };

  const [hour, minute] = time ? time.split(':').map(Number) : [null, null];
  const setPart = (h: number | null, m: number | null) => {
    if (h === null) return;
    setTime(`${String(h).padStart(2, '0')}:${String(m ?? 0).padStart(2, '0')}`);
  };

  const unchanged = date === scheduledDate && time === scheduledTime;

  const save = async () => {
    if (saving || !date || !time || unchanged) return;
    setSaving(true);
    setError('');
    setMessage('');
    try {
      // Offset pinned to Europe/London, not the browser's: the backend reads
      // the time as UK wall clock, the same convention the booking used.
      const offset =
        (12 -
          Number(
            new Intl.DateTimeFormat('en-GB', {
              timeZone: 'Europe/London',
              hour: '2-digit',
              hourCycle: 'h23',
            }).format(new Date(`${date}T12:00:00Z`)),
          )) *
        60;
      const result = await rescheduleLearnerCalendarSession(kind, learnerId, {
        eventKey: session.eventKey,
        scheduledDate: date,
        scheduledTime: time,
        durationMinutes: session.durationMinutes || 60,
        timezoneOffsetMinutes: offset,
      });
      setSession(result.event);
      setOpen(false);
      // A Graph warning means the row moved but Microsoft has not confirmed
      // it — saying "moved" alone would imply an invite nobody has received.
      setMessage(
        result.warning
          ? `Session moved. ${result.warning} Check the learner's calendar before telling them it is confirmed.`
          : 'Session moved. The organiser and learner have been sent the new invitation.',
      );
      onMoved?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not move the session. Please try again.');
    } finally {
      setSaving(false);
    }
  };

  const cell = (selected: boolean) =>
    `w-full px-3 py-1 text-[12px] tabular-nums text-left transition-smooth cursor-pointer ${
      selected ? 'bg-violet-600 text-white font-semibold' : 'text-slate-600 hover:bg-slate-100'
    }`;

  return (
    <div className="min-w-0">
      {isTab && <div className="mb-4 space-y-2 text-sm text-foreground-700">
        <span role="status" className={`inline-flex rounded-full px-3 py-1 text-xs font-semibold ${session.syncState === 'synced' ? 'bg-emerald-100 text-emerald-800' : 'bg-amber-100 text-amber-900'}`}>
          {session.syncState === 'synced' ? 'Verified' : 'Pending'}
        </span>
        <p>Skills Coach: <strong>{session.coachName || external?.skillsCoach?.name || 'Not assigned'}</strong></p>
        <p>First Learning Session date and UK-local time: <strong>{when} UK</strong>{session.durationMinutes ? ` · ${session.durationMinutes} minutes` : ''}</p>
        {session.syncState === 'synced' && session.meetingLink?.includes('teams.microsoft.com') && <a href={session.meetingLink} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center font-semibold text-primary-700 underline">Verified Teams meeting</a>}
        <p className="text-xs text-foreground-600">MCM and Progress Review reservations are separate calendar activities.</p>
      </div>}
      <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
        {kind === 'apprenticeship'
          ? session.syncState === 'synced' ? 'Provisional Start Date · First session' : 'First session · Awaiting confirmation'
          : 'First session'}
      </span>
      <div className="mt-1.5 flex flex-wrap items-center gap-2">
        <span className="text-[13px] font-medium text-slate-800">{when}</span>
        {past ? (
          // Not an error — just why there is no button. The date is still shown
          // because it records the original appointment.
          <span className="text-[11px] text-slate-500">already held</span>
        ) : (
          !open && (
            <button
              type="button"
              onClick={start}
              className="inline-flex items-center gap-1.5 rounded-lg bg-violet-100 px-3 py-1.5 text-[12px] font-semibold text-violet-800 hover:bg-violet-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-500 focus-visible:ring-offset-2"
            >
              <i className="ri-calendar-event-line" aria-hidden="true" />
              Reschedule
            </button>
          )
        )}
      </div>
      {kind === 'apprenticeship' && session.syncState === 'synced' && confirmedStartDate && confirmedStartDate !== scheduledDate &&
        <p role="status" className="mt-2 text-xs text-amber-800">The recorded programme Start Date differs from this provisional appointment. Review the dates and document previews before issuing or revising documents.</p>}

      {open && (
        <div className="mt-2 rounded-xl border border-slate-200 bg-white p-3">
          <div className="flex flex-wrap items-start gap-3">
            <div className="flex min-w-0 flex-col gap-1.5">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                New date
              </span>
              <DatePickerField label="New date" hideLabel value={date} min={ukToday()} disabled={saving} onChange={value => { setDate(value); setError(''); }} />
            </div>
            <div className="flex flex-col gap-1.5">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                New time (UK)
              </span>
              <div className="inline-flex overflow-hidden rounded-lg border border-slate-300 bg-white divide-x divide-slate-200">
                <ul className="max-h-32 w-14 overflow-y-auto" aria-label="Hour">
                  {HOURS.map(h => (
                    <li key={h}>
                      <button type="button" aria-pressed={hour === h} disabled={saving}
                        onClick={() => setPart(h, minute)} className={cell(hour === h)}>
                        {String(h).padStart(2, '0')}
                      </button>
                    </li>
                  ))}
                </ul>
                <ul className="max-h-32 w-14 overflow-y-auto" aria-label="Minute">
                  {MINUTES.map(m => (
                    <li key={m}>
                      <button type="button" aria-pressed={minute === m} disabled={saving || hour === null}
                        onClick={() => setPart(hour, m)}
                        className={`${cell(minute === m)} disabled:opacity-40 disabled:cursor-not-allowed`}>
                        {String(m).padStart(2, '0')}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>

          <p className="mt-2 text-[11px] text-slate-500">
            {kind === 'apprenticeship'
              ? 'Moves the existing meeting with its recorded organiser. The confirmed programme dates and issued documents do not change.'
              : 'Moves the existing meeting with its recorded organiser and updates the learner’s start date.'}
          </p>

          <div className="mt-2 flex items-center gap-2">
            <button
              type="button"
              onClick={() => void save()}
              disabled={saving || unchanged || !date || !time}
              className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-3 py-2 text-[12px] font-semibold text-white hover:bg-violet-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-500 focus-visible:ring-offset-2 disabled:opacity-60 disabled:cursor-not-allowed"
            >
              <i className={saving ? 'ri-loader-4-line animate-spin' : 'ri-check-line'} aria-hidden="true" />
              {saving ? 'Moving…' : 'Move session'}
            </button>
            <button
              type="button"
              onClick={() => { setOpen(false); setError(''); }}
              disabled={saving}
              className="rounded-lg px-3 py-2 text-[12px] font-medium text-slate-600 hover:bg-slate-100 disabled:opacity-60"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {error && <p role="alert" className="mt-2 max-w-sm text-xs text-red-700">{error}</p>}
      {message && <p role="status" className="mt-2 max-w-sm text-xs text-emerald-700">{message}</p>}
    </div>
  );
}
