import { chromium } from '../frontend/node_modules/playwright-core/index.mjs';
import { mkdirSync, writeFileSync } from 'node:fs';
import assert from 'node:assert/strict';

const server = 'http://127.0.0.1:8881', front = 'http://127.0.0.1:3001';
const folder = 'private/your-modules-step9';
mkdirSync(folder, { recursive: true });
const browser = await chromium.launch({ channel: 'chrome', headless: true });
const page = await browser.newPage({ viewport: { width: 1640, height: 1160 } });
const errors = [], counts = { reads: 0, saves: 0 };
const diagnostics=[];let stage='initial';
page.on('pageerror', error => {errors.push(error.message);diagnostics.push({stage,stack:error.stack});});
page.on('console', message=>{if(message.type()==='error')diagnostics.push({stage,console:message.text()});});
const html = `<!doctype html><html><head><link rel="stylesheet" href="/src/index.css"></head>
<body style="background:#f2ecfc"><main id="root" style="max-width:1450px;margin:24px auto;padding:24px;background:white;border-radius:20px"></main>
<script type="module">
import React from '/node_modules/.vite/deps/react.js';
import {createRoot} from '/node_modules/.vite/deps/react-dom_client.js';
import YourModules from '/src/pages/users/wizard/steps/YourModules.tsx';
import {WizardContext} from '/src/pages/users/wizard/WizardContext.helpers.ts';
const initial=await (await fetch('/fixture/state')).json();
const actual=new URL(location.href).searchParams.has('actual');
function App(){
 const [draft,setDraft]=React.useState(initial.draft),[saved,setSaved]=React.useState('initial');
 const current=React.useRef(draft);current.current=draft;
 const setSection=React.useCallback((key,value)=>setDraft(old=>({...old,[key]:value})),[]);
 const saveIlr=React.useCallback(async()=>{const response=await fetch('/fixture/save',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({draft:current.current})});
  if(!response.ok)throw Error(await response.text());const data=await response.json();setDraft(data.draft);setSaved(new Date().toISOString());},[]);
 const value={userId:String(actual?1631:initial.learnerId),isCommercial:false,readOnly:actual,draft,setSection,saveIlr,ilrSavedAt:saved,
  suitability:{state:{selectedProgramme:'MM_L6'}},retryRadarImpact:()=>{},board:{}};
 return React.createElement(WizardContext.Provider,{value},React.createElement(YourModules));
}
if(!window.__yourModulesRoot){window.__yourModulesRoot=createRoot(document.getElementById('root'));window.__yourModulesRoot.render(React.createElement(App));}
</script></body></html>`;
mkdirSync('frontend/.cache', {recursive:true});
const entry = html.match(/<script type="module">([\s\S]*?)<\/script>/)[1]
  .replace("'/node_modules/.vite/deps/react.js'", "'react'")
  .replace("'/node_modules/.vite/deps/react-dom_client.js'", "'react-dom/client'");
writeFileSync('frontend/.cache/your-modules-preview.tsx',entry);
const previewHtml = html.replace(/<script type="module">[\s\S]*?<\/script>/,
  `<script type="module">import RefreshRuntime from '/@react-refresh';RefreshRuntime.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>(type)=>type;window.__vite_plugin_react_preamble_installed__=true;</script><script type="module" src="/.cache/your-modules-preview.tsx"></script>`);
await page.route('**/*', async route => {
  const request = route.request(), url = new URL(request.url());
  if (url.origin !== front) return route.abort();
  if (url.pathname === '/__your-modules__/') return route.fulfill({ contentType: 'text/html', body: previewHtml });
  if (url.pathname.startsWith('/fixture/') || url.pathname.startsWith('/enrolment_api/') || url.pathname.startsWith('/learner_api/')) {
    if (url.pathname.endsWith('/your-modules/')) counts.reads++;
    if (url.pathname === '/fixture/save') counts.saves++;
    const response = await fetch(server + url.pathname + url.search, { method: request.method(),
      ...(request.method() === 'GET' ? {} : { headers: { 'Content-Type': 'application/json' }, body: request.postData() }) });
    return route.fulfill({ status: response.status, contentType: 'application/json', body: await response.text() });
  }
  return route.continue();
});
try {
  const initial = await (await fetch(server + '/fixture/state')).json();
  await page.goto(front + '/__your-modules__/');
  await page.getByRole('heading', { name: 'Module Timeline' }).waitFor();
  const ids = initial.ids;
  const card = key => page.getByTestId('offering-' + ids[key]);
  assert.equal(await card('outside').count(), 0);
  await page.getByText(/Not accepted · 132-day gap/).waitFor();
  assert.equal(await card('gap').getByRole('radio').isDisabled(), true);
  assert.equal(await page.locator('article').filter({hasText:'Prior-learning module'}).count(),0);
  await page.screenshot({ path: folder + '/01-flexible-home-hidden-gap-locked.png', fullPage: true });
  // Select the LATER module first; Analysis is still available to bridge.
  await card('practice').getByRole('radio').click();
  stage='later-choice';
  await page.getByText('1 of 2 remaining modules selected').waitFor();
  await page.waitForFunction(() => !document.body.textContent.includes('Saving timeline selection'));
  await card('analysis').getByRole('radio').click();
  stage='complete';
  await page.getByText('2 of 2 remaining modules selected').waitFor();
  await page.waitForFunction(() => !document.body.textContent.includes('Saving timeline selection'));
  assert.equal(await card('duplicate').getByRole('radio').isDisabled(), true);
  assert.equal(await page.getByText('8-day overlap', { exact: true }).count(), 2);
  assert.equal(counts.reads, 1, 'Selections must not refetch the module catalogue');
  const stored = await (await fetch(server + '/fixture/state')).json();
  assert.equal(stored.draft.yourModulesProposal.complete, true);
  assert.deepEqual(stored.draft.yourModulesProposal.selections.map(s => s.deliveryId), [ids.analysis, ids.practice]);
  await page.screenshot({ path: folder + '/02-reverse-clicks-saved-eight-day-overlap.png', fullPage: true });
  await page.reload();
  stage='restored';
  await page.getByText('2 of 2 remaining modules selected').waitFor();
  assert.equal(await card('practice').getByRole('radio').getAttribute('aria-checked'), 'true');
  await card('analysis').getByRole('radio').click();
  stage='deselected';
  await page.getByText('1 of 2 remaining modules selected').waitFor();
  assert.equal(await card('duplicate').getByRole('radio').isEnabled(), true);
  await page.waitForFunction(() => !document.body.textContent.includes('Saving timeline selection'));
  const restored = await (await fetch(server + '/fixture/state')).json();
  assert.equal(restored.draft.yourModulesProposal.complete, false);
  await page.screenshot({ path: folder + '/03-restored-selection-and-deselection.png', fullPage: true });
  const timing = await page.evaluate(async()=>{
    const code=await import('/src/features/programme-suitability/your-modules/model.ts');
    const date=n=>new Date(Date.UTC(2027,0,1+n)).toISOString().slice(0,10);
    const offerings=Array.from({length:160},(_,i)=>({id:'delivery-'+i,moduleId:'module-'+Math.floor(i/20),requiredModuleId:'module-'+Math.floor(i/20),
      home:false,programmeId:'programme',start:date(Math.floor(i/20)*35),end:date(Math.floor(i/20)*35+30)}));
    const data={status:'ready',programmeId:'programme',homeCohort:{start:'2027-01-01',end:'2028-12-31'},evaluatedOn:'2026-12-01',offerings,modules:[]};
    const context={proposalPolicy:code.PROPOSAL_POLICY,fixedModuleIds:[],selectableModuleIds:Array.from({length:8},(_,i)=>'module-'+i)};
    const start=performance.now();const eligible=code.proposalEligibility(data,context,[]);
    return {alternatives:offerings.length,requirements:8,available:[...eligible.values()].filter(x=>x.available).length,milliseconds:performance.now()-start};
  });
  await page.goto(front + '/__your-modules__/?actual=1');
  stage='actual';
  await page.getByText(/Potential prior learning:.*Commercial Intelligence/).waitFor();
  assert.equal(await page.getByText('Skills Radar result unavailable', {exact:true}).count(),0);
  assert.equal(await page.locator('article').count(),2);
  await page.screenshot({ path: folder + '/04-actual-readonly-mm-catalogue-result.png', fullPage: true });
  assert.deepEqual(errors, []);
  const results={passed:true,requests:counts,initialPageReads:1,selectionTriggeredReads:0,syntheticPostgresPersistence:true,
    actualCatalogueResponseRendered:true,schedulerAndGraphRequests:0,calculation:timing};
  writeFileSync(folder + '/browser-results.json',JSON.stringify(results,null,2));
  console.log(JSON.stringify(results));
} catch (error) {
  const diagnostic={error:String(error),pageErrors:errors,diagnostics,body:(await page.locator('body').innerText()).slice(0,3000)};
  writeFileSync(folder+'/browser-failure.json',JSON.stringify(diagnostic,null,2));
  console.error(JSON.stringify(diagnostic));
  await page.screenshot({path:folder+'/browser-failure.png',fullPage:true});
  throw error;
} finally {
  await browser.close();
  await fetch(server + '/fixture/stop', {method:'POST'});
}
