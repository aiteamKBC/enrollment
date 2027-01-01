/**
 * CV/Job Description — redesigned step: uploads go to storage, the "field"
 * questions follow the learner's programme, and follow-up fields appear only
 * when they apply.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { CvJobForm, WizardDraft } from '../../types';
import { WIZARD_STEPS } from '../../types';
import { missingForStep } from '../validation';
import { defaultLayout, resolveLayout } from '../layout/resolve';
import { programmeField } from '../steps/cvJobText';
import { clearAllCachedResources } from '@/api/cachedRequest';
import type { CvNameCheck } from '@/api/cvJobDocuments';

const api = vi.hoisted(() => ({
  fetchCvDocuments: vi.fn(),
  uploadCvDocument: vi.fn(),
  deleteCvDocument: vi.fn(),
  getCvDocumentUrl: vi.fn(),
  checkGcseDocument: vi.fn(),
  confirmGcseDocumentName: vi.fn(),
}));
vi.mock('@/api/cvJobDocuments', () => api);
const wizard = vi.hoisted(() => ({
  cvJob: {} as CvJobForm, programme: 'Marketing Executive Level 4', setSection: vi.fn(), syncCvQualifications: vi.fn(),
  confirmCvName: vi.fn(), cvNameChecks: {} as Record<string, CvNameCheck>,
}));
vi.mock("../WizardContext.helpers", () => ({
  useWizard: () => ({
    userId: '41',
    isCommercial: false,
    board: { programme: { name: wizard.programme } },
    draft: { cvJob: wizard.cvJob },
    setSection: wizard.setSection,
    syncCvQualifications: wizard.syncCvQualifications,
    confirmCvName: wizard.confirmCvName,
    cvNameChecks: wizard.cvNameChecks,
  }),
}));
vi.mock("@/hooks/useToast.helpers", () => ({ useToast: () => ({ success: vi.fn(), error: vi.fn() }) }));

import CvJob from '../steps/CvJob';

const COMPLETE: CvJobForm = {
  programmeUnderstanding: 'I understand the programme outcomes.',
  careerProgression: 'I want to progress into management.',
  jobRoleRelevance: 'My role includes planning campaigns.',
  pmQualifications: '', experienceText: 'N/A', functionalSkillsEnrol: 'No, I would prefer to opt out',
  highestQualification: 'BA (Hons)', highestQualificationField: 'Business', hasFieldQualification: false,
  highestFieldQualification: '', gcseEnglish: true, gcseMaths: false,
};
const CV_STEP = WIZARD_STEPS.findIndex((s) => s.slug === 'cv-job');
const missing = (cvJob: Partial<CvJobForm>) => missingForStep(CV_STEP, { cvJob: { ...COMPLETE, ...cvJob } } as WizardDraft);

beforeEach(() => {
  clearAllCachedResources();
  vi.clearAllMocks();
  wizard.cvJob = COMPLETE;
  wizard.programme = 'Marketing Executive Level 4';
  wizard.cvNameChecks = {};
  wizard.confirmCvName.mockResolvedValue(undefined);
  api.fetchCvDocuments.mockResolvedValue([]);
});

describe('CV/Job Description step', () => {
  it('shows the CV warning, exposes the names only for a review, and confirms the exact check', async () => {
    api.fetchCvDocuments.mockResolvedValue([{ id: 'cv-file', docKind: 'cv', filename: 'cv.pdf', cvNameUnconfirmed: true }]);
    const { rerender } = render(<CvJob />);
    expect(await screen.findByText('Name couldn’t be confirmed.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Confirm' })).not.toBeInTheDocument();
    wizard.cvNameChecks = { 'cv-file': {
      documentId: 'cv-file', cvNameUnconfirmed: true,
      cvNameReview: { detectedName: 'Jamie Example', learnerName: 'Jamie Synthetic', reviewId: 'check-1' },
    } };
    rerender(<CvJob />);
    expect(screen.getByText('Jamie Example')).toBeInTheDocument();
    expect(screen.getByText('Jamie Synthetic')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Confirm' }));
    expect(wizard.confirmCvName).toHaveBeenCalledWith('cv-file', 'check-1');

    wizard.cvNameChecks = { 'cv-file': { documentId: 'cv-file', cvNameUnconfirmed: false } };
    rerender(<CvJob />);
    expect(screen.queryByText('Name couldn’t be confirmed.')).not.toBeInTheDocument();
  });

  it('projects historical ILR layout questions into one current CV section', () => {
    const historical = defaultLayout();
    const ilr = historical.steps.find((step) => step.slug === 'ilr')!;
    ilr.items.push({ key: 'xilr.programmeUnderstanding', builtin: true, hidden: false });
    ilr.items.push({ key: 'xilr.careerProgression', builtin: true, hidden: false });
    const cv = historical.steps.find((step) => step.slug === 'cv-job')!;
    cv.items.push({ key: 'cf_understanding_of_the_programme', builtin: false, hidden: false,
      label: 'What is your understanding of the programme you are applying for?', type: 'text' });
    historical.texts = { 'xilr.programmeUnderstanding.label': 'Edited historic wording' };
    const current = resolveLayout(historical);
    expect(current.steps.find((step) => step.slug === 'ilr')!.items.some((item) =>
      item.key === 'xilr.programmeUnderstanding')).toBe(false);
    expect(current.steps.find((step) => step.slug === 'cv-job')!.items.filter((item) =>
      item.key === 'cv.programmeUnderstanding')).toHaveLength(1);
    expect(current.steps.find((step) => step.slug === 'cv-job')!.items.some((item) =>
      item.key === 'cf_understanding_of_the_programme')).toBe(false);
    expect(current.texts?.['cv.programmeUnderstanding.label']).toBe('Edited historic wording');
  });
  it('uploads the CV to storage for this learner instead of keeping its name', async () => {
    const saved = { id: 'd1', docKind: 'cv', filename: 'cv.pdf', contentType: 'application/pdf', sizeBytes: 4, uploadedAt: null };
    api.uploadCvDocument.mockResolvedValue(saved);
    render(<CvJob />);
    await waitFor(() => expect(api.fetchCvDocuments).toHaveBeenCalledWith('apprenticeship', '41'));

    const file = new File(['%PDF'], 'cv.pdf', { type: 'application/pdf' });
    await userEvent.upload(screen.getByLabelText(/Please upload an up to date CV/), file);
    await waitFor(() => expect(wizard.syncCvQualifications).toHaveBeenCalledWith('d1'));

    expect(api.uploadCvDocument).toHaveBeenCalledWith('apprenticeship', '41', 'cv', file);
    expect(await screen.findByRole('button', { name: 'cv.pdf' })).toBeInTheDocument();
    expect(wizard.setSection).not.toHaveBeenCalled();
  });

  it('words the field questions for the learner’s programme', () => {
    render(<CvJob />);
    expect(screen.getByRole('group', { name: 'Do you have any marketing qualifications?' })).toBeInTheDocument();

    expect(programmeField('Project Controls Professional Level 6')).toBe('project controls');
    expect(programmeField('Associate Project Manager Level 4')).toBe('project management');
    expect(programmeField('OTHM LEVEL 7 DIPLOMA IN PROJECT MANAGEMENT - Al Fanar')).toBe('project management');
    expect(programmeField('Marketing Manager Level 6')).toBe('marketing');
    expect(programmeField('')).toBeNull();
  });

  it('uses neutral wording for any other programme', () => {
    wizard.programme = 'Test LMS Curriculum';
    render(<CvJob />);
    expect(screen.getByRole('group', { name: 'Do you have any qualifications in the field of your programme?' })).toBeInTheDocument();
  });

  it('asks for the field qualification and transcript only on Yes, and clears the answer on No', async () => {
    render(<CvJob />);
    expect(screen.queryByText('Please specify your highest qualification in the field of marketing')).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/transcript of this degree/)).not.toBeInTheDocument();

    wizard.cvJob = { ...COMPLETE, hasFieldQualification: true, highestFieldQualification: 'CIM Level 4' };
    const { unmount } = render(<CvJob />);
    expect(screen.getByText('Please specify your highest qualification in the field of marketing')).toBeInTheDocument();
    expect(screen.getByLabelText(/transcript of this degree/)).toBeInTheDocument();

    const group = screen.getAllByRole('group', { name: 'Do you have any marketing qualifications?' }).at(-1)!;
    await userEvent.click(within(group).getByRole('radio', { name: 'No' }));
    expect(wizard.setSection).toHaveBeenLastCalledWith('cvJob', expect.objectContaining({
      hasFieldQualification: false, highestFieldQualification: '',
    }));
    unmount();
  });

  it('offers GCSE evidence uploads only for a GCSE the learner has', () => {
    render(<CvJob />);
    expect(screen.getByText(/A PLR qualification alone does not replace the required upload/)).toBeInTheDocument();
    expect(screen.queryByText(/we will update your selection to "No"/)).not.toBeInTheDocument();
    expect(screen.getByLabelText('Please upload your English GCSE evidence:')).toBeInTheDocument();
    expect(screen.queryByLabelText('Please upload your Maths GCSE evidence:')).not.toBeInTheDocument();
  });

  it('keeps an uploaded file visible even if the answer is changed to No', async () => {
    api.fetchCvDocuments.mockResolvedValue([
      { id: 'm1', docKind: 'gcse-maths', filename: 'maths.png', contentType: 'image/png', sizeBytes: 4, uploadedAt: null },
    ]);
    render(<CvJob />);
    expect(await screen.findByRole('button', { name: 'maths.png' })).toBeInTheDocument();
  });

  it('reserves the certificates choice for two qualifying GCSE results', () => {
    render(<CvJob />);
    const select = screen.getAllByRole('combobox').at(-1)!;
    expect(within(select).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Select…',
      'Yes, I would like to enrol in the funded English and Maths Functional Skills courses',
      'I would like to enrol in Maths functional skills course only',
      'I would like to enrol in English functional skills course only',
      'No, I would prefer to opt out',
    ]);
  });

  it('uploads and checks both GCSE subjects concurrently and sets Functional Skills when both pass', async () => {
    wizard.cvJob = { ...COMPLETE, gcseMaths: true };
    const english = {
      id: 'english', docKind: 'gcse-english', filename: 'results.pdf',
      gcseResults: { 'gcse-english': { status: 'accepted', grade: '5', level: 2 } },
    };
    const maths = {
      id: 'maths', docKind: 'gcse-maths', filename: 'results.pdf',
      gcseResults: { 'gcse-maths': { status: 'accepted', grade: 'C', level: 2 } },
    };
    let finishEnglish!: (doc: typeof english) => void;
    let finishMaths!: (doc: typeof maths) => void;
    api.uploadCvDocument
      .mockImplementationOnce(() => new Promise<typeof english>((resolve) => { finishEnglish = resolve; }))
      .mockImplementationOnce(() => new Promise<typeof maths>((resolve) => { finishMaths = resolve; }));
    render(<CvJob />);
    const englishInput = screen.getByLabelText('Please upload your English GCSE evidence:');
    const mathsInput = screen.getByLabelText('Please upload your Maths GCSE evidence:');
    const file = new File(['certificate'], 'results.pdf', { type: 'application/pdf' });
    await waitFor(() => expect(englishInput).toBeEnabled());
    await userEvent.upload(englishInput, file);

    expect(screen.getByRole('status')).toHaveTextContent('Checking certificate…');
    expect(screen.queryByText(/upload and save your English GCSE evidence before continuing/i)).not.toBeInTheDocument();
    expect(mathsInput).toBeEnabled();
    await userEvent.upload(mathsInput, file);
    expect(api.uploadCvDocument).toHaveBeenNthCalledWith(1, 'apprenticeship', '41', 'gcse-english', file);
    expect(api.uploadCvDocument).toHaveBeenNthCalledWith(2, 'apprenticeship', '41', 'gcse-maths', file);
    expect(wizard.syncCvQualifications).not.toHaveBeenCalled();
    expect(screen.getAllByText('Checking certificate…')).toHaveLength(2);

    await act(async () => { finishMaths(maths); });
    expect(await screen.findByText('Maths · Level 2')).toBeInTheDocument();
    expect(screen.getAllByText('Checking certificate…')).toHaveLength(1);
    expect(wizard.setSection).not.toHaveBeenCalled();
    await act(async () => { finishEnglish(english); });
    await waitFor(() => expect(wizard.setSection).toHaveBeenCalledWith('cvJob', expect.objectContaining({
      functionalSkillsEnrol: 'I have uploaded my GCSE certificates',
    })));
    expect(screen.getAllByRole('button', { name: 'results.pdf' })).toHaveLength(2);
    expect(screen.getByText('English · Level 2')).toBeInTheDocument();
    expect(screen.getByText('Maths · Level 2')).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: /would you like to enrol in a funded Functional Skills course/ }))
      .toHaveValue('I have uploaded my GCSE certificates');
  });

  it('keeps the Maths evidence when removing English from an older shared upload', async () => {
    wizard.cvJob = { ...COMPLETE, gcseMaths: true };
    const maths = { status: 'reported', grade: '6', level: 2 };
    const shared = {
      id: 'shared', docKind: 'gcse-english', filename: 'results.pdf',
      gcseResults: { 'gcse-english': { status: 'reported', grade: '7', level: 2 }, 'gcse-maths': maths },
    };
    api.fetchCvDocuments.mockResolvedValue([shared]);
    api.deleteCvDocument.mockResolvedValue({ ...shared, docKind: 'gcse-maths', gcseResults: { 'gcse-maths': maths } });
    render(<CvJob />);

    await userEvent.click(await screen.findByRole('button', { name: 'Remove results.pdf from English evidence' }));
    let dialog = screen.getByRole('dialog', { name: 'Remove English GCSE evidence?' });
    expect(within(dialog).getByText('results.pdf')).toBeInTheDocument();
    expect(api.deleteCvDocument).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(api.deleteCvDocument).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Remove results.pdf from Maths evidence' })).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Remove results.pdf from English evidence' }));
    dialog = screen.getByRole('dialog', { name: 'Remove English GCSE evidence?' });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove evidence' }));
    expect(api.deleteCvDocument).toHaveBeenCalledWith('apprenticeship', '41', 'shared', 'gcse-english');
    expect(screen.queryByRole('button', { name: 'Remove results.pdf from English evidence' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Remove results.pdf from Maths evidence' })).toBeInTheDocument();
  });

  it('confirms a CV deletion and leaves the file visible if the request fails', async () => {
    api.fetchCvDocuments.mockResolvedValue([{ id: 'cv-file', docKind: 'cv', filename: 'cv.pdf' }]);
    api.deleteCvDocument.mockRejectedValueOnce(new Error('The folder is unavailable.')).mockResolvedValueOnce(undefined);
    render(<CvJob />);

    await userEvent.click(await screen.findByRole('button', { name: 'Delete cv.pdf' }));
    const dialog = screen.getByRole('dialog', { name: 'Delete document?' });
    expect(api.deleteCvDocument).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete file' }));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('The folder is unavailable.');
    expect(screen.getByRole('button', { name: 'cv.pdf' })).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete file' }));
    expect(api.deleteCvDocument).toHaveBeenLastCalledWith('apprenticeship', '41', 'cv-file', undefined);
    expect(wizard.syncCvQualifications).toHaveBeenLastCalledWith(undefined, true);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'cv.pdf' })).not.toBeInTheDocument();
  });

  it('gives different feedback for a wrong subject and for a certificate below the grade threshold', async () => {
    wizard.cvJob = { ...COMPLETE, gcseMaths: true };
    api.fetchCvDocuments.mockResolvedValue([
      { id: 'wrong', docKind: 'gcse-english', filename: 'wrong.pdf', gcseResults: { 'gcse-english': { status: 'wrong_document' } } },
      { id: 'below', docKind: 'gcse-maths', filename: 'low.pdf', gcseResults: { 'gcse-maths': { status: 'below_grade', grade: '3', level: 1 } } },
    ]);
    render(<CvJob />);
    expect(await screen.findByText('No English GCSE found. Upload your English certificate.')).toBeInTheDocument();
    expect(screen.getByText('Grade 3 is below 4/C. Upload a qualifying result or choose No.')).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: /would you like to enrol in a funded Functional Skills course/ }))
      .toHaveValue('No, I would prefer to opt out');
    expect(wizard.setSection).not.toHaveBeenCalled();
  });

  it('automatically checks a pending existing certificate without a manual step', async () => {
    const oldFile = { id: 'saved', docKind: 'gcse-english', filename: 'certificate.jpg', gcseCheckPending: true };
    api.fetchCvDocuments.mockResolvedValue([oldFile]);
    api.checkGcseDocument.mockResolvedValue({
      ...oldFile, gcseCheckPending: false, gcseResults: { 'gcse-english': { status: 'accepted', grade: '5', level: 2, method: 'ai' } },
    });
    render(<CvJob />);
    expect(await screen.findByText('English · Level 2')).toBeInTheDocument();
    expect(api.checkGcseDocument).toHaveBeenCalledWith('apprenticeship', '41', 'saved');
    expect(api.checkGcseDocument).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('button', { name: /Check with AI|Review GCSE evidence/ })).not.toBeInTheDocument();
    expect(api.uploadCvDocument).not.toHaveBeenCalled();
  });

  it('shows the two grades from one results statement without selecting the final certificate option', async () => {
    wizard.cvJob = { ...COMPLETE, gcseMaths: true };
    api.fetchCvDocuments.mockResolvedValue([{
      id: 'statement', docKind: 'gcse-english', filename: 'statement.jpg', gcseResults: {
        'gcse-english': { status: 'reported', subject: 'English Language', grade: '7', level: 2, method: 'ai' },
        'gcse-maths': { status: 'reported', subject: 'Mathematics', grade: '6', level: 2, method: 'ai' },
      },
    }]);
    render(<CvJob />);
    expect(await screen.findByText('English Language · Grade 7 · Level 2')).toBeInTheDocument();
    expect(screen.getByText('Mathematics · Grade 6 · Level 2')).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: 'I have uploaded my GCSE certificates' })).not.toBeInTheDocument();
    expect(wizard.setSection).not.toHaveBeenCalled();
  });

  it('shows compared names and confirms only the selected subject on an older shared upload', async () => {
    wizard.cvJob = { ...COMPLETE, gcseMaths: true };
    const statement = {
      id: 'name-mismatch', docKind: 'gcse-english', filename: 'results.jpg',
      gcseNameReview: { detectedName: 'Alex Synthetic', learnerName: 'Alex Example' },
      gcseResults: {
        'gcse-english': { status: 'review', reason: 'name_unconfirmed', subject: 'English Language', grade: '4', level: 2 },
        'gcse-maths': { status: 'review', reason: 'name_unconfirmed', subject: 'Mathematics', grade: '6', level: 2 },
      },
    };
    api.fetchCvDocuments.mockResolvedValue([statement]);
    api.confirmGcseDocumentName.mockResolvedValue({
      ...statement,
      gcseResults: {
        ...statement.gcseResults,
        'gcse-english': { status: 'reported', subject: 'English Language', grade: '7', level: 2 },
      },
    });
    render(<CvJob />);
    expect(await screen.findAllByText('Alex Synthetic')).toHaveLength(2);
    expect(screen.getAllByText('Alex Example')).toHaveLength(2);
    await userEvent.click(screen.getAllByRole('button', { name: /^Confirm$/ })[0]);
    await userEvent.selectOptions(screen.getByLabelText('English Language grade'), '7');
    await userEvent.click(screen.getByRole('button', { name: 'Confirm grade' }));
    expect(api.confirmGcseDocumentName).toHaveBeenCalledWith('apprenticeship', '41', 'name-mismatch', {
      'gcse-english': '7',
    });
    expect(await screen.findByText('English Language · Grade 7 · Level 2')).toBeInTheDocument();
    expect(screen.getByText('Alex Synthetic')).toBeInTheDocument();
  });

  it('requires the starred answers, and the field qualification only on Yes', () => {
    expect(missing({})).toEqual([]);
    expect(missing({
      experienceText: '', highestQualification: '', highestQualificationField: '', hasFieldQualification: null,
      gcseEnglish: null, gcseMaths: null, functionalSkillsEnrol: '',
    })).toEqual([
      'Highest-level qualification', 'Field of highest qualification',
      'Qualifications in your programme field', 'GCSE in English', 'GCSE in Maths', 'Functional Skills enrolment',
    ]);
    expect(missing({ hasFieldQualification: true, highestFieldQualification: '' })).toEqual(['Highest qualification in your programme field']);
    expect(missing({ programmeUnderstanding: '', careerProgression: '', jobRoleRelevance: '' })).toEqual([
      'Understanding of the programme', 'Career progression', 'Job role and the programme',
    ]);
  });

  it('renders programme understanding once in CV and saves it in cvJob', async () => {
    render(<CvJob />);
    expect(screen.getAllByText('Programme understanding')).toHaveLength(1);
    fireEvent.change(screen.getByLabelText('What is your understanding of the programme you are applying for?'),
      { target: { value: 'New answer' } });
    expect(wizard.setSection).toHaveBeenCalledWith('cvJob', expect.objectContaining({ programmeUnderstanding: 'New answer' }));
  });

  it('no longer asks the project management question', () => {
    render(<CvJob />);
    expect(screen.queryByText(/project management qualifications\? If yes/)).not.toBeInTheDocument();
    expect(missing({ pmQualifications: '' })).toEqual([]);
  });
});
