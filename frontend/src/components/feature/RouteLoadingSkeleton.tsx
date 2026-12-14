import { lazy, Suspense } from 'react';
import { useLocation } from 'react-router-dom';
import { CalendarSkeleton, CardGridSkeleton, DashboardSkeleton, FormPageSkeleton, FormSkeleton, PageSkeleton, PanelSkeleton, ProfileSkeleton, SkeletonBlock, SkeletonRegion, TablePanelSkeleton } from './Skeletons';

const RecordPageSkeleton = lazy(() => import('@/features/old-otjh/RecordSkeletons')
  .then(module => ({ default: module.RecordPageSkeleton })));

/** The Users route has its own portal chrome; keep its cold fallback small and shaped like that page. */
function UsersRouteSkeleton() {
  return <div className="min-h-screen bg-[#f5edf9]">
    <div className="flex h-[60px] items-center justify-between bg-[#49205f] px-4">
      <SkeletonBlock className="h-7 w-32 bg-white/15" />
      <SkeletonBlock className="h-9 w-9 rounded-full bg-white/15" />
    </div>
    <div className="md:flex">
      <div className="hidden w-56 shrink-0 space-y-4 bg-[#49205f] p-5 md:block" aria-hidden="true">
        <SkeletonBlock className="h-10 w-32 bg-white/15" />
        <SkeletonBlock className="h-8 w-full bg-white/15" />
        <SkeletonBlock className="h-8 w-full bg-white/15" />
      </div>
      <SkeletonRegion label="Loading users" className="min-w-0 flex-1 space-y-4 p-3 sm:p-6">
        <SkeletonBlock className="h-8 w-44" />
        <div className="min-h-[242px] rounded-2xl bg-[#622c7d] p-5 sm:min-h-[116px]">
          <SkeletonBlock className="h-7 w-52 bg-white/20" />
          <SkeletonBlock className="mt-3 h-3 w-64 max-w-full bg-white/20" />
          <SkeletonBlock className="mt-6 h-10 w-full bg-white/20 sm:w-48" />
        </div>
        <div className="grid gap-3 sm:grid-cols-3">
          {[0, 1, 2].map(index => <div key={index} className="h-[94px] rounded-2xl bg-white p-4"><SkeletonBlock className="h-6 w-20" /><SkeletonBlock className="mt-3 h-3 w-32" /></div>)}
        </div>
        <div className="rounded-2xl bg-white p-4"><SkeletonBlock className="h-6 w-32" /><SkeletonBlock className="mt-4 h-10 w-full" /></div>
      </SkeletonRegion>
    </div>
  </div>;
}

/** Preserve the destination's shell during both session and route loading. */
export function RouteLoadingSkeleton() {
  const { pathname } = useLocation();
  if (pathname === '/users') return <UsersRouteSkeleton />;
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
