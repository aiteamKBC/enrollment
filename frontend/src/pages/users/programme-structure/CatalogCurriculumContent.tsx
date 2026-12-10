import type { SourceCurriculum, Topic, WeightedKsb } from './catalogApi';
import { catalogueFocus } from './catalogControls';
import { SessionDateBadges, type ComponentSession } from './DeliverySessionDates';

function hours(value: string | null | undefined, state?: string) {
  if (state === 'missing' || value == null) return 'Hours missing';
  return `${value} planned OTJ hours`;
}

export function CurriculumContent({ topics, ksbs, sourceCurriculum, embedded = false, deliverySessions }: {
  topics: Topic[];
  ksbs: WeightedKsb[];
  sourceCurriculum?: SourceCurriculum;
  embedded?: boolean;
  deliverySessions?: ComponentSession[];
}) {
  const sourceWeeks = new Map((sourceCurriculum?.weeks ?? []).map(week => [week.week, week]));
  const panel = embedded ? 'border-t border-background-200 pt-3'
    : 'rounded-xl border border-background-200 bg-background-50 p-4 sm:p-5';
  return <div className="grid items-start gap-5 lg:grid-cols-2">
    <section className={`min-w-0 space-y-3 ${panel}`}>
      <h3 className="font-semibold">Weekly topics</h3>
      {sourceCurriculum?.scheduling_state === 'blocked_duplicate_weeks' && <div role="status" className="space-y-2 rounded-lg bg-amber-50 p-3 text-sm text-amber-950">
        <p>Scheduling paused: duplicate active week numbers {sourceCurriculum.duplicate_week_numbers?.join(', ')}. All source weeks and components are preserved. Correct the LMS source, then sync and approve its updates.</p>
        <details><summary className={`cursor-pointer font-medium ${catalogueFocus}`}>View preserved source weeks</summary>
          <ul className="mt-2 space-y-2">{sourceCurriculum.weeks?.map((week, index) => <li key={week.id ?? index} className="break-words">
            <strong>Week {week.week}</strong>: {week.content} <span className="text-xs">({week.id})</span>
          </li>)}</ul>
        </details>
      </div>}
      {topics.length ? topics.map(topic => {
        const week = sourceWeeks.get(topic.week);
        return <details key={topic.id ?? topic.week} className="border-t border-background-200 pt-2">
          <summary className={`cursor-pointer text-sm font-semibold ${catalogueFocus}`}>
            Week {topic.week}{week && <span className="ms-2 font-normal text-foreground-600">· {hours(week.planned_otj_hours, week.hours_state)}</span>}
          </summary>
          <p className="mt-1 whitespace-pre-wrap break-words text-sm text-foreground-700">{topic.content}</p>
          {week && <div className="mt-3 space-y-2">
            <p className="text-xs font-semibold uppercase tracking-wide text-foreground-600">Component breakdown</p>
            {week.components.length ? <ul className="space-y-1 text-sm">{week.components.map(component => <li key={component.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-background-100 px-2 py-1.5">
              <span className="flex flex-wrap items-center gap-1.5 break-words">{component.type.replaceAll('_', ' ')} <span className="text-xs text-foreground-500">({component.source_status})</span>
                {deliverySessions !== undefined && ['live_session','live-session'].includes(component.type) && <SessionDateBadges
                  sessions={deliverySessions.filter(session => session.component_id === component.id && session.week_id === week.id)} />}
              </span>
              <strong className="tabular-nums">{hours(component.planned_otj_hours, component.hours_state)}</strong>
            </li>)}</ul> : <p className="text-sm text-foreground-600">No active component hours recorded for this week.</p>}
          </div>}
        </details>;
      }) : <p className="text-sm text-foreground-600">No weekly topics recorded.</p>}
    </section>
    <section className={`min-w-0 space-y-3 ${panel}`}>
      <h3 className="font-semibold">Knowledge, skills and behaviours</h3>
      {ksbs.length ? <ul className="space-y-2">{ksbs.map(ksb => <li key={ksb.id} className="break-words text-sm">
        <strong>{ksb.code}</strong> — {ksb.description}
        {ksb.mapping_weight && <span className="mt-1 block text-xs text-foreground-600">
          Total Mapping Weight: <strong>{ksb.mapping_weight.total_weight}</strong> ·
          Hard {ksb.mapping_weight.hard_count} ({ksb.mapping_weight.hard_weight}) ·
          Soft {ksb.mapping_weight.soft_count} ({ksb.mapping_weight.soft_weight}) ·
          Possible {ksb.mapping_weight.possible_count} ({ksb.mapping_weight.possible_weight})
        </span>}
      </li>)}</ul> : <p className="text-sm text-foreground-600">No KSBs linked.</p>}
    </section>
  </div>;
}
