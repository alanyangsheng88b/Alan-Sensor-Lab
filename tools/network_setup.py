#!/usr/bin/env python3
"""Local-only Wi-Fi UI over the existing RDK USB console; never logs credentials."""
import sys,json,time,re,getpass,shlex,secrets,threading,subprocess,base64,os
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from runtime import ROOT,CFG
import serial
class Console:
 def __init__(self,port):
  self.s=serial.Serial(port=None,baudrate=115200,timeout=.1);self.s.dtr=False;self.s.rts=False;self.s.port=port;self.s.open();self.lock=threading.Lock()
 def send(self,s):self.s.write(s.encode());self.s.flush()
 def wait(self,pattern,seconds=15):
  b=b'';end=time.monotonic()+seconds
  while time.monotonic()<end:
   b+=self.s.read(4096);b=b[-131072:]
   b=re.sub(rb'\x1b\[[0-?]*[ -/]*[@-~]',b'',b)
   m=re.search(pattern,b,re.M|re.I)
   if m:return b,m
  raise RuntimeError('RDK USB响应超时；未保存串口原始输出')
 def login(self):
  self.send('\r');b,_=self.wait(rb'(?:^|\n)(?:ubuntu )?login:|sunrise@[^\r\n]*[$#] ?',8)
  if re.search(rb'(?:^|\n)(?:ubuntu )?login:',b,re.I):
   self.send('sunrise\r');self.wait(rb'Password:');p=getpass.getpass('仅在此Terminal输入RDK sunrise登录密码：');self.send(p+'\r');del p
   b,_=self.wait(rb'(?:^|\n)(?:ubuntu )?login:|Login incorrect|sunrise@[^\r\n]*[$#] ?')
   if b'Login incorrect' in b or re.search(rb'(?:^|\n)(?:ubuntu )?login:',b,re.I):raise RuntimeError('登录未通过')
 def command(self,cmd,timeout=15):
  marker='__DONE_'+secrets.token_hex(6)+'__';self.send(cmd+"; printf '\\n"+marker+"%s\\n' \"$?\"\r")
  b,m=self.wait(rb'^'+marker.encode()+rb'(\d+)\r?$',timeout)
  lines=b[:m.start()].decode(errors='replace').replace('\r','').splitlines()
  # First line is shell echo; never expose it (commands may contain public metadata).
  return '\n'.join(lines[1:]),int(m.group(1))
 def scan(self):
  _,priv=self.command('sudo -n true')
  prefix='sudo -n ' if priv==0 else ''
  _,rc=self.command(prefix+'nmcli device wifi rescan ifname wlan0',20)
  if rc:raise RuntimeError('扫描请求失败，请检查无线网卡权限')
  time.sleep(3)
  s,rc=self.command('nmcli -t --escape yes -f SSID,SIGNAL,SECURITY device wifi list ifname wlan0 --rescan no',20)
  if rc:raise RuntimeError('扫描失败，请检查wlan0')
  rows=[]
  for line in s.splitlines():
   parts=re.split(r'(?<!\\):',line)
   if len(parts)==3 and parts[1].isdigit():rows.append({'ssid':parts[0].replace('\\:',':').replace('\\\\','\\'),'signal':int(parts[1]),'security':parts[2]})
  return rows
 def connect(self,ssid,password):
  if not ssid or len(ssid.encode())>32 or any(x in ssid+password for x in '\r\n\0'):raise ValueError('网络名称或密码格式不正确')
  _,rc=self.command('sudo -n true');prefix='sudo -n ' if rc==0 else ''
  marker='__WIFI_'+secrets.token_hex(6)+'__'
  self.send(prefix+'nmcli --colors no -w 75 --ask device wifi connect '+shlex.quote(ssid)+" ifname wlan0; printf '\\n"+marker+"%s\\n' \"$?\"\r")
  b,m=self.wait(rb'^'+marker.encode()+rb'(\d+)\r?$|Password[^\r\n]*:',85)
  if m.group(1) is None:
   self.send(password+'\r');del password
   b,m=self.wait(rb'^'+marker.encode()+rb'(\d+)\r?$',85)
  if int(m.group(1)):raise RuntimeError('连接失败，请检查密码、2.4GHz覆盖及NetworkManager权限')
  # NetworkManager stores profiles; only the chosen profile is changed.
  self.command(prefix+'nmcli connection modify '+shlex.quote(ssid)+' connection.autoconnect yes')
  return self.identity()
 def identity(self):
  s,rc=self.command('ip -4 -o addr show dev wlan0');ips=re.findall(r'inet (\d+\.\d+\.\d+\.\d+)/',s)
  if not ips:return {'connected':False}
  return {'connected':True,'host':ips[0]}
 def install_key(self):
  key=ROOT/'.private/ssh/rdk_ed25519';key.parent.mkdir(mode=0o700,parents=True,exist_ok=True);key.parent.chmod(0o700)
  if not key.exists():subprocess.run(['ssh-keygen','-q','-t','ed25519','-N','','-C','digua-yolo-mac','-f',str(key)],check=True)
  pub=key.with_suffix('.pub').read_text().strip();payload=base64.b64encode(pub.encode()).decode()
  cmd="umask 077; mkdir -p ~/.ssh; chmod 700 ~/.ssh; touch ~/.ssh/authorized_keys; key=$(printf %s "+shlex.quote(payload)+" | base64 -d); if ! grep -qxF \"$key\" ~/.ssh/authorized_keys; then cp -p ~/.ssh/authorized_keys ~/.ssh/authorized_keys.digua-backup-$(date +%Y%m%d%H%M%S); printf '\\n%s\\n' \"$key\" >> ~/.ssh/authorized_keys; fi; chmod 600 ~/.ssh/authorized_keys"
  _,rc=self.command(cmd)
  if rc:raise RuntimeError('公钥安装失败')
  return {'public_key_installed':True,'password_login_unchanged':True}
def mac_wifi_credentials(ssid_hint=''):
 """Read only the active SSID and its Keychain entry; never persist/print password."""
 ssid=''
 r=subprocess.run(['networksetup','-getairportnetwork','en0'],capture_output=True,text=True,timeout=8)
 if ': ' in r.stdout:ssid=r.stdout.strip().split(': ',1)[1]
 if not ssid:
  r=subprocess.run(['system_profiler','SPAirPortDataType','-json'],capture_output=True,text=True,timeout=20)
  def current(value):
   if isinstance(value,dict):
    for k,v in value.items():
     if k=='spairport_current_network_information' and isinstance(v,dict) and v.get('_name') and v['_name'] not in ('<redacted>','<hidden>'):return v['_name']
     x=current(v)
     if x:return x
   if isinstance(value,list):
    for v in value:
     x=current(v)
     if x:return x
  try:ssid=current(json.loads(r.stdout)) or ''
  except ValueError:pass
 ssid=ssid or ssid_hint
 if not ssid:raise RuntimeError('macOS未提供当前SSID，请在页面填写网络名称后重试，或手动输入密码')
 r=subprocess.run(['security','find-generic-password','-D','AirPort network password','-a',ssid,'-w'],capture_output=True,text=True,timeout=45)
 if r.returncode:raise RuntimeError('钥匙串未允许读取，请在页面手动输入Wi-Fi密码')
 return ssid,r.stdout.rstrip('\n')
PAGE='''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>地瓜Yolo 网络配置</title><style>body{font:17px system-ui;max-width:650px;margin:40px auto;padding:20px;background:#102128;color:#eef}input,select,button{font:inherit;padding:10px;box-sizing:border-box;width:100%;margin:8px 0}pre{white-space:pre-wrap}</style><h1>地瓜Yolo 网络配置</h1><p>通过USB调试口连接RDK，无需RDK先联网。密码仅用于此次连接，由RDK的NetworkManager保存。</p><button onclick="scan()">扫描附近Wi-Fi</button><select id="nets" onchange="ssid.value=this.value"></select><input id="ssid" placeholder="Wi-Fi名称"><input id="pw" type="password" autocomplete="new-password" placeholder="Wi-Fi密码"><button onclick="connect()">连接并保存网络</button><button onclick="fromMac()">使用Mac当前Wi-Fi（可能需要钥匙串授权）</button><button onclick="key()">配置本机SSH免密码</button><pre id="out">USB已连接。可扫描网络，或直接填写网络名称。</pre><script>const token=location.hash.slice(1);history.replaceState(null,'',location.pathname);async function api(path,data){let r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Setup-Token':token},body:JSON.stringify(data||{})});let j=await r.json();out.textContent=JSON.stringify(j,null,2);if(!r.ok)throw Error(j.error);return j}async function scan(){try{let j=await api('/scan');nets.replaceChildren();for(let n of j.networks){let o=document.createElement('option');o.value=n.ssid;o.textContent=n.ssid+' · '+n.signal+'% · '+n.security;nets.append(o)}if(nets.options.length)ssid.value=nets.value}catch(e){out.textContent=e.message}}async function connect(){out.textContent='正在连接，请等待…';try{await api('/connect',{ssid:ssid.value,password:pw.value})}catch(e){out.textContent=e.message}finally{pw.value=''}}async function fromMac(){out.textContent='正在读取Mac网络，必要时请在本机授权…';try{await api('/mac-connect',{ssid:ssid.value})}catch(e){out.textContent=e.message}}async function key(){try{await api('/key')}catch(e){out.textContent=e.message}}</script>'''
def main():
 if not CFG.get('rdk_debug_port'):raise RuntimeError('RDK调试串口尚未重新核验；当前110已确认为语音板，请先确认RDK调试口再配网，未发送登录凭据。')
 c=Console(CFG['rdk_debug_port']);c.login();c.install_key();print('专用SSH公钥已就绪，原有密码登录保留。',flush=True);token=secrets.token_urlsafe(32)
 class Handler(BaseHTTPRequestHandler):
  def log_message(self,*args):pass
  def reply(self,obj,code=200,typ='application/json'):
   body=obj.encode() if isinstance(obj,str) else json.dumps(obj,ensure_ascii=False).encode();self.send_response(code);self.send_header('Content-Type',typ+'; charset=utf-8');self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'");self.end_headers();self.wfile.write(body)
  def do_GET(self):self.reply(PAGE,typ='text/html') if self.path=='/' else self.reply({'error':'不存在'},404)
  def do_POST(self):
   if not secrets.compare_digest(self.headers.get('X-Setup-Token',''),token):return self.reply({'error':'请从本机启动器重新打开配网页面'},403)
   try:
    n=int(self.headers.get('Content-Length','0'))
    if not 0<n<2048:raise ValueError('请求格式错误')
    data=json.loads(self.rfile.read(n))
    with c.lock:
     if self.path=='/identity':result=c.identity()
     elif self.path=='/scan':result={'networks':c.scan()}
     elif self.path=='/radio':
      output,rc=c.command('iw dev wlan0 info; iw reg get; nmcli -f GENERAL.STATE,GENERAL.CONNECTION,WIFI-PROPERTIES device show wlan0; nmcli -t -f SSID,FREQ,SIGNAL device wifi list ifname wlan0 --rescan no');result={'diagnostic':output,'returncode':rc}
     elif self.path=='/connect':
      ssid=data.get('ssid','');result=c.connect(ssid,data.get('password',''));data.clear()
      if result.get('host'):
       cfg=json.loads((ROOT/'connection.json').read_text());cfg['host']=result['host'];cfg['wifi_ssid']=ssid;(ROOT/'connection.json').write_text(json.dumps(cfg,ensure_ascii=False,indent=2)+'\n')
     elif self.path=='/mac-connect':
      ssid,pw=mac_wifi_credentials(data.get('ssid',''));result=c.connect(ssid,pw);del pw
      if result.get('host'):
       cfg=json.loads((ROOT/'connection.json').read_text());cfg['host']=result['host'];cfg['wifi_ssid']=ssid;(ROOT/'connection.json').write_text(json.dumps(cfg,ensure_ascii=False,indent=2)+'\n')
     elif self.path=='/key':result=c.install_key()
     else:return self.reply({'error':'不存在'},404)
    self.reply(result)
   except Exception:self.reply({'error':'操作未完成，请检查USB连接、网络密码及Terminal登录状态；未记录密码'},400)
 server=ThreadingHTTPServer(('127.0.0.1',0),Handler);server.daemon_threads=True
 port=server.server_address[1]
 session=ROOT/'.run/network-setup.json';session.write_text(json.dumps({'port':port,'token':token}));session.chmod(0o600)
 if '--no-browser' not in sys.argv:subprocess.run(['open','http://127.0.0.1:'+str(port)+'/#'+token],check=True);print('本机配网页面已打开。完成后按Ctrl+C关闭。密码不记录。',flush=True)
 try:server.serve_forever()
 except KeyboardInterrupt:pass
 finally:
  server.server_close();c.s.close();session.unlink(missing_ok=True)
if __name__=='__main__':
 try:main()
 except Exception as e:print('网络配置未完成：'+str(e));sys.exit(1)
