import { chromium } from '../frontend/node_modules/@playwright/test/index.mjs';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import assert from 'node:assert/strict';

const input = JSON.parse(readFileSync('private/delivery-dates-running-cases.json', 'utf8'));
const folder = 'private/delivery-dates-running-app';
mkdirSync(folder, { recursive: true });
const browser = await chromium.launch({ channel: 'chrome', headless: true });
const context = await browser.newContext({ viewport: { width: 1650, height: 1150 } });
await context.addCookies([{ name: process.env.DELIVERY_VERIFY_COOKIE_NAME, value: process.env.DELIVERY_VERIFY_COOKIE_TOKEN,
  domain: '127.0.0.1', path: '/', httpOnly: true, sameSite: 'Lax' }]);
const page = await context.newPage();
page.setDefaultTimeout(60000);
const errors = [];
page.on('pageerror', error => errors.push(error.message));
const results = { realApplication: true, mockedRequests: false, syncNow: [], deliveries: [], pageErrors: errors };
const base = 'http://127.0.0.1:3001';
const api = id => `${base}/enrolment_api/programme-structure/catalog/programmes/${id}/`;
const save = () => writeFileSync(`${folder}/results.json`, JSON.stringify(results, null, 2));
try {
  // Exercise the real UI action and real backend; never click Approve Updates.
  for (const programme of input.programmes) {
    await page.goto(`${base}/users/programme-structure?programme=${programme.id}`, { waitUntil: 'domcontentloaded' });
    const responsePromise = page.waitForResponse(response => response.url().endsWith(`/programmes/${programme.id}/lms/check/`) && response.request().method() === 'POST', { timeout: 120000 });
    await page.getByRole('button', { name: 'Sync Now', exact: true }).click();
    const response = await responsePromise;
    const body = await response.json();
    assert.equal(response.status(), 200, `${programme.code}: Sync Now failed`);
    assert.equal(body.session_scheduling?.state, 'ready', `${programme.code}: actual date refresh failed`);
    results.syncNow.push({ programme: programme.code, status: response.status(), ...body.session_scheduling });
    save();
    console.log(JSON.stringify({ actualSyncNow: programme.code, records: body.session_scheduling.records }));
  }
  for (const item of input.deliveries) {
    const response = await context.request.get(`${api(item.programmeId)}deliveries/${item.deliveryId}/session-schedule/`);
    assert.equal(response.status(), 200);
    const schedule = await response.json();
    assert.equal(schedule.state, 'ready');
    assert.equal(schedule.delivery_id, item.deliveryId);
    assert.equal(schedule.group_id, item.groupId);
    assert.equal(new Set(schedule.records.map(record => record.id)).size, schedule.records.length);
    const query = new URLSearchParams({ programme: item.programmeId, cohort: item.cohortId, group: item.groupId, delivery: item.deliveryId });
    const loaded = page.waitForResponse(result => result.url().endsWith(`/deliveries/${item.deliveryId}/session-schedule/`) && result.request().method() === 'GET');
    await page.goto(`${base}/users/programme-structure?${query}`, { waitUntil: 'domcontentloaded' });
    await loaded;
    const pinned = page.locator('#pinned-curriculum');
    await pinned.waitFor();
    const attached = schedule.records.filter(record => record.component_id && record.week_id && record.delivery_date);
    const checked = [];
    // Check every dated pinned component against the real schedule endpoint.
    for (const week of [...new Set(attached.map(record => record.week_number))]) {
      const summary = pinned.locator('summary').filter({ hasText: new RegExp(`^Week ${week}\\b`) });
      if (!await summary.count()) continue;
      if (!await summary.evaluate(element => element.parentElement.open)) await summary.click();
      for (const record of attached.filter(record => record.week_number === week)) {
        await pinned.locator(`time[datetime="${record.delivery_date}"]`).first().waitFor();
        checked.push(record.id);
      }
    }
    assert.equal(await page.getByText('Session delivery dates are awaiting setup.', { exact: true }).count(), 0);
    const screenshot = `${folder}/${item.family}-${item.cohort.replace(/[^a-z0-9]/gi, '-')}-${item.group.replace(/[^a-z0-9]/gi, '-')}-${item.deliveryId.slice(0, 8)}.png`;
    await page.screenshot({ path: screenshot, fullPage: true });
    const result = { ...item, apiState: schedule.state, records: schedule.records.length, datedComponentsChecked: checked.length,
      unavailableLabels: await pinned.getByText('Delivery date unavailable', { exact: true }).count(), screenshot };
    if (item.family === 'planning' && item.cohort === 'Feb 2027' && item.group === 'Group 1') {
      const expected = ['2027-02-02', '2027-02-09', '2027-02-16', '2027-02-23', '2027-03-02', '2027-03-09'];
      assert.ok(expected.every(value => attached.some(record => record.delivery_date === value)));
      result.sixReferenceDatesVerified = true;
    }
    results.deliveries.push(result);
    save();
    console.log(JSON.stringify({ actualPage: item.module, cohort: item.cohort, group: item.group, datedComponentsChecked: checked.length }));
  }
  assert.deepEqual(errors, []);
  results.complete = true;
  save();
} catch (error) {
  results.failure = error.message;
  await page.screenshot({ path: `${folder}/failure.png`, fullPage: true }).catch(() => {});
  save();
  throw error;
} finally { await browser.close(); }
