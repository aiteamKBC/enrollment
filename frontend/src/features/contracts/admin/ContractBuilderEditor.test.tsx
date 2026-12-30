import { useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ContractBuilderEditor } from './ContractBuilderEditor';

const initial = {
  builderSections: [{ key: 'parties', heading: 'Parties', body: 'Fictional existing clause.' }],
  termsParts: [1, 2, 3, 4, 5].map(number => ({ number, heading: `Part ${number}`, body: `Original text ${number}` })),
  completeParts: [], termsVersion: 'FICTIONAL-DRAFT', missingClauses: ['Clause 17 remainder'],
  contractDeclarations: [], signatureRequirements: { employerRepresentative: true, provider: true },
};

function Harness() {
  const [content, setContent] = useState<Record<string, unknown>>(initial);
  return <><ContractBuilderEditor area="wording" content={content} onChange={setContent} placeholders={['learner.name', 'provider.name']} />
    <output data-testid="builder-content">{JSON.stringify(content)}</output></>;
}

const saved = () => JSON.parse(screen.getByTestId('builder-content').textContent || '{}');
afterEach(() => vi.restoreAllMocks());

describe('Contract Builder editor', () => {
  it('adds, duplicates, reorders and deletes clauses without changing original Terms', () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    render(<Harness />);
    expect(screen.getByRole('button', { name: 'Parties' }).getAttribute('aria-expanded')).toBe('true');
    fireEvent.click(screen.getByRole('button', { name: 'Add clause' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Parties clause 2' }), { target: { value: 'Fictional added clause.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Duplicate Parties clause 2' }));
    expect(saved().builderSections[0].clauses).toHaveLength(3);
    fireEvent.click(screen.getByRole('button', { name: 'Move Parties clause 3 up' }));
    fireEvent.click(screen.getByRole('button', { name: 'Delete Parties clause 3' }));
    expect(saved().builderSections[0].clauses).toHaveLength(2);
    expect(saved().termsParts).toEqual(initial.termsParts);
  });

  it('adds a custom section and inserts only a supported placeholder', () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'Add wording section' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'New wording section section title' }), { target: { value: 'Fictional appendix' } });
    fireEvent.click(screen.getByRole('button', { name: /Training Provider Name/ }));
    const sections = saved().builderSections;
    expect(sections.at(-1).key).toMatch(/^custom-[0-9a-f]{8,64}$/);
    expect(sections.at(-1).clauses[0].body).toBe('{{provider.name}}');
    expect(saved().missingClauses).toEqual(initial.missingClauses);
  });
});
