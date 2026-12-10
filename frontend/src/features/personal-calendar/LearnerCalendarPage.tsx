import { WorkspaceShell } from '@/components/feature/WorkspaceShell';
import { useMyLearner } from '@/hooks/useMyLearner';
import { roleNavMap } from '@/mocks/navigation';
import { PersonalLearningCalendar } from './PersonalLearningCalendar';

export default function LearnerCalendarPage() {
  const { kind, id } = useMyLearner();
  return <WorkspaceShell role="learner" roleLabel="Learner" navItems={roleNavMap.learner.items} pageTitle="Personal Learning Calendar" pageSubtitle="Review your learning schedule and support meeting preferences">
    <div className="mx-auto max-w-7xl"><PersonalLearningCalendar kind={kind} learnerId={id} /></div>
  </WorkspaceShell>;
}
