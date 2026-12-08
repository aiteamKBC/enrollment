import { chromium } from '../frontend/node_modules/@playwright/test/index.mjs';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import assert from 'node:assert/strict';
const item = JSON.parse(readFileSync('private/personal-calendar-running-case.json', 'utf8'));
const folder = process.env.CALENDAR_VERIFY_FOLDER || 'private/personal-calendar-running-app';
mkdirSync(folder, { recursive: true });
const browser = await chromium.launch({ channel: 'chrome', headless: true });
const context = await browser.newContext({ viewport: { width: 1550, height: 1100 } });
await context.addCookies([{ name: process.env.CALENDAR_VERIFY_COOKIE_NAME, value: process.env.CALENDAR_VERIFY_COOKIE_TOKEN,
  domain: '127.0.0.1', path: '/', httpOnly: true, sameSite: 'Lax' }]);
const page = await context.newPage();
page.setDefaultTimeout(65000);
const errors = [], writes = [];
page.on('pageerror', error => errors.push(error.message));
page.on('request', request => { if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) writes.push({ method: request.method(), path: new URL(request.url()).pathname }); });
const base = 'http://127.0.0.1:3001';
const api = `${base}/enrolment_api/programme-suitability/${item.kind}/${item.learnerId}/personal-learning-calendar/`;
try {
  const response = await context.request.get(api);
  assert.equal(response.status(), 200);
  const data = await response.json();
  assert.equal(data.status, 'ready');
  const teaching = data.events.filter(event => event.type === 'teaching');
  writeFileSync(`${folder}/review-diagnostic.json`, JSON.stringify({ reviews: data.requirements.filter(r => r.type === 'progress'), pending: data.pendingRequirementIds, preferences: data.preferences, scheduleUpdated: data.scheduleUpdated, academic: data.academic, summary: data.changeSummary }, null, 2));
  assert.deepEqual(teaching.map(e => ({ id: e.id, date: e.date, start: e.start, end: e.end, deliveryId: e.deliveryId })), item.expected);
  assert.equal(new Set(teaching.map(e => e.id)).size, teaching.length);
  assert(teaching.every(e => e.source === 'programme_structure'));
  assert(data.requirements.every(r => Object.values(r.options).flat().every(slot => !slot.verified)));
  await page.goto(`${base}/users/${item.learnerId}/wizard/your-modules`, { waitUntil: 'domcontentloaded' });
  const calendar = page.getByRole('region', { name: 'Your Personal Learning Calendar', exact: true });
  await calendar.waitFor();
  const month = calendar.getByLabel('Calendar month and year');
  let coachingVerification;
  if (process.env.COACHING_VERIFY === '1') {
    const monthly = data.requirements.filter(row => row.type === 'coaching');
    const firstStart = data.academic.deliveries.map(row => row.start).sort()[0];
    assert.equal(data.coachingPeriod.start, firstStart);
    assert.equal(data.academic.period.start, '2027-01-15');
    assert.equal(data.coachingPeriod.start, '2027-02-01');
    assert.equal(data.coachingPeriod.end, '2028-01-31');
    assert.equal(monthly.length, 12);
    assert.equal(monthly[0].month, '2027-02');
    assert.equal(monthly.at(-1).month, '2028-01');
    assert(monthly.every(row => row.dates.every(day => day >= firstStart && day <= data.coachingPeriod.end && Number(day.slice(-2)) >= 20)));
    assert.equal(await month.locator('option[value="2027-01-01"]').count(), 0);
    assert.equal(data.preferences['coaching:2027-01']?.status, 'superseded');
    assert(!data.events.some(event => event.id === 'coaching:2027-01'));
    assert.equal(data.requirements.filter(row => row.type === 'progress').length, 4);
    assert(data.monthlyDays.every(day => day.months === 12));
    const coachingCard = page.locator('.plc-coaching-card');
    assert.match(await coachingCard.innerText(), /12 applicable future months/);
    await coachingCard.locator('summary').filter({ hasText: 'Preview all monthly preferences' }).click();
    const preview = await coachingCard.locator('details').innerText();
    assert(!preview.includes('2027-01:'));
    assert(preview.includes('2027-02:') && preview.includes('2028-01:'));
    await page.setViewportSize({ width: 1650, height: 1800 });
    await coachingCard.scrollIntoViewIfNeeded();
    await coachingCard.screenshot({ path: `${folder}/07-twelve-month-coaching-preferences.png` });
    const options = await coachingCard.getByLabel('Preferred time (UK)').locator('option').allTextContents();
    assert(!options.some(text => text.includes('13 months')));
    const reloaded = await context.request.get(api);
    const again = await reloaded.json();
    assert.deepEqual(again.preferences, data.preferences);
    assert.deepEqual(again.coachingPeriod, data.coachingPeriod);
    coachingVerification = { start: firstStart, end: data.coachingPeriod.end, count: monthly.length,
      months: monthly.map(row => row.month), januaryExcludedFromCalendarAndPreview: true,
      oldJanuaryStatus: data.preferences['coaching:2027-01'].status, persistedAfterRead: true,
      timeDropdownOptions: options };
  }
  await month.selectOption(teaching[0].date.slice(0, 7) + '-01');
  await calendar.scrollIntoViewIfNeeded();
  const visibleTeaching = calendar.locator('button.plc-teaching');
  assert(await visibleTeaching.count() > 0);
  await calendar.screenshot({ path: `${folder}/01-your-modules-calendar-month.png` });
  await visibleTeaching.first().click();
  await page.getByRole('dialog').waitFor();
  await page.screenshot({ path: `${folder}/02-real-session-details.png` });
  await page.getByRole('button', { name: 'Close event details' }).click();
  await calendar.getByRole('button', { name: 'Week', exact: true }).click();
  assert.equal(await calendar.getByRole('gridcell').count(), 7);
  await calendar.screenshot({ path: `${folder}/03-your-modules-calendar-week.png` });
  await page.getByRole('heading', { name: 'Monthly Coaching Meetings', exact: true }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${folder}/04-support-preferences-readonly.png` });
  const reviews = page.locator('.plc-progress-card');
  await page.setViewportSize({ width: 1650, height: 2300 });
  await reviews.scrollIntoViewIfNeeded();
  await reviews.screenshot({ path: `${folder}/05-progress-reviews.png` });
  const displayedReviews = await reviews.locator('.plc-review-row strong').allTextContents();
  assert.equal(displayedReviews.length, data.requirements.filter(row => row.type === 'progress').length);
  for (const delivery of data.academic.deliveries) {
    const required = data.requirements.filter(row => row.type === 'progress' && row.deliveryId === delivery.id);
    assert.equal(required.length, 2);
    for (let ordinal = 0; ordinal < required.length; ordinal++) {
      const start = new Date(delivery.start + 'T12:00:00Z');
      const first = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + (ordinal === 0 ? 1 : 3), 1));
      assert.equal(required[ordinal].windowStart, first.toISOString().slice(0, 10));
    }
  }
  assert.equal(await reviews.getByText(/academic equivalence pending assessor review/).count(), data.requirements.filter(row => row.type === 'progress' && row.equivalencePending).length);
  writeFileSync(`${folder}/displayed-reviews.json`, JSON.stringify(displayedReviews, null, 2));
  const contingent = reviews.locator('details').filter({ has: page.locator('summary', { hasText: 'Contingent reviews for provisionally omitted modules' }) });
  if (await contingent.count()) {
    await contingent.locator('summary').click();
    await contingent.scrollIntoViewIfNeeded();
    await contingent.screenshot({ path: `${folder}/06-contingent-reviews.png` });
  }
  assert.equal(errors.length, 0, JSON.stringify(errors));
  assert.equal(writes.filter(r => /personal-learning-calendar|your-modules|extended-ilr|suitability-rpl/.test(r.path)).length, 0, JSON.stringify(writes));
  const result = { realApplication: true, mockedRequests: false, teachingSessions: teaching.length,
    duplicateSessions: 0, academicStatus: data.academic.status, sessionCoverageComplete: data.sessionCoverageComplete,
    monthWeekAndDetailsVerified: true, sharedLearnerWrites: false, pageErrors: errors, requests: writes };
  result.progressReviews = displayedReviews.length;
  result.contingentReviews = data.contingentRequirements.length;
  if (coachingVerification) result.coaching = coachingVerification;
  writeFileSync(`${folder}/results.json`, JSON.stringify(result, null, 2));
  console.log(JSON.stringify(result));
} catch (error) {
  await page.screenshot({ path: `${folder}/failure.png` }).catch(() => {});
  writeFileSync(`${folder}/failure.json`, JSON.stringify({ message: error.message, errors, writes, url: page.url() }, null, 2));
  throw error;
} finally { await browser.close(); }
