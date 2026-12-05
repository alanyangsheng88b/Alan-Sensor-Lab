"""Mac gateway: pinned SSH, authenticated HTTPS, no inference or camera ownership."""
import asyncio, os, sys, json, secrets, time, ssl, ipaddress, shlex, threading
from pathlib import Path
from aiohttp import web, ClientSession, ClientTimeout
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from runtime import CFG, RUN
from discovery import verify as verify_pin, find
from wifi_scan import parse_wifi_list
from connect_existing import SCRIPT as CONNECT_SCRIPT
from annotation_store import read_store, save_person, add_record
from connection_state import guidance
from usb_link import ensure_usb
from esp_status import probe as probe_esp, summarize as summarize_esp, pose_readiness
from handoff import describe as describe_handoff
PIN_LOCK=threading.Lock()
def verify(host,fingerprint,known_file):
 try:host=str(ipaddress.IPv4Address(host))
 except (ValueError,TypeError):return False
 candidate=RUN/('v48-pin-'+host)
 if not verify_pin(host,fingerprint,candidate):return False
 # Keep both channels in the known-hosts file; probing USB must not remove Wi-Fi.
 with PIN_LOCK:
  existing=known_file.read_text().splitlines() if known_file.exists() else []
  lines=[line for line in existing if not line.startswith(host+' ')]+candidate.read_text().splitlines()
  next_file=known_file.with_suffix('.next');next_file.write_text('\n'.join(dict.fromkeys(lines))+'\n');next_file.chmod(0o600);os.replace(next_file,known_file)
 return True
CHANNELS={}
WIRELESS_CHECK={}
try:WIFI_HOST=str(ipaddress.IPv4Address((RUN/'v48-wifi-address').read_text().strip()))
except (OSError,ValueError):WIFI_HOST=CFG.get('host')
ESP_CACHE={}
ESP_LOCK=asyncio.Lock()
HOST=None
SSH_STATE={}
DISCOVERY_LOCK=asyncio.Lock()
ANNOTATION_LOCK=asyncio.Lock()
ANNOTATION_PATH=ROOT/'.private/control-center/annotations.json'
STOP=asyncio.Event()
TUNNEL=None
LOGIN_ATTEMPTS=[]
SESSIONS={}
TOKEN=secrets.token_urlsafe(24)
ACTIONS={
 'memory-status':('场景记忆状态',['scene_memory/remote.py','status'],False),
 'memory-start':('启动场景记忆',['scene_memory/remote.py','start'],True),
 'memory-stop':('停止场景记忆',['scene_memory/remote.py','stop'],True),
 'cafe-status':('查询咖啡馆行为',['scene_memory/cafe/deploy.py','run','--','query'],False),
 'cafe-process-status':('咖啡馆进程状态',['scene_memory/cafe/deploy.py','status'],False),
 'cafe-start':('启动咖啡馆行为',['scene_memory/cafe/deploy.py','start'],True),
 'cafe-stop':('停止咖啡馆行为',['scene_memory/cafe/deploy.py','stop'],True),
}
def ssh_args(host=None):
 host=host or HOST
 if not host:raise RuntimeError('尚未发现指纹匹配的RDK')
 return ['ssh','-F','/dev/null','-o','UserKnownHostsFile="'+str(RUN/'v47_known_hosts')+'"','-o','StrictHostKeyChecking=yes','-o','HostKeyAlgorithms=ssh-ed25519','-o','BatchMode=yes','-o','ServerAliveInterval=5','-o','ServerAliveCountMax=2','-o','ConnectTimeout=5','-o','IdentitiesOnly=yes','-i',str(ROOT/'.private/ssh/rdk_ed25519'),CFG['user']+'@'+host]
async def run(args,timeout=20):
 p=await asyncio.create_subprocess_exec(*args,stdout=-1,stderr=-1,cwd=ROOT)
 try:out,err=await asyncio.wait_for(p.communicate(),timeout)
 except BaseException:
  p.kill();await p.wait();raise
 if p.returncode:raise RuntimeError((err or out).decode(errors='replace')[-2000:])
 return out.decode(errors='replace')[-100000:]
async def remote(cmd,timeout=20):return await run(ssh_args()+[cmd],timeout)
@web.middleware
async def security(r,handler):
 try:
  peer=ipaddress.ip_address(r.remote)
  if not (peer.is_private or peer.is_loopback):raise web.HTTPForbidden()
  if r.method!='GET' or r.path.startswith('/terminal'):
   if r.headers.get('Origin')!=r.scheme+'://'+r.host:raise web.HTTPForbidden(text='来源校验失败')
  local=r.scheme=='http' and peer.is_loopback and r.host=='127.0.0.1:8747'
  if r.scheme=='http' and not local:raise web.HTTPForbidden()
  if r.path not in ('/','/app.js','/style.css','/login','/healthz') and not local:
   sid=r.cookies.get('alan_session','')
   if SESSIONS.get(sid,0)<time.time():raise web.HTTPUnauthorized(text='请先登录')
  return await handler(r)
 except (RuntimeError, OSError, asyncio.TimeoutError) as e:return web.json_response({'error':str(e) or '设备响应超时'},status=503)
async def repair(r):
 if not DISCOVERY_LOCK.locked():
  async def attempt():
   try:await discover(None)
   except Exception as e:SSH_STATE.update(authenticated=False,command=False,error=str(e))
  asyncio.create_task(attempt())
 return web.json_response({'scheduled':True})
async def healthz(r):return web.json_response({'service':'alan-v47','version':2})
async def session(r):return web.json_response({'local':r.scheme=='http','authenticated':True})
async def shutdown(r):
 if r.scheme!='http':raise web.HTTPForbidden()
 STOP.set();return web.json_response({'ok':True})
async def login(r):
 d=await r.json()
 now=time.time();LOGIN_ATTEMPTS[:]=[t for t in LOGIN_ATTEMPTS if now-t<60]
 if len(LOGIN_ATTEMPTS)>=10:raise web.HTTPTooManyRequests()
 LOGIN_ATTEMPTS.append(now)
 # Limit guessing across clients without logging login secrets.
 await asyncio.sleep(.5)
 if not secrets.compare_digest(str(d.get('password','')),TOKEN):raise web.HTTPUnauthorized()
 sid=secrets.token_urlsafe(32);SESSIONS[sid]=time.time()+3600
 response=web.json_response({'ok':True});response.set_cookie('alan_session',sid,secure=True,httponly=True,samesite='Strict',max_age=3600);return response
async def tunnel_healthy():
 if not TUNNEL or TUNNEL.returncode is not None:return False
 try:
  async with ClientSession(timeout=ClientTimeout(total=2)) as c:
   async with c.get('http://127.0.0.1:18766/status') as res:return res.status==200
 except Exception:return False

def find_on_mac_subnet():
 """Bounded TCP discovery also finds DHCP addresses absent from ARP cache."""
 import subprocess,ipaddress,concurrent.futures
 interfaces=subprocess.run(['ifconfig','-l'],capture_output=True,text=True,timeout=3).stdout.split()[:24]
 networks=set()
 for interface in interfaces:
  ip=subprocess.run(['ipconfig','getifaddr',interface],capture_output=True,text=True,timeout=2).stdout.strip()
  mask=subprocess.run(['ipconfig','getoption',interface,'subnet_mask'],capture_output=True,text=True,timeout=2).stdout.strip()
  try:network=ipaddress.IPv4Network(ip+'/'+mask,strict=False)
  except ValueError:continue
  if network.is_private and network.num_addresses<=256:networks.add(network)
 if not networks:raise RuntimeError('未发现可扫描的小型本地IPv4网段；请检查Mac网络')
 def probe(h):
  import socket
  try:
   with socket.create_connection((str(h),22),timeout=.25):return str(h)
  except OSError:return None
 with concurrent.futures.ThreadPoolExecutor(max_workers=32) as pool:
  candidates=[h for h in pool.map(probe,(h for n in list(networks)[:4] for h in n.hosts())) if h][:16]
 for h in candidates:
  if verify(h,CFG['fingerprint'],RUN/'v47_known_hosts'):return h
 raise RuntimeError('同网段未发现固定指纹RDK；请从USB登录检查Wi-Fi')

async def discover(r):
 """Recheck the previously verified addresses and rebuild only broken tunnels."""
 global HOST,TUNNEL,SSH_STATE
 async with DISCOVERY_LOCK:
  def probe():
   history_file=RUN/'v47-host-history.json'
   try:history=json.loads(history_file.read_text())
   except (OSError,ValueError):history=[]
   for h in dict.fromkeys(['192.168.128.10',HOST,WIFI_HOST,CFG.get('host'),*history]):
    if h and verify(h,CFG['fingerprint'],RUN/'v47_known_hosts'):return h
   try:h=find(CFG,RUN)
   except RuntimeError:h=find_on_mac_subnet()
   if not verify(h,CFG['fingerprint'],RUN/'v47_known_hosts'):
    raise RuntimeError('发现地址但RDK主机指纹不匹配')
   return h
  SSH_STATE['phase']='自动发现'
  found=await asyncio.to_thread(probe)
  same_host=found==HOST
  HOST=found
  history_file=RUN/'v47-host-history.json'
  try:history=json.loads(history_file.read_text())
  except (OSError,ValueError):history=[]
  history_file.write_text(json.dumps(list(dict.fromkeys([found,*history]))[:8]));history_file.chmod(0o600)
  SSH_STATE.update(reachable=True,fingerprint=True,error='',phase='SSH重新认证')
  try:await remote('true')
  except RuntimeError:
   if HOST!='192.168.128.10' or not WIFI_HOST or not await asyncio.to_thread(verify,WIFI_HOST,CFG['fingerprint'],RUN/'v47_known_hosts'):raise
   await run(ssh_args(WIFI_HOST)+['true'],timeout=8)
   HOST=WIFI_HOST;same_host=False
  SSH_STATE.update(authenticated=True,command=True,phase='恢复预览')
  if same_host and await tunnel_healthy():
   return web.json_response({'host':HOST})
  if TUNNEL and TUNNEL.returncode is None:
   TUNNEL.terminate()
   await TUNNEL.wait()
  args=ssh_args()
  TUNNEL=await asyncio.create_subprocess_exec(
   *args[:-1],'-N','-o','ExitOnForwardFailure=yes',
   '-L','127.0.0.1:18766:127.0.0.1:8080',args[-1],
   stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
  return web.json_response({'host':HOST})

def mac_addresses():
 import subprocess,re
 text=subprocess.run(['ifconfig'],capture_output=True,text=True,timeout=3).stdout
 return re.findall(r'inet (?!127\.)([0-9.]+) netmask ([0-9a-fx]+)',text)

def tcp_reachable(host):
 import socket
 if not host:return False
 try:
  with socket.create_connection((host,22),timeout=2):return True
 except OSError:return False

async def validate_wireless(r=None):
 global WIRELESS_CHECK
 host=WIFI_HOST;check={'host':host,'checked':time.time(),'reachable':False,'fingerprint':False,'authenticated':False,'video':False}
 try:
  check['reachable']=await asyncio.to_thread(tcp_reachable,host)
  if not check['reachable']:raise RuntimeError('无线SSH端口不可达，请保留USB-C并检查Mac是否加入目标Wi-Fi')
  check['fingerprint']=await asyncio.to_thread(verify,host,CFG['fingerprint'],RUN/'v47_known_hosts')
  if not check['fingerprint']:raise RuntimeError('无线主机指纹不匹配，已拒绝连接')
  await run(ssh_args(host)+['true'],timeout=8);check['authenticated']=True
  video=json.loads(await run(ssh_args(host)+['curl --fail --max-time 3 -s http://127.0.0.1:8080/status'],timeout=8))
  check['video']=video.get('frames',0)>0 and not video.get('error')
  if not check['video']:check['error']='无线SSH成功，但原视频尚未就绪'
 except Exception as e:check['error']=str(e)
 WIRELESS_CHECK=check;CHANNELS['Wi-Fi']=dict(check)
 return web.json_response(describe_handoff(host,await asyncio.to_thread(mac_addresses),check))

async def startup(app):
 async def detect():
  try:CHANNELS['USB-adapter']=await asyncio.to_thread(ensure_usb)
  except Exception as e:CHANNELS['USB-adapter']={'error':str(e)}
  try:await discover(None)
  except Exception as e:SSH_STATE['error']=str(e)
 async def recover():
  last_check=0;last_switch=0
  # Passive reconnect after RDK power cycling or a changed DHCP address.
  # Network operations are read-only; never touch production Wi-Fi or services.
  while True:
   await asyncio.sleep(3)
   if HOST=='192.168.128.10' and time.monotonic()-last_switch>15 and not await asyncio.to_thread(tcp_reachable,HOST):
    last_switch=time.monotonic()
    try:await discover(None)
    except Exception as e:SSH_STATE.update(authenticated=False,command=False,error=str(e))
   if time.monotonic()-last_check<20:continue
   last_check=time.monotonic()
   if DISCOVERY_LOCK.locked():continue
   try:CHANNELS['USB-adapter']=await asyncio.to_thread(ensure_usb)
   except Exception as e:CHANNELS['USB-adapter']={'error':str(e)}
   for name,h in [('USB-C','192.168.128.10'),('Wi-Fi',WIFI_HOST)]:
    CHANNELS[name]={'host':h,'reachable':await asyncio.to_thread(tcp_reachable,h),'fingerprint':False,'authenticated':False}
    if CHANNELS[name]['reachable']:
     CHANNELS[name]['fingerprint']=await asyncio.to_thread(verify,h,CFG['fingerprint'],RUN/'v47_known_hosts')
     if CHANNELS[name]['fingerprint']:
      try:
       await run(ssh_args(h)+['true'],timeout=8);CHANNELS[name]['authenticated']=True
      except Exception:pass
   await validate_wireless()
   live=await asyncio.to_thread(tcp_reachable,HOST)
   if live and await tunnel_healthy():
    if await asyncio.to_thread(verify,HOST,CFG['fingerprint'],RUN/'v47_known_hosts'):
     if HOST=='192.168.128.10' or not CHANNELS['USB-C']['reachable']:continue
   try:await discover(None)
   except Exception as e:
    SSH_STATE.update(reachable=False,authenticated=False,command=False,error=str(e))
 app['detect']=asyncio.create_task(detect())
 app['recover']=asyncio.create_task(recover())

async def cleanup(app):
 for name in ('detect','recover'):app[name].cancel()
 await asyncio.gather(app['detect'],app['recover'],return_exceptions=True)
 if TUNNEL and TUNNEL.returncode is None:
  TUNNEL.terminate()
  await TUNNEL.wait()

ESP_RATE_SAMPLE=None
ESP_RATE_LAST={'source_hz':None,'packet_hz':None}
def esp_rates(esp,wireless):
 global ESP_RATE_SAMPLE,ESP_RATE_LAST
 sender=esp.get('sender',{});age=esp.get('sender_age_s');stamp=esp.get('sender_sampled')
 current=(wireless.get('session'),sender.get('source_frames'),sender.get('packets'),stamp)
 if not (esp.get('link_online') and isinstance(age,(int,float)) and 0<=age<10 and isinstance(stamp,(int,float)) and all(isinstance(x,int) for x in current[1:3])):
  ESP_RATE_SAMPLE=None;ESP_RATE_LAST={'source_hz':None,'packet_hz':None};return dict(ESP_RATE_LAST)
 if not ESP_RATE_SAMPLE or ESP_RATE_SAMPLE[0]!=current[0] or current[1]<ESP_RATE_SAMPLE[1] or current[2]<ESP_RATE_SAMPLE[2] or stamp<ESP_RATE_SAMPLE[3]:
  ESP_RATE_SAMPLE=current;ESP_RATE_LAST={'source_hz':None,'packet_hz':None}
 elif stamp-ESP_RATE_SAMPLE[3]>=1:
  elapsed=stamp-ESP_RATE_SAMPLE[3]
  ESP_RATE_LAST={'source_hz':round((current[1]-ESP_RATE_SAMPLE[1])/elapsed,2),'packet_hz':round((current[2]-ESP_RATE_SAMPLE[2])/elapsed,2)}
  ESP_RATE_SAMPLE=current
 return dict(ESP_RATE_LAST)

async def esp_presence(force=False):
 global ESP_CACHE
 async with ESP_LOCK:
  if force or time.time()-ESP_CACHE.get('checked',0)>8:
   try:ESP_CACHE=await asyncio.to_thread(probe_esp)
   except OSError as e:ESP_CACHE={'discovered':False,'checked':time.time(),'error':str(e)}
 return dict(ESP_CACHE)
async def esp_reconnect(r):
 result=await esp_presence(True)
 result['note']='已重发只读发现请求；不会改Wi-Fi、重启设备或发送模拟姿态'
 return web.json_response(result)

async def status(r):
 global WIFI_HOST
 ports=await asyncio.to_thread(serial_ports)
 result={'online':False,'host':HOST,'ssh':dict(SSH_STATE),'serial':ports,'updated':time.time()}
 try:
  result['ssh']['reachable']=await asyncio.to_thread(tcp_reachable,HOST)
  if not result['ssh']['reachable']:
   result['ssh'].update(fingerprint=False,authenticated=False,command=False)
   raise RuntimeError('SSH不可达；正在后台重连。如果RDK换网，请让Mac加入同一网络，或用串口恢复。')
  result['ssh']['fingerprint']=await asyncio.to_thread(verify,HOST,CFG['fingerprint'],RUN/'v47_known_hosts')
  if not result['ssh']['fingerprint']:raise RuntimeError('SSH主机指纹不匹配；已拒绝登录')
  code="""import json,subprocess,pathlib
r=lambda x:subprocess.run(x,shell=True,capture_output=True,text=True).stdout.strip()
mem={x.split(':')[0]:int(x.split()[1]) for x in pathlib.Path('/proc/meminfo').read_text().splitlines() if x.startswith(('MemTotal:','MemAvailable:'))}
health={};health_age=None
try:
 hp=pathlib.Path('/home/sunrise/digua-pose-v46/data/health.json');health=json.loads(hp.read_text());health_age=__import__('time').time()-hp.stat().st_mtime
except (OSError,ValueError):pass
print(json.dumps(dict(pose59=health.get('pose59',{}),pose59_age_s=health_age,pose59_sampled=health.get('sampled_unix'),ubuntu=r('. /etc/os-release; echo "$PRETTY_NAME"'),cpu_load=r('cut -d " " -f 1-3 /proc/loadavg'),memory=mem,temperature=float(r('cat /sys/class/thermal/thermal_zone0/temp'))/1000,wifi=r('nmcli -f GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS,IP4.GATEWAY device show wlan0'),signal=r('nmcli -t -f IN-USE,SIGNAL device wifi list --rescan no'),services=r('systemctl show digua-yolo.service digua-pose-v46.service -p Id -p ActiveState -p MainPID -p NRestarts'))))"""
  data=json.loads(await remote('python3 -c '+shlex.quote(code)))
  for line in data['wifi'].splitlines():
   if line.startswith('IP4.ADDRESS'):
    WIFI_HOST=str(ipaddress.IPv4Address(line.split(':',1)[1].strip().split('/')[0]))
    cache=RUN/'v48-wifi-address';cache.write_text(WIFI_HOST);cache.chmod(0o600);break
  SSH_STATE.update(result['ssh']);SSH_STATE.update(authenticated=True,command=True,phase='恢复预览');result.update(online=True,device=data,ssh=dict(SSH_STATE))
  try:
   async with ClientSession(timeout=ClientTimeout(total=3)) as c:
    async with c.get('http://127.0.0.1:18766/status') as resp:result['pose']=await resp.json()
  except Exception:result['pose']={'error':'原视频接口暂不可用'}
 except Exception as e:
  result['error']=str(e);result['ssh'].update(authenticated=False,command=False)
 SSH_STATE.update(result['ssh'])
 result['channels']=CHANNELS
 result['active_channel']='USB-C' if HOST=='192.168.128.10' else 'Wi-Fi'
 result['recovery']=guidance(result)
 result['ssh']['phase']=result['recovery']['state']
 result['mac_networks']=await asyncio.to_thread(mac_addresses)
 result['esp32']=summarize_esp(await esp_presence(),result.get('pose',{}).get('wireless'),result['online'])
 result['esp32']['serial_candidates']=ports
 result['esp32']['sender']=result.get('device',{}).get('pose59',{})
 result['esp32']['sender_age_s']=result.get('device',{}).get('pose59_age_s')
 result['esp32']['sender_sampled']=result.get('device',{}).get('pose59_sampled')
 result['pose_readiness']=pose_readiness(result.get('pose',{}),result.get('device',{}).get('services',''),result['esp32']['sender_age_s'])
 result['esp32'].update(esp_rates(result['esp32'],result.get('pose',{}).get('wireless',{})))
 result['handoff']=describe_handoff(WIFI_HOST,result['mac_networks'],WIRELESS_CHECK)
 return web.json_response(result)
def serial_ports():
 """Enumerate devices on every request, including after USB unplug/replug."""
 from serial.tools.list_ports import comports
 import subprocess
 rows=[];seen=set()
 for p in comports():
  desc=' '.join(str(v or '') for v in (p.device,p.description,p.hwid)).lower()
  if p.vid!=0x1a86 and not any(x in desc for x in ('wchusbserial','ch340','ch341','qinhen')):continue
  port=p.device
  # macOS pyserial may enumerate tty.* without the matching cu.* entry.
  if port.startswith('/dev/tty.'):
   candidate='/dev/cu.'+port[len('/dev/tty.'):]
   if Path(candidate).exists():port=candidate
  if not port.startswith('/dev/cu.') or port in seen:continue
  seen.add(port)
  try:
   proc=subprocess.run(['lsof','-Fpc',port],capture_output=True,text=True,timeout=2)
   busy=bool(proc.stdout.strip())
  except (OSError,subprocess.TimeoutExpired):busy=False
  rows.append({'port':port,'description':p.description,'busy':busy,
               'owner':('占用进程：'+ ' / '.join(line[1:] for line in proc.stdout.splitlines() if line.startswith(('p','c')))+'；使用 screen -ls 查看原会话，screen -r 恢复已分离会话') if busy else '可打开'})
 return rows

async def learning_history(r):
 try:
  code=(ROOT/'control_center/learning_history.py').read_text()
  data=json.loads(await remote('python3 -c '+shlex.quote(code)))
  return web.json_response(data)
 except Exception as e:
  raise web.HTTPServiceUnavailable(text='RDK历史读取失败：'+str(e))

async def connect_existing(r):
 try:
  await discover(None)
  output=await remote(CONNECT_SCRIPT,timeout=45)
  return web.json_response({'connected':True,'output':output})
 except Exception as e:
  raise web.HTTPServiceUnavailable(text='连接未就绪：'+str(e)+'；未修改网络、密钥或部署新服务')

async def annotations(r):
 """Mac-local labels and pose notes only; no changes to RDK databases."""
 if r.method=='GET':
  return web.json_response(await asyncio.to_thread(read_store,ANNOTATION_PATH))
 d=await r.json()
 async with ANNOTATION_LOCK:
  try:
   if d.get('action')=='save_person':
    result=await asyncio.to_thread(save_person,ANNOTATION_PATH,d.get('person_id',''),d.get('person_name',''))
   elif d.get('action')=='add_record':
    result=await asyncio.to_thread(add_record,ANNOTATION_PATH,d.get('person_id',''),d.get('pose',''),d.get('note',''),d.get('fps'))
   else:raise web.HTTPBadRequest(text='未知记录操作')
  except ValueError as e:raise web.HTTPBadRequest(text=str(e))
 return web.json_response(result)
async def serial_status(r):return web.json_response({'serial':await asyncio.to_thread(serial_ports)})

async def scan(r):
 """Read RDK wlan0 after a real rescan; return structured SSIDs, not spaced columns."""
 script="""import subprocess,json,time
rescan=subprocess.run(['sudo','-n','nmcli','--wait','15','device','wifi','rescan','ifname','wlan0'],capture_output=True,text=True,timeout=20)
time.sleep(2)
p=subprocess.run(['nmcli','-t','--escape','yes','-f','IN-USE,SSID,FREQ,SIGNAL,SECURITY','device','wifi','list','ifname','wlan0','--rescan','no'],capture_output=True,text=True,timeout=15)
if p.returncode:raise RuntimeError(p.stderr.strip() or '无法读取无线网络')
print(json.dumps({'rows':p.stdout,'warning':rescan.stderr.strip() if rescan.returncode else ''},ensure_ascii=False))
"""
 data=json.loads(await remote('python3 -c '+shlex.quote(script),timeout=45))
 networks=parse_wifi_list(data['rows'])
 return web.json_response({'networks':networks,'warning':data.get('warning',''),
                           'output':'\n'.join(f"{n['ssid']} · {n['band']} · {n['signal']}% · {n['security']}" for n in networks)})

WIFI_TX=None
WIFI_LOCK=asyncio.Lock()
async def wifi_call(data):
 source=(Path(__file__).parent/'rdk_wifi.py').read_text()
 p=await asyncio.create_subprocess_exec(*ssh_args(),'sudo -n python3 -c '+shlex.quote(source),stdin=-1,stdout=-1,stderr=-1)
 try:out,_=await asyncio.wait_for(p.communicate(json.dumps(data).encode()),12)
 except BaseException:
  if p.returncode is None:p.kill();await p.wait()
  raise
 if p.returncode:raise RuntimeError('配网请求未完成；RDK本机90秒未确认自动恢复')
 return json.loads(out)
async def wifi(r):
 global WIFI_TX
 d=await r.json();action=d.get('action')
 if action=='profiles':return web.json_response(await wifi_call({'action':'profiles'}))
 if action=='status':
  if WIFI_TX and time.time()>WIFI_TX['deadline']:
   try:
    current=(await remote('nmcli -g GENERAL.CON-UUID device show wlan0')).strip()
    if current==WIFI_TX['previous_uuid'] or (not WIFI_TX['previous_uuid'] and current in ('','--')):WIFI_TX['state']='已实测恢复原网络状态'
    else:WIFI_TX['state']='恢复期限已到，但尚未证实恢复原网络，请检查连接'
   except Exception:WIFI_TX['state']='恢复期限已到；管理连接不可达，回滚结果待核实'
  return web.json_response({'transaction':WIFI_TX})
 async with WIFI_LOCK:
  if action=='switch':
   if d.get('confirm')!='确认切换生产Wi-Fi':raise web.HTTPConflict(text='必须明确确认生产网络切换')
   if WIFI_TX and time.time()<WIFI_TX['deadline']:raise web.HTTPConflict(text='已有网络切换事务')
   priority=int(d.get('priority',100))
   if not -999999<=priority<=999999:raise web.HTTPBadRequest()
   prepared=await wifi_call({'action':'prepare','ssid':d.get('ssid',''),'password':d.get('password',''),'allow_offline':HOST=='192.168.128.10'})
   WIFI_TX={**prepared,'priority':priority,'ssid':d['ssid'],'deadline':time.time()+85,'state':'连接中'}
   tx=WIFI_TX
   async def activate():
    try:await wifi_call({**prepared,'action':'activate'})
    except Exception:pass
    while WIFI_TX is tx and time.time()<tx['deadline']:
     await asyncio.sleep(4)
     try:
      await discover(None)
      # A verified host is not enough: only keep after explicit user confirmation.
      current=await remote('nmcli -g GENERAL.CON-UUID device show wlan0')
      if current.strip()!=tx['uuid']:continue
      tx['state']='新网络已连接，请确认并保存';return
     except Exception:tx['state']='等待新IP；未确认将自动恢复'
    tx['state']='已到恢复期限，请重新检测原网络'
   asyncio.create_task(activate())
   return web.json_response({'transaction':WIFI_TX})
  if action not in ('keep','rollback') or not WIFI_TX:raise web.HTTPBadRequest()
  if time.time()>WIFI_TX['deadline']:raise web.HTTPConflict(text='事务已超时，请重新检测')
  if d.get('confirm')!='确认保存新网络' and action=='keep':raise web.HTTPConflict()
  await wifi_call({**WIFI_TX,'action':action});WIFI_TX=None
  return web.json_response({'ok':True})
REMOTE_ACTIONS={
 'pose-status':('姿态服务状态','systemctl show digua-yolo.service digua-pose-v46.service -p ActiveState -p MainPID -p NRestarts',False),
 'voice-status':('语音服务状态','systemctl show digua-yolo-voice.service -p ActiveState -p MainPID -p NRestarts',False),
 'logs':('近期姿态日志','journalctl -u digua-yolo.service -u digua-pose-v46.service -n 60 --no-pager',False),
 'pose-start':('启动姿态识别','sudo -n systemctl start digua-yolo.service digua-pose-v46.service',True),
 'pose-stop':('停止姿态识别','sudo -n systemctl stop digua-pose-v46.service digua-yolo.service',True),
}
ACTION_LOCK=asyncio.Lock()
async def script_action(name):
 # Do not import legacy runtime: its ensure_ssh can rediscover and rewrite connection.json.
 # The fixed shim is scoped to this child, using the gateway's pinned identity and current host.
 label,args,risk=ACTIONS[name]
 if name=='cafe-status':
  now=time.time();args=[*args,'--start',str(now-600),'--end',str(now)]
 options=ssh_args()[1:-1]
 target=ssh_args()[-1]
 await remote('true')
 wrapper=('import sys,runpy,types;sys.path.insert(0,"scripts");'
          'runtime=types.ModuleType("runtime");runtime.ssh_options=lambda:'+repr(options)+';'
          'runtime.target=lambda:'+repr(target)+';runtime.ensure_ssh=lambda:None;'
          'sys.modules["runtime"]=runtime;sys.argv='+repr(args)+';'
          'runpy.run_path(sys.argv[0],run_name="__main__")')
 return await run([str(ROOT/'.venv/bin/python'),'-c',wrapper],60)

def process_state(output):
 try:
  data=json.loads(output)
  if type(data.get('running')) is bool:return data
 except (TypeError,ValueError,AttributeError):pass
 raise RuntimeError('设备未返回有效进程状态；不推断服务运行情况')

async def scene_transition(name):
 service=name.split('-')[0]
 starting=name.endswith('-start')
 if starting:
  await remote('systemctl is-active --quiet digua-yolo.service')
 if name=='cafe-start':
  await remote('systemctl is-active --quiet digua-pose-v46.service')
  memory=process_state(await script_action('memory-status'))
  age=memory.get('status_age_s')
  if not memory['running'] or type(age) not in (int,float) or not 0<=age<=10:
   raise RuntimeError('先启动场景记忆并确认采集状态新鲜，再启动咖啡馆行为')
 if name=='memory-stop':
  cafe=process_state(await script_action('cafe-process-status'))
  if cafe['running']:raise RuntimeError('咖啡馆行为仍在运行；请先停止咖啡馆行为')
 output=await script_action(name)
 check=process_state(await script_action('memory-status' if service=='memory' else 'cafe-process-status'))
 if check['running']!=starting:raise RuntimeError('操作已返回，但独立状态检查未达到目标')
 return json.dumps({'command_output':output,'verified_process_running':check['running'],'status':check,
                    'note':'仅验证进程；采集数据新鲜度仍需检查'},ensure_ascii=False,indent=2)

async def action(r):
 d=await r.json();name=d.get('action')
 if not isinstance(name,str):raise web.HTTPBadRequest(text='无效操作')
 if name not in REMOTE_ACTIONS and name not in ACTIONS:raise web.HTTPNotFound()
 label,command,risk=(REMOTE_ACTIONS if name in REMOTE_ACTIONS else ACTIONS)[name]
 if risk and d.get('confirm')!=label:raise web.HTTPConflict(text='请确认：'+label)
 if name=='pose-stop':
  raise web.HTTPConflict(text='姿态与实时检测存在共享依赖；停止操作暂未开放')
 if not HOST:raise web.HTTPServiceUnavailable(text='尚未发现可信 RDK')
 if ACTION_LOCK.locked():raise web.HTTPConflict(text='已有服务操作正在执行，请稍后查询状态')
 async with ACTION_LOCK:
  if name=='pose-start':
   output=await remote(CONNECT_SCRIPT,timeout=45)
   await remote('systemctl is-active --quiet digua-yolo.service && systemctl is-active --quiet digua-pose-v46.service')
   return web.json_response({'output':output+'\n已复查两个 systemd 进程；仍需检查实时画面及认证ACK。'})
  if name in REMOTE_ACTIONS:return web.json_response({'output':await remote(command)})
  if risk:return web.json_response({'output':await scene_transition(name)})
  return web.json_response({'output':await script_action(name)})
async def proxy(r):
 path=r.match_info['path']
 if path not in ('status','interaction','health','snapshot.jpg','raw.jpg'):raise web.HTTPNotFound()
 # Independent tunnel; never claims or alters 8765.
 async with ClientSession(timeout=ClientTimeout(total=8)) as c:
  async with c.get('http://127.0.0.1:18766/'+path) as res:
   return web.Response(body=await res.read(),status=res.status,content_type=res.content_type,headers={'Cache-Control':'no-store'})
async def terminal(r):
 d=await r.json()
 if r.scheme!='http' and not secrets.compare_digest(str(d.get('password','')),TOKEN):raise web.HTTPUnauthorized()
 ticket=secrets.token_urlsafe(32);r.app['tickets'][ticket]=(time.time()+20,d.get('kind'),d.get('port'))
 return web.json_response({'ticket':ticket})
async def ws(r):
 ticket=r.app['tickets'].pop(r.query.get('ticket',''),None)
 if not ticket or ticket[0]<time.time():raise web.HTTPForbidden()
 _,kind,port=ticket
 s=None;p=None
 if kind=='serial':
  if port not in [x['port'] for x in serial_ports()]:raise web.HTTPBadRequest()
  busy=await asyncio.create_subprocess_exec('lsof','-t',port,stdout=-1,stderr=-1);out,_=await busy.communicate()
  if out:raise web.HTTPConflict(text='串口正被screen或其他程序占用，请先手工退出原会话')
  import serial
  try:
   s=serial.Serial(port=None,baudrate=115200,timeout=.1,exclusive=True)
   s.dtr=False;s.rts=False;s.port=port;s.open()
  except (serial.SerialException,OSError) as e:
   raise web.HTTPConflict(text='串口打开失败，请检查USB设备是否重新枚举、以及screen占用：'+str(e))
 elif kind=='ssh':
  # PTY supplies a real Linux interactive terminal; credentials remain in the Mac key store.
  import pty
  master,slave=pty.openpty()
  p=await asyncio.create_subprocess_exec(*ssh_args()[:-1],'-tt',ssh_args()[-1],stdin=slave,stdout=slave,stderr=slave)
  os.close(slave);os.set_blocking(master,False)
 else:raise web.HTTPBadRequest()
 w=web.WebSocketResponse(heartbeat=20,max_msg_size=4096);await w.prepare(r)
 async def output():
  while not w.closed:
   if r.scheme=='https' and SESSIONS.get(r.cookies.get('alan_session',''),0)<time.time():break
   if s:
    try:b=await asyncio.to_thread(s.read,4096)
    except (OSError,serial.SerialException):break
   else:
    try:b=os.read(master,4096)
    except BlockingIOError:b=b''
    except OSError:break
    if p.returncode is not None:break
   if b:await w.send_bytes(b)
   await asyncio.sleep(.03)
  await w.close()
 task=asyncio.create_task(output())
 try:
  async for msg in w:
   if msg.type==web.WSMsgType.TEXT:
    if s:s.write(msg.data.encode())
    else:os.write(master,msg.data.encode())
 finally:
  task.cancel();await asyncio.gather(task,return_exceptions=True)
  if s:s.close()
  if p:
   if p.returncode is None:p.terminate()
   await p.wait();os.close(master)
 return w
async def static(r):
 name=r.match_info.get('name','index.html')
 if name not in ('index.html','app.js','style.css'):raise web.HTTPNotFound()
 return web.FileResponse(Path(__file__).parent/name,headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'self'; connect-src 'self'; img-src 'self' blob:; frame-ancestors 'none'"})
def main():
 import argparse
 a=argparse.ArgumentParser();a.add_argument('--bind',default='127.0.0.1');a.add_argument('--port',type=int,default=8747);args=a.parse_args()
 cert=ROOT/'.private/control-center';cert.mkdir(mode=0o700,parents=True,exist_ok=True);cert.chmod(0o700)
 if not (cert/'cert.pem').exists():raise SystemExit('请先按README生成本机HTTPS证书')
 token=cert/'login.txt';global TOKEN
 if token.exists():TOKEN=token.read_text().strip()
 else:
  fd=os.open(token,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(fd,'w') as f:f.write(TOKEN)
 token.chmod(0o600)
 app=web.Application(middlewares=[security],client_max_size=4096);app['tickets']={}
 app.on_startup.append(startup);app.on_cleanup.append(cleanup)
 app.router.add_get('/healthz',healthz);app.router.add_get('/api/session',session);app.router.add_post('/api/gateway-stop',shutdown);app.router.add_get('/',static);app.router.add_post('/login',login)
 for path,fn in [('connect',connect_existing),('esp-reconnect',esp_reconnect),('handoff',validate_wireless),('repair',repair),('discover',discover),('scan',scan),('action',action),('terminal',terminal),('wifi',wifi)]:app.router.add_post('/api/'+path,fn)
 app.router.add_get('/api/learning-history',learning_history);app.router.add_get('/api/serial',serial_status);app.router.add_get('/api/annotations',annotations);app.router.add_post('/api/annotations',annotations);app.router.add_get('/api/status',status);app.router.add_get('/data/{path}',proxy);app.router.add_get('/terminal',ws);app.router.add_get('/{name}',static)
 ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cert/'cert.pem',cert/'key.pem')
 async def serve():
  runner=web.AppRunner(app,access_log=None);await runner.setup()
  try:
   await web.TCPSite(runner,'127.0.0.1',8747).start()
   await web.TCPSite(runner,args.bind,8748,ssl_context=ctx).start()
   await STOP.wait()
  finally:await runner.cleanup()
 asyncio.run(serve())
if __name__=='__main__':main()
