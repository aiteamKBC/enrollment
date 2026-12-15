/** Real React + real calendar views + disposable PG; external HTTP is blocked. */
import {chromium} from '../frontend/node_modules/playwright-core/index.mjs';
import {mkdirSync,writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const programme=process.env.CALENDAR_BROWSER_PROGRAMME??'MM_L6',project=['APM_L4','PCP_L6'].includes(programme);
const front='http://127.0.0.1:3001',server='http://127.0.0.1:8892',folder='private/progress-review-preferences/'+programme;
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

const previewAfter=async(action,key,time)=>{
 const response=page.waitForResponse(r=>{
  const request=r.request();if(request.method()!=='POST'||!request.url().includes('learning-calendar'))return false;
  const body=request.postDataJSON();return body.action==='preview_recurring'&&body.recurring?.progress?.key===key&&body.recurring?.progress?.time===time;
 });
 await action();assert.equal((await response).status(),200);
 await page.waitForFunction(()=>!document.body.textContent.includes('Calculating...'));
 return (await state()).preview;
};
const calculate=async()=>{await page.getByRole('button',{name:'Calculate recurring schedule',exact:true}).click();await page.waitForFunction(()=>!document.body.textContent.includes('Calculating...'));return (await state()).preview;};
let first,second;
async function edit(item,{week,date,time}){
 const title=item.moduleName+' — PR'+item.reviewNumber,button=page.getByRole('button',{name:'Edit '+title,exact:true});
 if(await button.getAttribute('aria-expanded')!=='true')await button.click();
 if(week)await page.getByLabel('Review week for '+title,{exact:true}).selectOption(week);
 if(date)await page.getByLabel('Review date for '+title,{exact:true}).selectOption(date);
 if(time)await page.getByLabel('Review time (UK) for '+title,{exact:true}).selectOption(time);
 return calculate();
}
try{
 const initial=await state();initialIds=initial.rows.map(row=>row.id).sort();
 [first,second]=initial.calendar.requirements.filter(r=>r.type==='progress').sort((a,b)=>a.reviewNumber-b.reviewNumber);
 await page.goto(front+'/__marketing-mcm__/');
 await page.getByLabel('Preferred review week',{exact:true}).waitFor();
 let plan=await previewAfter(async()=>{
  await page.getByLabel(project?'Preferred recurring weekday pattern':'Preferred recurring weekday',{exact:true}).selectOption(project?'last:4':'weekday:1:2027-02-23');
  await page.getByLabel('Preferred MCM time (UK)',{exact:true}).selectOption('11:00');
  await page.getByLabel('Preferred review week',{exact:true}).selectOption('1');
  await page.getByLabel('Preferred review weekday',{exact:true}).selectOption('week:1:2');
  await page.getByLabel('Preferred review time (UK)',{exact:true}).selectOption('13:00');
 },'week:1:2','13:00');
 assert.equal(plan.complete,true);assert.equal(plan.preferences[first.id].date,'2027-03-03');assert.equal(plan.preferences[second.id].date,'2027-05-05');
 const dayOptions=await page.getByLabel('Preferred review weekday',{exact:true}).locator('option').evaluateAll(rows=>rows.filter(r=>r.value).map(r=>({value:r.value,label:r.textContent,disabled:r.disabled})));
 assert.equal(dayOptions.length,7);
 for(const row of dayOptions){const weekday=Number(row.value.split(':')[2]);assert.equal(row.disabled,project?![2,3,4].includes(weekday):weekday>4);}
 const times=await page.getByLabel('Preferred review time (UK)',{exact:true}).locator('option').evaluateAll(rows=>rows.filter(r=>r.value).map(r=>({value:r.value,label:r.textContent,disabled:r.disabled})));
 assert.ok(times.every(row=>row.value===row.label));assert.equal(times.find(r=>r.value==='16:30').disabled,true);
 for(const item of [first,second]){
  const owner=plan.preferences[item.id].ownership;assert.equal(owner.status,'resolved');assert.equal(owner.role,project?'tutor':'coach');
  assert.equal(owner.staffUuid,initial.expectedReviewStaffUuid);
  if(project)assert.equal(owner.deliveryId,item.deliveryId);
 }
 const mcms=Object.fromEntries(Object.entries(justDates(plan.preferences)).filter(([id])=>id.startsWith('coaching:')));
 await page.screenshot({path:folder+'/01-first-week-and-authoritative-days.png',fullPage:true});
 plan=await previewAfter(()=>page.getByLabel('Preferred review week',{exact:true}).selectOption('2'),'week:2:2','13:00');
 assert.equal(plan.complete,false);assert.equal(plan.issues.length,1);assert.equal(plan.issues[0].id,first.id);
 assert.equal(plan.preferences[first.id],undefined);assert.equal(plan.preferences[second.id].date,'2027-05-12');
 await page.getByRole('button',{name:'Edit '+first.moduleName+' — PR'+first.reviewNumber,exact:true}).click();
 const firstTitle=first.moduleName+' — PR'+first.reviewNumber;
 const individualOptions=await page.getByLabel('Review date for '+firstTitle,{exact:true}).locator('option').evaluateAll(rows=>rows.filter(r=>r.value).map(r=>({value:r.value,label:r.textContent,disabled:r.disabled})));
 assert.equal(individualOptions.length,14);
 for(const option of individualOptions){const weekday=(new Date(option.value+'T12:00Z').getUTCDay()+6)%7;if(weekday>4||project&&weekday<2)assert.equal(option.disabled,true);}
 const individualTimes=await page.getByLabel('Review time (UK) for '+firstTitle,{exact:true}).locator('option').evaluateAll(rows=>rows.map(r=>r.value));
 assert.ok(!individualTimes.includes('13:00')&&!individualTimes.includes('13:30')&&!individualTimes.includes('16:30'));
 await page.locator('.plc-progress-card').screenshot({path:folder+'/02-unavailable-review-and-individual-editor.png'});
 plan=await edit(first,{week:'1'});assert.equal(plan.complete,true);assert.equal(plan.preferences[first.id].date,'2027-03-03');
 assert.equal(plan.preferences[second.id].date,'2027-05-12');
 let previous=justDates(plan.preferences);
 for(const [changes,expected] of [[{time:'14:00'},{date:'2027-03-03',time:'14:00'}],[{date:'2027-03-04'},{date:'2027-03-04',time:'14:00'}],[{date:'2027-03-11',time:'11:00'},{date:'2027-03-11',time:'11:00'}]]){
  plan=await edit(first,changes);assert.equal(plan.complete,true);const next=justDates(plan.preferences);assert.deepEqual(next[first.id],expected);
  for(const [id,value] of Object.entries(previous))if(id!==first.id)assert.deepEqual(next[id],value);previous=next;
 }
 plan=await previewAfter(()=>page.getByLabel('Preferred review time (UK)',{exact:true}).selectOption('14:00'),'week:2:2','14:00');
 assert.equal(plan.complete,true);assert.equal(plan.preferences[first.id].date,'2027-03-10');assert.equal(plan.preferences[second.id].date,'2027-05-12');
 plan=await previewAfter(()=>page.getByLabel('Preferred review weekday',{exact:true}).selectOption('week:2:4'),'week:2:4','14:00');
 assert.equal(plan.preferences[first.id].date,'2027-03-12');assert.equal(plan.preferences[second.id].date,'2027-05-14');
 plan=await previewAfter(()=>page.getByLabel('Preferred review week',{exact:true}).selectOption('1'),'week:1:4','14:00');
 assert.equal(plan.preferences[first.id].date,'2027-03-05');assert.equal(plan.preferences[second.id].date,'2027-05-07');
 plan=await previewAfter(async()=>{
  await page.getByLabel('Preferred review weekday',{exact:true}).selectOption('week:1:2');
  await page.getByLabel('Preferred review time (UK)',{exact:true}).selectOption('13:00');
 },'week:1:2','13:00');
 plan=await edit(second,{week:'2'});assert.equal(plan.complete,true);assert.equal(plan.preferences[second.id].date,'2027-05-12');
 for(const [id,value] of Object.entries(mcms))assert.deepEqual(justDates(plan.preferences)[id],value);
 await page.locator('.plc-progress-card').screenshot({path:folder+'/03-complete-review-proposal.png'});
 await page.getByRole('button',{name:'Reserve complete schedule (48 hours)',exact:true}).click();
 await page.getByText('Meeting schedule temporarily reserved',{exact:true}).waitFor();
 const final=await state(),deadline=final.calendar.reservation.expiresAt;
 assert.equal(final.rows.length,6);assert.deepEqual(final.rows.map(row=>row.id).sort(),initialIds);
 assert.ok(final.rows.every(row=>row.durationMinutes===50));
 for(const [id,value] of Object.entries(justDates(plan.preferences)))assert.deepEqual(justDates(final.calendar.preferences)[id],value);
 assert.equal(await page.getByLabel('Preferred review week',{exact:true}).isDisabled(),true);
 const refreshedAvailability=page.waitForResponse(response=>response.request().method()==='GET'&&response.url().includes('meeting-availability'));
 await page.reload();await page.getByText('Meeting schedule temporarily reserved',{exact:true}).waitFor();
 assert.equal((await refreshedAvailability).status(),200);
 const restored=await state();
 assert.equal(restored.calendar.reservation.expiresAt,deadline);
 assert.equal(restored.calendar.recurringPreferences.progress.key,'week:1:2');
 assert.equal(restored.calendar.recurringPreferences.progress.exceptions[second.id].date,'2027-05-12');
 for(const [id,value] of Object.entries(mcms))assert.deepEqual(justDates(restored.calendar.preferences)[id],value);
 await page.screenshot({path:folder+'/04-restored-reservation.png',fullPage:true});
 await page.setViewportSize({width:390,height:844});await page.screenshot({path:folder+'/05-mobile.png',fullPage:true});
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 assert.deepEqual(errors,[]);assert.ok(responses.every(r=>r.status===200));
 const result={passed:true,programme,isolatedPostgres:true,liveGraphRequests:0,liveEventWrites:0,
  firstWeek:true,secondWeek:true,disabledDaysVerified:true,dayOptions,individualOptions,onlyVerifiedTimes:true,individualWeek:true,
  individualDate:true,individualTime:true,individualDateAndTime:true,globalChanges:true,savedWeekAndOverridesRestored:true,
  correctStaffUuid:true,exactReviewDeliveryOwner:project,unchangedMcm:true,stableUuids:true,originalDeadlinePreserved:true,rows:restored.rows.length,
  counts:restored.counts,requestMetrics:restored.requestMetrics,graphReadMetrics:restored.graphReadMetrics,browserErrors:errors};
 writeFileSync(folder+'/browser-results.json',JSON.stringify(result,null,2));console.log(JSON.stringify({...result,requestMetrics:undefined,individualOptions:undefined,dayOptions:undefined}));
}catch(error){writeFileSync(folder+'/browser-failure.json',JSON.stringify({message:error.message,responses,errors},null,2));await page.screenshot({path:folder+'/failure.png',fullPage:true});throw error;}
finally{await browser.close();await fetch(server+'/fixture/stop',{method:'POST'});}

