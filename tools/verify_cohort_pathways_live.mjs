import { chromium } from '../frontend/node_modules/@playwright/test/index.mjs';
import { mkdirSync, writeFileSync } from 'node:fs';
import assert from 'node:assert/strict';
const folder = 'private/cohort-pathways-screenshots';
mkdirSync(folder, { recursive: true });
const browser = await chromium.launch({ channel: 'chrome', headless: true });
const context = await browser.newContext({ viewport: { width: 1920, height: 1440 } });
await context.addCookies([{ name: process.env.PATHWAY_COOKIE, value: process.env.PATHWAY_TOKEN, domain: '127.0.0.1', path: '/', httpOnly: true, sameSite: 'Lax' }]);
const page = await context.newPage(), errors = [], writes = [], checks = [];
page.on('pageerror', e => errors.push(e.message));
page.on('request', r => { if (/pathways|modules\/draft|publish/.test(r.url()) && r.method() !== 'GET') writes.push(r.url()); });
const base = `http://127.0.0.1:3001/users/programme-structure?programme=${process.env.PATHWAY_PROGRAMME}&tab=cohorts`;
async function ready(locator) {
  try { await locator.waitFor({ timeout: 20000 }); }
  catch {
    const retry = page.getByText('Try again', { exact: true });
    if (await retry.isVisible()) await retry.click();
    await locator.waitFor({ timeout: 90000 });
  }
}
try {
  await page.goto(base);
  await ready(page.getByRole('navigation', { name: 'Programme workspace' }));
  console.log('Programme navigation verified.');
  assert.equal(await page.getByRole('navigation', { name: 'Programme workspace' }).getByRole('button', { name: 'Pathways', exact: true }).count(), 0);
  for (const cohort of JSON.parse(process.env.PATHWAY_COHORTS)) {
    await page.goto(`${base}&cohort=${cohort.id}`);
    const tabs = page.getByRole('navigation', { name: 'Cohort sections' });
    await ready(tabs.getByRole('button', { name: 'Groups', exact: true }));
    console.log(`${cohort.name}: groups loaded.`);
    assert.equal(await tabs.getByRole('button', { name: 'Groups', exact: true }).getAttribute('aria-current'), 'page');
    await page.getByRole('heading', { name: 'Groups', exact: true }).waitFor();
    await tabs.getByRole('button', { name: 'Pathways', exact: true }).click();
    const editor = page.getByRole('region', { name: 'PCP pathways configuration' });
    await editor.getByRole('textbox', { name: 'Module name pmp in operational' }).waitFor({ timeout: 90000 });
    assert.equal(await editor.getByRole('heading', { level: 3 }).count(), 3);
    assert.equal(await editor.getByText('All modules included', { exact: true }).count(), 0);
    const filename = cohort.name.toLowerCase().replaceAll(' ', '-');
    await page.screenshot({ path: `${folder}/${filename}-pathways-actual.png` });
    const path = editor.getByRole('region', { name: 'Operational Pathway', exact: true });
    await path.getByRole('button', { name: /Map .* from this cohort/ }).first().click();
    const list = path.getByRole('list', { name: /Cohort modules for/ });
    assert.equal(await list.getByRole('listitem').count(), cohort.options.length);
    for (const option of cohort.options) await list.locator(`[data-module-id="${option.moduleId}"]`).getByText(option.name, { exact: true }).waitFor();
    await page.screenshot({ path: `${folder}/${filename}-picker-actual.png` });
    await page.reload();
    await editor.getByRole('textbox', { name: 'Module name pmp in operational' }).waitFor({ timeout: 90000 });
    assert.equal(await tabs.getByRole('button', { name: 'Pathways', exact: true }).getAttribute('aria-current'), 'page');
    await tabs.getByRole('button', { name: 'Groups', exact: true }).click();
    await page.getByRole('heading', { name: 'Groups', exact: true }).waitFor();
    checks.push({ cohort: cohort.name, distinctAcademicChoices: cohort.options.length, groupsDefault: true, reloadAndNavigation: true });
  }
  assert.deepEqual(errors, []); assert.deepEqual(writes, []);
  writeFileSync(`${folder}/live-results.json`, JSON.stringify({ actualRunningApplication: true, checks, errors, writes }, null, 2));
  console.log(JSON.stringify(checks));
} catch (e) { await page.screenshot({ path: `${folder}/failure.png` }); throw e; }
finally { await browser.close(); }
