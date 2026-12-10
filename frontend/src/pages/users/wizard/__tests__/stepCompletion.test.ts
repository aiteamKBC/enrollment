import { describe, expect, it } from 'vitest';
import type { WizardDraft } from '../../types';
import { defaultLayout, visibleSteps } from '../layout/resolve';
import { canCompleteOnNext, isStepComplete, isStepPassable, missingAcrossWizard } from '../validation';

const layout = defaultLayout();
const index = (slug: string) => visibleSteps(layout).findIndex(step => step.slug === slug);
const draft = (): WizardDraft => ({
  plr: { uln: '', records: [] },
  skillsRadar: { standardId: '', programmeKsbIds: [], assessments: {} },
  policies: { acknowledged: {} },
  inclusion: { applicable: true, completed: false, respondedAt: null },
  yourModulesReady: true,
} as WizardDraft);

describe('onboarding completion evidence', () => {
  it('does not complete empty content steps until Next records a review', () => {
    const value = draft();
    for (const slug of ['introduction', 'before-you-begin', 'plr', 'your-modules', 'initial-assessments']) {
      expect(isStepComplete(index(slug), value, layout)).toBe(false);
      expect(canCompleteOnNext(index(slug), value, layout)).toBe(true);
      value.completedContentSteps = { ...value.completedContentSteps, [slug]: true };
      expect(isStepComplete(index(slug), value, layout)).toBe(true);
    }
  });

  it('does not treat a preloaded PLR record as the learner pressing Next', () => {
    const value = draft();
    value.plr.records = [{ id: 'existing', placeOfStudy: 'College', qualificationType: 'GCSE',
      subject: 'English', credits: null, grade: '5', recordType: 'Imported' }];
    expect(isStepComplete(index('plr'), value, layout)).toBe(false);
    value.completedContentSteps = { plr: true };
    expect(isStepComplete(index('plr'), value, layout)).toBe(true);
  });

  it('requires actual Skills Radar answers when competencies exist', () => {
    const value = draft();
    const radar = index('skills-radar');
    expect(isStepComplete(radar, value, layout)).toBe(false);
    expect(canCompleteOnNext(radar, value, layout)).toBe(true); // no authored KSBs
    value.skillsRadar = { ...value.skillsRadar, programmeKsbIds: ['K1'], assessments: {
      K1: { ksbId: 'K1', level: null, evidenceFiles: [], actionPlan: null },
    } };
    expect(isStepComplete(radar, value, layout)).toBe(false);
    expect(canCompleteOnNext(radar, value, layout)).toBe(false);
    value.skillsRadar.assessments.K1 = { ...value.skillsRadar.assessments.K1, level: 'proficient' };
    expect(isStepComplete(radar, value, layout)).toBe(true);
  });

  it('does not review Your Modules until its data has loaded', () => {
    const value = draft();
    value.yourModulesReady = false;
    expect(canCompleteOnNext(index('your-modules'), value, layout)).toBe(false);
    value.yourModulesReady = true;
    expect(canCompleteOnNext(index('your-modules'), value, layout)).toBe(true);
    value.yourModulesSelectionRequired = true;
    expect(canCompleteOnNext(index('your-modules'), value, layout)).toBe(false);
  });

  it('allows deferring Inclusion but still blocks Finish until its external response exists', () => {
    const value = draft();
    const onlyInclusion = { ...layout, steps: [visibleSteps(layout)[index('inclusion')]] };
    expect(isStepPassable(0, value, onlyInclusion)).toBe(true);
    expect(isStepComplete(0, value, onlyInclusion)).toBe(false);
    expect(missingAcrossWizard(value, 1, onlyInclusion)).toEqual([
      { stepIndex: 0, label: 'Inclusion assessment not yet completed' },
    ]);
    value.inclusion = { applicable: true, completed: true, respondedAt: '2026-12-01T10:00:00Z' };
    expect(missingAcrossWizard(value, 1, onlyInclusion)).toEqual([]);
    value.inclusion = { applicable: false, completed: false, respondedAt: null };
    expect(isStepComplete(0, value, onlyInclusion)).toBe(true); // explicitly not applicable
  });
});
