import { prefetchAssessmentSecurity } from '@/features/programme-suitability/api';

export type ProgrammeDatesState = {
  startDate: string;
  endDate: string;
  practicalTrainingEndDate?: string;
  apprenticeshipEndDate?: string;
  confirmed: boolean;
  planApproved: boolean;
  reviewReady?: boolean;
  externalBookingStatus?: 'not-booked' | 'pending' | 'confirmed' | 'review_required';
  provisionalStartDate?: string | null;
  externalBooking?: { displayStatus: string; skillsCoach: string; appointmentId?: string | null; startsAt?: string | null;
    endsAt?: string | null; durationMinutes?: number | null; meetingLink?: string } | null;
  approval: { status?: string; approvedAt?: string; reason?: string; startSource?: string;
    learningStartEvidence?: string; bookingAppointmentId?: string | null; calculation?: ProgrammeDatePreview };
  preview?: ProgrammeDatePreview | null;
  previewError?: string;
};

export type ProgrammeDatePreview = {
  startDate: string;
  originalPracticalEndDate: string;
  practicalTrainingEndDate: string;
  apprenticeshipEndDate: string;
  lastRequiredActivityDate: string;
  originalTrainingMonths: number;
  nominalRemovedWeeks: number;
  calendarReductionDays: number;
  actualShorteningDays: number;
  scheduleLimited: boolean;
  epaPeriod: number;
  epaUnit: 'months' | 'weeks' | 'days';
  practicalDurationDays: number;
  totalDurationDays: number;
};

export type ProgrammeDateDecision = {
  source: 'verified_booking' | 'admin_selected';
  startDate: string;
  bookingAppointmentId?: string;
};

const path = (id: string) => `/enrolment_api/programme-suitability/apprenticeship/${encodeURIComponent(id)}/programme-dates/`;

async function read(response: Response): Promise<ProgrammeDatesState> {
  const data = await response.json() as ProgrammeDatesState & { error?: string };
  if (!response.ok) throw new Error(data.error || 'Could not check programme dates.');
  return data;
}

export async function fetchProgrammeDates(id: string): Promise<ProgrammeDatesState> {
  return read(await fetch(path(id), { credentials: 'include' }));
}

export async function previewProgrammeDates(id: string, body: {
  reportId: string;
  revision: number;
  startDate: string;
  reductions: { moduleId: string; reducedHours: string }[];
  deliverySelections: { moduleId: string; deliveryId: string }[];
}): Promise<ProgrammeDatePreview> {
  const { csrfToken } = await prefetchAssessmentSecurity();
  const response = await fetch(path(id), { method: 'POST', credentials: 'include',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
    body: JSON.stringify({ preview: true, ...body }) });
  const data = await response.json() as { preview?: ProgrammeDatePreview; error?: string };
  if (!response.ok || !data.preview) throw new Error(data.error || 'Could not calculate programme dates.');
  return data.preview;
}

export async function confirmProgrammeDates(id: string, startDate: string, endDate: string, reason: string): Promise<ProgrammeDatesState> {
  const { csrfToken } = await prefetchAssessmentSecurity();
  return read(await fetch(path(id), {
    method: 'POST', credentials: 'include',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
    body: JSON.stringify({ confirm: true, startDate, endDate, reason }),
  }));
}
