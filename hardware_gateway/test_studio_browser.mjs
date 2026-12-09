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
    assert.ok(!(await page.locator('#visionStudio').isVisible()));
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

// Authorized synthetic device fixture: tests actual WebSocket receive and the existing
// control path, not real hardware or server-side authentication.
const browser=await chromium.launch();
try {
  const page=await browser.newPage({viewport:{width:393,height:852}});
  const errors=[]; page.on('pageerror',e=>errors.push(e.message));
  const now=Date.now()/1000;
  const snapshot={type:'snapshot',broker:true,rdk_source:false,devices:[{device:'fixture-esp',transport:'mqtt',online:true,last_seen:now}],signals:[{device:'fixture-esp',signal:'level',transport:'mqtt',value:10,timestamp:now}],acks:[],commands:{'fixture-esp':{level:[0,100]}},mappings:[],runtime_mappings:[],host:{sampled_at:now,assets:[{id:'led:user',kind:'led',label:'fixture LED',origin:'leds',state:'detected',access:'read_only',values:{max_brightness:1},metrics:{brightness:{value:1,unit:''}},note:'read only'}],asset_history:[{timestamp:now,values:{'led:user/brightness':1}}]}};
  let sent=null, liveSocket=null;
  await page.routeWebSocket('wss://gateway.test/ws', ws=>{
    liveSocket=ws;
    ws.onMessage(msg=>{
      if(msg==='session'){ws.send(JSON.stringify({type:'ready'}));ws.send(JSON.stringify(snapshot));return}
      sent=JSON.parse(msg);
      ws.send(JSON.stringify({type:'result',status:'queued',request_id:'fixture-request'}));
    });
  });
  await page.route('https://gateway.test/**',async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/')return route.fulfill({contentType:'text/html',body:html});
    if(path==='/api/status')return route.fulfill({json:{role:'admin',guest_enabled:true,admin_configured:true}});
    if(path==='/api/vision-preview')return route.fulfill({contentType:'image/jpeg',body:Buffer.from('/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAAIAAgDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDyOiiiuw5D/9k=','base64')});
    return route.fulfill({status:403,json:{error:'fixture'}});
  });
  await page.goto('https://gateway.test/');
  await page.locator('[data-tab="devices"]').click();
  await page.locator('#assetGrid button').filter({hasText:'fixture LED'}).click();
  const camera={path:'1-2',product:'C100 fixture',vid_pid:'abcd:1234',nodes:['video0','video1'],speed_mbps:'480',has_serial:false};
  const emitCamera=(state,current,last,ai=false)=>{snapshot.host.camera_link={state,current,last,candidate_count:current?1:0,events:[],sampled_at:Date.now()/1000,identity_scope:'model_only'};snapshot.rdk_source=ai;liveSocket.send(JSON.stringify(snapshot))};
  emitCamera('video_nodes',camera,camera);
  await page.waitForFunction(()=>document.getElementById('usbCheckText').textContent==='已识别');
  assert.equal(await page.locator('#videoCheckText').textContent(),'已枚举');
  emitCamera('disconnected',null,camera);
  await page.waitForFunction(()=>document.getElementById('usbCheckText').textContent==='已断开');
  assert.ok((await page.locator('#cameraAdvice').textContent()).includes('重新插紧'));
  emitCamera('video_nodes',{...camera,path:'2-1',nodes:['video3']},camera,true);
  await page.waitForFunction(()=>document.getElementById('aiCheckText').textContent==='有新鲜 AI 数据');
  assert.ok((await page.locator('#cameraPath').textContent()).includes('2-1'));
  snapshot.vision={state:'live',sampled_at:Date.now()/1000,model:'tros-body',count:1,fps:9.8,people:[{points:[[10,20],[15,25]]}],hands:[{points:[[30,40],[35,45]]}]};
  liveSocket.send(JSON.stringify(snapshot));
  await page.locator('[data-tab="studio"]').click();
  await page.waitForFunction(()=>document.getElementById('visionPeople').textContent==='1');
  assert.equal(await page.locator('#visionSkeleton line').count(),2);
  await page.locator('#visionMirror').click();
  assert.equal(await page.locator('#visionViewport').getAttribute('data-mirror'),'true');
  await page.locator('#visionFocus').click();
  assert.ok(await page.locator('#visionStudio').evaluate(e=>e.classList.contains('vision-focus')));
  await page.locator('#visionFocus').click();
  await page.locator('#visionModeRaw').click();
  assert.equal(await page.locator('#visionModeRaw').getAttribute('aria-pressed'),'true');
  await page.waitForFunction(()=>document.getElementById('visionPreviewInfo').textContent.includes('已接收新 JPEG'));
  assert.ok(await page.locator('#visionImage').isVisible());
  await page.waitForFunction(()=>document.getElementById('visionImage').naturalWidth===8);
  await page.locator('#visionModeOverlay').click();
  await page.waitForFunction(()=>document.getElementById('visionPreviewInfo').textContent.includes('融合画面')&&document.getElementById('visionImage').naturalWidth===8);
  await page.locator('#visionModeSkeleton').click();
  assert.ok(!(await page.locator('#visionImage').isVisible()));

  snapshot.vision={state:'other_model',model:'yolov5',sampled_at:Date.now()/1000};snapshot.rdk_source=false;
  liveSocket.send(JSON.stringify(snapshot));
  await page.waitForFunction(()=>document.getElementById('visionState').textContent.includes('不是姿态模型'));
  assert.equal(await page.locator('#visionSkeleton line').count(),0);
  await page.locator('[data-tab="devices"]').click();
  snapshot.rdk_source=false;


  assert.ok(await page.locator('#assetDetail').getByText('最大亮度值').isVisible());
  assert.equal(await page.locator('#assetDetail button').count(),0);
  await page.locator('#assetGrid button').filter({hasText:'fixture-esp'}).click();
  await page.locator('#assetDetail').getByRole('button',{name:'进入授权控制'}).click();
  await page.locator('#value').fill('37');
  await page.locator('#send').click();
  await page.waitForFunction(()=>document.getElementById('result').textContent.includes('已发送'));
  assert.deepEqual(sent,{type:'command',device:'fixture-esp',signal:'level',value:37});
  assert.equal(errors.length,0,errors.join('; '));
  console.log('PASS authorized device studio fixture');
} finally {await browser.close()}
