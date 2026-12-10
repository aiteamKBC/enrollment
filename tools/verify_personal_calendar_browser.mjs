import { chromium } from '../frontend/node_modules/@playwright/test/index.mjs';
import { mkdirSync, writeFileSync } from 'node:fs';
import assert from 'node:assert/strict';

const directory = 'private/personal-calendar-verification';
mkdirSync(directory, { recursive: true });
const browser = await chromium.launch({ channel: 'chrome', headless: true });
const page = await browser.newPage({ viewport: { width: 1510, height: 1100 } });
const errors = [];
page.on('pageerror', error => errors.push(error.message));
const mutations = [];
page.on('request', request => { if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(request.method())) mutations.push(request.url().split('?')[0]); });
try {
  await page.goto('http://127.0.0.1:3001/personal-calendar-preview', { waitUntil: 'networkidle' });
  await page.getByRole('heading', { name: 'Your Personal Learning Calendar' }).waitFor();
  const main = page.getByRole('main');
  await main.screenshot({ path: `${directory}/01-provisional-your-modules.png` });
  assert.equal(await page.getByRole('columnheader', { name: 'Monday' }).count(), 1);
  await page.getByRole('button', { name: 'Week', exact: true }).click();
  assert.equal(await page.getByRole('gridcell').count(), 7);
  await page.getByRole('button', { name: 'Month', exact: true }).click();
  await page.getByRole('button', { name: /^Marketing Impact and Planning, / }).first().click();
  await page.getByRole('dialog').waitFor();
  await page.getByRole('button', { name: 'Close event details' }).click();
  await page.getByRole('button', { name: 'standard', exact: true }).click();
  await page.getByText('Approved learning schedule', { exact: true }).waitFor();
  await main.screenshot({ path: `${directory}/02-no-prior-learning-restored.png` });
  await page.getByRole('button', { name: 'reduced', exact: true }).click();
  await main.screenshot({ path: `${directory}/03-approved-exemption.png` });
  await page.getByRole('button', { name: 'rescheduling', exact: true }).click();
  await page.getByText('Your learning schedule has been updated', { exact: true }).waitFor();
  assert.ok(await page.getByText('Needs rescheduling', { exact: true }).count());
  await main.screenshot({ path: `${directory}/04-preferences-need-rescheduling.png` });
  await page.getByRole('button', { name: 'Review updated schedule', exact: true }).click();
  assert.equal(await page.getByRole('checkbox', { name: 'Show outstanding preferences only' }).isChecked(), true);
  await page.getByLabel('Day of each month').selectOption('21');
  await page.getByLabel('Preferred time (UK)').selectOption('12:00');
  await page.getByRole('button', { name: 'Save meeting preferences' }).click();
  await page.getByText('Synthetic preferences saved in preview memory only.', { exact: true }).waitFor();
  await page.setViewportSize({ width: 430, height: 932 });
  await main.screenshot({ path: `${directory}/05-mobile.png` });
  assert.deepEqual(errors, []); assert.deepEqual(mutations, []);
  writeFileSync(`${directory}/browser-results.json`, JSON.stringify({ syntheticOnly: true, monthWeekNavigation: true,
    eventDetails: true, authoritativeOutcomePresentations: true, explicitPreferenceChange: true, externalMutations: mutations, pageErrors: errors }, null, 2));
  console.log('Browser verification passed: 5 synthetic screenshots, month/week, details, outcomes and explicit preference save; no mutations.');
} finally { await browser.close(); }
