import { chromium } from '../frontend/node_modules/@playwright/test/index.mjs';
import { mkdirSync, writeFileSync } from 'node:fs';
import assert from 'node:assert/strict';

const directory = 'private/recurring-calendar-verification';
mkdirSync(directory, { recursive: true });
const browser = await chromium.launch({ channel:'chrome', headless:true });
const page = await browser.newPage({ viewport:{width:1440,height:1050} });
const errors = [], requests = [], results = [];
page.on('pageerror', e => errors.push(e.message));
await page.route('**/__calendar-verification/**', async route => {
  const original=route.request();
  const path=new URL(original.url()).pathname.replace('/__calendar-verification','');
  requests.push({method:original.method(),path});
  const response=await page.request.fetch('http://127.0.0.1:8769'+path,{
    method:original.method(),...(original.postData() ? {data:original.postData(),headers:{'Content-Type':'application/json'}} : {}),
  });
    if (response.ok() && (path.startsWith('/save/') || path.startsWith('/preview/'))) {
      const data=await response.json();
      for (const pref of Object.values(data.preferences ?? {})) {
        assert.equal((Date.parse(pref.end)-Date.parse(pref.start))/60000,50,'Every new MCM/PR preference must last exactly 50 minutes');
      }
      for (const event of data.events ?? []) if (['coaching','progress'].includes(event.type)) {
        assert.equal((Date.parse(event.end)-Date.parse(event.start))/60000,50,'Calendar event duration must match saved preference');
      }
    }
  await route.fulfill({status:response.status(),contentType:'application/json',body:await response.body()});
});
await page.route('https://**', route => route.abort());
try {
  await page.goto('http://127.0.0.1:3011/personal-calendar-preview?recurring=1',{waitUntil:'networkidle'});
  for (const programme of ['ME_L4','MM_L6','PCP_L6','APM_L4']) {
    await page.getByRole('button',{name:programme,exact:true}).click();
    const project=['PCP_L6','APM_L4'].includes(programme);
    const mcm=page.getByLabel(project ? 'Preferred recurring weekday pattern' : 'Preferred recurring day');
    await mcm.selectOption(project ? 'last:2' : '25');
    if(project) {
      assert.equal(await mcm.locator('option[value="next:2"]').evaluate(e => e.disabled),true,'Final programme-month next-week pattern must be disabled');
      assert.equal(await page.getByLabel('Preferred review weekday').locator('option').count(),4);
    }
    await page.getByLabel('Preferred MCM time (UK)').selectOption('10:00');
    await page.getByLabel('Preferred review weekday').selectOption('1');
    await page.getByLabel('Preferred review time (UK)').selectOption('11:00');
    await page.getByRole('button',{name:'Calculate recurring schedule',exact:true}).click();
    const save=page.getByRole('button',{name:'Save meeting preferences',exact:true});
    await save.waitFor();
    await page.waitForFunction(()=>!Array.from(document.querySelectorAll('button')).find(e=>e.textContent==='Save meeting preferences')?.disabled);
    const review=page.locator('[data-requirement-id="progress:a:1"]');
    assert.match(await review.textContent(),/Tue, 9 Mar 2027/,'First Tuesday conflicts; second Tuesday must be chosen');
    assert.match(await review.textContent(),/11:00-11:50 UK - 50 minutes/);
    assert.equal(await page.getByLabel('Date for Synthetic selected module').count(),0);
    await page.locator('.plc-coaching-card').screenshot({path:`${directory}/${programme}-mcm.png`});
    await page.locator('.plc-progress-card').screenshot({path:`${directory}/${programme}-recurring-pr.png`});
    await save.click();
    await page.getByText('Your preferred meeting schedule has been saved. Coach availability has not yet been verified.').waitFor();
    await page.reload({waitUntil:'networkidle'});
    await page.getByRole('button',{name:programme,exact:true}).click();
    await page.getByLabel('Preferred review weekday').waitFor();
    assert.equal(await page.getByLabel('Preferred review weekday').inputValue(),'1');
    assert.equal(await page.getByLabel('Preferred MCM time (UK)').inputValue(),'10:00');
    await page.getByLabel('Calendar month and year').selectOption('2027-03-01');
    assert.ok(await page.locator('.plc-event.plc-progress').count()>0);
    assert.ok(await page.locator('.plc-event.plc-coaching').count()>0);
    await page.getByRole('button',{name:'Week',exact:true}).click();
    assert.equal(await page.getByRole('gridcell').count(),7);
    await page.getByRole('button',{name:'Month',exact:true}).click();
    await page.locator('.plc-calendar').screenshot({path:`${directory}/${programme}-calendar.png`});
    results.push({programme,recurringSaved:true,reloadPersistence:true,teachingConflictSecondTuesday:true,calendarColoursAndWeekView:true});
  }
  await page.setViewportSize({width:390,height:844});
  await page.locator('.plc-support').screenshot({path:`${directory}/APM_L4-mobile.png`});
  assert.equal(errors.length,0,errors.join('\n'));
  writeFileSync(`${directory}/browser-results.json`,JSON.stringify({results,errors,requests,scope:'Synthetic academic boundary, actual build/preview/save and isolated SQLite. External HTTPS blocked.'},null,2));
  console.log(JSON.stringify({programmes:results.length,errors,screenshots:13,results}));
} finally {
  await browser.close();
}
