import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { useAuth } from "@/hooks/useAuth.helpers";
import {
  bookLearnerCalendarSession,
  updateExternalFirstSession,
  fetchFirstSessionSlots,
  fetchLearnerFirstSession,
  ukOffsetForDate,
  type LearnerFirstSession,
  type SessionSlot,
} from '@/api/learnerCalendar';
import type { LearnerKind } from '@/api/learnerDetail';
import { SessionSlotPicker } from './SessionSlotPicker';
import { DatePickerField } from './DatePickerField';
import { slotLabel } from "./SessionSlotPicker.helpers";
import { RouteLoadingSkeleton } from './RouteLoadingSkeleton';
import { ukSessionDate, ukSessionTime } from '@/lib/firstSessionDisplay';

// ============================================================================
// The learner's first session is their own first task.
//
// It used to be arranged by whoever enrolled them, on the create form. Now the
// learner signs in, books it with their case owner, and waits until the day —
// so nothing about their programme opens before the session that starts it.
//
// Two states, both decided by the server (`access`), never by this browser: a
// learner must not reach their programme early by changing their own clock.
//
//   'enrolling' -> nothing; an apprentice books only once every enrolment
//                  step is done, and until then their enrolment is the page
//                  they need (useOnboardingRedirect keeps them on it)
//   'book'      -> the booking screen below
//   'waiting'   -> the holding screen below
//   'open'      -> nothing; the programme renders normally
//
// Note this is NOT the cohort start-date lockout that LearnerProgrammeGate
// used to apply and that was deliberately removed. That held learners out of
// modules they had already been assigned. This is the one meeting that has to
// happen before there is a programme to be let into at all.
// ============================================================================

/** Paths a held learner can still reach. Support and their own profile stay
 *  open: somebody who cannot book, or who thinks the date is wrong, needs a
 *  way to say so that is not "email an address they do not have". */
const ALWAYS_OPEN = ['/messages', '/learner/messages', '/learner/support', '/profile',
  '/learner/onboarding/next-steps'];

const exempt = (path: string) =>
  ALWAYS_OPEN.some(base => path === base || path.startsWith(`${base}/`));

/** Tomorrow in UK time — the earliest a first session can be booked.
 *
 *  The server refuses a past date anyway (booking_date_restriction); this just
 *  stops the date field offering one. */
function earliestBookable(): string {
  const day = new Date();
  day.setDate(day.getDate() + 1);
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Europe/London', year: 'numeric', month: '2-digit', day: '2-digit',
  }).format(day);
}

function longDate(date: string): string {
  const parsed = new Date(`${date}T12:00:00`);
  if (Number.isNaN(parsed.getTime())) return date;
  return parsed.toLocaleDateString('en-GB', {
    weekday: 'long', day: 'numeric', month: 'long', year: 'numeric',
  });
}

function embeddableBookingsUrl(value: string): boolean {
  try {
    const url = new URL(value);
    return url.protocol === 'https:'
      && ['bookings.cloud.microsoft', 'outlook.office.com'].includes(url.hostname)
      && /^\/book\/[^/]+\/s\/[^/]+/i.test(url.pathname);
  } catch {
    return false;
  }
}

const BOOKING_CHECK_DELAYS = [1_500, 10_000, 20_000, 30_000, 45_000, 60_000] as const;
const BOOKING_CHECK_WINDOW_MS = 15 * 60_000;
const BOOKING_CHECK_LIMIT = 18;
const BOOKING_RETURN_THROTTLE_MS = 15_000;

export function FirstSessionGate({ children }: { children: ReactNode }) {
  const { auth } = useAuth();
  const account = auth.account;
  // Only the learner's own session holds them up. Staff and admins carry a
  // different role and never reach this; an account that is both a staff
  // member and a learner (login/learner_enrolment.py) is gated on their own
  // record and nowhere else, which the role check already gives us because
  // reviewing somebody else's page is done from a staff-role session.
  if (account?.role !== 'learner') return <>{children}</>;
  return <LearnerFirstSessionGate key={account.subjectId}>{children}</LearnerFirstSessionGate>;
}

function LearnerFirstSessionGate({ children }: { children: ReactNode }) {
  const { auth, logout } = useAuth();
  const { pathname } = useLocation();
  const account = auth.account;
  const kind: LearnerKind = account?.learnerType === 'commercial' ? 'commercial' : 'apprenticeship';
  const learnerId = String(account?.subjectId ?? '');

  const [state, setState] = useState<LearnerFirstSession | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');

  const load = useCallback((signal?: AbortSignal) => {
    setLoading(true);
    setLoadError('');
    return fetchLearnerFirstSession(kind, learnerId, signal)
      .then(result => { if (!signal?.aborted) setState(result); })
      .catch((err: Error) => {
        if (signal?.aborted) return;
        setLoadError(err.message || 'Could not check your first session.');
      })
      .finally(() => { if (!signal?.aborted) setLoading(false); });
  }, [kind, learnerId]);
  const onBooked = useCallback(() => { void load(); }, [load]);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  if (exempt(pathname)) return <>{children}</>;
  if (loading && !state) return <RouteLoadingSkeleton />;

  // A gate that cannot reach the server must not become a lockout: the learner
  // has done nothing wrong, and holding them out on a network error would be
  // the same screen as holding them out on purpose.
  if (loadError && !state) return <>{children}</>;
  if (!state || state.access === 'open' || state.access === 'enrolling') return <>{children}</>;

  return (
    <Holding
      state={state}
      kind={kind}
      learnerId={learnerId}
      onBooked={onBooked}
      onSignOut={logout}
    />
  );
}

function Holding({ state, kind, learnerId, onBooked, onSignOut }: {
  state: LearnerFirstSession;
  kind: LearnerKind;
  learnerId: string;
  onBooked: () => void;
  onSignOut: () => void;
}) {
  return (
    <div className="min-h-screen bg-background-200 px-4 py-10">
      <div className="mx-auto max-w-xl rounded-2xl border border-foreground-200 bg-background-50 p-6 sm:p-8">
        {state.access === 'waiting'
          ? <Waiting state={state} kind={kind} learnerId={learnerId} onRefresh={onBooked} />
          : <Booking state={state} kind={kind} learnerId={learnerId} onBooked={onBooked} />}
        <div className="mt-6 flex flex-wrap items-center gap-4 border-t border-foreground-100 pt-4 text-[13px]">
          <Link to="/learner/support" className="text-primary-600 hover:underline">Contact support</Link>
          <button type="button" onClick={onSignOut} className="text-foreground-500 hover:underline">
            Sign out
          </button>
        </div>
      </div>
    </div>
  );
}

/** Booked; shown until the session day (also on the learner's First Learning Session page). */
export function Waiting({ state, kind, learnerId, onRefresh }: {
  state: LearnerFirstSession;
  kind?: LearnerKind;
  learnerId?: string;
  onRefresh?: () => void;
}) {
  const [verificationError, setVerificationError] = useState('');
  const verifying = useRef(false);
  const lastAutomaticCheck = useRef(0);
  const checkChanges = useCallback(async () => {
    if (!kind || !learnerId || verifying.current) return;
    verifying.current = true;
    try {
      const result = await updateExternalFirstSession(kind, learnerId, 'verify');
      setVerificationError('');
      if (result.status !== state.externalAppointment?.status
          || result.startsAt !== state.externalAppointment?.startsAt
          || result.endsAt !== state.externalAppointment?.endsAt
          || result.meetingLink !== state.externalAppointment?.meetingLink
          || result.displayStatus !== state.externalAppointment?.displayStatus) onRefresh?.();
    } catch (reason) {
      setVerificationError(reason instanceof Error ? reason.message : 'Could not check Microsoft Bookings.');
    } finally {
      verifying.current = false;
    }
  }, [kind, learnerId, onRefresh, state.externalAppointment]);
  useEffect(() => {
    if (!state.externalBookingUrl || !state.externalAppointment) return;
    const onReturn = () => {
      if (document.visibilityState !== 'visible' || Date.now() - lastAutomaticCheck.current < 30_000) return;
      lastAutomaticCheck.current = Date.now();
      void checkChanges();
    };
    onReturn();
    window.addEventListener('focus', onReturn);
    document.addEventListener('visibilitychange', onReturn);
    return () => { window.removeEventListener('focus', onReturn); document.removeEventListener('visibilitychange', onReturn); };
  }, [state.externalBookingUrl, state.externalAppointment, checkChanges]);
  const time = state.externalAppointment?.startsAt ? ukSessionTime(state.externalAppointment.startsAt)
    : (state.event?.scheduledTime || '').slice(0, 5);
  const endTime = ukSessionTime(state.externalAppointment?.endsAt);
  const sessionDate = ukSessionDate(state.externalAppointment?.startsAt) ||
    (state.provisionalStartDate ? longDate(state.provisionalStartDate) : '');
  const confirmed = state.bookingStatus === 'confirmed';
  const meetingLink = confirmed ? state.event?.meetingLink || state.externalAppointment?.meetingLink : '';

  return (
    <>
      <span className="text-[12px] font-semibold text-primary-700" role="status">
        {confirmed ? 'Booking confirmed'
          : state.bookingStatus === 'review_required' ? 'Requires Admin review' : 'Needs verification'}
      </span>
      {confirmed && state.externalAppointment?.displayStatus === 'Rescheduled' &&
        <p className="mt-1 text-[12px] text-primary-700">Rescheduled appointment</p>}
      <h1 className="mt-2 text-xl font-semibold text-foreground-900">
        {confirmed && sessionDate ? `First Learning Session: ${sessionDate}`
          : state.bookingStatus === 'review_required' ? 'Your appointment needs programme team review'
            : 'Your appointment still needs confirmation'}
      </h1>
      <p className="mt-3 text-[14px] leading-relaxed text-foreground-600">
        Your first session with{' '}
        <span className="font-semibold text-foreground-800">
          {state.skillsCoach?.name || state.caseOwner?.name || 'your Skills Coach'}
        </span>
        {confirmed && time ? <> is at <span className="font-semibold text-foreground-800">{slotLabel(time)}</span> UK time</> : null}.
        {confirmed ? ' Your programme date and training plan will be confirmed after Admin review.' : ' Please contact your programme team before relying on this time.'}
      </p>
      {confirmed && <div className="mt-3 space-y-1 text-[13px] text-foreground-700">
        {endTime && time && <p>Session time: {time}–{endTime} UK time{state.externalAppointment?.durationMinutes
          ? ` · ${state.externalAppointment.durationMinutes} minutes` : ''}</p>}
        {state.provisionalStartDate && <p>Proposed Start Date: {longDate(state.provisionalStartDate)}</p>}
        <p>Official Start Date: {state.adminStartDateApproval === 'approved' ? 'Approved by Admin' : 'Pending Admin approval'}</p>
      </div>}
      <div className="mt-5 flex flex-wrap items-center gap-2">
        {meetingLink && (
          <a
            href={meetingLink}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-2 rounded-xl bg-primary-500 px-4 py-2.5 text-[13px] font-semibold text-white hover:bg-primary-600"
          >
            <i className="ri-vidicon-line" aria-hidden="true" />
            Join the Teams meeting
          </a>
        )}
      </div>
      <p className="mt-4 text-[12px] text-foreground-400">
        {confirmed ? 'Check your email for the invitation.' : 'An invitation has not yet been verified.'}
      </p>
      {state.externalBookingUrl && <div className="mt-3 text-[12px] text-foreground-600">
        <p>Use the reschedule or cancellation link in your Microsoft confirmation email. We check for changes when you return to this page.</p>
        {verificationError && <p role="alert" className="mt-2 text-red-700">{verificationError}</p>}
      </div>}
    </>
  );
}

/** The case owner's free hours for a chosen day.
 *
 *  Reloaded whenever the date changes, because availability is a property of
 *  the day, not of the form. A time already picked is cleared when the new
 *  day does not offer it — otherwise changing the date could silently keep a
 *  selection the case owner is busy for.
 */
function useSessionSlots(
  kind: LearnerKind,
  learnerId: string,
  date: string,
  onUnavailable: () => void,
) {
  const [slots, setSlots] = useState<SessionSlot[]>([]);
  const [unconfirmed, setUnconfirmed] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!date) {
      setSlots([]);
      setUnconfirmed('');
      setError('');
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setError('');
    fetchFirstSessionSlots(kind, learnerId, date, controller.signal)
      .then(result => {
        if (controller.signal.aborted) return;
        setSlots(result.slots);
        setUnconfirmed(result.unconfirmed);
        onUnavailable();
      })
      .catch((err: Error) => {
        if (controller.signal.aborted) return;
        setSlots([]);
        setUnconfirmed('');
        setError(err.message || 'Could not check your Skills Coach’s calendar.');
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
    // `onUnavailable` is a stable callback from the caller; re-running on a new
    // identity would refetch the same day on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, learnerId, date]);

  return { slots, unconfirmed, loading, error };
}

/** True when the picked time is one the case owner is actually free for.
 *
 *  Checked before booking as well as in the picker: the slots were read when
 *  the date was chosen, and somebody else may have taken the hour since. The
 *  backend checks again too — this only keeps the button honest. */
function bookable(slots: SessionSlot[], time: string): boolean {
  return slots.some(slot => slot.time === time && slot.available);
}

/** The booking form (also on the learner's First Learning Session page). */
export function Booking({ state, kind, learnerId, onBooked }: {
  state: LearnerFirstSession;
  kind: LearnerKind;
  learnerId: string;
  onBooked: () => void;
}) {
  const [date, setDate] = useState('');
  const [time, setTime] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [verificationError, setVerificationError] = useState('');
  const beginPromise = useRef<ReturnType<typeof updateExternalFirstSession> | null>(null);
  const beginAttempts = useRef(0);
  const beginCompleted = useRef(false);
  const [checksFinished, setChecksFinished] = useState(false);
  const [autoChecking, setAutoChecking] = useState(false);
  const [frameLoaded, setFrameLoaded] = useState(false);
  const [frameTimedOut, setFrameTimedOut] = useState(false);

  // Changing the day drops the hour: the new day has its own free hours, and
  // keeping a selection made against the old one would book a time the case
  // owner may well be busy for.
  const { slots, unconfirmed, loading, error: slotsError } = useSessionSlots(
    kind, learnerId, date, () => setTime(''),
  );

  const owner = state.skillsCoach || state.caseOwner;
  const embedded = typeof window !== 'undefined' && window.location.protocol === 'https:'
    && Boolean(state.externalBookingUrl && embeddableBookingsUrl(state.externalBookingUrl));

  useEffect(() => {
    if (!embedded) return;
    setFrameLoaded(false);
    setFrameTimedOut(false);
    const timer = window.setTimeout(() => setFrameTimedOut(true), 20_000);
    return () => window.clearTimeout(timer);
  }, [embedded, state.externalBookingUrl]);

  // Record the start of this booking attempt before looking for a new Graph
  // appointment. The endpoint is idempotent; retry transient failures without
  // asking the learner to initiate verification.
  useEffect(() => {
    if (!state.externalBookingUrl || state.externalAppointment?.status !== 'not-booked') return;
    let active = true;
    let retryTimer: number | undefined;
    let nextRetryAt = 0;
    const begin = () => {
      if (!active || beginCompleted.current || document.visibilityState === 'hidden' || beginAttempts.current >= 4) return;
      if (!beginPromise.current) {
        beginAttempts.current += 1;
        beginPromise.current = updateExternalFirstSession(kind, learnerId, 'begin');
      }
      const request = beginPromise.current;
      void request.then(() => {
        beginCompleted.current = true;
        if (active) { setError(''); onBooked(); }
      }).catch(reason => {
        if (!active) return;
        setError(reason instanceof Error ? reason.message : 'Could not prepare booking verification.');
        if (beginAttempts.current < 4) {
          const delay = [5_000, 15_000, 30_000][Math.min(beginAttempts.current - 1, 2)];
          nextRetryAt = Date.now() + delay;
          if (document.visibilityState === 'visible') {
            retryTimer = window.setTimeout(() => { retryTimer = undefined; begin(); }, delay);
          }
        }
      }).finally(() => { if (beginPromise.current === request) beginPromise.current = null; });
    };
    const onVisibility = () => {
      if (document.visibilityState === 'hidden') {
        if (retryTimer !== undefined) window.clearTimeout(retryTimer);
        retryTimer = undefined;
      } else if (!beginCompleted.current && !beginPromise.current && retryTimer === undefined && beginAttempts.current < 4) {
        retryTimer = window.setTimeout(() => { retryTimer = undefined; begin(); },
          Math.max(0, nextRetryAt - Date.now()));
      }
    };
    begin();
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      active = false;
      if (retryTimer !== undefined) window.clearTimeout(retryTimer);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [state.externalBookingUrl, state.externalAppointment?.status, kind, learnerId, onBooked]);

  // Only Graph can confirm this booking. Check for up to 15 visible minutes,
  // pause in background tabs, and stop on confirmation or Admin review.
  // Iframe load/close is deliberately not treated as booking evidence.
  useEffect(() => {
    if (!state.externalBookingUrl || state.booked || state.externalAppointment?.status !== 'pending') return;
    let active = true;
    let timer: number | undefined;
    let inFlight = false;
    let attempts = 0;
    let failures = 0;
    let lastCheck = 0;
    let nextAllowedCheck = 0;
    let hiddenAt = document.visibilityState === 'hidden' ? Date.now() : 0;
    let deadline = Date.now() + BOOKING_CHECK_WINDOW_MS;
    setChecksFinished(false);
    const schedule = (delay: number) => {
      if (timer !== undefined) window.clearTimeout(timer);
      timer = undefined;
      if (!active || document.visibilityState === 'hidden') return;
      if (attempts >= BOOKING_CHECK_LIMIT || Date.now() >= deadline) {
        setChecksFinished(true);
        return;
      }
      timer = window.setTimeout(() => { timer = undefined; void verify(); },
        Math.min(delay, deadline - Date.now()));
    };
    const verify = async () => {
      if (!active || inFlight || document.visibilityState === 'hidden') return;
      if (attempts >= BOOKING_CHECK_LIMIT || Date.now() >= deadline) {
        setChecksFinished(true);
        return;
      }
      inFlight = true;
      attempts += 1;
      lastCheck = Date.now();
      setAutoChecking(true);
      let resolved = false;
      try {
        const result = await updateExternalFirstSession(kind, learnerId, 'verify');
        if (!active) return;
        failures = 0;
        nextAllowedCheck = 0;
        setVerificationError('');
        if (result.status !== 'pending') { resolved = true; onBooked(); return; }
      } catch (reason) {
        failures += 1;
        nextAllowedCheck = Date.now() + Math.min(120_000, 30_000 * 2 ** (failures - 1));
        if (active) setVerificationError(reason instanceof Error ? reason.message : 'Microsoft booking verification is temporarily unavailable.');
      } finally {
        inFlight = false;
        if (active) {
          setAutoChecking(false);
          if (!resolved) {
            const ordinaryDelay = BOOKING_CHECK_DELAYS[Math.min(attempts, BOOKING_CHECK_DELAYS.length - 1)];
            const errorDelay = failures ? Math.min(120_000, 30_000 * 2 ** (failures - 1)) : 0;
            schedule(Math.max(ordinaryDelay, errorDelay));
          }
        }
      }
    };
    const onReturn = () => {
      if (document.visibilityState === 'hidden') {
        if (!hiddenAt) hiddenAt = Date.now();
        if (timer !== undefined) window.clearTimeout(timer);
        timer = undefined;
        return;
      }
      if (hiddenAt) { deadline += Date.now() - hiddenAt; hiddenAt = 0; }
      if (inFlight) return;
      if (Date.now() - lastCheck >= BOOKING_RETURN_THROTTLE_MS && Date.now() >= nextAllowedCheck) {
        if (timer !== undefined) window.clearTimeout(timer);
        timer = undefined;
        void verify();
      } else if (timer === undefined) {
        schedule(Math.max(BOOKING_RETURN_THROTTLE_MS - (Date.now() - lastCheck), nextAllowedCheck - Date.now()));
      }
    };
    schedule(BOOKING_CHECK_DELAYS[0]);
    window.addEventListener('focus', onReturn);
    document.addEventListener('visibilitychange', onReturn);
    return () => { active = false; if (timer !== undefined) window.clearTimeout(timer);
      window.removeEventListener('focus', onReturn); document.removeEventListener('visibilitychange', onReturn); };
  }, [state.externalBookingUrl, state.booked, state.externalAppointment?.status, kind, learnerId, onBooked]);

  if (state.externalBookingUrl) {
    // The frame is present throughout status refreshes. Only the authoritative
    // verification response can turn a pending appointment into a confirmed one.
    return <section aria-label="First session Microsoft booking" className="w-full min-w-0 space-y-4">
      <h1 className="text-xl font-semibold text-foreground-900">Book your First Learning Session</h1>
      <p className="text-[14px] leading-relaxed text-foreground-600">Choose a time with {owner?.name || 'your Skills Coach'} on Microsoft Bookings.</p>
      <p role="status" aria-busy={autoChecking} className="text-[13px] font-semibold text-primary-700">
        {checksFinished ? 'Booking still pending'
          : verificationError ? 'Verification temporarily unavailable'
          : state.externalAppointment?.status === 'not-booked' ? 'Not booked'
            : 'Checking your booking automatically...'}
      </p>
      {state.learnerIdentity && <div className="grid gap-3 rounded-xl border border-primary-100 bg-primary-50 p-3 text-[13px] text-foreground-700 sm:grid-cols-2">
        {([['Full name', state.learnerIdentity.name], ['Email', state.learnerIdentity.email]] as const).map(([label, value]) =>
          <div key={label} className="min-w-0">
            <label className="mb-1 block font-semibold" htmlFor={`booking-${label}`}>{label}</label>
            <div className="flex min-w-0 gap-2">
              <input id={`booking-${label}`} readOnly value={value} onFocus={event => event.currentTarget.select()}
                className="min-w-0 flex-1 rounded-lg border border-primary-200 bg-white px-2 py-2 text-[13px] text-foreground-900" />
              <button type="button" className="rounded-lg border border-primary-200 bg-white px-3 py-2 font-semibold text-primary-700 hover:bg-primary-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500"
                onClick={async () => { try { await navigator.clipboard.writeText(value); setError(`${label} copied.`); }
                  catch { setError(`Select the ${label.toLowerCase()} field and copy it manually.`); } }}
                aria-label={`Copy ${label.toLowerCase()}`}>Copy</button>
            </div>
          </div>)}
        <p className="sm:col-span-2">Enter this same email address in Microsoft Bookings so we can link the appointment to your account.</p>
      </div>}
      {embedded ? <>
        {!frameLoaded && !frameTimedOut && <p role="status" className="text-[13px] text-foreground-600">Loading Microsoft Bookings…</p>}
        {!frameLoaded && frameTimedOut && <p role="alert" className="text-[13px] text-foreground-600">The booking page is taking longer than expected. Use the link below if it does not appear.</p>}
        <iframe
          title={`Microsoft Bookings for ${owner?.name || 'your Skills Coach'}`}
          src={state.externalBookingUrl}
          onLoad={() => { setFrameLoaded(true); setFrameTimedOut(false); }}
          className="block h-[80dvh] min-h-[680px] max-h-[1000px] w-full min-w-0 rounded-xl border border-foreground-200 bg-white sm:min-h-[800px]"
          referrerPolicy="no-referrer"
          loading="eager"
        />
      </> : <p className="text-[13px] text-foreground-600">Microsoft Bookings can only appear inside a secure HTTPS page when embedding is supported. Open the coach’s booking page to choose a time.</p>}
      <a href={state.externalBookingUrl} target="_blank" rel="noopener noreferrer"
        className="inline-flex min-h-11 items-center gap-2 text-[13px] font-semibold text-primary-700 underline underline-offset-2">Open Microsoft Bookings in a new tab <i className="ri-external-link-line" aria-hidden="true" /></a>
      <p className="text-[12px] text-foreground-600">{checksFinished
        ? 'We have not found a matching booking yet. Return to this step later for another automatic check, or contact support if your booking remains unconfirmed.'
        : state.bookingStatus === 'pending' ? 'We will show your appointment and proposed Start Date as soon as Microsoft Bookings verifies them.'
          : 'Your appointment and proposed Start Date will appear here after Microsoft Bookings verifies them.'} Opening the page does not confirm a booking.</p>
      {verificationError && <p role="alert" className="text-[12px] text-foreground-700">{verificationError} We will check again automatically.</p>}
      {error && <p role={error.endsWith('copied.') ? 'status' : 'alert'} className="text-[12px] text-foreground-700">{error}</p>}
    </section>;
  }

  // Without a case owner there is nobody to meet. The learner cannot fix that
  // themselves, so this says who can rather than showing a form that will fail.
  if (!owner) {
    return (
      <>
        <h1 className="text-xl font-semibold text-foreground-900">
          Your first session cannot be booked yet
        </h1>
        <p className="mt-3 text-[14px] leading-relaxed text-foreground-600">
          {state.bookingIssue || 'An eligible Skills Coach must be assigned before booking. Please contact your programme team.'}
        </p>
      </>
    );
  }

  const book = async () => {
    if (saving || !date || !bookable(slots, time)) return;
    setSaving(true);
    setError('');
    try {
      await bookLearnerCalendarSession(kind, learnerId, {
        sessionType: 'first-session',
        scheduledDate: date,
        scheduledTime: time,
        durationMinutes: 60,
        timezoneOffsetMinutes: ukOffsetForDate(date),
      });
      onBooked();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not book your session. Please try again.');
      setSaving(false);
    }
  };

  return (
    <>
      <span className="text-[11px] font-semibold uppercase tracking-wider text-primary-600">
        Welcome
      </span>
      <h1 className="mt-2 text-xl font-semibold text-foreground-900">
        Book your first learning session
      </h1>
      <p className="mt-3 text-[14px] leading-relaxed text-foreground-600">
        Choose a one-hour session with your Skills Coach,{' '}
        <span className="font-semibold text-foreground-800">{owner.name}</span>. A confirmed
        appointment proposes a provisional Start Date. Admin will confirm your training plan and final date.
      </p>

      <div className="mt-5 flex flex-wrap items-start gap-4">
        <div className="flex flex-col gap-1.5">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-foreground-500">
            Date
          </span>
          <DatePickerField label="Date" hideLabel value={date} min={earliestBookable()} disabled={saving} onChange={value => { setDate(value); setError(''); }} />
          <span className="text-[11px] text-foreground-400">
            Weekdays only — not weekends or UK bank holidays.
          </span>
        </div>
      </div>

      <div className="mt-4 flex flex-col gap-1.5">
        <span id="first-session-time-label" className="text-[11px] font-semibold uppercase tracking-wider text-foreground-500">
          Time (UK)
        </span>
        {date ? (
          <SessionSlotPicker
            slots={slots}
            value={time}
            onChange={next => { setTime(next); setError(''); }}
            labelledBy="first-session-time-label"
            disabled={saving}
            loading={loading}
            error={slotsError}
            unconfirmed={unconfirmed}
          />
        ) : (
          <p className="text-[13px] text-foreground-500">
            Choose a date to see the times {owner.name} is free.
          </p>
        )}
      </div>

      {time && (
        <p className="mt-2 text-[12px] text-foreground-500">
          Session at <span className="font-semibold">{slotLabel(time)}</span> UK time.
        </p>
      )}

      <button
        type="button"
        onClick={() => void book()}
        disabled={saving || !date || !bookable(slots, time)}
        className="mt-5 inline-flex items-center gap-2 rounded-xl bg-primary-500 px-4 py-2.5 text-[13px] font-semibold text-white hover:bg-primary-600 disabled:opacity-60 disabled:cursor-not-allowed"
      >
        <i className={saving ? 'ri-loader-4-line animate-spin' : 'ri-calendar-check-line'} aria-hidden="true" />
        {saving ? 'Booking…' : 'Book my first session'}
      </button>

      {error && <p role="alert" className="mt-3 text-[13px] text-red-700">{error}</p>}
    </>
  );
}
