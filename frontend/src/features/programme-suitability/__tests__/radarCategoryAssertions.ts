import { fireEvent, screen, within } from '@testing-library/react';
import { expect } from 'vitest';

export function expectQuestionsAcrossCategories(expected: string[]) {
  const displayed: string[] = [];
  const table = within(screen.getByRole('table', { name: 'Skills assessments' }));
  for (const category of ['Knowledge', 'Skills', 'Behaviours']) {
    const tab = screen.getByRole('tab', { name: category });
    fireEvent.click(tab);
    expect(tab).toHaveAttribute('aria-selected', 'true');
    for (const question of table.getAllByRole('row').slice(1)) {
      displayed.push(within(question).getByRole('button').getAttribute('aria-label')!.split(' ').at(-1)!);
    }
  }
  // Compare arrays rather than sets so a duplicate row also fails.
  expect(displayed.sort()).toEqual([...expected].sort());
}
