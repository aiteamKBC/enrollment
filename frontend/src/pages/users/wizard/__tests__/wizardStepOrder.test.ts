/** The onboarding wizard's steps, in the order learners and staff walk them. */
import { describe, expect, it } from 'vitest';
import { WIZARD_STEPS, type WizardDraft } from '../../types';
import { STEP_BODIES } from '../WizardShell';
import { preloadWizardStepBody } from '../stepComponents';
import Introduction from '../steps/Introduction';
import BeforeYouBegin from '../steps/BeforeYouBegin';
import IlrLearnerDetails from '../steps/IlrLearnerDetails';
import Ilr from '../steps/Ilr';
import ProgrammeSuitabilityStep from '@/features/programme-suitability/ProgrammeSuitabilityStep';
import CvJob from '../steps/CvJob';
import Plr from '../steps/Plr';
import SkillsRadar from '../steps/SkillsRadar';
import YourModules from '../steps/YourModules';
import Inclusion from '../steps/Inclusion';
import Policies from '../steps/Policies';
import ContractOfServices from '../steps/ContractOfServices';
import InitialAssessments from '../steps/InitialAssessments';
import NextSteps from '../steps/NextSteps';
import { defaultLayout, resolveLayout, visibleSteps } from '../layout/resolve';
import { canCompleteOnNext, missingForProgression } from '../validation';

describe('wizard step order', () => {
  it('follows the onboarding flow, with slugs (page addresses) unchanged', () => {
    expect(WIZARD_STEPS.map((s) => [s.slug, s.label])).toEqual([
      ['introduction', 'Welcome'],
      ['before-you-begin', 'Before You Begin'],
      ['ilr-details', 'ILR'],
      ['ilr', 'Extended ILR'],
      ['programme-suitability', 'Programme Suitability & Modules'],
      ['cv-job', 'CV/Job Description'],
      ['plr', 'Personal Learning Record'],
      ['skills-radar', 'Skills Radar'],
      ['your-modules', 'Your Modules'],
      // Added 2026-10: the inclusion assessment, before the policies are read.
      ['inclusion', 'Inclusion'],
      ['policies', 'Policies'],
      ['contract-of-services', 'Contract of Services'],
      ['initial-assessments', 'Initial Assessments'],
      ['next-steps', 'What Happens Now?'],
    ]);
  });

  // Regression: the bodies were a positional list, so reordering the steps left
  // CV/Job Description showing the Skills Radar.
  it('loads each step’s own page, whatever the order', async () => {
    const bodyFor = (slug: string) => STEP_BODIES[WIZARD_STEPS.findIndex((s) => s.slug === slug)];

    expect(STEP_BODIES).toHaveLength(WIZARD_STEPS.length);
    for (const [slug, component] of [
      ['introduction', Introduction], ['before-you-begin', BeforeYouBegin],
      ['ilr-details', IlrLearnerDetails],
      ['ilr', Ilr], ['programme-suitability', ProgrammeSuitabilityStep],
      ['cv-job', CvJob], ['plr', Plr], ['skills-radar', SkillsRadar],
      ['your-modules', YourModules], ['inclusion', Inclusion],
      ['policies', Policies], ['contract-of-services', ContractOfServices],
      ['initial-assessments', InitialAssessments], ['next-steps', NextSteps],
    ] as const) {
      expect(await preloadWizardStepBody(slug)).toBe(component);
      expect(bodyFor(slug)).toBeDefined();
    }
  });
});

describe('Contract of Services layout rollout', () => {
  it('preserves historical publications without a visible contract step', () => {
    const historical = defaultLayout();
    historical.steps = historical.steps.filter(step => step.slug !== 'contract-of-services');
    const resolved = resolveLayout(historical);
    expect(resolved.steps.find(step => step.slug === 'contract-of-services')?.hidden).toBe(true);
    expect(visibleSteps(resolved).some(step => step.slug === 'contract-of-services')).toBe(false);
  });

  it('shows the explicitly published step between policies and assessment', () => {
    const publication = defaultLayout();
    publication.steps.find(step => step.slug === 'contract-of-services')!.hidden = false;
    const slugs = visibleSteps(resolveLayout(publication)).map(step => step.slug);
    expect(slugs.indexOf('contract-of-services')).toBe(slugs.indexOf('policies') + 1);
    expect(slugs.indexOf('initial-assessments')).toBe(slugs.indexOf('contract-of-services') + 1);
  });

  it('lets an unsigned contract step be reviewed before Initial Assessments', () => {
    const publication = defaultLayout();
    publication.steps.find(step => step.slug === 'contract-of-services')!.hidden = false;
    const layout = resolveLayout(publication);
    const index = visibleSteps(layout).findIndex(step => step.slug === 'contract-of-services');
    const unsigned = { contractOfServices: { complete: false, loading: false } } as WizardDraft;
    expect(missingForProgression(index, unsigned, layout)).toEqual(['Review Contract of Services and continue']);
    expect(canCompleteOnNext(index, unsigned, layout)).toBe(true);
    const reviewed = { ...unsigned, completedContentSteps: { 'contract-of-services': true } };
    expect(missingForProgression(index, reviewed, layout)).toEqual([]);
    expect(reviewed.contractOfServices.complete).toBe(false);
  });
});
