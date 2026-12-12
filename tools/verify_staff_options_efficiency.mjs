import {chromium} from '../frontend/node_modules/@playwright/test/index.mjs';
import {writeFileSync,unlinkSync,mkdirSync,copyFileSync,rmdirSync} from 'node:fs';
import assert from 'node:assert/strict';
const before=process.argv.includes('--before');
const folder='private/staff-options-optimisation';mkdirSync(folder,{recursive:true});
const baselineFiles=['StaffAssignmentControl.tsx','useAssignmentStaff.ts','staffDirectoryEvents.ts'];
if(before){
 mkdirSync('frontend/.staff-options-baseline',{recursive:true});
 for(const name of baselineFiles)copyFileSync(`${folder}/baseline-code/${name}`,`frontend/.staff-options-baseline/${name}`);
}
const entry=`frontend/.staff-options-${before?'before':'after'}.tsx`;
const control=before?'./.staff-options-baseline/StaffAssignmentControl':'./src/pages/users/programme-structure/StaffAssignmentControl';
writeFileSync(entry,`import React from 'react';import {createRoot} from 'react-dom/client';import {StaffAssignmentControl} from '${control}';import './src/index.css';
function App(){const [visible,setVisible]=React.useState(true);return <main className="min-h-screen bg-purple-50 p-8"><h1 className="mb-6 text-2xl font-semibold">Programme Structure · Staff assignment verification</h1><button id="toggle" onClick={()=>setVisible(!visible)}>Toggle page</button>{visible&&<><h2 className="my-4 text-xl">Cohort Groups</h2><div className="grid grid-cols-2 gap-4">{[1,2].map(i=><div className="rounded-xl bg-white p-4" key={i}><StaffAssignmentControl programmeId="pcp" resource="groups" recordId={'group-'+i} label={'Skills Coach for Group '+i} canEdit/></div>)}</div><h2 className="my-4 text-xl">Scheduled modules · 20 deliveries</h2><table className="w-full bg-white"><thead><tr><th className="p-3 text-left">Module</th><th className="p-3 text-left">Tutor</th></tr></thead><tbody>{Array.from({length:20},(_,i)=><tr key={i} className="border-t"><td className="p-3">Scheduled module {i+1}</td><td className="p-3"><StaffAssignmentControl programmeId="pcp" resource="deliveries" recordId={'delivery-'+i} label={'Tutor for Module '+(i+1)} canEdit/></td></tr>)}</tbody></table></>}</main>};createRoot(document.getElementById('root')).render(<App/>);`);
process.on('exit',()=>{
 try{unlinkSync(entry);}catch{}
 if(before){for(const name of baselineFiles){try{unlinkSync(`frontend/.staff-options-baseline/${name}`);}catch{}}
  try{rmdirSync('frontend/.staff-options-baseline');}catch{}
 }
});
const browser=await chromium.launch({channel:'chrome',headless:true});
const page=await browser.newPage({viewport:{width:1440,height:1100}});
const errors=[];page.on('pageerror',error=>errors.push(error.message));
let counts={coach:0,tutor:0};let delay=0;let suffix='';
const people=kind=>[{id:kind+'-uuid',name:kind==='coach'?'Alex Admin'+suffix:'Taylor Tutor'+suffix,email:kind+'@example.test',staffId:kind==='coach'?1:2,eligible:true,issue:''}];
const records=new Map();
page.on('request',request=>{const url=new URL(request.url());if(url.pathname.endsWith('/assignment-staff/'))counts[url.searchParams.get('kind')]++;});
await page.route('**/enrolment_api/**',async route=>{
 const url=new URL(route.request().url());
 if(url.pathname.endsWith('/assignment-staff/')){if(delay)await new Promise(resolve=>setTimeout(resolve,delay));return route.fulfill({json:{staff:people(url.searchParams.get('kind'))}});}
 if(url.pathname.endsWith('/staff-assignment/')){
  const kind=url.pathname.includes('/groups/')?'coach':'tutor';let record=records.get(url.pathname)??{selected:kind==='tutor'?people(kind)[0]:null,revision:0,recordUnavailable:false,legacyStaffId:null};
  if(route.request().method()==='PATCH'){const data=route.request().postDataJSON();assert.equal(data.revision,record.revision);record={...record,selected:data.staff_id?people(kind)[0]:null,revision:record.revision+1};records.set(url.pathname,record);}
  return route.fulfill({json:record});
 }
 return route.fulfill({json:{csrfToken:'synthetic-browser-fixture'}});
});
await page.route('**/learner_api/**',route=>route.fulfill({json:{csrfToken:'synthetic-browser-fixture'}}));
await page.route('**/staff-options-network',route=>route.fulfill({contentType:'text/html',body:`<!doctype html><html><body><div id="root"></div><script type="module">import RefreshRuntime from '/@react-refresh';RefreshRuntime.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>(type)=>type;window.__vite_plugin_react_preamble_installed__=true;</script><script type="module" src="/@vite/client"></script><script type="module" src="/${entry.replace('frontend/','')}"></script></body></html>`}));
await page.goto('http://127.0.0.1:3011/staff-options-network',{waitUntil:'networkidle'});
await page.getByRole('combobox',{name:'Tutor for Module 1',exact:true}).filter({hasText:'Taylor Tutor'}).waitFor();
const initial={...counts};assert.deepEqual(initial,{coach:1,tutor:1});
console.log((before?'Before':'After')+' initial requests: '+JSON.stringify(initial));
const idleStart={...counts};const idleBegan=Date.now();
for(let i=0;i<4;i++){await page.waitForTimeout(30_250);console.log('Idle observation '+(i+1)+'/4');}
const idle={coach:counts.coach-idleStart.coach,tutor:counts.tutor-idleStart.tutor};
const result={mode:before?'before':'after',initial,rows:{coach:2,tutor:20},idleMilliseconds:Date.now()-idleBegan,idleRequests:idle,scope:'Actual React selectors and shared cache in Chrome; browser network interception uses synthetic staff and assignment responses. No database connections or live writes.'};
if(!before){
 assert.deepEqual(idle,{coach:0,tutor:0});
 assert.equal(await page.getByText(/Updating staff options/).count(),0);
 const freshStart={...counts};
 for(const name of ['Tutor for Module 1','Tutor for Module 2','Skills Coach for Group 1']){await page.getByRole('combobox',{name,exact:true}).click();await page.keyboard.press('Escape');}
 await page.evaluate(()=>window.dispatchEvent(new Event('focus')));await page.waitForTimeout(250);
 assert.deepEqual(counts,freshStart);result.freshOpeningAndFocusRequests={coach:0,tutor:0};
 await page.locator('#toggle').click();await page.locator('#toggle').click();
 await page.getByRole('combobox',{name:'Tutor for Module 1',exact:true}).filter({hasText:'Taylor Tutor'}).waitFor();assert.deepEqual(counts,freshStart);result.freshRemountRequests={coach:0,tutor:0};
 // Age cache timestamps without advancing timers: expiry alone must not fetch.
 await page.evaluate(()=>{const original=Date.now;Date.now=()=>original()+301_000;});
 await page.waitForTimeout(200);assert.deepEqual(counts,freshStart);
 delay=800;const staleStart={...counts};
 const tutor=page.getByRole('combobox',{name:'Tutor for Module 1',exact:true});await tutor.click();
 const boxBefore=await tutor.boundingBox();
 await page.getByPlaceholder('Search Tutor accounts by name').fill('Taylor');
 await page.screenshot({path:folder+'/clean-tutor-background-refresh.png',fullPage:true});
 await page.keyboard.press('Escape');await page.getByRole('combobox',{name:'Tutor for Module 2',exact:true}).click();
 await page.getByRole('option',{name:/Taylor Tutor/}).waitFor();
 await page.waitForTimeout(1100);
 assert.equal(counts.tutor-staleStart.tutor,1);assert.equal(counts.coach-staleStart.coach,0);
 assert.equal(await page.getByRole('listbox').count(),1);assert.equal(await page.getByText(/Updating staff options/).count(),0);
 assert.deepEqual(await tutor.boundingBox(),boxBefore);result.staleOpenRequests={tutor:1,coach:0};result.backgroundKeptMenuAndLayout=true;
 await page.keyboard.press('Escape');
 const focusStart={...counts};await page.evaluate(()=>window.dispatchEvent(new Event('focus')));await page.waitForTimeout(1100);
 assert.equal(counts.coach-focusStart.coach,1);assert.equal(counts.tutor-focusStart.tutor,0);result.staleFocusRequests={coach:1,tutor:0};
 suffix=' Updated';const mutateStart={...counts};
 await page.evaluate(async()=>{const event=await import('/src/api/staffDirectoryEvents.ts');event.notifyStaffDirectoryChanged();});
 await page.getByRole('combobox',{name:'Tutor for Module 1',exact:true}).filter({hasText:'Taylor Tutor Updated'}).waitFor();
 assert.equal(counts.coach-mutateStart.coach,1);assert.equal(counts.tutor-mutateStart.tutor,1);result.successfulMutationRequests={coach:1,tutor:1};
 await page.locator('#toggle').click();
 await page.evaluate(async()=>{const event=await import('/src/api/staffDirectoryEvents.ts');event.notifyStaffDirectoryChanged();});
 const unmountedStart={...counts};await page.locator('#toggle').click();await page.waitForTimeout(1100);
 assert.equal(counts.coach-unmountedStart.coach,1);assert.equal(counts.tutor-unmountedStart.tutor,1);result.mutationWhilePageClosedRefreshesOnReturn=true;
 await page.getByRole('combobox',{name:'Skills Coach for Group 1',exact:true}).click();await page.getByPlaceholder('Search Admin accounts by name').fill('Alex');
 await page.screenshot({path:folder+'/clean-skills-coach-search.png',fullPage:true});
 await page.getByRole('option',{name:/Alex Admin Updated/}).click();await page.getByText('Saved',{exact:true}).waitFor();
 await page.locator('#toggle').click();await page.locator('#toggle').click();await page.getByRole('combobox',{name:'Skills Coach for Group 1',exact:true}).filter({hasText:'Alex Admin Updated'}).waitFor();result.assignmentSavedAndRetained=true;
}
assert.deepEqual(errors,[]);result.totalRequests=counts;result.pageErrors=errors;
writeFileSync(folder+'/'+result.mode+'-network.json',JSON.stringify(result,null,2));
await page.unrouteAll({behavior:'wait'});await browser.close();console.log(JSON.stringify(result));
