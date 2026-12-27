import { expect, it } from 'vitest';
import { defaultLayout, visibleSteps } from '../layout/resolve';
import { missingForProgression, submittedModuleProposal } from '../validation';
import type { WizardDraft } from '../../types';

it('uses the validated submitted module snapshot after the editable draft is cleared', () => {
  const layout = defaultLayout();
  layout.steps = ['your-modules', 'next-steps'].map(slug => ({
    ...layout.steps.find(step => step.slug === slug)!, items: [], hidden: false,
  }));
  const draft = { completedContentSteps: { 'your-modules': true, 'next-steps': true },
    yourModulesSelectionRequired: true, yourModulesProposal: null } as unknown as WizardDraft;
  const review = { learnerFinishCompleted: { at: '2026-12-16T20:00:00Z' },
    yourModulesProposal: { saved: { contextKey: 'saved-context', complete: true,
      selections: [{ moduleId: 'module', deliveryId: 'delivery' }] } } };
  const modulesIndex = visibleSteps(layout).findIndex(step => step.slug === 'your-modules');
  expect(missingForProgression(modulesIndex, draft, layout)).toContain('Choose and save the remaining modules and deliveries');
  const saved = submittedModuleProposal('Submitted', review);
  expect(saved?.complete).toBe(true);
  expect(missingForProgression(modulesIndex, { ...draft, yourModulesProposal: saved }, layout)).toEqual([]);
  expect(submittedModuleProposal('Not started', review)).toBeNull();
  expect(submittedModuleProposal('Submitted', {})).toBeNull();
});
