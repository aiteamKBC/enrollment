import { expect, it } from 'vitest';
import { defaultLayout, layoutForLearner, resolveLayout, visibleSteps } from '@/pages/users/wizard/layout/resolve';
import { configuration } from './fixtures';
import { SUITABILITY_STEP } from '../wizardStep';

it('keeps the contract step hidden until an apprenticeship layout publishes it', () => {
  const layout = defaultLayout();
  expect(layout.steps).toHaveLength(15);
  expect(layout.steps.find(step => step.slug === 'contract-of-services')?.hidden).toBe(true);
  expect(layout.steps[2].slug).toBe('personal-details');
  expect(layout.steps[5]).toMatchObject(SUITABILITY_STEP);
  expect(layout.steps[6].slug).toBe('cv-job');
  const apprentice = visibleSteps(layoutForLearner(layout, false));
  const apprenticeSlugs = apprentice.map(step => step.slug);
  expect(apprenticeSlugs).not.toContain('personal-details');
  expect(apprenticeSlugs).not.toContain('contract-of-services');
  const assessmentIndex = apprentice.findIndex(step => step.slug === SUITABILITY_STEP.slug);
  expect(apprentice[assessmentIndex]).toMatchObject(SUITABILITY_STEP);
  expect(apprentice[assessmentIndex + 1].slug).toBe('cv-job');
});

it('adapts an old published layout before CV without mutating saved configuration or duplicating the step', () => {
  const old = { ...defaultLayout(), programmeSuitability: configuration };
  old.steps = old.steps.filter((s) => s.slug !== SUITABILITY_STEP.slug);
  const original = structuredClone(old);
  const resolved = resolveLayout(old);
  expect(old).toEqual(original);
  expect(resolved.steps[5]).toMatchObject(SUITABILITY_STEP);
  expect(resolved.programmeSuitability).toEqual(configuration);
  expect(resolveLayout(resolved)).toEqual(resolved);
});

it('keeps a mandatory assessment visible even if a published layout tries to hide it', () => {
  const saved = { ...defaultLayout(), programmeSuitability: configuration };
  saved.steps[5].hidden = true;
  expect(resolveLayout(saved).steps[5].hidden).toBe(false);
  expect(saved.steps[5].hidden).toBe(true);
});
