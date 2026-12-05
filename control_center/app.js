const $=id=>document.getElementById(id);let socket,view=false,busy=false,knownProfiles=[],scannedNetworks=[],lastDeviceStatus=null,scanRunning=false,lastScanAttempt=0,lastProfileAttempt=0;
async function api(path,data){const r=await fetch(path,data===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});if(!r.ok)throw Error(await r.text());return r.json()}
function error(e){$('error').textContent=e.message}
function bind(id,fn){$(id).onclick=()=>Promise.resolve().then(fn).catch(error)}
bind('signin',async()=>{await api('/login',{password:$('password').value});$('password').value='';$('login').hidden=true;$('workspace').hidden=false;await refresh();await initializePage()});

function setLinkState(el,passed,message){
 el.textContent=(passed?'已连接 · ':'未连接 · ')+message;
 el.classList.toggle('state-pass',Boolean(passed));
 el.classList.toggle('state-fail',!passed);
}
const sections={dashboard:'Dashboard',network:'Network',pose:'Pose',scene:'Scene',voice:'Voice',system:'System'};
function page(which){
 if(!Object.hasOwn(sections,which))which='dashboard';
 const pose=which==='pose';
 for(const [key,suffix] of Object.entries(sections)){
  $('page'+suffix).hidden=key!==which;
  $('nav'+suffix).classList.toggle('selected',key===which);
  $('nav'+suffix).setAttribute('aria-current',key===which?'page':'false');
 }
 if(!pose){if(view)togglePreview(false);autoFetchNetworks();}else{
  if(!view)togglePreview(true);
  loadAnnotations().catch(error);
  loadDeviceHistory().catch(error);
 }
}
function togglePreview(value){
 view=value===undefined?!view:Boolean(value);
 $('frame').hidden=!view;
 $('preview').textContent=view?'暂停实时画面':'打开实时画面';
}
function isKnown(ssid){return knownProfiles.some(p=>p.ssid===ssid)}
function chosenSsid(){return $('ssidManual').value||$('ssid').value}
function updateCredentialState(){
 const ssid=chosenSsid(),known=isKnown(ssid);
 $('wifiPassword').hidden=known;$('wifiPasswordLabel').hidden=known;
 if(known){
  $('wifiPassword').value='';
  $('credentialStatus').textContent='已知网络「'+ssid+'」：将直接复用 RDK 保存的连接配置，无需读取或显示密码。';
 }else{
  $('credentialStatus').textContent=ssid?'新网络「'+ssid+'」：如需要密码，请在下方输入。浏览器密码管理器可能仍显示自己的建议。':'选择网络后自动判断是否已保存凭据。';
 }
 const p=knownProfiles.find(p=>p.ssid===ssid);
 if(p)$('wifiPriority').value=p.priority;
}
function renderWifiOptions(){
 const current=$('ssid').value;
 const options=new Map();
 for(const n of scannedNetworks)options.set(n.ssid,{ssid:n.ssid,signal:n.signal,band:n.band,known:false});
 for(const p of knownProfiles)options.set(p.ssid,{...options.get(p.ssid),ssid:p.ssid,known:true});
 const placeholder=document.createElement('option');placeholder.value='';placeholder.textContent=options.size?'请选择 Wi-Fi':'暂无网络（可手动输入）';
 $('ssid').replaceChildren(placeholder,...[...options.values()].sort((a,b)=>Number(b.known)-Number(a.known)||(b.signal||0)-(a.signal||0)).map(n=>{
  const o=document.createElement('option');o.value=n.ssid;o.textContent=(n.known?'✓ 已保存 · ':'')+n.ssid+(n.band?' · '+n.band:'')+(Number.isFinite(n.signal)?' · '+n.signal+'%':'');return o;
 }));
 if(options.has(current))$('ssid').value=current;
 updateCredentialState();
}
async function loadKnown(){
 lastProfileAttempt=Date.now();
 const data=await api('/api/wifi',{action:'profiles'});
 knownProfiles=Array.isArray(data.profiles)?data.profiles:[];
 $('knownList').textContent=knownProfiles.length?knownProfiles.map(p=>p.ssid+' · '+(p.autoconnect?'自动连接':'手动')+' · 优先级 '+p.priority+' · 凭据仅由 RDK 保存').join('\n'):'RDK 暂无已保存的 Wi-Fi。';
 renderWifiOptions();
}
async function scanWifi(){
 if(scanRunning)return;
 scanRunning=true;lastScanAttempt=Date.now();
 $('scan').disabled=true;$('scanHint').textContent='正在通过 RDK 扫描附近网络…';
 try{
  const j=await api('/api/scan',{});
  scannedNetworks=Array.isArray(j.networks)?j.networks:[];
  $('networks').textContent=scannedNetworks.length?scannedNetworks.map(n=>n.ssid+' · '+n.band+' · '+n.signal+'% · '+n.security+(n.in_use?'（当前连接）':'')).join('\n'):'附近没有扫描到 Wi-Fi，可手动输入 SSID。';
  $('scanHint').textContent='已扫描 '+scannedNetworks.length+' 个网络'+(j.warning?' · '+j.warning:'');
  renderWifiOptions();
 }catch(e){$('scanHint').textContent='扫描暂不可用：'+e.message;throw e}
 finally{scanRunning=false;$('scan').disabled=false}
}
function autoFetchNetworks(){
 if($('workspace').hidden||$('pageNetwork').hidden||!lastDeviceStatus?.online)return;
 if(Date.now()-lastProfileAttempt>180000)loadKnown().catch(e=>{$('knownList').textContent='已保存网络读取失败：'+e.message});
 if(Date.now()-lastScanAttempt>180000)scanWifi().catch(()=>{});
}
async function initializePage(){
 const hash=location.hash.slice(1)||'dashboard';page(hash);
 if(hash==='network'&&!lastProfileAttempt){try{await loadKnown()}catch(e){$('knownList').textContent='暂时无法读取已保存网络：'+e.message}}
 autoFetchNetworks();
}
async function refresh(){let s=await api('/api/status');lastDeviceStatus=s;renderDashboard(s);const esp=s.esp32||{};$('espStatus').textContent=(esp.link_online?'认证联动在线':'联动未确认')+' · 屏幕IP：'+(esp.ip||'未知')+' · '+(esp.message||'正在检测')+' · SSID/网关：'+(esp.ssid||'当前固件发现接口未提供')+' · ESP显示帧率：未知 · RDK发送源帧率：'+(esp.source_hz??'采样中')+' Hz · UDP包率：'+(esp.packet_hz??'采样中')+' 包/秒 · 最近ACK：'+(esp.last_ack_seq??'未知');if($('espPoseStatus'))$('espPoseStatus').textContent=(esp.message||'未获取联动数据')+' · 发送数据年龄：'+(esp.sender_age_s==null?'未知':esp.sender_age_s.toFixed(1)+' 秒')+' · 59点发送包：'+(esp.sender?.packets??'未知')+' · 人体：'+(esp.sender?.body_count??'未知')+' · 手：'+(esp.sender?.hand_count??'未知');$('connection').textContent=s.online?'RDK 在线 · '+s.host:(s.serial?.length?'RDK 的 SSH 暂不可达；Mac 已识别 USB 串口。正在自动重新发现；若 RDK 尚未联网，请从串口恢复 Wi-Fi。':'RDK 的 SSH 暂不可达，正在后台重连；请检查 RDK 电源、Wi-Fi 和 USB 数据线。');$('status').textContent=JSON.stringify(s,null,2);$('handoffTitle').textContent=s.handoff.ready?'无线已就绪，可以拔线':'请保留USB-C，验证无线接续';$('handoffMessage').textContent=s.handoff.message;$('handoffMessage').closest('section').classList.toggle('ready',s.handoff.ready);$('usbSummary').textContent=s.active_channel==='USB-C'&&s.online?'当前正在使用 · '+s.host:(s.channels['USB-C']?.authenticated?'可用，备用':'未验证或未连接');$('wifiSummary').textContent=s.handoff.ready?'无线SSH与视频验证通过':(s.handoff.host||'尚无地址')+' · 尚未通过拔线验证';$('networkPair').textContent='Mac：'+s.mac_networks.map(n=>n[0]).join(' / ')+'\nRDK无线：'+(s.handoff.host||'未知');$('recovery').textContent=s.online?'管理连接正常 · 当前使用 '+s.active_channel+'。拔线前请完成下方无线验证。':s.recovery.reason+' 下一步：'+s.recovery.next;let d=s.device||{},ssh=s.ssh||{};let wifi={};for(let line of (d.wifi||'').split('\n')){let i=line.indexOf(':');if(i>0)wifi[line.slice(0,i)]=line.slice(i+1).trim()}let signal=(d.signal||'').split('\n').find(x=>x.startsWith('*:'))?.slice(2);let services=(d.services||'').split(/\n\n/).map(x=>{let id=x.match(/Id=(.*)/)?.[1];let active=x.match(/ActiveState=(.*)/)?.[1];return id+' · '+(active==='active'?'运行中':active||'未知')}).join('\n');let rows=[['RDK连接',s.online?'在线':'离线',s.host||'未发现',d.ubuntu||s.error||'检测中'],['系统资源',d.temperature==null?'未知':d.temperature.toFixed(1)+' °C','CPU负载 '+(d.cpu_load||'未知'),d.memory?'可用 / 总内存 '+Math.round(d.memory.MemAvailable/1024)+' / '+Math.round(d.memory.MemTotal/1024)+' MB':'内存未知'],['Wi-Fi',wifi['GENERAL.STATE']?.startsWith('100')?'已连接':'未连接或未知',wifi['GENERAL.CONNECTION']||'SSID未知','IP '+(wifi['IP4.ADDRESS[1]']||'未知'),'网关 '+(wifi['IP4.GATEWAY']||'未知'),'信号 '+(signal?signal+'%':'未知')],['SSH','端口 '+(ssh.reachable?'可达':'未证实'),'固定指纹 '+(ssh.fingerprint?'匹配':'未证实'),'身份验证 '+(ssh.authenticated?'成功':'失败或未完成'),'执行命令 '+(ssh.command?'成功':'未完成')],['USB串口',s.serial.length?'CH340已连接':'未连接',...s.serial.map(p=>p.port+' · '+p.owner)],['Alan姿态',d.services?services:'服务未知','FPS '+(s.pose?.fps?.toFixed(2)||'未知')]];$('cards').replaceChildren(...rows.map(row=>{let el=document.createElement('article');let h=document.createElement('h3');h.textContent=row[0];el.append(h);for(let text of row.slice(1)){let p=document.createElement('p');p.textContent=text;el.append(p)}return el}));const usbOk=Boolean(s.channels?.['USB-C']?.authenticated);const wifiOk=Boolean(s.handoff?.ready||(s.online&&s.active_channel==='Wi-Fi'&&s.pose&&!s.pose.error));setLinkState($('usbSummary'),usbOk,usbOk?(s.active_channel==='USB-C'?'正在管理 · ':'备用可用 · ')+(s.channels['USB-C']?.host||'192.168.128.10'):'未通过 SSH 验证');setLinkState($('wifiSummary'),wifiOk,wifiOk?'已验证 SSH 与视频 · '+(s.handoff.host||'当前无线IP'):'尚未通过无线接续验证');$('poseChannel').textContent=s.online?s.active_channel+' · '+s.host:'离线';$('poseChannel').classList.toggle('state-pass',Boolean(s.online));$('poseChannel').classList.toggle('state-fail',!s.online);const activeServices=(d.services||'');const poseUp=s.pose_readiness?.ready===true;$('poseServiceStatus').textContent=s.online?(poseUp?'59点姿态运行中':'姿态未就绪'):'设备离线';$('poseServiceStatus').classList.toggle('state-pass',s.online&&poseUp);$('poseServiceStatus').classList.toggle('state-fail',!s.online||!poseUp);$('fpsValue').textContent=Number.isFinite(s.pose?.fps)?s.pose.fps.toFixed(2):'—';autoFetchNetworks();let selected=$('ports').value;$('ports').replaceChildren(...s.serial.map(p=>{let o=document.createElement('option');o.value=p.port;o.textContent=p.port+' · '+p.owner;return o}));if(s.serial.some(p=>p.port===selected))$('ports').value=selected;$('serial').disabled=!s.serial.length;$('serialHint').textContent=!s.serial.length?'未发现 CH340；拔插 USB 后点击刷新。如果 macOS 系统也无此设备，请检查数据线、供电、接口和驱动。':s.serial.some(p=>p.busy)?'检测到串口被 screen 或其他进程占用。请在 Mac 使用 screen -ls、screen -d -r 恢复原会话，不要重复打开。':'USB 串口可用，点击「串口终端」打开。';}
bind('refresh',refresh);bind('discover',async()=>{await api('/api/repair',{});$('recovery').textContent='正在后台自动发现与重新认证…';await refresh()});bind('scan',scanWifi);
bind('serialRefresh',refresh);
// V1.1: fixed operator actions; no arbitrary command input outside the authenticated terminal.
const safeActions=[
 ['pose-status','姿态服务状态','actions'],['pose-start','启动姿态识别','actions',true],['voice-status','语音服务状态','voiceActions'],
 ['logs','近期姿态日志','systemActions'],['memory-status','场景记忆状态','sceneActions'],
 ['cafe-process-status','咖啡馆进程状态','sceneActions'],['cafe-status','查询咖啡馆行为','sceneActions'],
 ['memory-start','启动场景记忆','sceneActions',true],['memory-stop','停止场景记忆','sceneActions',true],
 ['cafe-start','启动咖啡馆行为','sceneActions',true],['cafe-stop','停止咖啡馆行为','sceneActions',true]
];
const resultIds={actions:'result',sceneActions:'sceneResult',voiceActions:'voiceResult',systemActions:'systemResult'};
let actionBusy=false, previewSource='snapshot.jpg',rotation=0,mirrored=false;
async function performAction(id,label,resultId,button,risk=false){
 if(actionBusy)return;
 if(risk&&!confirm('确认'+label+'？仅控制已安装的服务，不切换部署版本。'))return;
 actionBusy=true;button.disabled=true;$(resultId).textContent=risk?'正在执行并复查进程状态…':'正在读取设备…';
 let outcome='请求完成（不代表硬件验收）';
 try{const data=await api('/api/action',{action:id,confirm:risk?label:''});$(resultId).textContent=data.output||'未返回内容';}
 catch(e){outcome='请求失败';$(resultId).textContent=e.message;}
 finally{actionBusy=false;button.disabled=false;const item=document.createElement('p');item.textContent=new Date().toLocaleTimeString()+' · '+label+' · '+outcome;$('operationHistory').prepend(item);while($('operationHistory').children.length>20)$('operationHistory').lastElementChild.remove();}
}
for(const [id,label,target,risk] of safeActions){
 const b=document.createElement('button');b.textContent=label;b.onclick=()=>performAction(id,label,resultIds[target],b,risk);$(target).append(b);
}
function displayValue(v,unit=''){return typeof v==='number'&&Number.isFinite(v)?v.toFixed(2)+unit:'未获取'}
function renderDashboard(s){
 const d=s.device||{},p=s.pose||{},e=s.esp32||{};
 const rows=[['RDK',s.online?'已验证管理连接':'未连接'],['ESP32',e.link_online===true?'认证联动在线':'未确认'],
 ['摄像头',p.error||!s.online?'画面源未确认':(Number.isFinite(p.frames)?'状态接口返回帧计数':'待取帧验证')],
 ['推理 FPS',displayValue(p.fps,' FPS')],['BPU 耗时','未获取'],['端到端延迟','未获取'],
 ['CPU 负载',d.cpu_load||'未获取'],['内存',Number.isFinite(d.memory?.MemTotal)&&Number.isFinite(d.memory?.MemAvailable)?Math.round(d.memory.MemAvailable/1024)+' / '+Math.round(d.memory.MemTotal/1024)+' MB 可用':'未获取']];
 $('dashboardMetrics').replaceChildren(...rows.map(([name,value])=>{const a=document.createElement('article'),h=document.createElement('h3'),v=document.createElement('p');h.textContent=name;v.textContent=value;a.append(h,v);return a}));
 $('dashboardUpdated').textContent='网关采样：'+(Number.isFinite(s.updated)?new Date(s.updated*1000).toLocaleTimeString():'未知');
 const sys=(d.services||'').split(/\n\s*\n/).map(x=>Object.fromEntries(x.split('\n').filter(y=>y.includes('=')).map(y=>[y.slice(0,y.indexOf('=')),y.slice(y.indexOf('=')+1)])));
 const state=id=>!s.online?'未连接':({active:'运行中（进程）',inactive:'已停止',activating:'启动中',deactivating:'停止中',failed:'故障'}[sys.find(x=>x.Id===id)?.ActiveState]||'未确认');
 const services=[['实时检测',state('digua-yolo.service'),'pose-status','查询检测/姿态'],['姿态识别',!s.online?'未连接':s.pose_readiness?.ready===true?'运行中（就绪检查）':state('digua-pose-v46.service'),'pose-status','查询姿态'],
 ['场景记忆',s.online?'待主动查询':'未连接','memory-status','查询进程'],['咖啡馆行为',s.online?'待主动查询':'未连接','cafe-process-status','查询进程'],['语音',s.online?'待主动查询':'未连接','voice-status','查询进程']];
 $('serviceCards').replaceChildren(...services.map(([name,status,id,label])=>{const a=document.createElement('article'),h=document.createElement('h3'),v=document.createElement('p'),b=document.createElement('button');h.textContent=name;v.textContent=status;b.textContent=label;b.className='secondary';b.disabled=!s.online;b.onclick=()=>performAction(id,label,'dashboardResult',b);a.append(h,v,b);return a}));
}
bind('dashboardRefresh',refresh);
bind('dashboardPreview',()=>navigate('pose'));
function setSource(raw){previewSource=raw?'raw.jpg':'snapshot.jpg';$('sourceRaw').setAttribute('aria-pressed',String(raw));$('sourceAnnotated').setAttribute('aria-pressed',String(!raw))}
bind('sourceRaw',()=>setSource(true));bind('sourceAnnotated',()=>setSource(false));
function transformPreview(){$('frame').style.transform='rotate('+rotation+'deg) scaleX('+(mirrored?-1:1)+')';$('mirrorView').setAttribute('aria-pressed',String(mirrored));}
bind('mirrorView',()=>{mirrored=!mirrored;transformPreview()});bind('rotateView',()=>{rotation=(rotation+90)%360;transformPreview()});
let dashboardBusy=false;
setInterval(async()=>{if($('workspace').hidden||$('pageDashboard').hidden||dashboardBusy)return;dashboardBusy=true;
 try{const r=await fetch('/data/snapshot.jpg',{cache:'no-store'});if(!r.ok||!r.headers.get('content-type')?.startsWith('image/'))throw Error('画面源不可用');const url=URL.createObjectURL(await r.blob()),img=$('dashboardFrame'),old=img.src;img.src=url;img.hidden=false;if(old.startsWith('blob:'))URL.revokeObjectURL(old);$('dashboardFrameState').textContent='网关返回画面；不代表推理实时性已验证';}
 catch(e){$('dashboardFrame').hidden=true;$('dashboardFrameState').textContent='当前无法获取画面';}finally{dashboardBusy=false;}
},2000);
bind('preview',()=>togglePreview());setInterval(async()=>{if(!view||busy||$('pagePose').hidden)return;busy=true;try{const r=await fetch('/data/'+previewSource,{cache:'no-store'});if(!r.ok)throw Error('原视频源不可用');const u=URL.createObjectURL(await r.blob()),old=$('frame').src;$('frame').src=u;if(old.startsWith('blob:'))URL.revokeObjectURL(old);$('pose').textContent=JSON.stringify(await api('/data/status'),null,2)}catch(e){$('pose').textContent='画面暂不可用，正在等待自动重连…'}finally{busy=false}},1000);
async function terminal(kind){if(socket)socket.close();let t=await api('/api/terminal',{kind,port:$('ports').value,password:$('terminalPassword').value});$('terminalPassword').value='';socket=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/terminal?ticket='+encodeURIComponent(t.ticket));socket.binaryType='arraybuffer';let decoder=new TextDecoder();socket.onopen=()=>{$('terminalState').textContent='已连接'};socket.onmessage=e=>{$('terminal').textContent+=decoder.decode(e.data,{stream:true});$('terminal').textContent=$('terminal').textContent.slice(-100000);$('terminal').scrollTop=$('terminal').scrollHeight};socket.onclose=()=>{$('terminalState').textContent=kind==='ssh'?'SSH会话已断开；网关恢复连接后可重新打开，已输入命令不会自动重放。':'串口已断开；请检查设备和screen占用。'};socket.onerror=()=>{$('terminalState').textContent='连接失败'};}
bind('ssh',()=>terminal('ssh'));bind('serial',()=>{navigate('system');return terminal('serial')});bind('close',()=>socket?.close());function send(s){if(socket?.readyState===1)socket.send(s)}$('send').onsubmit=e=>{e.preventDefault();send($('command').value+'\r');$('command').value=''};bind('interrupt',()=>send('\x03'));bind('enter',()=>send('\r'));setInterval(()=>{if(!$('workspace').hidden)refresh().catch(error)},5000);

async function enter(){try{let s=await api('/api/session');$('login').hidden=true;$('workspace').hidden=false;$('terminalPassword').hidden=s.local;await refresh();await initializePage()}catch(e){if(location.protocol==='http:')error(e)}}enter();
bind('stopGateway',async()=>{if(confirm('关闭Mac网关？RDK生产服务继续运行。')){await api('/api/gateway-stop',{});$('connection').textContent='网关已关闭；双击启动器可重新启动'}});
bind('wifiConnect',async()=>{let ssid=$('ssidManual').value||$('ssid').value;if(!ssid){error(new Error('请先扫描或手动输入完整 SSID'));return}if(!confirm('确认切换生产Wi-Fi到 '+ssid+'？需要让 Mac 与 RDK 能在新网络互通；90 秒未保存将由 RDK 自动恢复。'))return;try{let t=await api('/api/wifi',{action:'switch',ssid,password:$('wifiPassword').value,priority:Number($('wifiPriority').value),confirm:'确认切换生产Wi-Fi'});$('wifiProgress').textContent=JSON.stringify(t)}finally{$('wifiPassword').value=''}});
bind('wifiKeep',async()=>{if(confirm('确认RDK已经连接目标网络并能正常访问？')){$('wifiProgress').textContent=JSON.stringify(await api('/api/wifi',{action:'keep',confirm:'确认保存新网络'}))}});
bind('wifiRollback',async()=>{$('wifiProgress').textContent=JSON.stringify(await api('/api/wifi',{action:'rollback'}))});
setInterval(async()=>{if($('workspace').hidden)return;try{let t=await api('/api/wifi',{action:'status'});if(t.transaction)$('wifiProgress').textContent=t.transaction.state+' · '+t.transaction.ssid+' · 剩余 '+Math.max(0,Math.round((t.transaction.deadline-Date.now()/1000)))+'秒'}catch(e){}},3000);

let serialPolling=false;
setInterval(async()=>{if($('workspace').hidden||serialPolling)return;serialPolling=true;try{let s=await api('/api/serial'),selected=$('ports').value;$('ports').replaceChildren(...s.serial.map(p=>{let o=document.createElement('option');o.value=p.port;o.textContent=p.port+' · '+p.owner;return o}));if(s.serial.some(p=>p.port===selected))$('ports').value=selected}catch(e){}finally{serialPolling=false}},3000);

bind('knownNetworks',loadKnown);

$('ssid').onchange=()=>{$('ssidManual').value='';updateCredentialState()};
$('ssidManual').oninput=updateCredentialState;

bind('verifyWireless',async()=>{$('verifyWireless').disabled=true;$('handoffMessage').textContent='正在从Mac独立验证无线SSH与视频，请保留USB-C…';try{await api('/api/handoff',{});await refresh()}finally{$('verifyWireless').disabled=false}});

function navigate(which){history.replaceState(null,'',location.pathname+location.search+'#'+which);page(which)}
for(const [key,suffix] of Object.entries(sections))bind('nav'+suffix,()=>navigate(key));
window.addEventListener('hashchange',()=>page(location.hash.slice(1)||'dashboard'));

function renderAnnotations(data){
 const people=Object.entries(data.people||{});
 const persons=people.map(([id,name])=>{
  const box=document.createElement('div'),h=document.createElement('strong'),s=document.createElement('small');
  box.className='record-item';h.textContent=name;s.textContent='ID：'+id;box.append(h,s);return box;
 });
 $('personList').replaceChildren(...(persons.length?persons:[document.createTextNode('暂无人物名称')]));
 const records=(data.records||[]).map(record=>{
  const box=document.createElement('div'),h=document.createElement('strong'),meta=document.createElement('small'),desc=document.createElement('p');
  box.className='record-item';h.textContent=record.pose;
  meta.textContent=(record.time||'')+' · '+(record.person_name||record.person_id||'未指定人物')+(record.fps!=null?' · '+record.fps+' FPS':'');
  desc.textContent=record.note||'无备注';box.append(h,meta,desc);return box;
 });
 $('observationList').replaceChildren(...(records.length?records:[document.createTextNode('暂无动作记录')]));
}
async function loadAnnotations(){renderAnnotations(await api('/api/annotations'))}
bind('reloadAnnotations',loadAnnotations);
bind('savePerson',async()=>{
 const id=$('personId').value,name=$('personName').value;
 if(!id.trim()||!name.trim())throw Error('请填写人物 ID 和人物名称');
 renderAnnotations(await api('/api/annotations',{action:'save_person',person_id:id,person_name:name}));
 $('annotationMessage').textContent='人物名称已保存到 Mac 本机；未写入 RDK 学习数据库。';
});
bind('saveRecord',async()=>{
 const pose=$('poseName').value;if(!pose.trim())throw Error('请输入姿势 / 动作名称');
 renderAnnotations(await api('/api/annotations',{action:'add_record',person_id:$('personId').value,pose,note:$('poseNotes').value,fps:lastDeviceStatus?.pose?.fps}));
 $('annotationMessage').textContent='已保存一条本机姿势记录；未触发模型训练。';
 $('poseNotes').value='';
});

bind('espReconnect',async()=>{await api('/api/esp-reconnect',{});await refresh()});

function setPreviewSize(size){
 const panel=$('previewPanel');
 panel.classList.toggle('preview-small',size==='small');
 panel.classList.toggle('preview-full',size==='full');
 for(const [id,value] of [['viewFull','full'],['viewMedium','medium'],['viewSmall','small']])$(id).setAttribute('aria-pressed',String(value===size));
}
bind('viewSmall',async()=>{if(document.fullscreenElement)await document.exitFullscreen();setPreviewSize('small')});
bind('viewMedium',async()=>{if(document.fullscreenElement)await document.exitFullscreen();setPreviewSize('medium')});
bind('viewFull',async()=>{setPreviewSize('full');try{if($('previewPanel').requestFullscreen)await $('previewPanel').requestFullscreen()}catch(e){/* CSS full-window view remains available. */}});
document.addEventListener('fullscreenchange',()=>{if(!document.fullscreenElement&&$('previewPanel').classList.contains('preview-full'))setPreviewSize('medium')});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!document.fullscreenElement)setPreviewSize('medium')});
function historyItem(title,detail){const item=document.createElement('article');item.className='record-item';const strong=document.createElement('strong');strong.textContent=title;const p=document.createElement('p');p.textContent=detail;item.append(strong,p);return item}
function historyDate(value){return new Date(value*1000).toLocaleString()}
async function loadDeviceHistory(){
 try{
  const d=await api('/api/learning-history');
  $('rdkPeople').replaceChildren(...d.people.map(p=>historyItem(p.name,'ID '+p.id+' · 外观样本 '+p.appearance_count+' · '+historyDate(p.created))));
  $('rdkSamples').replaceChildren(...d.samples.map(s=>historyItem(s.label,'样本 '+s.id+' · '+(s.valid?'有效':'已撤销')+' · 质量 '+s.quality.toFixed(3)+' · '+historyDate(s.created))));
  $('rdkVersions').replaceChildren(...d.versions.map(v=>historyItem('版本 '+v.id,v.reason+' · '+historyDate(v.created))));
  if(!d.people.length)$('rdkPeople').textContent='设备暂无人物档案';
  if(!d.samples.length)$('rdkSamples').textContent='设备暂无动作样本';
  $('historyStatus').textContent='已从设备读取 · 人物 '+d.counts.profiles+' · 动作样本 '+d.counts.action_samples+' · 学习版本 '+d.counts.action_versions+' · '+new Date().toLocaleTimeString()+'（最多显示128人物、200样本和50版本）';
 }catch(e){
  for(const id of ['rdkPeople','rdkSamples','rdkVersions'])$(id).replaceChildren();
  $('historyStatus').textContent='设备历史读取失败：'+e.message;throw e;
 }
}
bind('reloadHistory',loadDeviceHistory);
setInterval(()=>{if(!$('workspace').hidden&&!$('pagePose').hidden)loadDeviceHistory().catch(()=>{})},15000);
