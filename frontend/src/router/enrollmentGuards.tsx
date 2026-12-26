import { Fragment, lazy, Suspense, useEffect, useState, type CSSProperties, type ReactNode } from 'react';
import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { useAuth } from '@/hooks/useAuth.helpers';
import { mayAccessRoute } from '@/lib/routeAccess';
import { fetchLearnerFirstSession } from '@/api/learnerCalendar';
import { useMyLearner, rememberLearner } from '@/hooks/useMyLearner';
import { fetchEnrolmentBoard } from '@/api/enrolmentUsers';
import { fetchWizardBootstrap } from '@/api/extendedIlr';
import { fetchWizardLayout } from '@/api/wizardLayout';
import { getAssessment } from '@/features/programme-suitability/api';
import { selectionConfirmed } from '@/features/programme-suitability/useSuitability';
import { getModules } from '@/features/programme-suitability/modules/api';
import { getLearnerCatalogue } from '@/features/programme-suitability/skills-radar/catalogue/api';
import { canManageEnrolment, hasOwnEnrolment } from '@/lib/enrollmentAccess';
import { PageSkeleton } from '@/components/feature/Skeletons';
import { WizardLoadingContent } from '@/features/learner-enrolment/WizardLoadingContent';
const MeetingReservationGate = import.meta.env.VITE_MEETING_RESERVATIONS_ENABLED === 'true'
  ? lazy(() => import('@/features/personal-calendar/MeetingReservationGate').then(module => ({ default: module.MeetingReservationGate })))
  : null;
const ManagerScheduleGate = lazy(() => import('@/features/personal-calendar/ManagerScheduleGate')
  .then(module => ({ default: module.ManagerScheduleGate })));


export function AccessGate() {
  const { auth, isInitialized, initializationError, retryInitialization } = useAuth();
  const { pathname, search, hash } = useLocation();
  const [bootOffset] = useState(() => {
    const started = (window as Window & { __kbcBootStartedAt?: number }).__kbcBootStartedAt;
    return started === undefined ? 0 : Math.max(0, performance.now() - started);
  });
  if (!isInitialized || initializationError) return <div className="app-startup" role={initializationError ? 'alert' : 'status'} aria-live="polite" style={{ '--app-boot-offset': `-${bootOffset}ms` } as CSSProperties}>
    <div className="app-startup-content">
      <div className="app-startup-logo-entry"><img className="app-startup-logo" src="/assets/document-branding/kbc-logo.webp" alt="Kent Business College" width="438" height="201" fetchPriority="high" /></div>
      <p className="app-startup-message">{initializationError || 'Checking your session…'}</p>
      {initializationError
        ? <button type="button" onClick={retryInitialization} className="mt-5 rounded-lg border border-[#dcb85d] bg-[#49205f] px-4 py-2 text-sm font-semibold text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#49205f]">Try again</button>
        : <div className="app-startup-line" aria-hidden="true" />}
    </div>
  </div>;
  if (!auth.account) return <Navigate to="/login" replace state={{ returnTo: `${pathname}${search}${hash}` }} />;
  const isStaff = ['admin', 'staff'].includes(auth.account.role);
  const manages = canManageEnrolment(auth.account);
  const own = hasOwnEnrolment(auth.account);
  const ownPath = pathname === '/learner' || pathname.startsWith('/learner/') || pathname.startsWith('/workspace/learner') || ['/', '/choose-workspace', '/enrollment', '/lms'].includes(pathname);
  if (isStaff && own && (!manages || new URLSearchParams(search).get('self') === '1')) {
    rememberLearner(auth.account.learnerRecordKind || 'commercial', String(auth.account.learnerRecordId));
  }
  if ((isStaff && !manages && !(own && ownPath)) ||
      (!['/', '/choose-workspace', '/enrollment', '/lms'].includes(pathname) && !mayAccessRoute(pathname, auth.account))) {
    return <div role="alert" className="p-6">Your account does not have access to this enrolment page.</div>;
  }
  const accountKey = JSON.stringify([auth.account.id, auth.account.role, auth.account.access,
    auth.account.subjectType, auth.account.subjectId, auth.account.learnerType,
    auth.account.learnerRecordId, auth.account.learnerRecordKind,
    [...(auth.account.accesses || [])].sort(), [...(auth.account.permissions || [])].sort(),
    [...(auth.account.organisationIds || [])].sort((a, b) => a - b)]);
  return <Fragment key={accountKey}>
    <Outlet />
    <Suspense fallback={null}>
      {MeetingReservationGate && auth.account.role === 'learner' && <MeetingReservationGate />}
      {auth.account.role === 'employer' && <ManagerScheduleGate />}
    </Suspense>
  </Fragment>;
}

export function LearnerStart() {
  const { kind, id } = useMyLearner();
  const [destination, setDestination] = useState('');
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setError('');
    async function resolve() {
      if (kind === 'apprenticeship') {
        const board = await fetchEnrolmentBoard(id);
        const status = (board.programme.status || '').toLowerCase();
        if (status === 'fresh user') return board.programme.onboardingAuthorized ? '/learner/onboarding' : '/learner/pending';
        // Ready to enrol still has document and review work. A first-session
        // date alone must not send this learner into the LMS.
        if (status === 'onboarding' || status === 'ready to enrol') return '/learner/onboarding';
        if (status === 'delivery') {
          const session = await fetchLearnerFirstSession(kind, id);
          return session.access === 'open' ? '/lms' : '/learner/onboarding';
        }
      }
      const session = await fetchLearnerFirstSession(kind, id);
      if (session.access === 'open') return '/lms';
      return '/learner/first-session';
    }
    resolve().then(value => { if (!cancelled) setDestination(value); }).catch(reason => { if (!cancelled) setError(reason instanceof Error ? reason.message : 'Could not load your enrolment.'); });
    return () => { cancelled = true; };
  }, [kind, id, attempt]);
  if (error) return <div role="alert" className="p-6"><p>{error}</p><button onClick={() => setAttempt(value => value + 1)}>Try again</button></div>;
  return destination ? <Navigate to={destination} replace /> : <p role="status" className="p-6">Loading your enrolment…</p>;
}

/** A direct wizard URL must wait for the same live status check as LearnerStart. */
export function LearnerOnboardingGate({ children, preload }: { children: ReactNode; preload?: () => Promise<unknown> }) {
  const { auth } = useAuth();
  const { kind, id } = useMyLearner();
  const { pathname } = useLocation();
  const wizardRoute = /^\/learner\/onboarding(?:\/(?!reviews(?:\/|$))[^/]+)?\/?$/.test(pathname);
  const [state, setState] = useState<'checking' | 'allowed' | 'pending' | 'error'>('checking');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (auth.account?.role !== 'learner' || kind !== 'apprenticeship') {
      setState('allowed'); return;
    }
    let cancelled = false;
    setState('checking');
    const boardRead = wizardRoute ? fetchWizardBootstrap(kind, id, { force: attempt > 0 }).then(data => data.board) : fetchEnrolmentBoard(id);
    if (wizardRoute) {
      void preload?.().catch(() => {});
      void fetchWizardLayout({ kind, learnerId: id }).then(result => {
        if (cancelled) return;
        if (result.layout?.skillsRadarCatalogues) void getLearnerCatalogue(kind, id).catch(() => {});
        return getAssessment(kind, id, result.version).then(assessment => {
          if (!cancelled && selectionConfirmed(assessment)) return getModules(kind, id);
        });
      }).catch(() => {});
    }
    boardRead.then(board => {
      if (!cancelled) setState((board.programme.status || '').toLowerCase() === 'fresh user' && !board.programme.onboardingAuthorized ? 'pending' : 'allowed');
    }).catch(reason => { if (!cancelled) setState(reason?.code === 'onboarding_not_available' ? 'pending' : 'error'); });
    return () => { cancelled = true; };
  }, [auth.account?.role, kind, id, wizardRoute, attempt, preload]);
  if (state === 'pending') return <Navigate to="/learner/pending" replace />;
  if (state === 'error') return <div role="alert" className="p-6">Could not load your enrolment. <button onClick={() => setAttempt(n => n + 1)}>Try again</button></div>;
  if (state === 'allowed') return children;
  if (wizardRoute) return <PageSkeleton workspaceRole="learner" hideBreadcrumb content={<div className="p-3 md:p-6">
    <WizardLoadingContent plr={/\/plr\/?$/.test(pathname)} />
  </div>} />;
  return <p role="status" className="p-6">Checking your enrolment…</p>;
}

/** Old Welcome bookmarks follow the same authenticated start/resume resolver. */
export function WelcomeEntry({ children }: { children: ReactNode }) {
  const { kind } = useMyLearner();
  return kind === 'apprenticeship' ? <LearnerStart /> : children;
}

export function Home() {
  const { auth } = useAuth();
  if (auth.account?.role === 'learner') return <LearnerStart />;
  if (auth.account && hasOwnEnrolment(auth.account) && !canManageEnrolment(auth.account)) return <LearnerStart />;
  if (auth.account?.role === 'employer') return <Navigate to={`/employers/${auth.account.subjectId}/documents`} replace />;
  return <Navigate to="/users" replace />;
}
