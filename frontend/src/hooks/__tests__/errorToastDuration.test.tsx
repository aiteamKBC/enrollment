import { act, renderHook } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { ToastProvider } from '../useToast';
import { useToast } from '../useToast.helpers';
afterEach(() => vi.useRealTimers());
it('keeps errors for five seconds while preserving success timing and manual dismissal', () => {
  vi.useFakeTimers();
  const { result } = renderHook(() => useToast(), { wrapper: ToastProvider });
  act(() => { result.current.error('Error'); result.current.success('Success'); });
  act(() => vi.advanceTimersByTime(4000));
  expect(result.current.toasts.map(item => item.type)).toEqual(['error']);
  act(() => vi.advanceTimersByTime(999)); expect(result.current.toasts).toHaveLength(1);
  act(() => vi.advanceTimersByTime(1)); expect(result.current.toasts).toHaveLength(0);
  act(() => result.current.error('Dismiss me'));
  act(() => result.current.dismiss(result.current.toasts[0].id));
  expect(result.current.toasts).toHaveLength(0);
});
it('preserves explicitly persistent errors', () => {
  vi.useFakeTimers();
  const { result } = renderHook(() => useToast(), { wrapper: ToastProvider });
  act(() => result.current.toast({ type: 'error', title: 'Persistent', duration: 0 }));
  act(() => vi.advanceTimersByTime(10000));
  expect(result.current.toasts).toHaveLength(1);
});
