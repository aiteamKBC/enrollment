import { StepHeading } from '@/pages/users/wizard/steps/fields';
import { StepItems } from '@/pages/users/wizard/layout/StepItems';
import { useStepTitle } from '@/pages/users/wizard/layout/useLayout';
import { CvSuitabilityPanel } from './CvSuitabilityPanel';
import { SUITABILITY_STEP } from './wizardStep';
import { ProgrammeModulesCard } from './modules/ProgrammeModulesCard';
import { useWizard } from '@/pages/users/wizard/WizardContext.helpers';
import { Link } from 'react-router-dom';
import { ProgrammeChangeModules } from './ProgrammeChangeModules';

export default function ProgrammeSuitabilityStep() {
  const title = useStepTitle(SUITABILITY_STEP.slug, SUITABILITY_STEP.label);
  const { suitability, readOnly } = useWizard();
  return <div>
    <StepHeading title={title} />
    <div className="max-w-3xl">
      <CvSuitabilityPanel />
      {!readOnly && suitability?.state?.review?.programmeChange && <div role="status" className="my-4 rounded-xl border border-purple-200 bg-purple-50 p-4 text-sm">
        <p className="font-semibold">Your confirmed programme has been updated</p>
        <p className="mt-1">Your original assessment is preserved. Complete Skills Radar again, review Your Modules and choose new meeting preferences. Review any programme-specific answers that are now outstanding.</p>
        <Link className="mt-3 inline-block font-semibold text-purple-700 underline" to="/learner/onboarding/skills-radar">Continue to Skills Radar</Link>
      </div>}
    </div>
    <ProgrammeModulesCard />
    <ProgrammeChangeModules />
    <div className="max-w-3xl">
      <StepItems slug={SUITABILITY_STEP.slug} />
    </div>
  </div>;
}
