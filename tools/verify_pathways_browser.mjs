import { chromium } from '../frontend/node_modules/@playwright/test/index.mjs';
import { mkdirSync, writeFileSync } from 'node:fs';
import assert from 'node:assert/strict';
const cohortPathways = process.argv.includes('--cohort-pathways');
const port = cohortPathways ? '8043' : '8042';
const folder = cohortPathways ? 'private/cohort-pathways-screenshots' : 'private/pcp-pathways-screenshots';
const wholePathway = process.argv.includes('--whole-pathway');
const verifyProgress = process.argv.includes('--step-progress');
if (verifyProgress) mkdirSync('private/wizard-progress-screenshots', { recursive: true });
mkdirSync(folder, { recursive: true });
const browser = await chromium.launch({ channel: 'chrome', headless: true });
const context = await browser.newContext({ viewport: { width: 1760, height: 1200 } });
const page = await context.newPage(), errors = [], httpErrors = [], results = [];
const pendingResponses = new Set();
const endpoint = `http://127.0.0.1:${port}/enrolment_api/programme-suitability/apprenticeship/7101`;
page.on('pageerror', e => errors.push(e.message));
page.on('response', r => {
  if (r.status() < 400) return;
  const record = { path: new URL(r.url()).pathname, status: r.status(), body: '' };
  httpErrors.push(record);
  const task = r.text().then(body => { record.body = body; }).catch(() => {}).finally(() => pendingResponses.delete(task));
  pendingResponses.add(task);
});
await page.route(/\/(?:[a-z_]+_api|__fixture__)\//, async route => {
  const url = new URL(route.request().url()); url.port = port;
  await route.fulfill({ response: await route.fetch({ url: url.toString() }) });
});
try {
  await page.goto('http://127.0.0.1:3001/learner/onboarding/programme-suitability');
  await page.getByRole('heading', { name: 'Choose your pathway' }).waitFor({ timeout: 90000 });
  const progressCount = await page.getByRole('tab').count();
  if (verifyProgress) {
    await page.getByText(`0 of ${progressCount} steps complete`, { exact: true }).waitFor();
    assert.equal(await page.getByRole('tab', { name: 'Your Modules' }).getByText('Complete', { exact: true }).count(), 0);
    await page.screenshot({ path: 'private/wizard-progress-screenshots/01-unopened-steps-not-complete.png' });
  }
  for (const [id, title, optional] of [
    ['operational', 'Operational Pathway', ['Project Planning and Control (APMG Qualification)', 'Earned Value Management (EVM)']],
    ['strategic', 'Strategic Pathway', ['PMI (PMO)', 'Portfolio Management (APMG)']],
    ['chartered', 'Chartered Pathway', ['Portfolio Management (APMG)']],
  ]) {
    await page.getByRole('radio', { name: title }).check();
    const card = page.getByRole('region', { name: title });
    if (wholePathway) {
      assert.equal(await card.getByRole('checkbox').count(), 0);
      await card.getByText('All modules in this pathway are included.', { exact: true }).waitFor();
    } else {
      for (const name of optional) await card.getByRole('checkbox', { name, exact: true }).check();
      await card.getByText('Selected credits: 6', { exact: true }).waitFor();
    }
    await page.getByRole('button', { name: 'Next', exact: true }).click();
    await page.waitForURL('**/skills-radar', { timeout: 60000 });
    await page.getByRole('heading', { name: 'Your prior knowledge by module', exact: true }).waitFor({ timeout: 60000 });
    if (verifyProgress) await page.getByText(`1 of ${progressCount} steps complete`, { exact: true }).waitFor();
    await page.reload();
    await page.getByRole('heading', { name: 'Your prior knowledge by module', exact: true }).waitFor({ timeout: 60000 });
    if (verifyProgress) {
      await page.getByText(`1 of ${progressCount} steps complete`, { exact: true }).waitFor();
      await page.getByRole('tab', { name: 'Programme Suitability' }).getByText('Complete', { exact: true }).waitFor();
      assert.equal(await page.getByRole('tab', { name: 'Skills Radar' }).getByText('Complete', { exact: true }).count(), 0);
    }
    await page.getByRole('button', { name: 'Back', exact: true }).click();
    await page.getByRole('radio', { name: title, checked: true }).waitFor({ timeout: 60000 });
    const saved = await (await context.request.get(`${endpoint}/pathway-choices/`)).json();
    assert.equal(saved.savedSelection.pathway, id);
    if (wholePathway) assert.equal(saved.savedSelection.modulesByPathway[id].length, id === 'chartered' ? 7 : 6);
    if (id === 'chartered') await page.getByRole('region', { name: 'Programme Modules' }).screenshot({ path: `${folder}/${wholePathway ? '10-whole-learner-pathways' : '02-learner-pathways'}-isolated.png` });
    results.push({ pathway: id, savedUsingNext: true, skillsRadarLoaded: true, persistedAfterReload: true, wholePathway, selectedModules: saved.savedSelection.modulesByPathway[id].length });
  }
  await page.getByRole('tab', { name: 'Skills Radar', exact: true }).click();
  await page.getByRole('heading', { name: 'Your prior knowledge by module', exact: true }).waitFor({ timeout: 60000 });
  await page.screenshot({ path: `${folder}/${wholePathway ? '11-whole-skills-radar' : '03-skills-radar'}-isolated.png` });
  await context.request.get(`http://127.0.0.1:${port}/__fixture__/complete-radar/`);
  await page.reload();
  await page.getByRole('button', { name: 'Confirm Skills Radar review' }).click({ timeout: 60000 });
  if (verifyProgress) {
    // Rating/review alone is not the wizard's Next acknowledgement.
    await page.getByText(`1 of ${progressCount} steps complete`, { exact: true }).waitFor();
    await page.getByRole('button', { name: 'Next', exact: true }).click();
  } else await page.getByRole('tab', { name: 'Your Modules', exact: true }).click();
  await page.getByRole('heading', { name: 'Module Timeline', exact: true }).waitFor({ timeout: 60000 });
  if (verifyProgress) {
    await page.getByText(`2 of ${progressCount} steps complete`, { exact: true }).waitFor();
    await page.reload();
    await page.getByText(`2 of ${progressCount} steps complete`, { exact: true }).waitFor();
    assert.equal(await page.getByRole('tab', { name: 'Your Modules' }).getByText('Complete', { exact: true }).count(), 0);
    await page.screenshot({ path: 'private/wizard-progress-screenshots/02-next-confirmed-after-reload.png' });
    console.log('Step progress verified: unopened steps unticked, Next receipts persisted across reload, pathway and radar save gates retained.');
  }
  await page.screenshot({ path: `${folder}/${wholePathway ? '12-whole-your-modules' : '04-your-modules'}-isolated.png` });
  const calendar = await (await context.request.get(`${endpoint}/personal-learning-calendar/`)).json();
  assert.equal(calendar.status, 'ready');
  assert.equal(calendar.academic.homeCohort.name, 'Feb 2027');
  const count = wholePathway ? 7 : 6;
  assert.equal(calendar.academic.deliveries.length, count);
  assert.equal(calendar.events.filter(e => e.type === 'teaching').length, count);
  await page.waitForLoadState('networkidle');
  await Promise.all([...pendingResponses]);
  assert.deepEqual(errors, []); assert.deepEqual(httpErrors, []);
  writeFileSync(`${folder}/${wholePathway ? 'whole-pathway-isolated' : 'isolated'}-browser-results.json`, JSON.stringify({ realFeatureServices: true, database: 'isolated in-memory only', results, selectedTeachingSessions: count, homeCohortUnchanged: true, errors, httpErrors }, null, 2));
  console.log(`All three pathways, reload persistence, scoped Skills Radar, Your Modules and ${count} selected teaching sessions verified.`);
} catch (error) {
  await page.screenshot({ path: `${folder}/failure.png` });
  console.error(JSON.stringify({ errors, httpErrors })); throw error;
} finally { await page.unrouteAll({ behavior: 'ignoreErrors' }); await browser.close(); }
