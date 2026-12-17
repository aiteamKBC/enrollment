import { fireEvent, screen, within } from '@testing-library/react';
import { expect } from 'vitest';
import type { Ksb, RagLevel, SkillsRadarState } from '@/pages/users/types';
import type { ModuleImpact } from '../skills-radar/moduleImpact';

export function selectRadarCategory(code: string) {
  const label = code.startsWith('K') ? 'Knowledge' : code.startsWith('S') ? 'Skills' : 'Behaviours';
  fireEvent.click(screen.getByRole('tab', { name: label }));
}

export function radarProgress(answered: number, catalogue: Ksb[]) {
  expect(screen.getByText(`${answered} of ${new Set(catalogue.map(question => question.id)).size}`)).toBeVisible();
}

export function expectPublishedQuestionRows(catalogue: Ksb[]) {
  for (const prefix of ['K', 'S', 'B']) {
    selectRadarCategory(prefix);
    const table = screen.getByRole('table', { name: 'Skills assessments' });
    const displayed = within(table).getAllByRole('row').slice(1).map(row => within(row).getAllByRole('cell')[0]);
    const expected = catalogue.filter(question => question.codes[0].startsWith(prefix));
    for (const question of expected) {
      const text = within(table).getByText(`${question.codes[0]} ${question.title}`);
      const row = text.closest('[role="row"]')!;
      expect(within(row as HTMLElement).getByRole('button', { name: `Answer ${question.codes[0]}` })).toBeVisible();
    }
    expect(displayed).toHaveLength(expected.length);
  }
}

export function savedRadar(previous: SkillsRadarState, ratings: Record<string, RagLevel>): SkillsRadarState {
  const assessments = { ...previous.assessments };
  for (const [ksbId, level] of Object.entries(ratings)) {
    const existing = assessments[ksbId] ?? { ksbId, evidenceFiles: [], actionPlan: null };
    assessments[ksbId] = { ...existing, level };
  }
  return { ...previous, assessments };
}

export function verifiedModule(programmeId: string, moduleId: string, name: string,
  question: Ksb, standard: string, standardVersion: string, potential = false): ModuleImpact {
  return {
    status: 'ready', programmeId, minimumQualifyingRating: 5, maximumQualifyingRating: 9, minimumHighRatedHardKsbs: 1,
    modules: [{ id: moduleId, name, status: 'ready', revisionId: 'published-revision',
      screening: { status: potential ? 'potential' : 'none', qualifyingCodes: potential ? question.codes : [] },
      ksbs: [{ id: question.id, code: question.codes[0], kind: question.kind,
        description: question.title, standard, standardVersion,
        weight: { total_weight: '1', hard_weight: '1', hard_count: 1, mapping_count: 1 } }] }],
  };
}
