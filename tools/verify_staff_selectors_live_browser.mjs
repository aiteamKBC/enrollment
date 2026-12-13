import { chromium } from '../frontend/node_modules/@playwright/test/index.mjs';
import { mkdirSync, writeFileSync, unlinkSync, appendFileSync } from 'node:fs';
import assert from 'node:assert/strict';
const folder='private/staff-selector-fix/screenshots';mkdirSync(folder,{recursive:true});
const entry='frontend/.staff-live-verification.tsx';
writeFileSync(entry,`import React from 'react';
import {createRoot} from 'react-dom/client';
import {BrowserRouter} from 'react-router-dom';
import {AuthContext} from './src/hooks/useAuth.helpers';
import Page from './src/pages/users/programme-structure/catalogPage';
import './src/index.css';
const account={role:'admin',displayName:'Isolated verification administrator',access:'super-admin',accesses:['super-admin']};
const context={auth:{account,user:null,tenant:null,roles:[],isAuthenticated:true},isAdmin:true,isInitialized:true,logout:()=>{},hasPermission:()=>true,canAccessRoute:()=>true,canSeeNavItem:()=>true,getPermissionLevel:()=> 'manage',getPermissionScope:()=> 'tenant'};
createRoot(document.getElementById('root')).render(React.createElement(BrowserRouter,null,React.createElement(AuthContext.Provider,{value:context as any},React.createElement(Page))));`);
process.on('exit',()=>{try{unlinkSync(entry)}catch{}});
const browser=await chromium.launch({channel:'chrome',headless:true});
const page=await browser.newPage({viewport:{width:1720,height:1150}});
const errors=[];page.on('pageerror',error=>errors.push(error.message));
page.setDefaultTimeout(120_000);
const verifiedDetails=new Map();
page.on('request',request=>{if(request.url().includes('/enrolment_api/'))appendFileSync('private/staff-selector-fix/browser-progress.log',`GET ${new URL(request.url()).pathname}\n`);});
page.on('response',response=>{if(response.url().includes('/enrolment_api/'))appendFileSync('private/staff-selector-fix/browser-progress.log',`${response.status()} ${new URL(response.url()).pathname}\n`);});
await page.route('https://**',route=>route.abort());
await page.route('**/enrolment_api/**',async route=>{
  const request=route.request();const url=new URL(request.url());assert.equal(request.method(),'GET','Live browser must never write');
  if(verifiedDetails.has(url.pathname))return route.fulfill({json:verifiedDetails.get(url.pathname)});
  if(url.pathname.includes('csrf'))return route.fulfill({json:{csrfToken:'isolated-fixture'}});
  const response=await page.request.fetch('http://127.0.0.1:8773'+url.pathname+url.search,{method:request.method(),data:request.postData()??undefined,timeout:120_000});
  await route.fulfill({response});
});
await page.route('**/learner_api/**',route=>route.fulfill({json:{csrfToken:'isolated-fixture'}}));
await page.route('**/staff-verification?**',route=>route.fulfill({contentType:'text/html',body:`<!doctype html><html><head><title>Isolated Staff Assignment Verification</title></head><body><div id="root"></div>
<script type="module">import RefreshRuntime from '/@react-refresh';RefreshRuntime.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>(type)=>type;window.__vite_plugin_react_preamble_installed__=true;</script>
<script type="module" src="/@vite/client"></script><script type="module" src="/.staff-live-verification.tsx"></script></body></html>`}));
const failures=[];
page.on('response',response=>{if(response.url().includes('/enrolment_api/')&&response.status()>=400)failures.push({url:new URL(response.url()).pathname,status:response.status()});});
const programmes=(await (await page.request.get('http://127.0.0.1:8773/enrolment_api/programme-structure/catalog/programmes/')).json()).programmes;
const outcomes=[];
for(const programme of programmes.filter(p=>['PROG-ME-L4','PROG-MM-L6','PROG-PCP-L6','PROG-APM-L4','PROG-20260907141619067932'].includes(p.code))){
 const response=await page.request.get(`http://127.0.0.1:8773/enrolment_api/programme-structure/catalog/programmes/${programme.id}/`,{timeout:120_000});assert(response.ok());
 const detail=await response.json();
 verifiedDetails.set(`/enrolment_api/programme-structure/catalog/programmes/${programme.id}/`,detail);
 const navigate=async suffix=>{
  console.log(programme.code,suffix);
  const url=`http://127.0.0.1:3011/staff-verification?programme=${programme.id}${suffix}`;
  if(new URL(page.url()).hostname==='127.0.0.1'){
   await page.evaluate(url=>{window.history.pushState({key:crypto.randomUUID(),idx:(window.history.state?.idx??0)+1},'',url);window.dispatchEvent(new PopStateEvent('popstate'));},url);
   await page.waitForTimeout(150);await page.waitForLoadState('networkidle');
  }else await page.goto(url,{waitUntil:'networkidle',timeout:90_000});
  assert(!/Could not load this page|awaiting migration approval/.test(await page.locator('body').innerText()));
 };
 const sections=[];
 for(const tab of ['overview','pricing','cohorts','curriculum','reviews']){
  await navigate(`&tab=${tab}`);await page.getByRole('heading',{name:programme.name,exact:true}).first().waitFor();sections.push(tab);
 }
 const cohort=detail.cohorts.find(c=>!c.archived_at&&detail.groups.some(g=>g.cohort_id===c.id&&!g.archived_at&&detail.deliveries.some(d=>d.group_id===g.id&&!d.archived_at)))??detail.cohorts.find(c=>!c.archived_at&&detail.groups.some(g=>g.cohort_id===c.id&&!g.archived_at));assert(cohort,'Programme needs a cohort with groups');
 await navigate(`&tab=cohorts&cohort=${cohort.id}`);
 await page.getByRole('columnheader',{name:'Skills Coach',exact:true}).waitFor();
 const coach=page.getByRole('combobox',{name:/Skills Coach for/}).first();await coach.waitFor();
 await page.waitForFunction(()=>[...document.querySelectorAll('[role="combobox"]')].some(el=>el.getAttribute('aria-label')?.startsWith('Skills Coach for')&&!el.hasAttribute('disabled')));
 await coach.click();const search=page.getByPlaceholder('Search Admin accounts by name');await search.waitFor();
 const coaches=(await (await page.request.get('http://127.0.0.1:8773/enrolment_api/programme-structure/catalog/assignment-staff/?kind=coach')).json()).staff.filter(s=>s.eligible);
 assert(coaches.length>0);await search.fill(coaches[0].name);await page.getByRole('option').filter({hasText:coaches[0].name}).first().waitFor();
 await page.screenshot({path:`${folder}/${programme.code}-skills-coach.png`,fullPage:true});await page.keyboard.press('Escape');
 const project=['PROG-PCP-L6','PROG-APM-L4','PROG-20260907141619067932'].includes(programme.code);
 const group=detail.groups.find(g=>g.cohort_id===cohort.id&&!g.archived_at&&detail.deliveries.some(d=>d.group_id===g.id&&!d.archived_at))??detail.groups.find(g=>g.cohort_id===cohort.id&&!g.archived_at);
 assert(group,'Programme needs a scheduled group');await navigate(`&tab=cohorts&cohort=${cohort.id}&group=${group.id}`);
 await page.getByRole('heading',{name:'Scheduled modules',exact:true}).waitFor();
 if(project){
  const tutor=page.getByRole('combobox',{name:/Tutor for/}).first();await tutor.waitFor();
  await page.waitForFunction(()=>[...document.querySelectorAll('[role="combobox"]')].some(el=>el.getAttribute('aria-label')?.startsWith('Tutor for')&&!el.hasAttribute('disabled')));
  await tutor.click();const search=page.getByPlaceholder('Search Tutor accounts by name');await search.waitFor();
  const tutors=(await (await page.request.get('http://127.0.0.1:8773/enrolment_api/programme-structure/catalog/assignment-staff/?kind=tutor')).json()).staff.filter(s=>s.eligible);
  assert(tutors.length>0);await search.fill(tutors[0].name);await page.getByRole('option').filter({hasText:tutors[0].name}).first().waitFor();
  await page.screenshot({path:`${folder}/${programme.code}-tutor.png`,fullPage:true});await page.keyboard.press('Escape');
 }
 if(programme.code==='PROG-PCP-L6'){
  await navigate(`&tab=cohorts&cohort=${cohort.id}&cohortTab=pathways`);
  await page.getByRole('region',{name:'PCP pathways configuration'}).waitFor();
  await page.getByRole('button',{name:'Save draft',exact:true}).waitFor();
  await page.screenshot({path:`${folder}/pcp-pathways.png`,fullPage:true});
 }
 outcomes.push({programme:programme.code,sections,groups:true,scheduledModules:true,skillsCoachSearch:true,tutorSearch:project?'passed':'not applicable'});
 writeFileSync('private/staff-selector-fix/live-browser-checkpoint.json',JSON.stringify({outcomes,errors,failures},null,2));
}
assert.equal(outcomes.length,4);assert.deepEqual(errors,[]);assert.deepEqual(failures,[]);
writeFileSync('private/staff-selector-fix/live-browser-results.json',JSON.stringify({outcomes,errors,failures,scope:'Actual React page and Django views with current Enrolment data; synthetic process-local authentication; HTTP GET only; SQL writes refused. No live assignments changed.'},null,2));
await page.unrouteAll({behavior:'wait'});
await browser.close();console.log('Current-data browser verification passed for all four programmes.');
