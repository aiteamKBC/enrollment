/** Actual React calendar, isolated fixture transport; all external requests blocked. */
import { chromium } from '../frontend/node_modules/playwright-core/index.mjs';
import {mkdirSync,writeFileSync,readFileSync,existsSync} from 'node:fs';
import assert from 'node:assert/strict';
const front='http://127.0.0.1:3001',folder='private/support-meetings';
mkdirSync(folder,{recursive:true});mkdirSync('frontend/.cache',{recursive:true});
const before=process.argv.includes('--before');
const fixturePath=folder+'/fixture.json';
const fallback={status:'ready',revision:0,contextKey:'isolated-context',supportOwnership:{version:1,status:'resolved',role:'coach',staffUuid:'synthetic-coach',name:'Synthetic Skills Coach'},academic:{status:'provisional',programmeName:'Marketing Manager',period:{start:'2027-02-01',end:'2028-06-30'}},policy:{meeting_minutes:50,coaching_minutes:50,review_minutes:50},
 events:[3,10,17,24].map(n=>({id:'session-'+n,title:'Teaching session',type:'teaching',status:'provisional',start:`2027-02-${String(n).padStart(2,'0')}T09:00:00Z`,end:`2027-02-${String(n).padStart(2,'0')}T11:00:00Z`})),
 requirements:Array.from({length:23},(_,i)=>({id:'requirement-'+i,type:i<17?'coaching':'progress',title:i<17?'Monthly coaching':'Progress Review',dates:['2027-02-25'],minutes:50,required:true})),
 contingentRequirements:[],preferences:{},recurringPreferences:{},recurringOptions:{coaching:[{key:'25',label:'Day 25',disabled:false,times:[{time:'11:00',coverage:17,total:17}]}],progress:[{key:'3',label:'Thursday',disabled:false,times:[{time:'13:00',coverage:6,total:6}]}]},
 schedulingRules:{category:'marketing',weekdays:[0,1,2,3,4,5,6]},monthlyDays:[],monthlyDay:null,monthlyTime:'',pendingRequirementIds:[],preferencesComplete:false,sessionCoverageComplete:true,issues:[],changeSummary:{preserved:[],affected:[]},scheduleUpdated:false};
const fixture=existsSync(fixturePath)?JSON.parse(readFileSync(fixturePath,'utf8')):fallback;
writeFileSync('frontend/.cache/support-preview.tsx',`
import React from 'react';import{createRoot}from'react-dom/client';
import{PersonalLearningCalendar}from'/src/features/personal-calendar/PersonalLearningCalendar.tsx';
if(!window.__supportRoot){window.__supportRoot=createRoot(document.getElementById('root'));window.__supportRoot.render(<PersonalLearningCalendar kind="apprenticeship" learnerId="synthetic"/>);}`);
const html=`<html><head><link rel="stylesheet" href="/src/index.css"></head><body style="background:#f6effc"><main id="root" style="max-width:1440px;margin:32px auto;padding:28px;background:white;border:1px solid #e4cff7;border-radius:24px"></main><script type="module">import R from '/@react-refresh';R.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>(t)=>t;window.__vite_plugin_react_preamble_installed__=true;</script><script type="module" src="/.cache/support-preview.tsx"></script></body></html>`;
const browser=await chromium.launch({channel:'chrome',headless:true});const page=await browser.newPage({viewport:{width:1640,height:1100}});
let mode=before?'failure':'ready';let reads=0,availability=0,posts=0;const errors=[];
page.on('pageerror',e=>errors.push(e.message));
await page.route('**/*',route=>{const url=new URL(route.request().url());if(url.origin!==front)return route.abort();
 if(url.pathname==='/__support__/')return route.fulfill({contentType:'text/html',body:html});
 if(url.pathname.includes('/enrolment_api/')){
  assert.equal(route.request().method(),'GET','Browser preview must never write');
  if(url.pathname.includes('meeting-availability')){availability++;const ready=mode==='ready'||mode==='constraint';return route.fulfill({json:{status:ready?'ready':'attention_required',contextKey:fixture.contextKey,token:'synthetic-only',expiresAt:new Date(Date.now()+60000).toISOString(),checkedAt:new Date().toISOString(),freshSeconds:60,recurringOptions:mode==='constraint'?{...fixture.recurringOptions,coaching:fixture.recurringOptions.coaching.map(option=>({...option,disabled:true,times:[]}))}:ready?fixture.recurringOptions:{coaching:[],progress:[]},issues:ready?[]:Array.from({length:23},(_,i)=>({requirementId:'requirement-'+i,code:'group_unresolved',message:'Actual group membership is missing or inconsistent.'})),metrics:{scheduleRequests:0}}});}
  reads++;return route.fulfill({json:{...fixture,availabilityMode:'on_demand',reconciliationRequired:false}});
 }
 return route.continue();});
try{
 await page.goto(front+'/__support__/');await page.getByRole('heading',{name:'Monthly Coaching Meetings'}).waitFor();
 if(before){await page.getByText(/Availability requires attention/).waitFor();await page.screenshot({path:folder+'/before.png',fullPage:true});}
 else{
  await page.getByText(fixture.supportOwnership.name,{exact:true}).waitFor();await page.getByLabel('Preferred recurring day',{exact:true}).waitFor();
  await page.waitForFunction(()=>!document.body.textContent.includes('Loading meeting times'));
  assert.equal(await page.getByText(/Availability requires attention/).count(),0);
  assert.equal(reads,1);assert.equal(availability,1);
  await page.getByLabel('Preferred recurring day',{exact:true}).click();await page.keyboard.press('Escape');
  await page.getByLabel('Preferred review weekday',{exact:true}).click();await page.keyboard.press('Escape');
  assert.equal(availability,1,'Fresh dropdown interactions share the availability observation');
  if(process.argv.includes('--idle')){await page.waitForTimeout(120000);assert.equal(availability,1,'Idle page must not poll');}
  await page.screenshot({path:folder+'/after-ready.png',fullPage:true});
  mode='failure';await page.reload();await page.getByText('Meeting times are currently unavailable',{exact:true}).waitFor();
  assert.equal(await page.getByLabel('Preferred recurring day',{exact:true}).isDisabled(),true);
  await page.screenshot({path:folder+'/after-unavailable.png',fullPage:true});
  const previous=availability;mode='ready';await page.getByRole('button',{name:'Retry',exact:true}).click();
  await page.waitForFunction(()=>!document.body.textContent.includes('Meeting times are currently unavailable'));
  assert.equal(availability,previous+1);assert.equal(await page.getByLabel('Preferred recurring day',{exact:true}).isEnabled(),true);
  mode='constraint';await page.reload();await page.getByRole('heading',{name:'Monthly Coaching Meetings'}).waitFor();
  await page.waitForFunction(()=>!document.body.textContent.includes('Loading meeting times'));
  assert.equal(await page.getByLabel('Preferred recurring day',{exact:true}).isEnabled(),true);
  assert.equal(await page.getByLabel('Preferred review weekday',{exact:true}).isEnabled(),true);
  await page.screenshot({path:folder+'/after-monthly-exceptions-needed.png',fullPage:true});
  await page.setViewportSize({width:390,height:844});await page.screenshot({path:folder+'/after-mobile.png',fullPage:true});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 }
 assert.deepEqual(errors,[]);writeFileSync(folder+`/${before?'before':'after'}-browser-results.json`,JSON.stringify({reads,availability,posts,errors,idleObservationSeconds:process.argv.includes('--idle')?120:0,initialAvailabilityRequests:1,freshDropdownRequests:0,idleAvailabilityRequests:0,externalRequests:0,transport:'isolated'},null,2));
 console.log(JSON.stringify({reads,availability,errors}));
}finally{await browser.close();}
