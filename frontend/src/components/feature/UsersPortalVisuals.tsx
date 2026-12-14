import { Bookmark, BookOpenText, Building2, CalendarDays, ChartNoAxesColumnIncreasing, ChevronRight, ClipboardCheck, ClipboardList, ClipboardPenLine, ContactRound, FileSignature, Files, Funnel, GraduationCap, Home, Pencil, UserRound, UsersRound } from 'lucide-react';
import { useEffect, useState } from 'react';
import type { OrganisationBranding } from '@/api/organisationBranding';

/** Users-only presentation. These components have no application state or actions. */
export function UsersPortalFilterIcon() {
  return <Funnel size={18} strokeWidth={1.7} aria-hidden="true" />;
}

export function OrganisationLogo({ branding, fallback, fallbackWebp }: {
  branding: OrganisationBranding | null;
  fallback: string;
  fallbackWebp?: string;
}) {
  const [failedUrl, setFailedUrl] = useState('');
  const custom = branding && branding.logoUrl !== failedUrl ? branding : null;
  const logo = <img src={custom?.logoUrl ?? fallback} alt={custom?.name ?? 'Kent Business College'}
    data-provider-logo={custom ? 'true' : undefined}
    onError={custom ? () => setFailedUrl(custom.logoUrl) : undefined} />;
  return fallbackWebp && !custom ? <picture><source type="image/webp" srcSet={fallbackWebp} />{logo}</picture> : logo;
}

function useSidebarArtworkVisible(drawerOpen: boolean) {
  const [desktop, setDesktop] = useState(() =>
    typeof window.matchMedia !== 'function' || window.matchMedia('(min-width: 768px)').matches);
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;
    const media = window.matchMedia('(min-width: 768px)');
    const update = () => setDesktop(media.matches);
    update();
    media.addEventListener('change', update);
    return () => media.removeEventListener('change', update);
  }, []);
  return desktop || drawerOpen;
}

export function UsersPortalBrand({ branding, drawerOpen = false }: { branding: OrganisationBranding | null; drawerOpen?: boolean }) {
  const visible = useSidebarArtworkVisible(drawerOpen);
  return <><span className="up-college-lockup">{visible && <OrganisationLogo branding={branding} fallback="/images/Kent%20logo.png" fallbackWebp="/images/Kent%20logo-sm.webp" />}</span><span className="up-brand-divider" aria-hidden="true" /></>;
}

export function UsersPortalNavIcon({ path }: { path: string }) {
  if (path.split('?')[0] === '/users/wizard-builder') {
    return <span className="relative inline-flex h-5 w-5 shrink-0" aria-hidden="true">
      <ClipboardList className="absolute inset-0" size={20} strokeWidth={1.6} />
      <Pencil className="absolute -right-0.5 -bottom-0.5" size={10} strokeWidth={1.8} />
    </span>;
  }
  const icons = {
    '/users': UsersRound, '/users/organisations': Building2, '/users/contracts': FileSignature,
    '/users/eligibility-applications': ClipboardCheck, '/users/eligibility-builder': ClipboardPenLine,
    '/users/wizard-builder': ClipboardList, '/users/programme-structure': BookOpenText,
    '/users/compliance-documents': Files,
    '/admin/suitability-rpl-report': ChartNoAxesColumnIncreasing,
    '/users/coach-directory': ContactRound, '/users/first-sessions': CalendarDays,
    '/lms': GraduationCap, '/learner/home': Bookmark,
  };
  const Icon = icons[path.split('?')[0] as keyof typeof icons] || UserRound;
  return <Icon size={20} strokeWidth={1.6} aria-hidden="true" />;
}

export function UsersPortalSidebarBrand() {
  return <div className="up-sidebar-brand"><strong>Enrolment Corner</strong><small>Enrolment Operations</small><span className="up-sidebar-brand-accent" aria-hidden="true" /></div>;
}

export function UsersPortalArtwork({ drawerOpen = false }: { drawerOpen?: boolean }) {
  const visible = useSidebarArtworkVisible(drawerOpen);
  return <div className="up-sidebar-art" aria-hidden="true">
    {visible && <picture>
      <source type="image/webp" srcSet="/images/dashboard-sidebar-building-sm.webp 640w, /images/dashboard-sidebar-building.webp 940w" sizes="300px" />
      <img src="/images/dashboard-sidebar-building.png" alt="" width="940" height="1672" loading="lazy" decoding="async" />
    </picture>}
    <div className="up-sidebar-slogan"><span>A Brighter</span><span>Future Together</span></div>
  </div>;
}

export function UsersPortalBreadcrumb() {
  return <div className="up-breadcrumb" aria-label="Breadcrumb"><Home size={13} aria-hidden="true" /><span>Users</span><ChevronRight size={12} aria-hidden="true" /><strong>User Management</strong></div>;
}

export function UsersPortalHeroShape() {
  return <svg className="up-hero-shape" viewBox="0 0 1400 116" preserveAspectRatio="none" aria-hidden="true" focusable="false">
    <defs>
      <linearGradient id="up-purple" x1="0" y1="0" x2="1" y2="0">
        <stop stopColor="#461a5b" />
        <stop offset=".38" stopColor="#57206e" />
        <stop offset=".46" stopColor="#622c7d" stopOpacity=".9" />
        <stop offset=".55" stopColor="#74428c" stopOpacity=".5" />
        <stop offset=".63" stopColor="#9366a9" stopOpacity=".1" />
        <stop offset=".72" stopColor="#9366a9" stopOpacity="0" />
      </linearGradient>
    </defs>
    <rect width="1400" height="116" rx="17" fill="url(#up-purple)" />
  </svg>;
}
