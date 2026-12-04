import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { EnrolmentBoard } from '@/pages/users/types';
import { ApprovedPlanModules } from './ApprovedPlanModules';

const fixed = { moduleId: 'fixed', moduleTitle: 'Fixed module', weeks: [], hours: 138,
  cohortName: 'Home', groupName: 'G1', startDate: '2027-02-01', endDate: '2027-06-20' };
const social = { ...fixed, moduleId: 'social', moduleTitle: 'Excluded on reduced plans', hours: 109.99 };
const homeTech = { ...fixed, moduleId: 'tech-home', moduleTitle: 'Home technology', hours: 110.01 };
const alternative = { ...fixed, moduleId: 'tech-alternative', moduleTitle: 'Alternative technology',
  hours: 98.26, cohortName: 'October 2026', groupName: 'G2', startDate: '2027-06-10', endDate: '2027-09-15' };

function board(modules: typeof fixed[], status = 'approved') {
  return { programme: { name: 'Fixture programme', cohort: 'Home' }, contact: { groupMembership: 'G1' },
    trainingPlan: [social], trainingPlanReview: { status, modules } } as unknown as EnrolmentBoard;
}

describe('Official saved Learning Plan in the learner profile', () => {
  it.each([
    ['standard', [fixed, social, homeTech], 358],
    ['home RPL', [fixed, homeTech], 248.01],
    ['alternative RPL', [fixed, alternative], 236.26],
  ] as const)('shows only the saved %s assignments', (_name, modules, hours) => {
    render(<ApprovedPlanModules board={board([...modules])} />);
    const table = screen.getByRole('table');
    const rows = within(table).getAllByRole('row').slice(1);
    expect(rows).toHaveLength(modules.length);
    const renderedHours = rows.reduce((sum, row, index) => {
      const cells = within(row).getAllByRole('cell');
      const module = modules[index];
      expect(cells[0]).toHaveTextContent(module.moduleTitle);
      expect(cells[1]).toHaveTextContent(module.cohortName);
      expect(cells[2]).toHaveTextContent(module.groupName);
      expect(cells[3]).toHaveTextContent(module.startDate);
      expect(cells[4]).toHaveTextContent(module.endDate);
      expect(cells[5]).toHaveTextContent(`${module.hours} hours`);
      return sum + Number(cells[5].textContent?.replace(' hours', ''));
    }, 0);
    expect(renderedHours).toBeCloseTo(hours, 2);
    if (modules.length === 2) expect(screen.queryByText(social.moduleTitle)).not.toBeInTheDocument();
  });

  it('never displays stale assignments while awaiting first approval', () => {
    render(<ApprovedPlanModules board={board([], 'awaiting_assessment')} />);
    expect(screen.getByText('Training Plan Under Review')).toBeVisible();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
    expect(screen.queryByText(social.moduleTitle)).not.toBeInTheDocument();
  });
});
