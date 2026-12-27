// @vitest-environment-options {"url":"https://localhost:3001/learner/onboarding/next-steps"}
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import NextSteps from '../steps/NextSteps';
import { LearnerEnrolmentVisualContext } from '@/features/learner-enrolment/enrolmentPresentation';
import { WizardTextsContext } from '../layout/textsContext';
import { FirstSessionStepContext, type FirstSessionStepState } from '../steps/FirstSessionStepContext';
import type { LearnerFirstSession } from '@/api/learnerCalendar';

const session: LearnerFirstSession = {
  caseOwner: null,
  skillsCoach: { name: 'Assigned Coach', email: 'coach@example.test' },
  learnerIdentity: { id: 1631, name: 'Stephanie Margaret Smith', email: 'learner@example.test' },
  externalBookingUrl: 'https://bookings.cloud.microsoft/book/assigned-coach/s/first-session',
  booked: false,
  event: null,
  startsOn: null,
  access: 'book',
  canBook: true,
};

function renderLearner(submitted: boolean, override: Partial<LearnerFirstSession> = {}) {
  const value: FirstSessionStepState = {
    submitted, kind: 'apprenticeship', learnerId: '1631',
    session: { ...session, ...override }, loading: false, error: '', refresh: vi.fn(),
  };
  return render(<MemoryRouter><LearnerEnrolmentVisualContext.Provider value={true}>
    <FirstSessionStepContext.Provider value={value}><NextSteps /></FirstSessionStepContext.Provider>
  </LearnerEnrolmentVisualContext.Provider></MemoryRouter>);
}

describe('What Happens Now? step', () => {
  it('uses First Learning Session wording for a historical layout without a text override', () => {
    render(<NextSteps />);
    expect(screen.getByText('Your Next Step: Book Your First Learning Session')).toBeInTheDocument();
    expect(screen.getByText(/Programme Suitability, Recognition of Prior Learning/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'office@kentbusinesscollege.com' })).toHaveAttribute('href', 'mailto:office@kentbusinesscollege.com');
    expect(screen.queryByText(/Compliance Meeting|Student Support|Digital Apprenticeship Service/)).not.toBeInTheDocument();
  });

  it('preserves an unrelated published builder wording override', () => {
    render(<WizardTextsContext.Provider value={{ 'block.nextSteps.body': '## Custom programme next step\nCustom instructions.' }}><NextSteps /></WizardTextsContext.Provider>);
    expect(screen.getByText('Custom programme next step')).toBeInTheDocument();
    expect(screen.queryByText('Your Next Step: Book Your First Learning Session')).not.toBeInTheDocument();
  });

  it('shows the effective coach and waits for authoritative submission before booking', () => {
    renderLearner(false);
    expect(screen.getByText('Assigned Coach')).toBeInTheDocument();
    expect(screen.getByText(/Booking opens here only after your enrolment is successfully submitted/)).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Open Microsoft Bookings/ })).not.toBeInTheDocument();
  });

  it('uses the effective coach booking URL after submission on the same step', () => {
    renderLearner(true);
    expect(screen.getByText('Your enrolment has been submitted')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Open Microsoft Bookings/ })).toHaveAttribute('href', session.externalBookingUrl);
    expect(screen.getByRole('textbox', { name: 'Full name' })).toHaveValue('Stephanie Margaret Smith');
    expect(screen.getByRole('textbox', { name: 'Email' })).toHaveValue('learner@example.test');
    expect(screen.getByRole('button', { name: 'Copy email' })).toBeInTheDocument();
    expect(screen.getByText(/same email address in Microsoft Bookings/)).toBeInTheDocument();
    expect(screen.getByText(/Opening the page does not confirm a booking/)).toBeInTheDocument();
  });

  it('keeps the embedded booking frame mounted while refreshing status', () => {
    const value: FirstSessionStepState = {
      submitted: true, kind: 'apprenticeship', learnerId: '77',
      session: { ...session, externalAppointment: { status: 'pending' }, bookingStatus: 'pending' },
      loading: false, error: '', refresh: vi.fn(),
    };
    const content = (loading: boolean) => <MemoryRouter><LearnerEnrolmentVisualContext.Provider value={true}>
      <FirstSessionStepContext.Provider value={{ ...value, loading }}><NextSteps /></FirstSessionStepContext.Provider>
    </LearnerEnrolmentVisualContext.Provider></MemoryRouter>;
    const view = render(content(false));
    const frame = screen.getByTitle('Microsoft Bookings for Assigned Coach');
    view.rerender(content(true));
    expect(screen.getByTitle('Microsoft Bookings for Assigned Coach')).toBe(frame);
  });

  it('shows a pending state when the coach booking configuration is unavailable', () => {
    renderLearner(true, { canBook: false, externalBookingUrl: undefined, bookingIssue: 'Booking configuration is pending.' });
    expect(screen.getByText(/Booking configuration is pending/)).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Open Microsoft Bookings/ })).not.toBeInTheDocument();
    expect(screen.getByText(/return to this step later/)).toBeInTheDocument();
  });

  it('keeps the submitted step available when an external appointment is incomplete', () => {
    renderLearner(true, { bookingStatus: 'pending', externalAppointment: { status: 'pending' } });
    expect(screen.getByText('Checking your booking automatically...')).toBeInTheDocument();
    expect(screen.getByText(/return to this step later/)).toBeInTheDocument();
  });

  it('preserves submission when a Microsoft booking needs review or was cancelled', () => {
    renderLearner(true, { bookingStatus: 'review_required', canBook: false, externalBookingUrl: undefined,
      bookingIssue: 'Your Microsoft booking needs programme team review.' });
    expect(screen.getByText('Your enrolment has been submitted')).toBeInTheDocument();
    expect(screen.getByText(/Your Microsoft booking needs programme team review/)).toBeInTheDocument();
    expect(screen.getByText(/return to this step later/)).toBeInTheDocument();
  });

  it('shows Admin review without a manual learner verification action', () => {
    renderLearner(true, { bookingStatus: 'review_required', canBook: false });
    expect(screen.getByText('Requires Admin review')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Check booking status' })).not.toBeInTheDocument();
    expect(screen.queryByText('Booking confirmed')).not.toBeInTheDocument();
  });

  it('retains the submitted state and return path for an unverified internal booking', () => {
    renderLearner(true, { booked: true, bookingStatus: 'awaiting-confirmation' });
    expect(screen.getByText('Your enrolment has been submitted')).toBeInTheDocument();
    expect(screen.getByText(/return to this step later/)).toBeInTheDocument();
    expect(screen.queryByText(/Proposed Start Date/)).not.toBeInTheDocument();
  });

  it('shows the provisional date only after appointment verification', () => {
    renderLearner(true, { booked: true, bookingStatus: 'confirmed', provisionalStartDate: '2027-02-10',
      externalBookingUrl: undefined,
      externalAppointment: { status: 'confirmed', startsAt: '2027-02-10T10:00:00+00:00',
        endsAt: '2027-02-10T10:30:00+00:00', durationMinutes: 30 } });
    expect(screen.getByText(/First Learning Session: Wednesday, 10 February 2027/)).toBeInTheDocument();
    expect(screen.getByText(/Proposed Start Date: Wednesday, 10 February 2027/)).toBeInTheDocument();
    expect(screen.getByText(/Session time: 10:00–10:30 UK time · 30 minutes/)).toBeInTheDocument();
    expect(screen.getByText(/Official Start Date: Pending Admin approval/)).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Open Microsoft Bookings/ })).not.toBeInTheDocument();
  });
});
