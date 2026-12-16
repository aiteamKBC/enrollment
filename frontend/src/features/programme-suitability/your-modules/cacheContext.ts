import type { LearnerKind } from '@/api/extendedIlr';
import type { WizardContextValue } from '@/pages/users/wizard/WizardContext.helpers';
import { impactResolutionKey } from '../skills-radar/moduleImpact';

type CacheInputs = Pick<WizardContextValue,
  'isCommercial' | 'userId' | 'board' | 'suitability' | 'modules' | 'radarImpact' |
  'radarCatalogue' | 'draft' | 'savedRadarAssessments'>;

/** Both prefetch and step reads use this dependency inside the authenticated resource scope. */
export function yourModulesCacheContext({
  isCommercial, userId, board, suitability, modules, radarImpact, radarCatalogue, draft, savedRadarAssessments,
}: CacheInputs) {
  const kind: LearnerKind = isCommercial ? 'commercial' : 'apprenticeship';
  const programme = (suitability?.selectionConfirmed !== false ? suitability?.state?.selectedProgramme : '') ||
    modules?.data?.selectedProgramme;
  const curriculum = modules?.data?.selectedProgramme === programme ? modules?.data : undefined;
  const impact = radarImpact?.programmeId === programme ? radarImpact : undefined;
  const ratings = savedRadarAssessments
    ? Object.entries(savedRadarAssessments).flatMap(([id, answer]) => typeof answer.level === 'string' ? [[id, answer.level]] : [])
    : Object.entries(impact?.savedLevels ?? {});
  const academicKey = JSON.stringify([
    kind, userId, programme, programme ? undefined : board.programme.name,
    curriculum?.homeCohort?.cohortId ?? board.programme.cohort, board.trainingPlanReview?.reportId,
    draft.programmeChangeRevision, suitability?.state?.configurationVersion, radarCatalogue?.data?.catalogue?.version,
    programme && draft.skillsRadar?.catalogueVersions?.[programme], impactResolutionKey(programme, curriculum),
    impact?.cohortId, impact?.modules.map(item => [item.catalogueModuleId, item.revisionId]),
  ]);
  const dependency = JSON.stringify([academicKey,
    ratings.sort(([a], [b]) => a.localeCompare(b)),
    impact?.minimumQualifyingRating, impact?.maximumQualifyingRating, impact?.minimumHighRatedHardKsbs,
  ]);
  return { kind, programme, curriculum, academicKey, dependency };
}
