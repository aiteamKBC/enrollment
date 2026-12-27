import { lazy, Suspense } from 'react';
import { Navigate, type RouteObject } from 'react-router-dom';
import { AccessGate, Home, LearnerOnboardingGate, LearnerStart, WelcomeEntry } from './enrollmentGuards';
import { contractSigningUiEnabled, contractUiEnabled } from '@/features/contracts/featureFlags';
import { UsersRouteContentSkeleton } from '@/components/feature/RouteLoadingSkeleton';
import { RenderErrorBoundary } from '@/components/feature/RenderErrorBoundary';

const Login = lazy(() => import('@/pages/login/page'));
const ForgotPassword = lazy(() => import('@/pages/forgot-password/page'));
const SetPassword = lazy(() => import('@/pages/set-password/page'));
const Application = lazy(() => import('@/pages/apprenticeship-application/page'));
const loadUsersContent = () => import('@/pages/users/page').then(module => ({ default: module.UsersDirectoryContent }));
const UsersContent = lazy(loadUsersContent);
const UsersRouteFrame = lazy(() => {
  void loadUsersContent().catch(() => {});
  return import('./UsersRouteFrame').then(module => ({ default: module.UsersRouteFrame }));
});
const Organisations = lazy(() => import('@/pages/users/organisations/page'));
const OrganisationProfile = lazy(() => import('@/pages/users/organisations/OrganisationProfilePage'));
const Board = lazy(() => import('@/pages/users/BoardPage'));
const IlrManagement = lazy(() => import('@/pages/users/ilr-management/page'));
const Wizard = lazy(() => import('@/pages/users/wizard/WizardPage'));
const WizardBuilder = lazy(() => import('@/pages/users/wizard-builder/page'));
const ProgrammeStructure = lazy(() => import('@/pages/users/programme-structure/catalogPage'));
const ProgrammeCataloguePreview = lazy(() => import('@/pages/users/programme-structure/catalogPreview'));
const LegacyProgrammeStructure = lazy(() => import('@/pages/users/programme-structure/page'));
const EligibilityBuilder = lazy(() => import('@/pages/users/eligibility-builder/page'));
const ComplianceDocumentsBuilder = lazy(() => import('@/features/compliance-documents/page'));
const EligibilityApplications = lazy(() => import('@/pages/users/eligibility-applications/page'));
const FirstSessions = lazy(() => import('@/pages/users/first-sessions/page'));
const CoachDirectory = lazy(() => import('@/pages/admin/coach-directory/page'));
const CoachBooking = lazy(() => import('@/pages/coach-booking/page'));
const Introduction = lazy(() => import('@/pages/lms-introduction/page'));
const Welcome = lazy(() => import('@/pages/learner/welcome/page'));
const loadOnboarding = () => import('@/pages/learner/onboarding/page');
const Onboarding = lazy(loadOnboarding);
const StandalonePolicyPdf = lazy(() => import('@/pages/learner/policy-documents/StandalonePolicyPdfPage'));
const PendingOnboarding = lazy(() => import('@/pages/learner/pending/page'));
const Reviews = lazy(() => import('@/pages/learner/onboarding/reviews/page'));
const ReviewForm = lazy(() => import('@/pages/learner/onboarding/reviews/form'));
const Documents = lazy(() => import('@/pages/learner/compliance/page'));
const FirstSession = lazy(() => import('@/pages/learner/first-session/page'));
const LearningCalendar = lazy(() => import('@/features/personal-calendar/LearnerCalendarPage'));
const CalendarPreview = import.meta.env.DEV ? lazy(() => import('@/features/personal-calendar/__preview__/PreviewPage')) : null;
const EmployerDocuments = lazy(() => import('@/pages/employer/EmployerDocumentsPage'));
const ContinueInLms = lazy(() => import('@/pages/continue-lms/page'));
const Profile = lazy(() => import('@/pages/profile/page'));
const ContractPreview = lazy(() => import('@/features/contracts/ContractPreviewPage'));
const ContractAdmin = lazy(() => import('@/features/contracts/admin/ContractAdminPage'));
const ProviderSigning = lazy(() => import('@/features/contracts/ProviderSigningPage'));
const LearnerContractStatus = lazy(() => import('@/features/contracts/LearnerContractStatusPage'));

const localContractPreviewRoutes: RouteObject[] = import.meta.env.DEV && import.meta.env.VITE_CONTRACT_PREVIEW === '1'
  ? (() => {
      const ContractFixture = lazy(() => import('@/features/contracts/ContractFixturePage'));
      const ContractAdminFixture = lazy(() => import('@/features/contracts/admin/ContractAdminFixturePage'));
      return [
        { path: '/contract-preview', element: <ContractFixture /> },
        { path: '/contract-admin-preview', element: <ContractAdminFixture /> },
      ];
    })()
  : [];

export const enrollmentRoutes: RouteObject[] = [
  { path: '/login', element: <Login /> },
  { path: '/forgot-password', element: <ForgotPassword /> },
  { path: '/set-password', element: <SetPassword mode="invitation" /> },
  { path: '/reset-password', element: <SetPassword mode="reset" /> },
  { path: '/apprenticeship_application', element: <Application /> },
  { path: '/coach-booking/:slug', element: <CoachBooking /> },
  { path: '/lms-introduction', element: <Introduction /> },
  ...localContractPreviewRoutes,
  ...(CalendarPreview ? [{ path: '/personal-calendar-preview', element: <CalendarPreview /> }] : []),
  ...(contractUiEnabled ? [{ path: '/contract-invitation/:invitationId', element: <ContractPreview /> }] : []),
  { element: <AccessGate />, children: [
    ...['/', '/enrollment', '/choose-workspace'].map(path => ({ path, element: <Home /> })),
    // The shared login service can advertise this full-LMS workspace URL.
    // Keep its admin-only AccessGate rule, but open the Enrolment admin console.
    { path: '/workspace/admin', element: <Home /> },
    { path: '/users', element: <UsersRouteFrame><RenderErrorBoundary scope="users"><Suspense fallback={<UsersRouteContentSkeleton />}><UsersContent /></Suspense></RenderErrorBoundary></UsersRouteFrame> },
    { path: '/users/ilr-management', element: <IlrManagement /> },
    { path: '/users/organisations', children: [
      { index: true, element: <Organisations /> },
      { path: ':organisationId', element: <OrganisationProfile /> },
      { path: '*', element: <Navigate to="/users/organisations" replace /> },
    ] },
    { path: '/users/wizard-builder', element: <WizardBuilder /> },
    { path: '/users/programme-structure', element: <ProgrammeStructure /> },
    ...(import.meta.env.DEV ? [{ path: '/users/programme-structure/preview', element: <ProgrammeCataloguePreview /> }] : []),
    { path: '/users/programme-structure/legacy', element: <LegacyProgrammeStructure /> },
    { path: '/users/eligibility-builder', element: <EligibilityBuilder /> },
    { path: '/users/compliance-documents', element: <ComplianceDocumentsBuilder /> },
    { path: '/users/eligibility-applications', element: <EligibilityApplications /> },
    { path: '/users/eligibility-applications/:applicationId', element: <EligibilityApplications /> },
    { path: '/users/first-sessions', element: <FirstSessions /> },
    { path: '/users/coach-directory', element: <CoachDirectory workspaceRole="compliance" /> },
    ...(contractUiEnabled ? [{ path: '/users/contracts', element: <ContractAdmin /> }] : []),
    ...(contractSigningUiEnabled ? [{ path: '/contract-provider/:contractId', element: <ProviderSigning /> }] : []),
    ...(contractUiEnabled ? [{ path: '/learner/contract-status', element: <LearnerContractStatus /> }] : []),
    { path: '/users/:userId', element: <Board /> },
    { path: '/users/:userId/reviews/:eventKey', element: <ReviewForm /> },
    { path: '/users/:userId/wizard', element: <LearnerOnboardingGate><Wizard /></LearnerOnboardingGate> },
    { path: '/users/:userId/wizard/:stepSlug', element: <LearnerOnboardingGate><Wizard /></LearnerOnboardingGate> },
    { path: '/learner/welcome', element: <WelcomeEntry><Welcome /></WelcomeEntry> },
    { path: '/learner/pending', element: <PendingOnboarding /> },
    { path: '/learner/policy-documents/:policyId/view', element: <StandalonePolicyPdf /> },
    { path: '/learner/onboarding', element: <LearnerOnboardingGate preload={loadOnboarding}><Onboarding /></LearnerOnboardingGate> },
    { path: '/learner/onboarding/reviews', element: <LearnerOnboardingGate><Reviews /></LearnerOnboardingGate> },
    { path: '/learner/onboarding/reviews/:eventKey', element: <LearnerOnboardingGate><ReviewForm /></LearnerOnboardingGate> },
    { path: '/learner/onboarding/:stepSlug', element: <LearnerOnboardingGate preload={loadOnboarding}><Onboarding /></LearnerOnboardingGate> },
    { path: '/learner/compliance-documents', element: <Documents /> },
    { path: '/learner/first-session', element: <FirstSession /> },
    { path: '/learner/learning-calendar', element: <LearningCalendar /> },
    ...['/learner', '/learner/home', '/workspace/learner', '/workspace/learner/dashboard'].map(path => ({ path, element: <LearnerStart /> })),
    { path: '/employers/:employerId/documents', element: <EmployerDocuments /> },
    { path: '/lms', element: <ContinueInLms /> },
    { path: '/profile', element: <Profile /> },
    { path: '/learner/profile', element: <Profile /> },
    { path: '/learner/account-settings', element: <Profile view="home" /> },
    { path: '/learner/account-settings/about-you', element: <Profile view="about" /> },
    { path: '/learner/account-settings/signature', element: <Profile view="signature" /> },
    { path: '/learner/account-settings/security', element: <Profile view="security" /> },
    { path: '*', element: <ContinueInLms /> },
  ] },
];
