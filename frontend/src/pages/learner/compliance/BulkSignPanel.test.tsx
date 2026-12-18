import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { BulkSignPanel } from './BulkSignPanel';

const data = {
  documents: [{ key: 'training-plan' as const, title: 'Training Plan', issueId: 'issue-1', revisionId: 'revision-3', version: 3 }],
  declaration: 'I agree to sign this exact issued version.', manifest: 'signed-token', signatureReady: true,
};

it('lists the exact version and requires fresh unchecked consent', () => {
  const onView = vi.fn(), onDownload = vi.fn(), onConfirm = vi.fn(async () => {});
  render(<BulkSignPanel data={data} busy={false} onView={onView} onDownload={onDownload} onConfirm={onConfirm} />);
  expect(screen.getByText('Version 3')).toBeVisible();
  const consent = screen.getByRole('checkbox', { name: data.declaration });
  expect(consent).not.toBeChecked();
  const button = screen.getByRole('button', { name: 'Confirm & Sign All Documents' });
  expect(button).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'View' }));
  fireEvent.click(screen.getByRole('button', { name: 'Download' }));
  expect(onView).toHaveBeenCalledWith(data.documents[0]);
  expect(onDownload).toHaveBeenCalledWith(data.documents[0]);
  fireEvent.click(consent);
  expect(button).toBeDisabled();
  fireEvent.click(screen.getByRole('checkbox', { name: 'I have reviewed this version' }));
  fireEvent.click(button);
  expect(onConfirm).toHaveBeenCalledTimes(1);
  expect(screen.queryByText(/signature pad|upload signature/i)).not.toBeInTheDocument();
});

it('hides the action when no versions are eligible', () => {
  const { container } = render(<BulkSignPanel data={{ ...data, documents: [] }} busy={false}
    onView={vi.fn()} onDownload={vi.fn()} onConfirm={vi.fn()} />);
  expect(container).toBeEmptyDOMElement();
});

it('requires a separate review confirmation alongside a compliance document', () => {
  const review = { key: 'review-eligibility' as const, title: 'Eligibility Review', issueId: 'issue-2',
    revisionId: null, version: 1, eventKey: 'onboarding:eligibility-review:42' };
  const combined = { ...data, documents: [...data.documents, review] };
  const onView = vi.fn(), onConfirm = vi.fn(async () => {});
  render(<BulkSignPanel data={combined} busy={false} onView={onView} onDownload={vi.fn()} onConfirm={onConfirm} />);
  const button = screen.getByRole('button', { name: 'Confirm & Sign All Documents' });
  fireEvent.click(screen.getAllByRole('button', { name: 'View' })[1]);
  expect(onView).toHaveBeenCalledWith(review);
  fireEvent.click(screen.getByRole('checkbox', { name: data.declaration }));
  fireEvent.click(screen.getAllByRole('checkbox', { name: 'I have reviewed this version' })[0]);
  expect(button).toBeDisabled();
  fireEvent.click(screen.getAllByRole('checkbox', { name: 'I have reviewed this version' })[1]);
  expect(button).toBeEnabled();
  fireEvent.click(button);
  expect(onConfirm).toHaveBeenCalledTimes(1);
});
