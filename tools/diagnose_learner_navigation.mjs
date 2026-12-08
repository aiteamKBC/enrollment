import { chromium } from '../frontend/node_modules/@playwright/test/index.mjs';
import { mkdirSync, writeFileSync } from 'node:fs';
import assert from 'node:assert/strict';
const verify = process.env.NAV_VERIFY === '1';
const dir = verify ? 'private/learner-navigation-fixed' : 'private/learner-navigation';
mkdirSync(dir, { recursive: true });
const browser = await chromium.launch({ channel: 'chrome', headless: true });
const context = await browser.newContext({ viewport: { width: 1550, height: 1050 } });
await context.addCookies([{ name: process.env.NAV_COOKIE, value: process.env.NAV_TOKEN, domain: '127.0.0.1', path: '/', httpOnly: true, sameSite: 'Lax' }]);
const page = await context.newPage();
const result = { errors: [], responses: [], actions: [] };
await page.addInitScript(() => {
  window.__navigationDiagnostic = [];
  for (const method of ['pushState', 'replaceState']) {
    const original = history[method];
    history[method] = function(...args) { window.__navigationDiagnostic.push({ method, url: String(args[2]) }); return original.apply(this, args); };
  }
  document.addEventListener('click', event => window.__navigationDiagnostic.push({ click: event.target.closest('button')?.textContent?.trim().slice(0, 55) }), true);
});
page.on('request', request => { if (request.method() === 'PUT') result.actions.push({ method: 'PUT', path: new URL(request.url()).pathname }); });
page.on('pageerror', error => result.errors.push(error.message));
page.on('response', async response => {
  if (response.status() >= 400 || response.request().method() === 'PUT') {
    result.responses.push({ path: new URL(response.url()).pathname, status: response.status(),
      message: response.status() >= 400 ? (await response.text().catch(() => '')).slice(0, 400) : '' });
  }
});
try {
  await page.goto('http://127.0.0.1:3001/learner/onboarding/your-modules');
  await page.getByRole('heading', { name: 'Module Timeline', exact: true }).waitFor({ timeout: 120000 });
  result.draftDifferences = await page.evaluate(() => {
    const root = document.getElementById('root');
    const container = root[Object.keys(root).find(key => key.startsWith('__reactContainer'))];
    function find(fiber) {
      if (!fiber) return null;
      if (fiber.type?.name === 'WizardProvider') return fiber;
      return find(fiber.child) || find(fiber.sibling);
    }
    const provider = find(container.stateNode.current);
    const states = [];
    for (let hook = provider?.memoizedState; hook; hook = hook.next) states.push(hook.memoizedState);
    const draft = states.find(value => value?.ilr && value?.plr);
    const saved = states.find(value => value?.current?.ilr && value?.current?.plr)?.current;
    const stable = value => Array.isArray(value) ? value.map(stable) : value && typeof value === 'object'
      ? Object.fromEntries(Object.entries(value).sort(([a], [b]) => a.localeCompare(b)).map(([key, item]) => [key, stable(item)])) : value;
    return draft && saved ? Object.keys(draft).filter(key => JSON.stringify(stable(draft[key])) !== JSON.stringify(stable(saved[key])))
      .map(key => ({ key, changedFields: Object.keys(draft[key] ?? {}).filter(field =>
        JSON.stringify(stable(draft[key]?.[field])) !== JSON.stringify(stable(saved[key]?.[field]))) })) : { providerFound: Boolean(provider) };
  });
  if (process.env.NAV_INSPECT === '1') {
    writeFileSync('private/learner-navigation-draft-differences.json', JSON.stringify(result.draftDifferences, null, 2));
    console.log(JSON.stringify(result.draftDifferences));
    await browser.close();
    process.exit(0);
  }
  result.before = page.url();
  await page.getByRole('button', { name: 'Back', exact: true }).click({ timeout: 30000 });
  try { await page.waitForURL('**/skills-radar', { timeout: 45000 }); } catch {}
  result.afterBack = page.url();
  if (verify) {
    assert(result.afterBack.endsWith('/skills-radar'), 'Back did not navigate');
    await page.getByRole('tab', { name: 'Skills Radar', exact: true, selected: true }).waitFor();
    await page.screenshot({ path: `${dir}/01-back-to-skills-radar.png` });
    await page.getByRole('tab', { name: 'Your Modules', exact: true }).click();
    await page.waitForURL('**/your-modules', { timeout: 90000 });
    await page.getByRole('tab', { name: 'Your Modules', exact: true, selected: true }).waitFor();
    result.actions.push({ navigation: 'rail Your Modules', passed: true });
    await page.getByRole('heading', { name: 'Module Timeline', exact: true }).waitFor({ timeout: 90000 });
    await page.getByRole('button', { name: 'Next', exact: true }).click();
    await page.waitForURL('**/inclusion', { timeout: 45000 });
    await page.getByRole('tab', { name: 'Inclusion', exact: true, selected: true }).waitFor();
    result.actions.push({ navigation: 'footer Next to Inclusion', passed: true });
    await page.screenshot({ path: `${dir}/02-next-to-inclusion.png` });
    await page.getByRole('button', { name: 'Back', exact: true }).click();
    await page.waitForURL('**/your-modules', { timeout: 45000 });
    await page.getByRole('tab', { name: 'Your Modules', exact: true, selected: true }).waitFor();
    await page.getByRole('heading', { name: 'Module Timeline', exact: true }).waitFor({ timeout: 90000 });
    await page.getByRole('button', { name: 'Next step', exact: true }).click();
    await page.waitForURL('**/inclusion', { timeout: 45000 });
    await page.getByRole('tab', { name: 'Inclusion', exact: true, selected: true }).waitFor();
    result.actions.push({ navigation: 'header Next to Inclusion', passed: true });
    await page.getByRole('tab', { name: 'Your Modules', exact: true }).click();
    await page.waitForURL('**/your-modules', { timeout: 45000 });
    await page.getByRole('heading', { name: 'Module Timeline', exact: true }).waitFor({ timeout: 90000 });
    await page.getByRole('tab', { name: 'Welcome', exact: true }).click();
    await page.waitForURL('**/introduction', { timeout: 30000 });
    await page.getByRole('tab', { name: 'Welcome', exact: true, selected: true }).waitFor();
    result.actions.push({ navigation: 'rail Welcome', passed: true });
    await page.screenshot({ path: `${dir}/03-rail-welcome.png` });
    result.navigationVerified = true;
  }
  result.history = await page.evaluate(() => window.__navigationDiagnostic);
  result.buttons = await page.getByRole('button', { name: 'Back', exact: true }).count();
  result.bodyTail = (await page.locator('body').innerText()).slice(-1100);
  result.alerts = await page.locator('[role="alert"]').allTextContents();
  await page.screenshot({ path: `${dir}/after-back.png`, fullPage: false });
  writeFileSync(`${dir}/diagnostic.json`, JSON.stringify(result, null, 2));
  console.log(JSON.stringify({ navigationVerified: result.navigationVerified, actions: result.actions,
    errors: result.errors, responseErrors: result.responses.map(({ path, status }) => ({ path, status })) }));
} catch (error) {
  result.failure = error.message;
  result.url = page.url();
  result.history = await page.evaluate(() => window.__navigationDiagnostic).catch(() => []);
  result.bodyTail = (await page.locator('body').innerText()).slice(-1200);
  writeFileSync(`${dir}/diagnostic.json`, JSON.stringify(result, null, 2));
  await page.screenshot({ path: `${dir}/failure.png` }).catch(() => {});
  throw error;
} finally { await browser.close(); }
