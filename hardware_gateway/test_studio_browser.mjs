// Browser layout regression with synthetic API responses only; not physical acceptance.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { chromium, webkit } from 'playwright';

const html = await readFile(new URL('./index.html', import.meta.url), 'utf8');
const cases = [
  [chromium, {width:1440,height:900}, 'desktop'],
  [webkit, {width:393,height:852}, 'phone portrait'],
  [webkit, {width:852,height:393}, 'phone landscape'],
  [webkit, {width:320,height:568}, 'compact phone'],
];
for (const [engine, viewport, label] of cases) {
  const browser=await engine.launch();
  try {
    const page=await browser.newPage({viewport,hasTouch:label!=='desktop',isMobile:label!=='desktop' && engine===webkit});
    const errors=[];
    page.on('pageerror', e=>errors.push(e.message));
    await page.route('https://gateway.test/**', async route=>{
      const path=new URL(route.request().url()).pathname;
      if(path==='/') return route.fulfill({contentType:'text/html',body:html});
      if(path==='/api/status') return route.fulfill({json:{role:'guest',guest_enabled:true,admin_configured:true}});
      if(path==='/api/overview') return route.fulfill({json:{host:{sampled_at:Date.now()/1000},broker:true,rdk_source:false,online_count:0,device_count:0}});
      return route.fulfill({status:403,json:{error:'fixture: unauthorized'}});
    });
    await page.goto('https://gateway.test/');
    await page.locator('#overview').waitFor({state:'visible'});
    assert.equal(await page.locator('nav [data-tab]').count(),5,label);
    assert.ok(await page.locator('#overview .metric-label svg').count()>=6);
    assert.equal(await page.locator('#homeSession').isVisible(),false);
    assert.ok(await page.locator('#quickAdmin').isVisible());
    for(const tab of ['home','devices','studio','connect','my']){
      const a=page.locator('[data-tab="'+tab+'"]');
      await a.click();
      const box=await a.boundingBox();
      assert.ok(box && box.x>=-1 && box.y>=-1 && box.x+box.width<=viewport.width+1 && box.y+box.height<=viewport.height+1,label+' clipped tab '+tab);
      assert.equal(await a.getAttribute('aria-current'),'page');
      assert.equal(await page.locator('[data-page]:visible').count(),1);
      assert.ok(await page.locator('[data-page="'+tab+'"]').isVisible());
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1),label+' horizontal overflow');
    }
    await page.locator('[data-tab="devices"]').click();
    assert.ok(await page.locator('#deviceGate').isVisible());
    assert.ok(!(await page.locator('#control').isVisible()));
    assert.ok(!(await page.locator('#devicesSection').isVisible()));
    assert.ok(!(await page.locator('#assetStudio').isVisible()));
    await page.locator('[data-tab="studio"]').click();
    assert.ok(await page.locator('#studioGate').isVisible());
    assert.ok(!(await page.locator('#routeEditor').isVisible()));
    await page.locator('#workspaceMode').selectOption('engineer');
    assert.ok(!(await page.locator('#routeEditor').isVisible()));
    await page.goBack();
    assert.ok(await page.locator('[data-page="devices"]').isVisible());
    await page.locator('[data-tab="my"]').click();
    assert.ok(await page.locator('#directAdmin').isVisible());
    assert.equal(errors.length,0,errors.join('; '));
    console.log('PASS '+label);
  } finally { await browser.close(); }
}
