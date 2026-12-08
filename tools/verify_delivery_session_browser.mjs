import { chromium } from '../frontend/node_modules/@playwright/test/index.mjs';
import { readFileSync, mkdirSync, writeFileSync } from 'node:fs';
import assert from 'node:assert/strict';

const actual=readFileSync('private/delivery-sessions-actual-source.json','utf8');
const source=JSON.parse(actual);
const folder='private/delivery-session-screenshots';
mkdirSync(folder,{recursive:true});
const browser=await chromium.launch({channel:'chrome',headless:true});
const page=await browser.newPage({viewport:{width:1710,height:1250}});
const errors=[],mutations=[];
page.on('pageerror',error=>errors.push(error.message));
page.on('request',request=>{if(['POST','PUT','PATCH','DELETE'].includes(request.method()))mutations.push(request.url());});
await page.route('**/delivery-session-verification-data.json',route=>route.fulfill({contentType:'application/json',body:actual}));
try{
  await page.goto('http://127.0.0.1:3001/dev-fixtures/delivery-sessions/index.html',{waitUntil:'networkidle'});
  await page.getByRole('heading',{name:'Weekly topics'}).waitFor();
  const summaries=page.locator('details>summary');
  await summaries.filter({hasText:/^Week 2\b/}).click();
  await page.getByText('09 Feb 2027',{exact:true}).waitFor();
  await page.screenshot({path:`${folder}/01-week-2-live-session-date.png`,fullPage:true});
  for(const week of [1,3,4,5,6]) await summaries.filter({hasText:new RegExp(`^Week ${week}\\b`)}).click();
  for(const expected of ['02 Feb 2027','09 Feb 2027','16 Feb 2027','23 Feb 2027','02 Mar 2027','09 Mar 2027'])
    assert.ok(await page.getByText(expected,{exact:true}).count(),expected);
  for(const type of ['quiz','video','podcast','reading','powerpoint']){
    const rows=page.locator('li').filter({has:page.getByText(type,{exact:true})});
    for(const row of await rows.all())assert.equal(await row.locator('[aria-label^="Saved LMS delivery date"],[aria-label^="Session occurrence"]').count(),0);
  }
  await page.screenshot({path:`${folder}/02-first-six-weeks-actual-dates.png`,fullPage:true});
  await page.setViewportSize({width:430,height:932});
  await page.screenshot({path:`${folder}/03-mobile.png`,fullPage:true});
  assert.deepEqual(errors,[]);assert.deepEqual(mutations,[]);
  const result={source:'actual read-only LMS projection with local pinned curriculum',programme:source.programme,cohort:source.cohort,group:source.group,
    sixReferenceDatesMatch:true,onlyLiveSessionComponentsHaveDates:true,pageErrors:errors,mutations,liveMigrationApplied:false};
  writeFileSync(`${folder}/results.json`,JSON.stringify(result,null,2));
  console.log(JSON.stringify(result));
}finally{await browser.close();}
