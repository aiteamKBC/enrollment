import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { CalendarSkeleton, FormPageSkeleton, ModalContentSkeleton, ProfileSkeleton, TablePanelSkeleton } from './Skeletons';

it('exposes a named busy region for each shared content shape without exposing placeholder blocks', () => {
  for (const [name, element] of [
    ['Loading table', <TablePanelSkeleton />],
    ['Loading profile', <ProfileSkeleton />],
    ['Loading form', <FormPageSkeleton />],
    ['Loading calendar', <CalendarSkeleton />],
    ['Loading dialog content', <ModalContentSkeleton />],
  ] as const) {
    const view = render(element);
    const region = screen.getByRole('status', { name });
    expect(region).toHaveAttribute('aria-busy', 'true');
    expect(region.querySelectorAll('.kbc-skeleton').length).toBeGreaterThan(0);
    expect(region.querySelectorAll('.kbc-skeleton:not([aria-hidden="true"])')).toHaveLength(0);
    view.unmount();
  }
});
