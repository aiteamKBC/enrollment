import { chromium } from '../frontend/node_modules/@playwright/test/index.mjs';
import { mkdirSync, writeFileSync } from 'node:fs';
import assert from 'node:assert/strict';
const folder = 'private/programme-change-screenshots';
mkdirSync(folder, { recursive: true });
const browser = await chromium.launch({ channel: 'chrome', headless: true });
const context = await browser.newContext({ viewport: { width: 1650, height: 1100 } });
await context.addCookies([{ name: process.env.CHANGE_COOKIE, value: process.env.CHANGE_TOKEN, domain: '127.0.0.1', path: '/', httpOnly: true, sameSite: 'Lax' }]);
const page = await context.newPage();
const changeWrites = [];
page.on('request', request => { if (request.url().includes('/programme-change/') && request.method() !== 'GET') changeWrites.push(request.method()); });
try {
  await page.goto('http://127.0.0.1:3001/learner/onboarding/programme-suitability');
  await page.getByRole('button', { name: 'Change Programme', exact: true }).click({ timeout: 90000 });
  const dialog = page.getByRole('dialog', { name: 'Change Programme' });
  const warning = dialog.getByRole('alert');
  await warning.waitFor({ timeout: 30000 });
  const message = await warning.innerText();
  assert.match(message, /finalised|authoritative|administrator/i);
  assert.equal(await dialog.getByRole('button', { name: 'Confirm programme change' }).count(), 0);
  await dialog.screenshot({ path: `${folder}/05-actual-protected-rpl-report.png` });
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  assert.deepEqual(changeWrites, []);
  writeFileSync(`${folder}/actual-protected-results.json`, JSON.stringify({ actualRunningApp: true, finalisedReportProtected: true, message, programmeWrites: changeWrites }, null, 2));
  console.log('Actual learner programme-change modal correctly requires administrator review; no programme write performed.');
} finally { await browser.close(); }
