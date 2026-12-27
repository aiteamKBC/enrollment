import { useState } from 'react';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { ProgrammeDatesPanel, type DateDraft } from './ProgrammeDatesPanel';
import { fetchProgrammeDates, previewProgrammeDates, type ProgrammeDateDecision, type ProgrammeDatePreview } from '@/api/programmeDates';

vi.mock('@/api/programmeDates', () => ({ fetchProgrammeDates: vi.fn(), previewProgrammeDates: vi.fn() }));

const draft: DateDraft = { reportId: 'report-1', revision: 7,
  reductions: [{ moduleId: 'commercial', reducedHours: '131.53' }],
  deliverySelections: [{ moduleId: 'ai', deliveryId: 'ai-alt' }] };
const preview: ProgrammeDatePreview = { startDate: '2026-12-18', originalPracticalEndDate: '2028-05-17',
  practicalTrainingEndDate: '2028-02-01', apprenticeshipEndDate: '2028-07-01',
  lastRequiredActivityDate: '2028-01-23', originalTrainingMonths: 17, nominalRemovedWeeks: 16,
  calendarReductionDays: 106, actualShorteningDays: 106, scheduleLimited: false, epaPeriod: 5,
  epaUnit: 'months', practicalDurationDays: 411, totalDurationDays: 562 };

function Harness() {
  const [decision, setDecision] = useState<ProgrammeDateDecision | null>(null);
  return <><ProgrammeDatesPanel learnerId="1631"
    decision={decision} onDecision={setDecision} draft={draft} refreshKey={0}>
    {dates => <section aria-label="Programme">{dates}</section>}
  </ProgrammeDatesPanel>
    <output data-testid="decision">{JSON.stringify(decision)}</output></>;
}

afterEach(() => { cleanup(); vi.clearAllMocks(); });

it('suggests a verified booking, previews RPL dates, and lets Admin choose a different date without extra fields', async () => {
  vi.mocked(fetchProgrammeDates).mockResolvedValue({ startDate: '', endDate: '', confirmed: false,
    planApproved: false, externalBookingStatus: 'confirmed', provisionalStartDate: '2026-12-18',
    externalBooking: { displayStatus: 'Booking confirmed', skillsCoach: 'Gamal Ahmed',
      appointmentId: 'appointment-1', startsAt: '2026-12-18T13:00:00+00:00',
      endsAt: '2026-12-18T13:30:00+00:00' }, approval: {}, preview });
  vi.mocked(previewProgrammeDates).mockImplementation(async (_id, body) => ({ ...preview,
    startDate: body.startDate,
    practicalTrainingEndDate: body.startDate === '2027-02-01' ? '2028-03-16' : preview.practicalTrainingEndDate,
    apprenticeshipEndDate: body.startDate === '2027-02-01' ? '2028-08-16' : preview.apprenticeshipEndDate }));
  render(<Harness />);
  const panel = await screen.findByRole('region', { name: 'Programme' });
  await waitFor(() => expect(within(panel).getByRole('radio', { name: /Use the booked date/ })).toBeChecked());
  expect(screen.queryByRole('region', { name: 'First Learning Session' })).not.toBeInTheDocument();
  expect(screen.queryByRole('region', { name: 'Programme Status' })).not.toBeInTheDocument();
  expect(panel).toHaveTextContent('Awaiting approval');
  expect(screen.queryByRole('region', { name: 'Programme & Dates' })).not.toBeInTheDocument();
  expect(within(panel).queryByRole('checkbox')).not.toBeInTheDocument();
  expect(within(panel).queryByRole('textbox', { name: 'Learning start evidence' })).not.toBeInTheDocument();
  await waitFor(() => {
    expect(previewProgrammeDates).toHaveBeenCalled();
    expect(panel).toHaveTextContent('1 Feb 2028');
    expect(panel).toHaveTextContent('1 Jul 2028');
  });
  fireEvent.click(within(panel).getByRole('radio', { name: 'Choose a different start date' }));
  fireEvent.change(within(panel).getByLabelText('Different official Start Date'), { target: { value: '2027-02-01' } });
  await waitFor(() => expect(panel).toHaveTextContent('16 Mar 2028'));
  expect(panel).toHaveTextContent('16 Aug 2028');
  expect(vi.mocked(previewProgrammeDates)).toHaveBeenCalledWith('1631', expect.objectContaining({
    startDate: '2027-02-01', reductions: draft.reductions, deliverySelections: draft.deliverySelections }));
  expect(screen.getByTestId('decision')).toHaveTextContent('"source":"admin_selected","startDate":"2027-02-01"');
});

it('shows only approved dates after finalisation without a booking card', async () => {
  vi.mocked(fetchProgrammeDates).mockResolvedValue({
    startDate: '2026-12-18', endDate: '2028-07-01', practicalTrainingEndDate: '2028-02-01',
    apprenticeshipEndDate: '2028-07-01', confirmed: true, planApproved: true,
    externalBookingStatus: 'confirmed', provisionalStartDate: '2026-12-18',
    externalBooking: { displayStatus: 'Booking confirmed', skillsCoach: 'Gamal Ahmed',
      appointmentId: 'appointment-1', startsAt: '2026-12-18T13:00:00+00:00',
      endsAt: '2026-12-18T13:30:00+00:00' },
    approval: { status: 'approved', startSource: 'verified_booking', calculation: preview },
  });
  render(<Harness />);
  const panel = await screen.findByRole('region', { name: 'Programme' });
  await waitFor(() => expect(panel).toHaveTextContent('18 Dec 2026'));
  expect(panel).toHaveTextContent('1 Feb 2028');
  expect(panel).toHaveTextContent('1 Jul 2028');
  expect(within(panel).queryByRole('radio')).not.toBeInTheDocument();
  expect(panel).not.toHaveTextContent('After RPL');
  expect(screen.queryByRole('region', { name: 'First Learning Session' })).not.toBeInTheDocument();
  expect(previewProgrammeDates).not.toHaveBeenCalled();
});
