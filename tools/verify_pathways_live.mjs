import { chromium } from '../frontend/node_modules/@playwright/test/index.mjs';
import { mkdirSync, writeFileSync } from 'node:fs';
import assert from 'node:assert/strict';
const folder = 'private/pcp-pathways-screenshots';
mkdirSync(folder, { recursive: true });
const browser = await chromium.launch({ channel: 'chrome', headless: true });
const context = await browser.newContext({ viewport: { width: 1760, height: 1180 } });
await context.addCookies([{ name: process.env.PATHWAY_COOKIE, value: process.env.PATHWAY_TOKEN, domain: '127.0.0.1', path: '/', httpOnly: true, sameSite: 'Lax' }]);
const page = await context.newPage(), errors = [], writes = [];
page.on('pageerror', e => errors.push(e.message));
page.on('dialog', dialog => dialog.accept());
page.on('request', r => { if (/pathways|modules\/draft|publish/.test(r.url()) && r.method() !== 'GET') writes.push(r.url()); });
try {
  await page.goto(`http://127.0.0.1:3001/users/programme-structure?programme=${process.env.PATHWAY_PROGRAMME}&tab=pathways`);
  const region = page.getByRole('region', { name: 'PCP pathways configuration' });
  await region.getByRole('textbox', { name: 'Module name pmp in operational' }).waitFor({ timeout: 120000 });
  await region.getByRole('heading', { name: 'Operational Pathway' }).waitFor();
  await region.screenshot({ path: `${folder}/01-admin-actual-draft.png` });
  const names = await region.getByRole('textbox').count();
  assert.ok(names >= 15);
  assert.equal(await region.getByRole('combobox').count(), 0);
  assert.equal(await region.getByText('Academic module mapping required').count(), 0);
  assert.equal(await region.getByRole('button', { name: 'Add module', exact: true }).count(), 3);
  await region.screenshot({ path: `${folder}/05-add-and-order-actual.png` });
  const operational = region.getByRole('region', { name: 'Operational Pathway' });
  const firstName = operational.getByRole('textbox').first();
  const originalName = await firstName.inputValue();
  await operational.getByRole('button', { name: `Choose existing name for ${originalName}`, exact: true }).click();
  const options = operational.getByRole('list', { name: `Programme Structure names for ${originalName}` });
  const availableNames = await options.getByRole('button').count();
  assert.ok(availableNames > 0);
  await region.screenshot({ path: `${folder}/06-source-names-actual.png` });
  const exactName = await options.getByRole('button').first().locator('span').first().textContent();
  await options.getByRole('button').first().click();
  assert.equal(await firstName.inputValue(), exactName);
  await firstName.fill(originalName); // Restore unsaved input; never save a synthetic mapping.
  // Exercise browser editing only. Persistence is covered against isolated DBs;
  // do not save synthetic names into the real administrator's draft.
  for (const title of ['Operational Pathway', 'Strategic Pathway', 'Chartered Pathway']) {
    const card = region.getByRole('region', { name: title });
    const name = `Unsaved browser verification ${title}`;
    await card.getByRole('button', { name: 'Add module', exact: true }).click();
    await card.getByRole('textbox', { name: 'Module name', exact: true }).fill(name);
    await card.getByRole('button', { name: 'Add', exact: true }).click();
    assert.equal(await card.getByRole('button', { name: `Move ${name} down`, exact: true }).isDisabled(), true);
    await card.getByRole('button', { name: `Move ${name} up`, exact: true }).click();
    const values = await card.getByRole('textbox').evaluateAll(items => items.map(item => item.value));
    assert.equal(values.at(-2), name);
    await card.getByRole('button', { name: `Move ${name} down`, exact: true }).click();
    assert.equal(await card.getByRole('button', { name: `Move ${name} down`, exact: true }).isDisabled(), true);
  }
  await page.goto(`http://127.0.0.1:3001/users/programme-structure?programme=${process.env.PATHWAY_OTHER_PROGRAMME}&tab=overview`);
  const nav = page.getByRole('navigation', { name: 'Programme workspace' });
  await nav.waitFor({ timeout: 60000 });
  assert.equal(await nav.getByRole('button', { name: 'Pathways', exact: true }).count(), 0);
  assert.deepEqual(errors, []); assert.deepEqual(writes, []);
  writeFileSync(`${folder}/actual-admin-results.json`, JSON.stringify({ actualRunningApplication: true, pcpOnly: true, editableModuleNames: names, actualSourceNameOptions: availableNames, explicitNameSelection: true, manualMappingControls: false, addAndReorderAllThreePaths: true, editsDiscardedWithoutSaving: true, writes, javascriptErrors: errors }, null, 2));
  console.log('Actual PCP tab and non-PCP exclusion verified; no draft or publication writes.');
} finally { await browser.close(); }
