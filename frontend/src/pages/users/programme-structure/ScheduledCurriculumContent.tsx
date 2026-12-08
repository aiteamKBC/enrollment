import { useEffect, useState } from 'react';
import { catalogRequest, type Delivery } from './catalogApi';
import { CurriculumContent } from './CatalogCurriculumContent';
import type { DeliverySessionSchedule } from './DeliverySessionDates';

export function ScheduledCurriculumContent({ programmeId, delivery, refreshKey = 0, enabled = true }: {
  programmeId: string; delivery: Delivery; refreshKey?: number; enabled?: boolean;
}) {
  const [data, setData] = useState<DeliverySessionSchedule>();
  const [error, setError] = useState('');
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    setData(undefined); setError('');
    void catalogRequest<DeliverySessionSchedule>(`programmes/${programmeId}/deliveries/${delivery.id}/session-schedule/`, { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setData(result); })
      .catch(reason => { if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : 'Session dates could not be loaded.'); });
    return () => controller.abort();
  }, [programmeId, delivery.id, delivery.curriculum.id, delivery.revision, refreshKey, enabled]);
  const current = data?.delivery_id === delivery.id && data.curriculum_revision_id === delivery.curriculum.id ? data : undefined;
  return <>
    {error && <p role="status" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">{error} Session delivery dates are unavailable.</p>}
    {current?.error_code && <p role="status" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">The latest session-date refresh failed. Showing the last successfully synchronised dates.</p>}
    {current?.state === 'setup_required' && <p role="status" className="text-sm text-foreground-600">Session delivery dates are awaiting setup.</p>}
    {current?.state === 'not_synced' && <p role="status" className="text-sm text-foreground-600">Session delivery dates have not been synchronised. Use Sync Now on this programme.</p>}
    <CurriculumContent topics={delivery.curriculum.weekly_topics} ksbs={delivery.curriculum.ksbs}
      sourceCurriculum={delivery.curriculum.source_curriculum} deliverySessions={(current?.records ?? []).filter(record =>
        record.delivery_id === delivery.id && record.curriculum_revision_id === delivery.curriculum.id && record.group_id === delivery.group_id)} />
  </>;
}
