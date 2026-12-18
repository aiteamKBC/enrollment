import { createContext } from 'react';
import type { LearnerKind } from '@/api/learnerDetail';
import type { LearnerFirstSession } from '@/api/learnerCalendar';

export interface FirstSessionStepState {
  submitted: boolean;
  kind: LearnerKind;
  learnerId: string;
  session: LearnerFirstSession | null;
  loading: boolean;
  error: string;
  refresh: () => void;
}

// Only the learner's own wizard supplies this state. Staff preview remains read-only.
export const FirstSessionStepContext = createContext<FirstSessionStepState | null>(null);
