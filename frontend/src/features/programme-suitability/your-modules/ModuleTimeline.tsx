import { Lock } from 'lucide-react';
import type { ReactNode } from 'react';
import { dateLabel, requiredModule, deliveryOverlap, PROPOSAL_POLICY, type DeliveryEligibility, type AcademicModule, type Offering, type Result, type YourModulesData } from './model';
import { cohortLanes, cohortRows, day, COHORT_LABEL_WIDTH, timelineAxis } from './timelineLayout';
import styles from './ModuleTimeline.module.css';

/** One row per visible cohort; every genuine delivery retains its own block. */
export function ModuleTimeline({ data, modules, results, proposalMode = false, fixedModuleIds, selectedDeliveryIds,
  selectableDeliveryIds, eligibility, onSelectOffering, selectionStatus }: {
  data: YourModulesData; modules: AcademicModule[]; results: Map<string, Result>;
  proposalMode?: boolean; fixedModuleIds?: Set<string>; selectedDeliveryIds?: Set<string>;
  selectableDeliveryIds?: Set<string>; onSelectOffering?: (offering: Offering) => void;
  eligibility?: Map<string, DeliveryEligibility>;
  selectionStatus?: ReactNode;
}) {
  const home = data.homeCohort;
  if (!home) return null;
  const visible = new Set(modules.map(module => module.id));
  const selectedModules = new Set((data.offerings ?? []).filter(item => selectedDeliveryIds?.has(item.id)).map(requiredModule));
  const prior = (data.offerings ?? []).filter(item => selectedDeliveryIds?.has(item.id) ||
    item.home && fixedModuleIds?.has(requiredModule(item) ?? ''));
  const filtered = proposalMode ? {
    ...data,
    offerings: (data.offerings ?? []).filter(item => {
      const required = requiredModule(item);
      const current = data.proposalContext?.proposalPolicy === PROPOSAL_POLICY;
      return required && visible.has(required) && (current
        ? item.home ? fixedModuleIds?.has(required) : !fixedModuleIds?.has(required)
        : item.home || !fixedModuleIds?.has(required));
    }),
  } : data;
  const rows = cohortRows(filtered, modules, results, proposalMode ? true : undefined);
  const axis = timelineAxis(rows, home);
  return <section aria-label="Module Timeline" className="mt-6 rounded-2xl border border-purple-200">
    <div className="rounded-t-2xl bg-purple-100 p-4">
      <h3 className="font-semibold text-purple-950">Module Timeline</h3>
      <p className="mt-1 text-xs">Home cohort: {home.name} · {dateLabel(home.start)} – {dateLabel(home.end)}</p>
      <p className="mt-2 text-xs">{proposalMode
        ? onSelectOffering ? 'Home cohort deliveries are purple; alternatives are lavender. Choose a remaining delivery using its radio control; no place is reserved.' : 'Delivery choices are read-only. Home cohort deliveries are purple; alternatives are lavender.'
        : 'Your home cohort schedule. Group and module assignment takes place at Finish.'}</p>
      {selectionStatus}
    </div>
    {!rows.length ? <p className="p-4 text-sm text-foreground-600">No published schedule is available under the applicable cohort rules.</p> :
      <div className={styles.scroll} role="region" aria-label="Scrollable cohort timeline" tabIndex={0}>
        <table className={styles.timeline} aria-label="Module offerings by cohort" style={{ width: axis.width + COHORT_LABEL_WIDTH }}>
          <colgroup><col style={{ width: COHORT_LABEL_WIDTH }} /><col style={{ width: axis.width }} /></colgroup>
          <thead><tr>
            <th scope="col" className={styles.cohortHeading}>Cohort</th>
            <th scope="col" className={styles.axis} aria-label="Module dates by month">
              {axis.months.map(month => <span key={month.label} className={styles.month}
                style={{ left: `${month.left}%`, width: `${month.width}%` }}>{month.label}</span>)}
            </th>
          </tr></thead>
          <tbody>{rows.map(row => {
            const { blocks } = cohortLanes(row, axis);
            return <tr key={row.id} data-testid={`cohort-${row.id}`}>
              <th scope="row" className={`${styles.cohortLabel} ${row.home ? styles.homeLabel : ''}`}>
                {row.name}{row.home && <span className={styles.homeBadge}> (Home cohort)</span>}
              </th>
              <td className={styles.track}>
                {axis.months.map(month => <span key={month.label} aria-hidden="true" className={styles.gridline} style={{ left: `${month.left}%` }} />)}
                <div className={styles.lanes}>
                {blocks.map(({ module, offering, lane, start, width, labelLeft, labelWidth, left, widthIncludingLabel }) => {
                  const requirement = requiredModule(offering);
                  const fixed = proposalMode && row.home && fixedModuleIds?.has(requirement ?? '');
                  const selected = proposalMode && selectedDeliveryIds?.has(offering.id);
                  const available = proposalMode && selectableDeliveryIds?.has(offering.id);
                  const locked = proposalMode && !fixed && !selected && selectedModules.has(requirement);
                  const disabled = proposalMode && !fixed && !selected && (!available || locked);
                  const interactive = proposalMode && !fixed && !disabled && Boolean(onSelectOffering);
                  const decision = eligibility?.get(offering.id);
                  const reason = decision?.reason === 'gap' ? `${decision.days}-day gap`
                    : decision?.reason === 'overlap' ? 'Overlap reaches or exceeds two calendar months'
                    : 'No valid complete proposal';
                  const overlaps = proposalMode ? prior.filter(item => item.id !== offering.id &&
                    requiredModule(item) !== requirement).flatMap(item => {
                      const overlap = deliveryOverlap(offering, item);
                      return overlap ? [{ ...overlap, id: item.id }] : [];
                    }) : [];
                  return <article key={offering.id} className={`${styles.offering} ${row.home ? styles.home : styles.alternative} ${selected ? styles.selected : ''} ${interactive ? styles.selectable : ''} ${disabled ? styles.disabled : ''}`}
                    data-testid={`offering-${offering.id}`} data-lane={lane}
                    aria-label={`${module.name}, ${row.name}, ${dateLabel(offering.start)} to ${dateLabel(offering.end)}${fixed ? ', fixed' : selected ? interactive ? ', selected; click to deselect' : ', selected' : locked ? ', another delivery selected' : disabled ? ', unavailable in current order' : ', select delivery'}`}
                    style={{ gridArea: `${lane + 1} / 1`, marginLeft: left, width: widthIncludingLabel }}>
                    {overlaps.filter(overlap => overlap.allowed).map(overlap => <span key={overlap.id} aria-hidden="true" className={styles.overlap}
                      style={{ left: (day(overlap.start) - axis.left) / axis.span * axis.width - left,
                        width: overlap.days / axis.span * axis.width }} />)}
                    <div aria-hidden="true" className={styles.dateBar} style={{ left: start - left, width }} />
                    <div className={styles.card} style={{ left: labelLeft - left, width: labelWidth }}>
                      {proposalMode && !fixed && <span className={styles.controls}>
                        {disabled && <Lock size={13} aria-hidden="true" />}
                        <button type="button" role="radio" aria-checked={Boolean(selected)}
                          aria-label={`${module.name}, ${row.name}, ${dateLabel(offering.start)} to ${dateLabel(offering.end)}${selected ? ', selected; click to deselect' : ''}`}
                          disabled={!interactive} onClick={() => onSelectOffering?.(offering)}
                          className={`${styles.radio} ${selected ? styles.checked : ''}`} />
                      </span>}
                      <h4 className={styles.moduleName} title={module.name}>{module.name}</h4>
                      <p className={styles.dates}><time dateTime={offering.start}>{dateLabel(offering.start)}</time> → <time dateTime={offering.end}>{dateLabel(offering.end)}</time></p>
                      <div className={styles.notes}>
                        {fixed && <span>Fixed</span>}
                        {selected && <span>Selected</span>}
                        {available && !selected && <span>Select delivery</span>}
                        {locked && <span>Another delivery selected</span>}
                        {disabled && !locked && <span>{decision ? `Not accepted · ${reason}` : 'Unavailable in current order'}</span>}
                        {proposalMode && !fixed && offering.equivalence === 'unverified' && <span>Academic equivalence pending assessor review</span>}
                        {overlaps.map(overlap => <span key={overlap.id} className={styles.overlapLabel}>{overlap.days}-day overlap{!overlap.allowed ? ' ? exceeds two calendar months' : ''}</span>)}
                        {!proposalMode && !row.home && <span className={styles.alternativeBadge}>Alternative option</span>}
                        {data.submittedProposal && data.proposalContext?.proposalPolicy !== PROPOSAL_POLICY && offering.extendsWindow && <span>Extends beyond the home-cohort window</span>}
                      </div>
                    </div>
                  </article>;
                })}
                </div>
              </td>
            </tr>;
          })}</tbody>
        </table>
      </div>}
  </section>;
}
