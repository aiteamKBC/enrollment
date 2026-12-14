import type { LearnerDirectoryQuery } from './enrolmentUsers';
import type { StaffUserRow } from './staffUsers';
import type { EmployerRow } from './employers';
import type { UserListRow } from '@/pages/users/types';
import { fetchSharedJsonGet, settleWithCallerAbort } from '@/lib/sharedGetJson';
import { createCachedResource } from './cachedRequest';

export type SupportDirectoryRow = UserListRow & Partial<StaffUserRow> & { employer?: EmployerRow };

export interface SupportDirectoryPage {
  count: number;
  totalCount: number;
  staffCount: number;
  employerCount: number;
  types: string[];
  caseOwners: string[];
  results: SupportDirectoryRow[];
}

const supportSummaries = createCachedResource<SupportDirectoryPage>(
  'support-directory-summary',
  url => fetchSharedJsonGet<SupportDirectoryPage>(url, { credentials: 'include', cache: 'no-store' }),
  15_000,
  50,
);

/** Live totals and a bounded slice; identical concurrent reads share transport. */
export function fetchDirectorySupport(
  query: LearnerDirectoryQuery,
  signal?: AbortSignal,
): Promise<SupportDirectoryPage> {
  const params = new URLSearchParams();
  Object.entries(query).forEach(([key, value]) => {
    const encoded = Array.isArray(value) ? value.join('~') : String(value ?? '');
    if (encoded && encoded !== 'all' && encoded !== 'any') params.set(key, encoded);
  });
  // limit=0 requests counts and facets without sending any contact row.
  if (query.limit === 0) params.set('limit', '0');
  const url = `/learner_api/directory-support/?${params}`;
  if (query.limit === 0) return settleWithCallerAbort(supportSummaries.read(url), signal);
  return fetchSharedJsonGet<SupportDirectoryPage>(url, {
    credentials: 'include', cache: 'no-store', signal,
  });
}
