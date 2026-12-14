import { lazy, type ComponentType } from 'react';
import Introduction from './steps/Introduction';
import BeforeYouBegin from './steps/BeforeYouBegin';

// One loader per deferred body, shared by built-in steps and movable blocks.
// The first two lightweight guidance screens stay in the route chunk: a learner
// can press Next immediately, before an idle preload has had time to finish.
const eagerBodies: Record<string, ComponentType> = {
  introduction: Introduction,
  'before-you-begin': BeforeYouBegin,
};
const loaders: Record<string, () => Promise<{ default: ComponentType }>> = {
  'personal-details': () => import('./steps/PersonalDetails'),
  'ilr-details': () => import('./steps/IlrLearnerDetails'),
  ilr: () => import('./steps/Ilr'),
  'programme-suitability': () => import('@/features/programme-suitability/ProgrammeSuitabilityStep'),
  'cv-job': () => import('./steps/CvJob'),
  plr: () => import('./steps/Plr'),
  'skills-radar': () => import('./steps/SkillsRadar'),
  'your-modules': () => import('./steps/YourModules'),
  inclusion: () => import('./steps/Inclusion'),
  policies: () => import('./steps/Policies'),
  'contract-of-services': () => import('./steps/ContractOfServices'),
  'initial-assessments': () => import('./steps/InitialAssessments'),
  'next-steps': () => import('./steps/NextSteps'),
};

/** Movable built-in blocks share the same component loader as their home step. */
export const BLOCK_BODY_SLUGS: Record<string, string> = {
  'block.introduction': 'introduction',
  'block.beforeYouBegin': 'before-you-begin',
  'block.plr': 'plr',
  'block.skillsRadar': 'skills-radar',
  'block.yourModules': 'your-modules',
  'block.inclusion': 'inclusion',
  'block.policies': 'policies',
  'block.contractOfServices': 'contract-of-services',
  'block.initialAssessments': 'initial-assessments',
  'block.nextSteps': 'next-steps',
};

const modules = new Map<string, Promise<{ default: ComponentType }>>();
const bodies = new Map<string, ComponentType>();
const resolved = new Map<string, ComponentType>();

function load(slug: string): Promise<{ default: ComponentType }> {
  const eager = eagerBodies[slug];
  if (eager) return Promise.resolve({ default: eager });
  const loader = loaders[slug];
  if (!loader) return Promise.reject(new Error(`No wizard step body for '${slug}'`));
  const pending = modules.get(slug);
  if (pending) return pending;
  const request = loader().then(module => {
    resolved.set(slug, module.default);
    return module;
  }).catch((error: unknown) => {
    modules.delete(slug); // An offline prefetch must not poison a later navigation.
    throw error;
  });
  modules.set(slug, request);
  return request;
}

export function getWizardStepBody(slug: string): ComponentType {
  if (eagerBodies[slug]) return eagerBodies[slug];
  if (!loaders[slug]) throw new Error(`No wizard step body for '${slug}'`);
  let body = bodies.get(slug);
  if (!body) {
    body = resolved.get(slug) ?? lazy(() => load(slug));
    bodies.set(slug, body);
  }
  return body;
}

export function hasWizardStepBody(slug: string): boolean {
  return Boolean(eagerBodies[slug] || loaders[slug]);
}

export function preloadWizardStepBody(slug: string): Promise<ComponentType> {
  return load(slug).then(module => module.default);
}
