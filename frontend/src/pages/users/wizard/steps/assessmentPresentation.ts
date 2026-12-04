import type { InitialAssessmentStatus, InitialAssessmentSubject } from '@/api/bksb';
import { formatSystemTimestamp } from '@/lib/format';

export const SUBJECT_LABELS: Record<InitialAssessmentSubject, string> = {
  english: 'English',
  maths: 'Maths',
};

export const STATUS_LABELS: Record<InitialAssessmentStatus, string> = {
  not_started: 'Not Started',
  in_progress: 'In Progress',
  completed: 'Completed',
  error: 'Error / Unavailable',
};

const CATEGORICAL_LEVELS = new Map([
  ['pre-entry', 'Pre-Entry'],
  ['pre entry', 'Pre-Entry'],
  ['entry 1', 'Entry 1'],
  ['entry 2', 'Entry 2'],
  ['entry 3', 'Entry 3'],
  ['level 1', 'Level 1'],
  ['level 2', 'Level 2'],
  ['level 3', 'Level 3'],
]);

export function categoricalLevel(value?: string | null): string | null {
  const key = (value || '').trim().replace(/\s+/g, ' ').toLowerCase();
  return CATEGORICAL_LEVELS.get(key) || null;
}

export function assessmentBand(level: string | null) {
  if (level === 'Level 2' || level === 'Level 3') return 'level-2-plus';
  if (level === 'Level 1') return 'level-1';
  if (level === 'Pre-Entry' || level?.startsWith('Entry ')) return 'entry';
}

export function assessmentStatusClass(status?: InitialAssessmentStatus): string {
  switch (status) {
    case 'error': return 'border-red-200 bg-red-50';
    case 'in_progress': return 'border-amber-200 bg-amber-50';
    default: return 'border-foreground-200 bg-background-50';
  }
}

export function formatAssessmentDate(date?: string | null): string {
  return date ? formatSystemTimestamp(date, { day: 'numeric', month: 'short', year: 'numeric' }) : '';
}
