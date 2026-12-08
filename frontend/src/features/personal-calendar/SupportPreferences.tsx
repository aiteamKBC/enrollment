import { useEffect, useId, useRef, useState } from 'react';
import type { CalendarData, PreferenceDraft, Requirement } from './types';
import { longDate } from './dates';

const draftFrom = (data: CalendarData): PreferenceDraft => ({ monthlyDay: data.monthlyDay, monthlyTime: data.monthlyTime,
  preferences: Object.fromEntries(Object.entries(data.preferences).filter(([, value]) => !['superseded', 'historical'].includes(value.status ?? '')).map(([id, value]) => [id, { date: value.date, time: value.time }])) });
export function SupportPreferences({ data, readOnly, busy, onSave, onAcknowledge, error }: {
  data: CalendarData; readOnly: boolean; busy: boolean; error: string;
  onSave: (draft: PreferenceDraft, revision: number, contextKey: string) => Promise<void>;
  onAcknowledge?: () => Promise<void>;
}) {
  const id = useId();
  const support = useRef<HTMLElement>(null);
  const [draft, setDraft] = useState(() => draftFrom(data));
  const [base, setBase] = useState({ revision: data.revision, contextKey: data.contextKey });
  const [dirty, setDirty] = useState(false);
  const [outstandingOnly, setOutstandingOnly] = useState(false);
  const stale = base.contextKey !== data.contextKey || base.revision !== data.revision;
  useEffect(() => {
    if (!dirty) { setDraft(draftFrom(data)); setBase({ revision: data.revision, contextKey: data.contextKey }); }
  }, [data.revision, data.contextKey, dirty]);
  const monthly = data.requirements.filter(item => item.type === 'coaching');
  const reviews = data.requirements.filter(item => item.type === 'progress');
  const selectedDay = data.monthlyDays.find(day => day.day === draft.monthlyDay);
  function recurring(day: number | null, clock: string) {
    setDraft(current => {
      const preferences = { ...current.preferences };
      for (const item of monthly) {
        const date = item.dates.find(date => Number(date.slice(-2)) === day) ?? '';
        const available = item.options[date] ?? [];
        preferences[item.id] = { date, time: available.some(slot => slot.time === clock) ? clock : '' };
      }
      return { monthlyDay: day, monthlyTime: clock, preferences };
    }); setDirty(true);
  }
  function choose(item: Requirement, field: 'date' | 'time', value: string) {
    setDraft(current => {
      const previous = current.preferences[item.id] ?? { date: item.type === 'coaching'
        ? item.dates.find(day => Number(day.slice(-2)) === current.monthlyDay) ?? '' : '', time: '' };
      const preference = { ...previous, [field]: value };
      if (field === 'date' && !item.options[value]?.some(option => option.time === preference.time)) preference.time = '';
      return { ...current, preferences: { ...current.preferences, [item.id]: preference } };
    }); setDirty(true);
  }
  const timeSelect = (item: Requirement, date: string, label: string) => <label className="plc-label">{label}<select value={draft.preferences[item.id]?.time ?? ''}
    disabled={!date || !item.options[date]?.length} onChange={event => choose(item, 'time', event.target.value)}>
    <option value="">Choose time</option>{(item.options[date] ?? []).map(slot => <option key={slot.time} value={slot.time}>{slot.time} UK — {slot.verified ? 'verified in preview' : 'unverified'}{!slot.compatibleWithOriginal && ' · may need adjustment after RPL'}</option>)}
  </select></label>;
  const exceptions = monthly.filter(item => {
    const date = item.dates.find(date => Number(date.slice(-2)) === draft.monthlyDay) ?? '';
    return draft.monthlyTime && date && !item.options[date]?.some(slot => slot.time === draft.monthlyTime);
  });
  const notice = data.scheduleNotification;
  const visibleReviews = reviews.filter(item => !outstandingOnly || data.pendingRequirementIds.includes(item.id));
  return <section ref={support} className="plc-support" aria-label="Schedule your support meetings">
    <h3>Schedule your support meetings</h3>
    <p className="plc-notice">Live calendar availability is not connected. You can save unverified preferences; no calendar slots, bookings, invitations or Teams links are created.</p>
    {data.scheduleUpdated && <div className="plc-update" role="status" aria-label="Learning schedule update"><strong>Your learning schedule has been updated</strong>
      <p>{data.academic.status === 'approved' ? 'The calendar reflects the final assignments applied by the existing academic workflow.' : 'Your proposed delivery schedule has changed. Academic approval is still pending.'}</p>
      {notice?.changedModules.map(module => <p key={module.moduleId}>{module.name}: {module.kind === 'restored' ? 'added or restored' : module.kind === 'removed' ? 'removed from this schedule' : 'delivery changed'}</p>)}
      <p>Additional reviews: {notice?.additionalReviews.length ?? 0} · Appointments requiring rescheduling: {notice?.rescheduling.length ?? data.changeSummary.affected.length} · Preserved preferences: {data.changeSummary.preserved.length}</p>
      {notice && (notice.additionalReviews.length > 0 || notice.rescheduling.length > 0) && <details>
        <summary>Appointments affected by this update</summary>
        <ul>{notice.additionalReviews.map(item => <li key={`new-${item.id}`}>New review: {item.title}</li>)}
          {notice.rescheduling.map(item => <li key={`reschedule-${item.id}`}>Needs rescheduling: {item.title}</li>)}</ul>
      </details>}
      <button type="button" onClick={() => {
        setOutstandingOnly(true);
        requestAnimationFrame(() => {
          const pending = [...(support.current?.querySelectorAll<HTMLElement>('[data-requirement-id]') ?? [])]
            .find(element => data.pendingRequirementIds.includes(element.dataset.requirementId ?? ''));
          const target = data.pendingRequirementIds.some(key => key.startsWith('coaching:')) ? support.current?.querySelector<HTMLElement>('.plc-coaching-card') : pending ?? document.getElementById(`${id}-reviews`);
          target?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
          target?.querySelector<HTMLSelectElement>('select:not(:disabled)')?.focus({ preventScroll: true });
        });
      }}>Review updated schedule</button>
      {!readOnly && onAcknowledge && <button type="button" disabled={busy || dirty || stale} onClick={() => void onAcknowledge()}>Mark update reviewed</button>}
    </div>}
    {stale && dirty && <div role="alert" className="plc-notice">The schedule changed while you were editing. Your draft is retained.
      <button type="button" onClick={() => { setDirty(false); setDraft(draftFrom(data)); setBase({ revision: data.revision, contextKey: data.contextKey }); }}>Reload latest schedule</button>
    </div>}
    <fieldset disabled={busy || readOnly} className="plc-support-fields">
      <section className="plc-card plc-coaching-card"><h4>Monthly Coaching Meetings</h4>
        <p>{monthly.length} applicable future months · provisional duration {monthly[0]?.minutes ?? data.policy?.coaching_minutes ?? 30} minutes</p>
        <div className="plc-two-columns">
          <label className="plc-label">Day of each month<select value={draft.monthlyDay ?? ''} onChange={event => recurring(event.target.value ? Number(event.target.value) : null, draft.monthlyTime)}>
            <option value="">Choose day</option>{data.monthlyDays.map(day => <option key={day.day} value={day.day} disabled={day.disabled}>
              Day {day.day} — {day.disabled ? 'unavailable' : day.status === 'green' ? 'common verified time' : day.status === 'amber' ? 'different verified times' : 'unverified'}
            </option>)}
          </select></label>
          <label className="plc-label">Preferred time (UK)<select value={draft.monthlyTime} disabled={!selectedDay || selectedDay.disabled} onChange={event => recurring(draft.monthlyDay, event.target.value)}>
            <option value="">Choose time</option>{selectedDay?.times.filter(time => time.coverage > 0).map(time => <option value={time.time} key={time.time}>
              {time.time} — {time.coverage} of {selectedDay.months} months compatible · unverified{!time.compatibleWithBoth && ' · may need adjustment after RPL'}
            </option>)}
          </select></label>
        </div>
        {exceptions.map(item => <div className="plc-exception" key={item.id}>{timeSelect(item, draft.preferences[item.id]?.date || item.dates.find(day => Number(day.slice(-2)) === draft.monthlyDay) || '', `${item.month}: choose an alternative time`)}</div>)}
        {!monthly.length && <p>No future monthly meeting requirements are available in the authoritative learning period.</p>}
        <details><summary>Preview all monthly preferences</summary><ul>{monthly.map(item => <li key={item.id}>{item.month}: {draft.preferences[item.id]?.date || 'Date pending'} · {draft.preferences[item.id]?.time || 'Time pending'} UK</li>)}</ul></details>
      </section>
      <section className="plc-card plc-progress-card" id={`${id}-reviews`}><h4>Progress Reviews</h4>
        <p role="status">{reviews.length} {data.academic.status === 'approved' ? 'required' : 'provisional'} Progress Reviews · Showing {visibleReviews.length} of {reviews.length}</p>
        <p>Days 1–14 of module months 2 and 4, within the actual delivery and learning period. Meeting preferences remain unverified.</p>
        <label className="plc-inline"><input type="checkbox" checked={outstandingOnly} onChange={event => setOutstandingOnly(event.target.checked)} />Show outstanding preferences only</label>
        {visibleReviews.map(item => {
          const date = draft.preferences[item.id]?.date ?? '';
          return <div key={item.id} data-requirement-id={item.id} className={`plc-review-row ${data.pendingRequirementIds.includes(item.id) ? 'plc-needs-attention' : ''}`}>
            <div><strong>{item.title}</strong><p>{item.minutes} minutes · {item.organiser?.name || item.organiser?.email || 'Organiser pending'}{item.template?.name && ` · ${item.template.name}`}</p></div>
            {item.windowStart && item.windowEnd && <p>Review window: {longDate(item.windowStart)} – {longDate(item.windowEnd)}</p>}
            <p>{item.equivalencePending ? 'Provisional review — academic equivalence pending assessor review. Not booked.' : data.academic.status !== 'approved' ? 'Provisional review — academic decision pending. Not booked.' : 'Unverified preference — not booked.'}</p>
            {!data.pendingRequirementIds.includes(item.id) && <p>Saved preference retained.</p>}
            <div className="plc-two-columns"><label className="plc-label">Date for {item.title}<select value={date} onChange={event => choose(item, 'date', event.target.value)}>
              <option value="">Choose date</option>{item.dates.map(day => <option key={day} value={day} disabled={!item.options[day]?.length}>{longDate(day)}</option>)}
            </select></label>{timeSelect(item, date, `Time for ${item.title} (UK)`)}</div>
            {!item.dates.length && <p>There is no valid future review window. Staff review is required.</p>}
          </div>;
        })}
        {outstandingOnly && !visibleReviews.length && <p>No outstanding Progress Review preferences. Clear the filter to see your saved reviews.</p>}
        {data.contingentRequirements.length > 0 && <details><summary>Contingent reviews for provisionally omitted modules ({data.contingentRequirements.length})</summary>
          <p>These are not mandatory preferences in the proposed schedule. The existing academic workflow decides whether the modules remain required.</p>
          <ul>{data.contingentRequirements.map(item => <li key={item.id}>{item.title}</li>)}</ul>
        </details>}
      </section>
    </fieldset>
    {error && <p role="alert" className="plc-error">{error}</p>}
    {!readOnly && <button type="button" className="plc-primary" disabled={busy || !dirty || stale} onClick={() => {
      const preferences = Object.fromEntries(Object.entries(draft.preferences).filter(([, value]) => value.date && value.time));
      void onSave({ ...draft, preferences }, base.revision, base.contextKey).then(() => setDirty(false)).catch(() => {});
    }}>{busy ? 'Saving preferences…' : 'Save meeting preferences'}</button>}
    <p>{data.pendingRequirementIds.length} support preferences pending. Unverified meeting preferences never block the enrolment wizard.</p>
  </section>;
}
