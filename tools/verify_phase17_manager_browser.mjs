// Synthetic component verification only. Intercept APIs before any app imports.
import {createRequire} from 'node:module';
import {mkdir,writeFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
const require=createRequire(new URL('../frontend/package.json',import.meta.url));
const {chromium}=require('playwright');
const root=new URL('../private/phase17-browser/',import.meta.url);await mkdir(root,{recursive:true});
const browser=await chromium.launch({headless:true,channel:'msedge'});
const results=[];
for(const [name,width,height] of [['desktop',1440,1000],['mobile',390,844]]){
 const context=await browser.newContext({viewport:{width,height}});const page=await context.newPage();
 await page.addInitScript(()=>{window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>type=>type;window.__vite_plugin_react_preamble_installed__=true;});
 const errors=[],api=[];page.on('pageerror',error=>errors.push(error.message));page.on('console',msg=>{if(msg.type()==='error')errors.push(msg.text());});
 await page.route('**/*',async route=>{
  const url=new URL(route.request().url());
  if(url.hostname!=='127.0.0.1')return route.fulfill({contentType:'text/css',body:''});
  if(url.pathname==='/@vite/client')return route.fulfill({contentType:'application/javascript',body:'export function injectQuery(url){return url} export function createHotContext(){return {accept(){},dispose(){},prune(){},invalidate(){}}} export function updateStyle(id,css){let el=document.getElementById(id);if(!el){el=document.createElement("style");el.id=id;document.head.append(el)}el.textContent=css} export function removeStyle(){}'});
  if(url.pathname==='/phase16-isolated')return route.fulfill({contentType:'text/html',body:'<html><body><div id="root"></div><script type="module">import RefreshRuntime from "/@react-refresh";RefreshRuntime.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>type=>type;window.__vite_plugin_react_preamble_installed__=true;</script></body></html>'});
  if(/^\/(learner_api|enrolment_api|login_api)\//.test(url.pathname)){
   api.push({path:url.pathname,body:route.request().postDataJSON()});
   return route.fulfill({contentType:'application/json',body:JSON.stringify({state:'confirmed',csrfToken:'synthetic',review:null,recurringOptions:{coaching:[],progress:[]},issues:[]})});
  }
  return route.continue();
 });
 await page.goto('http://127.0.0.1:8788/phase16-isolated');
 await page.evaluate(async()=>{
  await import('/src/index.css');await import('/src/learner-theme.css');
  const source=await (await fetch('/src/features/personal-calendar/ManagerScheduleGate.tsx')).text();
  const reactPath=source.match(/from "([^"]+\/react\.js\?[^\"]+)"/)[1];
  const ReactModule=await import(reactPath);const React=ReactModule.default??ReactModule;
  const DOM=await import(reactPath.replace('/react.js?','/react-dom_client.js?'));const {createRoot}=DOM.default??DOM;
  const {ManagerSchedulePopup}=await import('/src/features/personal-calendar/ManagerScheduleGate.tsx');
  const review={enabled:true,required:true,learnerId:7,kind:'apprenticeship',learnerName:'Synthetic learner',programme:'Project Controls Professional Level 6',
   reservationId:'synthetic-reservation',version:1,fingerprint:'synthetic',expiresAt:'2027-03-28T11:00:00Z',status:'temporarily_reserved',issue:'',
   calendar:{status:'ready',revision:1,contextKey:'synthetic',requirements:[],contingentRequirements:[],preferences:{},pendingRequirementIds:[],academic:{status:'provisional'},monthlyDay:null,monthlyTime:'',recurringPreferences:{}},reviews:[{id:'pr1',start:'2027-03-29T10:00:00Z',end:'2027-03-29T10:50:00Z',minutes:50,staff:'Assigned Module Tutor',role:'tutor'}]};
  const root=createRoot(document.getElementById('root'));let generation=0;
  window.renderReview=changes=>root.render(React.createElement(ManagerSchedulePopup,{key:++generation,review:{...review,...changes},onComplete:()=>window.confirmed=true,onRefresh:async()=>{window.refreshed=(window.refreshed||0)+1},onLogout:()=>{window.loggedOut=true}}));
  window.renderReview({});
 });
 try{await page.getByRole('button',{name:'Confirm Schedule',exact:true}).waitFor({timeout:10000});}
 catch(error){console.log(JSON.stringify({errors,body:await page.locator('body').innerText()}));await browser.close();throw error;}
 await page.keyboard.press('Escape');
 if(!await page.getByRole('dialog').isVisible())throw Error('Required review dismissed.');
 const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth);
 // Actual keyboard trap in Edge: Shift+Tab from panel, then Tab wraps.
 await page.getByRole('dialog').focus();await page.keyboard.press('Shift+Tab');
 if(!await page.getByRole('button',{name:'Log out',exact:true}).evaluate(el=>el===document.activeElement))throw Error('Reverse focus trap failed');
 await page.keyboard.press('Tab');
 if(!await page.getByRole('button',{name:'Confirm Schedule',exact:true}).evaluate(el=>el===document.activeElement))throw Error('Forward focus trap failed');
 await page.screenshot({path:fileURLToPath(new URL(`${name}.png`,root)),fullPage:true});
 await page.getByRole('button',{name:'Confirm Schedule',exact:true}).click();await page.waitForFunction(()=>window.confirmed===true);
 if(api.filter(r=>r.body?.action==='confirm').length!==1||api.some(r=>r.body?.action==='availability'))throw Error('Confirmation requested availability');
 await page.evaluate(()=>window.renderReview({pending:{requestId:'synthetic',state:'creating'}}));
 await page.getByRole('button',{name:'Refresh replacement status'}).click();await page.waitForFunction(()=>window.refreshed===1);
 if(await page.getByRole('button',{name:'Confirm Schedule',exact:true}).count())throw Error('Pending replacement incorrectly confirmable');
 await page.screenshot({path:fileURLToPath(new URL(`${name}-pending.png`,root)),fullPage:true});
 await page.evaluate(()=>window.renderReview({issue:'Responsible staff changed. Contact the enrolment team.'}));
 if(!await page.getByRole('button',{name:'Confirm Schedule',exact:true}).isDisabled())throw Error('Invalid ownership confirmable');
 await page.getByText('Get support',{exact:true}).click();await page.getByRole('button',{name:'Log out',exact:true}).click();await page.waitForFunction(()=>window.loggedOut===true);
 await page.evaluate(()=>window.renderReview({}));await page.getByRole('button',{name:'Reschedule',exact:true}).click();
 try{await page.getByRole('combobox',{name:/^Preferred review weekday/}).waitFor({timeout:10000});}
 catch(error){console.log(JSON.stringify({errors,api,body:await page.locator('body').innerText()}));await browser.close();throw error;}
 if(await page.getByLabel('Preferred MCM time (UK)',{exact:true}).count())throw Error('Manager shown MCM editor');
 await page.screenshot({path:fileURLToPath(new URL(`${name}-editor.png`,root)),fullPage:true});
 if(errors.length||overflow)throw Error(JSON.stringify({errors,overflow}));
 results.push({viewport:name,width,height,escapeDismissed:false,documentOverflow:false,confirmationCompleted:true,keyboardTrap:true,pendingManualRefresh:true,invalidOwnershipBlocked:true,supportAndLogout:true,progressOnlyEditor:true,confirmRequests:api.filter(r=>r.body?.action==='confirm').length,availabilityRequests:api.filter(r=>r.body?.action==='availability').length,externalNetworkAllowed:false});
 await context.close();
}
await browser.close();await writeFile(new URL('results.json',root),JSON.stringify(results,null,2));console.log(JSON.stringify(results));
