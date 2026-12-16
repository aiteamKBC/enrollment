/** Before/after actual React + API request measurements; disposable PG and fake Graph. */
import {chromium} from '../frontend/node_modules/playwright-core/index.mjs';
import {mkdirSync,writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const programme=process.env.CALENDAR_BROWSER_PROGRAMME??'MM_L6',project=['APM_L4','PCP_L6'].includes(programme);
const phase=process.env.SUPPORT_PERF_PHASE??'before';assert.ok(['before','after'].includes(phase));
const output=process.env.SUPPORT_PERF_OUTPUT??phase;assert.match(output,/^[a-z][a-z0-9-]*$/);
const front='http://127.0.0.1:3001',server='http://127.0.0.1:8892',folder=`private/support-scheduling-performance/${output}/${programme}`;
mkdirSync(folder,{recursive:true});mkdirSync('frontend/.cache',{recursive:true});
writeFileSync('frontend/.cache/support-performance.tsx',`
import React from'react';import{createRoot}from'react-dom/client';import{PersonalLearningCalendar}from'/src/features/personal-calendar/PersonalLearningCalendar.tsx';
if(!window.__supportPerformanceRoot){window.__supportPerformanceRoot=createRoot(document.getElementById('root'));window.__supportPerformanceRoot.render(<PersonalLearningCalendar kind="apprenticeship" learnerId="5001"/>);}`);
const html=`<html><head><link rel="stylesheet" href="/src/index.css"></head><body style="background:#f6effc"><main id="root" style="max-width:1400px;margin:24px auto;padding:24px;background:white;border:1px solid #dec9ef;border-radius:24px"></main><script type="module">import R from '/@react-refresh';R.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>(t)=>t;window.__vite_plugin_react_preamble_installed__=true;</script><script type="module" src="/.cache/support-performance.tsx"></script></body></html>`;
const browser=await chromium.launch({channel:'chrome',headless:true}),page=await browser.newPage({viewport:{width:1600,height:1100}});
const errors=[],responses=[],blocks=[];
await page.addInitScript(()=>{
 window.__supportDisabledStates=[];
 new MutationObserver(()=>{if(document.querySelector('.plc-support-fields')?.disabled)window.__supportDisabledStates.push(true);})
  .observe(document,{subtree:true,attributes:true,attributeFilter:['disabled']});
});
page.on('pageerror',e=>errors.push(e.message));
await page.route('**/*',async route=>{
 const request=route.request(),url=new URL(request.url());if(url.origin!==front)return route.abort();
 if(url.pathname==='/__support-performance__/')return route.fulfill({contentType:'text/html',body:html});
 if(url.pathname.startsWith('/enrolment_api/')||url.pathname==='/learner_api/enrollment-csrf/'){
  const began=performance.now();let action;
  if(request.method()==='POST')action=request.postDataJSON()?.action;
  if(action==='preview_recurring')blocks.push(await page.locator('.plc-support-fields').isDisabled());
  const response=await fetch(server+url.pathname+url.search,{method:request.method(),...(request.method()==='GET'?{}:{headers:{'Content-Type':'application/json'},body:request.postData()})});
  const body=await response.text();responses.push({method:request.method(),path:url.pathname,action,status:response.status,elapsedMs:Math.round(performance.now()-began)});
  return route.fulfill({status:response.status,contentType:'application/json',body});
 }return route.continue();
});
const state=async()=>await(await fetch(server+'/fixture/state')).json();
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function select(label,value,expectsPreview=phase==='before'){
 const waiter=expectsPreview?page.waitForResponse(r=>r.request().method()==='POST'&&r.request().postDataJSON()?.action==='preview_recurring'):undefined;
 const began=performance.now();await page.getByLabel(label,{exact:true}).selectOption(value);
 if(waiter)await(await waiter).finished();
 await page.waitForFunction(()=>!document.body.textContent.includes('Calculating...'));
 return Math.round(performance.now()-began);
}
try{
 const began=performance.now();const availability=page.waitForResponse(r=>r.request().method()==='GET'&&r.url().includes('meeting-availability'));
 await page.goto(front+'/__support-performance__/');assert.equal((await availability).status(),200);
 await page.getByLabel(project?'Preferred recurring weekday pattern':'Preferred recurring weekday',{exact:true}).waitFor();
 const initialMs=Math.round(performance.now()-began);
 await select(project?'Preferred recurring weekday pattern':'Preferred recurring weekday',project?'last:4':'weekday:1:2027-02-23',false);
 await select('Preferred MCM time (UK)','11:00',phase==='before'&&!project);
 await select('Preferred review week','1',phase==='before'&&!project);
 await select('Preferred review weekday','week:1:2',phase==='before'&&!project);
 await select('Preferred review time (UK)','13:00');
 const before=await state(),measurements=[];
 for(const [name,label,value] of [
  ['MCM weekday',project?'Preferred recurring weekday pattern':'Preferred recurring weekday',project?'last:3':'weekday:3:2027-02-25'],
  ['MCM time','Preferred MCM time (UK)','14:00'],
  ['PR week','Preferred review week','2'],
  ['PR weekday','Preferred review weekday','week:2:4'],
  ['PR time','Preferred review time (UK)','15:00']]){
  const start=responses.length,ms=await select(label,value);await pause(300);
  measurements.push({name,interactionMs:ms,requests:responses.slice(start)});
 }
 const selectionDisabled=await page.evaluate(()=>window.__supportDisabledStates.length>0);
 let after=await state(),integration;
 if(phase==='after'&&process.env.SUPPORT_PERF_RESERVE_TEST==='1'){
  const partialWait=page.waitForResponse(r=>r.request().method()==='POST'&&r.request().postDataJSON()?.action==='preview_recurring');
  await page.getByLabel('Preferred MCM time (UK)',{exact:true}).selectOption('11:00');
  await page.getByLabel('Preferred review weekday',{exact:true}).selectOption('week:2:2');
  await page.getByLabel('Preferred review time (UK)',{exact:true}).selectOption('13:00');
  assert.equal(await page.getByRole('button',{name:'Calculate recurring schedule',exact:true}).count(),0);
  const began=performance.now();await page.getByRole('button',{name:'Reserve complete schedule (48 hours)',exact:true}).click();
  assert.equal((await partialWait).status(),200);const partialMs=Math.round(performance.now()-began);
  const partial=await state();assert.equal(partial.preview.complete,false);assert.equal(partial.reservations.length,0);
  assert.equal(partial.preview.issues.length,2);
  const valid=Object.fromEntries(Object.entries(partial.preview.preferences).map(([id,v])=>[id,{date:v.date,time:v.time}]));
  await page.screenshot({path:folder+'/partial-schedule.png',fullPage:true});
  const beforeEditCalls=responses.length;
  if(project)await page.getByLabel(/approve an alternative time on the same weekday/).selectOption('14:00');
  else{
   await page.getByRole('button',{name:'Change February 2027 meeting',exact:true}).click();
   await page.getByLabel('Meeting time (UK) for February 2027',{exact:true}).selectOption('14:00');
  }
  const review=partial.calendar.requirements.find(item=>item.type==='progress');
  const title=review.moduleName+' — PR'+review.reviewNumber;
  await page.getByRole('button',{name:'Edit '+title,exact:true}).click();
  await page.getByLabel('Review time (UK) for '+title,{exact:true}).selectOption('14:00');
  await pause(350);assert.equal(responses.length,beforeEditCalls);
  const fullWait=page.waitForResponse(r=>r.request().method()==='POST'&&r.request().postDataJSON()?.action==='preview_recurring');
  await page.getByRole('button',{name:'Reserve complete schedule (48 hours)',exact:true}).click();assert.equal((await fullWait).status(),200);
  const full=await state();assert.equal(full.preview.complete,true,JSON.stringify(full.preview.issues));
  assert.equal(full.reservations.length,0);
  for(const [id,value] of Object.entries(valid))assert.deepEqual({date:full.preview.preferences[id].date,time:full.preview.preferences[id].time},value);
  const confirm=page.getByRole('button',{name:'Confirm reservation (48 hours)',exact:true});await confirm.waitFor();
  await page.screenshot({path:folder+'/review-before-confirmation.png',fullPage:true});
  await page.setViewportSize({width:390,height:844});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  await page.screenshot({path:folder+'/review-mobile.png',fullPage:true});await page.setViewportSize({width:1600,height:1100});
  const reservedWait=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().includes('meeting-reservation'));
  const reserveStart=performance.now();await confirm.evaluate(button=>{button.click();button.click();});
  assert.equal((await reservedWait).status(),200);await page.getByText('Meeting schedule temporarily reserved',{exact:true}).waitFor();
  const reserveMs=Math.round(performance.now()-reserveStart);after=await state();
  assert.equal(after.reservations.length,1);assert.equal(after.reservations[0].status,'temporarily_reserved');
  assert.equal(Date.parse(after.reservations[0].expires_at)-Date.parse(after.reservations[0].created_at),48*3600_000);
  assert.equal(after.counts['POST reservation'],1);
  const active=after.rows.filter(row=>row.required);assert.equal(active.length,18);
  assert.ok(active.every(row=>row.durationMinutes===50));
  integration={partialCalculateMs:partialMs,reserveMs,noPartialReservation:true,reviewBeforeReservation:true,
   individualEditsWithoutRequests:true,unaffectedPreferencesPreserved:true,duplicateSubmitPrevented:true,
   originalDuration50:true,deadlineStartsAtConfirmation:true,rows:active.length};
  await page.screenshot({path:folder+'/reserved-schedule.png',fullPage:true});
 }
 await page.screenshot({path:folder+'/preferences-desktop.png',fullPage:true});
 const result={phase,programme,initialPageMs:initialMs,measurements,globalDisableObserved:selectionDisabled,initialCounts:before.counts,finalCounts:after.counts,integration,
  requestMetrics:after.requestMetrics,mockGraphMetrics:after.graphReadMetrics,responses,browserErrors:errors,liveGraphRequests:0,liveEventWrites:0};
 writeFileSync(folder+'/results.json',JSON.stringify(result,null,2));
 assert.deepEqual(errors,[]);assert.ok(responses.every(r=>r.status===200));
 if(phase==='after')assert.ok(measurements.every(m=>m.requests.length===0));
 console.log(JSON.stringify({...result,requestMetrics:undefined,mockGraphMetrics:undefined,responses:undefined}));
}catch(error){writeFileSync(folder+'/failure.json',JSON.stringify({message:error.message,responses,errors},null,2));throw error;}
finally{await browser.close();await fetch(server+'/fixture/stop',{method:'POST'});}
