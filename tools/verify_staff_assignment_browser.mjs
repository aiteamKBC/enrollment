import { chromium } from '../frontend/node_modules/@playwright/test/index.mjs';
import { mkdirSync, writeFileSync, unlinkSync } from 'node:fs';
import assert from 'node:assert/strict';
const folder='private/staff-assignment-verification';mkdirSync(folder,{recursive:true});
const entry='frontend/.staff-verification.tsx';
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
await page.route('https://**',route=>route.abort());
await page.route('**/enrolment_api/**',async route=>{
  const request=route.request();const url=new URL(request.url());
  if(url.pathname.includes('csrf'))return route.fulfill({json:{csrfToken:'isolated-fixture'}});
  const response=await page.request.fetch('http://127.0.0.1:8772'+url.pathname+url.search,{method:request.method(),data:request.postData()??undefined});
  await route.fulfill({response});
});
await page.route('**/learner_api/**',route=>route.fulfill({json:{csrfToken:'isolated-fixture'}}));
await page.route('**/staff-verification?**',route=>route.fulfill({contentType:'text/html',body:`<!doctype html><html><head><title>Isolated Staff Assignment Verification</title></head><body><div id="root"></div>
<script type="module">import RefreshRuntime from '/@react-refresh';RefreshRuntime.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>(type)=>type;window.__vite_plugin_react_preamble_installed__=true;</script>
<script type="module" src="/@vite/client"></script><script type="module" src="/.staff-verification.tsx"></script></body></html>`}));
const programmes=(await (await page.request.get('http://127.0.0.1:8772/enrolment_api/programme-structure/catalog/programmes/')).json()).programmes;
const outcomes=[];
for (const programme of programmes){
 const detail=await (await page.request.get(`http://127.0.0.1:8772/enrolment_api/programme-structure/catalog/programmes/${programme.id}/`)).json();
 const cohort=detail.cohorts[0],group=detail.groups.find(g=>g.name==='Group 1');
 const base=`http://127.0.0.1:3011/staff-verification?programme=${programme.id}&tab=cohorts&cohort=${cohort.id}`;
 await page.goto(base,{waitUntil:'networkidle'});
 try { await page.getByRole('columnheader',{name:'Skills Coach',exact:true}).waitFor(); }
 catch(error) { await page.screenshot({path:`${folder}/debug.png`,fullPage:true});console.log(JSON.stringify({errors,body:await page.locator('body').innerText()}));throw error; }
 const coach=page.getByRole('combobox',{name:'Skills Coach for Group 1'});
 await coach.waitFor();await page.waitForFunction(()=>!document.querySelector('[aria-label="Skills Coach for Group 1"][role="combobox"]')?.hasAttribute('disabled'));
 if(programme.code==='PROG-PCP-L6'){
   await page.screenshot({path:`${folder}/cohort-groups.png`,fullPage:true});
   await coach.click();await page.getByPlaceholder('Search Admin accounts by name').fill('Alex');
   await page.getByRole('option',{name:/Alex Morgan/}).first().waitFor();
   await page.screenshot({path:`${folder}/skills-coach-search.png`,fullPage:true});
   await page.getByRole('option',{name:/Alex Morgan/}).first().click();
   await page.getByText('Saved',{exact:true}).waitFor();
   await page.reload({waitUntil:'networkidle'});await page.getByRole('combobox',{name:'Skills Coach for Group 1'}).filter({hasText:'Alex Morgan'}).waitFor();
   await page.goto(base+`&group=${group.id}`,{waitUntil:'networkidle'});
   await page.getByLabel('Assigned Skills Coach',{exact:true}).getByText('Alex Morgan',{exact:true}).waitFor();
   const delivery=detail.deliveries[0];const tutor=page.getByRole('combobox',{name:`Tutor for ${delivery.curriculum.name}`});
   await tutor.waitFor();await tutor.click();await page.getByPlaceholder('Search Tutor accounts by name').fill('Taylor');
   await page.getByRole('option',{name:/Taylor Reed/}).waitFor();
   await page.screenshot({path:`${folder}/tutor-search.png`,fullPage:true});
   await page.getByRole('option',{name:/Taylor Reed/}).click();await page.getByText('Saved',{exact:true}).waitFor();
   await page.reload({waitUntil:'networkidle'});await page.getByRole('combobox',{name:`Tutor for ${delivery.curriculum.name}`}).filter({hasText:'Taylor Reed'}).waitFor();
   await page.screenshot({path:`${folder}/scheduled-modules.png`,fullPage:true});
   // Changes originate in authoritative rows while the actual page stays open.
   const mutate=async data=>{const response=await page.request.post('http://127.0.0.1:8772/__staff_verification/mutate/',{data});assert(response.ok());};
   const ageOptions=()=>page.evaluate(()=>{const previousNow=Date.now;Date.now=()=>previousNow()+301_000;});
   await mutate({id:9201,username:'New Eligible Tutor',position:'Tutor',access:'tutor',status:'Active'});
   await ageOptions();
   await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
   await tutor.click();await page.getByPlaceholder('Search Tutor accounts by name').fill('New Eligible Tutor');
   await page.getByRole('option',{name:/New Eligible Tutor/}).waitFor();await page.keyboard.press('Escape');
   await page.goto(base,{waitUntil:'networkidle'});
   await mutate({id:9200,username:'New Eligible Admin',position:'Admin',access:'enrolment',status:'Active'});
   // Another administrator's creation is detected on the next stale-cache open.
   await ageOptions();
   await page.getByRole('combobox',{name:'Skills Coach for Group 1'}).click();
   await page.getByPlaceholder('Search Admin accounts by name').fill('New Eligible Admin');
   await page.getByRole('option',{name:/New Eligible Admin/}).waitFor();await page.keyboard.press('Escape');
   await mutate({id:9101,username:'Alex Renamed',position:'Admin',access:'coach',status:'Active'});
   await page.evaluate(async()=>{const events=await import('/src/api/staffDirectoryEvents.ts');events.notifyStaffDirectoryChanged();});
   await page.getByRole('combobox',{name:'Skills Coach for Group 1'}).filter({hasText:'Alex Renamed'}).waitFor();
   await mutate({id:9101,username:'Alex Renamed',position:'Tutor',access:'tutor',status:'Inactive'});
   await ageOptions();
   await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
   await page.getByRole('row',{name:/Group 1/}).getByText(/no longer eligible.*retained/i).waitFor();
   await mutate({id:9101,username:'Alex Morgan',position:'Admin',access:'coach',status:'Active'});
   await ageOptions();
   await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
   await page.getByRole('combobox',{name:'Skills Coach for Group 1'}).filter({hasText:'Alex Morgan'}).waitFor();
 }
 outcomes.push({programme:programme.code,skillsCoachColumn:true});
}
assert.deepEqual(errors,[]);
writeFileSync(`${folder}/browser-results.json`,JSON.stringify({outcomes,errors,scope:'Actual catalogue page and selectors, actual Django assignment endpoints and isolated PostgreSQL. Synthetic staff only; no live writes.',reloadPersistence:true,groupSummary:true,tutorPersistence:true,newAdminDetectedOnStaleOpen:true,newTutorDetectedOnStaleFocus:true,selectedRenameAndRoleChangeReflectedAutomatically:true},null,2));
await browser.close();console.log('Browser verification passed for all four programmes; screenshots saved.');
