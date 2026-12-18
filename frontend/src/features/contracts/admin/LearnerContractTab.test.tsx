import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, expect, it, vi } from 'vitest';
import { LearnerContractTab } from './LearnerContractTab';

const mocks = vi.hoisted(() => ({ pdf: vi.fn(), request: vi.fn() }));
vi.mock('../httpClient', () => ({ contractPdf: mocks.pdf, contractRequest: mocks.request, uploadExternalContract: vi.fn() }));
vi.mock('@/api/contractOnboarding', () => ({ fetchContractOnboarding: async () => ({ state: 'awaiting_provider_signature', required: false }) }));
vi.mock('./AssessmentOverrideControl', () => ({ AssessmentOverrideControl: () => null }));
vi.mock('./ContractPdfCanvasPreview', () => ({ ContractPdfCanvasPreview: ({ url }: { url: string }) => <p>{url}</p> }));

beforeEach(() => {
  mocks.pdf.mockReset(); mocks.request.mockReset();
  mocks.pdf.mockResolvedValue({ url: 'blob:employer-signed', sha256: 'hash', issueId: 'issue-1', termsVersion: 'v1' });
  mocks.request.mockImplementation(async (path: string) => path.includes('/documents/')
    ? { documents: [{ kind: 'employer', issueId: 'issue-1', issuedAt: '2026-12-17T12:00:00Z', current: true }] }
    : path.includes('/external-documents/') ? { documents: [] } : { results: [{ id: 'contract-1', status: 'awaiting_provider_signature' }] });
});

it('reuses the immutable employer-signed PDF and keeps the viewer mounted between previews', async () => {
  const { container } = render(<MemoryRouter><LearnerContractTab learnerId="1631" /></MemoryRouter>);
  const preview = await screen.findByRole('button', { name: 'Preview' });
  fireEvent.click(preview);
  expect(await screen.findByRole('dialog', { name: 'System-generated contract preview' })).toBeVisible();
  expect(mocks.pdf).toHaveBeenCalledWith('/admin/contract-1/pdf/?kind=employer&issueId=issue-1');
  fireEvent.click(screen.getByRole('button', { name: 'Close' }));
  expect(container.querySelector('[role="dialog"]')).not.toBeVisible();
  fireEvent.click(preview);
  await waitFor(() => expect(screen.getByRole('dialog', { name: 'System-generated contract preview' })).toBeVisible());
  expect(mocks.pdf).toHaveBeenCalledTimes(1);
});
