import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { POLICY_DOCS_KBC } from '@/mocks/enrolment-console';

const pdfMock = vi.hoisted(() => {
  const renderPage = vi.fn(() => ({ promise: Promise.resolve(), cancel: vi.fn() }));
  const getPage = vi.fn(async () => ({
    getViewport: ({ scale }: { scale: number }) => ({ width: 600 * scale, height: 800 * scale }),
    render: renderPage,
  }));
  const destroy = vi.fn();
  const getDocument = vi.fn(() => ({ promise: Promise.resolve({ numPages: 2, getPage, destroy }), destroy }));
  return { getDocument, getPage, renderPage, destroy };
});
vi.mock('pdfjs-dist', () => ({ getDocument: pdfMock.getDocument, GlobalWorkerOptions: { workerSrc: '' } }));

import { PolicyPdfPreview } from '../steps/PolicyPdfPreview';
import StandalonePolicyPdfPage from '@/pages/learner/policy-documents/StandalonePolicyPdfPage';

const pdfResponse = () => ({ ok: true, status: 200, headers: { get: () => 'application/pdf' },
  arrayBuffer: async () => new TextEncoder().encode('%PDF-1.7\nsynthetic').buffer });

beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(600);
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({} as CanvasRenderingContext2D);
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} });
  pdfMock.getDocument.mockClear(); pdfMock.getPage.mockClear(); pdfMock.renderPage.mockClear();
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe('authenticated policy PDF preview', () => {
  it('loads validated same-origin bytes and renders actual PDF pages with pagination', async () => {
    const fetchPdf = vi.fn(async () => pdfResponse());
    vi.stubGlobal('fetch', fetchPdf);
    const close = vi.fn();
    render(<MemoryRouter><PolicyPdfPreview policy={POLICY_DOCS_KBC[0]} onClose={close} /></MemoryRouter>);
    await waitFor(() => expect(screen.getByLabelText(`${POLICY_DOCS_KBC[0].label} page 1`)).toHaveStyle({ display: 'block' }));
    expect(fetchPdf).toHaveBeenCalledWith(POLICY_DOCS_KBC[0].url, expect.objectContaining({ credentials: 'same-origin' }));
    expect(screen.getByText('Page 1 of 2')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open in new tab' })).toHaveAttribute(
      'href', `/learner/policy-documents/${POLICY_DOCS_KBC[0].id}/view`);
    expect(screen.getByRole('link', { name: 'Open in new tab' })).toHaveAttribute('target', '_blank');
    fireEvent.click(screen.getByRole('button', { name: 'Next page' }));
    await waitFor(() => expect(screen.getByText('Page 2 of 2')).toBeInTheDocument());
    expect(pdfMock.getPage).toHaveBeenCalledWith(2);
    expect(screen.getByRole('link', { name: 'Download PDF' })).toHaveAttribute('href', `${POLICY_DOCS_KBC[0].url}?download=1`);
    fireEvent.click(screen.getByRole('button', { name: 'Close preview' }));
    expect(close).toHaveBeenCalledOnce();
  });

  it('shows an error for HTML instead of a blank viewer, then retries', async () => {
    const fetchPdf = vi.fn()
      .mockResolvedValueOnce({ ok: true, status: 200, headers: { get: () => 'text/html' }, arrayBuffer: async () => new ArrayBuffer(0) })
      .mockResolvedValueOnce(pdfResponse());
    vi.stubGlobal('fetch', fetchPdf);
    render(<MemoryRouter><PolicyPdfPreview policy={POLICY_DOCS_KBC[1]} onClose={() => {}} /></MemoryRouter>);
    expect(await screen.findByRole('alert')).toHaveTextContent('returned a page instead of a PDF');
    expect(screen.getByRole('button', { name: 'Retry preview' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Retry preview' }));
    await waitFor(() => expect(screen.getByLabelText(`${POLICY_DOCS_KBC[1].label} page 1`)).toHaveStyle({ display: 'block' }));
    expect(fetchPdf).toHaveBeenCalledTimes(2);
  });

  it('renders a direct standalone route with only the document viewer and its controls', async () => {
    const policy = POLICY_DOCS_KBC[2];
    const fetchPdf = vi.fn(async () => pdfResponse());
    vi.stubGlobal('fetch', fetchPdf);
    render(<MemoryRouter initialEntries={[`/learner/policy-documents/${policy.id}/view`]}><Routes>
      <Route path="/learner/policy-documents/:policyId/view" element={<StandalonePolicyPdfPage />} />
    </Routes></MemoryRouter>);
    expect(screen.getByRole('main', { name: `${policy.label} PDF viewer` })).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.queryByRole('navigation')).not.toBeInTheDocument();
    expect(screen.queryByText('Enrolment Corner')).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText(`${policy.label} page 1`)).toHaveStyle({ display: 'block' }));
    expect(fetchPdf).toHaveBeenCalledWith(policy.url, expect.objectContaining({ credentials: 'same-origin' }));
    expect(screen.getByText('Page 1 of 2')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Zoom in' }));
    await waitFor(() => expect(screen.getByText('125%')).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: 'Next page' }));
    await waitFor(() => expect(screen.getByText('Page 2 of 2')).toBeInTheDocument());
    expect(screen.getByRole('link', { name: 'Download PDF' })).toHaveAttribute('href', `${policy.url}?download=1`);
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
  });

  it('rejects an unknown standalone document without requesting a PDF', () => {
    const fetchPdf = vi.fn();
    vi.stubGlobal('fetch', fetchPdf);
    render(<MemoryRouter initialEntries={['/learner/policy-documents/unknown/view']}><Routes>
      <Route path="/learner/policy-documents/:policyId/view" element={<StandalonePolicyPdfPage />} />
    </Routes></MemoryRouter>);
    expect(screen.getByRole('alert')).toHaveTextContent('Policy document not found');
    expect(fetchPdf).not.toHaveBeenCalled();
  });
});
