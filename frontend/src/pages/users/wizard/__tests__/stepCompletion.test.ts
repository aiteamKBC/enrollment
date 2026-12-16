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

  it('allows deferring Inclusion at Next and Submit without marking it complete', () => {
    const value = draft();
    const onlyInclusion = { ...layout, steps: [visibleSteps(layout)[index('inclusion')]] };
    expect(isStepPassable(0, value, onlyInclusion)).toBe(true);
    expect(isStepComplete(0, value, onlyInclusion)).toBe(false);
    expect(missingAcrossWizard(value, 1, onlyInclusion)).toEqual([]);
    expect(value.inclusion).toEqual({ applicable: true, completed: false, respondedAt: null });
    value.inclusion = undefined;
    expect(missingAcrossWizard(value, 1, onlyInclusion)).toEqual([]);
    expect(isStepComplete(0, value, onlyInclusion)).toBe(false);
    value.inclusion = { applicable: true, completed: true, respondedAt: '2026-12-01T10:00:00Z' };
    expect(missingAcrossWizard(value, 1, onlyInclusion)).toEqual([]);
    value.inclusion = { applicable: false, completed: false, respondedAt: null };
    expect(isStepComplete(0, value, onlyInclusion)).toBe(true); // explicitly not applicable
  });

  it('preserves required custom answers on Inclusion while deferring its external assessment', () => {
    const value = draft();
    const inclusion = visibleSteps(layout)[index('inclusion')];
    const customLayout = { ...layout, steps: [{ ...inclusion, items: [...inclusion.items,
      { key: 'support-contact', builtin: false, hidden: false, type: 'text' as const, required: true, label: 'Support contact' },
    ] }] };
    expect(isStepPassable(0, value, customLayout)).toBe(false);
    expect(missingAcrossWizard(value, 1, customLayout)).toEqual([{ stepIndex: 0, label: 'Support contact' }]);
    value.custom = { 'support-contact': 'Example contact' };
    expect(missingAcrossWizard(value, 1, customLayout)).toEqual([]);
    expect(isStepComplete(0, value, customLayout)).toBe(false);
  });

  it('does not block on the Inclusion assessment after its block moves to another step', () => {
    const value = draft();
    const inclusionBlock = visibleSteps(layout)[index('inclusion')].items[0];
    const movedLayout = { ...layout, steps: [{ slug: 'policies', label: 'Policies', builtin: true, hidden: false,
      items: [{ ...inclusionBlock, required: true },
        { key: 'policy-confirmation', builtin: false, hidden: false, type: 'text' as const, required: true, label: 'Policy confirmation' }],
    }] };
    expect(missingAcrossWizard(value, 1, movedLayout)).toEqual([{ stepIndex: 0, label: 'Policy confirmation' }]);
    value.custom = { 'policy-confirmation': 'Confirmed' };
    expect(isStepPassable(0, value, movedLayout)).toBe(true);
    expect(missingAcrossWizard(value, 1, movedLayout)).toEqual([]);
    expect(isStepComplete(0, value, movedLayout)).toBe(false);
  });
});
