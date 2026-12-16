/** Replay a retained, read-only real DB projection in the actual React UI.
 * No connection to the learner API; all API writes and external HTTP aborted. */
import {chromium} from '../frontend/node_modules/playwright-core/index.mjs';
import {readFileSync,writeFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const learnerId=process.argv[2];assert.match(learnerId??'',/^\d+$/);
const folder='private/reservation-status-audit',data=JSON.parse(readFileSync(folder+'/current-calendar.json','utf8'));
assert.ok(data.reservation?.id);
writeFileSync('frontend/.cache/reservation-existing.tsx',`import React from'react';import{createRoot}from'react-dom/client';import{PersonalLearningCalendar}from'/src/features/personal-calendar/PersonalLearningCalendar.tsx';createRoot(document.getElementById('root')).render(<PersonalLearningCalendar kind="apprenticeship" learnerId="${learnerId}"/>);`);
const html=`<html><head><link rel="stylesheet" href="/src/index.css"></head><body style="background:#f6effc"><main id="root" style="max-width:1300px;margin:24px auto;padding:24px;background:white;border:1px solid #dec9ef;border-radius:24px"></main><script type="module">import R from '/@react-refresh';R.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>(t)=>t;window.__vite_plugin_react_preamble_installed__=true;</script><script type="module" src="/.cache/reservation-existing.tsx"></script></body></html>`;
const browser=await chromium.launch({channel:'chrome',headless:true}),page=await browser.newPage({viewport:{width:1500,height:1100}}),calls=[],errors=[];
page.on('pageerror',e=>errors.push(e.message));
await page.route('**/*',async route=>{
 const req=route.request(),url=new URL(req.url());if(url.origin!=='http://127.0.0.1:3001')return route.abort();
 if(url.pathname==='/__existing-reservation__/')return route.fulfill({contentType:'text/html',body:html});
 if(url.pathname.startsWith('/enrolment_api/')||url.pathname.startsWith('/learner_api/')){
  calls.push({method:req.method(),path:url.pathname});assert.equal(req.method(),'GET');
  assert.ok(url.pathname.endsWith('/'+learnerId+'/personal-learning-calendar/'));
  return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
 }return route.continue();
});
try{
 await page.goto('http://127.0.0.1:3001/__existing-reservation__/');
 await page.getByText(/Outlook holds pending verification/).waitFor();
 await page.getByText('Review monthly meeting dates',{exact:true}).click();
 await page.getByText('Review Progress Review dates',{exact:true}).click();
 await page.waitForTimeout(500);assert.equal(calls.length,1);assert.deepEqual(errors,[]);
 await page.screenshot({path:folder+'/actual-reservation-desktop.png',fullPage:true});
 await page.setViewportSize({width:390,height:844});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 await page.screenshot({path:folder+'/actual-reservation-mobile.png',fullPage:true});
 const result={source:'Current read-only Enrolment PostgreSQL projection; production React; HTTP fulfilled from retained evidence, no live mutations',reservationId:data.reservation.id,calls,errors,writes:0,GraphRequests:0};
 writeFileSync(folder+'/actual-browser.json',JSON.stringify(result,null,2));console.log(JSON.stringify(result));
}finally{await browser.close();}
