import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { RenderErrorBoundary } from './RenderErrorBoundary';

afterEach(() => vi.restoreAllMocks());

it('keeps the authorized shell visible after a Users render error and allows a retry', () => {
  vi.spyOn(console, 'error').mockImplementation(() => {});
  let failing = true;
  function Content() {
    if (failing) throw new Error('Synthetic render failure');
    return <p>Recovered content</p>;
  }
  render(<div data-testid="authorized-shell"><p>Authorized navigation</p>
    <RenderErrorBoundary scope="users"><Content /></RenderErrorBoundary>
  </div>);
  expect(screen.getByText('Authorized navigation')).toBeInTheDocument();
  expect(screen.getByRole('alert')).toHaveTextContent('Users could not be displayed');
  failing = false;
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
  expect(screen.getByText('Recovered content')).toBeInTheDocument();
  expect(screen.getByText('Authorized navigation')).toBeInTheDocument();
});

it('shows a neutral recovery state without protected navigation when the root fails', () => {
  vi.spyOn(console, 'error').mockImplementation(() => {});
  function Content(): never { throw new Error('Synthetic startup failure'); }
  render(<RenderErrorBoundary scope="app"><Content /></RenderErrorBoundary>);
  expect(screen.getByRole('alert')).toHaveTextContent('The application could not be displayed');
  expect(screen.getByRole('img', { name: 'Kent Business College' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Reload application' })).toBeInTheDocument();
});
