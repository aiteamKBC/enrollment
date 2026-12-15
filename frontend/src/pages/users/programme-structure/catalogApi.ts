import { prefetchAssessmentSecurity } from '@/features/programme-suitability/api';
import { invalidateCurriculumLookups } from '@/api/curriculum';

export type CatalogRecord = {
  id: string;
  revision: number;
  archived_at: string | null;
  source_system: string;
  external_id: string;
};

export type ProgrammeCustomField = { label: string; value: string };
export type Programme = CatalogRecord & {
  name: string; code: string; level: number; description: string; status: 'draft' | 'active' | 'archived';
  total_cost: string; epa_cost: string; epao: string;
  epao_registration_number?: string; epao_address?: string; epao_telephone?: string; epao_website?: string;
  standard?: string; custom_fields?: ProgrammeCustomField[];
  funding_band_maximum: string | null; lecture_hours: string;
};
export type ProgrammeCounts = { cohorts: number; groups: number; scheduled_modules: number };
export type ProgrammeListRecord = Programme & { counts?: ProgrammeCounts };
export type Cohort = CatalogRecord & {
  name: string; start_date: string; training_end_date: string; duration_days: number;
  epa_period: number | null; epa_unit: string; apprenticeship_end_date: string | null;
  training_duration_months: number | null; apprenticeship_duration_months: number | null;
  automatic_training_end_date: string; training_end_override: string | null; apprenticeship_end_override: string | null;
  source_status?: string;
  reference_group?: string | null;
};
export type Group = CatalogRecord & {
  cohort_id: string; name: string; coach_id: string | null; weekday: number | null; start_time: string | null; end_time: string | null;
  source_status?: string;
  maximum_capacity?: number; allocation_priority?: number; accept_new_learners?: boolean;
  allocation_enabled?: boolean;
};
export type Topic = { id?: string; week: number; content: string };
export type CurriculumComponent = {
  id: string; type: string; source_status: string;
  planned_otj_hours: string | null; hours_state: 'available' | 'missing';
};
export type CurriculumWeek = Topic & {
  source_status: string; planned_otj_hours: string | null;
  hours_state: 'available' | 'missing'; components: CurriculumComponent[];
};
export type SourceCurriculum = {
  scheduling_state?: 'blocked_duplicate_weeks'; duplicate_week_numbers?: number[];
  hours_state?: 'available' | 'incomplete' | 'missing_curriculum';
  planned_otj_hours?: string | null; week_count?: number; weeks?: CurriculumWeek[];
};
export type ModuleRevisionRef = { id: string; number: number };
export type KsbMappingWeight = {
  total_weight: string; mapping_count: number;
  hard_count: number; soft_count: number; possible_count: number;
  hard_weight: string; soft_weight: string; possible_weight: string;
  main_count: number; secondary_count: number;
  main_weight: string; secondary_weight: string;
  possible_classification_count?: number; possible_classification_weight?: string;
};
export type WeightedKsb = Pick<Ksb, 'id' | 'code' | 'description'> & { mapping_weight?: KsbMappingWeight };
export type PinnedCurriculum = ModuleRevisionRef & {
  name: string; weeks: number; books: number | null; reviews: number | null; lectures: number | null;
  ksbs: WeightedKsb[]; weekly_topics: Topic[]; source_curriculum?: SourceCurriculum;
};
export type CurriculumModule = CatalogRecord & {
  name: string; weeks: number; books: number | null; reviews: number | null; lectures: number | null;
  ksb_ids: string[]; weekly_topics: Topic[];
  ksb_weights?: Record<string, KsbMappingWeight>;
  source_curriculum?: SourceCurriculum;
  source_cohort_external_id?: string; source_group_external_id?: string; source_status?: string;
  source_relationship?: string; lms_source_type?: string; lms_source_id?: string;
  scheduled_start_date?: string | null; scheduled_end_date?: string | null;
  current_revision: ModuleRevisionRef | null;
};
export type Delivery = CatalogRecord & {
  group_id: string; module_id: string; start_date: string; end_date: string; tutor_id: string | null;
  end_date_override?: string | null;
  curriculum: PinnedCurriculum;
};
export type Ksb = CatalogRecord & {
  code: string; description: string; kind?: string; standard?: string; standard_version?: string;
};
export type Detail = {
  programme: Programme; cohorts: Cohort[]; groups: Group[]; modules: CurriculumModule[]; ksbs: Ksb[]; deliveries: Delivery[];
};
export type Resource = Exclude<keyof Detail, 'programme'>;
export type Staff = { id: string; name: string; email: string };
export type StaffOptions = { coaches: Staff[]; tutors: Staff[] };
export type Pricing = {
  total_cost: string; base_cost: string; total_training: string; training_hours: string | null;
  allocations: Record<'kbc_training' | 'distance_training' | 'assessment' | 'materials' | 'epa', string>;
  counts: Record<'lectures' | 'reviews' | 'books', number | null>;
  rates: Record<'training_hour' | 'review' | 'book', string | null>;
};

const base = '/enrolment_api/programme-structure/catalog/';
export const programmesPath = 'programmes/';
export const programmePath = (id: string) => `programmes/${id}/`;

export class CatalogRequestError extends Error {
  readonly code?: string;

  constructor(message: string, code?: string) {
    super(message);
    this.code = code;
  }
}

function fieldMessages(value: unknown, path = ''): string[] {
  if (typeof value === 'string') return [path ? `${path}: ${value}` : value];
  if (Array.isArray(value)) return value.flatMap((item, index) => fieldMessages(item, typeof item === 'string' ? path : `${path} #${index + 1}`));
  if (value && typeof value === 'object') return Object.entries(value).flatMap(([key, item]) => {
    const label = key.replaceAll('_', ' ');
    return fieldMessages(item, path ? `${path} / ${label}` : label);
  });
  return [];
}

export async function catalogRequest<Result>(
  path: string,
  options: { method?: 'POST' | 'PATCH' | 'DELETE'; data?: object; signal?: AbortSignal; revision?: number } = {},
): Promise<Result> {
  const { method, data, signal, revision } = options;
  const headers = new Headers();
  if (method) {
    headers.set('Content-Type', 'application/json');
    headers.set('X-CSRFToken', (await prefetchAssessmentSecurity()).csrfToken);
  }
  if (revision !== undefined) headers.set('If-Match', `"${revision}"`);
  const response = await fetch(base + path, {
    credentials: 'include', cache: 'no-store', method, headers, signal,
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  if (response.status === 204) {
    if (method) invalidateCurriculumLookups();
    return undefined as Result;
  }
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    if (!method && path === programmesPath && response.status === 404) {
      throw new CatalogRequestError('The Programme Catalogue API returned 404. Check that the backend is running the current version and that your account has Enrolment staff access.');
    }
    const details = fieldMessages(payload?.fields);
    throw new CatalogRequestError(details.join('\n') || payload?.error || (
      response.status === 403 ? 'Access was denied. Check your session and try again.'
        : `The catalogue request failed (${response.status}). Try again.`
    ), payload?.code);
  }
  if (!payload) throw new Error('The catalogue did not return valid data.');
  if (!method && path === programmesPath && !Array.isArray(payload.programmes)) {
    throw new Error('The catalogue response did not contain a programme list.');
  }
  if (method) invalidateCurriculumLookups();
  return payload as Result;
}
