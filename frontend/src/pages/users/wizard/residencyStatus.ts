import { RESIDENCY_STATUSES } from '@/api/apprenticeshipApplication';

export const LEGACY_VISA_STATUS = 'Study or Graduate Visa';

export type ExtendedIlrResidencyStatus = Exclude<(typeof RESIDENCY_STATUSES)[number], typeof LEGACY_VISA_STATUS>
  | 'Student Visa'
  | 'Graduate Visa';

export const EXTENDED_ILR_RESIDENCY_STATUSES = RESIDENCY_STATUSES.flatMap<ExtendedIlrResidencyStatus>(status =>
  status === LEGACY_VISA_STATUS ? ['Student Visa', 'Graduate Visa'] : [status],
);
