// Exercise the production bundle in a real browser with a loopback-only synthetic API.
import { createServer } from 'node:http';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { extname, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const require = createRequire(new URL('../frontend/package.json', import.meta.url));
const { chromium, expect } = require('@playwright/test');
const [, , build, executablePath, mode] = process.argv;
if (!build || !executablePath) throw new Error('Usage: node tools/benchmark_users_browser.mjs <bundle> <browser executable>');
const root = resolve(build);
const types = { '.css': 'text/css', '.js': 'text/javascript', '.mjs': 'text/javascript', '.html': 'text/html', '.woff2': 'font/woff2' };
const server = createServer(async (request, response) => {
  const pathname = new URL(request.url, 'http://localhost').pathname;
  const file = resolve(root, extname(pathname) ? `.${pathname}` : 'index.html');
  if (relative(root, file).startsWith('..')) return response.writeHead(404).end();
  try {
    const bytes = await readFile(file);
    response.writeHead(200, { 'Content-Type': types[extname(file)] ?? 'application/octet-stream' });
    response.end(bytes);
  } catch {
    response.writeHead(404).end();
  }
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
const origin = `http://127.0.0.1:${server.address().port}`;
const row = (id, source, name) => ({ id: String(id), uuid: null, source, name, type: 'User',
  email: `${id}@example.invalid`, group: '', programmeStatus: 'Onboarding', subscriptionStatus: 'FullUser',
  subscriptionVerified: true, learningPlan: false, hasSignedIn: true });
const learners = Array.from({ length: 1000 }, (_, index) => row(index + 1, 'apprenticeship', `Synthetic learner ${index + 1}`));
const staff = row(1001, 'staff', 'Synthetic staff member');
function responseFor(url) {
  const mode = url.searchParams.get('directory');
  if (url.pathname !== '/learner_api/enrolment-users/' || !mode) return replies.get(url.pathname) ?? [0, { results: [] }];
  if (mode === 'facets') return [200, { learners: learners.length, active: 0, caseOwners: [], types: ['User'], placements: [] }];
  const page = Number(url.searchParams.get('page') ?? 1);
  const pageSize = Number(url.searchParams.get('pageSize') ?? 8);
  const search = url.searchParams.get('search')?.toLowerCase() ?? '';
  const filtered = learners.filter(item => item.name.toLowerCase().includes(search));
  return [200, { page, pageSize, total: filtered.length, attendanceAvailable: true,
    results: filtered.slice((page - 1) * pageSize, page * pageSize).map(item => ({ ...item, attendanceMode: 'live' })) }];
}
const account = { id: 900, subjectId: 900, subjectType: 'staff', role: 'admin', access: 'super-admin',
  accesses: ['super-admin'], email: 'benchmark@example.invalid', displayName: 'Synthetic operator', permissions: [] };
const replies = new Map([
  ['/login_api/me/', [0, { user: account }]],
  ['/learner_api/enrolment-users/', [200, { count: learners.length, results: learners }]],
  ['/learner_api/staff-users/', [1000, { count: 1, results: [staff] }]],
  ['/learner_api/employers/', [300, { results: [] }]],
  ['/learner_api/attendance-mode/', [150, { available: true, modes: {} }]],
]);

const board = {
  user: { id: '1', name: 'Synthetic learner 1' },
  programme: { type: 'Delivery', name: 'Synthetic programme', cohort: 'Synthetic cohort', status: 'Onboarding' },
  learnerTeam: { caseOwner: {}, skillsCoach: {} }, employmentDetails: { organisation: {}, employerRepresentative: {}, lineManager: {} },
  contact: { email: '1@example.invalid' }, activity: {}, subscription: {},
  subProgrammes: [], aims: [], previousProgrammes: [], managedJobs: [], tracker: [],
  milestones: [], notes: [], courseProgress: [], contacts: [], activities: [], complianceDocuments: [],
  reviewDocuments: [], documents: [], competencies: [], auditTrail: [], trainingPlan: [],
  functionalSkills: { english: { assessments: [], evidence: [] }, maths: { assessments: [], evidence: [] } },
};

const ksbProfile = { standard: { id: 'benchmark-standard', label: 'Synthetic Standard' },
  results: ['Knowledge', 'Skill', 'Behaviour'].flatMap(kind => [1, 2].map(index => ({
    id: `benchmark-${kind}-${index}`, theme: 'Synthetic practice', kind,
    codes: [`${kind[0]}${index}`], title: `Synthetic ${kind.toLowerCase()} ${index}`,
  }))) };
const freshIlr = { answers: null, draft: { skillsRadar: { standardId: ksbProfile.standard.id, assessments: {
  'benchmark-Knowledge-1': { level: 'expert', note: '', evidenceFiles: [] },
} } }, meta: { answersRevision: '0', completed: false } };
const successfulReads = new Map([
  ['/learner_api/enrolment-users/1/', board],
  ['/learner_api/evidence/apprenticeship/1/', { results: [] }],
  ['/learner_api/calendar/apprenticeship/1/', { events: [], results: [] }],
  ['/learner_api/learners/1/coach/', { coach: null }],
  ['/learner_api/curriculum/programmes/', { results: ['Synthetic programme'] }],
  ['/learner_api/curriculum/ksb-profile/', ksbProfile],
  ['/enrolment_api/wizard-bootstrap/apprenticeship/1/', { board, ilr: freshIlr, ksbProfile }],
  ['/enrolment_api/extended-ilr/apprenticeship/1/', freshIlr],
  ['/enrolment_api/wizard-layout/apprenticeship/1/', { version: null, layout: null }],
  ['/enrolment_api/wizard-layout/', { version: null, layout: null }],
  ['/enrolment_api/wizard-layout/versions/', { results: [] }],
  ['/enrolment_api/wizard/apprenticeship/1/inclusion/', { enabled: false, steps: {} }],
  ['/enrolment_api/eligibility-form-layout/', { version: null, layout: null, versions: [], draft: null, workplaceEnabled: true }],
  ['/enrolment_api/programme-structure/catalog/programmes/', { results: [{ id: 'benchmark', name: 'Synthetic programme', code: 'TEST-1', level: 4, status: 'draft' }] }],
  ['/enrolment_api/programme-structure/catalog/learners/1/allocation/', { status: 'unassigned' }],
  ['/enrolment_api/skills-radar/apprenticeship/1/module-impact/', { modules: [], results: [] }],
  ['/enrolment_api/programme-suitability/apprenticeship/1/suitability-rpl/', { report: null, history: [], reductions: [], aiEnabled: false }],
  ['/enrolment_api/programme-suitability/apprenticeship/1/suitability-rpl/issued/', { documents: [] }],
  ['/enrolment_api/document-templates/', { results: [], templates: [] }],
  ['/enrolment_api/documents/apprenticeship/1/', { results: [] }],
  ['/learner_api/reviews/apprenticeship/1/onboarding/', { programme: 'Synthetic programme', reviews: [], allIssued: false, allCompleted: false }],
  ...['apprenticeship-agreement', 'ilr-document', 'training-plan-document', 'written-agreement'].map(resource =>
    [`/learner_api/${resource}/1/`, { document: null }]),
]);

async function profileJourney(browser, path, label, ready) {
  const context = await browser.newContext({ serviceWorkers: 'block', viewport: { width: 1440, height: 900 } });
  const pending = [];
  const pageErrors = new Set();
  const started = performance.now();
  await context.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.abort();
    if (!/^\/[a-z_]+_api\//.test(url.pathname)) return route.continue();
    const signedOut = path === '/login' && url.pathname === '/login_api/me/';
    const fixture = successfulReads.has(url.pathname)
      ? [35, successfulReads.get(url.pathname)]
      : replies.has(url.pathname) ? responseFor(url) : undefined;
    const request = { path: url.pathname, startMs: Math.round(performance.now() - started), status: signedOut ? 401 : fixture ? 200 : 503 };
    pending.push(request);
    if (fixture?.[0]) await new Promise(resolve => setTimeout(resolve, fixture[0]));
    await route.fulfill({ status: request.status,
      json: signedOut ? { error: 'Sign-in required' } : fixture?.[1] ?? { error: 'Synthetic service unavailable' } });
  });
  try {
    const page = await context.newPage();
    page.on('pageerror', error => pageErrors.add((error.stack ?? error.message).split('\n').slice(0, 3).join('\n')));
    await page.goto(`${origin}${path}`, { waitUntil: 'domcontentloaded' });
    let readyMs = null;
    if (ready && await page.getByRole('heading', { name: ready, exact: true }).waitFor({ timeout: 8000 })
      .then(() => true, () => false)) readyMs = await page.evaluate(() => performance.now());
    await page.waitForLoadState('networkidle', { timeout: 8000 }).catch(() => {});
    const assets = await page.evaluate(() => {
      const scripts = performance.getEntriesByType('resource').filter(entry => entry.name.endsWith('.js'));
      return { bytes: scripts.reduce((bytes, entry) => bytes + entry.encodedBodySize, 0), scripts: scripts.length,
        toolkits: scripts.filter(entry => /\/(jspdf|persistOriginalPdf|pdf-)/.test(new URL(entry.name).pathname))
          .map(entry => new URL(entry.name).pathname.split('/').at(-1)),
        fcpMs: performance.getEntriesByName('first-contentful-paint')[0]?.startTime,
      };
    });
    return { label, opened: new URL(page.url()).pathname, readyMs, expectedHeading: ready,
      headings: await page.getByRole('heading').allTextContents(), assets, requests: pending, pageErrors: [...pageErrors] };
  } finally {
    await context.close();
  }
}

async function verifyDirectoryTabs(browser) {
  const context = await browser.newContext({ serviceWorkers: 'block' });
  const created = row(1100, 'apprenticeship', 'Synthetic imported learner');
  let applied = 0;
  try {
    await context.route('**/*', async route => {
      const url = new URL(route.request().url());
      if (url.origin !== origin) return route.abort();
      if (url.pathname === '/learner_api/enrolment-users/import/') {
        const dryRun = /name="dryRun"\r\n\r\ntrue/.test(route.request().postData() ?? '');
        if (!dryRun) {
          learners.push(created);
          applied++;
        }
        return route.fulfill({ json: { count: 1, imported: dryRun ? 0 : 1, results: dryRun ? [] : [created], errors: [],
          preview: [{ row: 2, name: created.name, email: created.email, programme: '', cohort: '', group: '' }] } });
      }
      if (!/^\/[a-z_]+_api\//.test(url.pathname)) return route.continue();
      return route.fulfill({ json: responseFor(url)[1] });
    });
    const [writer, reader] = await Promise.all([context.newPage(), context.newPage()]);
    await Promise.all([writer, reader].map(page => page.goto(`${origin}/users`)));
    await reader.getByRole('heading', { name: 'Users (1001)', exact: true }).waitFor();
    await writer.getByRole('button', { name: 'Upload learners' }).click();
    await writer.getByLabel('Completed template').setInputFiles({
      name: 'synthetic.xlsx', mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      buffer: Buffer.from('synthetic fixture'),
    });
    await writer.getByRole('button', { name: 'Validate file' }).click();
    await writer.getByRole('button', { name: 'Import 1 learners' }).waitFor();
    if (applied || !(await reader.getByRole('heading', { name: 'Users (1001)', exact: true }).isVisible())) {
      throw new Error('Validation changed the directory before import.');
    }
    await writer.getByRole('button', { name: 'Import 1 learners' }).click();
    await reader.getByRole('heading', { name: 'Users (1002)', exact: true }).waitFor();
    const marker = await reader.evaluate(() => localStorage.getItem('kbc_directory_changed'));
    if (applied !== 1 || !/^[0-9a-f-]{36}$/i.test(marker ?? '')) throw new Error('Unexpected directory invalidation marker');
    console.log(JSON.stringify({ committedImports: applied, readerTotal: 1002, opaqueStorageSignal: true }));
  } finally {
    await context.close();
  }
}

async function verifyLoadingStates(browser) {
  const learner = { ...account, id: 1, subjectId: 1, subjectType: 'learner', role: 'learner',
    access: '', accesses: [], learnerType: 'apprenticeship', displayName: 'Synthetic learner 1' };
  const employer = { ...account, id: 19, subjectId: 19, subjectType: 'employer', role: 'employer',
    access: '', accesses: [], displayName: 'Synthetic employer' };
  const boardPath = '/learner_api/enrolment-users/1/';
  const programmePath = '/enrolment_api/programme-structure/catalog/programmes/';
  const catalogue = { programmes: [{ id: 'benchmark', name: 'Synthetic catalogue programme', code: 'TEST-1', level: 4,
    status: 'draft', source_system: 'manual', counts: { cohorts: 1, groups: 1, scheduled_modules: 2 } }] };
  const applicationsPath = '/enrolment_api/eligibility-applications/';
  const employerPath = '/learner_api/employer-portal/19/documents/';
  const contractsPath = '/enrolment_api/contracts/admin/';
  const contractTemplatesPath = '/enrolment_api/contracts/admin/templates/';
  const boardDocumentsPath = '/enrolment_api/documents/apprenticeship/1/';
  const profilePath = '/learner_api/account-settings/1/';
  const publicFormPath = '/enrolment_api/public/eligibility-form-layout/';
  const rplPath = '/enrolment_api/programme-suitability/apprenticeship/1/suitability-rpl/';
  const compliancePath = '/learner_api/apprenticeship-agreement/1/';
  const fixtures = new Map([
    [programmePath, catalogue],
    ['/enrolment_api/document-templates/', { results: [], programmes: {}, setupRequired: false }],
    [employerPath, { employer: { id: '19', name: 'Synthetic employer' }, items: [], outstandingTotal: 0 }],
    [contractsPath, { results: [{ id: 'aaaaaaaa-aaaa-4aaa-aaaa-aaaaaaaaaaaa', status: 'draft', revision: 1,
      learner: { id: 1, name: 'Synthetic contract learner' }, organisation: { id: 19, name: 'Synthetic employer' },
      programmeRef: null, updatedAt: '2026-01-01T00:00:00Z' }], count: 26, pages: 2, statuses: ['draft'] }],
    [contractTemplatesPath, { current: null, draft: null, versions: [] }],
    [profilePath, { learnerId: 1, learnerKind: 'apprenticeship',
      profile: { fullName: 'Synthetic account profile', title: 'Mx', pronouns: '', postNominals: '', dateOfBirth: '' },
      contact: { emailAddress: 'account@example.invalid', mobileNumber: '', landlineNumber: '' },
      address: { addressLine1: '', addressLine2: '', addressLine3: '', addressLine4: '', residentialPostcode: '', country: '' },
      editable: { profile: [], contact: [], address: [] }, csrfToken: '' }],
    [compliancePath, { agreement: null, particulars: {}, meta: {} }],
    ['/learner_api/ilr-document/1/', { document: null, learner: {}, meta: {} }],
    ['/learner_api/training-plan-document/1/', { document: null, learner: {}, meta: {} }],
    ['/learner_api/written-agreement/1/', { document: null, learner: {}, meta: {} }],
    [publicFormPath, { layout: null, version: null, workplaceEnabled: false }],
    [rplPath, { report: null, history: [], aiEnabled: false, evidence: {
      learner: { id: '1', name: 'Synthetic learner 1', responsibilities: [] },
      programme: { name: 'Synthetic programme' }, programmeUnderstanding: [],
      programmeSuitability: { status: 'not_started', responses: [] },
      skillsRadar: { status: 'not_started', items: [] },
      evidence: { cv: { status: 'not_provided', documents: [] }, qualifications: { items: [], documents: [] }, plr: {} },
      trainingPlan: { modules: [], plannedHours: null }, limitations: [],
    } }],
    ['/learner_api/organisations/', { count: 0, page: 1, pageSize: 25, results: [] }],
    ['/learner_api/first-session-bookings/', { count: 0, results: [] }],
    ['/learner_api/learner-summary/apprenticeship/1/', { onboardingStatus: 'Submitted' }],
    ['/learner_api/calendar/apprenticeship/1/first-session/',
      { access: 'enrolling', canBook: false, booked: false, caseOwner: null, event: null, startsOn: null }],
    ['/login_api/admin/coach-directory/', { coaches: [] }],
  ]);
  const results = [];
  const failures = [];

  async function check(name, run, { user = account, mobile = false, reducedMotion = 'no-preference' } = {}) {
    const context = await browser.newContext({ serviceWorkers: 'block', reducedMotion,
      viewport: mobile ? { width: 390, height: 844 } : { width: 1440, height: 900 } });
    const page = await context.newPage();
    page.setDefaultTimeout(8500);
    const errors = [];
    const holds = [];
    const requests = [];
    page.on('pageerror', error => errors.push(error.message));
    await context.route('**/*', async route => {
      const url = new URL(route.request().url());
      if (url.origin !== origin) return route.abort();
      if (!/^\/[a-z_]+_api\//.test(url.pathname)) return route.continue();
      requests.push(url.href);
      const hold = holds.find(item => !item.received && item.match(url, route.request().method()));
      let response;
      if (hold) {
        hold.received = true;
        response = await hold.promise;
      }
      const json = url.pathname === '/login_api/me/' ? { user } : fixtures.get(url.pathname)
        ?? successfulReads.get(url.pathname) ?? (replies.has(url.pathname) ? responseFor(url)[1] : undefined);
      const payload = response?.json ?? json;
      await route.fulfill({ status: response?.status ?? (payload ? 200 : 503),
        json: payload ?? { error: 'Synthetic service unavailable' } });
    });
    const hold = match => {
      const entry = { match: typeof match === 'string' ? url => url.pathname === match : match };
      entry.promise = new Promise(resolve => { entry.release = resolve; });
      holds.push(entry);
      return entry;
    };
    const open = path => page.goto(`${origin}${path}`, { waitUntil: 'domcontentloaded' });
    try {
      await run({ page, hold, open, requests });
      assert.deepEqual(errors, []);
      results.push(name);
    } catch (error) {
      failures.push({ name, message: error.message, url: page.url(), errors, requests: requests.map(value => new URL(value).pathname) });
    } finally {
      for (const entry of holds) entry.release();
      await context.close();
    }
  }

  async function visiblePlaceholder(page, label) {
    const status = page.locator('span[role="status"]').and(page.getByText(label, { exact: true }));
    const placeholder = status.locator('..').locator('> .kbc-loading-placeholder');
    await expect(placeholder).toBeVisible();
    assert.equal(await placeholder.getAttribute('aria-hidden'), 'true');
    return placeholder;
  }

  await check('Users cold table, progressive staff, pagination, search retention and empty result', async ({ page, hold, open }) => {
    const initial = hold(url => url.pathname === '/learner_api/enrolment-users/' && url.searchParams.get('directory') === 'users');
    const staffRead = hold('/learner_api/staff-users/');
    await open('/users');
    await expect(page.locator('tbody > tr.kbc-loading-placeholder').first()).toBeVisible();
    await expect(page.locator('#users-directory-table')).toHaveAttribute('aria-busy', 'true');
    initial.release();
    await expect(page.getByText('Synthetic learner 1', { exact: true })).toBeVisible();
    assert.equal(staffRead.received, true);
    staffRead.release();
    const next = hold(url => url.searchParams.get('directory') === 'users' && url.searchParams.get('page') === '2');
    await page.getByRole('button', { name: 'Next page' }).click();
    await expect(page.locator('tbody > tr.kbc-loading-placeholder').first()).toBeVisible();
    next.release();
    await expect(page.getByText('Synthetic learner 9', { exact: true })).toBeVisible();
    const search = hold(url => url.searchParams.get('search') === 'zz-no-user');
    await page.getByRole('search', { name: 'User directory' }).locator('input').fill('zz-no-user');
    await expect(page.getByText('Searching directory…', { exact: true })).toBeVisible();
    await expect(page.getByText('Synthetic learner 9', { exact: true })).toBeVisible();
    await expect(page.locator('#users-directory-table tbody')).toHaveAttribute('inert', '');
    search.release();
    await expect(page.getByText(/no users found|no users match/i).first()).toBeVisible();
  });

  await check('Learner board retry, tab isolation and static mobile skeleton', async ({ page, hold, open }) => {
    const failure = hold(boardPath);
    await open('/users/1');
    const placeholder = await visiblePlaceholder(page, 'Loading profile…');
    const hero = placeholder.locator('.ep-hero');
    assert.equal(await hero.locator('.kbc-skeleton').first().evaluate(el => getComputedStyle(el).animationName), 'none');
    const before = await hero.boundingBox();
    failure.release({ status: 404, json: { error: 'Synthetic board unavailable' } });
    await expect(page.getByRole('alert')).toBeVisible();
    await expect(placeholder).toHaveCount(0);
    const read = hold(boardPath);
    await page.getByRole('button', { name: 'Retry', exact: true }).click();
    await expect(placeholder).toBeVisible();
    read.release();
    await expect(page.getByRole('heading', { name: 'Synthetic learner 1', exact: true })).toBeVisible();
    const after = await page.locator('.ep-hero').boundingBox();
    assert.ok(before && after && Math.abs(before.width - after.width) < 2);
    const documents = hold(boardDocumentsPath);
    await page.getByRole('tab', { name: 'Documents', exact: true }).click();
    await visiblePlaceholder(page, 'Loading documents…');
    await expect(page.getByRole('heading', { name: 'Synthetic learner 1', exact: true })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Review documents', exact: true })).toBeVisible();
    documents.release();
    await expect(page.getByText('Loading documents…', { exact: true })).toHaveCount(0);
    const upload = hold((url, method) => url.pathname === boardDocumentsPath && method === 'POST');
    const refresh = hold((url, method) => url.pathname === boardPath && method === 'GET');
    await page.getByLabel('Signed PDF to upload').setInputFiles({
      name: 'synthetic.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4 synthetic fixture'),
    });
    await expect(page.getByRole('button', { name: 'Uploading…', exact: true })).toBeDisabled();
    await expect(page.getByRole('heading', { name: 'Synthetic learner 1', exact: true })).toBeVisible();
    upload.release({ json: { id: 'synthetic-document' } });
    await expect(page.getByText('Refreshing…', { exact: true })).toBeVisible();
    await expect(page.getByRole('tab', { name: 'Documents', exact: true })).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByRole('heading', { name: 'Uploaded documents', exact: false })).toBeVisible();
    refresh.release();
    await expect(page.getByText('Refreshing…', { exact: true })).toHaveCount(0);
    await page.getByRole('tab', { name: 'Overview', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Contact details', exact: true })).toBeVisible();
  }, { mobile: true, reducedMotion: 'reduce' });

  await check('Wizard cold structure, step navigation and warm Board navigation', async ({ page, hold, open, requests }) => {
    const boardRead = hold(boardPath);
    await open('/users/1/wizard/introduction');
    await visiblePlaceholder(page, 'Loading enrolment…');
    boardRead.release();
    await expect(page.getByRole('heading', { name: 'Welcome', exact: true })).toBeVisible();
    await page.getByRole('tab', { name: 'Skills Radar', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Skills Radar', exact: true })).toBeVisible();
    assert.equal(requests.filter(value => new URL(value).pathname === boardPath).length, 1);
    await page.evaluate(() => {
      window.visibleLoadingFrames = 0;
      const inspect = () => {
        if ([...document.querySelectorAll('.enrolment-details-page .kbc-loading-placeholder')]
          .some(element => getComputedStyle(element).visibility === 'visible')) window.visibleLoadingFrames++;
        requestAnimationFrame(inspect);
      };
      requestAnimationFrame(inspect);
    });
    await page.getByRole('button', { name: 'Close wizard', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Synthetic learner 1', exact: true })).toBeVisible();
    assert.equal(await page.evaluate(() => window.visibleLoadingFrames), 0);
  });

  const builders = [
    ['Eligibility builder', '/users/eligibility-builder', '/enrolment_api/eligibility-form-layout/', 'Loading the eligibility form…', 'Eligibility form builder'],
    ['Wizard builder', '/users/wizard-builder', '/enrolment_api/wizard-layout/', 'Loading the wizard…', 'Steps'],
    ['Programme Structure', '/users/programme-structure', programmePath, 'Loading programmes…', 'Programme Structure'],
    ['Coach directory', '/users/coach-directory', '/login_api/admin/coach-directory/', 'Loading coaches…', 'Coach directory'],
  ];
  for (const [label, path, api, pending, heading] of builders) {
    await check(`${label} cold panel and resolved content`, async ({ page, hold, open }) => {
      const read = hold(api);
      await open(path);
      await visiblePlaceholder(page, pending);
      read.release();
      await expect(page.getByText(pending, { exact: true })).toHaveCount(0);
      await expect(page.getByRole('heading', { name: heading, exact: true }).first()).toBeVisible();
      if (api === programmePath) await expect(page.getByText('Synthetic catalogue programme', { exact: true })).toBeVisible();
      if (label === 'Coach directory') await expect(page.getByText('No coaches found.', { exact: true })).toBeVisible();
    });
  }

  await check('Compliance builder category change and empty document table', async ({ page, hold, open }) => {
    const read = hold('/enrolment_api/document-templates/');
    await open('/users/compliance-documents');
    await page.getByRole('button', { name: 'Compliance Documents' }).click();
    await expect(page.locator('.db-table tbody > tr.kbc-loading-placeholder').first()).toBeVisible();
    await page.getByRole('button', { name: 'Reviews Documents' }).click();
    await expect(page.locator('.db-table')).toHaveAttribute('aria-busy', 'true');
    read.release();
    await expect(page.getByText('No templates in this category.', { exact: true })).toBeVisible();
  });

  await check('Eligibility applications keep previous page inactive through pagination and filters', async ({ page, hold, open }) => {
    const initial = hold(applicationsPath);
    await open('/users/eligibility-applications');
    await visiblePlaceholder(page, 'Loading applications…');
    const item = { id: '1', first_name: 'Synthetic', surname: 'Applicant', work_email: 'applicant@example.invalid' };
    initial.release({ json: { applications: [item], total: 26, page: 1, pageSize: 25 } });
    await expect(page.getByRole('link', { name: 'Synthetic Applicant', exact: true })).toBeVisible();
    const next = hold(applicationsPath);
    await page.getByRole('button', { name: 'Next page' }).click();
    await expect(page.getByText('Updating applications…', { exact: true })).toBeVisible();
    await expect(page.getByText('Synthetic Applicant', { exact: true })).toBeVisible();
    await expect(page.locator('div[aria-busy=true][inert]')).toBeVisible();
    next.release({ json: { applications: [{ ...item, id: '26', surname: 'Last applicant' }], total: 26, page: 2, pageSize: 25 } });
    await expect(page.getByRole('link', { name: 'Synthetic Last applicant', exact: true })).toBeVisible();
    const filter = hold(applicationsPath);
    await page.getByLabel('Assessment status').selectOption('not_eligible');
    await expect(page.getByText('Updating applications…', { exact: true })).toBeVisible();
    filter.release({ json: { applications: [], total: 0, page: 1, pageSize: 25 } });
    await expect(page.getByRole('heading', { name: 'No applications match these filters.' })).toBeVisible();
  });

  await check('Contracts feature-enabled loading, tab switching and pagination', async ({ page, hold, open }) => {
    const initial = hold(contractsPath);
    await open('/users/contracts');
    await visiblePlaceholder(page, 'Loading contracts…');
    await page.getByRole('tab', { name: 'Contract Builder' }).click();
    await visiblePlaceholder(page, 'Loading contract template…');
    initial.release();
    await expect(page.getByText('Loading contract template…', { exact: true })).toHaveCount(0);
    await page.getByRole('tab', { name: 'All Contracts' }).click();
    await expect(page.getByRole('button', { name: /Synthetic contract learner/ })).toBeVisible();
    const pageTwo = hold(contractsPath);
    await page.getByRole('button', { name: 'Next', exact: true }).click();
    await expect(page.getByText('Updating contracts…', { exact: true })).toBeVisible();
    await expect(page.getByText('Synthetic contract learner', { exact: true })).toBeVisible();
    await expect(page.locator('.cos-admin-list')).toHaveAttribute('inert', '');
    pageTwo.release({ json: { results: [], count: 26, pages: 2, statuses: ['draft'] } });
    await expect(page.getByText('No contracts match the search.', { exact: true })).toBeVisible();
  });

  await check('Employer document queue skeleton and empty state', async ({ page, hold, open }) => {
    const read = hold(employerPath);
    await open('/employers/19/documents');
    await visiblePlaceholder(page, 'Loading documents…');
    await expect(page.locator('#documents-title')).toHaveText('All documents');
    read.release();
    await expect(page.getByText(/No documents yet/)).toBeVisible();
  }, { user: employer, mobile: true });

  await check('Learner account settings skeleton and resolved fields', async ({ page, hold, open }) => {
    const read = hold(profilePath);
    await open('/learner/account-settings/about-you');
    await visiblePlaceholder(page, 'Loading your account settings…');
    await expect(page.getByRole('link', { name: 'Back to Account Settings' })).toBeVisible();
    read.release();
    await expect(page.getByRole('heading', { name: 'Synthetic account profile' })).toBeVisible();
  }, { user: learner });

  await check('Learner onboarding shell and step layout', async ({ page, hold, open }) => {
    const read = hold('/enrolment_api/wizard-bootstrap/apprenticeship/1/');
    await open('/learner/onboarding');
    await visiblePlaceholder(page, 'Loading your enrolment…');
    read.release();
    await expect(page.getByRole('heading', { name: 'Welcome', exact: true })).toBeVisible();
  }, { user: learner });

  await check('Learner review form distinguishes loading from a failed read', async ({ page, hold, open }) => {
    const read = hold('/learner_api/reviews/apprenticeship/1/synthetic-review/');
    await open('/learner/onboarding/reviews/synthetic-review');
    await visiblePlaceholder(page, 'Loading the review…');
    read.release({ status: 404, json: { error: 'Synthetic review unavailable' } });
    await expect(page.getByRole('alert')).toHaveText('Synthetic review unavailable');
    await expect(page.getByRole('button', { name: 'Retry', exact: true })).toBeVisible();
  }, { user: learner });

  await check('Learner reviews retain their banner while review cards load', async ({ page, hold, open }) => {
    const read = hold('/learner_api/reviews/apprenticeship/1/onboarding/');
    await open('/learner/onboarding/reviews');
    await visiblePlaceholder(page, 'Loading reviews…');
    await expect(page.getByRole('heading', { name: 'Reviews', exact: true }).first()).toBeVisible();
    read.release();
    await expect(page.getByText('Loading reviews…', { exact: true })).toHaveCount(0);
  }, { user: learner });

  await check('Learner first session shows the permission result after loading', async ({ page, hold, open }) => {
    const read = hold('/learner_api/calendar/apprenticeship/1/first-session/');
    await open('/learner/first-session');
    await visiblePlaceholder(page, 'Loading first learning session…');
    read.release();
    await expect(page.getByRole('heading', { name: 'Sign your compliance documents first', exact: true })).toBeVisible();
  }, { user: learner });

  await check('Learner compliance keeps documents visible during signature-status refresh', async ({ page, hold, open }) => {
    const read = hold(compliancePath);
    await open('/learner/compliance-documents');
    await visiblePlaceholder(page, 'Loading compliance documents…');
    read.release();
    await expect(page.getByRole('heading', { name: 'Apprenticeship Agreement', exact: true })).toBeVisible();
    const refresh = hold(compliancePath);
    await page.evaluate(() => window.dispatchEvent(new Event('learner-pending-signatures-changed')));
    await expect(page.getByText('Refreshing documents…', { exact: true })).toBeVisible();
    await expect(page.getByText('Apprenticeship Agreement', { exact: true }).first()).toBeVisible();
    refresh.release();
    await expect(page.getByText('Refreshing documents…', { exact: true })).toHaveCount(0);
  }, { user: learner });

  await check('RPL tab waits for report evidence while the Board stays visible', async ({ page, hold, open }) => {
    const read = hold(rplPath);
    await open('/users/1?tab=suitability-rpl');
    await visiblePlaceholder(page, 'Loading report evidence…');
    await expect(page.getByRole('heading', { name: 'Synthetic learner 1', exact: true })).toBeVisible();
    read.release();
    await expect(page.getByRole('heading', { name: 'Suitability & RPL Report', exact: true })).toBeVisible();
  });

  await check('Public eligibility form preserves its frame and retries locally', async ({ page, hold, open }) => {
    const read = hold(publicFormPath);
    await open('/apprenticeship_application');
    await visiblePlaceholder(page, 'Loading the application form…');
    read.release({ status: 503, json: { error: 'Synthetic form unavailable' } });
    await expect(page.getByRole('alert')).toHaveText('Synthetic form unavailable');
    await page.getByRole('button', { name: 'Try again' }).click();
    await expect(page.locator('#application-section-title')).toBeVisible();
  }, { mobile: true });

  for (const [pagePath, api, label, empty] of [
    ['/users/organisations', '/learner_api/organisations/', 'Loading organisations…', 'No organisations match your search or filters.'],
    ['/users/first-sessions', '/learner_api/first-session-bookings/', 'Loading results…', 'No first-session bookings yet.'],
  ]) {
    await check(`${pagePath} admin panel distinguishes loading and empty`, async ({ page, hold, open }) => {
      const read = hold(api);
      await open(pagePath);
      await visiblePlaceholder(page, label);
      read.release();
      await expect(page.getByText(empty, { exact: true })).toBeVisible();
    });
  }

  console.log(JSON.stringify({ passed: results, failures, isolation: 'Synthetic responses on loopback only, with external requests blocked.' }, null, 2));
  if (failures.length) process.exitCode = 1;
}

let browser;
try {
  browser = await chromium.launch({ executablePath: resolve(executablePath), args: ['--disable-background-networking'] });
  if (mode === '--directory-tabs') {
    await verifyDirectoryTabs(browser);
  } else if (mode === '--loading-states') {
    await verifyLoadingStates(browser);
  } else if (mode === '--journeys') {
    const journeys = [
      ['/login', 'Login shell', 'Welcome back'], ['/enrollment', 'Administration dashboard', 'Users (1001)'],
      ['/users/1', 'Learner profile', 'Synthetic learner 1'],
      ['/users/1?tab=suitability-rpl', 'Suitability and RPL shell', 'Synthetic learner 1'],
      ['/users/1?tab=documents', 'Documents and evidence shell', 'Compliance documents'],
      ['/users/1/wizard', 'Staff onboarding wizard shell', 'Welcome'],
      ['/users/1/wizard/skills-radar', 'Skills Radar shell', 'Skills Radar'],
      ['/users/programme-structure', 'Programme Structure shell', 'Programme Structure'],
      ['/users/eligibility-builder', 'Eligibility builder shell', 'Eligibility form builder'],
      ['/users/wizard-builder', 'Wizard builder shell', 'Steps'],
      ['/users/compliance-documents', 'Compliance templates shell', 'Documents Builder'],
    ];
    const samples = [];
    for (const journey of journeys) samples.push(await profileJourney(browser, ...journey));
    console.log(JSON.stringify({ scope: 'Fresh browser contexts with synthetic enrolment records; requests absent from fixtures return 503.', samples }, null, 2));
  } else {
  const samples = [];
  for (let trial = 0; trial < 6; trial++) {
    const context = await browser.newContext({ serviceWorkers: 'block', viewport: { width: 1440, height: 900 } });
    await context.addInitScript(() => {
      window.layoutShift = 0;
      const nativeFetch = window.fetch.bind(window);
      window.fetch = async (input, init) => {
        const url = new URL(input instanceof Request ? input.url : String(input), location.href);
        if (url.searchParams.get('directory') !== 'users' || !url.searchParams.get('search')) return nativeFetch(input, init);
        const timestamps = window.searchTimestamps;
        timestamps.request = performance.now();
        const response = await nativeFetch(input, init);
        timestamps.headers = performance.now();
        const nativeJson = response.json.bind(response);
        response.json = async () => {
          const data = await nativeJson();
          timestamps.json = performance.now();
          return data;
        };
        return response;
      };
      new PerformanceObserver(entries => {
        for (const entry of entries.getEntries()) if (!entry.hadRecentInput) window.layoutShift += entry.value;
      }).observe({ type: 'layout-shift', buffered: true });
      new PerformanceObserver(entries => {
        const entry = entries.getEntries().at(-1);
        window.largestPaint = entry.startTime;
        window.largestElement = entry.element?.tagName;
      }).observe({ type: 'largest-contentful-paint', buffered: true });
    });
    const requests = new Map();
    let learnerBytes = 0;
    await context.route('**/*', async route => {
      const url = new URL(route.request().url());
      if (url.origin !== origin) return route.abort();
      if (!/^\/[a-z_]+_api\//.test(url.pathname)) return route.continue();
      const [ms, body] = responseFor(url);
      const key = url.searchParams.get('directory') ?? url.pathname;
      requests.set(key, (requests.get(key) ?? 0) + 1);
      if (url.pathname === '/learner_api/enrolment-users/') learnerBytes += Buffer.byteLength(JSON.stringify(body));
      if (ms) await new Promise(resolve => setTimeout(resolve, ms));
      await route.fulfill({ json: body });
    });
    try {
      const page = await context.newPage();
      await page.goto(`${origin}/users`, { waitUntil: 'domcontentloaded' });
      await page.getByText('Synthetic learner 1', { exact: true }).waitFor();
      const firstRowMs = await page.evaluate(() => performance.now());
      await page.getByRole('heading', { name: 'Users (1001)', exact: true }).waitFor();
      const timings = await page.evaluate(() => ({ completeMs: performance.now(), layoutShift: window.layoutShift,
        lcpMs: window.largestPaint, lcpElement: window.largestElement,
        fcpMs: performance.getEntriesByName('first-contentful-paint')[0]?.startTime,
        js: performance.getEntriesByType('resource').filter(entry => entry.name.endsWith('.js'))
          .reduce((total, entry) => ({ resources: total.resources + 1, bytes: total.bytes + entry.encodedBodySize }), { resources: 0, bytes: 0 }),
      }));
      const initialLearnerBytes = learnerBytes;
      await page.evaluate(() => {
        const timestamps = window.searchTimestamps = { started: performance.now() };
        const input = document.getElementById('users-search');
        input.addEventListener('input', () => { timestamps.input = performance.now(); }, { once: true });
        window.searchReady = new Promise((resolve, reject) => {
          const observer = new MutationObserver(() => {
            const heading = Array.from(document.querySelectorAll('h2')).some(node => node.textContent === 'Users (1)');
            const row = Array.from(document.querySelectorAll('tbody tr')).some(node => node.textContent.includes('Synthetic learner 999'));
            if (heading && row) {
              observer.disconnect();
              clearTimeout(deadline);
              const end = performance.now();
              const start = timestamps.input ?? timestamps.started;
              resolve({ searchMs: end - start, stages: timestamps.json === undefined ? null : {
                inputToRequestMs: timestamps.request - start,
                requestToHeadersMs: timestamps.headers - timestamps.request,
                headersToJsonMs: timestamps.json - timestamps.headers,
                jsonToTableMs: end - timestamps.json,
              } });
            }
          });
          const deadline = setTimeout(() => {
            observer.disconnect();
            reject(new Error('Timed out waiting for the exact search result'));
          }, 8000);
          observer.observe(document.body, { childList: true, characterData: true, subtree: true });
        });
      });
      await page.getByRole('searchbox', { name: 'Search users' }).fill('Synthetic learner 999');
      const search = await page.evaluate(() => window.searchReady);
      const paginated = requests.has('users');
      const standardReads = ['/login_api/me/', '/learner_api/staff-users/', '/learner_api/employers/'];
      if (standardReads.some(path => requests.get(path) !== 1)
        || (paginated ? requests.get('users') !== 2 || requests.get('facets') !== 1 || requests.has('/learner_api/enrolment-users/')
          : requests.get('/learner_api/enrolment-users/') !== 1)) {
        throw new Error(`Unexpected request counts ${JSON.stringify([...requests])}`);
      }
      samples.push({ firstRowMs, ...search, initialLearnerBytes, searchLearnerBytes: learnerBytes - initialLearnerBytes, ...timings });
    } finally {
      await context.close();
    }
  }
  console.log(JSON.stringify({ bundle: relative(fileURLToPath(new URL('..', import.meta.url)), root),
    samples, fixture: '1000 learners, 1 staff, 200/1000/300 ms learner/staff/employer latency. Fresh contexts, routing disables HTTP cache.' }, null, 2));
  }
} finally {
  await browser?.close();
  server.close();
}
