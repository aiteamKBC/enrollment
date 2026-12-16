import { render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { UsersPortalArtwork, UsersPortalBrand } from './UsersPortalVisuals';

afterEach(() => vi.unstubAllGlobals());

describe('UsersPortalArtwork', () => {
  it('loads the sidebar image only when the mobile drawer is open', () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }));
    const { container, rerender } = render(<UsersPortalArtwork />);
    expect(container.querySelector('.up-sidebar-art img')).toBeNull();

    rerender(<UsersPortalArtwork drawerOpen />);
    expect(container.querySelector('.up-sidebar-art img')).toHaveAttribute('src', '/images/dashboard-sidebar-building.png');

    rerender(<UsersPortalArtwork drawerOpen={false} />);
    expect(container.querySelector('.up-sidebar-art img')).toBeNull();
  });
});

describe('UsersPortalBrand', () => {
  it('defers the hidden mobile logo until the navigation drawer opens', () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }));
    const { container, rerender } = render(<UsersPortalBrand branding={null} />);
    expect(container.querySelector('.up-college-lockup img')).toBeNull();

    rerender(<UsersPortalBrand branding={null} drawerOpen />);
    expect(container.querySelector('.up-college-lockup img')).toHaveAttribute('src', '/images/Kent%20logo.png');
    expect(container.querySelector('.up-college-lockup > img')).toBeInTheDocument();
    expect(container.querySelector('.up-college-lockup picture')).toBeNull();
  });
});
