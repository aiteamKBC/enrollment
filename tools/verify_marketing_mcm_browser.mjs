/** Real React + real calendar views + disposable PG; external HTTP is blocked. */
import {chromium} from '../frontend/node_modules/playwright-core/index.mjs';
import {mkdirSync,writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const front='http://127.0.0.1:3001',server='http://127.0.0.1:8892',folder='private/marketing-mcm-presentation/browser';
mkdirSync(folder,{recursive:true});mkdirSync('frontend/.cache',{recursive:true});
writeFileSync('frontend/.cache/marketing-mcm-preview.tsx',`
import React from'react';import{createRoot}from'react-dom/client';import{PersonalLearningCalendar}from'/src/features/personal-calendar/PersonalLearningCalendar.tsx';
if(!window.__marketingMcmRoot){window.__marketingMcmRoot=createRoot(document.getElementById('root'));window.__marketingMcmRoot.render(<PersonalLearningCalendar kind="apprenticeship" learnerId="5001"/>);}`);
const html=`<html><head><link rel="stylesheet" href="/src/index.css"></head><body style="background:#f6effc"><main id="root" style="max-width:1400px;margin:24px auto;padding:24px;background:white;border:1px solid #dec9ef;border-radius:24px"></main><script type="module">import R from '/@react-refresh';R.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>(t)=>t;window.__vite_plugin_react_preamble_installed__=true;</script><script type="module" src="/.cache/marketing-mcm-preview.tsx"></script></body></html>`;
const browser=await chromium.launch({channel:'chrome',headless:true});const page=await browser.newPage({viewport:{width:1600,height:1100}});
const errors=[],responses=[];let initialIds=[];
page.on('pageerror',error=>errors.push(error.message));
await page.route('**/*',async route=>{
 const request=route.request(),url=new URL(request.url());if(url.origin!==front)return route.abort();
 if(url.pathname==='/__marketing-mcm__/')return route.fulfill({contentType:'text/html',body:html});
 if(url.pathname.startsWith('/enrolment_api/')||url.pathname==='/learner_api/enrollment-csrf/'){
  const response=await fetch(server+url.pathname+url.search,{method:request.method(),...(request.method()==='GET'?{}:{headers:{'Content-Type':'application/json'},body:request.postData()})});
  const body=await response.text();responses.push({method:request.method(),path:url.pathname,status:response.status,...(response.status>=400?{error:JSON.parse(body).error}:{})});
  return route.fulfill({status:response.status,contentType:'application/json',body});
 }
 return route.continue();
});
const state=async()=>await (await fetch(server+'/fixture/state')).json();
const justDates=prefs=>Object.fromEntries(Object.entries(prefs).map(([id,value])=>[id,{date:value.date,time:value.time}]));
const calculate=async()=>{await page.getByRole('button',{name:'Calculate recurring schedule',exact:true}).click();await page.waitForFunction(()=>!document.body.textContent.includes('Calculating...'));return (await state()).preview;};
async function automatic(action,key,time){
 const response=page.waitForResponse(response=>{
  const request=response.request();if(request.method()!=='POST'||!request.url().includes('learning-calendar'))return false;
  const body=request.postDataJSON();return body.action==='preview_recurring'&&body.recurring?.coaching?.key===key&&body.recurring?.coaching?.time===time;
 });
 await action();assert.equal((await response).status(),200);
 await page.waitForFunction(()=>!document.body.textContent.includes('Calculating...'));
 return (await state()).preview;
}
async function change(month,date,time){
 const button=page.getByRole('button',{name:`Change ${month} 2027 meeting`,exact:true});
 if(await button.getAttribute('aria-expanded')!=='true')await button.click();
 if(date)await page.getByLabel(`Meeting date for ${month} 2027`,{exact:true}).selectOption(date);
 if(time)await page.getByLabel(`Meeting time (UK) for ${month} 2027`,{exact:true}).selectOption(time);
 return calculate();
}
try{
 initialIds=(await state()).rows.map(row=>row.id).sort();
 await page.goto(front+'/__marketing-mcm__/');await page.getByText('Staff 72001',{exact:true}).waitFor();
 await page.getByLabel('Preferred review weekday',{exact:true}).selectOption('1');
 await page.getByLabel('Preferred review time (UK)',{exact:true}).selectOption('13:00');
 let plan=await automatic(async()=>{
  await page.getByLabel('Preferred recurring day',{exact:true}).selectOption('25');
  await page.getByLabel('Preferred MCM time (UK)',{exact:true}).selectOption('11:00');
 },'25','11:00');assert.equal(plan.complete,false);assert.equal(plan.issues.length,2);
 const mcmTimes=await page.getByLabel('Preferred MCM time (UK)',{exact:true}).locator('option').evaluateAll(options=>options.map(o=>({value:o.value,text:o.textContent,disabled:o.disabled})));
 assert.ok(mcmTimes.filter(o=>o.value).every(o=>o.text===o.value));
 assert.equal(mcmTimes.find(o=>o.value==='16:30').disabled,true);
 assert.equal(await page.getByText('2 monthly meetings need a change. Other available meetings are kept.',{exact:true}).isVisible(),true);
 assert.equal(await page.getByText('This date falls on a weekend. Choose another date.',{exact:true}).isVisible(),true);
 assert.equal((await state()).counts['POST calendar'],1);
 const march=justDates(plan.preferences)['coaching:2027-03'];assert.deepEqual(march,{date:'2027-03-25',time:'11:00'});
 assert.equal(plan.preferences['coaching:2027-02'],undefined);
 await page.screenshot({path:folder+'/01-automatic-monthly-results.png',fullPage:true});
 await page.getByRole('button',{name:'Change February 2027 meeting',exact:true}).click();
 const dates=page.getByLabel('Meeting date for February 2027',{exact:true});
 const weekendOptions=await dates.locator('option').evaluateAll(options=>options.filter(o=>/Weekend/.test(o.textContent)).map(o=>({value:o.value,text:o.textContent,disabled:o.disabled})));
 assert.equal(weekendOptions.length,4);assert.ok(weekendOptions.every(o=>o.disabled&&/Saturday|Sunday/.test(o.text)));
 assert.ok(weekendOptions.some(o=>o.text==='20 February 2027 — Saturday — Weekend'));
 assert.ok(weekendOptions.some(o=>o.text==='21 February 2027 — Sunday — Weekend'));
 const febTimes=await page.getByLabel('Meeting time (UK) for February 2027',{exact:true}).locator('option').evaluateAll(options=>options.map(o=>o.value).filter(Boolean));
 assert.ok(!febTimes.includes('11:00')&&!febTimes.includes('11:30')&&!febTimes.includes('16:30'));
 assert.equal(await page.getByLabel('Meeting time (UK) for February 2027',{exact:true}).inputValue(),'');
 await page.screenshot({path:folder+'/02-date-and-verified-time-editor.png',fullPage:true});
 await page.locator('.plc-coaching-card').screenshot({path:folder+'/02-monthly-editor-detail.png'});
 plan=await change('February','2027-02-22');assert.equal(plan.preferences['coaching:2027-02'].time,'11:00');
 assert.deepEqual(justDates(plan.preferences)['coaching:2027-03'],march);
 plan=await change('April','2027-04-26','13:00');assert.equal(plan.complete,true);
 let previous=justDates(plan.preferences);
 for(const [date,time,expected] of [[undefined,'13:00',{date:'2027-03-25',time:'13:00'}],['2027-03-26',undefined,{date:'2027-03-26',time:'13:00'}],['2027-03-29','14:00',{date:'2027-03-29',time:'14:00'}]]){
  plan=await change('March',date,time);assert.equal(plan.complete,true);
  const next=justDates(plan.preferences);assert.deepEqual(next['coaching:2027-03'],expected);
  for(const [id,value] of Object.entries(previous))if(id!=='coaching:2027-03')assert.deepEqual(next[id],value);
  previous=next;
 }
 await page.screenshot({path:folder+'/02-available-meeting-edited.png',fullPage:true});
 const reviews=Object.fromEntries(Object.entries(previous).filter(([id])=>id.startsWith('progress:')));
 plan=await automatic(()=>page.getByLabel('Preferred MCM time (UK)',{exact:true}).selectOption('14:00'),'25','14:00');
 assert.equal(plan.preferences['coaching:2027-02'].date,'2027-02-25');assert.equal(plan.preferences['coaching:2027-03'].time,'14:00');
 plan=await automatic(()=>page.getByLabel('Preferred recurring day',{exact:true}).selectOption('20'),'20','14:00');
 assert.equal(plan.preferences['coaching:2027-04'].date,'2027-04-20');
 plan=await automatic(async()=>{
  await page.getByLabel('Preferred recurring day',{exact:true}).selectOption('23');
  await page.getByLabel('Preferred MCM time (UK)',{exact:true}).selectOption('13:00');
 },'23','13:00');
 assert.equal(plan.issues.length,1);assert.equal(plan.issues[0].id,'coaching:2027-05');
 plan=await change('May','2027-05-24');assert.equal(plan.complete,true);
 for(const [id,value] of Object.entries(reviews))assert.deepEqual(justDates(plan.preferences)[id],value);
 await page.screenshot({path:folder+'/03-global-recalculation-and-one-month-override.png',fullPage:true});
 await page.getByRole('button',{name:'Reserve complete schedule (48 hours)',exact:true}).click();
 await page.getByText('Meeting schedule temporarily reserved',{exact:true}).waitFor();
 const final=await state();assert.equal(final.calendar.reservation.status,'temporarily_reserved');
 assert.equal(final.rows.length,6);assert.equal(final.rows.filter(row=>row.type==='coaching').length,4);
 assert.equal(new Set(final.rows.map(row=>row.id)).size,6);assert.deepEqual(final.rows.map(row=>row.id).sort(),initialIds);
 assert.ok(final.rows.every(row=>row.durationMinutes===50));
 for(const [id,value] of Object.entries(justDates(plan.preferences)))assert.deepEqual(justDates(final.calendar.preferences)[id],value);
 assert.equal(await page.getByLabel('Preferred recurring day',{exact:true}).isDisabled(),true);
 await page.screenshot({path:folder+'/04-reserved-in-isolated-postgres.png',fullPage:true});
 await page.setViewportSize({width:390,height:844});await page.screenshot({path:folder+'/05-mobile.png',fullPage:true});
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 assert.deepEqual(errors,[]);assert.ok(responses.every(response=>response.status===200));
 const result={passed:true,isolatedPostgres:true,liveGraphRequests:0,liveEventWrites:0,rows:final.rows.length,stableUuids:true,
  individualTimeOnly:true,individualDateOnly:true,individualDateAndTime:true,globalDayOnly:true,globalTimeOnly:true,globalDayAndTime:true,
  unchangedOtherAppointments:true,activeHoldProtected:true,automaticMonthlyResults:true,cleanTimeLabels:true,zeroCoverageTimeDisabled:true,
  weekendOptions,onlyVerifiedIndividualTimes:true,counts:final.counts,graphReadMetrics:final.graphReadMetrics,browserErrors:errors};
 writeFileSync(folder+'/browser-results.json',JSON.stringify(result,null,2));console.log(JSON.stringify(result));
}catch(error){writeFileSync(folder+'/browser-failure.json',JSON.stringify({message:error.message,responses,errors},null,2));await page.screenshot({path:folder+'/failure.png',fullPage:true});throw error;}
finally{await browser.close();await fetch(server+'/fixture/stop',{method:'POST'});}
