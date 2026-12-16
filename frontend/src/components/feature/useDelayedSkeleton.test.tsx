import { act, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { useDelayedSkeleton } from './useDelayedSkeleton';

function Probe({ loading, queryKey }: { loading: boolean; queryKey: string }) {
  const visible = useDelayedSkeleton(loading, queryKey);
  return <div data-testid="placeholder">{visible ? 'skeleton' : 'reserved'}</div>;
}

afterEach(() => vi.useRealTimers());

it('reveals a placeholder after 150 ms and removes it as soon as data arrives', () => {
  vi.useFakeTimers();
  const view = render(<Probe loading queryKey="first" />);
  expect(screen.getByTestId('placeholder')).toHaveTextContent('reserved');
  act(() => vi.advanceTimersByTime(149));
  expect(screen.getByTestId('placeholder')).toHaveTextContent('reserved');
  act(() => vi.advanceTimersByTime(1));
  expect(screen.getByTestId('placeholder')).toHaveTextContent('skeleton');
  view.rerender(<Probe loading={false} queryKey="first" />);
  expect(screen.getByTestId('placeholder')).toHaveTextContent('reserved');
  view.rerender(<Probe loading queryKey="first" />);
  expect(screen.getByTestId('placeholder')).toHaveTextContent('reserved');
  act(() => vi.advanceTimersByTime(150));
  expect(screen.getByTestId('placeholder')).toHaveTextContent('skeleton');
  view.rerender(<Probe loading queryKey="second" />);
  expect(screen.getByTestId('placeholder')).toHaveTextContent('reserved');
  act(() => vi.advanceTimersByTime(150));
  expect(screen.getByTestId('placeholder')).toHaveTextContent('skeleton');
});

it('never reveals a placeholder when data arrives inside the threshold', () => {
  vi.useFakeTimers();
  const view = render(<Probe loading queryKey="first" />);
  act(() => vi.advanceTimersByTime(50));
  view.rerender(<Probe loading={false} queryKey="first" />);
  act(() => vi.advanceTimersByTime(200));
  expect(screen.getByTestId('placeholder')).toHaveTextContent('reserved');
});
