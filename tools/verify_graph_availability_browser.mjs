import {chromium} from '../frontend/node_modules/@playwright/test/index.mjs';
import {writeFileSync,readFileSync,unlinkSync,mkdirSync} from 'node:fs';
import assert from 'node:assert/strict';
const folder='private/graph-on-demand';mkdirSync(folder,{recursive:true});
const entry='frontend/.graph-availability-verification.tsx';
writeFileSync(entry,`import React from 'react';import {createRoot} from 'react-dom/client';
import {PersonalLearningCalendar} from './src/features/personal-calendar/PersonalLearningCalendar';
import './src/index.css';
function App(){return <main className="p-8 bg-purple-50 min-h-screen"><h1 className="text-3xl font-bold">Your Modules — synthetic performance verification</h1><p>Component harness; mocked Graph latency; no real reservations or bookings.</p><button className="my-4 p-3 bg-white rounded" onClick={()=>document.querySelector('#module-details')?.removeAttribute('hidden')}>View module details</button><p id="module-details" hidden>Existing module content remains usable during availability prefetch.</p><PersonalLearningCalendar kind="apprenticeship" learnerId="synthetic"/></main>};createRoot(document.getElementById('root')!).render(<App/>);`);
const browser=await chromium.launch({channel:'chrome',headless:true});
try{
 const page=await browser.newPage({viewport:{width:1400,height:1000}});
 page.on('pageerror',error=>console.log('Browser error: '+error.message));
 const source=JSON.parse(readFileSync('frontend/src/features/personal-calendar/__preview__/scenarios.json','utf8'));
 const data=Object.values(source)[0];Object.assign(data,{status:'ready',revision:1,contextKey:'synthetic-availability',availabilityMode:'on_demand',reconciliationRequired:false,scheduleUpdated:false,reservation:{enabled:false},ownershipIssues:[]});
 const counts={calendar:0,availability:0};let release;let startedAt=0;let responseAt=0;
 await page.route('**/personal-learning-calendar/**',async route=>{counts.calendar++;await route.fulfill({json:data});});
 await page.route('**/meeting-availability/**',async route=>{counts.availability++;startedAt=Date.now();await new Promise(resolve=>{release=resolve;});responseAt=Date.now();await route.fulfill({json:{status:'ready',token:'synthetic-signed-result',contextKey:data.contextKey,
   checkedAt:new Date().toISOString(),expiresAt:new Date(Date.now()+60_000).toISOString(),freshSeconds:60,recurringOptions:data.recurringOptions,issues:[],managerAvailability:'not_checked',bookingStatus:'not_booked',metrics:{scheduleRequests:1}}});});
 await page.route('**/__graph-availability-verification',route=>route.fulfill({contentType:'text/html',body:`<html><body><div id="root"></div><script type="module">import RefreshRuntime from '/@react-refresh';RefreshRuntime.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>type=>type;window.__vite_plugin_react_preamble_installed__=true;</script><script type="module" src="/.graph-availability-verification.tsx"></script></body></html>`}));
 const began=Date.now();await page.goto('http://127.0.0.1:5179/__graph-availability-verification');
 await page.getByRole('button',{name:'View module details'}).click();await page.getByText('Existing module content remains usable during availability prefetch.').waitFor();
 const moduleUsableMs=Date.now()-began;
 await page.getByText('Checking staff calendar availability…',{exact:true}).waitFor();
 assert.equal(await page.getByLabel('Preferred recurring day').isVisible(),false);
 await page.screenshot({path:folder+'/availability-loading.png',fullPage:true});
 await new Promise(resolve=>setTimeout(resolve,1200));release();
 await page.getByLabel('Preferred recurring day').waitFor({state:'visible'});
 const selectorsReadyMs=Date.now()-began;
 await page.getByLabel('Preferred recurring day').focus();await page.getByLabel('Preferred review weekday').focus();
 assert.equal(counts.availability,1);
 await page.screenshot({path:folder+'/availability-ready.png',fullPage:true});
 await page.clock.install();await page.clock.fastForward(120_000);assert.equal(counts.availability,1);
 const result={mode:'synthetic-browser-component-harness',moduleUsableMs,selectorsReadyMs,controlledGraphDelayMs:responseAt-startedAt,
  requests:counts,dropdownFocusRefetches:0,idleRequestsAfterTwoMinutesClockAdvance:0,realGraph:false};
 writeFileSync(folder+'/browser-performance.json',JSON.stringify(result,null,2));console.log(JSON.stringify(result));
}finally{await browser.close();unlinkSync(entry);}
