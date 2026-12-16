/** Actual React/API/routed local PG; no live learner or external network. */
import {chromium} from '../frontend/node_modules/playwright-core/index.mjs';
import {mkdirSync,writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const phase=process.env.RESERVATION_AUDIT_PHASE??'before',scenario=process.env.RESERVATION_AUDIT_CASE??'normal';
assert.ok(['before','after'].includes(phase));assert.ok(['normal','lost-response'].includes(scenario));
const folder=`private/reservation-status-audit/browser/${phase}-${scenario}`;mkdirSync(folder,{recursive:true});
const front='http://127.0.0.1:3001',server='http://127.0.0.1:'+String(Number(process.env.CALENDAR_BROWSER_PORT??8892));
const html=`<html><head><link rel="stylesheet" href="/src/index.css"></head><body style="background:#f6effc"><main id="root" style="max-width:1300px;margin:24px auto;padding:24px;background:white;border:1px solid #dec9ef;border-radius:24px"></main><script type="module">import R from '/@react-refresh';R.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>(t)=>t;window.__vite_plugin_react_preamble_installed__=true;</script><script type="module" src="/.cache/support-performance.tsx"></script></body></html>`;
const browser=await chromium.launch({channel:'chrome',headless:true}),page=await browser.newPage({viewport:{width:1500,height:1100}});
const requests=[],errors=[];let lost=false;
page.on('pageerror',e=>errors.push(e.message));
await page.route('**/*',async route=>{
 const request=route.request(),url=new URL(request.url());if(url.origin!==front)return route.abort();
 if(url.pathname==='/__reservation-audit__/')return route.fulfill({contentType:'text/html',body:html});
 if(url.pathname.startsWith('/enrolment_api/')||url.pathname==='/learner_api/enrollment-csrf/'){
  const began=performance.now();const response=await fetch(server+url.pathname+url.search,{method:request.method(),...(request.method()==='GET'?{}:{headers:{'Content-Type':'application/json'},body:request.postData()})});
  const body=await response.text();requests.push({method:request.method(),path:url.pathname,status:response.status,ms:Math.round(performance.now()-began)});
  if(scenario==='lost-response'&&!lost&&request.method()==='POST'&&url.pathname.includes('meeting-reservation')){lost=true;return route.abort('connectionreset');}
  return route.fulfill({status:response.status,contentType:'application/json',body});
 }return route.continue();
});
try{
 await page.goto(front+'/__reservation-audit__/');
 await page.getByLabel('Preferred recurring weekday',{exact:true}).selectOption('weekday:3:2027-02-25');
 await page.getByLabel('Preferred MCM time (UK)',{exact:true}).selectOption('14:00');
 await page.getByLabel('Preferred review week',{exact:true}).selectOption('1');
 await page.getByLabel('Preferred review weekday',{exact:true}).selectOption('week:1:2');
 await page.getByLabel('Preferred review time (UK)',{exact:true}).selectOption('13:00');
 await page.getByRole('button',{name:'Reserve complete schedule (48 hours)',exact:true}).click();
 const confirm=page.getByRole('button',{name:'Confirm reservation (48 hours)',exact:true});await confirm.waitFor();
 await confirm.evaluate(button=>{button.click();button.click();});
 await page.waitForFunction(()=>!document.body.textContent.includes('Reserving your complete schedule'),{},{timeout:20000});
}catch(error){
 // The ordinary successful response does not require a follow-up calendar GET.
 if(!String(error).includes('Timeout'))throw error;
}finally{
 try{
  await page.waitForTimeout(1200);
  if(scenario==='lost-response'&&phase==='before'){await page.evaluate(()=>window.dispatchEvent(new Event('focus')));await page.waitForTimeout(1800);}
  const state=await(await fetch(server+'/fixture/state')).json();
  const text=await page.locator('body').innerText();
  const result={phase,scenario,requests,metrics:state.requestMetrics,graph:state.graphReadMetrics,
   reservations:state.reservations.length,holdState:state.calendar.reservation?.outlookHolds,
   genericFailure:/Your schedule could not be saved/.test(text),falseSuccess:/Your complete schedule has been temporarily reserved/.test(text),
   unavailable:/Meeting times are currently unavailable/.test(text),pending:/Outlook holds pending verification/.test(text),errors};
  await page.screenshot({path:folder+'/desktop.png',fullPage:true});
  await page.setViewportSize({width:390,height:844});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  await page.screenshot({path:folder+'/mobile.png',fullPage:true});
  writeFileSync(folder+'/results.json',JSON.stringify(result,null,2));
  assert.equal(state.reservations.length,1);assert.equal(requests.filter(r=>r.method==='POST'&&r.path.includes('meeting-reservation')).length,1);
  if(phase==='after'){assert.equal(result.genericFailure,false);assert.equal(result.falseSuccess,false);assert.equal(result.unavailable,false);assert.equal(result.pending,true);}
  if(phase==='after'){
   const initialAvailability=requests.filter(r=>r.path.includes('meeting-availability')).length;
   await page.setViewportSize({width:1500,height:1100});
   await page.getByText('Review monthly meeting dates',{exact:true}).click();
   await page.waitForTimeout(400);
   assert.equal(requests.filter(r=>r.path.includes('meeting-availability')).length,initialAvailability);
   const processed=await(await fetch(server+'/fixture/process-holds',{method:'POST'})).json();
   assert.equal(processed.processed,true);
   const refreshed=page.waitForResponse(r=>r.request().method()==='GET'&&r.url().includes('personal-learning-calendar'));
   await page.evaluate(()=>window.dispatchEvent(new Event('focus')));await refreshed;
   await page.getByText('Your complete meeting schedule is temporarily reserved.',{exact:true}).waitFor();
   assert.equal(requests.filter(r=>r.path.includes('meeting-availability')).length,initialAvailability);
   await page.screenshot({path:folder+'/verified-desktop.png',fullPage:true});
   result.verifiedHolds=processed.metrics;result.verifiedSuccess=true;
   writeFileSync(folder+'/results.json',JSON.stringify(result,null,2));
  }
  console.log(JSON.stringify(result));
 }finally{await browser.close();await fetch(server+'/fixture/stop',{method:'POST'});}
}
