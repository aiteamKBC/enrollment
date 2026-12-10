// Real running page and saved private draft; all edits stay in this isolated browser.
import { chromium } from '../frontend/node_modules/@playwright/test/index.mjs';
import { mkdirSync, writeFileSync } from 'node:fs';
import assert from 'node:assert/strict';
const folder = 'private/pcp-pathways-screenshots';
mkdirSync(folder, { recursive: true });
const browser = await chromium.launch({ channel: 'chrome', headless: true });
const context = await browser.newContext({ viewport: { width: 2400, height: 1700 } });
await context.addCookies([{ name: process.env.PATHWAY_COOKIE, value: process.env.PATHWAY_TOKEN, domain: '127.0.0.1', path: '/', httpOnly: true, sameSite: 'Lax' }]);
const page = await context.newPage(), errors = [], writes = [];
page.on('pageerror', error => errors.push(error.message));
page.on('request', request => { if (/pathways|modules\/draft|publish/.test(request.url()) && request.method() !== 'GET') writes.push(request.url()); });
try {
  await page.goto('http://127.0.0.1:3001/users/wizard-builder?step=programme-suitability&programme=PCP_L6');
  await page.getByRole('tab', { name: 'Programme Modules', exact: true }).click({ timeout: 60000 });
  console.log('Programme Modules tab opened.');
  const admin = page.getByRole('region', { name: 'Programme Modules configuration', exact: true });
  await admin.getByText(/Pathways loaded from Programme Structure/).waitFor({ timeout: 90000 });
  console.log('Programme Structure pathways loaded automatically.');
  const preview = admin.getByRole('region', { name: 'Modules draft preview' });
  const expected = JSON.parse(process.env.PATHWAY_SOURCE_EXPECTED);
  for (const path of expected) {
    await preview.getByRole('radio', { name: path.title, exact: true }).check();
    const card = preview.getByRole('region', { name: path.title, exact: true });
    for (const name of path.modules) assert.equal(await card.getByText(name, { exact: true }).count(), 1);
  }
  assert.equal(await preview.getByRole('checkbox').count(), 0);
  assert.equal(await admin.getByRole('button', { name: /Review PCP draft rules|Load saved modules draft|Save Draft/ }).count(), 0);
  assert.equal(await preview.getByText(/Target credits|optional modules|Select 6 credits/).count(), 0);
  await preview.screenshot({ path: `${folder}/09-whole-pathways-builder-actual.png` });
  await page.reload();
  await page.getByRole('tab', { name: 'Programme Modules', exact: true }).click({ timeout: 60000 });
  await admin.getByText(/Pathways loaded from Programme Structure/).waitFor({ timeout: 90000 });
  assert.equal(await admin.getByRole('radio').count(), 3);
  assert.deepEqual(errors, []); assert.deepEqual(writes, []);
  writeFileSync(`${folder}/whole-pathway-builder-results.json`, JSON.stringify({ actualRunningApplication: true, automaticSourceLoadAndReload: true, sourcePaths: expected, noModuleCheckboxesOrCreditControls: true, writes, javascriptErrors: errors }, null, 2));
  console.log('Actual builder automatically loads complete paths and survives reload. No saves or publication.');
} catch (error) {
  await page.screenshot({ path: `${folder}/whole-pathways-failure.png` });
  throw error;
} finally { await browser.close(); }
