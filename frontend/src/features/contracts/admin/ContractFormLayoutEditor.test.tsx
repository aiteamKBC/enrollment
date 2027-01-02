import { useState } from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { defaultFormLayout } from '../formLayout';
import { fieldsForStep } from '../fields';
import type { FormSection } from '../formLayout';
import { ContractFormLayoutEditor } from './ContractFormLayoutEditor';
import { EmployerFormPreview } from './EmployerFormPreview';

function Harness() {
  const [layout, setLayout] = useState<FormSection[]>(structuredClone(defaultFormLayout));
  return <><ContractFormLayoutEditor layout={layout} onChange={setLayout} />
    <EmployerFormPreview content={{ formLayout: layout, termsParts: [], contractDeclarations: [] }} />
    <output data-testid="form-layout">{JSON.stringify(layout)}</output></>;
}
const saved = (): FormSection[] => JSON.parse(screen.getByTestId('form-layout').textContent || '[]');

describe('versioned contract form layout editor', () => {
  it('shows the employer responsibilities confirmation in its own section preview', () => {
    const layout: FormSection[] = [{ key: 'responsibilities', title: 'Employer Responsibilities',
      description: 'Review the employer commitments.', fields: [{
        path: 'declarations.wage_compliance', label: 'I confirm wage and funding compliance',
        description: 'The employer commitments are listed here.', kind: 'bool',
        required: true, visible: true, options: [],
      }] }];
    render(<EmployerFormPreview content={{ formLayout: layout, termsParts: [], contractDeclarations: [] }} />);
    expect(screen.getByText('Employer Responsibilities')).toBeTruthy();
    expect(screen.getByText('The employer commitments are listed here.')).toBeTruthy();
    expect(screen.getByText('I confirm wage and funding compliance', { selector: '.cos-builder-preview-check' })).toBeTruthy();
  });

  it('shows actual Programme fields and reflects label, order and custom question in the employer preview', () => {
    render(<Harness />);
    const sectionButton = screen.getByRole('button', { name: 'Programme & Funding (6 fields)' });
    expect(sectionButton).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(sectionButton);
    expect(sectionButton).toHaveAttribute('aria-expanded', 'true');
    const programme = saved().find(row => row.key === 'programme')!;
    expect(programme.fields.map(row => row.path)).toEqual(defaultFormLayout[2].fields.map(row => row.path));
    expect(within(sectionButton).getByText(/6 fields/)).toBeTruthy();

    const fieldCard = screen.getByText('Planned Start Date').closest('.cos-builder-field')!;
    fireEvent.click(within(fieldCard as HTMLElement).getByRole('button', { name: 'Edit field' }));
    fireEvent.change(within(fieldCard as HTMLElement).getByRole('textbox', { name: 'Question label' }),
      { target: { value: 'Target commencement' } });
    const handle = screen.getByRole('button', { name: 'Drag Target commencement to reorder' });
    fireEvent.dragStart(handle);
    fireEvent.dragOver(screen.getByText('Apprenticeship Programme Name').closest('.cos-builder-field')!);
    fireEvent.drop(screen.getByText('Apprenticeship Programme Name').closest('.cos-builder-field')!);
    expect(saved().find(row => row.key === 'programme')?.fields[0].path).toBe('programme.planned_start_date');

    fireEvent.click(screen.getByRole('button', { name: 'Add question' }));
    const custom = saved().find(row => row.key === 'programme')?.fields.at(-1);
    expect(custom?.path).toMatch(/^custom\.[0-9a-f]{32}$/);
    const customCard = screen.getByText('New question').closest('.cos-builder-field')!;
    fireEvent.change(within(customCard as HTMLElement).getByRole('textbox', { name: 'Question label' }),
      { target: { value: 'Fictional custom question' } });
    fireEvent.click(screen.getByRole('button', { name: /3\. Programme & Funding/ }));
    const form = document.querySelector('.cos-builder-form-preview') as HTMLElement;
    expect(within(form).getByText(/Target commencement/)).toBeTruthy();
    expect(within(form).getByText('Fictional custom question')).toBeTruthy();
    expect(fieldsForStep(2, saved())[0].label).toBe('Target commencement');
  });

  it('keeps prefilled identity, system metadata and mandatory fields protected', () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'Employer & organisation (15 fields)' }));
    const name = screen.getByText('Organisation name').closest('.cos-builder-field')!;
    fireEvent.click(within(name as HTMLElement).getByRole('button', { name: 'Edit field' }));
    expect(within(name as HTMLElement).getByRole('checkbox', { name: 'Required' })).toBeDisabled();
    expect(within(name as HTMLElement).getByRole('checkbox', { name: 'Visible' })).toBeDisabled();
    expect(saved().find(row => row.key === 'employer')?.fields.some(row => row.path === 'organisation.name')).toBe(true);
  });

  it('edits funding card wording without changing the stable option value', () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'Programme & Funding (6 fields)' }));
    const card = screen.getByText('Funding & Payment').closest('.cos-builder-field') as HTMLElement;
    fireEvent.click(within(card).getByRole('button', { name: 'Edit field' }));
    fireEvent.change(within(card).getByRole('textbox', { name: 'Option 1 title' }),
      { target: { value: 'Levy funded employer' } });
    fireEvent.change(within(card).getByRole('textbox', { name: 'Option 1 description' }),
      { target: { value: 'Uses available levy account funds.' } });
    const option = saved().find(row => row.key === 'programme')?.fields.find(row => row.path === 'funding.option')?.options[0];
    expect(option).toEqual({ value: 'levy', label: 'Levy funded employer',
      description: 'Uses available levy account funds.' });
    fireEvent.click(screen.getByRole('button', { name: /3\. Programme & Funding/ }));
    const preview = document.querySelector('.cos-builder-form-preview') as HTMLElement;
    expect(within(preview).getByText('Levy funded employer')).toBeTruthy();
    expect(within(preview).getByText('Uses available levy account funds.')).toBeTruthy();
  });

  it('adds and reorders a custom section, configures a choice rule and duplicates its field', () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'Add form section' }));
    const customSection = document.querySelector('.cos-builder-section.open') as HTMLElement;
    fireEvent.change(within(customSection).getByRole('textbox', { name: 'Section title' }),
      { target: { value: 'Fictional workplace setup' } });
    fireEvent.click(within(customSection).getByRole('button', { name: 'Add question' }));
    const question = within(customSection).getByText('New question').closest('.cos-builder-field') as HTMLElement;
    fireEvent.change(within(question).getByRole('textbox', { name: 'Question label' }),
      { target: { value: 'Fictional learning location' } });
    fireEvent.change(within(question).getByLabelText('Question type'), { target: { value: 'radio' } });
    fireEvent.change(within(question).getByLabelText('Show this field when'),
      { target: { value: 'line_manager.same_as_representative' } });
    fireEvent.change(within(question).getByLabelText('Equals'), { target: { value: 'false' } });
    fireEvent.click(within(question).getByRole('button', { name: 'Duplicate field' }));
    expect(saved().find(row => row.title === 'Fictional workplace setup')?.fields).toHaveLength(2);
    const sectionHandle = within(customSection).getByRole('button', { name: 'Drag Fictional workplace setup section to reorder' });
    fireEvent.dragStart(sectionHandle);
    const programme = screen.getByRole('button', { name: /Programme & Funding \(6 fields\)/ }).closest('.cos-builder-section')!;
    fireEvent.dragOver(programme); fireEvent.drop(programme);
    expect(saved().findIndex(row => row.title === 'Fictional workplace setup')).toBe(2);
    fireEvent.click(screen.getByRole('button', { name: /3\. Fictional workplace setup/ }));
    const form = document.querySelector('.cos-builder-form-preview') as HTMLElement;
    expect(within(form).getByText('Fictional learning location')).toBeTruthy();
    expect(saved()[2].fields[0].when).toEqual({ path: 'line_manager.same_as_representative', equals: false });
  });

  it('keeps custom option codes unique after deleting and adding choices', () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'Programme & Funding (6 fields)' }));
    fireEvent.click(screen.getByRole('button', { name: 'Add question' }));
    const question = screen.getByText('New question').closest('.cos-builder-field') as HTMLElement;
    fireEvent.change(within(question).getByLabelText('Question type'), { target: { value: 'radio' } });
    fireEvent.click(within(question).getByRole('button', { name: '+ Add option' }));
    fireEvent.click(within(question).getByRole('button', { name: 'Delete option 2' }));
    fireEvent.click(within(question).getByRole('button', { name: '+ Add option' }));
    const options = saved().find(row => row.key === 'programme')?.fields.at(-1)?.options || [];
    expect(options.map(option => option.value)).toEqual(['option_1', 'option_3', 'option_2']);
  });
});
