/**
 * The Skills Radar's 9-point scale: Champion (9) sits above Mastery (8), and
 * every other option keeps its wording and score, so ratings saved before
 * Champion existed still mean what they did.
 */
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { COMPETENCE_LEVELS, MAX_COMPETENCE_SCORE, competenceMeta, competenceScore } from '@/mocks/enrolment-console';

const ksbs = [{ id: 'k1', codes: ['K1'], title: 'Marketing Concepts', theme: 'Knowledge', kind: 'Knowledge' }];
vi.mock('@/api/curriculum', () => ({
  peekKsbProfile: () => ({ results: ksbs }),
  fetchKsbProfile: vi.fn(async () => ({ results: ksbs })),
}));
vi.mock("../WizardContext.helpers", () => ({
  useWizard: () => ({
    draft: { skillsRadar: { assessments: {} } },
    setSection: vi.fn(),
    readOnly: false,
    board: { programme: { name: 'Marketing Executive Level 4' } },
    getStepState: () => undefined, setStepState: vi.fn(), registerStepLeaveGuard: () => () => {},
  }),
}));

import SkillsRadar from '../steps/SkillsRadar';

describe('the Skills Radar scale', () => {
  it('runs from Champion (9) down to Never (1), the original eight unchanged', () => {
    expect(COMPETENCE_LEVELS.map((l) => [l.label, l.score])).toEqual([
      ['Champion', 9], ['Mastery', 8], ['Expert', 7], ['Proficient', 6], ['Consistently', 5],
      ['Frequently', 4], ['Occasionally', 3], ['Rarely', 2], ['Never', 1],
    ]);
    expect(MAX_COMPETENCE_SCORE).toBe(9);
    expect(competenceScore('champion')).toBe(9);
    // Legacy 5-point values still land where they did.
    expect(competenceScore('always')).toBe(8);
    expect(competenceMeta('always')?.label).toBe('Mastery');
  });

  it('offers Champion first, scored 9, without requesting justification', async () => {
    const user = userEvent.setup();
    render(<SkillsRadar />);
    await user.click(screen.getByRole('button', { name: /start assessment/i }));

    const options = screen.getAllByRole('radio');
    expect(options).toHaveLength(9);
    const colours = ['fee2e2', 'fee2e2', 'ffedd5', 'ffedd5', 'fef9c3', 'fef9c3', 'ecfccb', 'ecfccb', 'dcfce7'];
    for (const [index, option] of options.entries()) {
      const score = option.closest('label')?.lastElementChild;
      expect(score).toHaveTextContent(String(9 - index));
      expect(score).toHaveClass(`bg-[#${colours[index]}]`);
    }
    const champion = screen.getByRole('radio', { name: /Champion/ });
    expect(options[0]).toBe(champion);
    expect(champion.closest('label')).toHaveTextContent('I set the standard in this area');
    expect(champion.closest('label')).toHaveTextContent(/9$/);
    expect(champion.closest('label')?.lastElementChild).toHaveClass('bg-[#fee2e2]');
    const never = screen.getByRole('radio', { name: /^Never/ });
    expect(never.closest('label')?.lastElementChild).toHaveClass('bg-[#dcfce7]');
    expect(document.body.textContent).not.toMatch(/[\u00c2\u00c3\ufffd]/);
    expect(screen.queryByText('Select file')).toBeNull();

    await user.click(champion);
    expect(screen.queryByText(/may affect your eligibility for this apprenticeship/)).toBeNull();
    expect(screen.queryByLabelText(/Add a note/)).toBeNull();
    expect(screen.getByRole('button', { name: /Confirm/i })).toBeEnabled();
  });

  it('renders clean progress text without mojibake separators', () => {
    render(<SkillsRadar />);
    expect(screen.getByText('0 of 1')).toBeVisible();
    expect(screen.getByText('KSBs answered')).toBeVisible();
    expect(screen.getByText('Not rated')).toHaveClass('bg-[#f1f5f9]');
    expect(screen.queryByText(/answered.*[Ãâ]/)).not.toBeInTheDocument();
  });
});
