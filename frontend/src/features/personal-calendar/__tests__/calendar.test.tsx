import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LearningCalendarGrid } from '../LearningCalendarGrid';
import { SupportPreferences } from '../SupportPreferences';
import { PersonalLearningCalendar, CalendarContent } from '../PersonalLearningCalendar';
import type { CalendarData, CalendarEvent } from '../types';
import { calendarDays, parseDate, ukDate, ukTime } from '../dates';

const api = vi.hoisted(() => ({ getCalendar: vi.fn(), savePreferences: vi.fn(), reconcileCalendar: vi.fn(), syncSessions: vi.fn(), acknowledgeCalendarUpdate: vi.fn() }));
vi.mock('../api', () => api);
const event: CalendarEvent = { id: 'actual-occurrence', title: 'Real module session', type: 'teaching', status: 'provisional',
  start: '2027-02-20T09:00:00Z', end: '2027-02-20T11:00:00Z', cohortName: 'Home cohort', groupName: 'G1', organiser: { email: 'tutor@example.invalid' } };

function data(): CalendarData {
  return { status: 'ready', revision: 0, contextKey: 'ctx-1', academic: { status: 'provisional', programmeId: 'p1', period: { start: '2027-02-01', end: '2027-03-31' } },
    events: [event], requirements: ['02', '03'].map(month => ({ id: `coaching:2027-${month}`, type: 'coaching', title: `Monthly Coaching Meeting ${month}`,
      month: `2027-${month}`, dates: [`2027-${month}-20`], minutes: 30, required: true,
      options: { [`2027-${month}-20`]: [{ time: month === '02' ? '09:00' : '10:00', verified: false, compatibleWithOriginal: month === '02' }] } })),
    preferences: {}, contingentRequirements: [], monthlyDay: null, monthlyTime: '',
    monthlyDays: [{ day: 20, disabled: false, status: 'unverified', months: 2, commonTimes: [], times: [{ time: '09:00', coverage: 1, compatibleWithBoth: false }] },
      { day: 31, disabled: true, status: 'unavailable', months: 2, commonTimes: [], times: [] }],
    pendingRequirementIds: ['coaching:2027-02', 'coaching:2027-03'], preferencesComplete: false, reconciliationRequired: false,
    scheduleUpdated: false, issues: [], sessionCoverageComplete: true,
    changeSummary: { restoredModules: [], changedDeliveries: [], preserved: [], affected: [], added: [], superseded: [] } };
}
beforeEach(() => {
  vi.clearAllMocks();
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); this.dispatchEvent(new Event('close')); };
});

describe('UK date grid', () => {
  it('uses the actual module coaching period without changing the official cohort period', () => {
    const value = data();
    value.academic.period = { start: '2027-01-15', end: '2028-01-31' };
    value.coachingPeriod = { start: '2027-02-01', end: '2028-01-31' };
    value.requirements = Array.from({ length: 12 }, (_, index) => {
      const month = new Date(Date.UTC(2027, index + 1, 1)).toISOString().slice(0, 7);
      return { id: `coaching:${month}`, title: 'Monthly coaching', type: 'coaching', month, dates: [`${month}-20`],
        minutes: 30, required: true, options: { [`${month}-20`]: [{ time: '13:00', verified: false, compatibleWithOriginal: true }] } };
    });
    value.monthlyDays = value.monthlyDays.map(day => ({ ...day, months: 12 }));
    render(<CalendarContent data={value} onSave={vi.fn()} />);
    const months = within(screen.getByLabelText('Calendar month and year'));
    expect(months.queryByRole('option', { name: 'January 2027' })).not.toBeInTheDocument();
    expect(months.getByRole('option', { name: 'February 2027' })).toBeInTheDocument();
    expect(months.getByRole('option', { name: 'January 2028' })).toBeInTheDocument();
    expect(screen.getByText(/12 applicable future months/)).toBeInTheDocument();
    fireEvent.click(screen.getByText('Preview all monthly preferences'));
    expect(screen.queryByText(/2027-01: Date pending/)).not.toBeInTheDocument();
    expect(screen.getByText(/2027-02: Date pending/)).toBeInTheDocument();
    expect(value.academic.period.start).toBe('2027-01-15');
  });
  it('displays date-only sessions without inventing midnight or verified appointment times', () => {
    render(<LearningCalendarGrid events={[{ ...event, start: null, end: null, date: '2027-02-20', timeVerified: false }]}
      period={{ start: '2027-02-01', end: '2027-02-28' }} />);
    fireEvent.click(screen.getByRole('button', { name: /Real module session, Time unavailable/ }));
    const details = within(screen.getByRole('dialog'));
    expect(details.getByText(/no verified appointment times/)).toBeInTheDocument();
    expect(details.getByText(/Sat, 20 Feb 2027/)).toBeInTheDocument();
    expect(screen.queryByText('00:00–00:00')).not.toBeInTheDocument();
  });
  it('starts Monday, retains seven columns, handles GMT/BST', () => {
    expect(calendarDays(parseDate('2027-02-20'), 'month')[0].getUTCDay()).toBe(1);
    expect(calendarDays(parseDate('2027-02-20'), 'week')).toHaveLength(7);
    expect(ukTime('2027-06-20T09:00:00Z')).toBe('10:00');
    expect(ukTime('2027-01-20T09:00:00Z')).toBe('09:00');
    expect(ukDate('2027-06-20T23:30:00Z')).toBe('2027-06-21');
  });
  it('navigates bounds, changes view, filters events and opens details', () => {
    render(<LearningCalendarGrid events={[event]} period={{ start: '2027-02-01', end: '2027-03-31' }} />);
    expect(screen.getAllByRole('columnheader')).toHaveLength(7);
    expect(screen.getByRole('button', { name: 'Previous calendar period' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: /Real module session/ }));
    expect(within(screen.getByRole('dialog')).getByText('tutor@example.invalid')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Close event details' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Teaching sessions' }));
    expect(screen.queryByRole('button', { name: /Real module session/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Next calendar period' }));
    expect(screen.getByRole('button', { name: 'Next calendar period' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Week' }));
    expect(screen.getAllByRole('gridcell')).toHaveLength(7);
  });
  it('keeps multiple events on a day', () => {
    render(<LearningCalendarGrid events={[event, { ...event, id: 'other', title: 'Other session' }]} period={{ start: '2027-02-01', end: '2027-02-28' }} />);
    expect(screen.getByRole('button', { name: /Real module session/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Other session/ })).toBeInTheDocument();
  });
});

it('requires an explicit exceptional monthly time, saves separately from wizard, disables invalid recurring days', async () => {
  const onSave = vi.fn().mockResolvedValue(undefined);
  render(<SupportPreferences data={data()} readOnly={false} busy={false} error="" onSave={onSave} />);
  expect(screen.getByRole('option', { name: /Day 31/ })).toBeDisabled();
  fireEvent.change(screen.getByLabelText('Day of each month'), { target: { value: '20' } });
  fireEvent.change(screen.getByLabelText('Preferred time (UK)'), { target: { value: '09:00' } });
  expect(screen.getByLabelText('2027-03: choose an alternative time')).toHaveValue('');
  fireEvent.change(screen.getByLabelText('2027-03: choose an alternative time'), { target: { value: '10:00' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save meeting preferences' }));
  await waitFor(() => expect(onSave).toHaveBeenCalled());
  expect(onSave.mock.calls[0][0].preferences['coaching:2027-03']).toEqual({ date: '2027-03-20', time: '10:00' });
  expect(screen.getByText(/no calendar slots, bookings, invitations or Teams links/)).toBeInTheDocument();
});

it('retains a dirty draft on a newer academic context and requires reload before save', () => {
  const current = data(); const props = { readOnly: false, busy: false, error: '', onSave: vi.fn() };
  const { rerender } = render(<SupportPreferences data={current} {...props} />);
  fireEvent.change(screen.getByLabelText('Day of each month'), { target: { value: '20' } });
  rerender(<SupportPreferences data={{ ...current, contextKey: 'new-decision' }} {...props} />);
  expect(screen.getByText(/Your draft is retained/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Save meeting preferences' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Reload latest schedule' }));
  expect(screen.getByLabelText('Day of each month')).toHaveValue('');
});

it('lets a learner finish an outstanding exceptional month after saving a partial draft', async () => {
  const current = data(); current.monthlyDay = 20; current.monthlyTime = '09:00';
  current.preferences = { 'coaching:2027-02': { date: '2027-02-20', time: '09:00' } };
  const save = vi.fn().mockResolvedValue(undefined);
  render(<SupportPreferences data={current} readOnly={false} busy={false} error="" onSave={save} />);
  const exception = screen.getByLabelText('2027-03: choose an alternative time');
  expect(exception).toBeEnabled();
  fireEvent.change(exception, { target: { value: '10:00' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save meeting preferences' }));
  await waitFor(() => expect(save).toHaveBeenCalled());
  expect(save.mock.calls[0][0].preferences['coaching:2027-03']).toEqual({ date: '2027-03-20', time: '10:00' });
});

it('safe setup state and submitted-learner calendar use no academic write endpoints', async () => {
  api.getCalendar.mockResolvedValue({ status: 'setup_required', message: 'Storage awaiting approval.' });
  const { rerender } = render(<PersonalLearningCalendar kind="apprenticeship" learnerId="5" />);
  expect(await screen.findByText('Storage awaiting approval.')).toBeInTheDocument();
  api.getCalendar.mockResolvedValue(data());
  rerender(<PersonalLearningCalendar kind="apprenticeship" learnerId="5" refreshKey="new" />);
  expect(await screen.findByText('Proposed schedule awaiting the academic decision')).toBeInTheDocument();
  expect(api.savePreferences).not.toHaveBeenCalled(); expect(api.syncSessions).not.toHaveBeenCalled();
});

it('staff sees approved state without automatically saving or reconciling', async () => {
  const value = data(); value.academic.status = 'approved'; value.reconciliationRequired = true;
  api.getCalendar.mockResolvedValue(value);
  render(<PersonalLearningCalendar kind="apprenticeship" learnerId="5" readOnly staff />);
  expect(await screen.findByText('Approved learning schedule')).toBeInTheDocument();
  expect(api.reconcileCalendar).not.toHaveBeenCalled(); expect(screen.queryByRole('button', { name: 'Save meeting preferences' })).not.toBeInTheDocument();
});

function fourReviewData(): CalendarData {
  const value = data();
  const reviews = ['Planning 1', 'Planning 2', 'MarTech 1', 'MarTech 2'].map((name, index) => {
    const date = ['2027-03-01', '2027-05-01', '2027-07-01', '2027-09-01'][index];
    return { id: `progress:module:${index}`, title: name, type: 'progress' as const, dates: [date], minutes: 60,
      required: true, windowStart: date, windowEnd: date.slice(0, 8) + '14', equivalencePending: index >= 2,
      options: { [date]: [{ time: '13:00', verified: false, compatibleWithOriginal: true }] } };
  });
  value.requirements.push(...reviews);
  value.preferences = Object.fromEntries(reviews.slice(2).map(row => [row.id, { date: row.dates[0], time: '13:00', status: 'unverified_preference' }]));
  value.pendingRequirementIds = [...value.pendingRequirementIds, ...reviews.slice(0, 2).map(row => row.id)];
  value.scheduleUpdated = true;
  value.scheduleNotification = { id: 'persisted-update', acknowledged: false, academicStatus: 'provisional', teachingChanged: true,
    changedModules: [{ moduleId: 'technology', name: 'Marketing Technology', kind: 'changed' }],
    additionalReviews: reviews.slice(0, 2).map(row => ({ id: row.id, title: row.title })), rescheduling: [] };
  return value;
}

it('shows all four reviews by default, including saved alternative reviews pending equivalence', () => {
  const current = fourReviewData();
  render(<SupportPreferences data={current} readOnly={false} busy={false} error="" onSave={vi.fn()} />);
  expect(screen.getByText('4 provisional Progress Reviews · Showing 4 of 4')).toBeInTheDocument();
  expect(screen.getByText('MarTech 1', { selector: 'strong' })).toBeInTheDocument();
  expect(screen.getAllByText(/academic equivalence pending assessor review/)).toHaveLength(2);
  expect(screen.getAllByText('Saved preference retained.')).toHaveLength(2);
  expect(screen.getByLabelText('Show outstanding preferences only')).not.toBeChecked();
  fireEvent.click(screen.getByLabelText('Show outstanding preferences only'));
  expect(screen.getByText('4 provisional Progress Reviews · Showing 2 of 4')).toBeInTheDocument();
  expect(screen.queryByText('MarTech 1', { selector: 'strong' })).not.toBeInTheDocument();
});

it('preserves saved alternative preferences when only a newly required review is edited', async () => {
  const current = fourReviewData(); const save = vi.fn().mockResolvedValue(undefined);
  render(<SupportPreferences data={current} readOnly={false} busy={false} error="" onSave={save} />);
  fireEvent.change(screen.getByLabelText('Date for Planning 1'), { target: { value: '2027-03-01' } });
  fireEvent.change(screen.getByLabelText('Time for Planning 1 (UK)'), { target: { value: '13:00' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save meeting preferences' }));
  await waitFor(() => expect(save).toHaveBeenCalled());
  expect(save.mock.calls[0][0].preferences['progress:module:2']).toEqual({ date: '2027-07-01', time: '13:00' });
  expect(save.mock.calls[0][0].preferences['progress:module:3']).toEqual({ date: '2027-09-01', time: '13:00' });
});

it('keeps a persistent named update, focuses affected preferences, and explicitly acknowledges it', async () => {
  const current = fourReviewData();
  api.getCalendar.mockResolvedValue(current);
  api.acknowledgeCalendarUpdate.mockResolvedValue({ ...current, revision: 2, scheduleUpdated: false,
    scheduleNotification: { ...current.scheduleNotification, acknowledged: true } });
  render(<PersonalLearningCalendar kind="apprenticeship" learnerId="5" />);
  expect(await screen.findByText('Your learning schedule has been updated')).toBeInTheDocument();
  expect(screen.getByText('Marketing Technology: delivery changed')).toBeInTheDocument();
  expect(screen.getByText(/Additional reviews: 2/)).toBeInTheDocument();
  expect(screen.queryByText(/approved Suitability/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Review updated schedule' }));
  await waitFor(() => expect(screen.getByLabelText('Day of each month')).toHaveFocus());
  expect(screen.getByText('Your learning schedule has been updated')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Mark update reviewed' }));
  await waitFor(() => expect(api.acknowledgeCalendarUpdate).toHaveBeenCalledWith('apprenticeship', '5', current));
  await waitFor(() => expect(screen.queryByText('Your learning schedule has been updated')).not.toBeInTheDocument());
  expect(api.savePreferences).not.toHaveBeenCalled();
});
