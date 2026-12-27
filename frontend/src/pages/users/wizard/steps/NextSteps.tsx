import { useContext, useEffect } from 'react';
import { Booking, Waiting } from '@/components/feature/FirstSessionGate';
import { useLearnerEnrolmentVisuals } from '@/features/learner-enrolment/enrolmentPresentation';
import { RichText } from '../layout/RichText';
import { useText } from '../layout/textsContext';
import { FirstSessionStepContext } from './FirstSessionStepContext';
import { FinalStepHeader } from './FinalStepHeader';
import { StepHeading } from './fields';
import styles from './finalSteps.module.css';

/** Builder-managed explanation with a live, learner-only First Learning Session action. */
export default function NextSteps() {
  const t = useText();
  const learner = useLearnerEnrolmentVisuals();
  const firstSession = useContext(FirstSessionStepContext);
  const state = firstSession?.session;
  const coachName = state?.skillsCoach?.name;
  const submitted = firstSession?.submitted ?? false;
  useEffect(() => {
    if (!learner || !submitted || firstSession?.loading || window.location.hash !== '#first-session-booking') return;
    const frame = window.requestAnimationFrame(() => document.getElementById('first-session-booking')
      ?.scrollIntoView?.({ block: 'start' }));
    return () => window.cancelAnimationFrame(frame);
  }, [learner, submitted, firstSession?.loading]);

  return (
    <div className={learner ? `${styles.finalStep} ${styles.nextStep}` : undefined}>
      {learner ? <FinalStepHeader title={t('block.nextSteps.title')} calendar /> : <StepHeading title={t('block.nextSteps.title')} />}
      <RichText
        source={t('block.nextSteps.body')}
        classes={learner ? { container: styles.nextRich, heading: styles.nextHeading, subheading: styles.nextSubheading,
          paragraph: styles.nextParagraph, list: styles.nextList, link: styles.nextLink } : {
          container: 'max-w-3xl space-y-3 text-[14px] leading-relaxed text-foreground-700',
          heading: 'font-heading text-[16px] font-semibold text-primary-700 pt-3 first:pt-0',
          list: 'list-disc space-y-1 pl-5',
          link: 'font-medium text-primary-600 hover:underline',
        }}
      />
      {learner && firstSession && (
        <section id="first-session-booking" className="mt-6 w-full min-w-0 scroll-mt-6 rounded-xl border border-primary-200 bg-primary-50 p-3 text-sm text-foreground-700 sm:p-4" aria-label="First Learning Session">
          {coachName && <p className="font-medium">Your assigned Skills Coach: <strong>{coachName}</strong></p>}
          {!submitted ? (
            <p className="mt-2">Select Submit &amp; Book First Learning Session when all required steps are complete. Booking opens here only after your enrolment is successfully submitted.</p>
          ) : (
            <>
              <h2 className="mt-2 font-semibold text-foreground-900">Your enrolment has been submitted</h2>
              <p className="mt-2">Your enrolment team will review Suitability and RPL, confirm your Training Plan and official Start Date, then make each applicable document and review available for signing when ready.</p>
              <div className="mt-4 min-w-0 bg-white p-2 sm:p-3">
                {firstSession.loading && !state ? <p role="status">Checking your Skills Coach booking options…</p>
                  : firstSession.error && !state ? <p role="alert">Booking status is unavailable: {firstSession.error} <button type="button" onClick={firstSession.refresh} className="ml-2 font-semibold text-primary-700 underline">Try again</button></p>
                    : state?.booked || (state?.externalBookingUrl && state.bookingStatus === 'review_required')
                      ? <Waiting state={state} kind={firstSession.kind} learnerId={firstSession.learnerId} onRefresh={firstSession.refresh} />
                      : state?.canBook ? <Booking state={state} kind={firstSession.kind} learnerId={firstSession.learnerId} onBooked={firstSession.refresh} />
                        : <p role="status">{state?.bookingStatus === 'review_required' ? 'Requires Admin review. ' : 'Awaiting booking. '}{state?.bookingIssue || 'Your programme team is preparing your Skills Coach booking configuration. Please check again shortly.'}</p>}
                {firstSession.error && state && <p role="alert" className="mt-3 text-xs">Booking status could not be refreshed: {firstSession.error} <button type="button" onClick={firstSession.refresh} className="font-semibold text-primary-700 underline">Try again</button></p>}
              </div>
              {state?.bookingStatus !== 'confirmed' && <p className="mt-3 text-xs">You can return to this step later if booking is incomplete. Your submitted enrolment remains saved.</p>}
            </>
          )}
        </section>
      )}
    </div>
  );
}
