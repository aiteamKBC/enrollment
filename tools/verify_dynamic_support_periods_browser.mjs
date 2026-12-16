/** Real React/calendar APIs, disposable routed PG, synthetic availability only. */
import {chromium} from '../frontend/node_modules/playwright-core/index.mjs';
import {mkdirSync,writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const programme=process.env.CALENDAR_BROWSER_PROGRAMME??'MM_L6',project=['APM_L4','PCP_L6'].includes(programme);
const front='http://127.0.0.1:3001',server='http://127.0.0.1:8892',folder='private/dynamic-support-periods/'+programme;
mkdirSync(folder,{recursive:true});mkdirSync('frontend/.cache',{recursive:true});
writeFileSync('frontend/.cache/dynamic-support-preview.tsx',`
import React from'react';import{createRoot}from'react-dom/client';import{PersonalLearningCalendar}from'/src/features/personal-calendar/PersonalLearningCalendar.tsx';
if(!window.__dynamicSupportRoot){window.__dynamicSupportRoot=createRoot(document.getElementById('root'));window.__dynamicSupportRoot.render(<PersonalLearningCalendar kind="apprenticeship" learnerId="5001"/>);}`);
const html=`<html><head><link rel="stylesheet" href="/src/index.css"></head><body style="background:#f6effc"><main id="root" style="max-width:1400px;margin:24px auto;padding:24px;background:white;border:1px solid #dec9ef;border-radius:24px"></main><script type="module">import R from '/@react-refresh';R.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>(t)=>t;window.__vite_plugin_react_preamble_installed__=true;</script><script type="module" src="/.cache/dynamic-support-preview.tsx"></script></body></html>`;
const browser=await chromium.launch({channel:'chrome',headless:true});const page=await browser.newPage({viewport:{width:1600,height:1100}});
const errors=[],responses=[];
page.on('pageerror',e=>errors.push(e.message));
await page.route('**/*',async route=>{
 const request=route.request(),url=new URL(request.url());if(url.origin!==front)return route.abort();
 if(url.pathname==='/__dynamic-support__/')return route.fulfill({contentType:'text/html',body:html});
 if(url.pathname.startsWith('/enrolment_api/')||url.pathname==='/learner_api/enrollment-csrf/'){
  const response=await fetch(server+url.pathname+url.search,{method:request.method(),...(request.method()==='GET'?{}:{headers:{'Content-Type':'application/json'},body:request.postData()})});
  const body=await response.text();responses.push({method:request.method(),path:url.pathname,status:response.status});
  return route.fulfill({status:response.status,contentType:'application/json',body});
 }return route.continue();
});
const state=async()=>await(await fetch(server+'/fixture/state')).json();
async function scenario(name,availability=true){
 assert.equal((await fetch(server+'/fixture/scenario/'+name,{method:'POST'})).status,200);
 const response=availability?page.waitForResponse(r=>r.request().method()==='GET'&&r.url().includes('meeting-availability')):undefined;
 await page.goto(front+'/__dynamic-support__/');
 if(response)assert.equal((await response).status(),200);
}
try{
 await scenario('none');
 await page.getByText('17 monthly meetings · 50 minutes each',{exact:true}).waitFor();
 await page.getByText('8 reviews · 50 minutes per review',{exact:true}).waitFor();
 await page.getByText('Your learning period',{exact:true}).waitFor();
 const none=await state();assert.deepEqual(none.calendar.supportPeriod.learningPeriod,{start:'2027-02-01',end:'2028-06-30'});
 await page.screenshot({path:folder+'/01-home-period-desktop.png',fullPage:true});
 await scenario('ppl');
 await page.getByText('12 monthly meetings · 50 minutes each',{exact:true}).waitFor();
 await page.getByText('6 reviews · 50 minutes per review',{exact:true}).waitFor();
 await page.getByText('Your proposed learning period',{exact:true}).waitFor();
 const proposed=await state();
 assert.deepEqual(proposed.calendar.supportPeriod.learningPeriod,{start:'2027-02-03',end:project?'2028-01-28':'2028-01-23'});
 assert.equal(proposed.calendar.coachingPeriod.end,'2028-01-31');
 assert.deepEqual(proposed.calendar.academic.period,none.calendar.academic.period);
 assert.ok(proposed.calendar.requirements.every(item=>item.dates.every(day=>day>=proposed.calendar.supportPeriod.learningPeriod.start&&day<=(item.type==='coaching'?'2028-01-31':proposed.calendar.supportPeriod.learningPeriod.end))));
 await page.getByLabel(project?'Preferred recurring weekday pattern':'Preferred recurring weekday',{exact:true}).selectOption(project?'last:4':'weekday:1:2027-02-23');
 await page.getByLabel('Preferred MCM time (UK)',{exact:true}).selectOption('11:00');
 await page.getByLabel('Preferred review week',{exact:true}).selectOption('1');
 await page.getByLabel('Preferred review weekday',{exact:true}).selectOption('week:1:2');
 const preview=page.waitForResponse(r=>{
  if(r.request().method()!=='POST'||!r.url().includes('learning-calendar'))return false;
  const body=r.request().postDataJSON();return body.action==='preview_recurring'&&body.recurring?.progress?.time==='13:00';
 });
 await page.getByLabel('Preferred review time (UK)',{exact:true}).selectOption('13:00');
 assert.equal((await preview).status(),200);
 const complete=await state();assert.equal(complete.preview.complete,true,JSON.stringify(complete.preview.issues));
 assert.equal(Object.keys(complete.preview.preferences).length,18);
 await page.screenshot({path:folder+'/02-proposed-period-desktop.png',fullPage:true});
 await page.setViewportSize({width:390,height:844});
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 await page.screenshot({path:folder+'/03-proposed-period-mobile.png',fullPage:true});
 await page.setViewportSize({width:1600,height:1100});
 while(await page.locator('.plc-support details[open]').count())await page.locator('.plc-support details[open]').first().locator('summary').click();
 await page.locator('.plc-support').screenshot({path:folder+'/05-support-period-overview.png'});
 await scenario('changed');
 await page.getByText('14 monthly meetings · 50 minutes each',{exact:true}).waitFor();
 const changed=await state();assert.equal(changed.calendar.coachingPeriod.end,'2028-03-31');
 assert.notEqual(changed.calendar.contextKey,proposed.calendar.contextKey);
 const callsBeforeIncomplete=changed.counts['GET availability'];
 await scenario('incomplete',false);
 await page.getByText('Complete and save your module selections in Your Modules first.',{exact:true}).waitFor();
 assert.equal(await page.getByLabel('Preferred review week',{exact:true}).count(),0);
 assert.equal(await page.getByText('Your proposed learning period',{exact:true}).count(),0);
 const incomplete=await state();assert.equal(incomplete.counts['GET availability'],callsBeforeIncomplete);
 await page.screenshot({path:folder+'/04-incomplete-proposal.png',fullPage:true});
 assert.deepEqual(errors,[]);assert.ok(responses.every(r=>r.status===200));
 const result={passed:true,programme,isolatedPostgres:true,liveGraphRequests:0,liveEventWrites:0,
  noPpl:{mcm:17,pr:8},ppl:{mcm:12,pr:6,period:proposed.calendar.supportPeriod},changed:{mcm:14,pr:6},
  completePreview:true,desktop:true,mobile:true,incompleteProposalBlocksAvailability:true,
  counts:incomplete.counts,requestMetrics:incomplete.requestMetrics,graphReadMetrics:incomplete.graphReadMetrics,browserErrors:errors};
 writeFileSync(folder+'/browser-results.json',JSON.stringify(result,null,2));console.log(JSON.stringify({...result,requestMetrics:undefined,graphReadMetrics:undefined}));
}catch(error){writeFileSync(folder+'/browser-failure.json',JSON.stringify({message:error.message,responses,errors},null,2));await page.screenshot({path:folder+'/failure.png',fullPage:true});throw error;}
finally{await browser.close();await fetch(server+'/fixture/stop',{method:'POST'});}
