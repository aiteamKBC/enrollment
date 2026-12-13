// Synthetic component verification only. Intercept APIs before any app imports.
import {createRequire} from 'node:module';
import {mkdir,writeFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
const require=createRequire(new URL('../frontend/package.json',import.meta.url));
const {chromium}=require('playwright');
const root=new URL('../private/phase16-browser/',import.meta.url);await mkdir(root,{recursive:true});
const browser=await chromium.launch({headless:true,channel:'msedge'});
const results=[];
for(const [name,width,height] of [['desktop',1440,1000],['mobile',390,844]]){
 const context=await browser.newContext({viewport:{width,height}});const page=await context.newPage();
 await page.addInitScript(()=>{window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>type=>type;window.__vite_plugin_react_preamble_installed__=true;});
 const errors=[];page.on('pageerror',error=>errors.push(error.message));page.on('console',msg=>{if(msg.type()==='error')errors.push(msg.text());});
 await page.route('**/*',async route=>{
  const url=new URL(route.request().url());
  if(url.hostname!=='127.0.0.1')return route.fulfill({contentType:'text/css',body:''});
  if(url.pathname==='/@vite/client')return route.fulfill({contentType:'application/javascript',body:'export function injectQuery(url){return url} export function createHotContext(){return {accept(){},dispose(){},prune(){},invalidate(){}}} export function updateStyle(id,css){let el=document.getElementById(id);if(!el){el=document.createElement("style");el.id=id;document.head.append(el)}el.textContent=css} export function removeStyle(){}'});
  if(url.pathname==='/phase16-isolated')return route.fulfill({contentType:'text/html',body:'<html><body><div id="root"></div><script type="module">import RefreshRuntime from "/@react-refresh";RefreshRuntime.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{};window.$RefreshSig$=()=>type=>type;window.__vite_plugin_react_preamble_installed__=true;</script></body></html>'});
  if(/^\/(learner_api|enrolment_api|login_api)\//.test(url.pathname))return route.fulfill({contentType:'application/json',body:JSON.stringify({state:'confirmed',csrfToken:'synthetic',review:null})});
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
   calendar:{},reviews:[{id:'pr1',start:'2027-03-29T10:00:00Z',end:'2027-03-29T10:50:00Z',minutes:50,staff:'Assigned Module Tutor',role:'tutor'}]};
  createRoot(document.getElementById('root')).render(React.createElement(ManagerSchedulePopup,{review,onComplete:()=>window.confirmed=true,onRefresh:async()=>{},onLogout:()=>{}}));
 });
 try{await page.getByRole('button',{name:'Confirm Schedule',exact:true}).waitFor({timeout:10000});}
 catch(error){console.log(JSON.stringify({errors,body:await page.locator('body').innerText()}));await browser.close();throw error;}
 await page.keyboard.press('Escape');
 if(!await page.getByRole('dialog').isVisible())throw Error('Required review dismissed.');
 const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth);
 await page.screenshot({path:fileURLToPath(new URL(`${name}.png`,root)),fullPage:true});
 await page.getByRole('button',{name:'Confirm Schedule',exact:true}).click();await page.waitForFunction(()=>window.confirmed===true);
 if(errors.length||overflow)throw Error(JSON.stringify({errors,overflow}));
 results.push({viewport:name,width,height,escapeDismissed:false,documentOverflow:false,confirmationCompleted:true,externalNetworkAllowed:false});
 await context.close();
}
await browser.close();await writeFile(new URL('results.json',root),JSON.stringify(results,null,2));console.log(JSON.stringify(results));
