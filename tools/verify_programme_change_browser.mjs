import { chromium } from '../frontend/node_modules/@playwright/test/index.mjs';
import { mkdirSync, writeFileSync } from 'node:fs';
import assert from 'node:assert/strict';
const folder = 'private/programme-change-screenshots';
mkdirSync(folder, { recursive: true });
const browser = await chromium.launch({ channel: 'chrome', headless: true });
const context = await browser.newContext({ viewport: { width: 1650, height: 1100 } });
const page = await context.newPage();
const errors = [], httpErrors = [], transportErrors = [], actions = [], progressChecks = [];
const assessmentUrl = 'http://127.0.0.1:8041/enrolment_api/programme-suitability/apprenticeship/7101/';
async function verifyProgress(stage, done) {
  // The standard wizard keeps the mandatory ILR step even in this compact
  // fixture layout. It remains incomplete and is never filled by this test.
  const expected = `${done} of 4 steps complete`;
  await page.getByText(expected, { exact: true }).waitFor({ timeout: 30000 });
  const rail = page.getByRole('tablist', { name: 'Enrolment steps' }).locator('..');
  const percent = `${Math.round(done / 4 * 100)}%`;
  assert((await rail.innerText()).includes(percent));
  progressChecks.push({ stage, complete: done, total: 4, percent });
}
page.on('pageerror', error => errors.push(error.message));
page.on('response', response => { if (response.status() >= 400) httpErrors.push({ path: new URL(response.url()).pathname, status: response.status() }); });
await page.route(/\/(?:[a-z_]+_api|__fixture__)\//, async route => {
  const url = new URL(route.request().url());
  url.port = '8041';
  try { await route.fulfill({ response: await route.fetch({ url: url.toString() }) }); }
  catch (error) {
    transportErrors.push({ path: url.pathname, error: error.message });
    await route.fulfill({ status: 503, json: { error: 'Isolated fixture server unavailable.' } });
  }
});
try {
  const original = await (await context.request.get(assessmentUrl)).json();
  await page.goto('http://127.0.0.1:3001/learner/onboarding/programme-suitability');
  await page.getByRole('button', { name: 'Change Programme', exact: true }).waitFor({ timeout: 90000 });
  const previewButton = await page.getByRole('button', { name: 'Preview Assessment', exact: true }).boundingBox();
  const changeButton = await page.getByRole('button', { name: 'Change Programme', exact: true }).boundingBox();
  assert(Math.abs(previewButton.y - changeButton.y) < 3 && changeButton.x > previewButton.x);
  await page.getByRole('button', { name: 'Change Programme', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Change Programme' });
  await dialog.getByRole('radio', { name: /Marketing Manager/ }).waitFor({ timeout: 30000 });
  await dialog.screenshot({ path: `${folder}/01-change-programme-modal-isolated.png` });
  await dialog.getByRole('radio', { name: /Marketing Manager/ }).check();
  await dialog.getByRole('checkbox').check();
  await dialog.getByRole('button', { name: 'Confirm programme change' }).click();
  await page.getByText('Your confirmed programme has been updated', { exact: true }).waitFor({ timeout: 60000 });
  const changed = await (await context.request.get(assessmentUrl)).json();
  for (const key of ['responses', 'result', 'recommendedProgramme', 'confirmedAt', 'originalPreference']) {
    assert.deepEqual(changed[key], original[key], `Original assessment ${key} changed`);
  }
  assert.equal(changed.selectedProgramme, 'MM_L6');
  await verifyProgress('after programme change', 1);
  assert((await page.getByRole('tab', { name: 'Programme Suitability', exact: true }).innerText()).includes('Complete'));
  assert(!(await page.getByRole('tab', { name: 'Skills Radar', exact: true }).innerText()).includes('Complete'));
  await page.reload();
  await verifyProgress('after programme change reload', 1);
  actions.push('Programme change confirmed through real backend service in isolated SQLite');
  await page.screenshot({ path: `${folder}/02-updated-programme-suitability-isolated.png` });
  await page.getByRole('link', { name: 'Continue to Skills Radar' }).click();
  await page.getByRole('tab', { name: 'Skills Radar', exact: true, selected: true }).waitFor();
  await page.getByRole('heading', { name: 'Your prior knowledge by module', exact: true }).waitFor({ timeout: 60000 });
  await page.screenshot({ path: `${folder}/03-reset-skills-radar-isolated.png` });
  const text = await page.locator('body').innerText();
  assert(text.includes('0 of') || text.includes('not yet rated') || text.includes('0/'));
  actions.push('New programme Skills Radar rendered without old answers');
  // Complete only the isolated learner's fixture answers to inspect downstream
  // rendering. This endpoint exists solely in the offline verification server.
  const completed = await context.request.get('http://127.0.0.1:8041/__fixture__/complete-new-radar/');
  assert(completed.ok());
  await page.reload();
  await page.getByRole('heading', { name: 'Your prior knowledge by module', exact: true }).waitFor({ timeout: 60000 });
  const review = page.getByRole('button', { name: 'Confirm Skills Radar review' });
  if (await review.count()) await review.click();
  await page.getByRole('tab', { name: 'Your Modules', exact: true }).click();
  await page.getByRole('heading', { name: 'Module Timeline', exact: true }).waitFor({ timeout: 60000 });
  const moduleReview = page.getByRole('button', { name: 'Confirm Your Modules review', exact: true });
  if (await moduleReview.count()) {
    await moduleReview.click();
    await moduleReview.waitFor({ state: 'hidden' });
  }
  await verifyProgress('new Skills Radar and module review acknowledged', 3);
  await page.screenshot({ path: `${folder}/04-rebuilt-your-modules-isolated.png` });
  const calendar = await context.request.get('http://127.0.0.1:8041/enrolment_api/programme-suitability/apprenticeship/7101/personal-learning-calendar/');
  const value = await calendar.json();
  assert.equal(value.status, 'ready');
  assert.equal(value.academic.programmeName, 'Marketing Manager Level 6');
  assert(!Object.keys(value.preferences).length);
  assert(value.events.filter(e => e.type === 'teaching').length > 0);
  assert(value.events.filter(e => e.type === 'teaching').every(e => e.source === 'programme_structure'));
  assert(!value.events.some(e => e.deliveryId === 'old-delivery'));
  // Store fresh unverified preferences through the existing real calendar API.
  // No external calendar/booking provider is configured in this fixture.
  const preferences = {}, used = new Map();
  for (const requirement of value.requirements) {
    const dates = requirement.type === 'coaching' ? requirement.dates.filter(date => date.endsWith('-22')) : requirement.dates;
    let chosen;
    for (const date of dates) {
      for (const option of requirement.options[date] ?? []) {
        if (requirement.type === 'coaching' && option.time !== '11:30') continue;
        const [hour, minute] = option.time.split(':').map(Number);
        const start = hour * 60 + minute, end = start + requirement.minutes;
        if ((used.get(date) ?? []).some(([a, b]) => start < b && end > a)) continue;
        chosen = { date, time: option.time };
        used.set(date, [...(used.get(date) ?? []), [start, end]]); break;
      }
      if (chosen) break;
    }
    assert(chosen, `No isolated preference slot for ${requirement.id}`);
    preferences[requirement.id] = chosen;
  }
  const calendarUrl = 'http://127.0.0.1:8041/enrolment_api/programme-suitability/apprenticeship/7101/personal-learning-calendar/';
  let savedResponse;
  for (let attempt = 0; attempt < 3; attempt++) {
    const latest = await (await context.request.get(calendarUrl)).json();
    savedResponse = await context.request.post(calendarUrl, { data: { action: 'save', preferences, monthlyDay: 22, monthlyTime: '11:30', revision: latest.revision, contextKey: latest.contextKey } });
    if (savedResponse.status() !== 409) break; // Concurrent UI reconciliation is correctly rejected.
  }
  assert(savedResponse.ok(), await savedResponse.text());
  const saved = await savedResponse.json();
  assert.equal(Object.keys(saved.preferences).length, value.requirements.length);
  assert(Object.values(saved.preferences).every(preference => preference.status === 'unverified_preference'));
  const persisted = await (await context.request.get(calendarUrl)).json();
  assert.deepEqual(persisted.preferences, saved.preferences);
  await page.reload();
  await page.getByRole('heading', { name: 'Module Timeline', exact: true }).waitFor({ timeout: 60000 });
  await verifyProgress('new assessments and preferences completed after reload', 3);
  actions.push('New module timeline/calendar persist after reload; old preferences excluded');
  actions.push('Fresh monthly coaching and progress review preferences saved and reloaded through existing calendar service');
  const calendarRegion = page.getByRole('region', { name: 'Your Personal Learning Calendar', exact: true });
  await calendarRegion.waitFor({ timeout: 30000 });
  await calendarRegion.screenshot({ path: `${folder}/06-new-calendar-preferences-isolated.png` });
  const report = { isolatedLearner: true, database: 'in-memory SQLite only', realFeatureBackend: true,
    fixtureAdapters: ['authentication', 'bootstrap', 'publication read for SQLite', 'unrelated services'], actions, progressChecks,
    originalAssessmentPreserved: true, buttonBesidePreview: true, pageErrors: errors, httpErrors, transportErrors,
    programme: value.academic.programmeName, teachingSessions: value.events.filter(e => e.type === 'teaching').length,
    coaching: value.requirements.filter(e => e.type === 'coaching').length, reviews: value.requirements.filter(e => e.type === 'progress').length };
  writeFileSync(`${folder}/results.json`, JSON.stringify(report, null, 2));
  assert.deepEqual(errors, []);
  assert.deepEqual(httpErrors, []);
  assert.deepEqual(transportErrors, []);
  console.log(JSON.stringify(report));
} catch (error) {
  await page.screenshot({ path: `${folder}/failure.png` });
  writeFileSync(`${folder}/failure.json`, JSON.stringify({ error: error.message, url: page.url(), pageErrors: errors, httpErrors, body: (await page.locator('body').innerText()).slice(-1800) }, null, 2));
  throw error;
} finally { await browser.close(); }
