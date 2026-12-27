import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { WorkspaceShell } from '@/components/feature/WorkspaceShell';
import { RowsSkeleton } from '@/components/feature/Skeletons';
import { Booking, Waiting } from '@/components/feature/FirstSessionGate';
import { roleNavMap } from '@/mocks/navigation';
import { useMyLearner } from '@/hooks/useMyLearner';
import { fetchLearnerFirstSession, type LearnerFirstSession } from '@/api/learnerCalendar';
import { btnSecondary } from '@/pages/users/components/ui';
import styles from './firstSession.module.css';

const learnerNav = roleNavMap.learner;

/**
 * First Learning Session — available after enrolment submission when an
 * eligible Skills Coach has been explicitly assigned and configured.
 *
 * Whether they may is the server's call (`canBook`), so a stale sidebar or a
 * typed address cannot book early; the booking endpoint refuses it too.
 */
export default function LearnerFirstSessionPage() {
  const { kind, id } = useMyLearner();
  const [state, setState] = useState<LearnerFirstSession | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    setError(null);
    fetchLearnerFirstSession(kind, id)
      .then(setState)
      .catch((e: Error) => setError(e.message));
  }, [kind, id]);

  useEffect(load, [load]);

  const canBook = state?.canBook ?? false;

  return (
    <WorkspaceShell
      role="learner"
      roleLabel={learnerNav.label}
      navItems={learnerNav.items}
      workspaceLabel={learnerNav.workspaceLabel}
      pageTitle="First Learning Session"
      pageSubtitle={state?.bookingStatus === 'confirmed' ? 'Your confirmed session details' : 'Book the session that starts your programme'}
    >
      <main className={styles.page}>
        <div className={state && !canBook && !error ? undefined : `${styles.workflow} ${error || !state ? styles.feedback : ''}`}>
          {error ? (
            <div className="text-center">
              <p className="text-[13px] text-red-600"><i className="ri-error-warning-line mr-1.5" aria-hidden="true" />{error}</p>
              <button className={`${btnSecondary} mt-4`} onClick={load}><i className="ri-refresh-line" aria-hidden="true" />Retry</button>
            </div>
          ) : !state ? (
            <RowsSkeleton rows={3} />
          ) : state.booked ? (
            <Waiting state={state} kind={kind} learnerId={id} onRefresh={load} />
          ) : !canBook ? (
            <section aria-label="First session booking status" className="space-y-3 text-sm text-foreground-700">
              <h2 className="text-lg font-semibold text-foreground-900">First session booking is not ready yet</h2>
              <p>{state.access === 'enrolling' ? 'Submit your enrolment to continue.' : state.bookingIssue || 'Your programme team is preparing your Skills Coach booking.'}</p>
              <Link className="font-semibold text-primary-600 hover:underline" to={state.access === 'enrolling' ? '/learner/onboarding' : '/learner/support'}>{state.access === 'enrolling' ? 'Return to enrolment' : 'Contact support'}</Link>
            </section>
          ) : (
            <Booking state={state} kind={kind} learnerId={id} onBooked={load} />
          )}
        </div>
      </main>
    </WorkspaceShell>
  );
}
