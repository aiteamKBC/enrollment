import { StrictMode, type PropsWithChildren } from 'react';
import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { useModulesConfiguration } from '../modules/useModulesConfiguration';
import { useCatalogue } from '../skills-radar/catalogue/useCatalogue';
import { getModules } from '../modules/api';
import { getLearnerCatalogue } from '../skills-radar/catalogue/api';
vi.mock('../modules/api', () => ({ getModules: vi.fn() }));
vi.mock('../skills-radar/catalogue/api', () => ({ getLearnerCatalogue: vi.fn() }));
const wrapper = ({ children }: PropsWithChildren) => <StrictMode>{children}</StrictMode>;
beforeEach(() => vi.resetAllMocks());

it('shares the initial module read in StrictMode but fetches again on explicit retry and focus', async () => {
  const data = { selectedProgramme: 'ME_L4', configuration: { programmes: [] } };
  vi.mocked(getModules).mockResolvedValue(data as Awaited<ReturnType<typeof getModules>>);
  const { result, unmount } = renderHook(() => useModulesConfiguration('apprenticeship', '41', true), { wrapper });
  await waitFor(() => expect(result.current.data).toEqual(data));
  expect(getModules).toHaveBeenCalledTimes(1);
  act(() => result.current.retry()); await waitFor(() => expect(getModules).toHaveBeenCalledTimes(2));
  act(() => window.dispatchEvent(new Event('focus'))); await waitFor(() => expect(getModules).toHaveBeenCalledTimes(3));
  unmount();
});

it('starts the initial wizard modules read even when the wizard opens in a hidden tab', async () => {
  const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
  try {
    const data = { selectedProgramme: 'ME_L4', configuration: { programmes: [] } } as Awaited<ReturnType<typeof getModules>>;
    vi.mocked(getModules).mockResolvedValue(data);
    const { result } = renderHook(() => useModulesConfiguration('apprenticeship', '41', true, 1, false), { wrapper });
    await waitFor(() => expect(result.current.data).toEqual(data));
    expect(getModules).toHaveBeenCalledOnce();
  } finally { visibility.mockRestore(); }
});

it('shares catalogue replay but preserves explicit refresh and learner isolation', async () => {
  vi.mocked(getLearnerCatalogue).mockResolvedValue({ catalogue: null } as Awaited<ReturnType<typeof getLearnerCatalogue>>);
  const { result, rerender } = renderHook(({ id, refresh }) => useCatalogue(true, 'apprenticeship', id, 'ME_L4', null, '', false, refresh), {
    wrapper, initialProps: { id: '41', refresh: 0 },
  });
  await waitFor(() => expect(result.current.loading).toBe(false)); expect(getLearnerCatalogue).toHaveBeenCalledTimes(1);
  rerender({ id: '41', refresh: 1 }); await waitFor(() => expect(getLearnerCatalogue).toHaveBeenCalledTimes(2));
  rerender({ id: '42', refresh: 1 }); await waitFor(() => expect(getLearnerCatalogue).toHaveBeenLastCalledWith('apprenticeship', '42'));
});
