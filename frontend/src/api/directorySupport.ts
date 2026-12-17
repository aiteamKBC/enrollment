import type { LearnerDirectoryQuery } from './enrolmentUsers';
import type { StaffUserRow } from './staffUsers';
import type { EmployerRow } from './employers';
import type { UserListRow } from '@/pages/users/types';
import { fetchSharedJsonGet, settleWithCallerAbort } from '@/lib/sharedGetJson';
import { createCachedResource } from './cachedRequest';

export type SupportDirectoryRow = UserListRow & Partial<StaffUserRow> & { employer?: EmployerRow };

interface SupportDirectoryResults {
  count: number;
  staffCount: number;
  employerCount: number;
  results: SupportDirectoryRow[];
}

export interface SupportDirectoryPage extends SupportDirectoryResults {
  totalCount: number;
  types: string[];
  caseOwners: string[];
}

const supportSummaries = createCachedResource<SupportDirectoryPage | SupportDirectoryResults>(
  'support-directory-summary',
  url => fetchSharedJsonGet<SupportDirectoryPage | SupportDirectoryResults>(url, { credentials: 'include', cache: 'no-store' }),
  15_000,
  50,
);

export function fetchSupportDirectoryMetadata(signal: AbortSignal, refreshKey?: string): Promise<Pick<SupportDirectoryPage, 'totalCount' | 'types' | 'caseOwners'>> {
  const params = new URLSearchParams({ metadataOnly: 'true' });
  if (refreshKey) params.set('refresh', refreshKey);
  return fetchSharedJsonGet(`/learner_api/directory-support/?${params}`, { credentials: 'include', cache: 'no-store', signal });
}

/** Live totals and a bounded slice; identical concurrent reads share transport. */
export function fetchDirectorySupport(
  query: LearnerDirectoryQuery,
  signal?: AbortSignal,
  options?: { revalidate?: boolean },
): Promise<SupportDirectoryPage | SupportDirectoryResults> {
  const params = new URLSearchParams();
  Object.entries(query).forEach(([key, value]) => {
    const encoded = Array.isArray(value) ? value.join('~') : String(value ?? '');
    if (encoded && encoded !== 'all' && encoded !== 'any') params.set(key, encoded);
  });
  // limit=0 requests counts and facets without sending any contact row.
  if (query.limit === 0) params.set('limit', '0');
  const base = '/learner_api/directory-support/';
  const url = `${base}?${params}`;
  if (query.limit === 0) {
    if (query.includeMetadata === false && !options?.revalidate) {
      params.delete('includeMetadata');
      const full = supportSummaries.peek(`${base}?${params}`);
      if (full) return settleWithCallerAbort(Promise.resolve(full), signal);
    }
    return settleWithCallerAbort(supportSummaries.read(url, options), signal);
  }
  return fetchSharedJsonGet<SupportDirectoryPage | SupportDirectoryResults>(url, {
    credentials: 'include', cache: 'no-store', signal,
  });
}
