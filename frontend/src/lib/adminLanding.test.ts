import { expect, it } from 'vitest';
import { homeRouteFor, mayAccessRoute, postLoginRouteFor } from './routeAccess';

const admin = { role: 'admin' as const, access: 'super-admin' as const, accessHome: '/workspace/admin', subjectId: 1 };

it('uses Users for an admin even when the server advertises the LMS workspace', () => {
  expect(homeRouteFor(admin)).toBe('/users');
  expect(postLoginRouteFor(admin)).toBe('/users');
  expect(postLoginRouteFor({ ...admin, accessWorkspaces: [
    { access: 'super-admin', home: '/workspace/admin', navRole: 'super-admin' },
    { access: 'enrolment', home: '/users', navRole: 'compliance' },
  ] })).toBe('/users');
});

it.each(['/users/1601?tab=suitability-rpl#evidence', '/users/programme-structure', '/lms', '/profile'])('preserves an intentional admin destination %s', path => {
  expect(postLoginRouteFor(admin, path)).toBe(path);
});

it.each(['https://evil.invalid', '//evil.invalid', '/\\evil.invalid', '/%2fevil.invalid', '/%5cevil.invalid', '/users%0a', '/%ZZ', '/login?next=/users', '/', '/workspace/admin/'])('rejects an unsafe or looping return destination %s', path => {
  expect(postLoginRouteFor(admin, path)).toBe('/users');
});

it('keeps existing learner, employer and staff destinations and workspace permissions', () => {
  expect(postLoginRouteFor({ role: 'learner', subjectId: 42 }, '/users')).toBe('/learner/home');
  expect(postLoginRouteFor({ role: 'employer', subjectId: 42 }, '/users')).toBe('/employers/42/documents');
  expect(postLoginRouteFor({ role: 'staff', subjectId: 7, access: 'record-monitor', accessHome: '/old-otjh/monitor' }, '/users')).toBe('/old-otjh/monitor');
  expect(postLoginRouteFor({ role: 'staff', subjectId: 7, access: 'coach', accessHome: '/workspace/coach' })).toBe('/workspace/coach');
  expect(mayAccessRoute('/workspace/admin', admin)).toBe(true);
  for (const role of ['learner', 'employer', 'staff'] as const) expect(mayAccessRoute('/workspace/admin', { role })).toBe(false);
});
