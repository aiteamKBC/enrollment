/**
 * The "Edit eligibility form" builder: reachable from User Management, edits a
 * copy of the published layout and publishes it in one go — answer lists,
 * wording, custom questions (with a condition), order, mandatory, and removing
 * questions without losing their data. The questions that identify the
 * applicant cannot be removed.
 */
import type { ReactNode } from 'react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

vi.mock('@/components/feature/WorkspaceShell', () => ({ WorkspaceShell: ({ children }: { children: ReactNode }) => children }));
const success = vi.fn();
const error = vi.fn();
vi.mock("@/hooks/useToast.helpers", () => ({ useToast: () => ({ success, error }) }));
const fetchEligibilityLayout = vi.fn();
const fetchEligibilityVersion = vi.fn();
const publishEligibilityLayout = vi.fn();
const saveEligibilityDraft = vi.fn();
const archiveEligibilityDraft = vi.fn();
vi.mock('@/api/eligibilityFormLayout', () => ({
  fetchEligibilityLayout: (...args: unknown[]) => fetchEligibilityLayout(...args),
  fetchEligibilityVersion: (...args: unknown[]) => fetchEligibilityVersion(...args),
  publishEligibilityLayout: (...args: unknown[]) => publishEligibilityLayout(...args),
  saveEligibilityDraft: (...args: unknown[]) => saveEligibilityDraft(...args),
  archiveEligibilityDraft: (...args: unknown[]) => archiveEligibilityDraft(...args),
}));

import EligibilityBuilderPage from '../page';
import {
  conditionSources,
  dependents,
  moveItem,
  problems,
  removeItem,
  saveCustomQuestion,
  setText,
  updateItem,
} from '../builderOps';
import { defaultLayout, resolveLayout } from '@/pages/apprenticeship-application/layout/resolve';
import { isRemovalProtected } from '@/pages/apprenticeship-application/layout/resolve';
import { FORM_PROTECTED_FIELDS } from '@/pages/apprenticeship-application/layout/registry';
import type { EligibilityItem, EligibilityLayout } from '@/pages/apprenticeship-application/layout/types';

beforeAll(() => {
  (globalThis as Record<string, unknown>).AppIcon = ({ className }: { className?: string }) => <i className={className} />;
});

beforeEach(() => {
  fetchEligibilityLayout.mockResolvedValue({ layout: null, version: null, updatedAt: '', updatedBy: '' });
  publishEligibilityLayout.mockImplementation(async (layout: EligibilityLayout) => ({ layout, version: 1, updatedAt: '2026-10-15T10:00:00Z', updatedBy: 'Admin' }));
  saveEligibilityDraft.mockImplementation(async (layout: EligibilityLayout) => ({ draft: { id: 10, layout, updatedAt: '', updatedBy: '' } }));
});
afterEach(() => { cleanup(); vi.clearAllMocks(); vi.restoreAllMocks(); });

const sectionItems = (layout: EligibilityLayout, slug: string) => layout.sections.find((s) => s.slug === slug)!.items;
const item = (layout: EligibilityLayout, key: string) => layout.sections.flatMap((s) => s.items).find((i) => i.key === key)!;

describe('layout edits', () => {
  it('removes the built-in residency status from older layouts without blocking existing rules', () => {
    const older = defaultLayout();
    sectionItems(older, 'residency').push(
      { key: 'residencyStatus', builtin: true, hidden: false, required: true },
      { key: 'cf_visa', builtin: false, hidden: false, type: 'text', label: 'Which visa?', condition: { field: 'residencyStatus', values: ['Other'] } },
    );
    const resolved = resolveLayout(older);
    expect(item(resolved, 'residencyStatus')).toBeUndefined();
    expect(item(resolved, 'cf_visa')).toBeDefined();
    expect(problems(resolved)).toEqual([]);
  });

  it('protects the pictured built-in questions but leaves headings removable', () => {
    const layout = defaultLayout();
    for (const key of FORM_PROTECTED_FIELDS) expect(isRemovalProtected(item(layout, key))).toBe(true);
    expect(isRemovalProtected({ key: 'cf_residential_address_line', builtin: false, hidden: false,
      type: 'heading', label: 'Renamed residential heading' })).toBe(false);
    expect(isRemovalProtected({ key: 'new_heading', builtin: false, hidden: false,
      type: 'heading', label: 'Residential Address Line' })).toBe(false);
  });

  it('moves a question past the next shown one, skipping removed questions', () => {
    let layout = removeItem(defaultLayout(), 'surname');
    layout = moveItem(layout, 'personal-details', 'firstName', 1);
    expect(sectionItems(layout, 'personal-details').map((i) => i.key).slice(0, 3)).toEqual(['workEmail', 'surname', 'firstName']);
  });

  it('keeps the England-hours question where the admin moved it after reloading the layout', () => {
    const layout = moveItem(defaultLayout(), 'employment', 'majorityHoursInEngland', -1);
    const keys = sectionItems(resolveLayout(layout), 'employment').map(item => item.key);
    expect(keys.indexOf('majorityHoursInEngland')).toBe(keys.indexOf('representativeEmail') - 1);
  });

  it('hides a built-in or published question but drops one never published', () => {
    const draft = { label: 'Draft', type: 'text' as const, options: [], optionLabels: { Yes: 'Yes', No: 'No' }, helpText: '', required: false, condition: null };
    const added = saveCustomQuestion(defaultLayout(), 'residency', null, draft);
    expect(item(added.layout, added.key)).toMatchObject({ builtin: false, label: 'Draft' });
    let layout = removeItem(added.layout, added.key);
    expect(sectionItems(layout, 'residency').some((i) => i.key === added.key)).toBe(false);

    layout = removeItem(layout, 'yearsInUk');
    expect(item(layout, 'yearsInUk').hidden).toBe(true);
    expect(item(resolveLayout(layout), 'yearsInUk').hidden).toBe(true);
    const published = { ...defaultLayout() };
    published.sections[2].items.push({ key: 'cf_x', builtin: false, hidden: false, label: 'X', type: 'text', column: 'custom_x' });
    expect(item(removeItem(published, 'cf_x'), 'cf_x').hidden).toBe(true);
  });

  it('keeps edited wording through every other edit', () => {
    let layout = setText(defaultLayout(), 'firstName.label', 'Given name');
    layout = updateItem(layout, 'phoneNumber', { required: true });
    layout = moveItem(layout, 'personal-details', 'phoneNumber', -1);
    layout = removeItem(layout, 'dateOfBirth');
    expect(layout.texts).toEqual({ 'firstName.label': 'Given name' });
    expect(setText(layout, 'firstName.label', undefined).texts).toBeUndefined();
  });

  it('knows what is asked only for an answer to a question', () => {
    const layout = defaultLayout();
    expect(dependents(layout, 'attendedFundedTraining').map((i) => i.key)).toEqual(['fundedTrainingCompletedOn']);
    const withFollowUp = saveCustomQuestion(layout, 'residency', null, {
      label: 'Which visa?', type: 'text', options: [], optionLabels: { Yes: 'Yes', No: 'No' }, helpText: '', required: true, condition: { field: 'nationality', values: ['France'] },
    });
    expect(dependents(withFollowUp.layout, 'nationality').map((i) => i.label)).toEqual(['Which visa?']);
    // A question cannot depend on itself or on what depends on it.
    const sources = conditionSources(withFollowUp.layout, 'nationality').map((s) => s.item.key);
    expect(sources).not.toContain('nationality');
    expect(sources).toEqual(expect.arrayContaining(['employmentStatus', 'livesInUk', 'programme']));
    expect(sources).not.toContain('firstName');
  });

  it('offers only earlier questions when adding a question to a section', () => {
    const sources = conditionSources(defaultLayout(), undefined, 'employment').map(source => source.item.key);
    expect(sources).toContain('employmentStatus');
    expect(sources).not.toContain('nationality');
  });

  it('finds what would stop a publish', () => {
    let layout = defaultLayout();
    expect(problems(layout)).toEqual([]);
    layout = updateItem(layout, 'programme', { options: [' ', ''] });
    layout = updateItem(layout, 'nationality', { options: ['France', 'France '] });
    layout.sections[0].hidden = true;
    const custom: EligibilityItem = { key: 'new_1', builtin: false, hidden: false, label: 'Why?', type: 'text', condition: { field: 'employmentStatus', values: ['Retired'] } };
    layout.sections[1].items.push(custom);
    expect(problems(layout)).toEqual(expect.arrayContaining([
      '“First Name” identifies the applicant, so it must stay on a section applicants see.',
      '“Choose Your Applying Programme” needs at least one answer.',
      '“Please state your nationality” lists the same answer twice.',
      '“Why?” is shown for answers the form no longer offers: Retired.',
    ]));
  });
});

function renderBuilder() {
  return render(
    <MemoryRouter initialEntries={['/users/eligibility-builder']}>
      <Routes>
        <Route path="/users/eligibility-builder" element={<EligibilityBuilderPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const publishedLayout = () => publishEligibilityLayout.mock.calls[0][0] as EligibilityLayout;

async function publish() {
  fireEvent.click(screen.getByRole('button', { name: /Publish layout/ }));
  const dialog = await screen.findByRole('dialog');
  fireEvent.click(within(dialog).getByRole('button', { name: /^Publish$/ }));
  await waitFor(() => expect(success).toHaveBeenCalledWith('Eligibility form published', expect.any(String)));
}

function selectCopiedVersion(version: number) {
  fireEvent.click(screen.getByRole('combobox', { name: 'Copy from an earlier published version' }));
  fireEvent.click(screen.getByRole('option', { name: new RegExp(`^v${version}\\b`) }));
}

describe('builder page', () => {
  it('saves and discards wording within each question without saving or resetting the others', async () => {
    renderBuilder();
    fireEvent.click(await screen.findByRole('button', { name: 'Edit First Name' }));
    fireEvent.click(screen.getByRole('button', { name: 'Edit Surname' }));
    const firstName = within(screen.getByRole('button', { name: 'Edit First Name' }).closest('li')!);
    const surname = within(screen.getByRole('button', { name: 'Edit Surname' }).closest('li')!);
    const firstLabel = firstName.getByRole('textbox', { name: 'Question' });
    const surnameLabel = surname.getByRole('textbox', { name: 'Question' });

    fireEvent.change(firstLabel, { target: { value: 'Given name' } });
    fireEvent.change(surnameLabel, { target: { value: 'Family name' } });
    fireEvent.click(firstName.getByRole('button', { name: 'Save' }));

    expect(await screen.findByRole('button', { name: 'Archive draft & return to published' })).toBeEnabled();
    const initialDraft = saveEligibilityDraft.mock.calls[0][0] as EligibilityLayout;
    expect(initialDraft.texts).toEqual({ 'firstName.label': 'Given name' });
    expect(surnameLabel).toHaveValue('Family name');
    expect(publishEligibilityLayout).not.toHaveBeenCalled();

    fireEvent.change(firstLabel, { target: { value: 'Unsaved first name' } });
    fireEvent.click(firstName.getByRole('button', { name: 'Discard' }));
    expect(firstLabel).toHaveValue('Given name');
    expect(surnameLabel).toHaveValue('Family name');
    fireEvent.click(surname.getByRole('button', { name: 'Discard' }));
    expect(surnameLabel).toHaveValue('Surname');
    expect(saveEligibilityDraft).toHaveBeenCalledTimes(1);

    fireEvent.change(surnameLabel, { target: { value: 'Family name' } });
    fireEvent.click(surname.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(surname.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument());
    expect(saveEligibilityDraft).toHaveBeenLastCalledWith(expect.objectContaining({
      texts: { 'firstName.label': 'Given name', 'surname.label': 'Family name' },
    }), null, 10);
  });

  it('only offers the title and introduction when editing the form heading', async () => {
    const layout = defaultLayout();
    layout.texts = { 'page.eyebrow': 'Previous small heading', 'page.intro': 'A custom introduction' };
    fetchEligibilityLayout.mockResolvedValue({ layout, version: 2 });
    renderBuilder();
    fireEvent.click(await screen.findByRole('button', { name: /Form heading/ }));

    const editor = within(screen.getByRole('region', { name: 'Form heading' }));
    expect(editor.getByRole('textbox', { name: 'Page title' })).toHaveValue('Eligibility Form');
    expect(editor.getByRole('textbox', { name: 'Introduction' })).toHaveValue('A custom introduction');
    expect(editor.getAllByRole('textbox')).toHaveLength(2);
  });

  it('previews and publishes several answers in one description rule', async () => {
    const layout = defaultLayout();
    layout.sections.find(section => section.slug === 'employment')!.items.push({
      key: 'cf_employment_guidance', builtin: false, hidden: false,
      type: 'description', label: 'Employment guidance',
    });
    fetchEligibilityLayout.mockResolvedValue({ layout, version: 2 });
    renderBuilder();
    fireEvent.click(await screen.findByRole('button', { name: 'Employment' }));
    fireEvent.click(screen.getByRole('button', { name: /Edit Employment guidance/ }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Only show this description when display rules match' }));
    fireEvent.click(screen.getByRole('button', { name: 'Choose source question for rule 1' }));
    fireEvent.click(screen.getByRole('button', { name: /^Your Employment Status:$/ }));
    fireEvent.change(screen.getByRole('combobox', { name: 'Answer for rule 1' }), { target: { value: 'Self employment' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Comparison for rule 1' }), { target: { value: 'is_one_of' } });
    const answers = within(screen.getByRole('group', { name: 'Answers for rule 1' }));
    expect(answers.getByRole('checkbox', { name: 'Self employment' })).toBeChecked();
    fireEvent.click(answers.getByRole('checkbox', { name: 'In paid employment' }));
    const sample = screen.getByRole('combobox', { name: 'Your Employment Status:' });
    for (const answer of ['Self employment', 'In paid employment']) {
      fireEvent.change(sample, { target: { value: answer } });
      expect(screen.getByText('With these answers: Shown')).toBeInTheDocument();
    }
    fireEvent.change(sample, { target: { value: 'Not in paid employment, looking for work and available to start work' } });
    expect(screen.getByText('With these answers: Hidden')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(screen.queryByRole('group', { name: 'Edit Employment guidance' })).not.toBeInTheDocument());
    await publish();
    const saved = publishedLayout().sections.flatMap(section => section.items)
      .find(entry => entry.key === 'cf_employment_guidance');
    expect(saved?.condition).toMatchObject({ mode: 'all', rules: [
      { field: 'employmentStatus', operator: 'is_one_of', values: ['Self employment', 'In paid employment'] },
    ] });
  });

  it('lets an admin attach an employment answer rule to a heading and publish it', async () => {
    const layout = defaultLayout();
    layout.sections.find(section => section.slug === 'employment')!.items.push({
      key: 'cf_employment_heading', builtin: false, hidden: false,
      type: 'heading', label: 'Self-employment details',
    });
    fetchEligibilityLayout.mockResolvedValue({ layout, version: 2 });
    renderBuilder();
    fireEvent.click(await screen.findByRole('button', { name: 'Employment' }));
    fireEvent.click(screen.getByRole('button', { name: /Edit Self-employment details/ }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Only show this heading when display rules match' }));
    fireEvent.click(screen.getByRole('button', { name: 'Choose source question for rule 1' }));
    fireEvent.click(screen.getByRole('button', { name: /^Your Employment Status:$/ }));
    fireEvent.change(screen.getByRole('combobox', { name: 'Answer for rule 1' }), { target: { value: 'Self employment' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(screen.queryByRole('group', { name: 'Edit Self-employment details' })).not.toBeInTheDocument());
    await publish();
    const saved = publishedLayout().sections.flatMap(section => section.items)
      .find(entry => entry.key === 'cf_employment_heading');
    expect(saved?.condition).toMatchObject({ mode: 'all', rules: [
      { field: 'employmentStatus', operator: 'is', value: 'Self employment' },
    ] });
  });

  it('summarises long descriptions and offers Markdown formatting while editing', async () => {
    const layout = defaultLayout();
    const body = '### **Representative information**\n\nPlease provide accurate details for the authorised representative.';
    layout.sections[0].items.unshift({ key: 'cf_guidance', builtin: false, hidden: false,
      type: 'description', label: body });
    fetchEligibilityLayout.mockResolvedValue({ layout, version: 2 });
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    const summary = screen.getByText('Representative information Please provide accurate details for the authorised representative.');
    expect(summary).toHaveClass('line-clamp-2');
    fireEvent.click(screen.getByRole('button', { name: /Edit ### \*\*Representative information\*\*/ }));
    const editor = screen.getByRole('textbox', { name: 'Description / instructions' }) as HTMLTextAreaElement;
    expect(editor).toHaveValue(body);
    expect(screen.getByRole('button', { name: 'Heading' }).querySelector('svg.lucide-heading')).toBeInTheDocument();
    const start = editor.value.indexOf('accurate');
    editor.setSelectionRange(start, start + 'accurate'.length);
    fireEvent.click(screen.getByRole('button', { name: 'Bold' }));
    expect(editor.value).toContain('**accurate**');

    const selectedStart = editor.value.indexOf('accurate');
    editor.setSelectionRange(selectedStart, selectedStart + 'accurate'.length);
    fireEvent.click(screen.getByRole('button', { name: 'Font colour' }));
    fireEvent.click(screen.getByRole('button', { name: 'Blue' }));
    expect(editor.value).toContain('**{{color:blue}}accurate{{/color}}**');
    expect(screen.getByText('accurate', { selector: 'span' })).toHaveStyle({ color: '#1d4ed8' });
  });

  it('previews and publishes an information card with a chosen theme', async () => {
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    fireEvent.click(screen.getByRole('button', { name: 'Add question' }));
    const editor = within(screen.getByRole('group', { name: 'New question' }));
    fireEvent.change(editor.getByLabelText('Field type'), { target: { value: 'information' } });
    expect(editor.queryByRole('checkbox', { name: /Mandatory/ })).not.toBeInTheDocument();
    fireEvent.change(editor.getByLabelText('Card title'), { target: { value: 'Before applying' } });
    fireEvent.change(editor.getByLabelText('Information text'), { target: { value: 'Have your **details** ready.' } });
    const preview = editor.getByRole('note', { name: 'Before applying' });
    expect(preview).toHaveAttribute('data-information-theme', 'lavender');
    fireEvent.click(editor.getByRole('radio', { name: 'Mint' }));
    expect(preview).toHaveAttribute('data-information-theme', 'mint');
    expect(within(preview).getByText('details', { selector: 'strong' })).toBeVisible();
    fireEvent.click(editor.getByRole('button', { name: 'Save' }));
    await screen.findByRole('button', { name: 'Edit Before applying' });
    await publish();
    const saved = sectionItems(publishedLayout(), 'personal-details').find(entry => entry.label === 'Before applying');
    expect(saved).toMatchObject({ type: 'information', body: 'Have your **details** ready.', theme: 'mint', required: false });
    expect(saved).not.toHaveProperty('column');
  });

  it('opens an earlier version without saving, discards it, then saves and archives an explicit draft', async () => {
    const live = defaultLayout();
    const earlier = defaultLayout();
    earlier.sections[0].title = 'Earlier Personal Details';
    fetchEligibilityLayout.mockResolvedValue({ layout: live, version: 9, versions: [
      { version: 9, status: 'published', publishedAt: '', publishedBy: 'Admin' },
      { version: 21, status: 'archived', publishedAt: '', publishedBy: 'Admin' },
    ] });
    fetchEligibilityVersion.mockResolvedValue({ version: 21, layout: earlier });
    saveEligibilityDraft.mockResolvedValue({ draft: { id: 10, layout: { ...earlier, copiedFromVersion: 21 }, updatedAt: '', updatedBy: '' } });
    archiveEligibilityDraft.mockResolvedValue({ draft: null });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderBuilder();
    await screen.findByRole('combobox', { name: 'Copy from an earlier published version' });
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Discard' })).not.toBeInTheDocument();
    expect(saveEligibilityDraft).not.toHaveBeenCalled();
    selectCopiedVersion(21);
    fireEvent.click(screen.getByRole('button', { name: 'Copy to editor' }));
    await waitFor(() => expect(screen.getByText(/Editing an unsaved copy of v21/)).toBeInTheDocument());
    expect(saveEligibilityDraft).not.toHaveBeenCalled();
    expect(publishEligibilityLayout).not.toHaveBeenCalled();
    expect(within(screen.getByRole('navigation', { name: 'Form sections' })).getByRole('button', { name: 'Earlier Personal Details' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Discard copy' }));
    expect(within(screen.getByRole('navigation', { name: 'Form sections' })).getByRole('button', { name: 'Personal Details' })).toBeInTheDocument();
    expect(archiveEligibilityDraft).not.toHaveBeenCalled();

    selectCopiedVersion(21);
    fireEvent.click(screen.getByRole('button', { name: 'Copy to editor' }));
    await waitFor(() => expect(screen.getByText(/Editing an unsaved copy of v21/)).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: 'Keep copy' }));
    await waitFor(() => expect(saveEligibilityDraft).toHaveBeenCalledWith(expect.objectContaining({ copiedFromVersion: 21 }), 9, null));
    fireEvent.click(await screen.findByRole('button', { name: 'Archive draft & return to published' }));
    await waitFor(() => expect(archiveEligibilityDraft).toHaveBeenCalledWith(9, 10));
    expect(within(screen.getByRole('navigation', { name: 'Form sections' })).getByRole('button', { name: 'Personal Details' })).toBeInTheDocument();
  });

  it('publishes a copied version directly without first saving a draft', async () => {
    const live = defaultLayout();
    const earlier = defaultLayout();
    earlier.sections[0].title = 'Earlier Personal Details';
    fetchEligibilityLayout.mockResolvedValue({ layout: live, version: 9,
      versions: [{ version: 21, status: 'archived', publishedAt: '', publishedBy: 'Admin' }] });
    fetchEligibilityVersion.mockResolvedValue({ version: 21, layout: earlier });
    renderBuilder();
    await screen.findByRole('combobox', { name: 'Copy from an earlier published version' });
    selectCopiedVersion(21);
    fireEvent.click(screen.getByRole('button', { name: 'Copy to editor' }));
    await waitFor(() => expect(screen.getByText(/Editing an unsaved copy of v21/)).toBeInTheDocument());
    await publish();
    expect(saveEligibilityDraft).not.toHaveBeenCalled();
    expect(publishedLayout()).toEqual(expect.objectContaining({ copiedFromVersion: 21 }));
  });

  it('requires archiving an existing saved draft before copying another version', async () => {
    const live = defaultLayout();
    fetchEligibilityLayout.mockResolvedValue({ layout: live, version: 9,
      draft: { id: 10, layout: live, updatedAt: '', updatedBy: '' },
      versions: [{ version: 21, status: 'archived', publishedAt: '', publishedBy: 'Admin' }] });
    renderBuilder();
    await screen.findByRole('combobox', { name: 'Copy from an earlier published version' });
    selectCopiedVersion(21);
    expect(screen.getByRole('button', { name: 'Copy to editor' })).toBeDisabled();
    expect(saveEligibilityDraft).not.toHaveBeenCalled();
    expect(screen.getByText(/Editing saved draft/)).toBeInTheDocument();
  });

  it('publishes edited activation email HTML with the form layout', async () => {
    fetchEligibilityLayout.mockResolvedValue({ layout: { ...defaultLayout(), activationEmailHtml: '<p>{{greeting}} Welcome.</p>' }, version: 10 });
    renderBuilder();
    fireEvent.click(await screen.findByRole('button', { name: /Activation email/ }));
    const editor = screen.getByRole('textbox', { name: /Email content \(HTML\)/ });
    expect(editor).toHaveValue('<p>{{greeting}} Welcome.</p>');
    expect(screen.queryByRole('button', { name: /Restore current email content/ })).not.toBeInTheDocument();
    fireEvent.change(editor, { target: { value: '<h2>Hello</h2><p>{{greeting}} Please activate your account.</p>' } });
    await publish();
    expect(publishedLayout().activationEmailHtml).toBe('<h2>Hello</h2><p>{{greeting}} Please activate your account.</p>');
  });

  it('exposes preview workplace questions with fixed verification choices and conditional requiredness', async () => {
    fetchEligibilityLayout.mockResolvedValue({ layout: null, version: null, workplaceEnabled: true });
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    fireEvent.click(screen.getByRole('button', { name: 'Employment' }));
    const label = "Is your employer's address also your usual place of work?";
    expect(await screen.findByText(label)).toBeInTheDocument();
    expect(screen.getByText('Main Workplace Postcode')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: `Remove ${label}` })).not.toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: `Move ${label} to another section` })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: `Edit ${label}` }));
    expect(screen.queryByText(/These verification choices are fixed/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Answers applicants choose from' }));
    expect(screen.getByText(/These verification choices are fixed/)).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: `${label}: answer 1` })).not.toBeInTheDocument();
  });

  it('opens on the standard form with nothing to publish', async () => {
    renderBuilder();
    expect(await screen.findByText(/Showing the standard form/)).toBeInTheDocument();
    const nav = screen.getByRole('navigation', { name: 'Form sections' });
    for (const name of ['Form heading', 'Personal Details', 'Employment', 'Residency']) {
      expect(within(nav).getByRole('button', { name: new RegExp(`^${name}`) })).toBeInTheDocument();
    }
    expect(screen.getByRole('button', { name: /Publish layout/ })).toBeDisabled();
  });

  it('never lets the questions that identify the applicant be removed or hidden', async () => {
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    expect(screen.queryByRole('button', { name: 'Remove First Name' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Remove Work Email Address' })).not.toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: 'Show this section to applicants' })).toBeDisabled();
    const firstName = screen.getByText('First Name').closest('div.rounded-xl') as HTMLElement;
    expect(within(firstName).getByRole('checkbox', { name: 'Mandatory' })).toBeDisabled();
    expect(within(firstName).getByRole('checkbox', { name: 'Mandatory' })).toBeChecked();
  });

  it('protects screening questions while keeping residential postcode optional', async () => {
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    const nav = screen.getByRole('navigation', { name: 'Form sections' });
    fireEvent.click(within(nav).getByRole('button', { name: 'Employment' }));
    for (const label of ['Your Employment Status:', 'Employer Postcode',
      'Could you confirm whether you expect to spend at least 50% of your working hours in England?']) {
      expect(screen.queryByRole('button', { name: `Remove ${label}` })).not.toBeInTheDocument();
    }
    expect(screen.getByRole('checkbox', { name: 'Show this section to applicants' })).toBeDisabled();
    fireEvent.click(within(nav).getByRole('button', { name: 'Residency' }));
    expect(screen.queryByRole('button', { name: 'Remove Residential Postcode / Postal Code' })).not.toBeInTheDocument();
    const postcode = screen.getByText('Residential Postcode / Postal Code').closest('div.rounded-xl') as HTMLElement;
    expect(within(postcode).getByRole('checkbox', { name: 'Mandatory' })).not.toBeChecked();
    expect(within(postcode).getByRole('checkbox', { name: 'Mandatory' })).toBeEnabled();
    expect(screen.getByRole('checkbox', { name: 'Show this section to applicants' })).toBeDisabled();
  });

  it('shows no Remove control for the requested questions but allows removing the heading', async () => {
    const layout = defaultLayout();
    layout.sections.find(section => section.slug === 'residency')!.items.unshift({
      key: 'cf_residential_address_line', builtin: false, hidden: false,
      type: 'heading', label: 'Residential Address Line',
    });
    fetchEligibilityLayout.mockResolvedValue({ layout, version: 8 });
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    const nav = screen.getByRole('navigation', { name: 'Form sections' });
    fireEvent.click(within(nav).getByRole('button', { name: 'Employment' }));
    for (const label of ['Employer', 'Employer Street Address', 'Employer Address Line 2',
      'Employer Town/City', 'Employer County', 'Start Date with Employer']) {
      expect(screen.queryByRole('button', { name: `Remove ${label}` })).not.toBeInTheDocument();
    }
    fireEvent.click(within(nav).getByRole('button', { name: 'Residency' }));
    for (const label of ['Are you a UK/EEA National?', 'Please state your nationality',
      'Residential Street Address', 'Residential Address Line 2', 'Residential Town/City',
      'Residential County', 'When was it completed?', 'Please provide expected leaving date']) {
      expect(screen.queryByRole('button', { name: `Remove ${label}` })).not.toBeInTheDocument();
    }
    expect(screen.queryByRole('button', { name: /Remove Have you attended any other government-funded/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Remove Residential Address Line' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Remove Are you in full-time education or training prior to enrolment? (PEI1)' })).not.toBeInTheDocument();
  });

  it('opens an old published layout without restoring Programme Suitability', async () => {
    const layout = defaultLayout();
    const personal = layout.sections[0];
    const programme = personal.items.find(item => item.key === 'programme')!;
    personal.items = personal.items.filter(item => item !== programme);
    layout.sections.push({ slug: 'programme', title: 'Programme Suitability', builtin: true, hidden: false,
      items: [{ ...programme, options: ['Data Analyst Level 4'] },
        { key: 'notPreviouslyCompletedProgramme', builtin: true, hidden: false }] });
    const before = JSON.stringify(layout);
    fetchEligibilityLayout.mockResolvedValue({ layout, version: 8 });
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    const nav = screen.getByRole('navigation', { name: 'Form sections' });
    expect(within(nav).queryByRole('button', { name: /Programme Suitability/ })).not.toBeInTheDocument();
    expect(screen.getByText('Choose Your Applying Programme')).toBeInTheDocument();
    expect(screen.queryByText(/not previously completed this programme/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Edit Choose Your Applying Programme' }));
    fireEvent.click(screen.getByRole('button', { name: 'Answers applicants choose from' }));
    expect(screen.getByRole('textbox', { name: 'Choose Your Applying Programme: answer 1' })).toHaveValue('Data Analyst Level 4');
    expect(JSON.stringify(layout)).toBe(before);
  });

  it('edits a built-in answer list and publishes it', async () => {
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    fireEvent.click(screen.getByRole('button', { name: 'Personal Details' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Edit Choose Your Applying Programme' }));
    expect(screen.queryByRole('textbox', { name: 'Choose Your Applying Programme: answer 2' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Answers applicants choose from' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Choose Your Applying Programme: answer 2' }), { target: { value: 'Data Analyst Level 4' } });
    fireEvent.click(screen.getByRole('button', { name: /Remove “Project Controls Professional Level 6”/ }));
    expect(screen.getByText('Answers edited')).toBeInTheDocument();

    await publish();
    expect(publishEligibilityLayout.mock.calls[0][1]).toBeNull();
    expect(item(publishedLayout(), 'programme').options).toEqual([
      'Marketing Executive Level 4', 'Data Analyst Level 4', 'Associate Project Manager Level 4',
    ]);
    expect(await screen.findByText(/Published version 1/)).toBeInTheDocument();
  });

  it('opens wording and answer choices with one pencil for a built-in question', async () => {
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    fireEvent.click(screen.getByRole('button', { name: 'Residency' }));
    const edit = screen.getByRole('button', { name: 'Edit Please state your nationality' });
    expect(edit).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(edit);
    expect(edit).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('textbox', { name: 'Question' })).toHaveValue('Please state your nationality');
    const answers = screen.getByRole('button', { name: 'Answers applicants choose from' });
    expect(answers).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('textbox', { name: 'Please state your nationality: answer 1' })).not.toBeInTheDocument();
    fireEvent.click(answers);
    expect(answers).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('textbox', { name: 'Please state your nationality: answer 1' })).toBeInTheDocument();
    fireEvent.click(answers);
    expect(screen.queryByRole('textbox', { name: 'Please state your nationality: answer 1' })).not.toBeInTheDocument();
    fireEvent.click(answers);
    fireEvent.click(edit);
    fireEvent.click(edit);
    expect(screen.getByRole('button', { name: 'Answers applicants choose from' })).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('button', { name: /Edit answers of Please state your nationality/ })).not.toBeInTheDocument();
  });

  it('keeps custom dropdown answers collapsed until selected', async () => {
    const layout = defaultLayout();
    layout.sections[2].items.push({ key: 'cf_choice', builtin: false, hidden: false, label: 'Pick a choice', type: 'dropdown', options: ['A', 'B'] });
    fetchEligibilityLayout.mockResolvedValue({ layout, version: 8 });
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    fireEvent.click(screen.getByRole('button', { name: 'Residency' }));
    fireEvent.click(screen.getByRole('button', { name: 'Edit Pick a choice' }));
    const editor = screen.getByRole('group', { name: 'Edit Pick a choice' });
    const answers = within(editor).getByRole('button', { name: 'Answers applicants choose from' });
    expect(answers).toHaveAttribute('aria-expanded', 'false');
    expect(within(editor).queryByRole('textbox', { name: 'Dropdown: answer 1' })).not.toBeInTheDocument();
    fireEvent.click(answers);
    expect(within(editor).getByRole('textbox', { name: 'Dropdown: answer 1' })).toHaveValue('A');
  });

  it('expands a legacy address slot with its edited label and mandatory core parts', async () => {
    const layout = defaultLayout();
    const employment = layout.sections.find(section => section.slug === 'employment')!;
    const addressKeys = ['employerAddressLine1', 'employerAddressLine2', 'employerTownCity', 'employerCounty'];
    const position = employment.items.findIndex(item => item.key === addressKeys[0]);
    employment.items = employment.items.filter(item => !addressKeys.includes(item.key));
    employment.items.splice(position, 0, { key: 'employerAddress', builtin: true, hidden: false, required: false });
    layout.texts = { 'employerAddress.label': 'Company location' };
    fetchEligibilityLayout.mockResolvedValue({ layout, version: 9 });
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    fireEvent.click(screen.getByRole('button', { name: 'Employment' }));
    const firstLine = (await screen.findByText('Company location')).closest('div.rounded-xl') as HTMLElement;
    expect(within(firstLine).getByRole('checkbox', { name: 'Mandatory' })).toBeChecked();
    expect(within(firstLine).getByRole('checkbox', { name: 'Mandatory' })).toBeDisabled();
    expect(screen.getByText('Employer Town/City')).toBeInTheDocument();
    expect(screen.getByText('Employer Address Line 2')).toBeInTheDocument();
    expect(screen.queryByText('Employer Full Address')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Edit Company location' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Question' }), { target: { value: 'Company address line' } });
    await publish();
    expect(publishedLayout().texts?.['employerAddressLine1.label']).toBe('Company address line');
    expect(item(publishedLayout(), 'employerTownCity').hidden).toBe(false);
  });

  it('edits the wording of a built-in question', async () => {
    const user = userEvent.setup();
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    await user.click(screen.getByRole('button', { name: 'Edit Surname' }));
    const box = screen.getByRole('textbox', { name: 'Question' });
    await user.clear(box);
    await user.type(box, 'Family name');
    await publish();
    expect(publishedLayout().texts).toEqual({ 'surname.label': 'Family name' });
  });

  it('publishes blank help text to hide it and can reset it to the standard wording', async () => {
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    fireEvent.click(screen.getByRole('button', { name: 'Edit Work Email Address' }));
    const help = screen.getByRole('textbox', { name: 'Help text' });
    expect(help).toHaveValue('Please enter your email address within your organisation domain');
    fireEvent.change(help, { target: { value: '' } });
    expect(help).not.toHaveAttribute('aria-invalid', 'true');
    expect(screen.queryByText(/Empty wording falls back/)).not.toBeInTheDocument();
    await publish();
    expect(resolveLayout(publishedLayout()).texts).toEqual({ 'workEmail.hint': '' });
    if (!screen.queryByRole('textbox', { name: 'Help text' })) {
      fireEvent.click(screen.getByRole('button', { name: 'Edit Work Email Address' }));
    }
    fireEvent.click(screen.getByRole('button', { name: 'Reset to standard wording' }));
    expect(screen.getByRole('textbox', { name: 'Help text' })).toHaveValue('Please enter your email address within your organisation domain');
  });

  it('adds a question asked only for one answer to another', async () => {
    const user = userEvent.setup();
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    await user.click(screen.getByRole('button', { name: 'Residency' }));
    await user.click(screen.getByRole('button', { name: /Add question/ }));
    const editor = screen.getByRole('group', { name: 'New question' });
    await user.type(within(editor).getByRole('textbox', { name: 'Question' }), 'Which visa do you hold?');
    const helpText = 'Enter the visa name.\nUse the wording on your visa.';
    const help = within(editor).getByRole('textbox', { name: 'Help text (optional)' });
    expect(help).toHaveAccessibleDescription('Applicants see these instructions below the question.');
    fireEvent.change(help, { target: { value: helpText } });
    expect(help).toHaveValue(helpText);
    await user.click(within(editor).getByRole('checkbox', { name: /Mandatory/ }));
    await user.click(within(editor).getByRole('checkbox', { name: /Only ask this question/ }));
    await user.click(within(editor).getByRole('button', { name: 'Choose source question for rule 1' }));
    await user.click(within(editor).getByRole('button', { name: 'Are you a UK/EEA National?' }));
    await user.selectOptions(within(editor).getByRole('combobox', { name: 'Answer for rule 1' }), 'No');
    await user.click(within(editor).getByRole('button', { name: 'Save' }));

    expect(screen.queryByText('New — answer stored in JSONB')).not.toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'Asked when “Are you a UK/EEA National?” is No' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Publish layout/ }));
    expect(within(await screen.findByRole('dialog')).getByRole('heading', { name: 'Publish the eligibility form?' })).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /^Publish$/ }));
    await waitFor(() => expect(success).toHaveBeenCalled());
    const added = sectionItems(publishedLayout(), 'residency').at(-1)!;
    expect(added).toMatchObject({
      builtin: false, label: 'Which visa do you hold?', type: 'text', required: true,
      helpText,
      condition: { mode: 'all', rules: [{ field: 'livesInUk', operator: 'is', value: 'No' }] },
    });
  });

  it('removes a question and restores it', async () => {
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    fireEvent.click(screen.getByRole('button', { name: 'Residency' }));
    fireEvent.click(screen.getByRole('button', { name: /Remove How many full years have you lived in the UK/ }));
    expect(screen.queryByRole('button', { name: /Remove How many full years have you lived in the UK/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Removed from this section \(1\)/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Restore' }));
    expect(screen.getByRole('button', { name: /Remove How many full years have you lived in the UK/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Publish layout/ })).toBeDisabled();
  });

  it('publishes a required choice question with an eligibility rule', async () => {
    const user = userEvent.setup();
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    await user.click(screen.getByRole('button', { name: 'Residency' }));
    await user.click(screen.getByRole('button', { name: /Add question/ }));
    const editor = screen.getByRole('group', { name: 'New question' });
    await user.type(within(editor).getByRole('textbox', { name: 'Question' }), 'Can you attend?');
    await user.selectOptions(within(editor).getByRole('combobox', { name: 'Field type' }), 'yesno');
    await user.click(within(editor).getByRole('checkbox', { name: 'Use this question to determine eligibility' }));
    expect(within(editor).getByRole('checkbox', { name: /Mandatory/ })).toBeChecked();
    expect(within(editor).getByRole('checkbox', { name: /Mandatory/ })).toBeDisabled();
    await user.click(within(editor).getByRole('checkbox', { name: 'Yes passes' }));
    await user.click(within(editor).getByRole('button', { name: 'Save' }));
    expect(screen.getByText('Eligibility rule — Yes pass')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Remove Can you attend?' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Publish layout/ }));
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: /^Publish$/ }));
    await waitFor(() => expect(success).toHaveBeenCalled());
    expect(sectionItems(publishedLayout(), 'residency').at(-1)).toMatchObject({
      label: 'Can you attend?', type: 'yesno', required: true,
      screeningRule: { eligibleAnswers: ['Yes'] },
    });
  });

  it('edits Yes and No wording while keeping the screening answer values', async () => {
    const user = userEvent.setup();
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    await user.click(screen.getByRole('button', { name: 'Residency' }));
    await user.click(screen.getByRole('button', { name: /Add question/ }));
    const editor = screen.getByRole('group', { name: 'New question' });
    await user.type(within(editor).getByRole('textbox', { name: 'Question' }), 'Will you complete it?');
    await user.selectOptions(within(editor).getByRole('combobox', { name: 'Field type' }), 'yesno');
    await user.clear(within(editor).getByRole('textbox', { name: 'Yes label' }));
    await user.type(within(editor).getByRole('textbox', { name: 'Yes label' }), 'Yes, I will complete it');
    await user.click(within(editor).getByRole('checkbox', { name: 'Use this question to determine eligibility' }));
    await user.click(within(editor).getByRole('checkbox', { name: 'Yes, I will complete it passes' }));
    await user.click(within(editor).getByRole('button', { name: 'Save' }));
    fireEvent.click(screen.getByRole('button', { name: /Publish layout/ }));
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: /^Publish$/ }));
    await waitFor(() => expect(success).toHaveBeenCalled());
    expect(sectionItems(publishedLayout(), 'residency').at(-1)).toMatchObject({
      optionLabels: { Yes: 'Yes, I will complete it', No: 'No' },
      screeningRule: { eligibleAnswers: ['Yes'] },
    });
  });

  it('warns before removing a question others depend on', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    const layout = defaultLayout();
    layout.sections.find(section => section.slug === 'residency')!.items.push({
      key: 'new_followup', builtin: false, hidden: false, label: 'What course are you taking?',
      type: 'text', condition: { field: 'yearsInUk', values: ['3'] },
    });
    fetchEligibilityLayout.mockResolvedValue({ layout, version: 9 });
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    fireEvent.click(screen.getByRole('button', { name: 'Residency' }));
    fireEvent.click(await screen.findByRole('button', { name: /Remove How many full years have you lived in the UK/ }));
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('1 question only asked for an answer to this question will stop being asked'));
    expect(screen.getByRole('button', { name: /Remove How many full years have you lived in the UK/ })).toBeInTheDocument();
  });

  it('will not publish a form with a problem', async () => {
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    fireEvent.change(screen.getByRole('textbox', { name: 'Section name' }), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: /Publish layout/ }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Every section needs a name.')).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: /^Publish$/ })).toBeDisabled();
    expect(publishEligibilityLayout).not.toHaveBeenCalled();
  });

  it('reports a refused publish and keeps the changes', async () => {
    publishEligibilityLayout.mockRejectedValueOnce(new Error('Someone else has published the eligibility form since you opened it.'));
    renderBuilder();
    await screen.findByRole('textbox', { name: 'Section name' });
    fireEvent.change(screen.getByRole('textbox', { name: 'Section name' }), { target: { value: 'Personal information' } });
    fireEvent.click(screen.getByRole('button', { name: /Publish layout/ }));
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: /^Publish$/ }));
    await waitFor(() => expect(error).toHaveBeenCalledWith('Could not publish the eligibility form', expect.stringContaining('Someone else')));
    expect(screen.getByText('You have unpublished changes.')).toBeInTheDocument();
  });
});
