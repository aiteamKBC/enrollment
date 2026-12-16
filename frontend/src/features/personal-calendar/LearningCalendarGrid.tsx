import { useContext, useEffect, useId, useMemo, useRef, useState } from 'react';
import type { ActivityType, CalendarEvent } from './types';
import { addDays, calendarDays, firstOfMonth, isoDate, longDate, monthLabel, parseDate, ukDate, ukTime } from './dates';
import './personalCalendar.css';
import { WizardContext } from '@/pages/users/wizard/WizardContext.helpers';

const labels: Record<ActivityType, string> = { teaching: 'Teaching sessions', coaching: 'Monthly coaching', progress: 'Progress reviews' };
const eventDate = (event: CalendarEvent) => event.start ? ukDate(event.start) : event.date!;
const eventEndDate = (event: CalendarEvent) => event.end ? ukDate(new Date(new Date(event.end).getTime() - 1).toISOString()) : event.date!;
const eventTime = (event: CalendarEvent) => event.start && event.end && event.timeVerified !== false
  ? `${ukTime(event.start)}–${ukTime(event.end)}` : 'Time unavailable';
export function LearningCalendarGrid({ events, period }: { events: CalendarEvent[]; period: { start: string; end: string } }) {
  const id = useId();
  const wizard = useContext(WizardContext);
  const uiKey = `calendar.grid.${period.start}:${period.end}`;
  const previous = wizard?.getStepState<{ view: 'month' | 'week'; cursor: string; filters: Record<ActivityType, boolean> }>(uiKey);
  const [view, setView] = useState<'month' | 'week'>(() => previous?.view ?? 'month');
  const start = [...events.map(eventDate), period.start].sort()[0];
  const end = [...events.map(eventEndDate), period.end].sort().at(-1)!;
  const [cursor, setCursor] = useState(() => parseDate(previous?.cursor ?? start));
  const [filters, setFilters] = useState<Record<ActivityType, boolean>>(() => previous?.filters ?? { teaching: true, coaching: true, progress: true });
  const setStepState = wizard?.setStepState;
  useEffect(() => { setStepState?.(uiKey, { view, cursor: isoDate(cursor), filters }); }, [setStepState, uiKey, view, cursor, filters]);
  const [selected, setSelected] = useState<CalendarEvent>();
  const dialog = useRef<HTMLDialogElement>(null);
  const months = useMemo(() => {
    const result: Date[] = [];
    const last = firstOfMonth(parseDate(end));
    for (let date = firstOfMonth(parseDate(start)); date <= last && result.length < 180; date = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 1, 12))) result.push(date);
    return result;
  }, [start, end]);
  const visibleCursor = isoDate(cursor) < start ? parseDate(start) : isoDate(cursor) > end ? parseDate(end) : cursor;
  const fullDays = calendarDays(visibleCursor, view);
  // Keep complete Monday–Sunday rows, without empty weeks after this month.
  let lastInMonth = fullDays.length - 1;
  while (lastInMonth >= 0 && fullDays[lastInMonth].getUTCMonth() !== visibleCursor.getUTCMonth()) {
    lastInMonth -= 1;
  }
  const days = view === 'month' ? fullDays.slice(0, Math.ceil((lastInMonth + 1) / 7) * 7) : fullDays;
  function move(direction: number) {
    const next = view === 'week' ? addDays(visibleCursor, direction * 7)
      : new Date(Date.UTC(visibleCursor.getUTCFullYear(), visibleCursor.getUTCMonth() + direction, 1, 12));
    setCursor(isoDate(next) < start ? parseDate(start) : isoDate(next) > end ? parseDate(end) : next);
  }
  return <section className="plc-calendar" aria-label="Your Personal Learning Calendar">
    <header className="plc-toolbar">
      <div><h3>Your Personal Learning Calendar</h3><p>All times are UK local time (Europe/London).</p></div>
      <div className="plc-controls">
        <button type="button" onClick={() => move(-1)} disabled={view === 'month' ? firstOfMonth(visibleCursor) <= firstOfMonth(parseDate(start)) : isoDate(days[0]) <= start} aria-label="Previous calendar period">‹</button>
        <label htmlFor={`${id}-month`} className="sr-only">Calendar month and year</label>
        <select id={`${id}-month`} value={isoDate(firstOfMonth(visibleCursor))} onChange={event => setCursor(parseDate(event.target.value))}>
          {months.map(month => <option key={isoDate(month)} value={isoDate(month)}>{monthLabel(month)}</option>)}
        </select>
        <button type="button" onClick={() => move(1)} disabled={view === 'month' ? firstOfMonth(visibleCursor) >= firstOfMonth(parseDate(end)) : isoDate(days.at(-1)!) >= end} aria-label="Next calendar period">›</button>
        {(['month', 'week'] as const).map(mode => <button type="button" key={mode} aria-pressed={view === mode} onClick={() => setView(mode)}>{mode === 'month' ? 'Month' : 'Week'}</button>)}
      </div>
    </header>
    <div className="plc-grid-scroll"><div className={`plc-grid plc-${view}`} role="grid" aria-label={`${monthLabel(visibleCursor)} ${view} calendar`}>
      {['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'].map(day => <div role="columnheader" className="plc-weekday" key={day}><abbr title={day}>{day.slice(0,3)}</abbr></div>)}
      {days.map(day => {
        const date = isoDate(day);
        const entries = events.filter(event => filters[event.type] && eventDate(event) <= date && eventEndDate(event) >= date).sort((a, b) => (a.start || a.date || '').localeCompare(b.start || b.date || ''));
        return <div role="gridcell" aria-label={longDate(date)} className={`plc-day ${[0,6].includes(day.getUTCDay()) ? 'plc-weekend' : ''} ${day.getUTCMonth() !== visibleCursor.getUTCMonth() ? 'plc-other-month' : ''}`} key={date}>
          <time dateTime={date}>{view === 'week' ? longDate(date) : day.getUTCDate()}</time>
          <div className="plc-day-events">{entries.map(event => <button type="button" key={event.id} className={`plc-event plc-${event.type}`} onClick={() => {
            setSelected(event); dialog.current?.showModal();
          }} aria-label={`${event.title}, ${eventTime(event)}, ${longDate(date)}`}>
            <strong>{eventTime(event)}</strong><span>{event.title}</span>
            {event.status === 'needs_rescheduling' && <span>Needs rescheduling</span>}
            {event.type !== 'teaching' && event.status !== 'needs_rescheduling' && <span>{event.booked ? 'Existing confirmed meeting' : 'Unverified preference'}</span>}
          </button>)}</div>
        </div>;
      })}
    </div></div>
    <div className="plc-filters">{(Object.keys(labels) as ActivityType[]).map(type => <label key={type} className={`plc-legend plc-${type}`}>
      <input type="checkbox" checked={filters[type]} onChange={event => setFilters(current => ({ ...current, [type]: event.target.checked }))} />{labels[type]}
    </label>)}</div>
    {!events.length && <p className="plc-notice">Your calendar has no sessions or saved meetings to show yet.</p>}
    <dialog ref={dialog} className="plc-event-dialog" onClose={() => setSelected(undefined)}>
      {selected && <><h3>{selected.title}</h3><dl>
        <dt>Date</dt><dd>{longDate(eventDate(selected))}</dd><dt>UK time</dt><dd>{eventTime(selected)}</dd>
        {selected.timeVerified === false && <><dt>Time verification</dt><dd>Date only — no verified appointment times. Teaching conflict checks are incomplete.</dd></>}
        <dt>Status</dt><dd>{selected.status.replaceAll('_', ' ')}{selected.type !== 'teaching' && !selected.booked && ' — not booked'}</dd>
        {selected.month && <><dt>Coaching month</dt><dd>{selected.month}</dd></>}
        {selected.participants && <><dt>Required attendees</dt><dd>{selected.participants.join(', ')} — availability unverified</dd></>}
        {selected.moduleName && <><dt>Module</dt><dd>{selected.moduleName}</dd></>}
        {selected.cohortName && <><dt>Cohort</dt><dd>{selected.cohortName}</dd></>}
        {selected.groupName && <><dt>Group</dt><dd>{selected.groupName}</dd></>}
        <dt>Organiser</dt><dd>{selected.organiser?.name || selected.organiser?.email || 'Not assigned'}</dd>
      </dl><button type="button" autoFocus onClick={() => dialog.current?.close()}>Close event details</button></>}
    </dialog>
  </section>;
}
