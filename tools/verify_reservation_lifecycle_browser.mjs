import {chromium} from '../frontend/node_modules/@playwright/test/index.mjs';
import {mkdirSync,writeFileSync,unlinkSync} from 'node:fs';
import assert from 'node:assert/strict';
const folder='private/meeting-reservation-verification';mkdirSync(folder,{recursive:true});
const entry='frontend/.reservation-verification.tsx';
writeFileSync(entry,`import React from 'react';import {createRoot} from 'react-dom/client';
import {RebookingPopup} from './src/features/personal-calendar/MeetingReservationGate';
import {CalendarContent} from './src/features/personal-calendar/PersonalLearningCalendar';
import {ModuleTimeline} from './src/features/programme-suitability/your-modules/ModuleTimeline';
import {compactTrainingPlanHtml} from './src/features/compliance-documents/compactTrainingPlan';
import {payloadFor} from './src/features/compliance-documents/__tests__/fixtures';
import {renderManagedDocument} from './src/features/compliance-documents/render';
import './src/index.css';import './src/features/personal-calendar/personalCalendar.css';
function App(){const id=new URLSearchParams(location.search).get('id')!;const [data,setData]=React.useState<any>();const [view,setView]=React.useState('resume');const [doc,setDoc]=React.useState<any>();
const academic=data?.academic;const modules=academic?.deliveries?.map((d:any)=>({id:d.academicModuleId,name:d.name,weeks:20}))??[];
const timeline=academic?{status:'ready',programmeId:academic.programmeId,programmeName:academic.programmeName,homeCohort:{id:'home',name:'Synthetic February',...academic.period},modules,offerings:academic.deliveries.map((d:any)=>({id:d.id,moduleId:d.academicModuleId,programmeId:academic.programmeId,cohortId:'home',cohortName:'Synthetic February',start:d.start,end:d.end,home:true,extendsWindow:false}))}:null;
return <main className="min-h-screen bg-purple-50 p-6 text-purple-950"><div className="mx-auto max-w-6xl"><p className="rounded-lg bg-amber-100 p-3">Isolated verification · synthetic learner and PostgreSQL only · staff availability unverified · no external bookings</p><h1 className="my-6 text-2xl font-bold">Contract of services · Step 12</h1><label>Existing enrolment draft<input id="existing-work" defaultValue="Preserve my completed enrolment evidence" className="ml-4 rounded border p-2"/></label>
{!data?<RebookingPopup kind="apprenticeship" learnerId={id} onComplete={setData}/>:<><p role="status" className="my-4 rounded-lg bg-white p-4">New meeting schedule reserved. Your enrolment remains on this page.</p><nav className="my-6 flex gap-4">{['resume','Your Modules','Personal Learning Calendar'].map(v=><button onClick={()=>setView(v)} key={v}>{v}</button>)}<button onClick={async()=>{const response=await fetch('/__reservation-verification/document/'+id+'/');const value=await response.json();setDoc(value);setView('Training Plan');const p=payloadFor('training-plan',true);p.template.presentationTheme='kbc-dfe-purple-v4';p.data.activitiesOverview=value.activitiesOverview;const pdf=renderManagedDocument(p.template,p.data)!;(window as any).reservationDocument={data:value,pdf:pdf.output('datauristring'),html:compactTrainingPlanHtml(value.activitiesOverview)};}}>Training Plan preview</button></nav>
{view==='resume'?<p>Your existing evidence and current enrolment location are preserved.</p>:view==='Training Plan'?<><h2 className="mb-4 text-xl font-bold">Training Plan preview · not issued</h2><p>Actual saved occurrence dates, rendered through the existing compact Training Plan layout.</p><div id="plan-preview" className="mt-4 bg-white p-6" dangerouslySetInnerHTML={{__html:compactTrainingPlanHtml(doc.activitiesOverview)}}/></>:<><h2 className="mb-4 text-xl font-bold">{view}</h2>{view==='Your Modules'&&timeline&&<ModuleTimeline data={timeline as any} modules={modules} results={new Map()}/>}<CalendarContent data={data} readOnly onSave={async()=>{}}/></>}
</>}</div></main>};const root=(window as any).__reservationRoot??=((window as any).__reservationRoot=createRoot(document.getElementById('root')));root.render(<App/>);`);
process.on('exit',()=>{try{unlinkSync(entry);}catch{}});
const browser=await chromium.launch({channel:'chrome',headless:true});const page=await browser.newPage({viewport:{width:1500,height:1150}});
const errors=[];page.on('pageerror',error=>{errors.push(error.message);console.log('Browser error: '+error.message);});
await page.route('https://**',route=>route.abort());
await page.route('**/enrolment_api/**',async route=>{
 const request=route.request(),url=new URL(request.url());let data=request.postData();
 if(url.pathname.endsWith('/meeting-reservation/')&&request.method()==='POST'&&rejectFirst){const body=JSON.parse(data);body.recurring.progress.time='05:00';data=JSON.stringify(body);rejectFirst=false;}
 const response=await page.request.fetch('http://127.0.0.1:8776'+url.pathname+url.search,{method:request.method(),data:data??undefined});await route.fulfill({response});
});
await page.route('**/learner_api/**',route=>route.fulfill({json:{csrfToken:'synthetic-verification'}}));
await page.route('**/__reservation-verification/**',async route=>{const url=new URL(route.request().url());await route.fulfill({response:await page.request.get('http://127.0.0.1:8776'+url.pathname)});});
await page.route('**/reservation-verification?**',route=>route.fulfill({contentType:'text/html',body:`<!doctype html><html><head><style>#plan-preview table{width:100%;border-collapse:collapse;margin:12px 0}#plan-preview td,#plan-preview th{border:1px solid #b991cc;padding:8px}#plan-preview th{background:#e2c6f0}</style></head><body><div id="root"></div><script type="module">import RefreshRuntime from '/@react-refresh';RefreshRuntime.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>(type)=>type;window.__vite_plugin_react_preamble_installed__=true;</script><script type="module" src="/@vite/client"></script><script type="module" src="/.reservation-verification.tsx"></script></body></html>`}));
const {programmes}=await (await page.request.get('http://127.0.0.1:8776/__reservation-verification/programmes/')).json();
programmes.sort((a,b)=>(a.code==='PCP_L6'?-1:b.code==='PCP_L6'?1:a.code.localeCompare(b.code)));
let rejectFirst=true;const outcomes=[];
for(const programme of programmes){
 const url=`http://127.0.0.1:3011/reservation-verification?id=${programme.learnerId}&step=contract-of-services`;
 await page.goto(url,{waitUntil:'networkidle'});await page.getByRole('dialog').waitFor();
 await page.getByRole('button',{name:'Calculate recurring schedule'}).waitFor();
 await page.keyboard.press('Escape');assert.equal(await page.getByRole('dialog').count(),1);
 if(programme.code==='PCP_L6')await page.screenshot({path:folder+'/mandatory-rebooking-popup.png',fullPage:true});
 await page.getByLabel('Preferred MCM time (UK)').selectOption('12:00');
 await page.getByRole('button',{name:'Calculate recurring schedule'}).click();
 const confirm=page.getByRole('button',{name:'Confirm new meeting schedule'});await confirm.waitFor();await confirm.click();
 if(programme.code==='PCP_L6'){
  await page.getByRole('alert').filter({hasText:/time|schedule|eligible|preference/i}).waitFor();assert.equal(await page.getByRole('dialog').count(),1);
  await page.screenshot({path:folder+'/failed-rebooking-preserved-popup.png',fullPage:true});
  await confirm.click();
 }
 await page.getByText('New meeting schedule reserved. Your enrolment remains on this page.').waitFor();
 assert.equal(page.url(),url);assert.equal(await page.locator('#existing-work').inputValue(),'Preserve my completed enrolment evidence');
 assert.equal(await page.getByRole('dialog').count(),0);
 const state=await (await page.request.get(`http://127.0.0.1:8776/enrolment_api/programme-suitability/apprenticeship/${programme.learnerId}/meeting-reservation/`)).json();
 assert.equal(state.version,2);assert.equal(state.status,'temporarily_reserved');
 if(programme.code==='PCP_L6'){
  await page.screenshot({path:folder+'/successful-rebooking-same-location.png',fullPage:true});
  await page.getByRole('button',{name:'Your Modules',exact:true}).click();await page.getByText('Preview all monthly preferences',{exact:true}).click();
  await page.screenshot({path:folder+'/updated-your-modules.png',fullPage:true});
  await page.getByRole('button',{name:'Personal Learning Calendar',exact:true}).click();
  await page.screenshot({path:folder+'/updated-personal-learning-calendar.png',fullPage:true});
  await page.getByRole('button',{name:'Training Plan preview',exact:true}).click();await page.locator('#plan-preview').waitFor();
  const document=await page.evaluate(()=>window.reservationDocument);
  assert(document.data.meetingReservation.entries.filter(e=>e.type==='coaching').every(e=>/T12:00:00/.test(e.start)));
  assert(document.html.includes('12:00–12:50 UK'));assert(document.data.meetingReservation.entries.every(e=>e.durationMinutes===50));
  writeFileSync(folder+'/training-plan-reserved-schedule.json',JSON.stringify(document.data,null,2));
  writeFileSync(folder+'/training-plan-preview.html',document.html);writeFileSync(folder+'/training-plan-preview.pdf',Buffer.from(document.pdf.split(',')[1],'base64'));
  await page.screenshot({path:folder+'/training-plan-updated-meeting-dates.png',fullPage:true});
 }
 outcomes.push({programme:programme.code,version:state.version,rebookedInPopup:true,sameLocation:true,priorWorkPreserved:true,expiry:state.expiresAt});console.log(programme.code+' rebooking verified');
}
assert.deepEqual(errors,[]);writeFileSync(folder+'/browser-results.json',JSON.stringify({outcomes,errors,scope:'Actual popup, shared scheduling components, Django endpoints and synthetic PostgreSQL. Existing document renderer produces an unissued preview; no actual learner, external booking or invitation.'},null,2));
await page.unrouteAll({behavior:'wait'});await browser.close();console.log('Reservation browser verification passed.');
