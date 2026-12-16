import { lazy, Suspense } from 'react';
import { useLocation } from 'react-router-dom';
import { CalendarSkeleton, CardGridSkeleton, DashboardSkeleton, FormPageSkeleton, FormSkeleton, PageSkeleton, PanelSkeleton, ProfileSkeleton, SkeletonBlock, SkeletonRegion, TablePanelSkeleton } from './Skeletons';
import { useDelayedSkeleton } from './useDelayedSkeleton';
import { WizardLoadingContent } from '@/features/learner-enrolment/WizardLoadingContent';

const RecordPageSkeleton = lazy(() => import('@/features/old-otjh/RecordSkeletons')
  .then(module => ({ default: module.RecordPageSkeleton })));

/** Content-only fallback; the authorized WorkspaceShell is owned by the route. */
export function UsersRouteContentSkeleton() {
  const revealed = useDelayedSkeleton(true, 'users-route');
  return <SkeletonRegion label="Loading users" className="up-page min-w-0 space-y-4 p-3 md:p-6">
    <div className="min-h-[116px] rounded-2xl bg-[#49205f] p-5" aria-hidden="true">
      {revealed && <><SkeletonBlock className="h-7 w-52 bg-white/15" /><SkeletonBlock className="mt-3 h-3 w-64 max-w-full bg-white/15" /></>}
    </div>
    <div className="up-metrics grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {[0, 1, 2].map(index => <div key={index} className="min-h-[92px] rounded-2xl bg-white p-4" aria-hidden="true">
        {revealed && <><SkeletonBlock className="h-5 w-20" /><SkeletonBlock className="mt-3 h-3 w-32" /></>}
      </div>)}
    </div>
    <div className="min-h-[220px] rounded-2xl bg-white p-4" aria-hidden="true">
      {revealed && <><SkeletonBlock className="h-6 w-32" /><SkeletonBlock className="mt-4 h-7 w-full" /></>}
    </div>
    <div className="min-h-[360px] rounded-2xl bg-white p-4" aria-hidden="true">
      {revealed && <><SkeletonBlock className="h-6 w-32" /><SkeletonBlock className="mt-4 h-8 w-full" /></>}
    </div>
  </SkeletonRegion>;
}

/** Preserve the destination's shell during both session and route loading. */
export function RouteLoadingSkeleton() {
  const { pathname } = useLocation();
  if (pathname === '/users') return <PageSkeleton content={<UsersRouteContentSkeleton />} />;
  if (/^\/learner\/onboarding(?:\/(?!reviews(?:\/|$))[^/]+)?\/?$/.test(pathname)) {
    return <PageSkeleton workspaceRole="learner" hideBreadcrumb content={<div className="p-3 md:p-6">
      <WizardLoadingContent plr={/\/plr\/?$/.test(pathname)} />
    </div>} />;
  }
  if (['/login', '/forgot-password', '/set-password', '/reset-password', '/apprenticeship_application', '/lms-introduction'].includes(pathname)
    || pathname.startsWith('/coach-booking/') || pathname.startsWith('/contract-invitation/') || pathname.startsWith('/contract-provider/')) {
    return <main className="flex min-h-screen items-center justify-center bg-background-200 p-6"><SkeletonRegion label="Loading form" className="w-full max-w-md rounded-2xl border border-foreground-200 bg-background-50 p-6"><FormSkeleton fields={2} columns={1} /></SkeletonRegion></main>;
  }
  if (pathname === '/old-otjh/months' || pathname.startsWith('/old-otjh/months/')) {
    return <Suspense fallback={<PageSkeleton content={<TablePanelSkeleton />} />}>
      <RecordPageSkeleton reportPage={pathname.replace(/\/$/, '') !== '/old-otjh/months'} />
    </Suspense>;
  }
  const learnerRoute = pathname === '/learner'
    || pathname.startsWith('/learner/')
    || pathname.startsWith('/workspace/learner');
  const coachRoute = pathname === '/coach'
    || pathname.startsWith('/coach/')
    || pathname === '/workspace/coach'
    || pathname.startsWith('/workspace/coach/');
  const tableRoute = ['/users', '/users/ilr-management', '/users/organisations',
    '/users/eligibility-applications', '/users/first-sessions', '/users/contracts',
    '/learner/compliance-documents'].includes(pathname) || /^\/employers\/[^/]+\/documents$/.test(pathname);
  const profileRoute = /^\/users\/[^/]+$/.test(pathname) || /^\/users\/organisations\/[^/]+$/.test(pathname)
    || pathname === '/profile' || pathname === '/learner/profile';
  const formRoute = pathname.includes('/wizard') || pathname.includes('/eligibility-builder')
    || pathname.includes('/compliance-documents') || pathname.startsWith('/users/eligibility-applications/')
    || pathname.startsWith('/learner/onboarding') || pathname.startsWith('/learner/account-settings');
  const content = tableRoute ? <div className="mx-auto max-w-7xl p-4 sm:p-6"><TablePanelSkeleton /></div>
    : profileRoute ? <ProfileSkeleton />
    : formRoute ? <FormPageSkeleton />
    : pathname === '/workspace/admin' ? <DashboardSkeleton />
    : pathname === '/users/coach-directory' ? <div className="p-4 sm:p-6"><CardGridSkeleton count={6} /></div>
    : pathname.includes('/programme-structure') ? <div className="grid gap-4 p-4 sm:p-6 lg:grid-cols-[280px_minmax(0,1fr)]"><PanelSkeleton lines={7} /><PanelSkeleton lines={7} /></div>
    : pathname.includes('/learning-calendar') ? <CalendarSkeleton /> : undefined;
  return <PageSkeleton workspaceRole={learnerRoute ? 'learner' : coachRoute ? 'coach' : undefined}
    hideSidebar={coachRoute} content={content} />;
}
